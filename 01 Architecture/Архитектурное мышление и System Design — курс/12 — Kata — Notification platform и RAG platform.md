[[11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Architecture review и коммуникация]]

# Урок 12 — Kata: Notification platform и RAG platform

> [!summary] Коротко
> Две **асинхронные** каты. **Notification platform** — классика event-driven: приём запросов, fan-out по каналам (e-mail, SMS, push, Slack/Teams), предпочтения пользователя, rate limits, ретраи, дедупликация, статусы доставки. **RAG platform** — AI-система глазами архитектора: ingestion pipeline (cold path), retrieval + generation (hot path), безопасность доступа к документам, качество (evals), стоимость токенов и провайдер-агностичность. В обеих побеждает тот, кто **разделяет hot и cold path** и **проектирует отказы и повторы** до выбора технологий.

## Цель

Спроектировать платформу уведомлений с гарантиями доставки и идемпотентностью; спроектировать RAG-платформу как продукт с NFR (латентность, стоимость, точность, безопасность), а не как демо; зафиксировать ключевые решения в ADR.

## Термины

- **Fan-out** — одно событие → много получателей/каналов.
- **Priority lanes** — отдельные очереди для транзакционных (OTP, сброс пароля) и маркетинговых сообщений.
- **DLQ** — dead-letter queue для сообщений, исчерпавших ретраи.
- **Provider failover** — переключение на резервного провайдера канала (второй SMS-шлюз).
- **Chunking / embeddings / vector index** — нарезка документов / векторные представления / индекс для поиска ближайших.
- **Hybrid search** — векторный + полнотекстовый (BM25) поиск с объединением ранжирования; **reranking** — переранжирование top-k моделью.
- **Grounding / citations** — ответ строго по найденным фрагментам со ссылками на источники.
- **Document-level security (security trimming)** — пользователь получает только фрагменты, к которым у него есть доступ.
- **Evals** — автоматическая оценка качества ответов на наборе вопросов (golden set).

## Теория

### Ката 1 — Notification platform

**Требования.** Внутренние сервисы агентства/клиента отправляют уведомления через единый API. Каналы: e-mail, SMS, push, Teams. Шаблоны и локализация, предпочтения пользователя (opt-out, тихие часы), статусы доставки, транзакционные — приоритетнее маркетинговых. QA: OTP доставлен ≤ 10 с p95; ни одно транзакционное не потеряно; маркетинговая рассылка 1M писем — за ≤ 1 ч без влияния на транзакционные.
**Оценки.** 5M уведомлений/день → ~60/с среднее; рассылка 1M/ч → ~280/с всплеск; провайдеры имеют свои лимиты (например, N писем/с ⚠️ — зависит от плана).

```mermaid
flowchart LR
    S[Сервисы-продюсеры] -->|POST /notifications<br/>Idempotency-Key| API[Notification API]
    API --> DB[(Requests + outbox)]
    DB --> OB[Outbox relay]
    OB --> T[[topic: notification.requested]]
    T --> P[Preference & template<br/>resolver]
    P --> QH[[queue: transactional]]
    P --> QL[[queue: marketing]]
    QH --> EM[Email worker]
    QH --> SMS[SMS worker]
    QL --> EM
    EM --> PR1[SendGrid / ACS / SES]
    SMS --> PR2[SMS-шлюз A → failover B]
    EM & SMS -->|статус| ST[(Delivery status)]
    EM & SMS -.->|исчерпаны ретраи| DLQ[[DLQ]]
    PR1 -.->|webhooks: bounce, delivered| WH[Webhook ingest] --> ST
```

**Решения:**

| Решение | Почему | Цена |
|---|---|---|
| Приём: 202 + outbox | Продюсер не зависит от провайдеров; ничего не теряется | Eventual |
| Раздельные очереди transactional / marketing (priority lanes) | Рассылка не задерживает OTP | Больше ресурсов |
| Дедуп по `(idempotency key, channel, recipient)` в worker'е | At-least-once доставка из брокера ([[At-Least-Once Delivery]], [[Idempotency]]) | Таблица дедупа с TTL |
| Rate limiter на провайдера (token bucket) | Не получить бан/429 от провайдера | Очереди растут — нужен мониторинг возраста |
| Retry с backoff + DLQ + ручной replay | Временные отказы провайдера | Операционный процесс для DLQ |
| Failover провайдера по circuit breaker | Availability канала | Второй контракт, разные шаблоны |
| Предпочтения/тихие часы до постановки в очередь канала | Не тратим лимиты на ненужное | Отложенные сообщения → scheduled delivery |

Технологии: Azure Service Bus (sessions, scheduled messages, DLQ) или AWS SNS + SQS (+ SES / End User Messaging ⚠️ названия сервисов AWS меняются). Готовые SaaS (Novu, Knock, Courier ⚠️) — сравни build vs buy в trade-off (урок 8): для агентства часто дешевле **buy** + тонкий адаптер.

### Ката 2 — RAG platform

**Требования.** Ассистент по базе знаний клиента (Umbraco-контент, PDF-регламенты, Confluence). Пользователи — сотрудники с разными правами. QA: ответ с цитатами, первый токен ≤ 2 с p95; не раскрывать документы без доступа (0 утечек на тестовом наборе); стоимость ≤ $X на 1000 вопросов ⚠️; смена LLM-провайдера ≤ 1 спринт; качество — ≥ 85% правильных ответов на golden set.

```mermaid
flowchart TB
    subgraph Cold[Cold path — ingestion]
      SRC[Umbraco webhooks,<br/>Blob/S3, Confluence] --> ING[Ingestion worker]
      ING --> PARSE[Parse + clean<br/>PDF, HTML]
      PARSE --> CH[Chunking<br/>+ metadata + ACL]
      CH --> EMB[Embeddings]
      EMB --> IDX[(Vector + keyword index<br/>Azure AI Search / OpenSearch /<br/>pgvector)]
    end
    subgraph Hot[Hot path — query]
      U((User)) --> GW[RAG API<br/>auth, rate limit]
      GW --> QR[Query rewrite]
      QR --> RET[Hybrid retrieval<br/>+ ACL filter]
      RET --> IDX
      RET --> RR[Rerank top-k]
      RR --> GEN[LLM generation<br/>через IChatClient]
      GEN --> GR[Guardrails<br/>PII, citations check]
      GR --> U
    end
    GEN -.-> OBS[Трейсы, токены, cost,<br/>feedback] --> EV[Evals<br/>golden set в CI]
```

**Ключевые решения архитектора:**
1. **Managed vs self-built.** Bedrock Knowledge Bases / Azure AI Search integrated vectorization дают ingestion и retrieval «из коробки»; свой pipeline — контроль над chunking, ACL и стоимостью. Для AWS-first рынка — см. [[Трек — Amazon Bedrock (.NET Solution Architect)]].
2. **Security trimming при retrieval**, а не после генерации: в каждом chunk — ACL-метаданные (группы Entra ID/IAM), фильтр в запросе к индексу. Отфильтровать в промпте — поздно: модель уже «видела» текст.
3. **Провайдер-агностичность**: `Microsoft.Extensions.AI` (`IChatClient`, `IEmbeddingGenerator`) — смена Claude ↔ другой модели/облака = конфигурация. **Смена embedding-модели = переиндексация всего** — это one-way door, ADR.
4. **Качество как fitness function**: golden set 50–200 вопросов, evals в CI при изменении промптов/chunking/модели (урок 10).
5. **Стоимость**: prompt caching для системного промпта, ограничение top-k и длины контекста, маршрутизация простых вопросов на дешёвую модель, кэш ответов на частые вопросы.
6. **Обновление индекса**: событие публикации в Umbraco → инкрементальная переиндексация (cold path), а не ночной полный rebuild.

## Практика

Hot path RAG на `Microsoft.Extensions.AI` (⚠️ API M.E.AI и `Microsoft.Extensions.VectorData` менялись в 2025 — сверь имена `GetResponseAsync`/`GenerateAsync`/`SearchAsync` с актуальными пакетами):

```csharp
public sealed class RagService(
    IEmbeddingGenerator<string, Embedding<float>> embedder,
    IChatClient chat,
    IKnowledgeIndex index,               // твоя абстракция над Azure AI Search / OpenSearch / pgvector
    ILogger<RagService> log)
{
    public async Task<RagAnswer> AskAsync(string question, UserContext user, CancellationToken ct)
    {
        var queryVector = await embedder.GenerateVectorAsync(question, cancellationToken: ct);

        // Security trimming на уровне индекса: только чанки, доступные группам пользователя
        var chunks = await index.HybridSearchAsync(
            text: question, vector: queryVector, top: 8,
            filter: new AclFilter(user.GroupIds), ct);

        if (chunks.Count == 0)
            return RagAnswer.NoSources(); // честный «не знаю» вместо галлюцинации

        var context = string.Join("\n\n", chunks.Select((c, i) => $"[{i + 1}] ({c.SourceUrl})\n{c.Text}"));
        var messages = new List<ChatMessage>
        {
            new(ChatRole.System,
                "Отвечай только по фрагментам из CONTEXT. Ставь ссылки [n]. " +
                "Если ответа нет в CONTEXT — скажи, что не нашёл."),
            new(ChatRole.User, $"CONTEXT:\n{context}\n\nQUESTION: {question}")
        };

        var response = await chat.GetResponseAsync(messages, new ChatOptions { Temperature = 0.1f, MaxOutputTokens = 800 }, ct);

        log.LogInformation("RAG answered: chunks={Chunks} inTokens={In} outTokens={Out}",
            chunks.Count, response.Usage?.InputTokenCount, response.Usage?.OutputTokenCount);

        return new RagAnswer(response.Text, chunks.Select(c => c.SourceUrl).Distinct().ToList());
    }
}

// DI: провайдер выбирается конфигурацией — ADR «LLM provider via IChatClient»
// builder.Services.AddChatClient(sp => /* Anthropic / Bedrock / Azure OpenAI клиент */).UseOpenTelemetry().UseLogging();
```

Worker уведомлений с дедупом и rate limit (`System.Threading.RateLimiting`):

```csharp
public sealed class EmailWorker(ServiceBusProcessor processor, IDedupStore dedup, IEmailProvider provider)
    : BackgroundService
{
    private readonly TokenBucketRateLimiter _limiter = new(new TokenBucketRateLimiterOptions
    {
        TokenLimit = 100, TokensPerPeriod = 50, ReplenishmentPeriod = TimeSpan.FromSeconds(1), // ⚠️ под лимит провайдера
        QueueLimit = 1000, QueueProcessingOrder = QueueProcessingOrder.OldestFirst
    });

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        processor.ProcessMessageAsync += async args =>
        {
            var msg = args.Message.Body.ToObjectFromJson<EmailNotification>()!;
            if (!await dedup.TryMarkAsync($"{msg.IdempotencyKey}:email:{msg.To}", TimeSpan.FromDays(7), ct))
            {
                await args.CompleteMessageAsync(args.Message, ct); // дубль — уже отправляли
                return;
            }
            using var lease = await _limiter.AcquireAsync(1, ct);
            await provider.SendAsync(msg, ct);                     // исключение → abandon → retry → DLQ после MaxDeliveryCount
            await args.CompleteMessageAsync(args.Message, ct);
        };
        processor.ProcessErrorAsync += _ => Task.CompletedTask;
        await processor.StartProcessingAsync(ct);
    }
}
```

> Нюанс: если `SendAsync` упал **после** `TryMarkAsync`, повтор будет считаться дублем. Правильнее — статус «in-progress» с TTL и пометка «sent» после успеха (см. [[Idempotency]]).

## Грабли

> [!warning] Одна очередь на всё
> Маркетинговая рассылка на 1M забивает очередь, OTP приходит через 40 минут. Priority lanes обязательны.

> [!warning] RAG без ACL
> Индекс собран из всех документов, фильтрации нет — ассистент цитирует зарплатную ведомость. Security trimming — требование нулевого дня.

> [!warning] «Работает на 10 вопросах»
> RAG без golden set и evals деградирует незаметно при каждой смене промпта/модели/chunking. Evals — fitness function качества.

> [!warning] Embedding-модель как деталь
> Смена embedding-модели требует полной переиндексации и иногда смены размерности индекса. Это one-way door, решать через ADR.

## 💡 Архитектор-угол

RAG — главный тип AI-проектов, которые агентство будет продавать в 2027. Твоё преимущество перед «AI-энтузиастами» — именно архитектурные вопросы: права доступа, стоимость на 1000 запросов, evals, наблюдаемость, провайдер-агностичность, инкрементальная индексация из Umbraco. Эта ката — архитектурная рамка для Этапа 2 [[AI Education Plan]]: делай там RAG уже с ADR, C4 и fitness functions из этого курса. Оркестрацию ingestion-пайплайнов можно сравнить с [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n]] и [[Durable Execution]].

## Самопроверка

> [!question]- Зачем разделять transactional и marketing уведомления?
> У них разные QA: транзакционные (OTP, сброс пароля) требуют секундной доставки и нулевой потери, маркетинговые — массовые и терпят задержку. Общая очередь даёт head-of-line blocking.

> [!question]- Как обеспечить «ни одно уведомление не потеряно» и «не отправлено дважды»?
> Приём через outbox (атомарно с запросом), at-least-once брокер с ретраями и DLQ, идемпотентные worker'ы с дедупом по ключу (idempotency key + канал + получатель), статусы in-progress/sent.

> [!question]- Где в RAG должна применяться проверка прав доступа?
> На этапе retrieval — фильтр по ACL-метаданным в запросе к индексу, чтобы недоступный текст вообще не попал в контекст модели.

> [!question]- Почему смена embedding-модели — архитектурное решение?
> Векторы разных моделей несовместимы: нужна полная переиндексация, возможно другая размерность и настройки индекса, повторная калибровка качества — дорого и необратимо в моменте.

> [!question]- Какие рычаги стоимости есть у RAG-платформы?
> Prompt caching, ограничение top-k и длины контекста, маршрутизация на более дешёвые модели, кэш ответов на частые вопросы, batch для ingestion, мониторинг токенов на запрос.

## Задание

- [ ] Пройти Кату 1 за 75 минут; оформить 2 ADR: «priority lanes» и «build vs buy для уведомлений».
- [ ] Пройти Кату 2 для **базы знаний одного реального клиента** (Umbraco-контент + документы): C4 Container, NFR-таблица, оценка стоимости на 1000 вопросов (⚠️ цены — с датой).
- [ ] Добавить в лабораторию раздел «AI-расширение» в arc42 (контекст + риски) и ADR «LLM provider via Microsoft.Extensions.AI».
- [ ] Составить golden set из 20 вопросов по контенту клиента — он пригодится в AI Education Plan, Этап 2.
