[[08 — Idempotency в HTTP|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Hedging]]

# Урок 9 — Circuit Breaker для HTTP

> [!summary] Коротко
> Circuit breaker считает долю неудач за окно и, превысив порог, **размыкается**: следующие вызовы сразу падают с `BrokenCircuitException`, не нагружая больную зависимость и не съедая твои потоки и таймауты. Через `BreakDuration` он пропускает пробный запрос (half-open). В HTTP главные вопросы — **что считать неудачей** и **на что ставить breaker**: на клиента целиком или на каждый **authority** (host), за которым может быть много инстансов.

## Цель

Настроить breaker для HTTP-клиента осмысленно: порог, окно, длительность, предикат, гранулярность — и корректно обработать разомкнутую цепь в коде.

## Термины

- **Closed / Open / Half-Open / Isolated** — состояния (Isolated — ручное размыкание через `ManualControl`).
- **`FailureRatio`** — доля неудач за окно (по умолчанию 0.1 = 10%).
- **`MinimumThroughput`** — минимум вызовов в окне, чтобы breaker вообще принимал решение (100).
- **`SamplingDuration`** — окно (30 с).
- **`BreakDuration`** — сколько держать open (5 с); `BreakDurationGenerator` — динамически.
- **`BrokenCircuitException`** — бросается при вызове в open-состоянии; `IsolatedCircuitException` — при ручном.
- **Per-authority breaker** — отдельный breaker на каждый `scheme+host+port` (`SelectPipelineByAuthority`).
- Концепция: [[microservices architecture/Distributed Systems Resilience — курс/06 — Circuit Breaker|Circuit Breaker в соседнем курсе]].

## Теория

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: failures/calls ≥ FailureRatio<br/>и calls ≥ MinimumThroughput<br/>за SamplingDuration
    Open --> HalfOpen: прошло BreakDuration
    HalfOpen --> Closed: пробный вызов успешен
    HalfOpen --> Open: пробный вызов неудачен
    Closed --> Isolated: ManualControl.IsolateAsync()
    Isolated --> Closed: ManualControl.CloseAsync()
```

### Что считать неудачей

Standard handler: те же исходы, что у retry — `5xx`, `408`, `429`, `HttpRequestException`, `TimeoutRejectedException`.

Спорные случаи:
- **`429`** — партнёр не болен, он тебя ограничивает. Размыкать breaker на 429 — нормально (дать квоте восстановиться), но лучше клиентский rate limiter (урок 11).
- **`404` на «нет такого товара»** — бизнес-ответ, **не** неудача.
- **Attempt timeout** — неудача: медленность — главный повод размыкать.

### Где стоит breaker в pipeline

Standard handler: `RateLimiter → TotalTimeout → Retry → CircuitBreaker → AttemptTimeout`. Breaker **внутри retry**: каждая попытка учитывается, а когда цепь open — retry получает `BrokenCircuitException` ⚠️ (в standard handler он входит в транзиентные исключения? — проверь; в Polly retry по умолчанию ретраит любое исключение, что бессмысленно для open-цепи — исключай явно).

### Гранулярность: клиент или authority

```mermaid
flowchart LR
    C[ShopApi<br/>клиент 'partner'] --> CB1{{CB: partner-eu.local}}
    C --> CB2{{CB: partner-us.local}}
    CB1 --> EU[EU инстансы]
    CB2 --> US[US инстансы]
```

Если один клиент ходит на разные хосты (multi-region, tenant-specific URL, hedging по endpoint'ам), один общий breaker разомкнётся из-за одного больного хоста и отключит здоровые. `SelectPipelineByAuthority()` создаёт **отдельный pipeline (и breaker) на authority**.

### Подбор параметров

- `MinimumThroughput` = 100 за 30 с — это ≥ ~3.3 RPS. Для **малонагруженного** клиента (1 вызов в минуту) breaker **никогда не сработает**. Снизь до 5–20.
- `BreakDuration` 5 с — короткий; для внешних SaaS с минутными инцидентами — 15–30 с или `BreakDurationGenerator` с ростом.
- `SamplingDuration` ≥ 2 × attempt timeout — это правило валидации standard handler ⚠️ (иначе ошибка опций при старте).

## Практика (C#)

```csharp
builder.Services.AddHttpClient<PartnerClient>(c => c.BaseAddress = new("https://partner.local/"))
    .AddStandardResilienceHandler(o =>
    {
        o.CircuitBreaker.FailureRatio      = 0.5;
        o.CircuitBreaker.MinimumThroughput = 10;
        o.CircuitBreaker.SamplingDuration  = TimeSpan.FromSeconds(20);
        o.CircuitBreaker.BreakDuration     = TimeSpan.FromSeconds(15);
        o.CircuitBreaker.ShouldHandle = args => ValueTask.FromResult(
            HttpClientResiliencePredicates.IsTransient(args.Outcome)
            && args.Outcome.Result?.StatusCode != HttpStatusCode.TooManyRequests);
        o.CircuitBreaker.OnOpened = args =>
        {
            Console.WriteLine($"CB OPEN for {args.BreakDuration} because {args.Outcome.Exception?.GetType().Name ?? args.Outcome.Result?.StatusCode.ToString()}");
            return default;
        };
    })
    .SelectPipelineByAuthority();
```

Ручное управление (kill switch / maintenance window):

```csharp
var manual = new CircuitBreakerManualControl();
var state  = new CircuitBreakerStateProvider();
// в AddResilienceHandler: new CircuitBreakerStrategyOptions<HttpResponseMessage> { ManualControl = manual, StateProvider = state, ... }

app.MapPost("/admin/partner/isolate", async () => { await manual.IsolateAsync(); return Results.Ok(); });
app.MapGet("/health/partner", () => state.CircuitState.ToString());
```

Обработка в коде — быстрый fallback:

```csharp
try
{
    return await partner.GetItemAsync(id, ct);
}
catch (BrokenCircuitException)
{
    return await cache.GetLastKnownAsync(id, ct); // graceful degradation
}
```

## Грабли

> [!warning] Breaker на малом трафике молчит
> Дефолтные `MinimumThroughput = 100` + 30 с для фоновой интеграции с 1 RPM = breaker не работает никогда. Считай по своему RPS.

> [!warning] Один breaker на много хостов
> Без `SelectPipelineByAuthority` один больной хост «выключает» клиента целиком.

> [!warning] Health check через тот же клиент
> Если `/health` дергает партнёра через клиент с breaker'ом, open-состояние превратится в «unhealthy» → оркестратор перезапустит **твой** здоровый сервис. Health — про себя; зависимости — отдельной (degraded) проверкой.

> [!warning] Retry ретраит `BrokenCircuitException`
> Если в своём pipeline `ShouldHandle` у retry — «любое исключение», он будет повторять мгновенные отказы open-цепи. Исключи `BrokenCircuitException`.

## 💡 Lead-угол

Breaker — это **сигнал**, а не только защита: событие `OnOpened` должно идти в метрики и алерт («partner X circuit open > 1 мин»). Для бизнеса это часто первый индикатор инцидента у партнёра — раньше, чем партнёр сам его объявит.

## Самопроверка

> [!question]- Почему breaker не срабатывает на клиенте с 1 запросом в минуту при дефолтах?
> `MinimumThroughput = 100` за `SamplingDuration = 30 с` — порог никогда не набирается.

> [!question]- Что делает `SelectPipelineByAuthority`?
> Создаёт отдельный экземпляр pipeline (и breaker) на каждый scheme+host+port.

> [!question]- Нужно ли размыкать breaker на 404?
> Нет, если 404 — бизнес-ответ («нет такого ресурса»). Это не признак болезни зависимости.

> [!question]- Какое исключение получает код при open-цепи?
> `BrokenCircuitException` (`IsolatedCircuitException` при ручной изоляции).

## Задание

- [ ] PartnerApi `?fail=0.6`, клиент с `MinimumThroughput = 10`: увидеть открытие цепи и fallback из кэша.
- [ ] Сделать admin-эндпойнт изоляции и метрику состояния.
- [ ] Посчитать реальный RPS к каждой зависимости проекта и подобрать `MinimumThroughput`.
