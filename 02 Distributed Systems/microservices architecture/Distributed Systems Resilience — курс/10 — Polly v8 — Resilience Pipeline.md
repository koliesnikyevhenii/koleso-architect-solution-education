[[09 — Graceful Degradation и Fallback|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Microsoft.Extensions.Resilience]]

# Урок 10 — Polly v8: Resilience Pipeline

> [!summary] Коротко
> Polly v8 заменил `Policy` / `PolicyWrap` на **`ResiliencePipeline`**: стратегии добавляются в builder по порядку, **первая добавленная — самая внешняя**. Pipeline создаётся один раз и переиспользуется (в нём живёт состояние breaker'а и limiter'а). Ключевое умение — **порядок стратегий**: от него зависит, считается ли timeout на попытку или на всё, видит ли breaker каждую попытку, срабатывает ли fallback на открытый breaker.

## Цель

Свободно собирать pipeline из стратегий уроков 2–9 в правильном порядке, понимать пакеты, контекст, производительность и миграцию с v7.

## Термины

- **`ResiliencePipeline` / `ResiliencePipeline<T>`** — non-generic (любой результат) / generic (стратегии видят результат типа `T`).
- **Strategy** — retry, circuit breaker, timeout, hedging, fallback, rate limiter, chaos.
- **Reactive strategies** — реагируют на исход (`ShouldHandle`): retry, breaker, hedging, fallback.
- **Proactive strategies** — действуют заранее: timeout, rate limiter.
- **`Outcome<T>`** — результат или исключение — то, что видит `ShouldHandle`.
- **`ResilienceContext`** — контекст выполнения: `CancellationToken`, `Properties`, `OperationKey`.

## Теория

### Пакеты

| Пакет | Что внутри |
|---|---|
| `Polly.Core` | Pipeline, все основные стратегии (retry, breaker, timeout, hedging, fallback, chaos) |
| `Polly` | `Polly.Core` + старый v7 API (`Policy`) для совместимости |
| `Polly.Extensions` | DI (`AddResiliencePipeline`), телеметрия (метрики/логи) |
| `Polly.RateLimiting` | `AddConcurrencyLimiter`, `AddRateLimiter` |
| `Polly.Testing` | `GetPipelineDescriptor()` — проверить состав pipeline в тестах |

### Порядок стратегий

```mermaid
flowchart LR
    Call([вызов]) --> FB[Fallback] --> TT[Total Timeout] --> R[Retry / Hedging] --> CB[Circuit Breaker] --> CL[Concurrency Limiter] --> AT[Attempt Timeout] --> Dep([зависимость])
```

Рекомендуемый порядок (снаружи внутрь) и почему:

| # | Стратегия | Почему здесь |
|---|---|---|
| 1 | **Fallback** | Последний рубеж: ловит всё, что не спасли внутренние (в т.ч. `BrokenCircuitException`, total timeout) |
| 2 | **Total timeout** | Ограничивает всю операцию с повторами и паузами ([[02 — Timeout и Timeout Budget\|урок 2]]) |
| 3 | **Retry** (или **Hedging**) | Повторяет попытку целиком — сквозь breaker и attempt timeout |
| 4 | **Circuit breaker** | Видит **каждую** попытку; когда Open — retry получает быстрый отказ |
| 5 | **Rate/Concurrency limiter** | Bulkhead на уровне попытки ([[07 — Bulkhead Isolation и Load Shedding\|урок 7]]) |
| 6 | **Attempt timeout** | Ограничивает одну попытку; `TimeoutRejectedException` видят retry и breaker |

Типичные ошибки порядка:
- **Timeout снаружи retry, но назван «attempt»** → на самом деле общий таймаут, а одна зависшая попытка съедает весь бюджет.
- **Breaker снаружи retry** → breaker видит одну «операцию» вместо 3 попыток и узнаёт об аварии втрое медленнее.
- **Retry ретраит `BrokenCircuitException`** → бессмысленные паузы, пока breaker открыт. Не включай её в `ShouldHandle` retry.

### Выполнение и контекст

```csharp
// 1) просто
await pipeline.ExecuteAsync(async ct => await DoAsync(ct), cancellationToken);

// 2) без аллокаций замыкания — state + static лямбда (горячий путь)
await pipeline.ExecuteAsync(
    static async (state, ct) => await state.http.GetAsync(state.url, ct),
    (http, url), cancellationToken);

// 3) с контекстом: свойства, OperationKey для телеметрии
var ctx = ResilienceContextPool.Shared.Get("payments.create", cancellationToken);
try { await pipeline.ExecuteAsync(static async c => await Pay(c.CancellationToken), ctx); }
finally { ResilienceContextPool.Shared.Return(ctx); }

// 4) без исключений: Outcome вместо throw (дешевле на горячем пути)
Outcome<HttpResponseMessage> outcome = await pipeline.ExecuteOutcomeAsync(
    static async (c, s) => Outcome.FromResult(await s.GetAsync("/x", c.CancellationToken)),
    ctx, http);
```

### v7 → v8: шпаргалка

| v7 | v8 |
|---|---|
| `Policy.Handle<T>().WaitAndRetryAsync(...)` | `.AddRetry(new RetryStrategyOptions { ShouldHandle = ... })` |
| `CircuitBreakerAsync(n, d)` (consecutive) | `.AddCircuitBreaker(...)` — только по доле ошибок |
| `Policy.TimeoutAsync(t, Pessimistic)` | Только cooperative `.AddTimeout(t)` |
| `Policy.BulkheadAsync(n, q)` | `.AddConcurrencyLimiter(n, q)` (`Polly.RateLimiting`) |
| `PolicyWrap` | Порядок `Add...` в builder |
| `Context` (словарь) | `ResilienceContext.Properties` + типизированные `ResiliencePropertyKey<T>` |
| `PolicyRegistry` | `ResiliencePipelineRegistry<TKey>` / DI `AddResiliencePipeline` |
| Polly.Contrib.Simmy | Встроенный chaos (`AddChaos...`) — урок 12 |

Взаимодействие: `pipeline.AsAsyncPolicy()` (пакет `Polly`) позволяет отдать v8-pipeline туда, где ещё ждут v7 `IAsyncPolicy`.

## Практика (C#)

Полный pipeline для вызова PaymentApi:

```csharp
public static class PaymentPipeline
{
    public static ResiliencePipeline<HttpResponseMessage> Build(TimeProvider? time = null)
    {
        var transient = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>()
            .Handle<TimeoutRejectedException>()
            .HandleResult(r => (int)r.StatusCode is 408 or 429 or >= 500);

        return new ResiliencePipelineBuilder<HttpResponseMessage> { TimeProvider = time ?? TimeProvider.System }
            .AddFallback(new()
            {
                ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
                    .Handle<BrokenCircuitException>()
                    .Handle<TimeoutRejectedException>()
                    .Handle<RateLimiterRejectedException>(),
                FallbackAction = _ => Outcome.FromResultAsValueTask(
                    new HttpResponseMessage(HttpStatusCode.Accepted))      // «принято, обработаем позже»
            })
            .AddTimeout(TimeSpan.FromMilliseconds(2500))                    // total
            .AddRetry(new()
            {
                MaxRetryAttempts = 2, Delay = TimeSpan.FromMilliseconds(100),
                BackoffType = DelayBackoffType.Exponential, UseJitter = true,
                MaxDelay = TimeSpan.FromSeconds(1), ShouldHandle = transient
            })
            .AddCircuitBreaker(new()
            {
                FailureRatio = 0.5, SamplingDuration = TimeSpan.FromSeconds(10),
                MinimumThroughput = 20, BreakDuration = TimeSpan.FromSeconds(15),
                ShouldHandle = transient
            })
            .AddConcurrencyLimiter(permitLimit: 20, queueLimit: 0)
            .AddTimeout(TimeSpan.FromMilliseconds(700))                     // attempt
            .Build();
    }
}
```

Проверка состава в тесте:

```csharp
var d = PaymentPipeline.Build().GetPipelineDescriptor();   // Polly.Testing
Assert.IsType<FallbackStrategyOptions<HttpResponseMessage>>(d.Strategies[0].Options);
Assert.IsType<TimeoutStrategyOptions>(d.Strategies[^1].Options);
```

Детерминированные тесты пауз и таймаутов — `FakeTimeProvider` (`Microsoft.Extensions.TimeProvider.Testing`) в `TimeProvider` builder'а: время двигаешь руками, тест идёт миллисекунды.

## Грабли

> [!warning] Pipeline на каждый вызов
> Состояние breaker'а и limiter'а теряется. Строй один раз: static, singleton, DI.

> [!warning] Non-generic pipeline и HTTP-статусы
> Non-generic `ResiliencePipeline` видит только исключения. `HttpClient` на 503 **не бросает** — нужно `ResiliencePipeline<HttpResponseMessage>` с `HandleResult`, либо `EnsureSuccessStatusCode()` внутри колбэка.

> [!warning] Ответы, которые ретраятся, не освобождаются
> Неуспешный `HttpResponseMessage`, после которого делается retry, нужно `Dispose()`. Стандартный HTTP-handler (урок 11) делает это сам; в ручном коде — в `OnRetry`: `args.Outcome.Result?.Dispose()`.

> [!warning] Ретрай исключения fallback-уровня
> `RateLimiterRejectedException` в `ShouldHandle` retry = повторно стучимся в собственный лимит. Её обрабатывает fallback/вызывающий.

## 💡 Архитектор-угол

Не давай каждой команде собирать pipeline с нуля: сделай **платформенные пресеты** (`AddPaymentGradeResilience()`, `AddReadOnlyResilience()`) в общем NuGet-пакете с валидированными порядком и дефолтами, телеметрией и тестами на `GetPipelineDescriptor`. Командам остаётся конфигурировать числа, не архитектуру.

## Самопроверка

> [!question]- Какая стратегия выполняется первой — добавленная первой или последней?
> Добавленная первой — самая внешняя: она «оборачивает» все последующие.

> [!question]- Почему breaker внутри retry, а не снаружи?
> Тогда breaker учитывает каждую попытку отдельно и быстрее замечает аварию, а retry сразу получает fail-fast при Open.

> [!question]- Почему для HTTP нужен generic pipeline?
> `HttpClient` не бросает исключение на 5xx/429 — эти исходы видны только как результат `HttpResponseMessage`, а `HandleResult` есть у generic-стратегий.

> [!question]- Что изменилось с таймаутом в v8 по сравнению с v7?
> Pessimistic timeout удалён; остался только cooperative через `CancellationToken`.

> [!question]- Как протестировать retry с паузами без реального ожидания?
> Подставить `FakeTimeProvider` в `TimeProvider` builder'а и продвигать время в тесте.

## Задание

- [ ] Вынести `PaymentPipeline` в OrderApi, заменить все ручные стратегии.
- [ ] Unit-тесты: порядок стратегий (`Polly.Testing`), сценарий «2 ошибки → успех» и «breaker открыт → fallback 202» с `FakeTimeProvider`.
- [ ] Специально поставить breaker снаружи retry и сравнить время до Open под `?fail=1`.
