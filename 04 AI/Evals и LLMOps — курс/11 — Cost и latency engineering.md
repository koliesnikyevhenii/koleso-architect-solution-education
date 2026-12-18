[[10 — Online-мониторинг, drift и feedback loops|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Практикум и итоговый тест]]

# Урок 11 — Cost и latency engineering

> [!summary] Коротко
> Стоимость и латентность LLM-системы — такие же NFR, как p95 API, и оптимизируются **под контролем evals**: любая экономия, не подтверждённая golden set, — это скрытая деградация качества. Рычаги по порядку «бесплатности»: **prompt caching** (стабильный префикс читается в разы дешевле и быстрее), **гигиена токенов** (меньше и точнее контекста, разумный `max_tokens`), **Batches** для всего несрочного (−50%), **effort** и **model routing** (Haiku / Sonnet / Opus по сложности), **token budgets** на запрос и задачу. Измеряй **cost per successful task** и p95/TTFT по трейсам до и после.

## Цель

Уметь посчитать экономику EvalLab, применить prompt caching, Batches, routing и бюджеты через `Microsoft.Extensions.AI` и пакет `Anthropic`, и доказать evals'ами, что качество не упало.

## Термины

- **Prompt caching** — провайдер кэширует префикс запроса (tools → system → messages); повторный запрос с тем же префиксом читает его дешевле и быстрее.
- **Cache write / cache read** — запись префикса (дороже обычного input) / чтение (значительно дешевле).
- **TTL** — время жизни записи кэша: 5 минут (по умолчанию) или 1 час.
- **Message Batches** — асинхронная обработка пакета запросов (результаты в течение суток) со скидкой 50%.
- **Effort** — параметр Claude, управляющий глубиной размышлений и расходом токенов (`low` … `max`).
- **Model routing / cascade** — выбор модели по сложности запроса (дешёвая модель для простых, сильная для сложных).
- **TTFT** — time to first token; главное для воспринимаемой скорости чата (стриминг).
- **Token budget** — лимит токенов/денег на запрос, задачу, пользователя, тенанта.

## Теория

### Цены и множители (сверено 2026-12-18, первый канал Anthropic; на Bedrock — свои цены)

| Модель | ID | Input $/MTok | Output $/MTok | Cache read $/MTok |
|---|---|---|---|---|
| Claude Fable 5.2 | `claude-fable-5-2` | 8 | 40 | 0.20 |
| Claude Opus 5.5 | `claude-opus-5-5` | 4 | 20 | 0.20 |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | 2 | 10 | 0.10 |
| Claude Haiku 5.5 | `claude-haiku-5-5` | 0.10 (до 100K промпта) | 0.50 | ⚠️ сверить |

- Запись в кэш: **1.25×** input для TTL 5 мин, **2×** для 1 ч. Чтение — в разы дешевле (на Opus/Sonnet 5.5 ≈ 0.05× input).
- Минимальный кэшируемый префикс на моделях Claude 5 — **512 токенов** (короче — молча не кэшируется).
- **Batches −50%** на все токены, включая cache read/write — скидки складываются.
- Цены и модели меняются — держи их в конфигурации с датой (`PriceTable`), не в коде. На AWS сверяй страницу Bedrock pricing (Модуль 4 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]).

### Экономика одного запроса RAG (пример)

Системный промпт + инструкции цитирования ≈ 1 500 токенов, контекст 6 чанков ≈ 4 000, вопрос 50, ответ 300. Sonnet 5.5:

| Вариант | Расчёт | $/запрос |
|---|---|---|
| Без кэша | 5 550 × $2/M + 300 × $10/M | ≈ 0.0141 |
| Кэш системного префикса (1 500 читается) | 1 500 × $0.10/M + 4 050 × $2/M + 300 × $10/M | ≈ 0.0113 |
| Haiku 5.5 без кэша | 5 550 × $0.10/M + 300 × $0.50/M | ≈ 0.0007 |

Вывод: в RAG основная масса — **переменный контекст**, его кэш не спасает; эффект дают меньше/точнее чанки (reranker → k = 4 вместо 8), лаконичные инструкции и **выбор модели**. Для агентов и длинных диалогов, где история растёт и повторяется, кэш даёт кратную экономию и снижает TTFT.

### Рычаги в порядке применения

```mermaid
flowchart TB
    A["1. Измерить: usage и $ по трейсам,<br/>cost per successful task, p95, TTFT"] --> B["2. Prompt caching:<br/>стабильный префикс, breakpoints"]
    B --> C["3. Гигиена токенов:<br/>k чанков, длина инструкций,<br/>max_tokens, формат ответа"]
    C --> D["4. Batches для несрочного:<br/>evals, online-judge, индексация, отчёты"]
    D --> E["5. Effort и модель:<br/>сначала та же модель с меньшим effort,<br/>потом routing Haiku/Sonnet/Opus"]
    E --> F["6. Бюджеты и лимиты:<br/>на запрос, задачу, тенанта"]
    F --> G["Каждый шаг — через golden set<br/>и gate урока 9"]
```

### Prompt caching правильно

- Порядок рендера: **tools → system → messages**. Всё стабильное — в начале, переменное — после последнего breakpoint. Любой изменённый байт в префиксе (дата в system prompt, неотсортированный JSON tools) **инвалидирует** всё после него.
- До 4 breakpoints на запрос; есть автоматическое кэширование верхнего уровня.
- Проверка — `usage.cache_read_input_tokens` / атрибут `gen_ai.usage.cache_read.input_tokens` в трейсах (урок 7). Ноль на повторных запросах = «тихий инвалидатор».
- Кэш изолирован по модели и workspace: routing между моделями **делит** кэш — это скрытая цена каскада.

### Routing и effort

Сначала проверь самый простой вариант — **та же модель с меньшим effort** (у Sonnet 5.5 `low` для чата часто держит качество), и только потом каскад. Каскад: дешёвый классификатор (Haiku) определяет сложность/тип → простые FAQ на Haiku, сложные сравнения на Sonnet, редкие «экспертные» на Opus. Решение принимается **по evals на срезах**: если Haiku держит faithfulness ≥ порога на срезе `faq-easy`, этот срез идёт на Haiku.

### Латентность

- **Стриминг** — TTFT важнее полного времени для чата.
- Кэш префикса снижает TTFT на длинных промптах.
- Параллелизм: embeddings + keyword search одновременно; tools агента — параллельные вызовы.
- Меньше output: формат «кратко + ссылки», разумный `max_tokens`.
- Fast mode (Opus 5.5, $8/$40, до 2.5× выше скорость вывода) — платный рычаг для премиальных сценариев ⚠️ доступность по платформам.
- Resilience: timeouts и fallback по [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience-курсу]]; 429 → backoff с `retry-after`.

## Практика

Prompt caching через MEAI-адаптер `Anthropic` (расширение `WithCacheControl` на `AIContent` работает только с клиентом из `AsIChatClient`):

```csharp
using Anthropic;
using Microsoft.Extensions.AI;

var system = new ChatMessage(ChatRole.System,
[
    new TextContent(staticInstructions)            // ≥ 512 токенов, без дат и ID
        .WithCacheControl(Ttl.Ttl5m)               // ⚠️ имя enum-значения Ttl — сверить в SDK
]);

var messages = new List<ChatMessage> { system, new(ChatRole.User, $"<context>{ctx}</context>\n{question}") };
var res = await chat.GetResponseAsync(messages, new ChatOptions { MaxOutputTokens = 800 }, ct);

// проверка попадания в кэш
var cached = res.Usage?.CachedInputTokenCount;     // ⚠️ имя свойства UsageDetails в вашей версии MEAI
```

Учёт стоимости по usage (с учётом кэша и Batches):

```csharp
public sealed record ModelPrice(decimal InputPerM, decimal OutputPerM, decimal CacheReadPerM, DateOnly CheckedAt);

public sealed class PriceTable(IReadOnlyDictionary<string, ModelPrice> prices)
{
    public decimal Cost(string model, UsageDetails? u, bool batch = false, bool ttl1h = false)
    {
        if (u is null || !prices.TryGetValue(model, out var p)) return 0;
        long cacheRead  = u.CachedInputTokenCount ?? 0;                                    // ⚠️ имена свойств
        long cacheWrite = u.AdditionalCounts?.GetValueOrDefault("cache_creation_input_tokens") ?? 0;
        long input      = (u.InputTokenCount ?? 0) - cacheRead - cacheWrite;

        decimal cost = input * p.InputPerM / 1_000_000m
                     + cacheWrite * p.InputPerM * (ttl1h ? 2m : 1.25m) / 1_000_000m
                     + cacheRead * p.CacheReadPerM / 1_000_000m
                     + (u.OutputTokenCount ?? 0) * p.OutputPerM / 1_000_000m;
        return batch ? cost * 0.5m : cost;
    }
}
```

Router по срезам с решением из evals (конфигурация, а не if-ы в коде):

```csharp
public sealed class ModelRouter(IChatClient haikuClassifier, IOptionsMonitor<RoutingOptions> opts)
{
    public async Task<string> PickModelAsync(string question, CancellationToken ct)
    {
        var cls = await haikuClassifier.GetResponseAsync<QuestionClass>(
            $"Classify: faq_simple | compare | policy_legal | other.\nQ: {question}", cancellationToken: ct);
        // RoutingOptions из appsettings: { "faq_simple": "claude-haiku-5-5", "compare": "claude-sonnet-5-5",
        //   "policy_legal": "claude-opus-5-5", "other": "claude-sonnet-5-5" } — каждая строка подтверждена evals среза
        return opts.CurrentValue.Map.GetValueOrDefault(cls.Result.Kind, "claude-sonnet-5-5");
    }
}
```

Бюджет на тенанта (Umbraco-мультисайт: несколько сайтов заказчиков на одном RAG-сервисе):

```csharp
public sealed class TenantBudgetChatClient(IChatClient inner, ITenantContext tenant, IBudgetStore store, PriceTable prices)
    : DelegatingChatClient(inner)
{
    public override async Task<ChatResponse> GetResponseAsync(IEnumerable<ChatMessage> m, ChatOptions? o = null, CancellationToken ct = default)
    {
        if (await store.SpentTodayAsync(tenant.Id, ct) >= tenant.DailyBudgetUsd)
            throw new BudgetExceededException(tenant.Id);               // → деградация: поиск без генерации
        var res = await base.GetResponseAsync(m, o, ct);
        await store.AddAsync(tenant.Id, prices.Cost(res.ModelId ?? o?.ModelId ?? "", res.Usage), ct);
        return res;
    }
}
```

Batches для nightly evals и online-судьи — через официальный SDK (не через `IChatClient`): `client.Messages.Batches.Create(...)` ⚠️ точные имена C#-типов — по README `anthropic-sdk-csharp` (раздел batches); результаты приходят в произвольном порядке — сопоставлять по `custom_id`.

## Грабли

> [!warning] Оптимизация без evals
> «Перевели всё на Haiku, сэкономили 90%» — и через месяц жалобы на выдумки. Каждый рычаг из таблицы проходит gate урока 9 на соответствующих срезах.

> [!warning] Тихий инвалидатор кэша
> `DateTime.Now` в системном промпте, случайный порядок tools, ID запроса в начале — и `cache_read` всегда 0, а ты платишь 1.25× за запись каждый раз. Проверяй hit rate по трейсам.

> [!warning] Cost per request вместо cost per task
> Дешёвая модель, которая чаще ошибается, порождает повторные вопросы, ретраи и эскалации к людям. Считай стоимость решённой задачи (урок 6).

> [!warning] Каскад «на всякий случай»
> Три модели — три кэша, сложность отладки, классификатор сам стоит денег и ошибается. Сначала — одна модель с подобранным effort; каскад — только если evals показывают выигрыш.

> [!warning] Batches для синхронного пользователя
> Результат до 24 ч. Только несрочное: evals, online-judge, индексация, отчёты, генерация синтетики.

## 💡 Архитектор-угол

В любом AI-предложении заказчику должен быть раздел **«Экономика»**: стоимость на 1 000 вопросов при текущей конфигурации, прогноз на месяц по трафику, какие рычаги уже применены, и **бюджетные ограничители** (дневной лимит на тенанта, деградация до «поиска без генерации» при превышении). Числа берутся не из прайс-листа, а из трейсов EvalLab на golden set — это и есть разница между «оценкой на глаз» и архитектурной оценкой. Для AWS-заказчиков тот же расчёт делай по ценам Bedrock и с учётом Provisioned Throughput/batch inference (Модуль 4 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]).

## Самопроверка

> [!question]- Почему prompt caching мало помогает классическому RAG и сильно — агентам?
> В RAG большая часть промпта — переменный контекст чанков, который не повторяется между вопросами; кэшируется только системная часть. У агентов и диалогов растущая история повторяется на каждом шаге, и её префикс читается из кэша.

> [!question]- Что значит `cache_read_input_tokens = 0` на повторных запросах?
> Префикс меняется (дата/ID в начале, порядок tools), он короче минимума кэшируемого, или запросы идут в разные модели/workspace. Нужно найти «тихий инвалидатор».

> [!question]- Почему перед каскадом моделей стоит попробовать меньший effort?
> Одна модель — один кэш, проще эксплуатация; меньший effort часто держит качество на простых запросах. Каскад добавляет классификатор, ошибки маршрутизации и делит кэш.

> [!question]- Какие задачи EvalLab стоит отправлять через Batches?
> Nightly evals, online-судью по семплу, генерацию синтетики, переиндексацию/обогащение контента, отчёты качества — всё, что не ждёт пользователь.

> [!question]- Как защитить мультитенантный сервис от взрыва расходов?
> Учёт стоимости по usage на тенанта, дневные/месячные бюджеты, деградация при превышении (поиск без генерации, более дешёвая модель), алерты по $/час из трейсов.

## Задание

- [ ] Реализовать `PriceTable` (цены в `appsettings` с датой проверки) и атрибут `evallab.cost_usd` в трейсах.
- [ ] Включить prompt caching системного префикса, проверить hit rate в трейсах на 50 запросах.
- [ ] Эксперимент на golden set: Sonnet 5.5 effort `medium` vs `low` vs Haiku 5.5 — таблица faithfulness/correctness/cost/p95 по срезам; решение по routing в ADR.
- [ ] Перевести nightly evals (урок 9) на Message Batches и сравнить стоимость прогона.
- [ ] Добавить `TenantBudgetChatClient` с деградацией и тестом на превышение бюджета.
