[[06 — Bidirectional Streaming|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Interceptors]]

# Урок 7 — Deadlines и Cancellation

> [!summary] Коротко
> **Deadline** — абсолютный момент времени, к которому вызов должен завершиться; он уходит на сервер в заголовке `grpc-timeout` и становится `context.Deadline` + `context.CancellationToken`. **По умолчанию deadline бесконечен** — поэтому каждый unary-вызов должен его задавать. **Cancellation** — явная отмена клиентом (`RST_STREAM`). **Deadline propagation** протягивает остаток бюджета по цепочке сервисов, чтобы нижние звенья не работали на клиента, который уже ушёл.

## Цель

Задавать deadline на каждом вызове, корректно обрабатывать `DeadlineExceeded` и `Cancelled` с обеих сторон, включить propagation в цепочке Dashboard → Api → (Maps), связать это с timeout budget из курса по resilience.

## Термины

- **Timeout** — относительная длительность («2 секунды»); **deadline** — абсолютное время («до 12:00:02.000 UTC»). Клиент .NET принимает `DateTime deadline` (UTC).
- **`grpc-timeout`** — заголовок: `2000m` (мс), `2S`, `1M`… — сервер пересчитывает его в свой локальный deadline.
- **`StatusCode.DeadlineExceeded`** — не успели; **`StatusCode.Cancelled`** — отменили.
- **Deadline propagation** — исходящий вызов наследует `Deadline` и `CancellationToken` входящего.
- **Timeout budget** — общий бюджет запроса пользователя, который делится между хопами.

## Теория

### Почему deadline обязателен

```mermaid
flowchart LR
    U[Пользователь ждёт 3 с] --> D[Dashboard]
    D -->|без deadline| A[Fleet.Api]
    A -->|без deadline| M[Maps service — тормозит 60 с]
    M -.->|пользователь давно ушёл, но| X[A и M продолжают работать,<br/>держат потоки, соединения, DB]
```

Без deadline медленный downstream превращается в **накопление висящих вызовов** → исчерпание пулов → каскадный отказ. Подробно: [[Distributed Systems Resilience — курс/00 — Оглавление|Distributed Systems Resilience — курс]] (timeout budget, cascading failures).

### Что происходит при истечении

| Сторона | Что видит |
|---|---|
| Клиент | `RpcException(StatusCode.DeadlineExceeded)`; запрос отменяется (`RST_STREAM`) |
| Сервер | `context.CancellationToken` срабатывает в момент deadline; ответ после этого уже никому не нужен — сервер gRPC сам завершит вызов с `DeadlineExceeded` |
| Downstream (с propagation) | Получает остаток бюджета и тоже отменяется вовремя |

> [!note] Deadline ≠ гарантия, что работа не сделана
> Клиент получил `DeadlineExceeded`, но сервер мог успеть закоммитить транзакцию за миллисекунду до этого. Для операций с побочными эффектами — идемпотентность ([[Idempotency]]), прежде чем ретраить.

### Cancellation

- Клиент: `cancellationToken` в вызове или `Dispose()` объекта вызова → `RST_STREAM(CANCEL)` → на клиенте `RpcException(StatusCode.Cancelled)` (или `OperationCanceledException`, если `ThrowOperationCanceledOnCancellation = true` в `GrpcChannelOptions`).
- Сервер: тот же `context.CancellationToken`. Передавайте его **во все** async-вызовы: EF Core, HttpClient, Task.Delay.

## Практика

### Клиент: deadline на каждый вызов

```csharp
var robot = await client.GetRobotAsync(
    new GetRobotRequest { RobotId = id },
    deadline: DateTime.UtcNow.AddMilliseconds(800),
    cancellationToken: ct);
```

Обёртка-гайдлайн, чтобы не забывать — через interceptor (урок 8):

```csharp
public sealed class DefaultDeadlineInterceptor(TimeSpan timeout) : Interceptor
{
    public override AsyncUnaryCall<TResp> AsyncUnaryCall<TReq, TResp>(
        TReq request, ClientInterceptorContext<TReq, TResp> context,
        AsyncUnaryCallContinuation<TReq, TResp> continuation)
    {
        if (context.Options.Deadline is null)
            context = new(context.Method, context.Host,
                context.Options.WithDeadline(DateTime.UtcNow.Add(timeout)));
        return continuation(request, context);
    }
}
```

### Сервер: уважать токен

```csharp
public override async Task<Robot> GetRobot(GetRobotRequest request, ServerCallContext context)
{
    var remaining = context.Deadline - DateTime.UtcNow;   // DateTime.MaxValue, если deadline не задан
    if (remaining < TimeSpan.FromMilliseconds(50))
        throw new RpcException(new Status(StatusCode.DeadlineExceeded, "Not enough time budget"));

    var entity = await db.Robots.FirstOrDefaultAsync(r => r.Id == request.RobotId, context.CancellationToken);
    var position = await maps.GetPositionAsync(request.RobotId, context.CancellationToken);
    ...
}
```

### Propagation в цепочке

```csharp
// Fleet.Api вызывает Maps; deadline и отмена берутся из текущего входящего вызова
builder.Services
    .AddGrpcClient<Maps.MapsClient>(o => o.Address = new Uri("http://maps:5000"))
    .EnableCallContextPropagation(o => o.SuppressContextNotFoundErrors = true);
```

Теперь любой вызов `MapsClient` **внутри** обработки gRPC-запроса получает `deadline = context.Deadline` и `cancellationToken = context.CancellationToken`. Если задать свой deadline явно — берётся **меньший**.

Вручную (без фабрики):

```csharp
await maps.GetPositionAsync(req, new CallOptions(
    deadline: context.Deadline,
    cancellationToken: context.CancellationToken));
```

### Бюджет: Dashboard (HTTP) → Api (gRPC)

```csharp
// В Minimal API нет входящего gRPC-контекста — задаём бюджет сами
app.MapGet("/robots/{id}", async (string id, RobotService.RobotServiceClient c, CancellationToken ct) =>
{
    var deadline = DateTime.UtcNow.AddSeconds(2);   // SLA эндпоинта минус запас
    var robot = await c.GetRobotAsync(new() { RobotId = id }, deadline: deadline, cancellationToken: ct);
    return Results.Ok(robot);
});
```

`ct` здесь = `HttpContext.RequestAborted`: закрыл пользователь вкладку → отменилась вся цепочка.

### Стримы

- Подписки (`WatchTelemetry`) — без deadline, с отменой по токену (урок 4).
- Заливки (`UploadTelemetry`) — deadline «на всю операцию» с запасом.
- Для неограниченных стримов, где нужно обнаружить «зависший» peer — heartbeat + свой таймаут «нет сообщений N секунд → отменить».

## Грабли

> [!warning] Deadline не задан
> Самая частая проблема gRPC в продакшене. Дефолт — бесконечность. Ловится interceptor'ом «default deadline» + метрикой вызовов без deadline.

> [!warning] Одинаковый timeout на всех хопах
> Dashboard 5 с → Api 5 с → Maps 5 с: Api ещё ждёт Maps, когда Dashboard уже сдался. Propagation или убывающие таймауты (бюджет).

> [!warning] Retries съедают deadline
> Retry policy (урок 10) повторяет **в пределах того же deadline** — 3 попытки по 1 с не влезут в 2 с deadline. Считайте бюджет на все попытки.

> [!warning] Ловить `DeadlineExceeded` и ретраить неидемпотентное
> «Создать миссию» упала по deadline → повтор → две миссии. Сначала идемпотентный ключ.

> [!warning] `DateTime.Now` вместо `UtcNow`
> Deadline должен быть в UTC; локальное время даст сдвиг на смещение часового пояса.

> [!warning] Clock skew
> Передаётся не абсолютное время, а **оставшаяся длительность** (`grpc-timeout`), поэтому рассинхрон часов между машинами не важен. Но время в очереди сети/прокси «съедает» бюджет незаметно.

> [!tip] .NET-аналогия
> Deadline ≈ `CancellationTokenSource.CancelAfter`, который автоматически пересекает границу сервиса. Propagation ≈ передача `HttpContext.RequestAborted` во все вложенные `HttpClient`-вызовы — только сделанная за вас.

## 💡 Архитектор-угол

- В стандарт платформы: «каждый межсервисный вызов имеет deadline; deadline выводится из SLA входного запроса». Проверяется interceptor'ом и метриками, не код-ревью.
- `DeadlineExceeded` в метриках — сигнал, что бюджет не соответствует реальной latency downstream (p99). Тюнить таймауты по p99, а не «на глаз».
- Отмена — это экономия: отменённый вызов освобождает DB-соединения и CPU. Пробрасывать токен в EF Core и HttpClient — архитектурное требование, а не стиль.

## Самопроверка

> [!question]- Какой deadline у вызова, если его не указать?
> Бесконечный: `ServerCallContext.Deadline == DateTime.MaxValue`, вызов может висеть сколько угодно.

> [!question]- Входящий вызов имеет 300 мс до deadline, исходящий задан с deadline +1 с. Что будет с propagation?
> Берётся минимальный — 300 мс (остаток входящего).

> [!question]- Чем `Cancelled` отличается от `DeadlineExceeded` и кто инициирует каждый?
> `Cancelled` — клиент явно отменил (токен, dispose). `DeadlineExceeded` — истекло время; может обнаружить и клиент, и сервер.

> [!question]- Клиент получил `DeadlineExceeded` на «создать миссию». Сохранилась ли миссия?
> Неизвестно. Сервер мог успеть. Поэтому — идемпотентный ключ и/или проверка состояния, прежде чем повторять.

## Задание

- [ ] Добавить в Fleet фейковый `Maps`-сервис с задержкой 0–3 с, вызвать из `GetRobot` с `EnableCallContextPropagation`.
- [ ] Вызвать `GetRobot` с deadline 1 с и убедиться в логах Maps, что его токен отменился.
- [ ] Написать `DefaultDeadlineInterceptor` и зарегистрировать для всех клиентов.
- [ ] Посчитать бюджет: Dashboard SLA 2 с → сколько остаётся Api и Maps с учётом 2 ретраев.
