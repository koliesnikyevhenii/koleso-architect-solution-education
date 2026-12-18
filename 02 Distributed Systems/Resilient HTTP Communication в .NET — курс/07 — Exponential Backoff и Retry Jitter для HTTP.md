[[06 — Timeout Strategies|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Idempotency в HTTP]]

# Урок 7 — Exponential Backoff и Retry Jitter для HTTP

> [!summary] Коротко
> Повторять в HTTP можно только **транзиентное** (сеть, таймаут, 408, 429, 5xx) и только **безопасное для повтора** (урок 8). Паузы — **exponential + jitter + cap**, а если сервер прислал **`Retry-After`** — уважай его. Теория backoff/jitter разобрана в [[microservices architecture/Distributed Systems Resilience — курс/04 — Exponential Backoff и Jitter|соседнем курсе]]; здесь — HTTP-специфика и Polly/M.E.Http.Resilience.

## Цель

Знать, какие HTTP-исходы ретраить, как устроены `HttpRetryStrategyOptions` и встроенные предикаты, как обработать `Retry-After` и тело запроса при повторе.

## Термины

- **Transient HTTP error** — `HttpRequestException`, таймаут попытки, `408 Request Timeout`, `429 Too Many Requests`, `5xx`.
- **`HttpClientResiliencePredicates.IsTransient`** — встроенный предикат M.E.Http.Resilience для этих исходов.
- **`HttpRetryStrategyOptions`** — `RetryStrategyOptions<HttpResponseMessage>` с HTTP-дефолтами.
- **`Retry-After`** — заголовок ответа 429/503: число секунд или HTTP-дата.
- **`DecorrelatedJitterBackoffV2`** — алгоритм jitter Polly для `Exponential` + `UseJitter`.
- **Retry budget** — ограничение доли повторов; см. [[microservices architecture/Distributed Systems Resilience — курс/03 — Retry и Retry Storm|Retry Storm]].

## Теория

### Что ретраить в HTTP

| Исход | Retry? | Комментарий |
|---|---|---|
| `HttpRequestException` (connection refused/reset, DNS) | ✅ | транзиентно |
| Attempt timeout (`TimeoutRejectedException`) | ✅ (если идемпотентно) | запрос мог дойти до сервера! |
| `408 Request Timeout` | ✅ | |
| `429 Too Many Requests` | ✅ с `Retry-After` | иначе усугубишь throttling |
| `500`, `502`, `503`, `504` | ✅ | `503` часто с `Retry-After` |
| `501 Not Implemented`, `505` | ❌ ⚠️ | не пройдёт само (встроенный предикат ретраит все `>= 500` — проверь) |
| `400`, `401`, `403`, `404`, `409`, `422` | ❌ | ошибка запроса, повтор бесполезен (`401` — обнови токен, но это не retry-стратегия) |
| Отмена вызывающим (`OperationCanceledException`) | ❌ | никогда |

### Defaults

| Параметр | Polly `RetryStrategyOptions` | Standard handler |
|---|---|---|
| `MaxRetryAttempts` | 3 | 3 |
| `Delay` | 2 с | 2 с |
| `BackoffType` | **Constant** | **Exponential** |
| `UseJitter` | false | **true** |
| `MaxDelay` | null | ⚠️ проверь |
| `ShouldHandle` | любое исключение, кроме `OperationCanceledException` | `IsTransient` (500+, 408, 429, `HttpRequestException`, `TimeoutRejectedException`) |
| Методы | — | **все**, включая POST (!) |

Формулы: Linear = `Delay × AttemptNumber`, Exponential = `Delay × 2^AttemptNumber`. С jitter для Exponential — `DecorrelatedJitterBackoffV2` (медиана ≈ экспоненте, без провалов к нулю); для Constant/Linear — ±25%.

### `Retry-After`

```mermaid
sequenceDiagram
    participant C as Клиент (retry)
    participant S as PartnerApi
    C->>S: GET /items
    S-->>C: 429, Retry-After: 2
    Note over C: пауза = max(Retry-After, backoff)?<br/>или ровно Retry-After + jitter
    C->>S: GET /items (через ~2 с)
    S-->>C: 200
```

- `HttpRetryStrategyOptions` имеет свойство **`ShouldRetryAfterHeader`** (по умолчанию `true` ⚠️ — в документации learn.microsoft.com на 2026-12-18 не описано, сверь с API reference): если в ответе есть `Retry-After`, пауза берётся из него.
- Если `Retry-After` больше оставшегося бюджета — **не жди**, сразу отдавай ошибку/fallback.
- Добавь небольшой jitter поверх `Retry-After`: иначе все клиенты вернутся ровно через 2 с.

### Тело запроса при повторе

`HttpRequestMessage` **нельзя отправить дважды** — retry-handler M.E.Http.Resilience клонирует запрос на каждую попытку ⚠️. Но `StreamContent` из невоспроизводимого стрима (например, `Request.Body` входящего запроса) повторно не прочитать — буферизуй (`ByteArrayContent`, `JsonContent`) или не ретрай.

## Практика (C#)

Через standard handler (основной путь):

```csharp
.AddStandardResilienceHandler(o =>
{
    o.Retry.MaxRetryAttempts = 3;
    o.Retry.Delay = TimeSpan.FromMilliseconds(300);
    o.Retry.BackoffType = DelayBackoffType.Exponential;
    o.Retry.UseJitter = true;
    o.Retry.MaxDelay = TimeSpan.FromSeconds(3);
    o.Retry.DisableForUnsafeHttpMethods();     // POST, PATCH, PUT, DELETE, CONNECT — без повторов
    o.Retry.ShouldHandle = args => ValueTask.FromResult(
        HttpClientResiliencePredicates.IsTransient(args.Outcome)
        && args.Outcome.Result?.StatusCode is not (HttpStatusCode.NotImplemented));
});
```

Через свой pipeline с ручным `Retry-After` и бюджетом:

```csharp
.AddResilienceHandler("partner", (pipeline, ctx) =>
{
    pipeline.AddRetry(new HttpRetryStrategyOptions
    {
        MaxRetryAttempts = 3,
        BackoffType = DelayBackoffType.Exponential,
        UseJitter = true,
        Delay = TimeSpan.FromMilliseconds(300),
        DelayGenerator = args =>
        {
            var ra = args.Outcome.Result?.Headers.RetryAfter;
            TimeSpan? delay = ra?.Delta ?? (ra?.Date - DateTimeOffset.UtcNow);
            if (delay is null) return ValueTask.FromResult<TimeSpan?>(null);   // null → обычный backoff
            if (delay > TimeSpan.FromSeconds(5)) throw new BrokenCircuitException("Retry-After too long"); // не укладываемся
            var jitter = TimeSpan.FromMilliseconds(Random.Shared.Next(0, 250));
            return ValueTask.FromResult<TimeSpan?>(delay + jitter);
        },
        OnRetry = args =>
        {
            ctx.ServiceProvider.GetRequiredService<ILogger<PartnerClient>>().LogWarning(
                "Retry {Attempt} after {Delay} because {Outcome}",
                args.AttemptNumber, args.RetryDelay,
                args.Outcome.Exception?.GetType().Name ?? ((int)args.Outcome.Result!.StatusCode).ToString());
            return default;
        },
    });
    pipeline.AddTimeout(TimeSpan.FromSeconds(2)); // attempt timeout — внутри retry
});
```

> [!note] Бросать исключение из `DelayGenerator` — спорный приём
> Чище — `ShouldHandle`, который смотрит на `Retry-After` и не ретраит, если он больше бюджета. Пример выше показывает идею, выбери вариант сам.

## Грабли

> [!warning] Standard handler ретраит POST
> По умолчанию повторяются **все** методы. Один `DisableForUnsafeHttpMethods()` — и класс инцидентов «двойной платёж» закрыт. Включай повтор POST только с idempotency key (урок 8).

> [!warning] Retry на нескольких уровнях
> Retry в клиенте + retry в API Gateway + retry в SDK партнёра = 4 × 4 × 4 = 64 запроса на один пользовательский. Повторять — только на одном уровне, ближе к краю.

> [!warning] Retry на 429 без `Retry-After`
> Партнёр уже сказал «слишком много». Быстрые повторы — гарантированный бан ключа API. Минимум — длинный backoff; лучше — клиентский rate limiter (урок 11).

## 💡 Lead-угол

Стандарт команды: **«retry только в одном месте — в resilience-handler'е HTTP-клиента; только транзиентное; только идемпотентное; exponential + jitter + cap; уважаем `Retry-After`»**. Пять пунктов — пять вопросов на ревью.

## Самопроверка

> [!question]- Какие ответы HTTP считаются транзиентными в `HttpClientResiliencePredicates`?
> `HttpRequestException`, `TimeoutRejectedException`, 408, 429, 5xx (≥ 500).

> [!question]- Чем отличаются дефолты `BackoffType` в Polly и в standard handler?
> Polly — Constant без jitter; standard handler — Exponential с jitter.

> [!question]- Почему attempt timeout — повод задуматься об идемпотентности?
> Запрос мог дойти до сервера и выполниться; клиент просто не дождался ответа. Повтор может продублировать эффект.

> [!question]- Что делать, если `Retry-After` больше оставшегося бюджета?
> Не ждать: вернуть ошибку/fallback сразу (или поставить задачу в очередь).

## Задание

- [ ] PartnerApi: `?status=429&retryAfter=2`. Убедиться в логах `OnRetry`, что пауза ≈ 2 с.
- [ ] Включить `DisableForUnsafeHttpMethods()` и проверить, что POST не повторяется.
- [ ] Посчитать максимальное время вызова для своих параметров и сверить с total timeout урока 6.
