[[13 — gRPC в Kubernetes|← Урок 13]] · [[00 — Оглавление|Оглавление]] · Следующий: [[15 — SignalR — клиенты, группы и streaming]]

# Урок 14 — SignalR: Hubs, transports и протокол

> [!summary] Коротко
> **SignalR** — библиотека real-time RPC между сервером и клиентами (браузер, .NET, Java, Swift…) поверх постоянного соединения. Сервер — **Hub**: клиент вызывает методы hub'а, hub вызывает методы клиентов. Транспорт выбирается автоматически: **WebSockets → Server-Sent Events → Long Polling**, после **negotiate**-запроса. Сообщения сериализуются протоколом **JSON** или **MessagePack**. Главное отличие от gRPC: ориентирован на **много клиентов-браузеров, push и группы**, а не на контракт между сервисами.

## Цель

Поднять `FleetHub` в `Fleet.Dashboard`, понять жизненный цикл соединения и hub'а, что происходит на проводе (negotiate, handshake, кадры с разделителем `0x1E`), выбрать протокол и настроить лимиты/keepalive.

## Термины

- **Hub** — серверный класс (`Hub` / `Hub<TClient>`); **экземпляр создаётся на каждый вызов** (transient).
- **Connection** — одно логическое соединение клиента, `Context.ConnectionId`.
- **Negotiate** — `POST /hubs/fleet/negotiate`: сервер возвращает доступные транспорты и `connectionToken`.
- **Transport** — WebSockets, Server-Sent Events (только server→client + POST для client→server), Long Polling.
- **Hub protocol** — `json` (по умолчанию) или `messagepack` (бинарный, меньше и быстрее).
- **Handshake** — первое сообщение `{"protocol":"json","version":1}␞`.
- **Record separator** `0x1E` (␞) — разделитель JSON-сообщений в потоке.
- **Invocation / StreamItem / Completion / Ping / Close** — типы сообщений протокола.
- **Keep-alive / client timeout** — ping'и сервера (15 с) и таймаут клиента (30 с).

## Теория

### Соединение

```mermaid
sequenceDiagram
    participant B as Browser (@microsoft/signalr)
    participant S as Fleet.Dashboard (FleetHub)
    B->>S: POST /hubs/fleet/negotiate?negotiateVersion=1
    S-->>B: {connectionToken, availableTransports: [WebSockets, ServerSentEvents, LongPolling]}
    B->>S: GET /hubs/fleet?id=token (Upgrade: websocket)
    B->>S: {"protocol":"json","version":1}␞
    S-->>B: {}␞ (handshake ok)
    S->>S: OnConnectedAsync
    B->>S: {"type":1,"invocationId":"1","target":"SubscribeRobot","arguments":["r7"]}␞
    S-->>B: {"type":3,"invocationId":"1","result":null}␞
    S-->>B: {"type":1,"target":"Telemetry","arguments":[{...}]}␞  (push, без invocationId)
    S-->>B: {"type":6}␞  (ping каждые 15 с)
```

Типы сообщений: `1` Invocation, `2` StreamItem, `3` Completion, `4` StreamInvocation, `5` CancelInvocation, `6` Ping, `7` Close.

### Transports

| Транспорт | Направление | Когда используется |
|---|---|---|
| **WebSockets** | Полный дуплекс | По умолчанию; нужен проксей с поддержкой Upgrade (или WebSockets over HTTP/2) |
| **Server-Sent Events** | Server→client стрим; client→server — отдельные POST | Если WebSockets заблокированы |
| **Long Polling** | Повторяющиеся GET + POST | Последний fallback; самый дорогой |

Fallback — причина, почему **без WebSockets нужен sticky session** (урок 16): SSE/LP — это несколько HTTP-запросов, и все должны попасть на тот же сервер.

### Hub — transient

```mermaid
flowchart LR
    C[Вызов клиента SubscribeRobot] --> NEW[new FleetHub из DI scope]
    NEW --> M[метод] --> DISP[Dispose hub]
    STATE[Состояние между вызовами] --> X[❌ не в полях hub]
    STATE --> OK[✅ Context.Items, Groups, внешний сервис/кеш]
```

### JSON vs MessagePack

| | JSON | MessagePack |
|---|---|---|
| Размер | Больше | ~в 2–3 раза меньше |
| Отладка | Видно в DevTools | Бинарь |
| Особенности | camelCase, STJ | Регистр имён свойств важен, `DateTime` → UTC, нет `JsonPropertyName` |
| Клиент JS | Встроен | `@microsoft/signalr-protocol-msgpack` |

## Практика

### Сервер

```csharp
// Fleet.Dashboard/Program.cs
builder.Services.AddSignalR(o =>
{
    o.EnableDetailedErrors = builder.Environment.IsDevelopment();
    o.MaximumReceiveMessageSize = 32 * 1024;            // дефолт 32 KB — от клиента к серверу
    o.KeepAliveInterval = TimeSpan.FromSeconds(15);     // ping сервера
    o.ClientTimeoutInterval = TimeSpan.FromSeconds(30); // нет сообщений от клиента → разрыв (≈ 2× клиентский keepalive)
    o.MaximumParallelInvocationsPerClient = 1;          // по умолчанию вызовы одного клиента последовательны
})
.AddMessagePackProtocol();                              // Microsoft.AspNetCore.SignalR.Protocols.MessagePack

var app = builder.Build();
app.MapHub<FleetHub>("/hubs/fleet", o =>
{
    o.Transports = HttpTransportType.WebSockets | HttpTransportType.ServerSentEvents; // без long polling
});
```

```csharp
public interface IFleetClient
{
    Task Telemetry(TelemetryDto t);
    Task RobotStatusChanged(string robotId, string status);
    Task Alert(string message);
}

public sealed class FleetHub(ILogger<FleetHub> log, IRobotDirectory robots) : Hub<IFleetClient>
{
    public override async Task OnConnectedAsync()
    {
        log.LogInformation("Connected {Id} user={User}", Context.ConnectionId, Context.UserIdentifier);
        await Clients.Caller.Alert("Welcome to Fleet");
        await base.OnConnectedAsync();
    }

    public override Task OnDisconnectedAsync(Exception? exception)
    {
        log.LogInformation("Disconnected {Id}: {Error}", Context.ConnectionId, exception?.Message);
        return base.OnDisconnectedAsync(exception);
    }

    // Вызывается клиентом: connection.invoke("SubscribeRobot", "r7")
    public async Task SubscribeRobot(string robotId)
    {
        if (!await robots.ExistsAsync(robotId))
            throw new HubException($"Robot {robotId} not found"); // текст HubException уходит клиенту всегда
        await Groups.AddToGroupAsync(Context.ConnectionId, $"robot:{robotId}");
    }

    public Task UnsubscribeRobot(string robotId)
        => Groups.RemoveFromGroupAsync(Context.ConnectionId, $"robot:{robotId}");
}

public sealed record TelemetryDto(string RobotId, DateTime At, double Lat, double Lon, int Battery);
```

- `Hub<IFleetClient>` — **strongly typed**: `Clients.Caller.Alert(...)` вместо `SendAsync("Alert", ...)` с магической строкой.
- Ошибки: обычное исключение клиенту приходит как «An unexpected error occurred invoking 'X'» (детали — только с `EnableDetailedErrors`); `HubException` — текст передаётся всегда (для пользовательских ошибок).

### Клиент в браузере (TypeScript)

```ts
import * as signalR from "@microsoft/signalr";
import { MessagePackHubProtocol } from "@microsoft/signalr-protocol-msgpack";

const connection = new signalR.HubConnectionBuilder()
  .withUrl("/hubs/fleet")
  .withHubProtocol(new MessagePackHubProtocol())
  .withAutomaticReconnect()                 // 0, 2, 10, 30 с — затем сдаётся
  .configureLogging(signalR.LogLevel.Information)
  .build();

connection.on("Telemetry", (t) => renderTelemetry(t));
connection.on("Alert", (m: string) => toast(m));

connection.onreconnecting(() => showBanner("Переподключение…"));
connection.onreconnected(async () => {
  hideBanner();
  await connection.invoke("SubscribeRobot", "r7"); // группы НЕ восстанавливаются сами!
});
connection.onclose(() => showBanner("Нет связи"));

await connection.start();
await connection.invoke("SubscribeRobot", "r7");
```

> [!warning] Группы после reconnect
> Переподключение = новый `ConnectionId`; членство в группах теряется. Повторная подписка в `onreconnected` (или серверная: при `OnConnectedAsync` подписать по сохранённым предпочтениям пользователя).

### Что посмотреть в DevTools

Network → WS → `/hubs/fleet?id=…` → Messages: handshake, `type:1` invocation, `type:6` pings. С MessagePack — бинарные кадры.

## Грабли

> [!warning] Состояние в полях hub'а
> `private List<string> _subscriptions` обнуляется на каждый вызов. Состояние — в `Context.Items` (на время соединения), группах или внешнем хранилище.

> [!warning] Долгая работа внутри метода hub'а
> Вызовы одного клиента по умолчанию **последовательны** (`MaximumParallelInvocationsPerClient = 1`): долгий метод блокирует остальные вызовы этого клиента. Долгую работу — в фон, результат — push'ем.

> [!warning] 32 KB лимит
> Клиент шлёт большой JSON → соединение закрывается с ошибкой. Не раздувать лимит: большие данные — через REST/upload, в SignalR — только id.

> [!warning] Прокси без WebSockets
> nginx без `proxy_set_header Upgrade/Connection` → fallback на SSE/LP → без sticky sessions «случайные» 404 на `/negotiate`. Проверить, что реально используется WebSockets.

> [!warning] `withAutomaticReconnect` сдаётся
> После последней попытки (по умолчанию ~42 с) клиент вызывает `onclose`. Для дашборда-«киоска» — свой бесконечный retry с backoff в `onclose`.

> [!tip] .NET-аналогия
> Hub ≈ контроллер, у которого есть «обратный канал» к клиенту; `Clients.Caller` ≈ ответ, но в любой момент. Negotiate + transports ≈ HTTP content negotiation для способа доставки.

## 💡 Архитектор-угол

- SignalR — **at-most-once**: сообщения при разрыве теряются (stateful reconnect из урока 16 сглаживает короткие разрывы). Для важных событий клиент после reconnect дочитывает состояние через REST (snapshot + updates).
- Push-сообщения — **уведомления, а не источник истины**: «робот r7 сменил статус» → клиент может перезапросить карточку.
- Один hub на bounded context, а не по hub'у на сущность: соединение одно, подписки — через группы.

## Самопроверка

> [!question]- Зачем запрос negotiate?
> Сервер сообщает доступные транспорты и выдаёт `connectionToken`; клиент выбирает лучший поддерживаемый обеими сторонами транспорт.

> [!question]- Почему поле `_counter` в hub'е всегда 0?
> Hub transient — новый экземпляр на каждый вызов.

> [!question]- Чем `HubException` отличается от обычного исключения для клиента?
> Текст `HubException` передаётся клиенту всегда; у других исключений — общий текст без деталей (кроме `EnableDetailedErrors`).

> [!question]- Что потеряется при переподключении клиента?
> Членство в группах (новый ConnectionId) и сообщения, отправленные во время разрыва (если не включён stateful reconnect).

## Задание

- [ ] Создать `Fleet.Dashboard` с `FleetHub` (strongly typed) и простой HTML/TS-страницей.
- [ ] Открыть DevTools, найти negotiate, handshake, invocation и ping'и; переключить на MessagePack и сравнить размер.
- [ ] Запретить WebSockets в `MapHub` (только LongPolling) и посмотреть, как меняется трафик.
- [ ] Перезапустить сервер — убедиться, что клиент переподключился и повторно подписался на группу.
