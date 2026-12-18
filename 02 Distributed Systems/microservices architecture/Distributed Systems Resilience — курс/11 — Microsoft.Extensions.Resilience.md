[[10 — Polly v8 — Resilience Pipeline|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Chaos Engineering]]

# Урок 11 — Microsoft.Extensions.Resilience и Http.Resilience

> [!summary] Коротко
> Microsoft не написала свою библиотеку — она построила **над Polly v8** интеграцию в мир `Microsoft.Extensions.*`: регистрация pipelines в DI, конфигурация из `appsettings` с hot reload, обогащение телеметрии, и главное — **`Microsoft.Extensions.Http.Resilience`**: одна строка `AddStandardResilienceHandler()` даёт `HttpClient` готовый pipeline из 5 стратегий с разумными дефолтами. Это рекомендуемый путь для HTTP в .NET 8+ (старый `Microsoft.Extensions.Http.Polly` — deprecated).

## Цель

Уметь подключить и настроить стандартные resilience handlers для `HttpClient`, регистрировать свои pipelines в DI и видеть их работу в метриках.

## Термины

- **`Microsoft.Extensions.Resilience`** — DI-интеграция Polly + обогащение телеметрии (`AddResilienceEnricher`).
- **`Microsoft.Extensions.Http.Resilience`** — resilience для `IHttpClientFactory`.
- **Standard resilience handler** — готовый pipeline: rate limiter → total timeout → retry → circuit breaker → attempt timeout.
- **Standard hedging handler** — hedging + per-endpoint стратегии + маршрутизация по endpoint-группам.
- **Custom resilience handler** — `AddResilienceHandler("name", builder => ...)` — свой pipeline.
- **`ResiliencePipelineProvider<TKey>`** — получение pipeline из DI по ключу.

## Теория

### Что внутри `AddStandardResilienceHandler()`

```mermaid
flowchart LR
    Req([HttpRequestMessage]) --> RL["1. Rate limiter<br/>concurrency 1000, queue 0"] --> TT["2. Total timeout<br/>30 c"] --> R["3. Retry<br/>3 раза, exponential + jitter,<br/>base 2 c"] --> CB["4. Circuit breaker<br/>10% ошибок, ≥100 вызовов,<br/>окно 30 c, пауза 5 c"] --> AT["5. Attempt timeout<br/>10 c"] --> H([SocketsHttpHandler])
```

- Retry и breaker по умолчанию обрабатывают: `HttpRequestException`, `TimeoutRejectedException`, **408, 429, 5xx**.
- Retry учитывает `Retry-After` (`ShouldRetryAfterHeader`, по умолчанию включено).
- Валидация: `SamplingDuration` breaker'а должен быть ≥ 2 × attempt timeout, total timeout > attempt timeout — иначе ошибка при старте.
- Запрос клонируется для повторов — проблемы «нельзя отправить `HttpRequestMessage` дважды» нет.

> [!note] Дефолты — для типичного сервиса, не для твоего
> 30 с total и 10 с attempt — много для внутреннего API с p99 = 100 мс. Почти всегда их нужно ужать по [[02 — Timeout и Timeout Budget|timeout budget]].

### Неидемпотентные методы

По умолчанию retry повторяет и `POST`. Для API без idempotency key:

```csharp
o.Retry.DisableForUnsafeHttpMethods();   // не ретраить POST, PATCH, PUT, DELETE, CONNECT
// или точечно: o.Retry.DisableFor(HttpMethod.Post, HttpMethod.Patch);
```

### Стандартный hedging handler

`AddStandardHedgingHandler()` — для чтений с несколькими endpoints/регионами: hedging снаружи, а внутри — **отдельные** breaker/timeout/rate limiter **на каждый endpoint** (`SelectPipelineByAuthority()`), плюс routing: `ConfigureOrderedGroups` (основной → резервный регион) или `ConfigureWeightedGroups` (A/B, канареечный трафик).

### Свои pipelines в DI (не только HTTP)

`AddResiliencePipeline("key", ...)` (пакет `Polly.Extensions`, подтягивается `Microsoft.Extensions.Resilience`) — для SQL, Redis, SDK, gRPC-клиентов, чего угодно.

### Телеметрия

Polly публикует метрики через meter **`Polly`**: `resilience.polly.strategy.events` (retry, открытие breaker'а, timeout, hedging…), `resilience.polly.strategy.attempt.duration`, `resilience.polly.pipeline.duration` — с тегами `pipeline.name`, `pipeline.instance`, `strategy.name`, `event.name`, `operation.key`. `AddResilienceEnricher()` добавляет к ним `error.type` и `request.name`/`request.dependency.name`. Плюс логи событий через `ILogger`.

## Практика (C#)

### HTTP: стандартный handler + настройка

```csharp
// dotnet add package Microsoft.Extensions.Http.Resilience
builder.Services.AddHttpClient<PaymentClient>(c =>
    {
        c.BaseAddress = new("https://payments.internal");
        c.Timeout = Timeout.InfiniteTimeSpan;            // таймаутами управляет pipeline
    })
    .AddStandardResilienceHandler(o =>
    {
        o.TotalRequestTimeout.Timeout = TimeSpan.FromMilliseconds(2500);
        o.AttemptTimeout.Timeout      = TimeSpan.FromMilliseconds(700);
        o.Retry.MaxRetryAttempts      = 2;
        o.Retry.Delay                 = TimeSpan.FromMilliseconds(100);
        o.CircuitBreaker.SamplingDuration  = TimeSpan.FromSeconds(10);
        o.CircuitBreaker.MinimumThroughput = 20;
        o.CircuitBreaker.FailureRatio      = 0.5;
        o.RateLimiter.DefaultRateLimiterOptions.PermitLimit = 20;
    });
```

Те же значения из конфигурации (с reload):

```csharp
.AddStandardResilienceHandler()
.Configure(builder.Configuration.GetSection("Resilience:Payments"));
```

```json
{ "Resilience": { "Payments": {
    "TotalRequestTimeout": { "Timeout": "00:00:02.500" },
    "AttemptTimeout":      { "Timeout": "00:00:00.700" },
    "Retry":          { "MaxRetryAttempts": 2, "Delay": "00:00:00.100" },
    "CircuitBreaker": { "FailureRatio": 0.5, "MinimumThroughput": 20, "SamplingDuration": "00:00:10" }
} } }
```

### HTTP: свой pipeline

```csharp
builder.Services.AddHttpClient("recs")
    .AddResilienceHandler("recs-pipeline", (pipeline, ctx) =>
    {
        pipeline
            .AddTimeout(TimeSpan.FromMilliseconds(300))
            .AddCircuitBreaker(new HttpCircuitBreakerStrategyOptions { MinimumThroughput = 10 });
        // ctx.ServiceProvider — доступ к DI, ctx.EnableReloads<TOptions>() — hot reload опций
    });
```

### Не-HTTP pipeline через DI

```csharp
builder.Services.AddResiliencePipeline("redis", b => b
    .AddRetry(new() { MaxRetryAttempts = 2, Delay = TimeSpan.FromMilliseconds(50), UseJitter = true,
                      ShouldHandle = new PredicateBuilder().Handle<RedisConnectionException>() })
    .AddTimeout(TimeSpan.FromMilliseconds(200)));

builder.Services.AddResilienceEnricher();

// использование
public sealed class CartCache(ResiliencePipelineProvider<string> provider, IConnectionMultiplexer redis)
{
    private readonly ResiliencePipeline _p = provider.GetPipeline("redis");
    public ValueTask<RedisValue> Get(string key, CancellationToken ct) =>
        _p.ExecuteAsync(async _ => await redis.GetDatabase().StringGetAsync(key), ct);
}
```

### Метрики в OpenTelemetry

```csharp
builder.Services.AddOpenTelemetry()
    .WithMetrics(m => m.AddMeter("Polly")
                       .AddHttpClientInstrumentation()
                       .AddOtlpExporter());
```

Дашборд: `resilience.polly.strategy.events` по `event.name` (`OnRetry`, `OnCircuitOpened`, `OnTimeout`, `OnHedging`, `OnFallback`) и `pipeline.name`.

## Грабли

> [!warning] Два resilience handler'а на клиенте
> `AddStandardResilienceHandler()` + `AddResilienceHandler(...)` на том же клиенте = вложенные pipelines и двойные retry. Один клиент — один handler. Если стандартный handler навешан глобально через `ConfigureHttpClientDefaults`, а для конкретного клиента нужен свой — в .NET 9+ есть `RemoveAllResilienceHandlers()`.

> [!warning] `HttpClient.Timeout` по умолчанию 100 с
> Он работает **поверх** pipeline. Если он меньше total timeout — сработает раньше и непредсказуемо; если больше — бесполезен. Ставь `Timeout.InfiniteTimeSpan`.

> [!warning] Старый `Microsoft.Extensions.Http.Polly`
> `AddTransientHttpErrorPolicy`/`AddPolicyHandler` — Polly v7, пакет устарел. Мигрируй на `Microsoft.Extensions.Http.Resilience`.

> [!warning] Retry на POST по умолчанию
> Стандартный handler ретраит все методы. Без idempotency key — `DisableForUnsafeHttpMethods()`.

## 💡 Архитектор-угол

Для организации путь выглядит так: `ConfigureHttpClientDefaults(b => b.AddStandardResilienceHandler())` как **базовая линия** для всех клиентов во всех сервисах (через общий `ServiceDefaults`-проект, как в .NET Aspire) + явные переопределения для критичных зависимостей + единый дашборд по meter `Polly`. Это дешёвый способ поднять минимальный уровень устойчивости всего портфеля сервисов.

## Самопроверка

> [!question]- Назови 5 стратегий стандартного handler'а по порядку.
> Rate limiter → total request timeout → retry → circuit breaker → attempt timeout.

> [!question]- Почему нужно `c.Timeout = Timeout.InfiniteTimeSpan`?
> `HttpClient.Timeout` (100 с) действует поверх всего pipeline и конфликтует с total/attempt timeout стандартного handler'а.

> [!question]- Как получить pipeline для Redis из DI?
> `AddResiliencePipeline("redis", ...)` при регистрации и `ResiliencePipelineProvider<string>.GetPipeline("redis")` при использовании.

> [!question]- Когда `AddStandardHedgingHandler` вместо стандартного?
> Для латентно-критичных идемпотентных чтений, когда есть несколько endpoints/регионов: нужен срез p99 и per-endpoint изоляция.

> [!question]- Какой meter слушать в OpenTelemetry?
> `Polly`.

## Задание

- [ ] Переписать OrderApi → PaymentApi на `AddStandardResilienceHandler()` с параметрами из `appsettings.json`; изменить значение на лету и проверить reload.
- [ ] Включить `DisableForUnsafeHttpMethods()` и убедиться, что `POST` без ключа не повторяется.
- [ ] Подключить meter `Polly` к Aspire Dashboard и найти события `OnRetry` / `OnCircuitOpened` во время эксперимента `?fail=0.6`.
- [ ] Проверить рабочий проект: где ещё используется `Microsoft.Extensions.Http.Polly` или ручные retry-циклы.
