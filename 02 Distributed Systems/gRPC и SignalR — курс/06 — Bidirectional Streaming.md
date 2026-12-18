[[05 — Client Streaming|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Deadlines и Cancellation]]

# Урок 6 — Bidirectional Streaming

> [!summary] Коротко
> **Bidirectional (duplex) streaming**: оба направления — независимые потоки сообщений в одном HTTP/2 stream. Порядок сообщений сохраняется **внутри** каждого направления, но между направлениями связи нет: это два независимых канала, а протокол «запрос → ответ» поверх них вы придумываете сами (корреляция через `seq`/`id`). Сценарии: телеуправление, чат между сервисами, интерактивные сессии, сессии агентов.

## Цель

Реализовать `Teleop`: оператор шлёт команды моторам, робот (через сервер) подтверждает каждую; разобраться с конкурентным чтением/записью, корреляцией, flow control и завершением с обеих сторон.

## Термины

- **`AsyncDuplexStreamingCall<TReq, TResp>`** — `RequestStream` + `ResponseStream`.
- **Ping-pong** — шаблон «одно сообщение → один ответ» поверх bidi (проще, но последовательный).
- **Full-duplex** — чтение и запись идут параллельно в двух задачах.
- **Correlation id / `seq`** — поле, связывающее ответ с командой.
- **Session state** — состояние, живущее столько же, сколько стрим (кто подключён, последний seq).

## Теория

```mermaid
sequenceDiagram
    participant O as Operator client
    participant A as Fleet.Api (Teleop)
    participant R as Robot link
    O->>A: TeleopCommand seq=1 (left=40,right=40)
    O->>A: TeleopCommand seq=2 (left=40,right=10)
    A->>R: apply #1
    A-->>O: TeleopAck seq=1 applied
    A->>R: apply #2
    R-->>A: E-Stop!
    A-->>O: TeleopAck seq=2 applied=false reason=ESTOP
    O->>A: END_STREAM (оператор закончил)
    A-->>O: trailers OK
```

### Две модели

| Модель | Как | Когда |
|---|---|---|
| **Ping-pong** | `await foreach (req) { await Write(Handle(req)); }` | Ответ строго на каждый запрос, порядок важен, нагрузка небольшая |
| **Full-duplex** | Читатель и писатель — отдельные задачи, общаются через `Channel<T>` | Сервер шлёт события и без запросов (E-Stop, телеметрия), высокая частота |

### Кто и когда завершает

- Клиент закончил писать → `RequestStream.CompleteAsync()` → у сервера `ReadAllAsync` завершается.
- Сервер вышел из метода → trailers → у клиента `ResponseStream` завершается (а его `WriteAsync` дальше бросит исключение).
- Корректный протокол: клиент делает half-close, сервер дописывает «хвост» ответов и выходит.

## Практика

### Сервер — full-duplex

```csharp
public override async Task Teleop(
    IAsyncStreamReader<TeleopCommand> requestStream,
    IServerStreamWriter<TeleopAck> responseStream,
    ServerCallContext context)
{
    var ct = context.CancellationToken;
    // Все записи в ответ — через ОДИН цикл-писатель
    var outbox = Channel.CreateBounded<TeleopAck>(new BoundedChannelOptions(64) { SingleReader = true });

    var writer = Task.Run(async () =>
    {
        await foreach (var ack in outbox.Reader.ReadAllAsync(ct))
            await responseStream.WriteAsync(ack, ct);
    }, ct);

    // асинхронные события от робота (E-Stop) — тоже в outbox
    using var estopSub = robotLink.OnEmergencyStop(r =>
        outbox.Writer.TryWrite(new TeleopAck { Seq = 0, Applied = false, Reason = $"ESTOP {r}" }));

    try
    {
        ulong lastSeq = 0;
        await foreach (var cmd in requestStream.ReadAllAsync(ct))
        {
            if (cmd.Seq <= lastSeq) continue;          // дубль / переупорядочивание — игнор
            lastSeq = cmd.Seq;

            var result = await robotLink.ApplyAsync(cmd.RobotId, cmd.Left, cmd.Right, ct);
            await outbox.Writer.WriteAsync(new TeleopAck
            {
                Seq = cmd.Seq, Applied = result.Ok, Reason = result.Reason ?? ""
            }, ct);
        }
    }
    finally
    {
        // клиент закончил или ушёл: безопасное состояние робота — обязательно
        await robotLink.StopMotorsAsync(CancellationToken.None);
        outbox.Writer.TryComplete();
        await writer; // дописать хвост
    }
}
```

> [!warning] Безопасность важнее красоты
> Для телеуправления реального робота обрыв стрима = **стоп моторов** (`finally`) + watchdog на самом роботе (ESP32: нет команды N мс → стоп). Сеть не должна быть единственной защитой — см. E-Stop в [[GROUND Robotic Complex]].

### Клиент — чтение и запись параллельно

```csharp
using var call = client.Teleop(cancellationToken: ct);

var reading = Task.Run(async () =>
{
    await foreach (var ack in call.ResponseStream.ReadAllAsync(ct))
    {
        if (ack.Seq == 0) Console.WriteLine($"⚠ {ack.Reason}");
        else pending.Complete(ack.Seq, ack);   // корреляция с отправленной командой
    }
}, ct);

ulong seq = 0;
await foreach (var input in joystick.ReadAllAsync(ct))   // 20 Гц
{
    var cmd = new TeleopCommand { RobotId = "r7", Left = input.L, Right = input.R, Seq = ++seq };
    pending.Register(cmd.Seq);
    await call.RequestStream.WriteAsync(cmd, ct);
}

await call.RequestStream.CompleteAsync();
await reading;   // дочитать оставшиеся ack
```

`pending` — словарь `seq → TaskCompletionSource<TeleopAck>` с таймаутом: если ack не пришёл за 300 мс, UI показывает «нет связи с роботом».

### Request/response поверх bidi

```csharp
public sealed class PendingAcks
{
    private readonly ConcurrentDictionary<ulong, TaskCompletionSource<TeleopAck>> _map = new();
    public Task<TeleopAck> Register(ulong seq)
        => _map.GetOrAdd(seq, _ => new(TaskCreationOptions.RunContinuationsAsynchronously)).Task;
    public void Complete(ulong seq, TeleopAck ack)
    { if (_map.TryRemove(seq, out var tcs)) tcs.TrySetResult(ack); }
}
```

Это ровно то, что делают JSON-RPC/MCP поверх одного соединения: id в запросе, тот же id в ответе.

## Грабли

> [!warning] Писать в один stream из нескольких задач
> `WriteAsync` не потокобезопасен ни на сервере, ни на клиенте. Один писатель + `Channel<T>`.

> [!warning] Deadlock «оба ждут»
> Клиент пишет всё и только потом читает; сервер отвечает на каждое сообщение; буферы flow control заполнились → оба ждут друг друга. Читать и писать надо **параллельно**.

> [!warning] Предположение «ответ N соответствует запросу N»
> Как только сервер шлёт асинхронные события (E-Stop), порядок ломается. Всегда явный `seq`.

> [!warning] Bidi через балансировщик и retries
> Bidi-стримы не ретраятся встроенной политикой после первого ответа и «прилипают» к одному pod на часы. Учитывайте при деплоях: переподключение с восстановлением сессии.

> [!warning] Состояние сессии в памяти pod
> Pod перезапустился → сессия потеряна. Если важно — хранить `lastSeq`/контекст во внешнем хранилище или делать протокол восстановимым.

> [!tip] .NET-аналогия
> Bidi stream ≈ `WebSocket` с типизированными сообщениями и контрактом, или пара `Channel<T>` (in/out), протянутая через сеть.

## 💡 Архитектор-угол

- Bidi — самый мощный и самый дорогой в эксплуатации тип. Первый вопрос на ревью: «нельзя ли server streaming + unary команды?» Часто можно, и это проще балансировать и ретраить.
- Bidi gRPC vs WebSocket/SignalR: gRPC — service-to-service и нативные клиенты с контрактом; SignalR — браузеры и много клиентов с группами (урок 17).
- Для телеуправления важнее latency, чем throughput: небольшие сообщения, `TCP_NODELAY` (в .NET по умолчанию для HTTP/2 через `SocketsHttpHandler`), минимум промежуточных прокси.

## Самопроверка

> [!question]- Гарантирует ли gRPC, что ответ на сообщение №3 придёт третьим?
> Нет. Гарантирован порядок внутри каждого направления, но связь между направлениями — забота протокола приложения (корреляция по `seq`).

> [!question]- Почему клиент должен читать ответы в отдельной задаче?
> Иначе при заполнении окон flow control обе стороны заблокируются на записи (deadlock), и асинхронные события сервера не будут прочитаны вовремя.

> [!question]- Что должно произойти с роботом при обрыве стрима и где это реализовать?
> Остановка моторов: в `finally` серверного метода **и** watchdog на борту — сеть может пропасть так, что сервер не узнает сразу.

> [!question]- Как сервер понимает, что оператор закончил сессию штатно?
> `ReadAllAsync` завершается без исключения (клиент сделал `CompleteAsync`).

## Задание

- [ ] Реализовать `Teleop` full-duplex с `outbox`-каналом и стоп-моторов в `finally`.
- [ ] Клиент-консоль: стрелки клавиатуры → команды 20 Гц, вывод RTT по ack.
- [ ] Сымитировать E-Stop от «робота» (таймер) — ack с `seq=0` должен прийти без запроса.
- [ ] Убить клиент через Task Manager — убедиться в логах сервера, что моторы остановлены.
