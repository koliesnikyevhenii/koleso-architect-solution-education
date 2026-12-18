[[AI Education Plan|← К общему плану]] · Предыдущий: [[Этап 3B — AI Agents]] (и [[Этап 3 — MCP-трек (.NET Lead)|MCP-трек]]) · Следующий: [[Этап 5 — AI Security]]

# Этап 4. AI Architecture — от «умею собрать» к «умею спроектировать и защитить решение»

**Длительность:** ~6 недель (28 дней по 2–3 ч, **≈71 ч**) · **Цель:** проектировать AI-системы как архитектор: слои, шлюз к моделям, маршрутизация, кэш, оркестрация, голос, выбор «prompt / RAG / fine-tune / SLM», модель стоимости — и упаковывать это в C4 + ADR, которые можно показать заказчику и на собеседовании.

> [!info] Что меняется по сравнению с Этапами 0–3
> До сих пор ты **строил** компоненты: клиент, RAG, MCP-сервер, агента. Здесь вопрос другой: **как они складываются в систему**, где проходят границы, что произойдёт на 10× нагрузке, сколько это стоит в месяц и что сломается первым. Кода меньше, решений больше. Результат этапа — **Architecture Pack из трёх дизайнов**:
> 1. **AI Contact Center** (голос + чат, AWS-first) — главный артефакт из DoD мастер-плана.
> 2. **Enterprise RAG Platform** (multi-tenant, ACL-aware) — продолжение Проекта 3.
> 3. **LLM Gateway** (единая точка доступа к моделям для всей компании) — то, что ты как лид реально можешь внедрить у себя.

> [!important] Предусловия
> - Этапы 1–2, [[Этап 3 — MCP-трек (.NET Lead)|MCP-трек]] и [[Этап 3B — AI Agents|Блок B (агенты)]] пройдены (Блок B можно заканчивать параллельно с Неделей 1).
> - Ремесло архитектора: [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]] — минимум уроки 01–06 (роль, quality attributes, back-of-envelope, метод, C4, ADR). Если не пройдены — пройди их **до** этого этапа, здесь они используются как инструмент, а не объясняются заново.
> - [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n-курс]] уроки 1–10 — желательно (уроки 11–12 проходятся внутри этапа, Неделя 3).
> - [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]] М1–М3; **М4 (стоимость inference)** проходится внутри этого этапа (Неделя 5).

> [!warning] Проверяй актуальность (факты сверены 2026-12-18)
> Шлюзы (LiteLLM, Portkey, Kong AI Gateway, Azure APIM AI gateway), голосовые сервисы (Amazon Connect + Nova Sonic, Azure AI Speech), функции Bedrock (Intelligent Prompt Routing, distillation, AgentCore) меняются ежемесячно. Перед каждым днём открой доки сервиса. Всё, что не удалось проверить, помечено ⚠️. Цены записывай в заметки **с датой**.

## Карта тем

| # | Тема | Дни | Артефакт |
|---|---|---|---|
| 1 | Слои AI-системы, reference architectures, состояние, quality attributes | 1–6 | каркас Architecture Pack + ADR-001 |
| 2 | AI/LLM gateway, multi-model routing, caching | 7–12 | Дизайн 3: LLM Gateway (C4 + ADR) |
| 3 | Оркестрация: Step Functions, EventBridge, Durable Functions, n8n, Aspire | 13–18 | ADR «движок оркестрации» |
| 4 | Voice AI и AI Contact Center | 19–24 | Дизайн 1: AI Contact Center (C4 + ADR + стоимость) |
| 5 | Fine-tuning / distillation / SLM, модель стоимости, Enterprise RAG | 25–28 | Дизайн 2: Enterprise RAG Platform + финальное ревью |

> [!tip] Лаборатория этапа: репозиторий `ai-architecture-pack`
> ```
> ai-architecture-pack/
>   README.md                 ← обзор + как читать пакет
>   templates/ (adr.md, c4-context.md, cost-model.xlsx)
>   01-contact-center/ (c4/, adr/, cost/, risks.md)
>   02-rag-platform/   (c4/, adr/, cost/, risks.md)
>   03-llm-gateway/    (c4/, adr/, cost/, risks.md, poc/  ← YARP-прототип)
> ```
> Диаграммы — **Structurizr DSL** или mermaid C4 (рендерится прямо в GitHub). Каждая неделя добавляет в репозиторий конкретные файлы; в конце этапа это пакет для портфолио и интервью.

---

## 📆 План по дням

### 🗓 Неделя 1 — Слои, reference architectures, состояние

#### День 1 — Роль AI-архитектора и карта решений ⏱️ 2 ч
- **Цель:** понять, какие решения в AI-системе принимает архитектор, а какие — разработчик.
- **Термины:** architecturally significant decision, reversibility (one-way / two-way door), AI-specific NFR (качество ответа, недетерминизм, стоимость за токен), build vs buy vs managed, «AI-фича» vs «AI-система».
- **Теория (60 мин):** перечитай [[Архитектурное мышление и System Design — курс/01 — Роль архитектора|урок 01 System Design]] и наложи на AI. Решения, которые **дорого менять** в AI-системе: провайдер и место инференса (API / Bedrock / self-hosted), где живут данные и эмбеддинги (vector store + модель эмбеддингов: смена = полная переиндексация), модель авторизации агентов, контракт между приложением и моделью (structured outputs, tool-схемы). Дёшево менять: конкретную модель за `IChatClient`, промпт, top-k.
- **Практика (45 мин):** возьми свой Проект 3 (RAG) и выпиши 10 решений, которые ты в нём принял. Пометь каждое: one-way / two-way door, кто должен был его принять (ты как разработчик / архитектор / бизнес).
- **Заметка:** `AI decisions map.md` — таблица «решение → обратимость → кто принимает → чем рискуем».
- 💡 **Lead-угол:** на ревью в команде спрашивай не «работает ли», а «что нам будет стоить поменять это решение через год». Это и есть сдвиг от лида к архитектору.

#### День 2 — Слои AI-системы ⏱️ 2.5 ч
- **Цель:** разложить любую AI-систему на слои с чёткими границами ответственности.
- **Термины:** experience layer, orchestration/application layer, **prompt layer** (шаблоны, версии), **retrieval layer**, **agent layer** (петля, tools, память), **model access layer** (gateway), **integration layer** (MCP, API, события), cross-cutting: guardrails, eval, observability, cost control, identity.
- **Теория (60 мин):** модель слоёв:
  ```mermaid
  flowchart TB
    UX[Experience: web / chat / voice / Slack] --> APP[Application & orchestration]
    APP --> PROMPT[Prompt layer: шаблоны, версии]
    APP --> AGENT[Agent layer: loop, tools, memory]
    AGENT --> INT[Integration: MCP / APIs / events]
    APP --> RET[Retrieval: index, hybrid, rerank]
    PROMPT & AGENT & RET --> GW[Model access: LLM gateway]
    GW --> M1[Bedrock] & M2[Anthropic API] & M3[Azure / self-hosted]
    X[Cross-cutting: guardrails · evals · OTel · cost · identity] -.-> APP & GW & AGENT
  ```
  Правило границ: **бизнес-код не знает модель** (зависит от `IChatClient`), **retrieval не знает промпт** (возвращает чанки с метаданными), **агент не владеет данными** (ходит через tools с правами пользователя), **gateway — единственное место, где есть ключи провайдеров**.
- **Практика (75 мин):** нарисуй слоевую схему для своего Проекта 4 (multi-agent). Отметь, где сейчас слои «протекают» (например, промпт собирается в контроллере, ключ провайдера в сервисе агента).
- **Заметка:** `AI layers.md` — схема + список «протечек» и как их закрыть.
- 💡 **Lead-угол:** слои = структура солюшена. Предложи команде шаблон: `*.Prompts`, `*.Retrieval`, `*.Agents`, `*.ModelAccess` как отдельные проекты с запретом зависимостей (проверяется architecture tests — см. урок 10 [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]]).

#### День 3 — Reference architectures AWS и Azure ⏱️ 2.5 ч
- **Цель:** знать «эталонные» схемы, чтобы не изобретать и уметь объяснить отклонения.
- **Термины:** AWS Well-Architected **Generative AI Lens**, AWS Prescriptive Guidance (GenAI patterns), Azure Architecture Center — *Baseline Foundry chat reference architecture* ⚠️ (название меняется вместе с ребрендингом **Azure AI Foundry → Microsoft Foundry**), landing zone, hub-spoke.
- **Теория (75 мин):** прочитай GenAI Lens (сфокусируйся на столпах Security, Reliability, Cost) и одну baseline-архитектуру Azure для чата на Foundry. Сравни, что они считают обязательным: private networking, managed identity, gateway перед моделью, content safety, централизованное логирование промптов (с учётом PII).
- **Практика (60 мин):** таблица соответствий «элемент эталона → AWS → Azure → есть ли у меня в Проектах 1–4». Отметь пробелы — это бэклог Этапа 6.
- **Заметка:** `Reference architectures.md` — две схемы своими словами + таблица пробелов.
- 💡 **Lead-угол:** на защите дизайна перед заказчиком фраза «это AWS GenAI Lens / Azure baseline, мы отклонились в двух местах, вот ADR почему» снимает половину вопросов. Связь с [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курсом]], урок 13 (Well-Architected + GenAI Lens).

#### День 4 — Состояние, сессии и память ⏱️ 2.5 ч
- **Цель:** решить, где хранить состояние диалога, агента и пользователя, и чем это грозит.
- **Термины:** stateless model API, conversation state, short-term vs long-term memory, episodic memory, session affinity, TTL, Bedrock AgentCore Memory, Azure AI Foundry threads ⚠️, DynamoDB / Cosmos DB как store, «право на забвение».
- **Теория (60 мин):** модель stateless, значит состояние всегда **твоё**. Варианты: (1) клиент шлёт историю — просто, но небезопасно и дорого; (2) серверная сессия в DynamoDB/Redis — стандарт; (3) managed memory провайдера (AgentCore Memory, threads в Foundry) — быстро, но данные живут у вендора и сложнее удалять. Долгосрочная память = отдельный индекс (это RAG по истории пользователя) со своими правами и сроком хранения.
- **Практика (75 мин):** спроектируй схему хранения для Contact Center: ключи, TTL, что шифруется, что удаляется по запросу субъекта данных. Набросай C#-контракт:
  ```csharp
  public interface IConversationStore
  {
      Task<Conversation?> GetAsync(TenantId tenant, ConversationId id, CancellationToken ct);
      Task AppendAsync(TenantId tenant, ConversationId id, IReadOnlyList<ChatMessage> messages, CancellationToken ct);
      Task ForgetSubjectAsync(TenantId tenant, SubjectId subject, CancellationToken ct); // GDPR / Amendment 13
  }
  ```
- **Заметка:** `AI state and memory.md` — таблица вариантов (где, срок, удаление, стоимость).
- 💡 **Lead-угол:** `TenantId` в каждой сигнатуре — не паранойя, а защита от утечки между клиентами агентства. Внеси это в code review checklist.

#### День 5 — Quality attributes для AI-систем ⏱️ 2.5 ч
- **Цель:** превратить «должно быть умным и быстрым» в проверяемые сценарии.
- **Термины:** quality attribute scenario (source / stimulus / environment / response / measure), TTFT, end-to-end latency, p95, answer quality (по eval), groundedness, cost per request / per resolved case, availability провайдера, degradation mode.
- **Теория (45 мин):** перечитай [[Архитектурное мышление и System Design — курс/02 — Quality attributes и сценарии|урок 02 System Design]]. Особенность AI: качество — **статистическая** величина (измеряется на golden set, а не тестом «прошёл/упал»); латентность доминируется генерацией (выходные токены); стоимость линейна по токенам и может «взорваться» от одного агента в цикле.
- **Практика (90 мин):** напиши 8 сценариев для Contact Center, например: «*Клиент звонит в пик (300 одновременных звонков), голосовой агент начинает отвечать ≤ 800 мс после конца фразы в 95% случаев*»; «*При недоступности основной модели > 30 с система переключается на резервную, доля переводов на оператора растёт не более чем на 10 п.п.*»; «*Стоимость AI на один решённый звонок ≤ $0.15 при 10k звонков/день*» (⚠️ цифра — пример, пересчитай на Неделе 4).
- **Заметка:** `AI quality scenarios.md` — 8 сценариев в формате 6 частей.
- 💡 **Lead-угол:** сценарий с метрикой = критерий приёмки. Без него спор «модель плохо отвечает» бесконечен.

#### День 6 (выходной) — Каркас Architecture Pack + ADR-001 ⏱️ 3 ч
- **Цель:** завести репозиторий-лабораторию и шаблоны.
- **Практика (150 мин):** создай `ai-architecture-pack` по структуре из «Лаборатории». Шаблон ADR (контекст → варианты → решение → последствия → **как поймём, что ошиблись**). Первый ADR — общий для всех трёх дизайнов: **«ADR-001: доступ к моделям только через `IChatClient` + единый gateway»**. Варианты: прямые SDK вендоров / MEAI без шлюза / MEAI + gateway. Проверь себя по [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records|уроку 06 System Design]].
- **Заметка:** `Stage 4 week 1 retro.md`.
- 💡 **Lead-угол:** ADR пишутся в том же PR, что и код. Пакет, где ADR написаны задним числом, на интервью видно сразу.

### 🗓 Неделя 2 — LLM gateway, маршрутизация, кэш

#### День 7 — Паттерн AI/LLM gateway ⏱️ 2 ч
- **Цель:** понять, какие проблемы решает шлюз к моделям и когда он не нужен.
- **Термины:** AI gateway, unified API (OpenAI-совместимый / Anthropic Messages), virtual keys, quotas (TPM per consumer), chargeback / showback, fallback & retries, load balancing между регионами/деплойментами, centralized logging, guardrails at the edge, semantic cache, egress control.
- **Теория (60 мин):** без шлюза каждая команда хранит свои ключи, сама ретраит 429, никто не знает, сколько тратит отдел X, и сменить провайдера = менять N сервисов. Шлюз — это **API Management для токенов**: аутентификация потребителей, квоты в токенах (не в запросах!), маршрутизация, учёт стоимости, единые guardrails и логи. Анти-паттерн: шлюз, который «умнеет» и начинает содержать бизнес-логику промптов.
- **Практика (45 мин):** список «потребителей» моделей у тебя в агентстве (проекты, CI, Claude Code у разработчиков, n8n) и что каждому нужно от шлюза.
- **Заметка:** `LLM gateway pattern.md` — проблемы → функции шлюза → анти-паттерны.
- 💡 **Lead-угол:** первый шаг к AI-governance в компании — не политика на бумаге, а шлюз, через который физически идёт весь трафик к моделям.

#### День 8 — Ландшафт шлюзов: LiteLLM, Portkey, APIM, Kong, AgentCore Gateway ⏱️ 2.5 ч
- **Цель:** уметь выбрать шлюз под контекст заказчика.
- **Термины:** **LiteLLM** (OSS proxy, OpenAI-совместимый, virtual keys, budgets), **Portkey** (SaaS/OSS gateway + observability), **Azure API Management AI gateway** (политики `llm-token-limit`, `llm-emit-token-metric`, semantic caching, load balancing backend pool), **Kong AI Gateway** (плагины AI Proxy / rate limiting по токенам ⚠️), **Amazon Bedrock AgentCore Gateway** (инструменты как MCP; по анонсам 2026 — также проксирование InvokeModel и model fallback ⚠️), Cloudflare AI Gateway.
- **Теория (75 мин):** пройди доки каждого (по 10–15 мин). Факт, сверенный 2026-12-18: политика APIM `llm-token-limit` работает с API, совместимыми с OpenAI Chat Completions/Responses, **Anthropic Messages** (в v2-тирах) и Vertex AI; считает токены per-gateway (в multi-region — отдельно на каждом регионе). ⚠️ Kong и Portkey: проверь текущие лицензии (OSS vs enterprise-фичи).
- **Практика (60 мин):** таблица сравнения по 8 критериям: self-hosted?, протоколы (OpenAI/Anthropic/Bedrock), квоты в токенах, chargeback, fallback, semantic cache, guardrails, стоимость/лицензия, кто будет эксплуатировать.
- **Заметка:** `LLM gateways compared.md`.
- 💡 **Lead-угол:** для AWS-first заказчика без APIM честный ответ часто «LiteLLM в ECS Fargate за ALB» или «тонкий свой YARP-шлюз», для Azure-заказчика — «APIM, он у вас уже есть». Решение зависит от того, **кто будет его сопровождать**, а не от фич.

#### День 9 — Свой минимальный шлюз на YARP + квоты в токенах ⏱️ 3 ч
- **Цель:** почувствовать устройство шлюза на коде, который команда может поддерживать.
- **Термины:** YARP (Yet Another Reverse Proxy), transforms, `RateLimiter` (`System.Threading.RateLimiting`), token bucket, consumer identity (API key → tenant), usage extraction из ответа, метрики `gen_ai.usage.*`.
- **Практика (150 мин):** проект `03-llm-gateway/poc`: YARP проксирует `/v1/messages` на Anthropic API (или на Bedrock через адаптер), подменяет ключ, ведёт учёт токенов по потребителю. Скелет:
  ```csharp
  builder.Services.AddReverseProxy().LoadFromConfig(builder.Configuration.GetSection("ReverseProxy"));
  builder.Services.AddSingleton<ITokenBudget, RedisTokenBudget>(); // TPM + месячная квота на consumer

  app.Use(async (ctx, next) =>
  {
      var consumer = await ctx.RequestServices.GetRequiredService<IConsumerResolver>().ResolveAsync(ctx);
      if (consumer is null) { ctx.Response.StatusCode = 401; return; }

      var budget = ctx.RequestServices.GetRequiredService<ITokenBudget>();
      if (!await budget.TryReserveAsync(consumer.Id, estimatedTokens: 2_000, ctx.RequestAborted))
      {
          ctx.Response.StatusCode = StatusCodes.Status429TooManyRequests;
          ctx.Response.Headers.RetryAfter = "20";
          return;
      }
      ctx.Items["consumer"] = consumer;
      await next();
  });
  app.MapReverseProxy(p => p.UseMiddleware<UsageAccountingMiddleware>()); // читает usage из ответа, списывает фактические токены, пишет метрику с тегами consumer/model
  ```
  Грабли: стриминговые ответы (usage приходит в последнем событии SSE — буферизовать нельзя, надо парсить поток «на лету»); оценка токенов **до** вызова — грубая, поэтому резерв → коррекция по факту.
- **Заметка:** `Gateway PoC.md` — что получилось, где YARP-шлюз проигрывает готовым продуктам.
- 💡 **Lead-угол:** PoC за вечер — лучший аргумент в споре «покупаем или пишем». Покажи и честно перечисли, сколько ещё нужно (UI ключей, аудит, HA) — обычно это и решает в пользу готового продукта.

#### День 10 — Multi-model routing ⏱️ 2 ч
- **Цель:** платить за дорогую модель только там, где она нужна.
- **Термины:** static routing (по типу задачи), cascade (дешёвая → проверка → дорогая), classifier/LLM router, confidence gating, **Amazon Bedrock Intelligent Prompt Routing** (GA с апреля 2025: роутер внутри семейства моделей), «smart routing» (re:Invent 2026, gated preview ⚠️), fallback routing (по доступности, не по качеству).
- **Теория (45 мин):** три типа маршрутизации, их риски: каскад удваивает латентность на «трудных» запросах; LLM-роутер сам стоит денег; качество роутинга надо мерить eval'ом, иначе экономия съедается падением качества.
- **Практика (60 мин):** декоратор `IChatClient`:
  ```csharp
  public sealed class RoutingChatClient(IChatClient cheap, IChatClient strong, ITaskClassifier classifier) : IChatClient
  {
      public async Task<ChatResponse> GetResponseAsync(IEnumerable<ChatMessage> messages, ChatOptions? options = null, CancellationToken ct = default)
      {
          var list = messages as IList<ChatMessage> ?? messages.ToList();
          var tier = await classifier.ClassifyAsync(list, ct);          // правило/маленькая модель
          var client = tier == TaskTier.Complex ? strong : cheap;
          return await client.GetResponseAsync(list, options, ct);
      }
      // GetStreamingResponseAsync, GetService, Dispose — аналогично
  }
  ```
  Прогони 30 вопросов из golden set Этапа 2: доля «дешёвых», качество vs «всё на сильной модели», экономия.
- **Заметка:** `Model routing.md` — таблица результатов.
- 💡 **Lead-угол:** роутинг — это решение с метрикой. Без eval-отчёта «мы сэкономили 60%» звучит как «мы ухудшили 20% ответов и не знаем каких».

#### День 11 — Кэширование: prompt cache, semantic cache, response cache ⏱️ 3 ч
- **Цель:** знать три уровня кэша, их выигрыш и риски.
- **Термины:** **prompt caching** провайдера (кэш префикса: Anthropic `cache_control`, Bedrock cache points; платишь за запись, экономишь на чтении), **response cache** (точное совпадение запроса, `UseDistributedCache()` в MEAI), **semantic cache** (похожий запрос по эмбеддингу → готовый ответ; порог близости), cache poisoning, межтенантная утечка, TTL и инвалидация при обновлении знаний.
- **Теория (45 мин):** prompt caching почти бесплатен по риску (это тот же запрос, просто дешевле) — включай всегда для длинных system-промптов и RAG-контекста. Semantic cache — **опасен**: «Как сбросить пароль?» и «Как сбросить пароль администратора?» близки по вектору, а ответы разные; кэш между тенантами = утечка данных. Ставь только на FAQ-подобные сценарии с ключом `tenant + locale + версия знаний`.
- **Практика (120 мин):** semantic cache как декоратор поверх `IChatClient` с `IEmbeddingGenerator<string, Embedding<float>>` и Redis/pgvector; ключ включает `tenantId` и `knowledgeVersion`; порог 0.95; метрики hit rate и «ложных попаданий» (ручная проверка 20 hits). Сравни с prompt caching на том же наборе: экономия денег и латентности.
- **Заметка:** `AI caching.md` — три уровня, где каждый уместен, риски.
- 💡 **Lead-угол:** в ADR на semantic cache обязательно пункт «как поймём, что ошиблись»: доля жалоб/дизлайков на кэшированные ответы vs некэшированные.

#### День 12 (выходной) — Дизайн 3: LLM Gateway (C4 + ADR) ⏱️ 3 ч
- **Цель:** первый полный дизайн пакета.
- **Практика (160 мин):** в `03-llm-gateway/`: C4 Context (потребители: приложения, CI, Claude Code разработчиков, n8n; провайдеры: Bedrock, Anthropic API, Azure OpenAI) и Container (gateway, config/keys store, usage store, metrics, admin UI). ADR: «LiteLLM vs APIM vs свой YARP», «квоты в токенах per consumer», «prompt cache — да, semantic cache — только FAQ», «логирование промптов: метаданные всегда, тела — с PII-редакцией и сроком хранения 30 дней». Back-of-envelope: 50 разработчиков + 5 приложений → TPM пика, стоимость/мес.
- **Заметка:** `03-llm-gateway/README.md`.
- 💡 **Lead-угол:** это дизайн, который можно внедрить у себя в агентстве — предложи его как пилот. Реальное внедрение = лучший пункт резюме архитектора.

### 🗓 Неделя 3 — Оркестрация и интеграция

#### День 13 — Синхронные и асинхронные AI-нагрузки ⏱️ 2 ч
- **Цель:** решить, где AI-вызов должен быть в запросе пользователя, а где — в фоне.
- **Термины:** request/response, async request-reply (202 + polling / webhook), queue-based load leveling, long-running process, backpressure, batch inference (Bedrock batch, ~50% дешевле ⚠️ проверь), timeouts, idempotency key.
- **Теория (45 мин):** правило: в синхронном пути — только то, что пользователь ждёт (чат, автодополнение). Суммаризация звонков, ingestion, ночная классификация тикетов — асинхронно через очередь: сглаживает пики под TPM-квоты и позволяет batch-скидку. Освежи [[Idempotency]] и [[Durable Execution]].
- **Практика (60 мин):** классифицируй 12 AI-функций Contact Center на sync/async/batch, для async — какой триггер и где результат.
- **Заметка:** `Sync vs async AI.md`.
- 💡 **Lead-угол:** «почему у нас 429 от Bedrock» в 80% случаев лечится не увеличением квоты, а переносом фоновой работы в очередь с контролируемым параллелизмом.

#### День 14 — AWS Step Functions для AI-пайплайнов ⏱️ 3 ч
- **Цель:** оркестрировать многошаговый AI-процесс на AWS с ретраями, параллелизмом и человеком в контуре.
- **Термины:** Standard vs Express workflows, оптимизированная интеграция `arn:aws:states:::bedrock:invokeModel`, Map state (distributed map для тысяч документов), Retry/Catch, `.waitForTaskToken` (HITL), JSONata ⚠️, стоимость за переход состояний.
- **Теория (45 мин):** доки Step Functions + раздел интеграции с Bedrock; урок 07 [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курса]] (SQS/SNS/EventBridge/Step Functions).
- **Практика (120 мин):** пайплайн «пост-обработка звонка»: транскрипт из S3 → параллельно (суммаризация, извлечение intent + sentiment structured output, PII-редакция) → если `riskScore > 0.8` — задача супервизору с task token → запись в DynamoDB. Фрагмент ASL:
  ```json
  "Summarize": {
    "Type": "Task",
    "Resource": "arn:aws:states:::bedrock:invokeModel",
    "Arguments": {
      "ModelId": "{% $states.input.modelId %}",
      "Body": { "anthropic_version": "bedrock-2023-05-31", "max_tokens": 600,
                "messages": [{ "role": "user", "content": "{% 'Summarize: ' & $states.input.transcript %}" }] }
    },
    "Retry": [{ "ErrorEquals": ["Bedrock.ThrottlingException"], "IntervalSeconds": 2, "BackoffRate": 2, "MaxAttempts": 5, "JitterStrategy": "FULL" }],
    "Next": "Classify"
  }
  ```
  ⚠️ Синтаксис JSONata vs JSONPath и поля интеграции сверь с доками; бизнес-логику сложнее одного вызова выноси в .NET Lambda (Native AOT).
- **Заметка:** `Step Functions for AI.md`.
- 💡 **Lead-угол:** Step Functions = видимый граф процесса для аудита и для бизнеса. Это аргумент, когда регулятор спрашивает «как принималось решение».

#### День 15 — EventBridge + SQS: событийный AI-пайплайн ⏱️ 2.5 ч
- **Цель:** развязать AI-обработку от источников событий.
- **Термины:** EventBridge bus/rules/pipes, SQS + DLQ, visibility timeout vs время вызова модели, at-least-once, idempotent consumer, event schema versioning, fan-out.
- **Теория (45 мин):** события `CallEnded`, `TicketCreated`, `DocumentUploaded` → правила → очереди per consumer → AI-обработчики. Связь с [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA-курсом]] и [[Transactional Outbox]].
- **Практика (90 мин):** .NET-консьюмер SQS, который вызывает модель и **идемпотентен** (ключ = `eventId`, запись результата условным `PutItem` в DynamoDB). Сломай: убей процесс посреди обработки — убедись, что нет двойного списания токенов и двойного письма клиенту.
- **Заметка:** `Event-driven AI.md`.
- 💡 **Lead-угол:** visibility timeout меньше p99 вызова модели = гарантированные дубли под нагрузкой. Это вопрос для design review, а не для инцидента.

#### День 16 — Azure Durable Functions: то же на стеке Microsoft ⏱️ 2 ч
- **Цель:** уметь предложить эквивалент Azure-заказчику.
- **Термины:** Durable Functions (isolated worker), orchestrator / activity / entity, `TaskOrchestrationContext`, deterministic replay, `WaitForExternalEvent` (HITL), fan-out/fan-in, Durable Task Scheduler ⚠️ (managed backend), Service Bus, Event Grid.
- **Практика (90 мин):** тот же пайплайн пост-обработки:
  ```csharp
  [Function(nameof(PostCallOrchestrator))]
  public static async Task<CallResult> PostCallOrchestrator([OrchestrationTrigger] TaskOrchestrationContext ctx)
  {
      var call = ctx.GetInput<CallRef>()!;
      var summary  = ctx.CallActivityAsync<string>(nameof(SummarizeActivity), call);
      var analysis = ctx.CallActivityAsync<CallAnalysis>(nameof(AnalyzeActivity), call);
      await Task.WhenAll(summary, analysis);                         // fan-out / fan-in

      if (analysis.Result.RiskScore > 0.8)
      {
          var approved = await ctx.WaitForExternalEvent<bool>("SupervisorDecision", TimeSpan.FromHours(4));
          if (!approved) return CallResult.Escalated(call.Id);
      }
      return await ctx.CallActivityAsync<CallResult>(nameof(PersistActivity), new PersistInput(call, summary.Result, analysis.Result));
  }
  ```
  Главная грабля: оркестратор **детерминирован** — никаких `DateTime.UtcNow`, `Guid.NewGuid()` и вызовов модели в нём; модель — только в activity.
- **Заметка:** `Durable Functions for AI.md` — сопоставление со Step Functions.
- 💡 **Lead-угол:** для .NET-команды Durable Functions часто ближе, чем ASL: оркестрация — это C#, тестируется юнит-тестами.

#### День 17 — n8n в проде и выбор движка оркестрации ⏱️ 2 ч
- **Цель:** закрыть уроки 11–12 n8n-курса и принять решение «чем оркестрировать».
- **Теория (60 мин):** [[n8n и Workflow Orchestration — курс/11 — n8n в production|урок 11 — n8n в production]] и [[n8n и Workflow Orchestration — курс/12 — n8n или код — архитектурный выбор|урок 12 — n8n или код]].
- **Практика (60 мин):** матрица выбора для 4 сценариев Contact Center (пост-обработка звонка, ночной отчёт, интеграция с CRM, согласование возврата денег): n8n / Step Functions / Durable Functions / Temporal / код + очередь. Критерии: durability, аудит, кто меняет процесс (разработчик или бизнес), стоимость, vendor lock-in.
- **Заметка:** ADR `01-contact-center/adr/ADR-00x-orchestration-engine.md`.
- 💡 **Lead-угол:** типичный честный ответ — гибрид: n8n на краях (интеграции, которые меняет бизнес), durable-ядро в коде/Step Functions (деньги и данные клиентов).

#### День 18 (выходной) — .NET Aspire: граф AI-системы ⏱️ 3 ч
- **Цель:** собрать локальный «стенд» архитектуры, который запускается одной командой.
- **Термины:** AppHost, resources (`AddRedis`, `AddPostgres` + pgvector, `AddQdrant`, `AddContainer` для LiteLLM), service discovery, dashboard (OTel из коробки), AWS/Azure integrations для Aspire ⚠️.
- **Практика (150 мин):** AppHost: `gateway` (твой YARP PoC или LiteLLM-контейнер) + `rag-api` + `vector-db` + `redis` (semantic cache) + `worker` (SQS-заменитель: локальная очередь). Убедись, что в Aspire Dashboard видны трейсы от фронта через gateway до модели.
- **Заметка:** `Aspire AI stand.md`.
- 💡 **Lead-угол:** «склонировал — `dotnet run` — видишь всю систему с трейсами» сокращает онбординг нового разработчика с дней до часа.

### 🗓 Неделя 4 — Voice AI и AI Contact Center

#### День 19 — Голосовой AI-пайплайн ⏱️ 2.5 ч
- **Цель:** понимать архитектуру голосового агента и бюджет задержки.
- **Термины:** STT (ASR), TTS, cascaded pipeline (STT → LLM → TTS) vs **speech-to-speech** модели, VAD (voice activity detection), endpointing, barge-in (перебивание), streaming partial transcripts, latency budget, WebRTC vs телефония (SIP/PSTN), DTMF.
- **Теория (60 мин):** бюджет задержки каскада: endpointing 200–500 мс + STT final 100–300 + LLM TTFT 300–800 + TTS first audio 100–300 → легко 1.5 с, что для разговора уже «тормоза». Приёмы: стриминг на всех стадиях, короткие первые фразы («Секунду, проверяю заказ…»), speech-to-speech модели, filler-фразы во время tool calls. Speech-to-speech проще по задержке, но сложнее с контролем (guardrails, логирование, точный текст для аудита).
  ```mermaid
  sequenceDiagram
    participant C as Клиент (PSTN)
    participant T as Телефония / Connect
    participant S as STT
    participant A as Агент (LLM + tools)
    participant V as TTS
    C->>T: речь
    T->>S: аудиопоток
    S-->>A: partial / final transcript
    A->>A: tool call (CRM)
    A-->>V: текст по токенам
    V-->>T: аудио (стрим)
    T-->>C: ответ
  ```
- **Практика (60 мин):** таблица бюджета задержки для двух вариантов (каскад / speech-to-speech) с твоими целевыми числами из Дня 5.
- **Заметка:** `Voice AI pipeline.md`.
- 💡 **Lead-угол:** в голосе пользователь прощает неточность меньше, чем паузу. Архитектурные решения здесь сначала про латентность, потом про «умность».

#### День 20 — Amazon Connect + Nova Sonic и Azure-аналоги ⏱️ 2 ч
- **Цель:** знать managed-путь для контакт-центра на AWS и Azure.
- **Термины:** **Amazon Connect** (контакт-центр как сервис: flows, очереди, агенты-люди), Amazon Lex (боты, интенты), **agentic self-service** в Connect (с ноября 2025) со **speech-to-speech Amazon Nova Sonic** (регионы расширялись в 2026: Лондон, Франкфурт, Сеул, Сингапур — ⚠️ проверь твой регион и языки; иврит/русский — ⚠️ проверить), Contact Lens (аналитика звонков), Amazon Q in Connect ⚠️ (помощник оператора), сторонние STT/TTS (Deepgram, ElevenLabs) в Connect; Azure: Azure AI Speech, Voice Live API ⚠️, Azure Communication Services.
- **Теория (60 мин):** доки Connect по Nova Sonic speech-to-speech. Важно: Connect продолжает управлять flows, интентами и маршрутизацией — LLM-агент встроен **внутрь** детерминированного контура, а не заменяет его.
- **Практика (60 мин):** решение «Connect целиком / Connect + свой агент через Lambda/AgentCore / своя телефония + свой пайплайн» — таблица trade-off для заказчика из Израиля (язык, data residency, стоимость минуты).
- **Заметка:** `Contact center platforms.md`.
- 💡 **Lead-угол:** заказчику важнее всего handoff на человека с полным контекстом. Спроси о нём на discovery раньше, чем о модели.

#### День 21 — AI Contact Center: требования и back-of-envelope ⏱️ 2 ч
- **Цель:** зафиксировать вход дизайна.
- **Практика (110 мин):** в `01-contact-center/requirements.md`: каналы (голос, веб-чат, WhatsApp ⚠️), 10k обращений/день (из DoD мастер-плана), распределение по часам (пик = 15% дневного объёма за час), средняя длительность звонка 4 мин, доля автоматизации-цель 40%, языки (иврит, английский, русский), интеграции (CRM, биллинг, база знаний), регуляторика (запись звонков, Amendment 13, хранение). Back-of-envelope по [[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки|уроку 03 System Design]]: одновременные звонки в пик, TPM, объём транскриптов/мес, объём векторного индекса.
- **Заметка:** `01-contact-center/requirements.md` + расчёты.
- 💡 **Lead-угол:** выпиши допущения отдельным списком — на защите дизайна их оспаривают первыми, и это нормально.

#### День 22 — AI Contact Center: C4 и потоки данных ⏱️ 3 ч
- **Цель:** нарисовать систему на двух уровнях C4 и все потоки данных.
- **Практика (160 мин):** C4 L1 (клиент, оператор, супервизор, CRM, биллинг, провайдеры моделей) и L2: Connect/телефония, голосовой агент, чат-агент, **общий agent core** (одна логика для голоса и чата), MCP-серверы инструментов (CRM, заказы), RAG по базе знаний (Bedrock KB), gateway, пост-обработка (Step Functions), хранилища (DynamoDB — сессии, S3 — записи/транскрипты, OpenSearch/pgvector), observability. Data flow с пометками, где PII, где редакция, где граница доверия. Сценарий handoff: агент → оператор с summary и историей. По [[Архитектурное мышление и System Design — курс/05 — C4 model|уроку 05 System Design]].
- **Заметка:** `01-contact-center/c4/` + `data-flows.md`.
- 💡 **Lead-угол:** «один agent core для голоса и чата» — решение, которое экономит половину поддержки. Оформи его ADR.

#### День 23 — AI Contact Center: отказоустойчивость и деградация ⏱️ 2.5 ч
- **Цель:** спроектировать поведение при отказах моделей, инструментов и квот.
- **Термины:** degradation ladder, model fallback (другой регион / другая модель / другой провайдер), circuit breaker, timeout budget, «безопасный ответ», escalation to human, cross-region inference profile, chaos-тест.
- **Практика (120 мин):** лестница деградации: (1) основная модель → (2) резервная модель того же класса через cross-region inference → (3) модель меньшего класса только для простых интентов → (4) детерминированный IVR + перевод на оператора. Для каждой ступени: триггер, кто переключает (gateway / агент), что видит клиент. ADR на fallback и на таймауты tools. Связь: [[Distributed Systems Resilience — курс/00 — Оглавление|Distributed Systems Resilience]].
- **Заметка:** `01-contact-center/resilience.md` + ADR.
- 💡 **Lead-угол:** для бизнеса лучший fallback почти всегда человек, а не «модель похуже». Считай в стоимости и операторские минуты.

#### День 24 (выходной) — AI Contact Center: стоимость и финал пакета ⏱️ 3 ч
- **Цель:** закрыть Дизайн 1 с моделью стоимости.
- **Практика (160 мин):** модель стоимости на 10k обращений/день: минуты телефонии/Connect + speech (STT/TTS или speech-to-speech) + LLM-токены (с prompt caching) + RAG (эмбеддинги, OpenSearch/KB) + пост-обработка (batch) + хранение. Три сценария: пессимистичный / базовый / оптимистичный. Метрика — **стоимость на решённое обращение** против стоимости оператора. Инструменты и формулы — из **[[Трек — Amazon Bedrock (.NET Solution Architect)#🗓 Модуль 4 — Стоимость inference (Дни 17–20)|Модуля 4 Bedrock-трека]]** (пройди его Дни 17–19 до этого дня). Все цены — с датой.
- **Заметка:** `01-contact-center/cost/cost-model.xlsx` + `README.md` пакета.
- 💡 **Lead-угол:** заказчик покупает не «AI», а «−30% нагрузки на операторов при той же удовлетворённости». Последний слайд дизайна — именно об этом.

### 🗓 Неделя 5 — Модели, стоимость, Enterprise RAG, финал

#### День 25 — Fine-tuning, distillation, SLM: рамка решения ⏱️ 2.5 ч
- **Цель:** уметь обоснованно сказать «нет» или «да» дообучению.
- **Термины:** prompt engineering → RAG → fine-tuning (SFT) → **distillation** (учитель → ученик на синтетических ответах; Amazon Bedrock Model Distillation ⚠️), continued pre-training, LoRA/PEFT, **SLM** (small language model: Haiku-класс, open-weight 1–8B, on-device/edge), provisioned throughput для кастомных моделей, data readiness, eval-driven decision.
- **Теория (60 мин):** дерево решений: нужны **знания** → RAG; нужен **формат/стиль** → промпт + few-shot + structured outputs; нужна **дешёвая и быстрая узкая задача на большом объёме** (классификация интентов, извлечение полей) → distillation или SLM; нужна **приватность/офлайн/edge** → self-hosted SLM ([[Трек — Local LLM (Ollama & LM Studio)|Local LLM-трек]], линия Edge AI в Roadmap). Fine-tuning без golden set и baseline — запрещён.
- **Практика (75 мин):** для Contact Center: классификация интента (10k/день) — посчитай «Sonnet-класс через промпт» vs «Haiku-класс через промпт» vs «distilled/SLM» (стоимость обучения + хостинг + поддержка). ⚠️ доступность distillation и цены custom model hosting сверь в доках Bedrock.
- **Заметка:** `Finetune vs distill vs SLM.md` + ADR в пакет.
- 💡 **Lead-угол:** спрашивай «кто будет переобучать модель через полгода, когда появится новая базовая?». Дообучение — это вечный долг сопровождения.

#### День 26 — Модель стоимости AI-системы ⏱️ 2.5 ч
- **Цель:** сделать универсальный шаблон модели стоимости, переиспользуемый в любом пресейле.
- **Термины:** unit economics (cost per request / per conversation / per resolved case / per tenant), cost drivers (вход/выход токены, cache hit rate, доля дорогой модели, длина контекста RAG, число шагов агента), fixed vs variable, provisioned vs on-demand, FinOps для AI, showback/chargeback.
- **Теория (45 мин):** повтори Bedrock М4 (Дни 17–19) и [[Evals и LLMOps — курс/00 — Оглавление|Evals-курс]], урок 11 (cost и latency engineering). Главный риск — **агенты**: стоимость = шаги × контекст, контекст растёт с каждым шагом.
- **Практика (90 мин):** шаблон `templates/cost-model.xlsx`: входы (объём, распределение задач, токены на шаг, шаги, cache hit, цены с датой) → помесячная стоимость → чувствительность (что будет при +50% длины контекста, при cache hit 0%). Прогони на трёх дизайнах.
- **Заметка:** `AI cost model.md` — формулы и чувствительность.
- 💡 **Lead-угол:** покажи заказчику диапазон и драйверы, а не одно число. Одно число запоминают и потом предъявляют.

#### День 27 — Дизайн 2: Enterprise RAG Platform ⏱️ 3 ч
- **Цель:** спроектировать RAG не как приложение, а как платформу для многих команд/клиентов.
- **Термины:** multi-tenant ingestion, per-tenant index vs shared index + metadata filter, **ACL-aware retrieval** (фильтр по правам пользователя на этапе поиска, а не после генерации), document-level security, freshness SLA, re-embedding при смене модели (blue/green индекс), eval per tenant, self-service onboarding источников.
- **Практика (160 мин):** в `02-rag-platform/`: требования (20 тенантов, 2M документов, права из Entra ID/Cognito), C4 L1–L2 (connectors → ingestion pipeline → index → retrieval API → generation API через gateway → eval service), ADR: «Bedrock KB vs свой пайплайн на OpenSearch/pgvector» (опирайся на Этап 2 День 22), «изоляция тенантов», «смена модели эмбеддингов без простоя». Сверь с [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]], урок 12 (Kata — RAG platform): не дублируй, а углубляй.
- **Заметка:** `02-rag-platform/README.md`.
- 💡 **Lead-угол:** главный enterprise-вопрос к RAG — «увидит ли стажёр документ из совета директоров?». Если ответ «модель не скажет» — дизайн не прошёл.

#### День 28 (выходной) — Финал: ревью пакета, mock-интервью, ретро ⏱️ 3 ч
- **Цель:** закрыть Этап 4 по DoD.
- **Практика (120 мин):** самостоятельный architecture review трёх дизайнов по чек-листу: сценарии качества есть и измеримы; C4 L1–L2 + data flows; ≥ 4 ADR на дизайн с «как поймём, что ошиблись»; модель стоимости с датой цен; лестница деградации; PII и границы доверия помечены (вход в [[Этап 5 — AI Security]]). Попроси Claude сыграть роль скептичного CTO заказчика и раскритиковать Contact Center — запиши 10 вопросов и ответы.
- **Самопроверка (40 мин):** mock-интервью «AI system design»: «Спроектируй AI-ассистента поддержки для e-commerce на 1M пользователей» за 45 минут по методу из [[Архитектурное мышление и System Design — курс/04 — Метод System Design|урока 04 System Design]].
- **Заметка:** `Stage 4 retro.md` — что освоено, что идёт в Этап 5 (угрозы) и Этап 6 (прод).
- 💡 **Lead-угол:** опубликуй облегчённую версию LLM Gateway-дизайна в LinkedIn/блоге: «как мы бы ввели единый шлюз к моделям в агентстве». Это сразу позиционирует тебя как архитектора, а не разработчика.

> [!success] Чек-лист завершения Этапа 4
> - [ ] Нед.1: слои AI-системы, reference architectures, состояние/память, 8 сценариев качества, репозиторий `ai-architecture-pack` + ADR-001
> - [ ] Нед.2: шлюзы сравнены, YARP-PoC с квотами в токенах, роутинг измерен eval'ом, три уровня кэша, **Дизайн 3 — LLM Gateway**
> - [ ] Нед.3: sync/async, Step Functions + EventBridge/SQS, Durable Functions, n8n 11–12 + ADR движка, Aspire-стенд
> - [ ] Нед.4: голосовой пайплайн и бюджет задержки, Connect/Nova Sonic vs Azure, **Дизайн 1 — AI Contact Center** (C4 + data flows + деградация + стоимость на 10k/день)
> - [ ] Нед.5: ADR «fine-tune / distill / SLM», шаблон модели стоимости, **Дизайн 2 — Enterprise RAG Platform**, review + mock-интервью
> - [ ] Bedrock-трек М4 пройден; пакет запушен в GitHub, README читается за 5 минут

## Ресурсы
- **AWS:** Well-Architected Generative AI Lens; AWS Prescriptive Guidance (GenAI); доки Step Functions (интеграция с Bedrock), EventBridge, Amazon Connect (Nova Sonic speech-to-speech), Bedrock Intelligent Prompt Routing, Model Distillation.
- **Azure:** Azure Architecture Center (baseline chat на Foundry), API Management — *GenAI gateway capabilities* и `llm-token-limit`, Durable Functions, Azure AI Speech.
- **Шлюзы:** docs.litellm.ai, portkey.ai/docs, Kong AI Gateway docs.
- **Книги/статьи:** Chip Huyen — *AI Engineering* (главы про архитектуру и стоимость); Anthropic — *Building effective agents*.
- **Свои курсы:** [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]], [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n]], [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]], [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA]], [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]].

> Факты (APIM `llm-token-limit`, Connect + Nova Sonic, Intelligent Prompt Routing GA 2025, AgentCore) сверены 2026-12-18 по learn.microsoft.com и aws.amazon.com «What's New». Остальное, помеченное ⚠️, — проверить перед прохождением.
