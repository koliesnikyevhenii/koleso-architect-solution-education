[[03 — Unary RPC|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Client Streaming]]

# Урок 4 — Server Streaming

> [!summary] Коротко
> **Server streaming**: клиент шлёт один запрос, сервер отвечает **потоком** сообщений в одном HTTP/2 stream, пока не завершит метод (или клиент не отменит). В .NET сервер пишет в `IServerStreamWriter<T>`, клиент читает `await foreach` из `ResponseStream.ReadAllAsync()`. Применения: подписки на события, длинные выгрузки «порциями», прогресс долгих операций.

## Цель

Реализовать `WatchTelemetry` в Fleet, понимать backpressure через HTTP/2 flow control, корректно завершать стрим (отмена, ошибка, shutdown) и не держать «мёртвые» подписки.

## Термины

- **`IServerStreamWriter<T>`** — `WriteAsync(message, ct)`; **один WriteAsync за раз** (не потокобезопасен).
- **`IAsyncStreamReader<T>`** — `MoveNext(ct)` / `Current`; расширение `ReadAllAsync(ct)` → `IAsyncEnumerable<T>`.
- **`AsyncServerStreamingCall<T>`** — клиентский объект вызова: `ResponseStream`, `ResponseHeadersAsync`, `GetStatus()`, `GetTrailers()`; `IDisposable` — dispose = отмена.
- **Backpressure** — медленный клиент → окно flow control заполнено → `WriteAsync` на сервере ждёт.
- **Fan-out** — одно событие → N подписчиков.

## Теория

```mermaid
sequenceDiagram
    participant D as Fleet.Dashboard (client)
    participant A as Fleet.Api
    participant B as Event source (Channel / broker)
    D->>A: HEADERS + WatchTelemetryRequest {robot_ids: [r7, r9]}
    loop пока не отменено
        B-->>A: Telemetry r7
        A->>D: DATA Telemetry
        B-->>A: Telemetry r9
        A->>D: DATA Telemetry
    end
    D--xA: RST_STREAM (cancel) / deadline
    A->>A: context.CancellationToken → выход из метода
    A->>D: trailers grpc-status (если завершил сервер)
```

### Модель «метод живёт, пока живёт стрим»

- Стрим закрывается, когда **метод сервера возвращает управление** → trailers `grpc-status: 0`.
- Клиент отменил / ушёл / истёк deadline → `context.CancellationToken` срабатывает → метод должен выйти. Если игнорировать токен — метод продолжит работать впустую.
- Исключение в методе после нескольких сообщений → клиент получает уже отправленные сообщения и затем `RpcException` при следующем `MoveNext`.

### Источник событий

Сервис создаётся на вызов, поэтому подписку надо делать на **singleton-источник**: in-memory broadcaster на `Channel<T>`, Redis Pub/Sub, RabbitMQ, Kafka consumer. Метод стрима — это мост «внутренняя шина → конкретный клиент».

## Практика

### Broadcaster (fan-out) на Channels

```csharp
public sealed class TelemetryHub
{
    private readonly ConcurrentDictionary<Guid, Channel<Telemetry>> _subs = new();

    public (Guid id, ChannelReader<Telemetry> reader) Subscribe()
    {
        // bounded + DropOldest: медленный подписчик теряет старое, а не роняет сервер по памяти
        var ch = Channel.CreateBounded<Telemetry>(new BoundedChannelOptions(256)
        {
            FullMode = BoundedChannelFullMode.DropOldest,
            SingleReader = true
        });
        var id = Guid.NewGuid();
        _subs[id] = ch;
        return (id, ch.Reader);
    }

    public void Unsubscribe(Guid id)
    {
        if (_subs.TryRemove(id, out var ch)) ch.Writer.TryComplete();
    }

    public void Publish(Telemetry t)
    {
        foreach (var ch in _subs.Values) ch.Writer.TryWrite(t);
    }
}
// builder.Services.AddSingleton<TelemetryHub>();
```

### Сервер

```csharp
public override async Task WatchTelemetry(
    WatchTelemetryRequest request,
    IServerStreamWriter<Telemetry> responseStream,
    ServerCallContext context)
{
    var filter = request.RobotIds.ToHashSet();
    var (id, reader) = hub.Subscribe();
    try
    {
        // Heartbeat, чтобы прокси не рвали «тихий» стрим и клиент видел, что сервер жив
        using var heartbeat = new PeriodicTimer(TimeSpan.FromSeconds(15));
        var ct = context.CancellationToken;

        var readTask = reader.WaitToReadAsync(ct).AsTask();
        var beatTask = heartbeat.WaitForNextTickAsync(ct).AsTask();

        while (!ct.IsCancellationRequested)
        {
            var done = await Task.WhenAny(readTask, beatTask);
            if (done == readTask)
            {
                if (!await readTask) break; // канал закрыт
                while (reader.TryRead(out var t))
                    if (filter.Count == 0 || filter.Contains(t.RobotId))
                        await responseStream.WriteAsync(t, ct); // backpressure тут
                readTask = reader.WaitToReadAsync(ct).AsTask();
            }
            else
            {
                await beatTask;
                await responseStream.WriteAsync(new Telemetry { Heartbeat = new Heartbeat() }, ct);
                beatTask = heartbeat.WaitForNextTickAsync(ct).AsTask();
            }
        }
    }
    catch (OperationCanceledException) when (context.CancellationToken.IsCancellationRequested)
    {
        // клиент ушёл — это норма, не ошибка
    }
    finally
    {
        hub.Unsubscribe(id);
    }
}
```

Упрощённая версия без heartbeat:

```csharp
await foreach (var t in reader.ReadAllAsync(context.CancellationToken))
    await responseStream.WriteAsync(t, context.CancellationToken);
```

### Клиент

```csharp
using var call = client.WatchTelemetry(
    new WatchTelemetryRequest { RobotIds = { "r7", "r9" } },
    cancellationToken: stoppingToken);   // без deadline: подписка бессрочная, но с отменой

try
{
    await foreach (var t in call.ResponseStream.ReadAllAsync(stoppingToken))
    {
        if (t.PayloadCase == Telemetry.PayloadOneofCase.Heartbeat) continue;
        await onTelemetry(t);
    }
    // сервер завершил стрим штатно: call.GetStatus().StatusCode == OK
}
catch (RpcException ex) when (ex.StatusCode == StatusCode.Cancelled && stoppingToken.IsCancellationRequested)
{
    // мы сами отменили
}
```

### Переподключение подписки (BackgroundService в Fleet.Dashboard)

```csharp
protected override async Task ExecuteAsync(CancellationToken stoppingToken)
{
    var delay = TimeSpan.FromSeconds(1);
    while (!stoppingToken.IsCancellationRequested)
    {
        try
        {
            using var call = client.WatchTelemetry(new WatchTelemetryRequest(), cancellationToken: stoppingToken);
            await foreach (var t in call.ResponseStream.ReadAllAsync(stoppingToken))
            {
                delay = TimeSpan.FromSeconds(1); // поток пошёл — сброс backoff
                await sink.PushAsync(t, stoppingToken); // урок 15: в SignalR
            }
        }
        catch (RpcException ex) when (ex.StatusCode is StatusCode.Unavailable or StatusCode.Internal or StatusCode.DeadlineExceeded)
        {
            log.LogWarning(ex, "Telemetry stream broken, reconnect in {Delay}", delay);
        }
        await Task.Delay(delay + TimeSpan.FromMilliseconds(Random.Shared.Next(0, 500)), stoppingToken);
        delay = TimeSpan.FromTicks(Math.Min(delay.Ticks * 2, TimeSpan.FromSeconds(30).Ticks));
    }
}
```

> [!note] Built-in retry не спасает стримы
> gRPC retry policy (урок 10) повторяет вызов, только пока **не получено ни одного ответа**. Как только пришло первое сообщение — оборванный стрим переподключает приложение. Если важно не потерять события — нужен **resume token** (`last_seq` в запросе) и сервер, умеющий отдать хвост.

### Пагинация стримом vs unary

Выгрузка 1 млн записей: unary упрётся в 4 MB и в память; стрим по 500 записей в сообщении — постоянная память на обеих сторонах. Для таких выгрузок стрим — правильный выбор.

## Грабли

> [!warning] Параллельный `WriteAsync`
> Два потока одновременно пишут в `responseStream` → `InvalidOperationException: Can't write the message because the previous write is in progress`. Сериализуйте записи через один цикл и `Channel<T>` (как выше).

> [!warning] Unbounded буфер на медленного клиента
> `Channel.CreateUnbounded` + клиент на мобильном интернете = память сервера растёт до OOM. Bounded + политика (DropOldest / отключить подписчика).

> [!warning] Игнор `CancellationToken`
> Метод крутится после ухода клиента, подписка не снимается → утечка. Всегда `finally { Unsubscribe }`.

> [!warning] Deadline на бессрочной подписке
> `deadline: +5s` для `WatchTelemetry` закроет стрим через 5 секунд с `DeadlineExceeded`. Для подписок — отмена через токен, а не deadline (или длинный deadline + переподключение).

> [!warning] Graceful shutdown
> При деплое Kestrel ждёт завершения запросов `ShutdownTimeout` (по умолчанию 30 с), бессрочные стримы его не дождутся. Подписывайтесь на `IHostApplicationLifetime.ApplicationStopping` и завершайте стримы сами (урок 13).

> [!tip] .NET-аналогия
> Server streaming ≈ `IAsyncEnumerable<T>` из Minimal API, только с бинарным контрактом и HTTP/2 flow control. Подписка ≈ `IObservable<T>` с `Subscribe/Dispose`.

## 💡 Архитектор-угол

- Long-lived стримы делают сервис **stateful по соединениям**: autoscaling, деплой и балансировка (урок 10) работают иначе. Считайте подписки как ресурс: лимит на клиента, метрика `active_streams`.
- Стрим ≠ гарантированная доставка. Если нужна at-least-once — sequence numbers + resume, либо брокер ([[At-Least-Once Delivery]]).
- Для «уведомить браузер» стрим из backend'а заканчивается в SignalR (уроки 14–15) — gRPC в браузер без gRPC-Web не попадает.

## Самопроверка

> [!question]- Клиент получил 50 сообщений, потом сервер упал. Что увидит клиент и сработает ли retry policy?
> 50 сообщений, затем `RpcException` (`Unavailable`/`Internal`) на чтении. Встроенный retry не сработает — ответ уже начат; переподключение — на приложении.

> [!question]- Как сервер узнаёт, что клиент отписался?
> `context.CancellationToken` срабатывает (клиент послал `RST_STREAM`, разорвал соединение, истёк deadline).

> [!question]- Почему подписка в сервисе идёт через singleton broadcaster?
> Экземпляр gRPC-сервиса живёт один вызов; события приходят из общего источника, а метод — только мост к конкретному клиенту.

> [!question]- Что делает `WriteAsync`, если клиент не успевает читать?
> Ждёт освобождения окна HTTP/2 flow control — естественный backpressure. Поэтому источник должен быть bounded.

## Задание

- [ ] Реализовать `TelemetryHub` + `WatchTelemetry` с heartbeat и фильтром по `robot_ids`.
- [ ] `Fleet.Robot.Sim`: генератор, который раз в 200 мс публикует телеметрию (пока напрямую в hub через тестовый endpoint).
- [ ] Клиент с переподключением; убить сервер на 10 секунд и убедиться, что клиент вернулся сам.
- [ ] Медленный клиент (`Task.Delay(1000)` на сообщение) — посмотреть, что DropOldest держит память ровной.
