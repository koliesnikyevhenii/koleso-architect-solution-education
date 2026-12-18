[[14 — SignalR — Hubs, transports и протокол|← Урок 14]] · [[00 — Оглавление|Оглавление]] · Следующий: [[16 — SignalR — auth и масштабирование]]

# Урок 15 — SignalR: клиенты, группы и streaming

> [!summary] Коротко
> Адресация сообщений в SignalR: `Clients.All / Caller / Others / Client(id) / User(userId) / Group(name)` и их `Except`-варианты. Пушить можно **не только из hub'а**, но из любого места через **`IHubContext<THub, TClient>`** — например из `BackgroundService`, который читает gRPC-стрим (мост gRPC → SignalR). Hub умеет **streaming** в обе стороны (`IAsyncEnumerable<T>` / `ChannelReader<T>`) и **client results** — сервер вызывает метод клиента и ждёт ответ.

## Цель

Связать уроки 4 и 14: `TelemetryBridge` читает `WatchTelemetry` из `Fleet.Api` и раздаёт по группам `robot:{id}`; добавить .NET-клиент hub'а, server→client streaming истории, client→server streaming команд и client results для подтверждения оператором.

## Термины

- **`IHubContext<THub, TClient>`** — отправка сообщений вне hub'а (нет `Caller`, нет `Context`).
- **Group** — именованный набор соединений; создаётся неявно при добавлении, хранится в памяти сервера (или backplane).
- **User** — все соединения одного `UserIdentifier` (по умолчанию claim `NameIdentifier`; `IUserIdProvider` — своё правило).
- **Server-to-client streaming** — метод hub'а возвращает `IAsyncEnumerable<T>` или `ChannelReader<T>`.
- **Client-to-server streaming** — параметр метода hub'а `IAsyncEnumerable<T>` / `ChannelReader<T>`.
- **Client results** (.NET 7+) — `await Clients.Client(id).InvokeAsync<T>(...)` / метод `Task<T>` в strongly typed интерфейсе.
- **Hub filter** (`IHubFilter`) — аналог interceptor'а для hub'ов.

## Теория

```mermaid
flowchart LR
    API[Fleet.Api gRPC] -->|WatchTelemetry stream| BR[TelemetryBridge : BackgroundService]
    BR -->|IHubContext.Clients.Group robot:r7| HUB[(SignalR connections)]
    HUB --> O1[Оператор A — группа robot:r7]
    HUB --> O2[Оператор B — группа robot:r9]
    HUB --> O3[Админ — группа all-robots]
    O1 -->|invoke SendTeleop| H[FleetHub] -->|gRPC Teleop bidi| API
```

### Адресация

| API | Кому |
|---|---|
| `Clients.All` | Всем соединениям hub'а |
| `Clients.Caller` | Вызвавшему (только в hub'е) |
| `Clients.Others` | Всем, кроме вызвавшего |
| `Clients.Client(id)` / `Clients(ids)` | Конкретным соединениям |
| `Clients.User(userId)` / `Users(...)` | Всем вкладкам/устройствам пользователя |
| `Clients.Group(name)` / `Groups(...)` | Членам групп |
| `Clients.GroupExcept(name, ids)` / `OthersInGroup(name)` | Группе, кроме указанных |
| `Clients.AllExcept(ids)` | Всем, кроме |

### Группы — не authorization

Группа — это просто список ConnectionId. SignalR **не проверяет**, имеет ли пользователь право быть в группе — это делает ваш метод `SubscribeRobot` (урок 16). И SignalR не даёт API «перечислить участников группы» — если нужно, ведите учёт сами.

## Практика

### Мост gRPC → SignalR

```csharp
public sealed class TelemetryBridge(
    RobotService.RobotServiceClient grpc,
    IHubContext<FleetHub, IFleetClient> hub,
    ILogger<TelemetryBridge> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var delay = TimeSpan.FromSeconds(1);
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                using var call = grpc.WatchTelemetry(new WatchTelemetryRequest(), cancellationToken: stoppingToken);
                await foreach (var t in call.ResponseStream.ReadAllAsync(stoppingToken))
                {
                    if (t.PayloadCase == Telemetry.PayloadOneofCase.Heartbeat) continue;
                    delay = TimeSpan.FromSeconds(1);

                    var dto = new TelemetryDto(t.RobotId, t.At.ToDateTime(), t.Lat, t.Lon, t.BatteryDelta);
                    // fire-and-forget для конкретных клиентов: SendAsync завершается после записи в буферы соединений
                    await hub.Clients.Group($"robot:{t.RobotId}").Telemetry(dto);

                    if (t.PayloadCase == Telemetry.PayloadOneofCase.Fault)
                        await hub.Clients.Group("all-robots").Alert($"{t.RobotId}: {t.Fault.Code}");
                }
            }
            catch (RpcException ex) when (!stoppingToken.IsCancellationRequested)
            {
                log.LogWarning(ex, "gRPC telemetry stream lost");
            }
            await Task.Delay(delay, stoppingToken);
            delay = TimeSpan.FromSeconds(Math.Min(delay.TotalSeconds * 2, 30));
        }
    }
}
// builder.Services.AddHostedService<TelemetryBridge>();
```

> [!tip] Троттлинг
> Робот шлёт 5 Гц, а браузеру хватит 1 Гц — агрегируйте в мосте (последнее значение на робота раз в N мс), иначе 100 роботов × 5 Гц × 50 операторов = 25 000 сообщений/с впустую.

> [!warning] Несколько экземпляров Dashboard
> Каждый экземпляр запустит свой `TelemetryBridge` и подпишется на gRPC-стрим. Это нормально, **если** каждый пушит только своим соединениям (без backplane). С Redis backplane (урок 16) — получите дубли: тогда мост должен быть один (leader election) или без backplane, или фильтровать.

### Server-to-client streaming: история телеметрии

```csharp
public async IAsyncEnumerable<TelemetryDto> History(
    string robotId, DateTime from,
    [EnumeratorCancellation] CancellationToken ct)
{
    await foreach (var row in repo.ReadHistoryAsync(robotId, from, ct))
        yield return row.ToDto();
}
```

```ts
connection.stream("History", "r7", new Date(Date.now() - 3600_000)).subscribe({
  next: (t) => chart.push(t),
  complete: () => chart.done(),
  error: (e) => console.error(e),
});
```

Отмена со стороны клиента (`subscription.dispose()`) отменяет `ct` на сервере.

### Client-to-server streaming: поток команд джойстика

```csharp
public async Task Teleop(string robotId, IAsyncEnumerable<TeleopInput> inputs)
{
    // проверка прав — урок 16
    using var call = grpcClient.Teleop(cancellationToken: Context.ConnectionAborted);
    ulong seq = 0;
    var acks = Task.Run(async () =>
    {
        await foreach (var ack in call.ResponseStream.ReadAllAsync(Context.ConnectionAborted))
            if (!ack.Applied) await Clients.Caller.Alert($"Команда {ack.Seq} не применена: {ack.Reason}");
    });

    await foreach (var i in inputs)
        await call.RequestStream.WriteAsync(new TeleopCommand { RobotId = robotId, Left = i.L, Right = i.R, Seq = ++seq });

    await call.RequestStream.CompleteAsync();
    await acks;
}
```

```ts
const subject = new signalR.Subject<{ l: number; r: number }>();
connection.send("Teleop", "r7", subject);
joystick.onChange((l, r) => subject.next({ l, r }));
stopButton.onclick = () => subject.complete();
```

Мост браузер → SignalR → gRPC bidi → робот: браузер не умеет gRPC bidi (урок 9), SignalR закрывает этот разрыв.

### Client results: подтверждение оператором

```csharp
public interface IFleetClient
{
    Task Telemetry(TelemetryDto t);
    Task Alert(string message);
    Task<bool> ConfirmAction(string question);   // client result
}

// где-то в сервисе миссий
var ok = await hub.Clients.Client(operatorConnectionId)
    .ConfirmAction($"Отправить r7 в зону B?");   // ждёт ответа клиента
```

```ts
connection.on("ConfirmAction", async (q: string) => window.confirm(q));
```

Ограничения: только к **одному** клиенту (`Client(id)`, не группе); вызов из метода hub'а требует `MaximumParallelInvocationsPerClient > 1`; нужен таймаут через `CancellationToken`.

### .NET-клиент hub'а (тест/бот/консоль оператора)

```csharp
var connection = new HubConnectionBuilder()
    .WithUrl("https://dashboard.fleet.local/hubs/fleet", o => o.AccessTokenProvider = () => tokens.GetAsync()!)
    .AddMessagePackProtocol()
    .WithAutomaticReconnect()
    .Build();

connection.On<TelemetryDto>("Telemetry", t => Console.WriteLine($"{t.RobotId}: {t.Lat},{t.Lon}"));
connection.Reconnected += async _ => await connection.InvokeAsync("SubscribeRobot", "r7");

await connection.StartAsync();
await connection.InvokeAsync("SubscribeRobot", "r7");

await foreach (var t in connection.StreamAsync<TelemetryDto>("History", "r7", DateTime.UtcNow.AddHours(-1)))
    Console.WriteLine(t);
```

`InvokeAsync` — ждёт результат/исключение; `SendAsync` — отправил и не ждёт ответа сервера.

### Hub filter — логирование/аудит

```csharp
public sealed class AuditHubFilter(ILogger<AuditHubFilter> log) : IHubFilter
{
    public async ValueTask<object?> InvokeMethodAsync(
        HubInvocationContext ctx, Func<HubInvocationContext, ValueTask<object?>> next)
    {
        log.LogInformation("{User} → {Method}", ctx.Context.UserIdentifier, ctx.HubMethodName);
        return await next(ctx);
    }
}
// builder.Services.AddSignalR(o => o.AddFilter<AuditHubFilter>());
```

## Грабли

> [!warning] `Clients.Caller` в `IHubContext`
> Его там нет — вне hub'а нет «вызывающего». Нужно хранить ConnectionId/UserId и адресовать явно.

> [!warning] Ожидание доставки от `SendAsync`
> `await Clients.Group(...).Telemetry(...)` не означает, что клиент получил сообщение. Это at-most-once.

> [!warning] Группы в памяти при нескольких серверах
> Без backplane `Clients.Group` на сервере A не достанет соединения на сервере B (урок 16).

> [!warning] Client results без таймаута
> Клиент закрыл вкладку — сервер ждёт вечно. Всегда `CancellationToken` с таймаутом.

> [!warning] Блокирующий `await` долгой операции в `Teleop`-методе
> Пока метод выполняется, другие вызовы этого клиента ждут (если parallel invocations = 1). Для стримов — это ожидаемо, учитывайте в UX.

> [!tip] .NET-аналогия
> `IHubContext` ≈ `IHttpClientFactory` наоборот: доступ к «исходящим» клиентам из любого сервиса. Streaming hub-методы ≈ `IAsyncEnumerable` в Minimal API, client results ≈ RPC «сервер → клиент» с `TaskCompletionSource`.

## 💡 Архитектор-угол

- Мост «внутренний стрим (gRPC/Kafka) → SignalR» — типовой паттерн real-time UI. Решения: где троттлинг, один мост или по мосту на экземпляр, как клиент догоняет пропущенное (snapshot по REST).
- Группы проектируйте как **темы подписки** (`robot:{id}`, `site:{id}`, `alerts`), а не как роли. Права — при подписке.
- Client results удобны, но делают сервер зависимым от ответа браузера. Для бизнес-подтверждений чаще надёжнее команда «ждёт подтверждения» + REST-эндпоинт подтверждения.

## Самопроверка

> [!question]- Как отправить сообщение всем вкладкам одного пользователя?
> `Clients.User(userId)` — по `UserIdentifier` (claim `NameIdentifier` или свой `IUserIdProvider`).

> [!question]- Почему в мосте используется `IHubContext`, а не `FleetHub`?
> Hub transient и существует только во время вызова клиента; фоновый сервис отправляет через `IHubContext`.

> [!question]- Что проверяет SignalR при `Groups.AddToGroupAsync`?
> Ничего, кроме существования соединения. Авторизацию подписки делает ваш код.

> [!question]- Как браузер может управлять роботом через gRPC bidi, если gRPC-Web bidi не умеет?
> Через SignalR client-to-server streaming в Dashboard, который проксирует в gRPC bidi к `Fleet.Api`.

## Задание

- [ ] `TelemetryBridge` с троттлингом 1 Гц на робота, группы `robot:{id}` и `all-robots`.
- [ ] `History` как server-to-client stream + график в браузере.
- [ ] `Teleop` через SignalR client-to-server stream → gRPC bidi (из урока 6).
- [ ] .NET-консоль-клиент hub'а для smoke-теста; `ConfirmAction` с таймаутом 15 с.
