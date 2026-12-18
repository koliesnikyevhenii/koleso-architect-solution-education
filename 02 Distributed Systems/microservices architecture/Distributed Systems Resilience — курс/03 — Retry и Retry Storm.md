[[02 — Timeout и Timeout Budget|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Exponential Backoff и Jitter]]

# Урок 3 — Retry и Retry Storm

> [!summary] Коротко
> Retry лечит **редкие transient-сбои**: один из ста запросов упал из-за сетевого blip — повтор почти наверняка пройдёт. Но когда сервис упал или перегружен, retry **умножает** нагрузку на него. Если повторяют несколько слоёв, множители перемножаются: это **retry storm**, который не даёт сервису подняться.

## Цель

Знать, *что*, *где* и *сколько раз* повторять, и уметь ограничивать повторы на уровне системы (retry budget).

## Термины

- **Retryable error** — ошибка, после которой повтор имеет шанс: 408, 429, 502, 503, 504, сетевые, `TimeoutRejectedException`.
- **Non-retryable** — 400, 401, 403, 404, 409, 422, ошибки валидации/бизнес-правил.
- **Retry amplification** — во сколько раз повторы увеличивают нагрузку.
- **Retry storm** — лавина повторов во время аварии.
- **Retry budget** — ограничение доли повторов от общего трафика (например, ≤ 10%).
- **Retry-After** — заголовок 429/503: сервер сам говорит, когда приходить.

## Теория

### Когда retry помогает

| Ситуация | Retry? |
|---|---|
| 1% случайных 503 при живом сервисе | ✅ Да — классический случай |
| Сервис полностью лежит | ❌ Только тратит время и ресурсы → нужен [[06 — Circuit Breaker]] |
| Сервис перегружен (растёт латентность, 503/429) | ⚠️ Опасно: повтор добавляет нагрузку |
| 400 / 422 / 404 | ❌ Ответ не изменится |
| `POST` без idempotency key | ❌ Возможен двойной эффект → [[05 — Idempotency для безопасного retry]] |

### Умножение по слоям

```mermaid
flowchart LR
    C[Client<br/>3 retry = 4 попытки] --> G[Gateway<br/>×4]
    G --> O[OrderApi<br/>×4]
    O --> P[PaymentApi]
    style P fill:#f88
```

Каждый слой делает до 4 попыток → на PaymentApi приходит до **4 × 4 × 4 = 64** запросов на один пользовательский клик. Пока PaymentApi «болеет», нагрузка на него вырастает в десятки раз — он не поднимется никогда (metastable failure из [[01 — Модель отказов и Cascading Failures|урока 1]]).

### Правила против retry storm

1. **Повторяй в одном месте** — обычно ближе всего к зависимости (или, наоборот, только на краю). Не на каждом слое.
2. **Мало попыток**: 2–3 для синхронного пути пользователя.
3. **Backoff + jitter** — урок 4.
4. **Retry budget**: повторов не больше X% от успешных запросов за окно. Готовые реализации есть в gRPC (*retry throttling* — token bucket в service config), Envoy/Istio (`retry_budget`), Finagle. В Polly встроенного бюджета нет — ограничивают circuit breaker'ом и rate limiter'ом или пишут свой `ShouldHandle` с счётчиком.
5. **Уважай `Retry-After`** при 429/503.
6. **Учитывай timeout budget** — retry не должен выходить за total timeout ([[02 — Timeout и Timeout Budget|урок 2]]).
7. **Circuit breaker под retry** — когда отказов много, перестаём повторять совсем.

### Retry в асинхронном мире

В брокерах (RabbitMQ, Service Bus, SQS) повторы — норма ([[At-Least-Once Delivery]]), но правила те же: ограниченное число доставок, задержка между ними (delayed redelivery), **DLQ** после исчерпания и идемпотентный обработчик.

## Практика (C#)

Polly v8 — retry только для transient-ошибок:

```csharp
using Polly;
using Polly.Retry;

var pipeline = new ResiliencePipelineBuilder<HttpResponseMessage>()
    .AddRetry(new RetryStrategyOptions<HttpResponseMessage>
    {
        MaxRetryAttempts = 2,                         // всего 3 попытки
        Delay = TimeSpan.FromMilliseconds(200),
        BackoffType = DelayBackoffType.Exponential,
        UseJitter = true,                             // урок 4
        ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>()
            .Handle<TimeoutRejectedException>()
            .HandleResult(r => (int)r.StatusCode is 408 or 429 or >= 500),
        DelayGenerator = args =>                      // уважаем Retry-After
        {
            var ra = args.Outcome.Result?.Headers.RetryAfter;
            TimeSpan? d = ra?.Delta ?? (ra?.Date - DateTimeOffset.UtcNow);
            return ValueTask.FromResult(d);           // null → стандартный backoff
        },
        OnRetry = args =>
        {
            Console.WriteLine($"retry #{args.AttemptNumber + 1} after {args.RetryDelay}: " +
                              $"{args.Outcome.Exception?.Message ?? args.Outcome.Result?.StatusCode.ToString()}");
            return default;
        }
    })
    .Build();
```

> [!note] Значения по умолчанию `RetryStrategyOptions`
> `MaxRetryAttempts = 3`, `Delay = 2 s`, `BackoffType = Constant`, `UseJitter = false`, `ShouldHandle` — любые исключения, кроме `OperationCanceledException`. То есть «из коробки» повторяется и `ArgumentNullException` — `ShouldHandle` почти всегда надо задавать явно.

Простейший retry budget вручную (идея):

```csharp
// ≤ 10% повторов от числа первых попыток в скользящем окне
sealed class RetryBudget(double ratio = 0.1)
{
    private long _requests, _retries;           // в проде — окно, например, через счётчики по секундам
    public void OnRequest() => Interlocked.Increment(ref _requests);
    public bool TryAcquireRetry()
    {
        if (Interlocked.Read(ref _retries) + 1 > Interlocked.Read(ref _requests) * ratio) return false;
        Interlocked.Increment(ref _retries); return true;
    }
}
// ShouldHandle = args => ValueTask.FromResult(IsTransient(args.Outcome) && budget.TryAcquireRetry())
```

## Грабли

> [!warning] Retry на всех слоях
> Gateway + сервис + SDK (Azure SDK, AWS SDK, EF Core `EnableRetryOnFailure` — у всех свои retry!) = скрытое умножение. Проверь, что уже ретраит библиотека, прежде чем добавлять Polly.

> [!warning] Retry без timeout
> 3 попытки × 100 с дефолтного `HttpClient.Timeout` = 5 минут ожидания.

> [!warning] Retry на `OperationCanceledException` пользователя
> Если клиент ушёл (`RequestAborted`), повторять нельзя. Дефолтный `ShouldHandle` Polly это учитывает — свой предикат тоже должен.

> [!warning] 500 — не всегда transient
> Баг, дающий `NullReferenceException` на сервере, вернёт 500 и на третьей попытке. Retry только утроит логи и нагрузку. Смотри метрики: доля успехов после retry.

## 💡 Архитектор-угол

Зафиксируй в стандарте платформы **где живут retry**: например, «retry — только в исходящем `HttpClient` сервиса к своей зависимости; gateway не ретраит POST; клиентские SDK ретраят только idempotent-вызовы; глобальный retry budget 10% в service mesh». Без такого правила каждая команда добавит свой retry «на всякий случай».

## Самопроверка

> [!question]- Над сервисом 4 слоя, каждый делает 3 retry. Во сколько раз вырастет нагрузка на него при полном отказе?
> Каждый слой — 4 попытки, множители перемножаются: 4⁴ = **256** запросов на один клик пользователя.

> [!question]- Какие HTTP-коды стоит ретраить?
> 408, 429 (с учётом `Retry-After`), 502, 503, 504; 500 — осторожно. Никогда: 400, 401, 403, 404, 409, 422.

> [!question]- Что такое retry budget и чем он лучше фиксированного числа попыток?
> Ограничение доли повторов от общего трафика. В норме не мешает (повторов мало), а во время аварии автоматически отсекает лавину — нагрузка растёт максимум на X%, а не в N раз.

> [!question]- Почему retry опасен для `POST /payments`?
> Таймаут не значит, что платёж не прошёл; повтор может списать деньги дважды. Нужен idempotency key.

## Задание

- [ ] Добавить в OrderApi retry из «Практики». Прогнать `?fail=0.05` и `?fail=0.9` — сравнить успешность и нагрузку на PaymentApi (счётчик запросов в PaymentApi).
- [ ] Смоделировать retry storm: два уровня (добавить промежуточный `ProxyApi` с тем же retry). Посчитать фактическое умножение.
- [ ] Найти в рабочем проекте все места, где уже есть retry (EF `EnableRetryOnFailure`, SDK, Polly, ручные циклы), и нарисовать их на схеме вызовов.
