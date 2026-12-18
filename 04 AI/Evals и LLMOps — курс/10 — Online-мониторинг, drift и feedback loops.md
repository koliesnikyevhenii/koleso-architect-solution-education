[[09 — Regression gates в CI|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Cost и latency engineering]]

# Урок 10 — Online-мониторинг, drift и feedback loops

> [!summary] Коротко
> Offline-evals защищают от регрессий, которые ты внёс сам. Но в проде качество меняется и **без твоих изменений**: пользователи спрашивают о новом (drift входов), редакторы правят и удаляют страницы в Umbraco (drift контента), провайдер обновляет инфраструктуру, растут отказы и эскалации. Online-мониторинг — это три слоя: **операционные метрики** (ошибки, латентность, токены, стоимость), **прокси качества** (доля отказов, цитирований, обрезок, 👍/👎, эскалаций), **online-evals** (судья на семпле трафика). А **feedback loop** превращает плохие ответы из прода в новые кейсы golden set — и цикл EDD замыкается.

## Цель

Спроектировать для EvalLab прод-мониторинг качества: метрики и дашборд, online-судью на семпле, детектирование drift входов и контента, сбор и разбор фидбека, алерты и процесс «провал прода → кейс golden set».

## Термины

- **Input drift** — меняется распределение вопросов (новые темы, языки, сезонность).
- **Content drift** — меняется база знаний (страницы удалены/переписаны, индекс устарел).
- **Model/behavior drift** — меняется поведение модели при той же версии конфигурации (редко при pinned ID, но реально после смены провайдера/региона/fallback).
- **Quality proxy** — дешёвая метрика, коррелирующая с качеством: abstention rate, citation rate, `finish_reason = max_tokens`, длина.
- **Online eval** — LLM-судья на 1–5% трафика асинхронно, без влияния на ответ.
- **Explicit / implicit feedback** — 👍/👎 и комментарии / поведение: переформулировал вопрос, кликнул по цитате, ушёл в поддержку.
- **Triage queue** — очередь плохих ответов для разбора человеком.

## Теория

### Три слоя мониторинга

| Слой | Метрики | Источник | Алерт |
|---|---|---|---|
| Операционный | Ошибки API (429/5xx/refusal), p50/p95 латентности, TTFT, токены/запрос, $/день | OTel (урок 7) | Ошибки > 2% за 10 мин, $/час > бюджета |
| Прокси качества | Доля отказов, доля ответов без цитат, `max_tokens`-обрезки, 👎-rate, доля эскалаций в поддержку, повторный вопрос в течение 60 с | Логи приложения + фидбек | Отклонение > 3σ от 7-дневного окна |
| Online-evals | Faithfulness/relevance судьи на семпле, по срезам | Фоновый воркер | Faithfulness < 0.9 за сутки |

### Архитектура

```mermaid
flowchart LR
    U["Пользователь"] --> API["UmbracoRag.Api"]
    API --> OT["OTel → Collector → APM"]
    API -- "событие answer.created<br/>(id, вопрос, chunks, ответ)" --> Q["Очередь<br/>SQS / RabbitMQ"]
    Q --> S["Sampler 3%<br/>+ 100% 👎 и отказов"]
    S --> J["Online judge<br/>(Batches, ночью)"]
    J --> M["Метрики качества<br/>gen_ai.evaluation.result"]
    U -- "👍/👎 + комментарий" --> FB["Feedback API"]
    FB --> T["Triage queue"]
    M -- "провалы судьи" --> T
    T --> H["Разбор человеком"]
    H -- "новый кейс" --> GS["golden set vN+1"]
    UM["Umbraco<br/>ContentPublished /<br/>ContentDeleted"] --> RI["Переиндексация +<br/>проверка затронутых кейсов"]
```

### Drift

- **Входы**: кластеризуй embeddings вопросов за неделю (или просто topic-классификатор Haiku-моделью) и сравни распределение тем с прошлым окном (Jensen–Shannon / доля «новых» кластеров). Новый кластер = новый тип вопросов → кандидаты в golden set и, возможно, пробел в контенте.
- **Контент**: подписка на события Umbraco (`ContentPublishedNotification`, `ContentDeletedNotification`/`ContentUnpublishedNotification`) → переиндексация и проверка, какие кейсы golden set ссылаются на изменённые `contentKey` (урок 3, протухание).
- **Поведение**: стабильный «канареечный» мини-набор (20 кейсов) гоняется по расписанию каждые N часов против прод-конфигурации. Сдвиг его метрик без деплоя — сигнал внешнего изменения.

### Фидбек: явный и неявный

- 👍/👎 оставляют 1–3% пользователей, и в основном недовольные — это **смещённая** выборка, но отличный источник провалов.
- Неявные сигналы масштабируются: повторный вопрос с перефразировкой, клик по цитате (доверие), переход в «связаться с нами» после ответа, копирование ответа.
- Каждый 👎 должен быть **связан с трейсом** (response id → trace id), иначе разбирать нечего.

### От провала к кейсу

Triage-разбор раз в неделю (30–60 мин): 20–40 провалов → класс ошибки (retrieval / выдумка / нет контента / вне домена / UX) → действие (исправить контент в Umbraco, промпт, retrieval) → **кейс в golden set** с `source: "prod-feedback#id"`. Класс «нет контента» — ценнейший вывод для заказчика: список вопросов, на которые сайт не отвечает.

## Практика

Событие ответа и семплирование (100% негативных сигналов + доля остальных):

```csharp
public sealed record AnswerEvent(string ResponseId, string TraceId, string Question, string Culture,
    string Answer, string[] ContentKeys, bool Abstained, int PromptVersion, DateTimeOffset At);

public sealed class OnlineEvalSampler(double rate)
{
    public bool ShouldEvaluate(AnswerEvent e, Feedback? fb) =>
        e.Abstained || fb?.Rating == Rating.Down || Random.Shared.NextDouble() < rate;
}
```

Фоновый воркер: копит выборку и раз в сутки отправляет судью через Message Batches (−50%), результаты пишет как метрики и события:

```csharp
public sealed class OnlineJudgeWorker(IAnswerEventStore store, IBatchJudge judge, ILogger<OnlineJudgeWorker> log)
    : BackgroundService
{
    static readonly Meter Meter = new("EvalLab.Quality");
    static readonly Counter<long> Judged = Meter.CreateCounter<long>("evallab.online_eval.count");

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromHours(24));
        while (await timer.WaitForNextTickAsync(ct))
        {
            var sample = await store.TakePendingAsync(max: 2000, ct);
            var verdicts = await judge.RunBatchAsync(sample, ct);     // Message Batches; результаты по custom_id
            foreach (var v in verdicts)
            {
                Judged.Add(1, new("evaluation.name", "faithfulness"), new("verdict", v.Pass ? "pass" : "fail"),
                              new("culture", v.Culture), new("prompt.version", v.PromptVersion));
                if (!v.Pass) await store.EnqueueTriageAsync(v, ct);
            }
            log.LogInformation("Online eval: {N} judged, {F} failed", verdicts.Count, verdicts.Count(v => !v.Pass));
        }
    }
}
```

Feedback API, связанный с трейсом:

```csharp
app.MapPost("/feedback", async (FeedbackDto f, IFeedbackStore store) =>
{
    await store.SaveAsync(f with { At = DateTimeOffset.UtcNow });   // ResponseId → TraceId уже в AnswerEvent
    Activity.Current?.AddEvent(new("user.feedback", tags: new() { ["rating"] = f.Rating.ToString(), ["response.id"] = f.ResponseId }));
    return Results.Accepted();
});
```

Реакция на изменения контента в Umbraco (в Umbraco-проекте; сервис RAG получает событие через очередь/webhook):

```csharp
public sealed class ContentChangedHandler(IPublisher bus) :
    INotificationAsyncHandler<ContentPublishedNotification>,
    INotificationAsyncHandler<ContentUnpublishedNotification>
{
    public Task HandleAsync(ContentPublishedNotification n, CancellationToken ct) =>
        bus.PublishAsync(new ContentChanged(n.PublishedEntities.Select(e => e.Key).ToArray(), "published"), ct);

    public Task HandleAsync(ContentUnpublishedNotification n, CancellationToken ct) =>
        bus.PublishAsync(new ContentChanged(n.UnpublishedEntities.Select(e => e.Key).ToArray(), "unpublished"), ct);
}
// регистрация: builder.AddNotificationAsyncHandler<ContentPublishedNotification, ContentChangedHandler>() ⚠️ сверить для своей версии Umbraco
```

Детектор drift тем (Haiku как дешёвый классификатор, раз в сутки по выборке вопросов):

```csharp
var topics = await haiku.GetResponseAsync<TopicBatch>(
    $"Classify each question into one of: {string.Join(", ", knownTopics)}, or 'other'. Questions:\n{numbered}", cancellationToken: ct);
double otherShare = topics.Result.Items.Count(t => t.Topic == "other") / (double)topics.Result.Items.Length;
// алерт, если доля 'other' > 2× от 4-недельного среднего → разобрать новые кластеры вручную
```

## Грабли

> [!warning] Мониторинг только инфраструктуры
> Зелёный дашборд (нет 5xx, p95 в норме) при боте, который неделю отвечает по удалённой странице. Нужен слой прокси качества и online-evals.

> [!warning] 👎 без трейса
> Оценка без связи с конкретным ответом, контекстом и версией промпта неразбираема. Response id → trace id обязательно.

> [!warning] Online-судья синхронно в запросе
> Удвоение латентности и стоимости каждого ответа. Online-evals — асинхронно, на семпле, через Batches.

> [!warning] Алерт на каждый 👎
> Шум, который все замьютят. Алерты — на отклонения rate от окна; отдельные 👎 — в triage-очередь.

> [!warning] Хранение вопросов пользователей «навсегда»
> События для online-evals содержат PII. Retention (например, 30 дней), доступ только для triage, анонимизация перед попаданием в golden set.

## 💡 Архитектор-угол

Еженедельный **отчёт качества для заказчика** из этих данных — сильный продающий артефакт: «на этой неделе 4 120 вопросов, 91% с ответом и цитатой, 6% честный отказ; топ-5 вопросов без ответа на сайте — вот темы для новых страниц». Это переводит бота из «стоимости» в «инструмент аналитики контента» и обосновывает поддержку. В архитектуре закладывай: событие ответа в очередь (не в синхронный путь), отдельное хранилище с retention, связь с трейсами, и владельца triage со стороны агентства.

## Самопроверка

> [!question]- Какие три слоя online-мониторинга LLM-системы?
> Операционный (ошибки, латентность, токены, стоимость), прокси качества (отказы, цитаты, обрезки, фидбек, эскалации), online-evals (судья на семпле трафика по срезам).

> [!question]- Как заметить drift контента в RAG поверх Umbraco?
> Подписка на события публикации/снятия/удаления → переиндексация и проверка кейсов golden set, ссылающихся на изменённые `contentKey`; рост доли отказов и падение citation rate по разделам сайта.

> [!question]- Почему явный фидбек — смещённая выборка и как это компенсировать?
> Оценки оставляют немногие и чаще недовольные. Компенсировать неявными сигналами (перефразировка, клик по цитате, переход в поддержку) и случайным семплом для online-судьи.

> [!question]- Почему online-evals лучше гонять через Batches?
> Они не срочные, а Batches дают −50% на всех токенах; ответы пользователю не задерживаются.

> [!question]- Как замыкается feedback loop?
> Провал из прода (👎, провал судьи) → triage с классом ошибки → исправление (контент/промпт/retrieval) → новый кейс в golden set с `source` → следующий CI-гейт ловит повторение.

## Задание

- [ ] Публиковать `AnswerEvent` в очередь (RabbitMQ в Aspire или SQS), хранить 30 дней.
- [ ] Реализовать `/feedback`, связку response id ↔ trace id и triage-таблицу (Postgres).
- [ ] Реализовать `OnlineJudgeWorker` с семплером (3% + 100% отказов и 👎) и метриками `evallab.online_eval.*`.
- [ ] Сделать дашборд (Aspire/Grafana/CloudWatch): ошибки, p95, $/день, abstention rate, citation rate, online faithfulness по `culture`.
- [ ] Подписаться на события публикации в тестовом Umbraco, проверить, что изменение страницы помечает связанные кейсы golden set.
- [ ] Провести один triage-разбор на 20 ответах и добавить ≥ 5 кейсов в golden v2.
