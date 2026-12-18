[[11 — Rate Limiting|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Microsoft.Extensions.Http.Resilience глубоко]]

# Урок 12 — Polly v8 глубоко

> [!summary] Коротко
> Polly v8 (`Polly.Core`, текущая 8.9.1) — это **resilience pipeline**: неизменяемая цепочка стратегий, собранная `ResiliencePipelineBuilder`, исполняемая с **`ResilienceContext`** и почти без аллокаций. Стратегии делятся на **reactive** (Retry, Circuit Breaker, Fallback, Hedging — реагируют на исход) и **proactive** (Timeout, Rate Limiter — действуют заранее). Пайплайны регистрируются в DI по ключу (`AddResiliencePipeline`) и берутся через `ResiliencePipelineProvider<TKey>`. Именно на этом стоит `Microsoft.Extensions.Http.Resilience`.

## Цель

Знать модель Polly v8 настолько, чтобы собирать пайплайны не только для HTTP (БД, очереди, SDK), понимать порядок стратегий, контекст, телеметрию, reload и миграцию с v7.

## Термины

- **`ResiliencePipeline` / `ResiliencePipeline<T>`** — non-generic (для любых результатов, только исключения) и generic (видит результат, например `HttpResponseMessage`).
- **`ResiliencePipelineBuilder`** — сборщик; `.Build()` даёт неизменяемый pipeline.
- **`ResilienceContext`** — контекст исполнения: `CancellationToken`, `OperationKey`, `Properties` (типизированные через `ResiliencePropertyKey<T>`); берётся из пула `ResilienceContextPool.Shared`.
- **`Outcome<T>`** — результат или исключение; стратегии смотрят в него в `ShouldHandle`.
- **`PredicateBuilder<T>`** — fluent для `ShouldHandle`: `.Handle<HttpRequestException>().HandleResult(r => ...)`.
- **`ResiliencePipelineRegistry<TKey>` / `ResiliencePipelineProvider<TKey>`** — хранилище и выдача пайплайнов по ключу.
- **Telemetry** — `Polly` meter и `ActivitySource`, логирование через `ILoggerFactory`.
- **Chaos strategies** — `AddChaosFault`, `AddChaosLatency`, `AddChaosOutcome`, `AddChaosBehavior` (бывший Simmy, урок 14).

## Теория

### Стратегии

| Стратегия | Тип | Builder | Исключение / эффект |
|---|---|---|---|
| `AddRetry` | reactive | оба | повторяет |
| `AddCircuitBreaker` | reactive | оба | `BrokenCircuitException` |
| `AddFallback` | reactive | **только generic** | подставляет результат |
| `AddHedging` | reactive | **только generic** | параллельные попытки |
| `AddTimeout` | proactive | оба | `TimeoutRejectedException` |
| `AddRateLimiter` / `AddConcurrencyLimiter` | proactive | оба | `RateLimiterRejectedException` |

Defaults (pollydocs.org): Retry — 3 попытки, 2 с, **Constant**, без jitter; CB — 0.1 / 100 / 30 с / 5 с; Timeout — **30 с**. `ShouldHandle` по умолчанию — любое исключение, **кроме `OperationCanceledException`**.

### Порядок: первая добавленная — самая внешняя

```mermaid
flowchart LR
    Call[вызов] --> FB[Fallback] --> TT[Total Timeout] --> RT[Retry] --> CB[Circuit Breaker] --> AT[Attempt Timeout] --> Op[операция]
```

Рекомендованный порядок «снаружи внутрь»: Fallback → Total timeout → Retry/Hedging → Circuit breaker → Attempt timeout → (Rate limiter по задаче, урок 11) → Chaos (самая внутренняя).

### Как работает отмена

Timeout-стратегия **не может прервать** код, который не слушает `CancellationToken`. Она отменяет токен в контексте — и делегат обязан его передать дальше (`ct` в `SendAsync`). Отсюда правило: в `ExecuteAsync(static async (ct) => ..., token)` всегда используй **переданный** `ct`, а не внешний.

### Контекст и свойства

```csharp
private static readonly ResiliencePropertyKey<string> TenantKey = new("tenant");

var ctx = ResilienceContextPool.Shared.Get("GetItem", ct);  // OperationKey = "GetItem"
ctx.Properties.Set(TenantKey, "acme");
try
{
    var result = await pipeline.ExecuteAsync(
        static async (c, state) => await state.Client.GetAsync($"items/{state.Id}", c.CancellationToken),
        ctx, (Client: http, Id: 42));
}
finally { ResilienceContextPool.Shared.Return(ctx); }
```

`static`-лямбда + `state` → без замыкания и аллокаций.

### DI и registry

```csharp
builder.Services.AddResiliencePipeline<string, HttpResponseMessage>("partner", (pb, ctx) =>
{
    pb.AddRetry(new RetryStrategyOptions<HttpResponseMessage>
      {
          ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
              .Handle<HttpRequestException>()
              .HandleResult(r => (int)r.StatusCode >= 500 || r.StatusCode == HttpStatusCode.TooManyRequests),
          BackoffType = DelayBackoffType.Exponential, UseJitter = true,
      })
      .AddTimeout(TimeSpan.FromSeconds(2));

    // dynamic reload: при изменении IOptionsMonitor<T> pipeline пересобирается
    ctx.EnableReloads<RetryStrategyOptions>("partner-retry"); // ⚠️ сигнатура
});

// использование
public sealed class Sync(ResiliencePipelineProvider<string> provider)
{
    private readonly ResiliencePipeline<HttpResponseMessage> _p = provider.GetPipeline<HttpResponseMessage>("partner");
}
```

`AddResiliencePipeline` — из пакета `Polly.Extensions`; там же телеметрия.

### Телеметрия

- Meter **`Polly`**: `resilience.polly.strategy.events` (события стратегий: retry, opened, timeout…), `resilience.polly.strategy.attempt.duration`, `resilience.polly.pipeline.duration` ⚠️ имена сверить.
- Теги: `pipeline.name`, `pipeline.instance`, `strategy.name`, `event.name`, `operation.key`.
- Логи: категория `Polly`; события retry/timeout — Warning.
- Подключить в OpenTelemetry: `.WithMetrics(m => m.AddMeter("Polly"))`.

### Миграция с v7

| v7 | v8 |
|---|---|
| `Policy.Handle<>().WaitAndRetryAsync(...)` | `new ResiliencePipelineBuilder().AddRetry(...)` |
| `Policy.WrapAsync(a, b)` | порядок вызовов `Add*` |
| `Context` (словарь) | `ResilienceContext` + `ResiliencePropertyKey<T>` |
| `PolicyRegistry` | `ResiliencePipelineRegistry<TKey>` |
| `Microsoft.Extensions.Http.Polly` (`AddPolicyHandler`, `AddTransientHttpErrorPolicy`) | `Microsoft.Extensions.Http.Resilience` (`AddResilienceHandler`) |
| `Polly.Contrib.WaitAndRetry` | встроенный `UseJitter` |
| Simmy | `AddChaos*` в Polly.Core |

`Microsoft.Extensions.Http.Polly` (v7-интеграция) считается устаревшим путём — новые проекты на M.E.Http.Resilience.

## Практика (C#)

Pipeline для не-HTTP зависимости (SQL через Dapper):

```csharp
builder.Services.AddResiliencePipeline("sql", pb => pb
    .AddRetry(new RetryStrategyOptions
    {
        ShouldHandle = new PredicateBuilder().Handle<SqlException>(e => e.Number is 1205 or -2 or 40613 or 40501),
        MaxRetryAttempts = 3, BackoffType = DelayBackoffType.Exponential, UseJitter = true,
        Delay = TimeSpan.FromMilliseconds(100),
    })
    .AddTimeout(TimeSpan.FromSeconds(5)));
```

Fallback на HTTP:

```csharp
pb.AddFallback(new FallbackStrategyOptions<HttpResponseMessage>
{
    ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
        .Handle<BrokenCircuitException>().Handle<TimeoutRejectedException>(),
    FallbackAction = _ => Outcome.FromResultAsValueTask(
        new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(Array.Empty<ItemDto>()) }),
});
```

## Грабли

> [!warning] Retry по умолчанию ретраит всё
> `ShouldHandle` по умолчанию — любое исключение, кроме отмены: `ArgumentNullException`, `JsonException`, `BrokenCircuitException` тоже. Всегда задавай предикат явно.

> [!warning] Захват внешнего токена
> `pipeline.ExecuteAsync(async _ => await http.GetAsync(url, outerCt))` — timeout Polly не сработает. Используй токен из делегата.

> [!warning] Новый pipeline на каждый вызов
> `new ResiliencePipelineBuilder()...Build()` в методе — потерянное состояние breaker'а и лимитера при каждом вызове. Pipeline — singleton (через registry/DI).

## 💡 Lead-угол

Polly — **общий язык устойчивости** для всех зависимостей сервиса, не только HTTP. Заведи один `ResiliencePipelineRegistry` с именами `sql`, `blob`, `partner-x`, единую телеметрию по meter `Polly` и дашборд «события стратегий по pipeline.name». Это сразу показывает, какая зависимость «шумит».

## Самопроверка

> [!question]- Какие стратегии доступны только в generic builder?
> Fallback и Hedging.

> [!question]- Какая стратегия самая внешняя: первая или последняя добавленная?
> Первая.

> [!question]- Почему timeout Polly может «не сработать»?
> Делегат не использует `CancellationToken` из контекста; Polly не прерывает код, а только отменяет токен.

> [!question]- Что заменяет `Microsoft.Extensions.Http.Polly` в v8?
> `Microsoft.Extensions.Http.Resilience` (`AddResilienceHandler`, `AddStandardResilienceHandler`).

## Задание

- [ ] Собрать в DI три pipeline'а: `partner` (HTTP), `sql`, `blob`; вывести их метрики в Aspire Dashboard.
- [ ] Написать вызов через `ResilienceContextPool` + `static`-лямбду и сравнить аллокации в BenchmarkDotNet с обычной лямбдой.
- [ ] Найти в рабочем проекте Polly v7 (`AddPolicyHandler`) и набросать план миграции.
