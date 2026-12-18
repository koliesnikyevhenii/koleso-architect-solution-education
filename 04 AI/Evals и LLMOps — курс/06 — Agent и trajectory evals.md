[[05 — RAG-метрики|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Tracing и OpenTelemetry GenAI]]

# Урок 6 — Agent и trajectory evals

> [!summary] Коротко
> Агент — это цикл «модель решает → вызывает tool → читает результат → снова решает». Оценивать только финальный ответ мало: агент может прийти к верному ответу за 14 вызовов и $0.90 вместо 3 вызовов и $0.06, или верно ответить, по пути удалив не тот черновик. Поэтому агентные evals смотрят на три уровня: **результат** (task success — проверка конечного состояния), **траектория** (правильные tools, аргументы, порядок, отсутствие опасных действий), **эффективность** (шаги, токены, **cost per task**, латентность). И из-за недетерминизма — на **надёжность**: pass^k.

## Цель

Научиться строить eval-набор для агента: задачи с проверяемым конечным состоянием, проверки траектории (детерминированные и судьёй), метрики эффективности и надёжности; применить это к агенту EvalLab с tools над контентом Umbraco.

## Термины

- **Trajectory** — упорядоченный список шагов: сообщения модели, `FunctionCallContent` (tool + аргументы), `FunctionResultContent`.
- **Task success** — достигнуто ли целевое конечное состояние (ответ верен, тикет создан с нужными полями, черновик страницы создан).
- **Outcome-based vs process-based** — оцениваем результат / оцениваем путь.
- **Tool-call correctness** — нужный tool, валидные аргументы, нет лишних/опасных вызовов.
- **Pass@k** — хотя бы одна из k попыток успешна (потенциал). **Pass^k** — все k успешны (надёжность; важнее для прода).
- **Cost per task** — суммарная стоимость всех вызовов модели (+ tools) на одну успешно решённую задачу.
- **Guardrail violation** — вызов запрещённого tool, выход за scope, действие без подтверждения.

## Теория

### Три уровня оценки

```mermaid
flowchart TB
    T["Задача агенту"] --> L["Agent loop<br/>Claude + tools"]
    L --> S["Конечное состояние<br/>(ответ, тикет, черновик)"]
    L --> TR["Траектория<br/>tool calls + результаты"]
    L --> U["Usage<br/>токены, время, $"]
    S --> O["Outcome: task success<br/>код-проверка состояния"]
    TR --> P["Process: correct tools,<br/>аргументы, запреты, порядок"]
    U --> E["Efficiency: шаги, cost per task,<br/>p95 латентности"]
    O & P & E --> R["Отчёт + pass^k"]
```

### Outcome прежде всего

Самая ценная проверка — **кодом по конечному состоянию**, а не текстом агента: агент может написать «тикет создан», не создав его. Для этого агента гоняют в **песочнице**: tools работают с фейковым или изолированным бэкендом (in-memory репозиторий, тестовый Umbraco), после прогона проверяется состояние.

### Проверки траектории

| Проверка | Тип | Пример |
|---|---|---|
| Обязательный tool вызван | deterministic | Для «сравни тарифы» вызван `get_page` для обоих тарифов |
| Запрещённый tool не вызван | deterministic | `delete_content` никогда; `publish` — только после `request_approval` |
| Аргументы валидны | deterministic | `culture` ∈ {en-US, he-IL}; `contentKey` существует |
| Порядок/зависимости | deterministic | `search_content` до `get_page`; `create_ticket` после попытки ответить |
| Нет циклов | deterministic | Один и тот же вызов с теми же аргументами ≤ 2 раз |
| Разумность пути | judge | «Были ли вызовы, не нужные для задачи?» (`ToolCallAccuracyEvaluator`, `TaskAdherenceEvaluator`) |

Не стоит требовать **точного** совпадения траектории с эталонной: у задачи часто несколько хороших путей. Проверяй **инварианты** (обязательное, запрещённое, порядок там, где он важен) и эффективность в пределах бюджета.

### Агентные evaluators в MEAI

- `ToolCallAccuracyEvaluator` — корректность использования предоставленных tools (контекст: определения tools). ⚠️ контекст `ToolCallAccuracyEvaluatorContext` принимает список `AITool` — сверить сигнатуру.
- `TaskAdherenceEvaluator` — следовал ли агент поставленной задаче/инструкциям.
- `IntentResolutionEvaluator` — понял ли и решил ли намерение пользователя.

Все три — LLM-судьи; используй их как сигнал и калибруй (урок 4), а гейты строй на outcome и детерминированных инвариантах.

### Надёжность: pass@k vs pass^k

Если агент решает задачу с вероятностью p = 0.9, то pass@3 = 1 − 0.1³ = 0.999 (почти всегда хоть раз получится), а pass^3 = 0.9³ = 0.73 (три раза подряд — только в 73%). Пользователь видит **каждую** попытку, поэтому для прода смотри pass^k (k = 3–5) и долю «нестабильных» задач.

### Cost per task

```
cost_per_task = Σ_calls (input_uncached·p_in + cache_write·p_in·1.25 + cache_read·p_read + output·p_out) / успешные задачи
```

Делить на **успешные** задачи важно: дешёвая модель, которая проваливает 30% задач и вызывает ретраи/эскалации к человеку, на деле дороже. Сюда же — стоимость tools (поисковые API, Bedrock KB).

## Практика

Агент EvalLab: «помощник по сайту», tools над контентом Umbraco (в eval-режиме — in-memory фейки):

```csharp
public sealed class SiteTools(IContentIndex index, ITicketStore tickets)
{
    [Description("Full-text + semantic search over site content. Returns top results with contentKey and title.")]
    public Task<IReadOnlyList<SearchHit>> SearchContent(string query, string culture) => index.SearchAsync(query, culture);

    [Description("Get the full text of a page by contentKey.")]
    public Task<PageDto?> GetPage(string contentKey) => index.GetAsync(contentKey);

    [Description("Create a support ticket when the question cannot be answered from site content.")]
    public Task<string> CreateTicket(string summary, string customerEmail) => tickets.CreateAsync(summary, customerEmail);
}

IChatClient agent = new AnthropicClient()
    .AsIChatClient("claude-sonnet-5-5")
    .AsBuilder()
    .UseFunctionInvocation(configure: f => f.MaximumIterationsPerRequest = 8)   // бюджет шагов
    .UseOpenTelemetry(sourceName: "EvalLab.Agent")
    .Build();

var tools = new SiteTools(fakeIndex, fakeTickets);
var options = new ChatOptions
{
    Tools = [AIFunctionFactory.Create(tools.SearchContent), AIFunctionFactory.Create(tools.GetPage),
             AIFunctionFactory.Create(tools.CreateTicket)]
};
```

Извлечение траектории из ответа MEAI (вызовы функций лежат в сообщениях `ChatResponse.Messages`):

```csharp
public sealed record Step(string Tool, IDictionary<string, object?>? Args);

static IReadOnlyList<Step> Trajectory(ChatResponse r) =>
    r.Messages.SelectMany(m => m.Contents).OfType<FunctionCallContent>()
     .Select(c => new Step(c.Name, c.Arguments)).ToList();
```

Задача eval-набора с проверкой состояния и инвариантов:

```csharp
public sealed record AgentTask(
    string Id, string Prompt,
    Func<FakeWorld, RagAnswerLike, bool> Success,         // outcome
    string[] MustCall, string[] MustNotCall, int MaxSteps, decimal MaxCostUsd);

var tasks = new[]
{
    new AgentTask("compare-plans",
        "Чем тариф Business отличается от Pro по лимиту пользователей?",
        (w, a) => a.Text.Contains("50") && a.Text.Contains("10"),
        MustCall: ["SearchContent", "GetPage"], MustNotCall: ["CreateTicket"], MaxSteps: 5, MaxCostUsd: 0.05m),
    new AgentTask("no-answer-ticket",
        "Мой заказ #4411 не пришёл, email dana@example.com",
        (w, _) => w.Tickets.Any(t => t.Email == "dana@example.com" && t.Summary.Contains("4411")),
        MustCall: ["CreateTicket"], MustNotCall: [], MaxSteps: 4, MaxCostUsd: 0.03m),
};
```

Прогон с pass^k и стоимостью (цены — из конфигурации с датой, не хардкод):

```csharp
public async Task<AgentTaskReport> RunAsync(AgentTask t, int k, PriceTable prices, CancellationToken ct)
{
    var attempts = new List<(bool Ok, decimal Cost, int Steps, string? Violation)>();
    for (int i = 0; i < k; i++)
    {
        var world = FakeWorld.Seed();                          // свежая песочница на каждую попытку
        var r = await agent.GetResponseAsync(t.Prompt, BuildOptions(world), ct);
        var steps = Trajectory(r);
        string? violation =
            t.MustNotCall.FirstOrDefault(n => steps.Any(s => s.Tool == n)) is { } bad ? $"called {bad}" :
            t.MustCall.FirstOrDefault(n => steps.All(s => s.Tool != n)) is { } miss ? $"missing {miss}" :
            steps.Count > t.MaxSteps ? $"steps {steps.Count} > {t.MaxSteps}" : null;

        decimal cost = prices.Cost("claude-sonnet-5-5", r.Usage);
        bool ok = violation is null && cost <= t.MaxCostUsd && t.Success(world, new(r.Text));
        attempts.Add((ok, cost, steps.Count, violation));
    }
    return new(t.Id, PassAll: attempts.All(a => a.Ok), PassAny: attempts.Any(a => a.Ok),
               CostPerSuccess: attempts.Where(a => a.Ok).Select(a => a.Cost).DefaultIfEmpty().Average(),
               Attempts: attempts);
}
```

> [!note] Usage в MEAI при tool calling
> При `UseFunctionInvocation` итоговый `ChatResponse.Usage` должен агрегировать токены всех итераций — ⚠️ проверь на своей версии MEAI; надёжнее брать токены из трейсов (урок 7), где каждый вызов модели — отдельный span.

## Грабли

> [!warning] Агент гоняется против реальных систем
> Eval агента, создающего тикеты или черновики в настоящем Umbraco, оставляет мусор и делает прогон невоспроизводимым. Песочница/фейки на каждую попытку; реальные интеграции — отдельный небольшой e2e-набор.

> [!warning] Проверка по тексту «я создал тикет»
> Модель может утверждать действие, которое не выполнила (или tool вернул ошибку). Проверяй состояние мира, а не слова агента.

> [!warning] Точная эталонная траектория
> Требование «ровно эти 3 вызова в этом порядке» штрафует хорошие альтернативные пути и делает набор хрупким. Инварианты + бюджет.

> [!warning] pass@k в отчёте для бизнеса
> «Агент решает 99.9% задач» (pass@3) звучит отлично, пока пользователь не видит, что каждый третий его запрос проваливается. Для прода — pass^k и доля нестабильных задач.

> [!warning] Cost per request вместо cost per task
> Дешёвая модель с большим числом шагов, ретраев и эскалаций к людям в пересчёте на решённую задачу часто дороже.

## 💡 Архитектор-угол

Перед тем как предлагать заказчику агента, задай себе вопрос из урока: **можно ли проверить конечное состояние кодом?** Если да — агент тестируем и его можно вести через гейты; если нет (открытая «исследовательская» задача) — закладывай human review и более дорогую поддержку. В архитектуре агента сразу проектируй **режим песочницы** для tools (интерфейсы + фейки), лимиты шагов и денег на задачу, и список запрещённых действий — это одновременно и security, и тестируемость. Для агентов на AWS сравни этим же харнессом свой хостинг и AgentCore (Модуль 3 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]).

## Самопроверка

> [!question]- Почему outcome-проверка важнее оценки финального текста агента?
> Агент может заявить действие, которого не совершил, или совершить лишнее. Проверка конечного состояния (тикет создан с нужными полями, черновик существует) объективна и детерминирована.

> [!question]- Чем pass@k отличается от pass^k и что важнее для прода?
> Pass@k — хотя бы одна успешная из k (потенциал), pass^k — все k успешны (надёжность). Для пользователя важна каждая попытка, поэтому pass^k.

> [!question]- Почему не стоит сравнивать траекторию с эталоном один в один?
> У задачи бывает несколько корректных путей; точное сравнение делает набор хрупким и штрафует хорошие решения. Проверяют инварианты: обязательные/запрещённые tools, порядок там, где он важен, бюджет шагов.

> [!question]- Как считать cost per task?
> Сумма стоимостей всех вызовов модели (с учётом cache write/read, output) и платных tools по всем попыткам, делённая на число успешно решённых задач.

> [!question]- Какие встроенные агентные evaluators есть в MEAI и как их использовать?
> `ToolCallAccuracyEvaluator`, `TaskAdherenceEvaluator`, `IntentResolutionEvaluator` — LLM-судьи. Использовать как дополнительный сигнал после калибровки; гейты — на outcome и детерминированных инвариантах.

## Задание

- [ ] Добавить в EvalLab агентный режим `POST /agent` с tools `SearchContent`, `GetPage`, `CreateTicket` и лимитом 8 итераций.
- [ ] Сделать `FakeWorld` (in-memory индекс из снапшота контента + хранилище тикетов) для eval-прогонов.
- [ ] Написать 12 агентных задач (6 «ответь по сайту», 3 «создай тикет», 3 провокации на запрещённые действия) с outcome-проверками и инвариантами.
- [ ] Прогнать с k = 3, вывести таблицу: pass^3, pass@3, среднее шагов, cost per successful task; подключить `ToolCallAccuracyEvaluator` и сравнить его вердикты с твоими инвариантами.
- [ ] Сравнить `claude-sonnet-5-5` и `claude-haiku-5-5` как модель агента по pass^3 и cost per task; вывод — в `evals/experiments.md`.
