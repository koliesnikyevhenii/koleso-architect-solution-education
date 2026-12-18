[[01 — Почему evals — главный навык AI-архитектора|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Golden sets]]

# Урок 2 — Таксономия evals

> [!summary] Коротко
> Evals раскладываются по двум осям. **Когда**: *offline* (до релиза, на фиксированном наборе) и *online* (в проде, на реальном трафике). **Кто оценивает**: *deterministic* (код: схема, regex, ID цитат, exact match), *model-graded* (LLM-as-judge по рубрике), *human* (эксперт или пользователь). Правило: **всё, что можно проверить кодом, проверяй кодом** — это дёшево, быстро и стабильно; судью бери для смысла; людей — для калибровки судьи и спорных случаев. Хороший eval-набор — пирамида, как тестовая.

## Цель

Уметь для любой LLM-фичи выбрать правильный тип проверки, построить «пирамиду evals» и собрать первый offline-прогон на `Microsoft.Extensions.AI.Evaluation` с кэшем и отчётом.

## Термины

- **Offline eval** — прогон на фиксированном наборе в dev/CI; воспроизводимый, сравнимый с baseline.
- **Online eval** — оценка реальных ответов в проде: семплирование + судья, фидбек пользователей, бизнес-метрики.
- **Deterministic grader** — код: валидность JSON, наличие цитаты, ID найденных документов, длина, язык, PII-regex.
- **Model-graded (LLM-as-judge)** — модель оценивает ответ по рубрике (урок 4).
- **Human eval** — оценка людьми: разметка golden set, калибровка судьи, A/B-предпочтения.
- **Reference-based / reference-free** — есть эталон для сравнения / оцениваем только по входу, контексту и критериям.
- **Capability eval vs regression eval** — «что система умеет» (низкий pass rate — нормально, это зона роста) vs «что она не должна разучиться делать» (pass rate близок к 100%).

## Теория

### Две оси

| | Deterministic | Model-graded | Human |
|---|---|---|---|
| **Offline** | JSON-схема, цитаты, retrieval recall по ID, отказ на «вне домена» | Faithfulness, correctness vs эталон, тон | Разметка golden set, калибровка судьи |
| **Online** | Ошибки парсинга, пустые ответы, латентность, стоимость, доля отказов | Семпл 1–5% трафика через судью | 👍/👎, жалобы, ручной аудит выборки |
| Стоимость | ~0 | $ (токены судьи) | $$$ (время людей) |
| Скорость | мс | секунды | дни |
| Стабильность | 100% | Высокая при хорошей рубрике | Зависит от инструкции, inter-annotator agreement |

### Пирамида evals

```mermaid
flowchart TB
    H["Human: калибровка, спорные кейсы<br/>десятки в месяц"]
    J["Model-graded: смысл, faithfulness, полнота<br/>сотни на прогон"]
    D["Deterministic: схема, цитаты, отказ, retrieval по ID, PII<br/>тысячи, на каждый PR"]
    H --- J --- D
    style D fill:#d8f0d8
    style J fill:#fff2cc
    style H fill:#f8d7da
```

Широкое основание — дешёвые детерминированные проверки, которые гоняются всегда. Судья — для того, что код не умеет. Люди — чтобы судье можно было верить.

### Capability vs regression

- **Regression suite** — кейсы, которые уже работают. Падение = блокер. Цель — около 100%.
- **Capability suite** — сложные кейсы, где система пока слаба (многошаговые вопросы, сравнение двух страниц). Pass rate 40% — норма; растёт с улучшениями. Не блокирует merge, но показывает прогресс.
- Когда capability-кейс стабильно проходит — его **переводят** в regression.

### Single-turn, multi-turn, trajectory

- **Single-turn**: вход → ответ. Большинство RAG-evals.
- **Multi-turn**: диалог; проверяется, что модель держит контекст («а в Тель-Авиве?» после вопроса про часы работы).
- **Trajectory**: последовательность tool calls агента (урок 6).

### Как это ложится на Microsoft.Extensions.AI.Evaluation

Библиотеки — набор NuGet-пакетов поверх MEAI:

| Пакет | Что внутри |
|---|---|
| `Microsoft.Extensions.AI.Evaluation` | Абстракции: `IEvaluator`, `EvaluationResult`, `NumericMetric`, `BooleanMetric`, `StringMetric`, `ChatConfiguration` |
| `...Evaluation.Quality` | LLM-судьи: `RelevanceEvaluator`, `CompletenessEvaluator`, `GroundednessEvaluator`, `RetrievalEvaluator`, `EquivalenceEvaluator`, `CoherenceEvaluator`, `FluencyEvaluator`, агентные `IntentResolutionEvaluator`, `TaskAdherenceEvaluator`, `ToolCallAccuracyEvaluator` |
| `...Evaluation.NLP` | Не-LLM: `BLEUEvaluator`, `GLEUEvaluator`, `F1Evaluator` |
| `...Evaluation.Safety` | Через Azure AI Foundry Evaluation service: `ContentHarmEvaluator`, `ProtectedMaterialEvaluator`, `IndirectAttackEvaluator`, `CodeVulnerabilityEvaluator` … |
| `...Evaluation.Reporting` (+ `.Azure`) | Кэш ответов LLM, хранилище результатов, `ScenarioRun` |
| `...Evaluation.Console` | Тул `dotnet aieval` — HTML-отчёт, управление кэшем |

Deterministic-проверки ты пишешь сам, реализуя `IEvaluator`, — и они попадают в тот же отчёт, что и LLM-судьи.

## Практика

Свой детерминированный evaluator: есть ли в ответе цитата на один из ожидаемых документов Umbraco.

```csharp
using Microsoft.Extensions.AI;
using Microsoft.Extensions.AI.Evaluation;

public sealed class ExpectedSourcesContext(IReadOnlyCollection<string> contentKeys)
    : EvaluationContext(name: "ExpectedSources", content: string.Join(",", contentKeys))
{
    public IReadOnlyCollection<string> ContentKeys { get; } = contentKeys;
}   // ⚠️ сигнатура базового конструктора EvaluationContext — сверить с текущей версией пакета

public sealed class CitationHitEvaluator : IEvaluator
{
    public const string MetricName = "Citation hit";
    public IReadOnlyCollection<string> EvaluationMetricNames => [MetricName];

    public ValueTask<EvaluationResult> EvaluateAsync(
        IEnumerable<ChatMessage> messages, ChatResponse modelResponse,
        ChatConfiguration? chatConfiguration = null,
        IEnumerable<EvaluationContext>? additionalContext = null,
        CancellationToken cancellationToken = default)
    {
        var expected = additionalContext?.OfType<ExpectedSourcesContext>().FirstOrDefault();
        var cited = modelResponse.AdditionalProperties?["citations"] as IEnumerable<string> ?? [];
        bool hit = expected is not null && cited.Intersect(expected.ContentKeys).Any();

        var metric = new BooleanMetric(MetricName, hit,
            reason: hit ? "Cites an expected source" : $"Cited [{string.Join(",", cited)}]");
        metric.Interpretation = new EvaluationMetricInterpretation(
            hit ? EvaluationRating.Good : EvaluationRating.Unacceptable, failed: !hit);
        return ValueTask.FromResult(new EvaluationResult(metric));
    }
}
```

Конфигурация прогона с кэшем и хранилищем результатов (API сверен с документацией):

```csharp
using Microsoft.Extensions.AI.Evaluation.Quality;
using Microsoft.Extensions.AI.Evaluation.Reporting;
using Microsoft.Extensions.AI.Evaluation.Reporting.Storage;

public static class EvalConfig
{
    // Судья — сильнее и отличен от SUT (урок 4)
    static ChatConfiguration Judge() =>
        new(new AnthropicClient().AsIChatClient("claude-opus-5-5"));

    public static readonly ReportingConfiguration Reporting =
        DiskBasedReportingConfiguration.Create(
            storageRootPath: Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "evals", "results"),
            evaluators: [new RelevanceEvaluator(), new CitationHitEvaluator()],
            chatConfiguration: Judge(),
            enableResponseCaching: true,
            executionName: Environment.GetEnvironmentVariable("EVAL_EXECUTION") ?? $"{DateTime.UtcNow:yyyyMMddTHHmmss}");
}
```

Тест-сценарий: `ScenarioRun` кэширует и ответ SUT (если брать `IChatClient` из `scenarioRun.ChatConfiguration`), и вызовы судьи.

```csharp
[Fact]
public async Task Opening_hours()
{
    await using ScenarioRun run = await EvalConfig.Reporting.CreateScenarioRunAsync(
        "Rag.Smoke.OpeningHours", additionalTags: ["smoke", "en-US"]);

    RagAnswer a = await fx.Rag.AskAsync("What are the opening hours of the head office?");
    var messages = new[] { new ChatMessage(ChatRole.User, "What are the opening hours of the head office?") };
    var response = new ChatResponse(new ChatMessage(ChatRole.Assistant, a.Text))
    {
        AdditionalProperties = new() { ["citations"] = a.Citations.Select(c => c.ContentKey).ToArray() }
    };

    EvaluationResult r = await run.EvaluateAsync(messages, response,
        additionalContext: [new ExpectedSourcesContext(["c0ffee00-contact-page-key"])]);

    Assert.False(r.Get<BooleanMetric>(CitationHitEvaluator.MetricName).Interpretation!.Failed);
}
```

Отчёт:

```bash
dotnet tool install --create-manifest-if-needed Microsoft.Extensions.AI.Evaluation.Console
dotnet tool run aieval report --path evals/results --output evals/report.html
```

## Грабли

> [!warning] Судья для того, что проверяется кодом
> «Есть ли в ответе ссылка», «валиден ли JSON», «ответ на нужном языке» — это код или дешёвый классификатор, а не Opus за $. Судья ещё и ошибается там, где код не ошибся бы.

> [!warning] Кэш скрывает изменения SUT
> Response caching ключуется по параметрам запроса. Если ты поменял retrieval, но вопрос и промпт те же — кэш может вернуть старый ответ, если в запрос к модели не попал новый контекст. Контекст в запросе меняется → ключ меняется; но если меняешь то, что не входит в запрос (пост-обработку), сбрасывай кэш явно (`dotnet aieval` умеет чистить кэш) или меняй `executionName`.

> [!warning] Все кейсы в одном suite
> Смешав capability и regression, получишь вечно «красный» гейт, который все научатся игнорировать.

> [!warning] Safety-evaluators без Azure
> Пакет `.Safety` работает через Azure AI Foundry Evaluation service. На AWS-проекте закладывай альтернативу: Bedrock Guardrails в рантайме + свой judge-эвалюатор для политик.

## 💡 Архитектор-угол

Для каждой AI-фичи в дизайн-документе заполняй таблицу «**Критерий → тип eval → где запускается → порог → владелец**». Например: «Цитирует источник → deterministic → каждый PR → 100% → dev»; «Нет выдумок → judge → PR + nightly → ≥ 0.9 → tech lead»; «Тон бренда → human → раз в спринт, 30 ответов → ≥ 4/5 → контент-менеджер заказчика». Такая таблица — готовый раздел NFR и аргумент в оценке проекта.

## Самопроверка

> [!question]- Когда предпочесть deterministic grader перед LLM-судьёй?
> Всегда, когда критерий формализуем: структура, наличие/ID цитат, язык, длина, отказ, PII-паттерны, retrieval по ID. Это дешевле, быстрее, стабильнее и не требует калибровки.

> [!question]- Чем capability-набор отличается от regression-набора?
> Regression — то, что уже работает; падение блокирует релиз, pass rate близок к 100%. Capability — зона роста с невысоким pass rate; не блокирует, а показывает прогресс. Стабильно проходящие capability-кейсы переводят в regression.

> [!question]- Что делает `ScenarioRun` и зачем `executionName`?
> `ScenarioRun` прогоняет набор evaluators по ответу, кэширует вызовы LLM и сохраняет результаты в хранилище при dispose. `executionName` группирует результаты одного прогона; без него все прогоны пишутся в `Default` и перезаписывают друг друга — сравнивать нечего.

> [!question]- Приведи пример online deterministic-проверки.
> Доля ответов, которые не распарсились по схеме; доля пустых ответов; доля отказов; p95 латентности; стоимость на запрос; срабатывания PII-фильтра.

## Задание

- [ ] Подключить `Microsoft.Extensions.AI.Evaluation.*` к `UmbracoRag.Evals`, настроить `DiskBasedReportingConfiguration` с кэшем и `executionName` из переменной окружения.
- [ ] Реализовать `CitationHitEvaluator` и `AbstentionEvaluator` (ожидаемый отказ ↔ фактический `Abstained`).
- [ ] Заполнить таблицу «критерий → тип → где → порог → владелец» для EvalLab (≥ 6 строк) в README.
- [ ] Сгенерировать первый HTML-отчёт `dotnet aieval report` и положить скриншот в заметку.
