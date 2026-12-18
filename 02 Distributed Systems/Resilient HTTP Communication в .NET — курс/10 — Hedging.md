[[09 — Circuit Breaker для HTTP|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Rate Limiting]]

# Урок 10 — Hedging

> [!summary] Коротко
> Retry борется с **ошибками**, hedging — с **медленностью**. Если первый запрос не ответил за `Delay`, hedging отправляет **параллельный** запасной (тому же или другому endpoint'у) и берёт первый успешный ответ, отменяя остальные. Это срезает p99, но **умножает нагрузку** и годится только для идемпотентных запросов. В .NET — `AddStandardHedgingHandler` с маршрутизацией по endpoint'ам и per-endpoint breaker'ами.

## Цель

Понимать, когда hedging оправдан, как устроен standard hedging handler и как настроить маршрутизацию по группам endpoint'ов.

## Термины

- **Hedged request** — запасной параллельный запрос.
- **`Delay`** — через сколько после начала попытки запускать следующую (2 с в standard); `TimeSpan.Zero` — сразу параллельно; `-1` (`Timeout.InfiniteTimeSpan`) ⚠️ — только при неудаче (fallback-режим).
- **`MaxHedgedAttempts`** — сколько дополнительных попыток (в M.E.Http.Resilience: `MinAttempts 1`, `MaxAttempts 10` по документации).
- **Routing strategy** — куда слать попытки: **ordered groups** (сначала primary, потом secondary) или **weighted groups** (A/B, canary).
- **Tail latency** — p99/p99.9; концепция — [[microservices architecture/Distributed Systems Resilience — курс/08 — Hedging|Hedging в соседнем курсе]].

## Теория

```mermaid
sequenceDiagram
    participant H as Hedging
    participant A as Endpoint A
    participant B as Endpoint B
    H->>A: попытка 1 (t=0)
    Note over H: прошло Delay = 300 мс, ответа нет
    H->>B: попытка 2 (t=300)
    B-->>H: 200 (t=380)
    H--xA: отмена попытки 1
    Note over H: результат = ответ B
```

### Standard hedging handler (по learn.microsoft.com)

От внешнего к внутреннему:
1. **Total request timeout** — 30 с.
2. **Hedging** — `MinAttempts 1`, `MaxAttempts 10`, `Delay 2 s`; по умолчанию хеджирует **на тот же URL**.
3. **Rate limiter per endpoint** — queue 0, permit 1000.
4. **Circuit breaker per endpoint** — 10%, 100, 30 с, 5 с.
5. **Attempt timeout per endpoint** — 10 с.

Пункты 3–5 — **endpoint pipeline**: свой экземпляр на каждый endpoint (по умолчанию ключ — authority). Hedging пропускает endpoint'ы с открытым breaker'ом.

### Когда hedging оправдан

| ✅ | ❌ |
|---|---|
| Чтение (`GET`) с жёстким SLA по p99 | `POST` без `Idempotency-Key` |
| Несколько равноправных реплик/регионов | Единственный backend, который тормозит под нагрузкой (hedging добьёт его) |
| Дешёвые запросы | Дорогие запросы (поиск, отчёты, платные API) |
| Латентность с «длинным хвостом» из-за GC/холодных инстансов | Латентность стабильно высокая (hedging не поможет) |

**Правило `Delay`:** около p95 латентности — тогда хеджируется ~5% запросов, нагрузка +5%, p99 падает заметно.

## Практика (C#)

```csharp
builder.Services.AddHttpClient<CatalogClient>(c => c.BaseAddress = new("https://catalog-eu.local/"))
    .AddStandardHedgingHandler(b =>
    {
        b.ConfigureOrderedGroups(g =>
        {
            g.Groups.Add(new UriEndpointGroup
            {
                Endpoints = { new() { Uri = new("https://catalog-eu.local/") } }
            });
            g.Groups.Add(new UriEndpointGroup
            {
                Endpoints = { new() { Uri = new("https://catalog-us.local/") } }
            });
        });
    })
    .Configure(o =>
    {
        o.Hedging.MaxHedgedAttempts = 1;                         // одна запасная попытка
        o.Hedging.Delay = TimeSpan.FromMilliseconds(300);        // ≈ p95
        o.Endpoint.Timeout.Timeout = TimeSpan.FromSeconds(2);    // attempt timeout per endpoint
        o.Endpoint.CircuitBreaker.MinimumThroughput = 20;
    });
```

Canary через weighted groups (10% трафика на новую версию):

```csharp
b.ConfigureWeightedGroups(g =>
{
    g.SelectionMode = WeightedGroupSelectionMode.EveryAttempt;
    g.Groups.Add(new WeightedUriEndpointGroup
    {
        Endpoints =
        {
            new() { Uri = new("https://catalog-v1.local/"), Weight = 90 },
            new() { Uri = new("https://catalog-v2.local/"), Weight = 10 },
        }
    });
});
```

> [!warning] ⚠️ Имена свойств
> `MaxHedgedAttempts`, `Endpoint.Timeout`, `UriEndpointGroup`, `WeightedGroupSelectionMode` написаны по памяти (M.E.Http.Resilience 8.x–9.x). Перед использованием сверь с API reference `HttpStandardHedgingResilienceOptions`.

Свой hedging в Polly (без HTTP-маршрутизации):

```csharp
pipeline.AddHedging(new HedgingStrategyOptions<HttpResponseMessage>
{
    MaxHedgedAttempts = 1,
    Delay = TimeSpan.FromMilliseconds(300),
    ShouldHandle = args => ValueTask.FromResult(HttpClientResiliencePredicates.IsTransient(args.Outcome)),
    OnHedging = args => { Console.WriteLine($"hedge #{args.AttemptNumber}"); return default; },
});
```

## Грабли

> [!warning] Standard resilience + hedging на одном клиенте
> Документация советует **один** resilience handler на клиента. Если `ConfigureHttpClientDefaults` уже добавил standard handler — вызови `RemoveAllResilienceHandlers()` перед `AddStandardHedgingHandler`.

> [!warning] Hedging без лимита нагрузки
> При общей деградации каждая попытка превышает `Delay` → каждый запрос удваивается → деградация усиливается. Per-endpoint breaker и rate limiter обязательны (в standard они есть), плюс небольшой `MaxHedgedAttempts`.

> [!warning] Отмена проигравших — не гарантия «не выполнилось»
> Сервер мог уже выполнить отменённую попытку. Только идемпотентные операции.

## 💡 Lead-угол

Hedging — инструмент **SLA по хвосту**, его включают по данным: есть p99 из метрик, есть разница p50/p99, есть свободная ёмкость у backend'а. В ADR: «hedging для `GET /catalog`, delay = p95 (310 мс), +5% нагрузки, p99 с 1.8 с до 0.4 с». Без цифр — не включать.

## Самопроверка

> [!question]- Чем hedging отличается от retry?
> Retry ждёт неудачи и повторяет последовательно; hedging запускает параллельную попытку при медленности и берёт первый успешный ответ.

> [!question]- Какие стратегии входят в endpoint pipeline standard hedging handler?
> Rate limiter, circuit breaker и attempt timeout — по экземпляру на endpoint.

> [!question]- Как выбрать `Delay`?
> Около p95 латентности: хеджируются ~5% запросов, нагрузка растёт на ~5%.

> [!question]- Что сделать, если у всех клиентов уже есть standard resilience handler через defaults?
> `RemoveAllResilienceHandlers()` на нужном клиенте, затем `AddStandardHedgingHandler`.

## Задание

- [ ] Два инстанса PartnerApi, один с `?delayMs` случайно 0–2000. Измерить p50/p99 без hedging и с `Delay = p95`.
- [ ] Посчитать фактический прирост запросов (метрика попыток) и сравнить с ожидаемыми ~5%.
- [ ] Сделать canary 90/10 через weighted groups.
