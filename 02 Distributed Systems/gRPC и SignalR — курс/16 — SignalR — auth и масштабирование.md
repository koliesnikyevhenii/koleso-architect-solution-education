[[15 — SignalR — клиенты, группы и streaming|← Урок 15]] · [[00 — Оглавление|Оглавление]] · Следующий: [[17 — REST vs gRPC vs SignalR — выбор]]

# Урок 16 — SignalR: auth и масштабирование

> [!summary] Коротко
> Дашборд из урока 15 работает, но у него две дыры: **кто угодно** может подключиться и взять робота на ручное управление, а **один экземпляр** Dashboard — это одна точка отказа. Этот урок закрывает обе.
>
> **Аутентификация.** Браузерный WebSocket не умеет ставить заголовок `Authorization`. Поэтому JWT передаётся в **query string `access_token`**, и сервер должен явно его прочитать (`JwtBearerEvents.OnMessageReceived`). Токен проверяется **один раз, при подключении**: живое соединение переживает его `exp`, если не включить `CloseOnAuthenticationExpiration`.
>
> **Авторизация.** `[Authorize]` на hub'е пускает только вошедших; роль `operator` нужна для телеуправления; право смотреть конкретного робота проверяется в `SubscribeRobot` — группа сама ничего не проверяет (урок 15).
>
> **Масштабирование.** Соединение живёт на конкретном сервере. Когда экземпляров Dashboard два, нужны:
> - **sticky sessions**, если возможен fallback-транспорт;
> - **backplane** (Redis) или **Azure SignalR Service**, чтобы `Clients.Group/User/All` доходили до соединений на других экземплярах.
>
> **Stateful reconnect** (.NET 8+) сглаживает короткие разрывы: то же соединение, те же группы, недоставленные сообщения переотправляются.

## Цель

После урока ты сможешь:

1. Объяснить, почему JWT для WebSocket едет в query string, и настроить `OnMessageReceived`, не открыв утечку токена в логи.
2. Защитить hub на трёх уровнях: подключение (`[Authorize]`), метод (роль `operator`), ресурс (право видеть конкретного робота).
3. Объяснить, почему одного экземпляра SignalR-сервера недостаточно и что именно ломается при втором экземпляре.
4. Выбрать между «без backplane», Redis backplane и Azure SignalR Service по числу соединений, облаку и требованиям к деплою.
5. Настроить sticky sessions и понимать, когда они не нужны.
6. Отличать stateful reconnect от automatic reconnect и знать ограничения обоих.
7. Назвать лимиты и метрики, по которым видно, что SignalR-слой пора масштабировать.

## Где мы в курсе и зачем этот урок

Что уже есть в Fleet:

- **Урок 11 (TLS, mTLS, аутентификация в gRPC).** Роботы ходят в `Fleet.Api` по mTLS с сертификатом устройства, сервисы — с JWT в заголовке `authorization`. С gRPC всё просто: заголовок поставить можно.
- **Урок 14.** `FleetHub` в `Fleet.Dashboard`: соединение, транспорты, группы. Лимит сообщения 32 KB, keep-alive 15 с, таймаут клиента 30 с.
- **Урок 15.** Мост `TelemetryBridge` раздаёт телеметрию по группам `robot:{id}` и `all-robots`; `Teleop` проксирует джойстик в gRPC bidi; в коде стоят комментарии «проверка прав — урок 16». И предупреждение: с backplane мост на каждом экземпляре даст дубли.

Проблема 1, безопасность. Сейчас любой, кто знает адрес `/hubs/fleet`, может подписаться на любого робота и, хуже того, вызвать `Teleop`. Робот весит десятки килограммов — это не «утечка данных», а физический риск.

Проблема 2, доступность. Один экземпляр Dashboard обслуживает 50 операторов. Деплой новой версии — и все 50 одновременно теряют связь, в том числе тот, кто сейчас ведёт робота вручную. А при росте до 500 зрителей (урок 17) одного экземпляра может просто не хватить.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| JWT на hub'е, `IUserIdProvider` по `sub` | Урок 17: пункт «браузер операторов — SignalR» в ADR-007; урок 18: чек-лист «`FleetHub` с JWT» и поломка 8 «убрать `OnMessageReceived`» |
| Ресурсная авторизация `SubscribeRobot` и роль `operator` для `Teleop` | Урок 18: чек-лист «JWT для операторов, проверка claim ↔ данные»; итоговая рефлексия по безопасности |
| Redis backplane + sticky sessions | Урок 17: решение «Redis (ElastiCache), а не Azure SignalR — инфраструктура в AWS»; урок 18: поломка 9 «отключить sticky при LongPolling» |
| Один мост на кластер (leader) | Урок 18: поломка 10 «Redis backplane + мост на обоих экземплярах» |
| Stateful reconnect | Урок 19: сравнение с SSE, где переподключение делается через `Last-Event-ID` |
| Метрики `signalr.server.*` | Урок 18: «что увидел в логах/метриках» при разборе поломок |

## Термины

- **`access_token` в query** — способ передать JWT, когда заголовок поставить нельзя (WebSockets, SSE в браузере). В Fleet: `wss://dashboard.fleet.local/hubs/fleet?id=…&access_token=eyJ…`.
- **`OnMessageReceived`** — событие `JwtBearerEvents`, в котором можно сказать middleware «токен лежит вот здесь». Без него JwtBearer ищет токен только в заголовке.
- **`AccessTokenProvider` / `accessTokenFactory`** — колбэк клиента (.NET / JS), отдающий токен при каждом (пере)подключении. В Fleet он берёт свежий токен у OIDC-клиента Keycloak.
- **`IUserIdProvider`** — правило, как вычислить `UserIdentifier` соединения из claims. В Fleet — claim `sub` из токена Keycloak, чтобы `Clients.User(...)` адресовал оператора по его стабильному id.
- **`CloseOnAuthenticationExpiration`** — закрывать соединение, когда истекает токен. Без этого соединение живёт сколько угодно после `exp`.
- **CSWSH (Cross-Site WebSocket Hijacking)** — атака, при которой чужой сайт открывает WebSocket к твоему серверу от имени пользователя, используя его cookie. Защита — проверка `Origin`.
- **Sticky sessions / session affinity** — балансировщик отправляет все запросы одного клиента на один и тот же сервер. В Fleet нужно, чтобы negotiate и последующие запросы соединения попадали на один экземпляр Dashboard.
- **Backplane** — pub/sub между экземплярами сервера: вызов `Clients.Group("robot:r7")` на экземпляре #1 через Redis доходит до соединений на #2. В Fleet — Redis (`AddStackExchangeRedis`).
- **Azure SignalR Service** — управляемый сервис, который сам держит клиентские соединения; твоё приложение общается с ним через несколько серверных соединений.
- **Stateful reconnect** (.NET 8+) — буферизация и повторная отправка сообщений при коротком разрыве: клиент возвращается в **то же** соединение (`AllowStatefulReconnects`, `WithStatefulReconnect`).
- **Leader election** — выбор одного экземпляра из нескольких, который выполняет работу «в одном экземпляре». В Fleet — кто из Dashboard'ов запускает мост.

## Теория

### 1. Аналогия: пропуск на проходной и гардероб

Представь бизнес-центр с проходной.

**Пропуск проверяют на входе, а не в каждом кабинете.** Охранник смотрит пропуск один раз, когда ты проходишь турникет. Дальше ты ходишь по зданию сколько угодно — даже если пропуск истёк в обед, никто тебя не выгонит, пока ты не выйдешь и не попробуешь войти снова. Ровно так SignalR проверяет токен: один раз при подключении. Соединение — это человек внутри здания.

**Пропуск показывают в окошко, а не прикладывают к турникету.** Обычно HTTP-запрос несёт токен в заголовке `Authorization` — как карточку, которую прикладывают к считывателю. Но браузерный WebSocket API не даёт поставить свой заголовок. Поэтому токен приходится показывать «в окошко» — в адресе запроса (`?access_token=…`). Минус: всё, что написано в адресе, видит и записывает каждый, через кого проходит запрос (прокси, логи сервера).

**Пропуск в здание — это не ключ от каждого кабинета.** Войти в здание может любой сотрудник, но в серверную пустят только админов, а к сейфу — только бухгалтера. В Fleet: подключиться может любой вошедший; `Teleop` — только роль `operator`; смотреть робота r7 — только тот, кому r7 назначен.

**Гардероб и масштабирование.** В здании два гардероба на разных этажах. Ты сдал куртку в гардероб на первом этаже — забрать её можно только там. Если вахтёр отправит тебя на второй этаж, твоей куртки там нет. Это sticky sessions: соединение «сдано» конкретному серверу, и все запросы этого соединения должны попадать туда же. А объявление по громкой связи «всем сотрудникам отдела продаж» должно звучать на всех этажах — для этого этажи соединены общей линией. Это backplane.

### 2. Почему токен едет в query string

Посмотрим на поток аутентификации целиком:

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

Как читать схему:

1. Браузер получает токен у Keycloak обычным OIDC-входом.
2. **Negotiate** — обычный `POST`, здесь заголовок `Authorization` поставить можно, и клиент SignalR так и делает.
3. **Открытие WebSocket** — браузерный `new WebSocket(url)` не принимает заголовков. Клиент SignalR кладёт токен в `access_token`.
4. На сервере JwtBearer по умолчанию ищет токен только в заголовке. Если не добавить `OnMessageReceived`, negotiate пройдёт, а WebSocket получит 401. Это самая частая ошибка (см. «Грабли»).
5. После проверки токена `Context.User` заполнен, и дальше работают `[Authorize]`, роли и `UserIdentifier`.
6. **Важно:** проверка была одна. Через 5 минут токен истёк, а соединение живёт дальше и получает телеметрию.

Что из этого следует для безопасности:

| Риск | Почему возникает | Что делать |
|---|---|---|
| Токен в логах | Query string пишут nginx, ingress, Kestrel, APM | Не логировать query для `/hubs/*`, маскировать `access_token` |
| Токен живёт долго после утечки | Утёкший из логов токен можно переиспользовать до `exp` | Короткий срок жизни (5–15 мин), `accessTokenFactory` берёт свежий на каждое подключение |
| Соединение переживает токен | Проверка только при подключении | `CloseOnAuthenticationExpiration = true` — клиент переподключится со свежим токеном |
| Перехват в сети | Токен в URL виден без шифрования | Только TLS (`wss://`) |

С cookie-аутентификацией (Dashboard и страница на одном домене) query-токен не нужен — браузер сам приложит cookie к запросу WebSocket. Но тогда появляется **CSWSH**: злой сайт в соседней вкладке может открыть WebSocket к `dashboard.fleet.local`, и браузер услужливо приложит cookie оператора. Защита — проверка заголовка `Origin` (CORS-политика с явным списком разрешённых источников).

### 3. Три уровня авторизации

В Fleet разные действия требуют разного уровня доверия:

| Уровень | Вопрос | Как в SignalR | Пример в Fleet |
|---|---|---|---|
| Подключение | «Ты вообще сотрудник?» | `[Authorize]` на hub'е или `RequireAuthorization()` на `MapHub` | Без токена — 401 на подключение |
| Метод | «У тебя есть нужная роль?» | `[Authorize(Roles = "operator")]` на методе | `Teleop` — только операторы, не наблюдатели |
| Ресурс | «Этот конкретный робот — твой?» | Проверка в коде метода или `IAuthorizationHandler` с `HubInvocationContext` | Оператор объекта A не подписывается на роботов объекта B |

Первые два уровня — декларативные, атрибутами. Третий — всегда код, потому что ответ зависит от аргументов вызова (`robotId`) и данных (кому назначен робот). Именно этот уровень чаще всего забывают: «пользователь же залогинен» — да, но залогинен на другом объекте.

И отдельная проблема: **отзыв прав**. Права проверены при подключении и при подписке. Оператора сняли со смены в 14:00 — а его соединение с 9 утра продолжает получать телеметрию групп, в которые он подписан. Варианты, от простого к надёжному:

1. Короткие токены + `CloseOnAuthenticationExpiration` — доступ отвалится не позже, чем через срок жизни токена (5–15 мин).
2. Принудительное отключение: сервис доступа публикует событие «права оператора X изменены», Dashboard находит его соединения и вызывает `Context.Abort()` (для этого нужен учёт «пользователь → соединения», урок 15) или отправляет клиенту команду переподключиться.
3. Для телеуправления — проверка права **на каждом** входе в `Teleop`, а не только при подписке.

### 4. Что ломается, когда экземпляров два

Пока Dashboard один, всё просто: все соединения в одной памяти, `Clients.Group("robot:r7")` видит всех. Запускаем второй экземпляр за балансировщиком — и появляются две разные проблемы.

**Проблема A: запросы одного соединения попадают на разные серверы.** Подключение SignalR — это не один запрос. Сначала `POST /negotiate`, потом открытие транспорта. Для WebSockets дальше всё идёт по одному TCP-соединению, проблем нет. Но если WebSocket недоступен (корпоративный прокси, урок 14) и выбран Long Polling или SSE, клиент делает **много** HTTP-запросов, и каждый балансировщик может отправить на любой сервер. Сервер #2 не знает соединение, созданное на #1, — ошибка «No Connection with that ID», 404. Решение — **sticky sessions**.

**Проблема B: сообщение не доходит до соединений на другом сервере.** Оператор Анна подключена к #1, оператор Борис — к #2, оба смотрят r7. Мост на #1 вызывает `Clients.Group("robot:r7")` — сообщение получает только Анна: группа на #1 знает только локальные соединения. Решение — **backplane**: каждый вызов `Clients.*` публикуется в Redis, и все экземпляры доставляют его своим соединениям.

```mermaid
flowchart TB
    LB[Load balancer, sticky sessions] --> S1[Dashboard #1: соединения A, B]
    LB --> S2[Dashboard #2: соединения C, D]
    S1 <-->|pub/sub| R[(Redis backplane)]
    S2 <-->|pub/sub| R
    BR[Clients.Group robot:r7 на #1] --> R --> S2 --> C[соединение C в группе]
```

Как читать схему: балансировщик решает проблему A (каждое соединение «прилипает» к своему серверу). Redis решает проблему B: вызов на #1 уходит в Redis, #2 получает его и доставляет соединению C. Обрати внимание: соединения по-прежнему живут на твоих серверах, Redis их не держит — он только пересылает вызовы.

### 5. Ловушка: backplane + мост на каждом экземпляре = дубли

Вспомни предупреждение из урока 15. Без backplane каждый экземпляр запускает свой мост, читает gRPC-стрим и рассылает своим соединениям — это корректно: каждый оператор получает сообщение ровно от своего сервера.

Включаем Redis backplane — и та же схема ломается. Мост на #1 вызывает `Clients.Group("robot:r7")`, backplane доставляет это **всем** членам группы на обоих серверах. Мост на #2 делает то же самое. Каждый оператор получает каждое сообщение дважды, при трёх экземплярах — трижды. Плюс тревоги: оператор видит «r7: E-Stop» два раза и думает, что случилось два события.

Решения:

| Вариант | Как | Когда подходит |
|---|---|---|
| Один мост на кластер | Leader election (блокировка в Redis, `Lease` в Kubernetes); мост работает только у лидера | Redis backplane уже есть — самый естественный вариант |
| Мост — отдельный процесс | Отдельный Deployment с 1 репликой публикует через `IHubContext` + backplane | Хочется разделить «раздачу» и «подключения»; мост перезапускается независимо |
| Без backplane вообще | Мост на каждом экземпляре, каждый пушит только своим | Все сообщения рождаются из общего стрима, `Clients.User` и `Clients.All` между серверами не нужны |

В Fleet выбран первый вариант: Redis всё равно нужен для `Clients.User` (подтверждения, личные уведомления) и для тревог от сервиса миссий, а лидер выбирается простой блокировкой в том же Redis (задание 3).

### 6. Три варианта масштабирования

| Вариант | Как | Плюсы | Минусы |
|---|---|---|---|
| **1 экземпляр** | — | Просто | Нет HA: деплой или падение рвёт всех |
| **Redis backplane** | `AddStackExchangeRedis` + sticky sessions | Self-hosted, дёшево, работает в любом облаке | Каждое сообщение идёт на все серверы; Redis — SPOF; соединения всё ещё на твоих серверах, деплой их рвёт |
| **Azure SignalR Service** | `AddAzureSignalR()` | Соединения держит сервис, sticky не нужны, масштаб до сотен тысяч соединений, деплой приложения не рвёт клиентов | Только Azure, стоимость по units и сообщениям |
| **Без backplane, sticky only** | Каждый сервер шлёт своим | Нет Redis | `Group/User/All` видят только локальные соединения — годится, только если источник событий есть на каждом сервере (как мост из урока 15) |

Как выбирать для Fleet: 50 операторов сейчас, 500 зрителей в сценарии роста (урок 17) — это сотни соединений, один экземпляр среднего размера держит тысячи. То есть масштабируемся мы **ради доступности**, а не ради нагрузки. Инфраструктура в AWS, поэтому Azure SignalR отпадает, остаётся Redis (ElastiCache) — это решение зафиксировано в ADR-007 (урок 17). Если бы платформа была в Azure и нужен был деплой без разрыва соединений — Azure SignalR Service был бы очевидным выбором.

Про sticky sessions — когда они **не нужны**:

- все клиенты используют только WebSockets и `skipNegotiation: true` — тогда всё соединение — один запрос;
- используется Azure SignalR Service — клиенты подключаются к сервису, а не к твоим pod'ам.

Во всех остальных случаях включай sticky — иначе первый же оператор за корпоративным прокси без WebSocket получит «случайные» 404.

### 7. Короткие разрывы: automatic reconnect против stateful reconnect

Оператор с планшетом идёт по складу, планшет переключается между точками Wi-Fi — связь пропадает на 2–3 секунды. Что видит оператор?

**Automatic reconnect** (урок 14): клиент создаёт **новое** соединение. Новый ConnectionId, членство в группах потеряно (надо переподписаться в `onreconnected`), а всё, что сервер отправил за эти 3 секунды, пропало. Для карты не страшно — через секунду придёт новый снимок. Для тревоги — плохо.

**Stateful reconnect** (.NET 8+): клиент возвращается в **то же** соединение. Тот же ConnectionId, группы на месте, а сообщения, которые клиент не подтвердил, сервер переотправляет из буфера. Ограничения: работает только при возврате на **тот же сервер** (нужны sticky sessions), только через WebSockets, и буфер ограничен — долгий разрыв всё равно закончится обычным переподключением.

| | Automatic reconnect | Stateful reconnect |
|---|---|---|
| ConnectionId | Новый | Тот же |
| Группы | Потеряны, переподписка вручную | Сохранены |
| Сообщения во время разрыва | Потеряны | Переотправлены из буфера (в пределах размера) |
| Условия | Любой транспорт | WebSockets, тот же сервер, .NET 8+ на обеих сторонах |
| Для чего | Любой разрыв | Короткие разрывы (секунды) |

Они не заменяют друг друга: stateful reconnect сглаживает короткие разрывы, automatic reconnect подхватывает длинные. И ни один не делает SignalR надёжной доставкой — после долгого разрыва клиент всё равно дочитывает состояние по REST (урок 14).

## Практика

### Шаг 1. JWT для hub'а

```csharp
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = "https://keycloak.fleet.local/realms/fleet";
        o.Audience = "fleet-dashboard";
        o.MapInboundClaims = false;
        o.TokenValidationParameters.NameClaimType = "preferred_username";
        o.TokenValidationParameters.RoleClaimType = "roles";   // где лежат роли — зависит от маппера в Keycloak ⚠️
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

**Что заметить:**

- **`StartsWithSegments("/hubs")`** — токен из query принимается только для hub'ов. Для обычных API-эндпоинтов токен в URL не нужен и вреден (он попадёт в логи там, где без этого можно обойтись).
- **`MapInboundClaims = false`** — claims остаются с именами из токена (`sub`, `preferred_username`), а не превращаются в длинные URI вида `http://schemas.xmlsoap.org/...`. Поэтому `SubUserIdProvider` ищет именно `"sub"`.
- **`IUserIdProvider` по `sub`** — `sub` в Keycloak стабилен, а `preferred_username` может поменяться. `Clients.User(...)` из урока 15 теперь адресует оператора по `sub`.
- **`CloseOnAuthenticationExpiration = true`** — когда токен истекает, сервер закрывает соединение; клиент с `withAutomaticReconnect` переподключается, `accessTokenFactory` отдаёт свежий токен. Оператор видит кратковременный баннер «переподключение», зато соединение с истёкшими правами не живёт вечно. Не забудь переподписаться на группы в `onreconnected`.
- **`RoleClaimType`** — роли в Keycloak по умолчанию лежат во вложенном `realm_access.roles`; чтобы `[Authorize(Roles = "operator")]` работал, настрой маппер, который кладёт их в плоский claim `roles`, или преобразуй claims в `OnTokenValidated`.

### Шаг 2. Авторизация методов и подписок

```csharp
[Authorize]
public sealed class FleetHub(IRobotAccess access, RobotService.RobotServiceClient grpcClient) : Hub<IFleetClient>
{
    public async Task SubscribeRobot(string robotId)
    {
        if (!await access.CanViewAsync(Context.UserIdentifier!, robotId))
            throw new HubException("Access denied");
        await Groups.AddToGroupAsync(Context.ConnectionId, $"robot:{robotId}");
    }

    [Authorize(Roles = "operator")]
    public async Task Teleop(string robotId, IAsyncEnumerable<TeleopInput> inputs)
    {
        if (!await access.CanDriveAsync(Context.UserIdentifier!, robotId))
            throw new HubException("Access denied");
        // ... дальше — проксирование в gRPC bidi из урока 15
    }
}
```

**Что заметить:**

- **`HubException("Access denied")`** — текст `HubException` клиент видит всегда (урок 14). Не пиши в нём лишнего: «робот r7 принадлежит объекту B» — уже утечка информации.
- **Проверка до `AddToGroupAsync`** — группа ничего не проверяет (урок 15), значит, проверка обязана стоять раньше.
- **`CanDriveAsync` отдельно от `CanViewAsync`** — смотреть робота и управлять им — разные права. Роль `operator` говорит «умеет управлять вообще», `CanDriveAsync` — «может управлять **этим** роботом прямо сейчас» (назначен, не на обслуживании).
- **`IRobotAccess`** — сервис проверки прав (кэш назначений «оператор → роботы» из БД). Его вызывают при каждой подписке, поэтому он должен быть быстрым.

Для ресурсных проверок без кода в каждом методе — `IAuthorizationHandler` с `HubInvocationContext` как ресурсом: policy получает имя метода и аргументы.

```csharp
public sealed class RobotAccessRequirement : IAuthorizationRequirement;

public sealed class RobotAccessHandler(IRobotAccess access)
    : AuthorizationHandler<RobotAccessRequirement, HubInvocationContext>
{
    protected override async Task HandleRequirementAsync(
        AuthorizationHandlerContext ctx, RobotAccessRequirement req, HubInvocationContext hub)
    {
        if (hub.HubMethodArguments.FirstOrDefault() is string robotId
            && await access.CanViewAsync(hub.Context.UserIdentifier!, robotId))
            ctx.Succeed(req);
    }
}

// builder.Services.AddAuthorization(o => o.AddPolicy("RobotAccess", p => p.AddRequirements(new RobotAccessRequirement())));
// builder.Services.AddSingleton<IAuthorizationHandler, RobotAccessHandler>();
// [Authorize(Policy = "RobotAccess")] public Task SubscribeRobot(string robotId) => ...
```

**Что заметить:** handler полагается на соглашение «первый аргумент — `robotId`». Это удобно, когда таких методов много (`SubscribeRobot`, `History`, `Teleop`), но соглашение надо держать во всех методах, иначе проверка молча вернёт отказ. Для двух-трёх методов явная проверка в коде проще и понятнее.

### Шаг 3. Redis backplane

```csharp
builder.Services.AddSignalR()
    .AddMessagePackProtocol()
    .AddStackExchangeRedis(builder.Configuration.GetConnectionString("redis")!, o =>
    {
        o.Configuration.ChannelPrefix = RedisChannel.Literal("fleet-dashboard"); // несколько приложений на одном Redis
    });
```

**Что заметить:**

- **Пакет** — `Microsoft.AspNetCore.SignalR.StackExchangeRedis`. Код hub'а и моста не меняется: `Clients.Group(...)` сам уходит через Redis.
- **`ChannelPrefix`** — если на том же Redis живёт ещё одно приложение с SignalR (или staging и prod на одном кластере — так делать не стоит, но бывает), без префикса их сообщения перемешаются.
- **Каждое сообщение идёт на все экземпляры**, даже если на экземпляре нет ни одного члена группы. Для Fleet с троттлингом (урок 15: сотни сообщений в секунду) это ничего не стоит. Для сотен тысяч сообщений в секунду — уже повод смотреть на Azure SignalR или шардирование.

Sticky sessions на балансировщике — по месту развёртывания:

| Где | Как включить |
|---|---|
| nginx | `ip_hash` или `sticky cookie` (последнее — в nginx Plus) |
| AWS ALB | Target group → Stickiness (cookie на основе балансировщика) |
| Kubernetes ingress-nginx | `nginx.ingress.kubernetes.io/affinity: cookie` |
| Gateway API | Session persistence в `HTTPRoute` ⚠️ (поддержка зависит от реализации) |
| YARP | `SessionAffinity` в конфигурации кластера |

Пример для nginx в лабе (docker compose, два экземпляра Dashboard):

```nginx
upstream dashboard {
    ip_hash;                       # sticky по IP клиента — для лабы достаточно
    server dashboard1:8080;
    server dashboard2:8080;
}

server {
    listen 443 ssl;
    location /hubs/ {
        proxy_pass http://dashboard;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;     # без этих двух строк WebSocket не поднимется (урок 14)
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120s;                    # больше keep-alive SignalR (15 с), иначе nginx рвёт тихие соединения
    }
}

# в log_format для /hubs/ не пишем $request_uri / $args — там access_token
```

**Что заметить:** `ip_hash` плохо работает, если все операторы выходят в интернет через один NAT диспетчерской — все попадут на один экземпляр. В проде используй cookie-affinity. И не забудь про логи: стандартный `combined`-формат nginx пишет полный URI вместе с `access_token`.

### Шаг 4. Один мост на кластер

С backplane мост должен работать только на одном экземпляре (раздел 5). Простейший вариант — блокировка в том же Redis с продлением.

```csharp
public sealed class LeaderGate(IConnectionMultiplexer redis, ILogger<LeaderGate> log)
{
    private static readonly RedisKey Key = "fleet-dashboard:bridge-leader";
    private readonly string _me = $"{Environment.MachineName}:{Guid.NewGuid():N}";
    private static readonly TimeSpan Ttl = TimeSpan.FromSeconds(10);

    // Возвращает токен, который отменяется, когда лидерство потеряно.
    public async Task<CancellationToken> WaitForLeadershipAsync(CancellationToken ct)
    {
        var db = redis.GetDatabase();
        while (!await db.LockTakeAsync(Key, _me, Ttl))
            await Task.Delay(TimeSpan.FromSeconds(3), ct);

        log.LogInformation("Bridge leadership acquired by {Me}", _me);
        var lost = CancellationTokenSource.CreateLinkedTokenSource(ct);
        _ = Task.Run(async () =>
        {
            while (!lost.IsCancellationRequested)
            {
                await Task.Delay(Ttl / 3, lost.Token).ContinueWith(_ => { });
                if (!await db.LockExtendAsync(Key, _me, Ttl)) { log.LogWarning("Bridge leadership lost"); lost.Cancel(); }
            }
        });
        return lost.Token;
    }
}

// В ThrottledTelemetryBridge (урок 15):
// protected override async Task ExecuteAsync(CancellationToken stoppingToken)
// {
//     while (!stoppingToken.IsCancellationRequested)
//     {
//         var leaderToken = await leader.WaitForLeadershipAsync(stoppingToken);
//         try { await Task.WhenAll(ReadLoopAsync(leaderToken), PushLoopAsync(leaderToken)); }
//         catch (OperationCanceledException) when (!stoppingToken.IsCancellationRequested) { /* потеряли лидерство — ждём снова */ }
//     }
// }
```

**Что заметить:**

- **TTL 10 секунд и продление каждые ~3 секунды.** Если экземпляр-лидер упал, блокировка истечёт сама, и через ≤ 10 секунд мост поднимется на другом экземпляре. Это время без телеметрии на экранах — его стоит знать и записать.
- **Потеря лидерства отменяет мост.** Если Redis на время недоступен и продление не удалось, мост останавливается, а не продолжает работать параллельно с новым лидером. Лучше секунда тишины, чем дубли.
- **Это упрощённая блокировка.** Для лабы и для задачи «не дублировать телеметрию» её достаточно: краткий период двух лидеров даст лишь дубли сообщений, а не порчу данных. В Kubernetes можно взять `Lease` из `coordination.k8s.io` вместо Redis.

### Шаг 5. Azure SignalR Service

```csharp
builder.Services.AddSignalR().AddAzureSignalR(o =>
{
    o.ConnectionString = builder.Configuration["Azure:SignalR:ConnectionString"];
    // или managed identity через endpoint + TokenCredential
});
```

**Что заметить:**

- **Клиенты после negotiate подключаются к сервису**, а не к твоим pod'ам: negotiate возвращает адрес Azure SignalR и токен доступа к нему. Приложение держит с сервисом несколько серверных соединений.
- **Деплой без разрыва клиентов** (в Default mode): pod'ы приложения можно перезапускать, а WebSocket'ы операторов остаются у сервиса. Для Fleet это было бы главным аргументом — оператор, ведущий робота, не теряет связь при выкатке.
- **Sticky sessions и Redis не нужны** — маршрутизацию делает сервис.
- **Managed identity вместо строки подключения** — в проде секрет в конфигурации не нужен ⚠️ (сверь способ настройки с текущей версией `Microsoft.Azure.SignalR`).

### Шаг 6. Stateful reconnect (.NET 8+)

```csharp
app.MapHub<FleetHub>("/hubs/fleet", o =>
{
    o.AllowStatefulReconnects = true;
    o.CloseOnAuthenticationExpiration = true;
});
builder.Services.AddSignalR(o => o.StatefulReconnectBufferSize = 100_000); // байт, по умолчанию ~100 KB ⚠️
```

```ts
new signalR.HubConnectionBuilder()
  .withUrl("/hubs/fleet", { accessTokenFactory: () => auth.getAccessToken() })
  .withStatefulReconnect()
  .withAutomaticReconnect()
  .build();
```

**Что заметить:**

- **Исправление относительно исходного урока:** там `AllowStatefulReconnects` и `CloseOnAuthenticationExpiration` настраивались в двух разных вызовах `MapHub` для одного пути — так нельзя, нужен один вызов с обеими опциями.
- **Включается на обеих сторонах**: сервер разрешает (`AllowStatefulReconnects`), клиент просит (`withStatefulReconnect`). Иначе — обычное поведение.
- **При коротком разрыве** (смена Wi-Fi) клиент возвращается в то же соединение: тот же ConnectionId, группы сохраняются, неподтверждённые сообщения переотправляются.
- **Работает только при возврате на тот же сервер** и только через WebSockets — значит, sticky sessions в Fleet нужны вдвойне.
- **Размер буфера** — компромисс. 100 KB при сообщениях телеметрии по ~100 байт и потоке ~5 сообщений в секунду на оператора — это много секунд истории. Когда буфер заполнен, сервер ждёт подтверждений клиента, отправка этому клиенту замедляется.
- **`withAutomaticReconnect` оставляем** — для разрывов, которые stateful reconnect не покрывает (долгий разрыв, смена сервера, истёкший токен).

### Шаг 7. Лимиты и метрики

- **Память:** порядка десятков KB на соединение (буферы) + группы. 10 000 соединений — норма для одного экземпляра среднего размера; больше — нагрузочный тест (Crank или `Microsoft.AspNetCore.SignalR.Client` в цикле). Для Fleet (50–500 соединений) один экземпляр с запасом держит нагрузку; два экземпляра — ради доступности.
- **Метрики .NET 8+:** `signalr.server.active_connections`, `signalr.server.connection.duration`; Kestrel — `kestrel.active_connections`, `kestrel.upgraded_connections`.
- **Kestrel `Limits.MaxConcurrentUpgradedConnections`** — лимит WebSocket-соединений на экземпляр (по умолчанию не ограничен). Стоит выставить, чтобы перегруженный экземпляр отказывал новым подключениям, а не деградировал для всех.
- **Лимит на пользователя** — оператор, открывший 30 вкладок, или скрипт, открывающий соединения в цикле, — это DoS. Учёт «пользователь → соединения» (урок 15) позволяет отказать в `OnConnectedAsync`, если соединений больше N.

**Что заметить:** `connection.duration` — неочевидно полезная метрика. Если средняя длительность соединения вдруг упала с часов до минут, значит, что-то их рвёт: истекающие токены без переподключения, прокси с коротким таймаутом, падающие pod'ы. Это видно раньше, чем жалобы операторов.

## Грабли

> [!warning] Забыли `OnMessageReceived`
> **Симптом:** hub с `[Authorize]` отвечает 401 на открытие WebSocket, хотя negotiate прошёл успешно. **Почему:** negotiate несёт токен в заголовке, а WebSocket — в query, который JwtBearer по умолчанию не читает. **Что делать:** `OnMessageReceived`, который берёт `access_token` для путей `/hubs`.

> [!warning] Права проверены только при подключении
> **Симптом:** оператора лишили роли, а он продолжает получать телеметрию групп и может управлять роботом. **Почему:** токен проверяется при подключении, права на группу — при подписке; дальше никто не перепроверяет. **Что делать:** `CloseOnAuthenticationExpiration` + короткие токены + принудительное отключение (`Context.Abort()` / отдельный сигнал) при отзыве; для `Teleop` — проверка права на каждом входе.

> [!warning] Токен в логах
> **Симптом:** в логах nginx, ingress или APM видны строки `/hubs/fleet?id=…&access_token=eyJ…`. **Почему:** стандартные форматы логов пишут полный URI. **Что делать:** не логировать query для `/hubs/*` или маскировать `access_token`; короткий срок жизни токена, чтобы утёкший из логов быстро стал бесполезен.

> [!warning] Backplane + мост на каждом экземпляре = дубли
> **Симптом:** после включения Redis каждый оператор видит каждую тревогу дважды. **Почему:** каждый экземпляр рассылает одно и то же событие, а backplane доставляет каждую рассылку всем (раздел 5). **Что делать:** один мост на кластер (leader election, шаг 4) или мост — отдельный процесс.

> [!warning] Redis упал
> **Симптом:** часть операторов перестала получать тревоги, хотя Dashboard работает. **Почему:** сообщения между серверами теряются, локальные доставляются; SignalR ничего не буферизует. **Что делать:** HA Redis (реплика + автоматический failover, ElastiCache Multi-AZ), алерт на ошибки подключения к Redis, клиент после переподключения дочитывает состояние по REST.

> [!warning] Нет sticky sessions при fallback-транспортах
> **Симптом:** «No Connection with that ID» / 404 на `/hubs/fleet?id=…` у части пользователей, обычно за корпоративным прокси. **Почему:** без WebSocket клиент делает много HTTP-запросов, и балансировщик раскидывает их по разным серверам. **Что делать:** sticky sessions на балансировщике или только WebSockets + `skipNegotiation`.

> [!warning] Cookie-аутентификация без проверки Origin
> **Симптом:** аудит безопасности находит, что сторонняя страница может подключиться к hub'у от имени оператора. **Почему:** браузер прикладывает cookie к WebSocket-запросу с любого сайта (CSWSH). **Что делать:** CORS-политика с явным списком источников, проверка `Origin`; или токен в query вместо cookie.

> [!tip] .NET-аналогия
> Backplane ≈ distributed cache для «кто где подключён», Azure SignalR ≈ managed reverse proxy, который держит WebSocket'ы за тебя. `access_token` в query ≈ вынужденная мера, как `?code=` в OAuth redirect.

## 💡 Архитектор-угол

- **Решение «Redis vs Azure SignalR vs без backplane» — по числу соединений, облаку и требованиям HA при деплое.** AWS first → Redis (ElastiCache); Azure → SignalR Service; если все события рождаются из общего стрима и личные сообщения не нужны — можно обойтись без backplane. В Fleet масштабирование нужно ради доступности, а не нагрузки, — это стоит записать в ADR явно, иначе через год кто-то «оптимизирует» до одного экземпляра.
- **Real-time слой — отдельный сервис** (Dashboard / Notification gateway), а не часть каждого микросервиса. Микросервисы публикуют события в шину (см. [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|курс EDA]]), gateway раздаёт их по SignalR. Тогда backplane, sticky sessions и аутентификация WebSocket'ов настраиваются в одном месте.
- **Безопасность WebSocket'ов — отдельный пункт threat model:** TLS, короткие токены, проверка Origin, лимиты на сообщения и соединения на пользователя (DoS), отзыв прав для долгих соединений. Для Fleet к этому добавляется физическая безопасность: право на `Teleop` — самое чувствительное в системе.
- **«Что происходит при деплое»** — вопрос, который стоит задать про любой real-time слой. С Redis backplane выкатка рвёт соединения перезапускаемого pod'а; значит, нужен rolling update по одному pod'у, graceful shutdown и клиенты, которые переподключаются без участия человека.

## Самопроверка

> [!question]- Почему JWT для SignalR передаётся в query string и что из этого следует?
> Браузерный WebSocket API не позволяет задать заголовок `Authorization`. Следствия: токен попадает в логи URL, поэтому короткий срок жизни, только TLS, фильтрация логов; на сервере нужен `OnMessageReceived`, иначе токен никто не прочитает.

> [!question]- Токен оператора истёк через 10 минут после подключения. Что произойдёт с соединением?
> По умолчанию ничего — соединение живёт дальше, токен проверялся только при подключении. С `CloseOnAuthenticationExpiration = true` сервер закроет соединение, клиент переподключится и возьмёт свежий токен через `accessTokenFactory`.

> [!question]- Какие три уровня авторизации есть у `FleetHub` и какой чаще всего забывают?
> Подключение (`[Authorize]`), метод (роль `operator` для `Teleop`), ресурс (право видеть или вести конкретного робота). Чаще всего забывают ресурсный уровень — он требует кода, атрибутом его не выразить.

> [!question]- Когда sticky sessions не нужны?
> Когда все клиенты используют только WebSockets + `skipNegotiation` (одно соединение) или используется Azure SignalR Service.

> [!question]- Что делает Redis backplane и чего он не делает?
> Пересылает вызовы `Clients.*` между серверами. Не хранит сообщения, не гарантирует доставку, не держит соединения и не убирает необходимость в sticky sessions.

> [!question]- Почему с Redis backplane мост телеметрии должен работать на одном экземпляре?
> Каждый экземпляр рассылал бы одно и то же событие, а backplane доставляет каждую рассылку всем членам группы на всех серверах — операторы получали бы дубли. Нужен leader election или отдельный процесс-мост.

> [!question]- Чем stateful reconnect отличается от `withAutomaticReconnect`?
> Automatic reconnect создаёт новое соединение: новый ConnectionId, группы потеряны, сообщения во время разрыва потеряны. Stateful reconnect восстанавливает то же соединение и переотправляет буферизованные сообщения, но только через WebSockets, на тот же сервер и для коротких разрывов.

> [!question]- Почему Fleet выбрал Redis backplane, а не Azure SignalR Service, и что изменилось бы в Azure?
> Инфраструктура в AWS, соединений сотни — Redis (ElastiCache) дешевле и проще. В Azure главным аргументом за SignalR Service был бы деплой без разрыва клиентских соединений: оператор, ведущий робота, не терял бы связь при выкатке.

## Задание

> [!info] Перед началом
> Нужны `Fleet.Dashboard` из уроков 14–15 и Keycloak с realm `fleet` (подними в docker compose; заведи двух пользователей: `anna` с ролью `operator` и назначенными роботами r1–r5, `boris` без роли `operator`, назначен r6–r10). Заметки — в `lab/16-signalr-auth-scale.md`.

- [ ] **1.** Включить JWT на `FleetHub` с `OnMessageReceived`, проверить 401 без токена и успешное подключение с ним.

> [!info] Как делать задание 1
> **Зачем.** Увидеть своими глазами, почему negotiate проходит, а WebSocket — нет, и закрыть самую частую ошибку SignalR-аутентификации. Плюс проверить, что токен не утекает в логи.
>
> **Как это выглядит на реальных проектах.** Аутентификация hub'а — пункт чек-листа ревью: `OnMessageReceived` только для `/hubs`, `CloseOnAuthenticationExpiration`, маскирование `access_token` в логах прокси и APM, короткий срок жизни токена.
>
> **Как делать.**
> 1. Добавь JWT по шагу 1, но **без** `OnMessageReceived`. Подключись с токеном и найди в DevTools: negotiate — 200, WebSocket — 401. Запиши это в заметку.
> 2. Добавь `OnMessageReceived` — подключение проходит.
> 3. Подключись без токена — 401 на negotiate.
> 4. Поставь в Keycloak срок жизни токена 2 минуты, включи `CloseOnAuthenticationExpiration` и посмотри, как клиент переподключается со свежим токеном. Проверь, что группы восстанавливаются в `onreconnected`.
> 5. Найди в логах Kestrel/nginx строки с `access_token` и настрой маскирование.
>
> **Готово, когда:** без `OnMessageReceived` WebSocket даёт 401, с ним — подключается; без токена — 401; через 2 минуты соединение закрывается и восстанавливается само, телеметрия продолжает идти; в логах нет `access_token` в открытом виде.
>
> **Время:** 1–1,5 ч.

- [ ] **2.** Ресурсная проверка в `SubscribeRobot` (оператор видит только своих роботов) и роль `operator` для `Teleop`.

> [!info] Как делать задание 2
> **Зачем.** Ресурсную авторизацию забывают чаще всего, а в Fleet за ней стоит физическая безопасность: управлять роботом должен только назначенный оператор.
>
> **Как это выглядит на реальных проектах.** Права хранятся в сервисе или таблице назначений, кэшируются на минуты; на каждый чувствительный метод есть тест «чужой пользователь получает отказ».
>
> **Как делать.**
> 1. Реализуй `IRobotAccess` с назначениями в памяти: `anna` → r1–r5, `boris` → r6–r10.
> 2. Добавь проверки из шага 2 в `SubscribeRobot`, `History` и `Teleop`.
> 3. Проверь четыре случая и запиши результат в таблицу: `anna` подписывается на r3 / на r7; `boris` подписывается на r7 / вызывает `Teleop` для r7.
> 4. Сымитируй отзыв прав: убери у `anna` робота r3 и вызови для её соединений `Abort()` (или дождись истечения токена). Проверь, что после переподключения подписка на r3 отклоняется.
>
> **Готово, когда:** `anna` видит r3, но получает «Access denied» на r7; `boris` видит r7, но не может вызвать `Teleop` (нет роли); после отзыва права `anna` теряет телеметрию r3 не позже чем через срок жизни токена; в заметке есть таблица случаев.
>
> **Время:** 1 ч.

- [ ] **3.** Поднять 2 экземпляра Dashboard + Redis (docker compose) + nginx со sticky; отправить `Alert` в `all-robots` с одного экземпляра и получить на клиенте другого; сделать мост единственным.

> [!info] Как делать задание 3
> **Зачем.** Воспроизвести обе проблемы второго экземпляра (sticky и backplane) и ловушку дублей, а потом закрыть все три. Это ровно та конфигурация, которая зафиксирована в ADR-007 урока 17.
>
> **Как это выглядит на реальных проектах.** В docker compose / Kubernetes два и более экземпляра Dashboard за ingress с cookie-affinity, HA Redis, мост с leader election и метрикой «кто сейчас лидер».
>
> **Как делать.**
> 1. Собери docker compose: `dashboard1`, `dashboard2`, `redis`, `nginx` по шагу 3 (с `Upgrade`/`Connection`), `keycloak`, `fleet-api`, `robot-sim`.
> 2. **Без Redis:** подключи консоль-клиент из урока 15 к `dashboard2`, отправь `Alert` в `all-robots` через тестовый эндпоинт `dashboard1` — клиент ничего не получит. Запиши.
> 3. **С Redis:** добавь `AddStackExchangeRedis` — клиент получает `Alert`. Но телеметрия теперь приходит дважды (два моста). Посчитай и запиши.
> 4. Добавь `LeaderGate` из шага 4 — дубли исчезают.
> 5. Останови контейнер с лидером и измерь, через сколько секунд телеметрия возобновится на клиенте.
> 6. Отключи WebSockets на клиенте (только Long Polling) и проверь, что со sticky всё работает, а без `ip_hash` появляются 404.
>
> **Шаблон заметки:**
>
> ```markdown
> | Конфигурация | Alert с #1 дошёл до клиента на #2? | Дубли телеметрии? | Комментарий |
> |---|---|---|---|
> | Без Redis | | | |
> | Redis, мост на каждом | | | |
> | Redis + LeaderGate | | | |
>
> Время перехвата лидерства при падении: … с
> ```
>
> **Готово, когда:** таблица заполнена; с Redis и `LeaderGate` `Alert` доходит между экземплярами, а дублей нет; перехват лидерства укладывается примерно в TTL блокировки (≤ 10–13 с); Long Polling без sticky воспроизводит 404, со sticky — работает.
>
> **Время:** 2–2,5 ч.

- [ ] **4.** Включить stateful reconnect и проверить разрыв Wi-Fi на 5 секунд.

> [!info] Как делать задание 4
> **Зачем.** Понять на практике, что именно спасает stateful reconnect, а что нет, и выбрать размер буфера осознанно.
>
> **Как это выглядит на реальных проектах.** Stateful reconnect включают для мобильных и планшетных клиентов, которые часто меняют сеть; размер буфера выбирают по потоку сообщений на клиента и допустимой длине разрыва; длинные разрывы всё равно закрываются snapshot по REST.
>
> **Как делать.**
> 1. Включи stateful reconnect по шагу 6 на сервере и клиенте.
> 2. Сымитируй разрыв на 5 секунд: в DevTools → Network → Offline, или отключи Wi-Fi на ноутбуке, или `docker network disconnect` для контейнера с клиентом.
> 3. Сравни с выключенным stateful reconnect: ConnectionId до и после, потерянные сообщения (нумеруй тестовые `Alert` по порядку), нужна ли переподписка на группы.
> 4. Повтори с разрывом на 60 секунд — убедись, что дальше работает обычное переподключение.
> 5. Посчитай для Fleet: сколько секунд разрыва покрывает буфер 100 KB при твоём потоке сообщений на оператора.
>
> **Готово, когда:** с stateful reconnect после 5-секундного разрыва ConnectionId тот же, ни один нумерованный `Alert` не потерян, переподписки нет; без него — новый ConnectionId и пропуски; после 60 секунд срабатывает обычный reconnect; в заметке есть расчёт буфера.
>
> **Время:** 45–60 мин.
