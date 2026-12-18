[[05 — IHttpClientFactory глубоко|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Exponential Backoff и Retry Jitter для HTTP]]

# Урок 6 — Timeout Strategies

> [!summary] Коротко
> В типичном .NET-клиенте **пять** уровней таймаута: `ConnectTimeout` сокета, **attempt timeout** (одна попытка), **total timeout** (весь вызов с повторами), `HttpClient.Timeout` и `CancellationToken` входящего запроса. Они должны быть **вложены**: `connect < attempt < total ≤ HttpClient.Timeout`, а total — укладываться в бюджет входящего запроса. Иначе повторы не успевают, или наоборот — запрос висит дольше, чем его ждёт пользователь.

## Цель

Уметь разложить время вызова по уровням, выбрать значения, отличить, *какой именно* таймаут сработал, и передавать дедлайн дальше по цепочке.

## Термины

- **`ConnectTimeout`** (`SocketsHttpHandler`) — лимит на DNS + TCP + TLS.
- **Attempt timeout** — лимит одной попытки (Polly `AddTimeout` **внутри** retry).
- **Total timeout** — лимит всего логического вызова (Polly `AddTimeout` **снаружи** retry).
- **`HttpClient.Timeout`** — общий лимит `SendAsync` (по умолчанию **100 с**), включая всё, что внутри цепочки handler'ов.
- **`CancellationToken`** — отмена от вызывающего (клиент закрыл браузер, shutdown, свой `CancelAfter`).
- **Timeout budget / deadline** — сколько времени осталось у входящего запроса; см. [[microservices architecture/Distributed Systems Resilience — курс/02 — Timeout и Timeout Budget|Timeout Budget]].
- **`TimeoutRejectedException`** — исключение Polly при срабатывании timeout-стратегии (не `TimeoutException`).

## Теория

### Вложенность

```mermaid
gantt
    dateFormat X
    axisFormat %s
    title Бюджет одного вызова (секунды, standard handler)
    section Входящий запрос
    CancellationToken входящего запроса :0, 30
    section HttpClient
    HttpClient.Timeout (выключен или ≥ total) :0, 30
    section Polly
    Total timeout 30s :0, 30
    Attempt 1 (10s)   :0, 10
    backoff           :10, 12
    Attempt 2 (10s)   :12, 22
    backoff           :22, 26
    Attempt 3 (≤4s до total) :26, 30
    section Socket
    ConnectTimeout    :0, 3
```

Standard handler (урок 13): **total 30 с, attempt 10 с**, 3 retry, delay 2 с exponential. Значит, третий повтор может просто не уложиться — total срежет его.

### Правило вложенности

| Уровень | Значение | Почему |
|---|---|---|
| `ConnectTimeout` | 2–5 с | недоступный хост должен отказывать быстро |
| Attempt timeout | ≈ p99.9 латентности партнёра × 1.5 | не ждать «зависшую» попытку |
| Total timeout | ≤ бюджет входящего запроса минус своя работа | пользователь не ждёт дольше |
| `HttpClient.Timeout` | `InfiniteTimeSpan` **или** ≥ total | иначе он срежет retry, причём с невнятным исключением |
| `CancellationToken` | всегда пробрасывать | отмена клиента должна останавливать и повторы |

### Как различить, что сработало

| Что сработало | Исключение (.NET 5+) | Как отличить |
|---|---|---|
| `HttpClient.Timeout` | `TaskCanceledException` | `InnerException is TimeoutException` |
| Отмена вызывающим | `TaskCanceledException` / `OperationCanceledException` | `ct.IsCancellationRequested == true` |
| Polly attempt/total timeout | `TimeoutRejectedException` | тип исключения; retry его обрабатывает |
| `ConnectTimeout` | `HttpRequestException` (inner `TaskCanceledException` / `TimeoutException`) ⚠️ | сообщение содержит connect |
| Сервер ответил 408/504 | нет исключения, `StatusCode` | ответ получен |

### Тело ответа и таймауты

`HttpClient.Timeout` и Polly-таймауты покрывают время до получения **заголовков** (при `ResponseHeadersRead`) — чтение стрима потом идёт вне их ⚠️. Для больших тел передавай `CancellationToken` с собственным `CancelAfter` в `ReadAsStreamAsync`/`CopyToAsync`.

### Передача дедлайна (deadline propagation)

HTTP не имеет стандартного заголовка дедлайна (в отличие от `grpc-timeout`). Варианты:
- считать бюджет локально: `remaining = deadline - now`, ставить attempt timeout = `min(configured, remaining)` через `TimeoutGenerator`;
- свой заголовок `X-Request-Deadline` (UTC) между своими сервисами — и проверять его на входе.

## Практика (C#)

Свой pipeline с правильной вложенностью:

```csharp
builder.Services.AddHttpClient<PartnerClient>(c =>
    {
        c.BaseAddress = new("https://partner.local/");
        c.Timeout = Timeout.InfiniteTimeSpan;
    })
    .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
    {
        ConnectTimeout = TimeSpan.FromSeconds(3),
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
    })
    .AddStandardResilienceHandler(o =>
    {
        o.TotalRequestTimeout.Timeout = TimeSpan.FromSeconds(8);
        o.AttemptTimeout.Timeout      = TimeSpan.FromSeconds(2);
        o.Retry.MaxRetryAttempts      = 2;
        o.Retry.Delay                 = TimeSpan.FromMilliseconds(200);
        // правило валидации: CircuitBreaker.SamplingDuration ≥ 2 × AttemptTimeout (урок 13)
        o.CircuitBreaker.SamplingDuration = TimeSpan.FromSeconds(10);
    });
```

Динамический attempt timeout по оставшемуся бюджету:

```csharp
var deadlineKey = new ResiliencePropertyKey<DateTimeOffset>("deadline");

pipeline.AddTimeout(new TimeoutStrategyOptions
{
    TimeoutGenerator = args =>
    {
        var configured = TimeSpan.FromSeconds(2);
        if (args.Context.Properties.TryGetValue(deadlineKey, out var deadline))
        {
            var left = deadline - DateTimeOffset.UtcNow;
            return ValueTask.FromResult(left < configured ? left : configured);
        }
        return ValueTask.FromResult(configured);
    }
});
```

Диагностика в обработчике:

```csharp
catch (TaskCanceledException ex) when (ex.InnerException is TimeoutException)
{ log.LogWarning("HttpClient.Timeout сработал — проверь вложенность таймаутов"); }
catch (OperationCanceledException) when (ct.IsCancellationRequested)
{ /* клиент ушёл — не ошибка */ }
catch (TimeoutRejectedException)
{ log.LogWarning("Polly total timeout"); }
```

## Грабли

> [!warning] `HttpClient.Timeout = 10s` + standard handler (total 30s)
> Retry никогда не дойдёт до 2–3 попытки: `HttpClient.Timeout` убьёт весь `SendAsync` через 10 с с `TaskCanceledException`. Классика после добавления `AddStandardResilienceHandler` к старому клиенту.

> [!warning] `CancelAfter` слишком маленький
> 200 мс на вызов внешнего API = ложные отказы на холодном TLS-handshake. См. реалистичные цифры в [[HttpClient Best Practices в Minimal API]].

> [!warning] Логировать отмену клиента как ошибку
> `OperationCanceledException` при `RequestAborted` — нормальная ситуация. Не засоряй ошибками алерты.

## 💡 Lead-угол

Для каждой внешней зависимости в документации сервиса — строка таблицы: **SLA партнёра (p99) → attempt → retries → total → бюджет входящего эндпойнта**. Если сумма не сходится — это видно на ревью, а не в инциденте.

## Самопроверка

> [!question]- Назови уровни таймаута по вложенности.
> ConnectTimeout < attempt timeout < total timeout ≤ HttpClient.Timeout (или Infinite), и всё в пределах CancellationToken входящего запроса.

> [!question]- Как отличить `HttpClient.Timeout` от отмены вызывающим?
> У таймаута `TaskCanceledException.InnerException is TimeoutException`; при отмене вызывающим `ct.IsCancellationRequested == true`.

> [!question]- Какие таймауты по умолчанию в standard handler?
> Total 30 с, attempt 10 с.

> [!question]- Почему attempt timeout должен быть внутри retry, а total — снаружи?
> Attempt ограничивает каждую попытку и даёт retry шанс повторить; total ограничивает весь вызов вместе с паузами.

## Задание

- [ ] Поставить `HttpClient.Timeout = 5s` + standard handler и показать, что retry обрывается. Исправить.
- [ ] Сделать `?delayMs=2500` на PartnerApi и подобрать attempt/total так, чтобы вызов укладывался в 3 с бюджета.
- [ ] Заполнить таблицу «SLA → attempt → retries → total → бюджет» для двух реальных зависимостей.
