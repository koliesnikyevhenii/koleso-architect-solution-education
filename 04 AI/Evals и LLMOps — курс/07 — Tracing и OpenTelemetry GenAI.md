[[06 — Agent и trajectory evals|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Prompt и model version management]]

# Урок 7 — Tracing и OpenTelemetry GenAI

> [!summary] Коротко
> В проде вопрос «почему бот так ответил?» решается только **трейсом**: какой запрос пришёл, что нашёл retriever, какой промпт (и его версия) ушёл в модель, сколько токенов, сколько из них из кэша, какие tools вызывались, сколько это стоило и заняло. OpenTelemetry описывает это **GenAI semantic conventions** (`gen_ai.*`): span на каждый вызов модели (`chat {model}`), на tool (`execute_tool`), на агента (`invoke_agent`), метрики токенов и длительности, событие `gen_ai.evaluation.result` для оценок. В .NET это даёт `UseOpenTelemetry()` в пайплайне MEAI; смотреть — в Aspire Dashboard локально, в Langfuse / Arize Phoenix как LLM-ориентированных бэкендах, или в CloudWatch/X-Ray / Application Insights.

## Цель

Инструментировать EvalLab так, чтобы каждый `/ask` и `/agent` давал полный трейс с retrieval, вызовами Claude, tools, токенами, кэшем и версией промпта; отправлять трейсы в Aspire Dashboard и в LLM-observability бэкенд; понимать, что из контента писать в трейсы нельзя.

## Термины

- **GenAI semantic conventions** — стандартные имена атрибутов/спанов/метрик OTel для вызовов моделей и агентов. Статус — **Development** (могут меняться), живут в репозитории `open-telemetry/semantic-conventions-genai`.
- **Inference span** — span вызова модели; имя `{gen_ai.operation.name} {gen_ai.request.model}`, например `chat claude-sonnet-5-5`.
- **`gen_ai.operation.name`** — `chat`, `generate_content`, `embeddings`, `execute_tool`, `invoke_agent` и др.
- **`gen_ai.provider.name`** — провайдер (`anthropic`, `aws.bedrock`, …).
- **Usage-атрибуты** — `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens`, `gen_ai.usage.reasoning.output_tokens`.
- **Content capture** — opt-in атрибуты `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`, `gen_ai.tool.definitions` (содержимое промптов/ответов — потенциально PII).
- **`gen_ai.prompt.name` / `gen_ai.prompt.version`** — имя и версия промпта из реестра (урок 8).
- **`gen_ai.evaluation.result`** — событие с результатом оценки (`gen_ai.evaluation.name`, `.score.value`, `.score.label`, `.explanation`), привязанное к span оцениваемого вызова.

## Теория

### Анатомия трейса `/ask`

```mermaid
flowchart TB
    A["POST /ask<br/>(ASP.NET Core span)"] --> B["rag.retrieve<br/>свой span: k, culture, hits"]
    B --> B1["embeddings voyage/titan<br/>gen_ai.operation.name=embeddings"]
    B --> B2["pgvector query<br/>(Npgsql span)"]
    A --> C["chat claude-sonnet-5-5<br/>input/output tokens, cache_read,<br/>prompt.name=rag-answer, prompt.version=7"]
    A --> D["rag.postprocess<br/>citations, abstained"]
    C -. "событие" .-> E["gen_ai.evaluation.result<br/>faithfulness=pass (online judge)"]
```

### Ключевые атрибуты (сверено 2026-12-18)

| Атрибут | Пример | Зачем |
|---|---|---|
| `gen_ai.operation.name` | `chat` | Тип операции |
| `gen_ai.provider.name` | `anthropic` | Провайдер (раньше был `gen_ai.system` — старые библиотеки ещё пишут его ⚠️) |
| `gen_ai.request.model` / `gen_ai.response.model` | `claude-sonnet-5-5` | Запрошенная и фактическая модель (важно при fallback) |
| `gen_ai.usage.input_tokens` | 6120 | Все входные токены, включая кэшированные |
| `gen_ai.usage.cache_read.input_tokens` | 5400 | Сколько прочитано из prompt cache |
| `gen_ai.usage.cache_write.input_tokens` | 0 | Сколько записано в кэш |
| `gen_ai.usage.output_tokens` | 310 | Выход (включая reasoning) |
| `gen_ai.response.finish_reasons` | `["end_turn"]` | Обрезки (`max_tokens`), отказы |
| `gen_ai.conversation.id` | `c-81f…` | Склейка многоходовых диалогов |
| `gen_ai.prompt.name` / `.version` | `rag-answer` / `7` | Связь трейса с версией промпта |
| `gen_ai.tool.name`, `gen_ai.tool.call.id` | `GetPage` | На `execute_tool` span |

Метрики в новом репозитории называются `gen_ai.client.inference.duration`, `gen_ai.client.inference.usage.input_tokens`, `…cache_read.input_tokens`, `gen_ai.client.inference.time_to_first_chunk` и т.д. Многие библиотеки (включая, вероятно, MEAI) пока эмитят прежние `gen_ai.client.operation.duration` и `gen_ai.client.token.usage` ⚠️ — проверь, что реально приходит, прежде чем строить дашборды.

### Где смотреть

| Бэкенд | Сильные стороны | Когда |
|---|---|---|
| **Aspire Dashboard** | Ноль настройки в dev, OTLP из коробки; в новых версиях — просмотр GenAI-вызовов ⚠️ | Локальная разработка, демо |
| **Langfuse** (OSS / cloud) | LLM-ориентированный UI: трейсы, промпты, датасеты, оценки, стоимость; приём OTLP ⚠️ | Команда AI-продукта, self-host у заказчика |
| **Arize Phoenix** (OSS) | Трейсы + evals + эксперименты, OTLP/OpenInference ⚠️ | Исследование качества, локально |
| **CloudWatch + X-Ray / ADOT** | AWS-стандарт, алерты, единый стек с инфраструктурой | Прод на AWS (приоритет плана) |
| **Application Insights** | Azure-стандарт | Прод заказчиков на Azure App Service |

Правильная архитектура — **OTel Collector** в середине: приложение шлёт OTLP в коллектор, коллектор раздаёт в нужные бэкенды и **фильтрует** чувствительные атрибуты.

### Контент в трейсах: PII и деньги

- Промпты и ответы содержат вопросы пользователей (PII) и контент заказчика. По умолчанию **не пиши** `gen_ai.input.messages`/`output.messages` в общий бэкенд.
- Варианты: content capture только в dev; в проде — в отдельный бэкенд с ограниченным доступом и TTL; редактирование PII в коллекторе (processor); семплирование.
- Объём: RAG-промпт на 8k токенов в каждом span — это гигабайты в день и счёт за хранилище. Есть `*_ref`-атрибуты для ссылки на внешнее хранилище содержимого ⚠️.

## Практика

Пайплайн MEAI с OTel (шаг `UseOpenTelemetry` — из Этапа 1 плана; здесь — в проде):

```csharp
builder.Services.AddChatClient(sp =>
        new AnthropicClient().AsIChatClient(builder.Configuration["Rag:Model"] ?? "claude-sonnet-5-5"))
    .UseFunctionInvocation()
    .UseOpenTelemetry(sourceName: "EvalLab", configure: c =>
        c.EnableSensitiveData = builder.Environment.IsDevelopment());   // контент — только в dev

builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("umbracorag-api"))
    .WithTracing(t => t
        .AddSource("EvalLab", "EvalLab.Rag")
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation()
        .AddNpgsql())                          // ⚠️ пакет Npgsql.OpenTelemetry
    .WithMetrics(m => m
        .AddMeter("EvalLab", "EvalLab.Rag")
        .AddAspNetCoreInstrumentation())
    .UseOtlpExporter();                        // OTEL_EXPORTER_OTLP_ENDPOINT → Aspire / Collector
```

Свой span retrieval и атрибуты версии промпта:

```csharp
public sealed class RagService(IChatClient chat, IRetriever retriever, IPromptRegistry prompts) : IRagService
{
    static readonly ActivitySource Src = new("EvalLab.Rag");

    public async Task<RagAnswer> AskAsync(string q, string culture, CancellationToken ct)
    {
        IReadOnlyList<RetrievedChunk> chunks;
        using (var act = Src.StartActivity("rag.retrieve"))
        {
            chunks = await retriever.SearchAsync(q, culture, k: 6, ct);
            act?.SetTag("rag.k", 6);
            act?.SetTag("rag.culture", culture);
            act?.SetTag("rag.top_score", chunks.FirstOrDefault()?.Score);
            act?.SetTag("rag.content_keys", string.Join(",", chunks.Select(c => c.ContentKey)));
        }

        var prompt = await prompts.GetAsync("rag-answer", label: "production", ct);   // урок 8
        Activity.Current?.SetTag("gen_ai.prompt.name", prompt.Name);
        Activity.Current?.SetTag("gen_ai.prompt.version", prompt.Version.ToString());
        // ⚠️ атрибут лучше ставить на inference span; MEAI его не знает — альтернативы: Baggage + processor,
        //    или свой DelegatingChatClient, который проставляет теги на Activity.Current внутри вызова.

        var res = await chat.GetResponseAsync(prompt.Render(q, chunks), cancellationToken: ct);
        return Map(res, chunks);
    }
}
```

`DelegatingChatClient`, добавляющий версию промпта и стоимость на inference span:

```csharp
public sealed class PromptTagChatClient(IChatClient inner, PriceTable prices) : DelegatingChatClient(inner)
{
    public override async Task<ChatResponse> GetResponseAsync(IEnumerable<ChatMessage> messages,
        ChatOptions? options = null, CancellationToken ct = default)
    {
        var res = await base.GetResponseAsync(messages, options, ct);
        if (Activity.Current is { } a)
        {
            if (options?.AdditionalProperties?.TryGetValue("prompt.version", out var v) == true)
                a.SetTag("gen_ai.prompt.version", v);
            a.SetTag("evallab.cost_usd", (double)prices.Cost(res.ModelId ?? "unknown", res.Usage));
        }
        return res;
    }
}
// Порядок в builder: .UseOpenTelemetry() снаружи, .Use(inner => new PromptTagChatClient(inner, prices)) внутри,
// чтобы Activity.Current был span'ом вызова модели. ⚠️ проверить фактический порядок в трейсе.
```

Отправка в Langfuse через Collector (фрагмент конфигурации коллектора):

```yaml
exporters:
  otlphttp/langfuse:
    endpoint: https://cloud.langfuse.com/api/public/otel      # ⚠️ сверить с docs Langfuse; для self-host — свой URL
    headers:
      Authorization: "Basic ${env:LANGFUSE_BASIC_AUTH}"        # base64(public_key:secret_key)
processors:
  attributes/strip-content:
    actions:
      - { key: gen_ai.input.messages,  action: delete }
      - { key: gen_ai.output.messages, action: delete }
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [attributes/strip-content, batch]
      exporters: [otlphttp/langfuse, otlp/aspire]
```

Локально в AppHost Aspire трейсы видны в дашборде без настройки; ⚠️ версия Aspire с GenAI-визуализацией — проверить в release notes.

## Грабли

> [!warning] Сырые промпты в общий APM
> Включённый `EnableSensitiveData` в проде = вопросы пользователей и контент заказчика у всех, у кого есть доступ к APM, с ретеншном APM. Контент — только по решению и в отдельный защищённый бэкенд.

> [!warning] Дашборды на «плавающих» именах
> GenAI-конвенции в статусе Development; имена атрибутов и метрик уже менялись (`gen_ai.system` → `gen_ai.provider.name`, метрики переименованы). Фиксируй версию конвенций в коллекторе/дашбордах, проверяй после обновлений пакетов.

> [!warning] Нет `response.model`
> При server-side fallback или алиасах фактическая модель может отличаться от запрошенной. Без `gen_ai.response.model` ты не поймёшь, почему качество «прыгнуло».

> [!warning] Retrieval без спана
> Трейс «один большой chat span на 4 секунды» не скажет, что 2.5 секунды ушло на embeddings и pgvector. Свой span на каждый этап RAG.

> [!warning] Семплирование head-based 1%
> Редкие плохие ответы и дорогие агентные сессии не попадут в выборку. Tail sampling в коллекторе: 100% ошибок, медленных и дорогих (`evallab.cost_usd > X`) трейсов.

## 💡 Архитектор-угол

Для заказчика AI-observability — это ответ на три вопроса аудита: **«что модель видела, что ответила, сколько стоило»**. Зафиксируй в ADR: какие атрибуты собираются всегда (токены, модель, версия промпта, стоимость, retrieval keys), какие — только с согласия (контент), где хранятся, сколько живут, кто имеет доступ, как удаляются по запросу (GDPR/закон о защите приватности Израиля). Один коллектор с политиками фильтрации — точка контроля, которую принимает security заказчика. Базу наблюдаемости бери из [[Observability]] и [[Distributed Systems Resilience — курс/13 — Observability и OpenTelemetry для отказов|урока 13 Resilience-курса]], GenAI-слой — надстройка.

## Самопроверка

> [!question]- Как называется span вызова модели по конвенциям и что в нём главное?
> `{gen_ai.operation.name} {gen_ai.request.model}`, например `chat claude-sonnet-5-5`. Главное: provider, request/response model, usage (input/output/cache_read/cache_write), finish_reasons, conversation id.

> [!question]- Зачем отдельно `cache_read.input_tokens`, если есть `input_tokens`?
> Кэшированные токены стоят в разы дешевле; без разбивки нельзя посчитать реальную стоимость и hit rate prompt caching (урок 11).

> [!question]- Почему content capture по умолчанию выключен?
> Промпты и ответы содержат PII и контент заказчика, увеличивают объём хранения. Включается осознанно: dev, отдельный бэкенд, редактирование PII, TTL.

> [!question]- Как связать трейс с версией промпта и с оценкой судьи?
> Атрибуты `gen_ai.prompt.name`/`gen_ai.prompt.version` на inference span; оценка — событие `gen_ai.evaluation.result`, привязанное к этому span (или через `gen_ai.response.id`).

> [!question]- Зачем OTel Collector, если можно слать прямо в Langfuse?
> Единая точка маршрутизации в несколько бэкендов, фильтрация/редактирование чувствительных атрибутов, tail sampling, смена бэкенда без передеплоя приложения.

## Задание

- [ ] Подключить `UseOpenTelemetry` + OTLP-экспорт, свой span `rag.retrieve`, увидеть полный трейс `/ask` в Aspire Dashboard.
- [ ] Реализовать `PromptTagChatClient` (версия промпта + стоимость на inference span), проверить порядок в трейсе.
- [ ] Поднять Langfuse или Phoenix в Docker, настроить Collector с удалением content-атрибутов и отправкой в оба бэкенда.
- [ ] Включить tail sampling: 100% трейсов с ошибкой, `duration > 5s` или `evallab.cost_usd > 0.05`.
- [ ] Записать в `docs/adr/0003-ai-telemetry.md`: что собираем, где храним, retention, доступ.
