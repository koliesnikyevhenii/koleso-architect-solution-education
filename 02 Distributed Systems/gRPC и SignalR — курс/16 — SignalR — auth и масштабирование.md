[[15 — SignalR — клиенты, группы и streaming|← Урок 15]] · [[00 — Оглавление|Оглавление]] · Следующий: [[17 — REST vs gRPC vs SignalR — выбор]]

# Урок 16 — SignalR: auth и масштабирование

> [!summary] Коротко
> **Auth**: браузерный WebSocket не умеет заголовок `Authorization`, поэтому JWT передаётся в **query string `access_token`**, и сервер должен явно его прочитать (`JwtBearerEvents.OnMessageReceived`). Токен проверяется **при подключении** — живое соединение переживает его `exp`. **Масштабирование**: соединения живут на конкретном сервере → нужны **sticky sessions** (если возможен fallback-транспорт) и **backplane** (Redis) или **Azure SignalR Service**, чтобы `Clients.Group/User/All` доходили до соединений на других экземплярах. **Stateful reconnect** (.NET 8+) сглаживает короткие разрывы.

## Цель

Защитить `FleetHub` JWT (операторы) и проверять права на подписку; развернуть несколько экземпляров Dashboard с Redis backplane; понимать, когда выбирать Azure SignalR Service, и какие лимиты/метрики важны.

## Термины

- **`access_token` query** — способ передать JWT для WebSockets/SSE.
- **`AccessTokenProvider`** — колбэк клиента, отдающий токен при (пере)подключении.
- **`IUserIdProvider`** — как вычислить `UserIdentifier` из claims.
- **Sticky sessions / session affinity** — все запросы соединения на один сервер.
- **Backplane** — pub/sub между серверами (Redis `AddStackExchangeRedis`).
- **Azure SignalR Service** — управляемый сервис: держит клиентские соединения сам, приложение с ним — по нескольким серверным соединениям.
- **Stateful reconnect** — буферизация и повторная отправка сообщений при коротком разрыве (`AllowStatefulReconnects`, `WithStatefulReconnect`).
- **`CloseOnAuthenticationExpiration`** — закрывать соединение, когда истекает токен.

## Теория

### Auth-поток

```mermaid
sequenceDiagram
    participant B as Browser
    participant KC as Keycloak
    participant D as Fleet.Dashboard
    B->>KC: OIDC login → access token
    B->>D: POST /hubs/fleet/negotiate (Authorization: Bearer …)
    B->>D: GET /hubs/fleet?id=…&access_token=eyJ… (WebSocket — заголовок не поставить)
    D->>D: OnMessageReceived: token из query → JwtBearer validate
    D->>D: [Authorize] на hub → OnConnectedAsync, Context.User
    Note over D: токен истёк через 5 мин — соединение живёт, пока не CloseOnAuthenticationExpiration
```

> [!warning] Токен в URL
> Query string попадает в логи прокси/сервера. Сокращайте срок жизни токена, не логируйте query для `/hubs/*`, всегда TLS.

### Масштабирование

```mermaid
flowchart TB
    LB[Load balancer, sticky sessions] --> S1[Dashboard #1: соединения A, B]
    LB --> S2[Dashboard #2: соединения C, D]
    S1 <-->|pub/sub| R[(Redis backplane)]
    S2 <-->|pub/sub| R
    BR[Clients.Group robot:r7 на #1] --> R --> S2 --> C[соединение C в группе]
```

| Вариант | Как | Плюсы | Минусы |
|---|---|---|---|
| **1 экземпляр** | — | Просто | Нет HA |
| **Redis backplane** | `AddStackExchangeRedis` + sticky sessions | Self-hosted, дёшево | Каждое сообщение идёт на все серверы; Redis — SPOF; соединения всё ещё на ваших серверах |
| **Azure SignalR Service** | `AddAzureSignalR()` | Соединения держит сервис, sticky не нужны, масштаб до сотен тысяч | Облако Azure, стоимость по units/сообщениям |
| **Без backplane, sticky only** | Каждый сервер шлёт своим | Нет Redis | `Group/User/All` видят только локальные соединения — годится, только если источник событий есть на каждом сервере (как `TelemetryBridge` из урока 15) |

Sticky sessions **не нужны**, только если все клиенты используют WebSockets и `skipNegotiation: true` (одно HTTP-соединение) — или Azure SignalR.

## Практика

### JWT для hub'а

```csharp
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = "https://keycloak.fleet.local/realms/fleet";
        o.Audience = "fleet-dashboard";
        o.MapInboundClaims = false;
        o.TokenValidationParameters.NameClaimType = "preferred_username";
        o.Events = new JwtBearerEvents
        {
            OnMessageReceived = ctx =>
            {
                var token = ctx.Request.Query["access_token"];
                if (!string.IsNullOrEmpty(token) && ctx.HttpContext.Request.Path.StartsWithSegments("/hubs"))
                    ctx.Token = token;
                return Task.CompletedTask;
            }
        };
    });

builder.Services.AddSingleton<IUserIdProvider, SubUserIdProvider>();
builder.Services.AddSignalR();

app.UseAuthentication();
app.UseAuthorization();
app.MapHub<FleetHub>("/hubs/fleet", o => o.CloseOnAuthenticationExpiration = true)
   .RequireAuthorization();

public sealed class SubUserIdProvider : IUserIdProvider
{
    public string? GetUserId(HubConnectionContext connection) => connection.User?.FindFirst("sub")?.Value;
}
```

```ts
const connection = new signalR.HubConnectionBuilder()
  .withUrl("/hubs/fleet", { accessTokenFactory: () => auth.getAccessToken() }) // свежий токен на каждый (re)connect
  .withAutomaticReconnect()
  .build();
```

С cookie-аутентификацией (тот же домен) query-токен не нужен — браузер шлёт cookie сам; тогда важна защита от CSWSH: проверка `Origin` / CORS.

### Авторизация методов и подписок

```csharp
[Authorize]
public sealed class FleetHub(IRobotAccess access) : Hub<IFleetClient>
{
    public async Task SubscribeRobot(string robotId)
    {
        if (!await access.CanViewAsync(Context.UserIdentifier!, robotId))
            throw new HubException("Access denied");
        await Groups.AddToGroupAsync(Context.ConnectionId, $"robot:{robotId}");
    }

    [Authorize(Roles = "operator")]
    public Task Teleop(string robotId, IAsyncEnumerable<TeleopInput> inputs) { ... }
}
```

Для ресурсных проверок — `IAuthorizationHandler` с `HubInvocationContext` как ресурсом (policy получает имя метода и аргументы).

### Redis backplane

```csharp
builder.Services.AddSignalR()
    .AddMessagePackProtocol()
    .AddStackExchangeRedis(builder.Configuration.GetConnectionString("redis")!, o =>
    {
        o.Configuration.ChannelPrefix = RedisChannel.Literal("fleet-dashboard"); // несколько приложений на одном Redis
    });
```

Sticky sessions на балансировщике: nginx `ip_hash`/`sticky cookie`, ALB stickiness, k8s ingress/Gateway cookie affinity, YARP `SessionAffinity`.

### Azure SignalR Service

```csharp
builder.Services.AddSignalR().AddAzureSignalR(o =>
{
    o.ConnectionString = builder.Configuration["Azure:SignalR:ConnectionString"];
    // или managed identity через endpoint + TokenCredential
});
```

Клиенты после negotiate подключаются **к сервису**, а не к вашим pod'ам; приложение может масштабироваться и деплоиться без разрыва клиентских соединений (в Default mode).

### Stateful reconnect (.NET 8+)

```csharp
app.MapHub<FleetHub>("/hubs/fleet", o => o.AllowStatefulReconnects = true);
// builder.Services.AddSignalR(o => o.StatefulReconnectBufferSize = 100_000); // байт
```

```ts
new signalR.HubConnectionBuilder().withUrl("/hubs/fleet").withStatefulReconnect().build();
```

При коротком разрыве (смена Wi-Fi) клиент возвращается в то же соединение (тот же ConnectionId, группы сохраняются), неподтверждённые сообщения переотправляются. Работает только при возврате на **тот же сервер** и только WebSockets.

### Лимиты и метрики

- Память: ~десятки KB на соединение (буферы) + группы. 10 000 соединений — норма для одного экземпляра среднего размера; больше — тест нагрузки (Crank / `Microsoft.AspNetCore.SignalR.Client` в цикле).
- Метрики .NET 8+: `signalr.server.active_connections`, `signalr.server.connection.duration`; Kestrel — `kestrel.active_connections`, `kestrel.upgraded_connections`.
- Kestrel `Limits.MaxConcurrentUpgradedConnections` — лимит WebSocket-соединений.

## Грабли

> [!warning] Забыли `OnMessageReceived`
> Hub с `[Authorize]` отвечает 401 на WebSocket, хотя negotiate прошёл — токен в query никто не прочитал.

> [!warning] Права проверены только при подключении
> Пользователя лишили роли — соединение продолжает получать группы. `CloseOnAuthenticationExpiration` + короткие токены + принудительное отключение (`Context.Abort()` / отдельный сигнал) при отзыве.

> [!warning] Backplane + мост на каждом экземпляре = дубли
> См. урок 15: с backplane источник событий должен публиковать один раз.

> [!warning] Redis упал
> Сообщения между серверами теряются, локальные доставляются. SignalR не буферизует — нужен HA Redis и алерт.

> [!warning] Нет sticky sessions при fallback-транспортах
> «No Connection with that ID» / 404 на `/hubs/fleet?id=…` — запрос попал на другой сервер.

> [!tip] .NET-аналогия
> Backplane ≈ distributed cache для «кто где подключён», Azure SignalR ≈ managed reverse proxy, который держит WebSocket'ы за вас. `access_token` в query ≈ вынужденная мера, как `?code=` в OAuth redirect.

## 💡 Архитектор-угол

- Решение «Redis vs Azure SignalR vs без backplane» — по числу соединений, облаку (AWS first → Redis/ElastiCache; Azure → SignalR Service) и требованиям HA при деплое.
- Real-time слой — отдельный сервис (Dashboard/Notification gateway), а не часть каждого микросервиса: микросервисы публикуют события в шину, gateway раздаёт по SignalR.
- Безопасность WebSocket'ов: TLS, короткие токены, проверка Origin, лимиты на сообщения/соединения на пользователя (DoS).

## Самопроверка

> [!question]- Почему JWT передаётся в query string и что из этого следует?
> Браузерный WebSocket API не позволяет задать заголовок `Authorization`. Следствия: токен в логах URL — короткий срок жизни, TLS, фильтрация логов.

> [!question]- Когда sticky sessions не нужны?
> Только WebSockets + `skipNegotiation` (одно соединение) или Azure SignalR Service.

> [!question]- Что делает Redis backplane и чего он не делает?
> Пересылает вызовы `Clients.*` между серверами. Не хранит сообщения, не гарантирует доставку, не держит соединения.

> [!question]- Чем stateful reconnect отличается от `withAutomaticReconnect`?
> Automatic reconnect создаёт новое соединение (новый ConnectionId, группы потеряны, сообщения во время разрыва потеряны). Stateful reconnect восстанавливает то же соединение и переотправляет буферизованные сообщения.

## Задание

- [ ] Включить JWT на `FleetHub` с `OnMessageReceived`, проверить 401 без токена и успешное подключение с ним.
- [ ] Ресурсная проверка в `SubscribeRobot` (оператор видит только своих роботов).
- [ ] Поднять 2 экземпляра Dashboard + Redis (docker compose) + nginx со sticky; отправить `Alert` в `all-robots` с одного экземпляра и получить на клиенте другого.
- [ ] Включить stateful reconnect и проверить разрыв Wi-Fi на 5 секунд.
