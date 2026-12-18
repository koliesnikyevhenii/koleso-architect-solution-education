[[01 — Модель отказов и Cascading Failures|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Retry и Retry Storm]]

# Урок 2 — Timeout и Timeout Budget

> [!summary] Коротко
> Timeout — самая базовая и самая важная защита: он ограничивает, сколько ресурсов вызывающий готов потратить на ожидание. В цепочке сервисов таймауты нельзя ставить независимо: у запроса есть **общий бюджет времени** (deadline), и каждый следующий шаг получает только **остаток**. Иначе внизу продолжают работать над запросом, от которого наверху уже отказались.

## Цель

Уметь выбирать значения таймаутов из данных (латентность, SLO), различать timeout на попытку и на весь запрос, и пробрасывать deadline через цепочку.

## Термины

- **Connect timeout** — ожидание TCP/TLS-соединения (`SocketsHttpHandler.ConnectTimeout`).
- **Attempt (per-try) timeout** — время на одну попытку.
- **Total (overall) timeout** — время на всю операцию, включая все retry и паузы.
- **Deadline** — абсолютный момент «после этого ответ никому не нужен».
- **Deadline propagation** — передача остатка бюджета вниз по цепочке.
- **Orphaned work** — работа, которая продолжается внизу после того, как клиент сверху сдался.
- **Cooperative cancellation** — отмена через `CancellationToken`: код сам проверяет токен.

## Теория

### Как выбрать значение

1. Возьми реальную латентность зависимости: **p99** (или p99.9) за неделю.
2. Attempt timeout ≈ p99 × 1.5–3, но **не больше**, чем ответ ещё имеет смысл.
3. Total timeout — из SLO пользовательского запроса минус собственная работа сервиса.

> Таймаут в 30 с для API, чей p99 = 120 мс, — это не «запас», а 30 с удерживаемых ресурсов на каждый зависший вызов.

### Бюджет в цепочке

```mermaid
flowchart LR
    U[Пользователь<br/>SLO 3 c] --> G[Gateway<br/>budget 2.8 c]
    G --> O[OrderApi<br/>budget 2.5 c]
    O -->|attempt ≤ 700 мс<br/>× до 3 попыток + backoff| P[PaymentApi]
    P -->|остаток бюджета| DB[(DB<br/>CommandTimeout)]
```

Правило: **таймаут вызывающего > сумма того, что он ждёт внизу**:

`total ≥ attempts × attemptTimeout + Σ backoff delays`

Пример: 3 попытки × 700 мс + паузы 100 + 200 мс = 2.4 с ≤ 2.5 с бюджета OrderApi. ✅
Если бы Gateway ждал 2 с, а OrderApi ретраил 2.4 с — последняя попытка работала бы впустую (orphaned work).

### Антипаттерн «перевёрнутые таймауты»

| Слой | Плохо | Хорошо |
|---|---|---|
| Gateway | 5 с | 10 с |
| OrderApi → Payment total | 10 с | 8 с |
| Payment → DB | 30 с | 2 с на запрос |

Сверху меньше, чем снизу, — классика: внизу продолжают работу, ресурсы тратятся, а наверху уже 504.

### Deadline propagation

- **gRPC** — встроенные deadlines; в ASP.NET Core gRPC client factory `.EnableCallContextPropagation()` прокидывает deadline и отмену входящего вызова в исходящий.
- **HTTP** — стандарта нет. Варианты: свой заголовок (`X-Request-Deadline: <unix-ms>` или `X-Timeout-Ms`), а внутри сервиса — `CancellationTokenSource.CancelAfter(remaining)`.
- Всегда связывай с `HttpContext.RequestAborted`: клиент ушёл — работу прекращаем.

### Timeout в Polly v8

- `AddTimeout(TimeSpan)` → бросает `TimeoutRejectedException`.
- Только **cooperative**: Polly отменяет `CancellationToken`, переданный в колбэк. Если код токен игнорирует — таймаут не сработает. (Pessimistic timeout из Polly v7 в v8 убран.)
- Два таймаута в pipeline: внешний (total) и внутренний (attempt) — порядок в уроке 10.

## Практика (C#)

Ручной вариант — чтобы понять механику:

```csharp
app.MapPost("/orders", async (IHttpClientFactory f, HttpContext ctx) =>
{
    // бюджет запроса: 2.5 c, но не дольше, чем клиент готов ждать
    using var budget = CancellationTokenSource.CreateLinkedTokenSource(ctx.RequestAborted);
    budget.CancelAfter(TimeSpan.FromMilliseconds(2500));

    var http = f.CreateClient("payments");
    using var attempt = CancellationTokenSource.CreateLinkedTokenSource(budget.Token);
    attempt.CancelAfter(TimeSpan.FromMilliseconds(700));

    try
    {
        var res = await http.PostAsync("/payments", null, attempt.Token);
        return res.IsSuccessStatusCode ? Results.Ok() : Results.StatusCode(502);
    }
    catch (OperationCanceledException) when (!ctx.RequestAborted.IsCancellationRequested)
    {
        return Results.StatusCode(504);
    }
});
```

То же на Polly v8:

```csharp
ResiliencePipeline pipeline = new ResiliencePipelineBuilder()
    .AddTimeout(TimeSpan.FromMilliseconds(2500))   // total
    // .AddRetry(...)                               // урок 3
    .AddTimeout(TimeSpan.FromMilliseconds(700))    // attempt
    .Build();

var res = await pipeline.ExecuteAsync(
    async ct => await http.PostAsync("/payments", null, ct),   // ct обязательно передать!
    ctx.RequestAborted);
```

И не забудь сам `HttpClient`: `client.Timeout = Timeout.InfiniteTimeSpan`, если таймаутами управляет pipeline — иначе два механизма спорят (а 100 с по умолчанию всё равно бесполезны).

## Грабли

> [!warning] Токен не передан
> `pipeline.ExecuteAsync(async ct => await http.PostAsync(url, null))` — без `ct` таймаут Polly не отменит запрос. Самая частая ошибка в код-ревью.

> [!warning] Timeout ≠ «операция не выполнилась»
> По таймауту мы не знаем результат: платёж мог пройти. Поэтому retry после таймаута требует [[05 — Idempotency для безопасного retry|идемпотентности]].

> [!warning] DB CommandTimeout по умолчанию 30 с
> EF Core / SqlClient ждут 30 с — часто больше всего бюджета запроса. Ставь `CommandTimeout` осознанно и передавай `CancellationToken` во все `ToListAsync(ct)`.

> [!warning] Таймауты в очередях
> Сообщение, пролежавшее в очереди 10 минут, может быть уже неактуальным. Для синхронных по смыслу запросов через брокер нужен TTL/expiry.

## 💡 Архитектор-угол

Таймауты — это **контракт** между командами. Фиксируй их в API-гайдлайнах: «каждая исходящая зависимость имеет attempt- и total-timeout, выведенные из p99 и SLO; значения в конфиге, не в коде; deadline пробрасывается заголовком X». Таблица timeout budget по цепочке — обязательная часть ADR на новый синхронный flow.

## Самопроверка

> [!question]- Чем attempt timeout отличается от total timeout?
> Attempt ограничивает одну попытку, total — всю операцию со всеми retry и паузами. Total должен быть ≥ attempts × attemptTimeout + сумма пауз, иначе последние попытки бессмысленны.

> [!question]- Почему таймаут Polly v8 может «не сработать»?
> Он кооперативный: отменяет `CancellationToken`. Если делегат не передаёт токен в I/O, операция продолжается.

> [!question]- Что такое orphaned work и как его избежать?
> Работа внизу цепочки после того, как вызывающий сдался. Лечится deadline propagation и правилом «таймаут сверху > суммы ожиданий снизу».

> [!question]- Почему не ставить везде 30 с «на всякий случай»?
> По Little's Law большой таймаут = много запросов в полёте при деградации зависимости = исчерпание ресурсов и каскад.

## Задание

- [ ] Снять p50/p95/p99 PaymentApi под нагрузкой (OpenTelemetry метрика `http.client.request.duration`).
- [ ] Рассчитать бюджет цепочки Gateway → OrderApi → PaymentApi → DB под SLO 3 с; оформить таблицей.
- [ ] Повторить эксперимент урока 1 с attempt+total timeout — сравнить p99 `/catalog`.
- [ ] Реализовать прокидывание заголовка `X-Request-Deadline` через `DelegatingHandler`.
