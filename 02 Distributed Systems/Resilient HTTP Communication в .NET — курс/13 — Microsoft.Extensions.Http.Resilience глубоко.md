[[12 — Polly v8 глубоко|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Тестирование и наблюдаемость]]

# Урок 13 — Microsoft.Extensions.Http.Resilience глубоко

> [!summary] Коротко
> `Microsoft.Extensions.Http.Resilience` встраивает Polly v8 в `IHttpClientFactory` как `DelegatingHandler`. Три входа: **`AddStandardResilienceHandler`** (готовые 5 стратегий), **`AddStandardHedgingHandler`** (hedging + per-endpoint pipeline) и **`AddResilienceHandler`** (свой pipeline). Плюс опции через `IConfiguration`, dynamic reload, `SelectPipelineByAuthority`, `RemoveAllResilienceHandlers`, телеметрия и интеграция с Aspire ServiceDefaults.

## Цель

Знать состав и дефолты standard handler наизусть, уметь его настроить кодом и конфигом, понимать, когда переходить на свой pipeline, и знать известные проблемы.

## Термины

- **`HttpStandardResilienceOptions`** — опции standard handler: `RateLimiter`, `TotalRequestTimeout`, `Retry`, `CircuitBreaker`, `AttemptTimeout`.
- **`HttpStandardHedgingResilienceOptions`** — опции hedging handler: `TotalRequestTimeout`, `Hedging`, `Endpoint` (rate limiter + CB + timeout).
- **`HttpRetryStrategyOptions`, `HttpCircuitBreakerStrategyOptions`, `HttpTimeoutStrategyOptions`, `HttpRateLimiterStrategyOptions`** — HTTP-версии опций Polly.
- **`HttpClientResiliencePredicates`** — встроенные предикаты транзиентности.
- **`IHttpResiliencePipelineBuilder`** — то, что возвращает `AddResilienceHandler`; на нём `SelectPipelineByAuthority`, `SelectPipelineBy`.

## Теория

### Standard resilience handler (learn.microsoft.com, обновлено 2026-03-30)

От внешнего к внутреннему:

| # | Стратегия | Defaults |
|---|---|---|
| 1 | **Rate limiter** | queue 0, permit 1 000 (concurrency) |
| 2 | **Total request timeout** | 30 с |
| 3 | **Retry** | 3 попытки, Exponential, jitter, delay 2 с |
| 4 | **Circuit breaker** | failure ratio 10%, min throughput 100, sampling 30 с, break 5 с |
| 5 | **Attempt timeout** | 10 с |

Retry и CB обрабатывают: `5xx`, `408`, `429`, `HttpRequestException`, `TimeoutRejectedException`.

> [!warning] Retry по умолчанию — для **всех** методов
> Документация прямо предупреждает: повтор POST может продублировать данные. `o.Retry.DisableForUnsafeHttpMethods()` (POST, PATCH, PUT, DELETE, CONNECT) или `o.Retry.DisableFor(HttpMethod.Post, ...)`.

### Standard hedging handler

| # | Стратегия | Defaults |
|---|---|---|
| 1 | Total request timeout | 30 с |
| 2 | Hedging | min attempts 1, max attempts 10, delay 2 с; по умолчанию — тот же URL |
| 3 | Rate limiter **per endpoint** | queue 0, permit 1 000 |
| 4 | Circuit breaker **per endpoint** | 10% / 100 / 30 с / 5 с |
| 5 | Attempt timeout **per endpoint** | 10 с |

Endpoint pipeline'ы — из пула по authority; маршрутизация — `ConfigureOrderedGroups` / `ConfigureWeightedGroups` (урок 10).

### Валидация опций

Опции валидируются при старте ⚠️: например, attempt timeout ≤ total timeout, `CircuitBreaker.SamplingDuration ≥ 2 × AttemptTimeout`. Ошибка — `OptionsValidationException` при первом создании клиента. Поэтому при уменьшении attempt timeout или изменении окна breaker'а смотри на связанные значения.

### Три способа настройки

```mermaid
flowchart LR
    A[Код: AddStandardResilienceHandler(o => ...)] --> O[HttpStandardResilienceOptions<br/>named options per client]
    B[IConfiguration: .Configure(section)] --> O
    C["Свой pipeline: AddResilienceHandler('name', b => ...)"] --> P[Polly pipeline]
    O --> P
    P --> H[ResilienceHandler<br/>DelegatingHandler]
```

### Когда свой pipeline

- нужна квота партнёра (rate limiter внутри retry, урок 11);
- fallback;
- нестандартный порядок (например, hedging + retry);
- не-HTTP-предикаты (смотреть в тело ответа).

Правило документации: **один resilience handler на клиента**. Не складывай standard + свой.

## Практика (C#)

### Код + конфиг

```json
// appsettings.json
"PartnerResilience": {
  "TotalRequestTimeout": { "Timeout": "00:00:08" },
  "AttemptTimeout":      { "Timeout": "00:00:02" },
  "Retry":   { "MaxRetryAttempts": 2, "Delay": "00:00:00.300", "BackoffType": "Exponential", "UseJitter": true },
  "CircuitBreaker": { "MinimumThroughput": 20, "SamplingDuration": "00:00:10", "BreakDuration": "00:00:15" }
}
```

```csharp
builder.Services.AddHttpClient<PartnerClient>(c =>
    {
        c.BaseAddress = new("https://partner.local/");
        c.Timeout = Timeout.InfiniteTimeSpan;
    })
    .AddStandardResilienceHandler()
    .Configure(builder.Configuration.GetSection("PartnerResilience"))
    .Configure(o => o.Retry.DisableForUnsafeHttpMethods());   // код поверх конфига
```

> [!note] Пример в документации
> На странице learn.microsoft.com пример конфигурации биндит секцию `RetryOptions` в `HttpStandardResilienceOptions`, хотя в тексте говорится о `HttpRetryStrategyOptions` — пример внутренне непоследователен. Ориентируйся на то, **какой класс** ты биндишь: структура JSON должна повторять его свойства.

### Свой pipeline с reload

```csharp
builder.Services.Configure<HttpRetryStrategyOptions>("partner-retry",
    builder.Configuration.GetSection("PartnerRetry"));

builder.Services.AddHttpClient<PartnerClient>()
    .AddResilienceHandler("partner", (pipeline, ctx) =>
    {
        ctx.EnableReloads<HttpRetryStrategyOptions>("partner-retry");
        var retry = ctx.GetOptions<HttpRetryStrategyOptions>("partner-retry");

        pipeline.AddTimeout(TimeSpan.FromSeconds(8))
                .AddRetry(retry)
                .AddCircuitBreaker(new HttpCircuitBreakerStrategyOptions { MinimumThroughput = 20 })
                .AddTimeout(TimeSpan.FromSeconds(2));
    })
    .SelectPipelineByAuthority();
```

### Defaults для всех + исключение

```csharp
builder.Services.ConfigureHttpClientDefaults(http => http.AddStandardResilienceHandler());

builder.Services.AddHttpClient<CatalogClient>()
    .RemoveAllResilienceHandlers()           // убрать то, что пришло из defaults
    .AddStandardHedgingHandler();
```

### Aspire

Шаблон `ServiceDefaults` делает `ConfigureHttpClientDefaults(http => { http.AddStandardResilienceHandler(); http.AddServiceDiscovery(); })`. Значит, в Aspire-проектах **у всех клиентов уже есть** standard handler — помни об этом перед добавлением своего.

## Грабли

> [!warning] `HttpClient.Timeout` срезает retry
> Default `HttpClient.Timeout` 100 с не мешает, но если кто-то поставил 10 с — retry standard handler'а не успеет. Ставь `Timeout.InfiniteTimeSpan` или ≥ total (урок 6).

> [!warning] gRPC-клиенты
> `AddStandardResilienceHandler` на `AddGrpcClient` с `Grpc.Net.ClientFactory` ≤ 2.63.0 → `InvalidOperationException`. Нужна 2.64.0+. Также у gRPC свой retry (service config) — не включай оба.

> [!warning] Application Insights ≤ 2.22.0
> Если resilience зарегистрирован **до** `AddApplicationInsightsTelemetry`, теряется вся телеметрия. Обнови до 2.23.0+ или регистрируй App Insights первым.

> [!warning] Два resilience handler'а на клиенте
> Defaults + свой = вложенные pipeline'ы: 4 × 4 повтора, два breaker'а. Используй `RemoveAllResilienceHandlers()`.

## 💡 Lead-угол

Политика для команды: **standard handler по умолчанию через `ConfigureHttpClientDefaults`, с `DisableForUnsafeHttpMethods`**; отступление (свой pipeline, hedging, квоты) — только с комментарием «почему» и строкой в ADR. Конфиг resilience — в `appsettings` под именем клиента, чтобы при инциденте менять значения без деплоя (dynamic reload).

## Самопроверка

> [!question]- Перечисли стратегии standard handler снаружи внутрь с defaults.
> Rate limiter (1000/0) → total timeout 30 с → retry 3, exp, jitter, 2 с → CB 10%/100/30 с/5 с → attempt timeout 10 с.

> [!question]- Что делает `DisableForUnsafeHttpMethods`?
> Отключает retry для POST, PATCH, PUT, DELETE, CONNECT.

> [!question]- Как поставить hedging на клиент, если defaults уже добавили standard handler?
> `RemoveAllResilienceHandlers()`, затем `AddStandardHedgingHandler()`.

> [!question]- Какие известные проблемы совместимости описаны в документации?
> `Grpc.Net.ClientFactory` ≤ 2.63.0 (нужна 2.64.0+) и Application Insights ≤ 2.22.0 при регистрации после resilience.

## Задание

- [ ] Перевести ShopApi на standard handler с настройкой из `appsettings` и проверить reload при изменении файла.
- [ ] Специально нарушить правило «sampling ≥ 2 × attempt» и посмотреть на ошибку валидации.
- [ ] Посмотреть, что генерирует Aspire ServiceDefaults в шаблоне, и где там resilience.
