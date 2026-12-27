[[10 — Load Balancing|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Версионирование контрактов]]

# Урок 11 — Authentication, TLS и mTLS

> [!summary] Коротко
> Пока Fleet работал в лаборатории, любой мог открыть канал к `Fleet.Api` и отправить роботу команду «вперёд». В этом уроке мы отвечаем на два вопроса: **с кем мы говорим** и **что ему можно**.
>
> Безопасность gRPC устроена в два слоя:
> 1. **Безопасность канала** (channel security). **TLS** шифрует соединение и доказывает клиенту, что сервер настоящий. **mTLS** (mutual TLS) в придачу доказывает серверу, кто клиент: клиент тоже показывает сертификат. Так удобно опознавать роботов и сервисы.
> 2. **Безопасность вызова** (call security). В metadata каждого вызова лежит токен, обычно JWT: кто пользователь или сервис и какие у него права.
>
> В ASP.NET Core gRPC использует ту же аутентификацию и авторизацию, что и REST: `[Authorize]`, policies, `context.GetHttpContext().User`. Новых механизмов учить не нужно, нужно правильно выбрать, кого чем опознавать.
>
> Итог для Fleet: операторы входят с JWT от Keycloak или Entra ID, `Fleet.Dashboard` ходит в `Fleet.Api` по client credentials, а каждый робот предъявляет свой сертификат.

## Цель

После урока ты сможешь:

1. Объяснить, чем защита канала (TLS, mTLS) отличается от защиты вызова (JWT) и почему в production нужны обе.
2. Выбрать способ аутентификации для каждого участника Fleet: оператора, сервиса, робота, внешнего партнёра.
3. Включить JWT на gRPC-сервере и настроить policies так, чтобы роли действительно проверялись.
4. Подставлять токен в каждый вызов клиента через `CallCredentials` и понимать, почему клиент отказывается слать токен по `http://`.
5. Настроить mTLS: Kestrel требует сертификат, сервер доверяет только своему CA, робот получает свою идентичность из сертификата.
6. Решить, где в Kubernetes терминируется TLS, и не открыть дыру через подделанный заголовок.
7. Описать жизненный цикл сертификата робота: выпуск, продление, отзыв украденного.

## Где мы в курсе и зачем этот урок

Что уже есть в лаборатории Fleet:

- **Уроки 3–6.** У `RobotService` есть все четыре типа вызовов: карточка робота (unary), подписка на телеметрию (server streaming), пакетная выгрузка с борта (client streaming), телеуправление (bidirectional).
- **Урок 7.** У каждого вызова есть deadline, а потеря связи при телеуправлении останавливает робота.
- **Урок 8.** Есть interceptors: логирование, метрики, обработка ошибок в одном месте. Сюда же сегодня добавится фильтр, чтобы токены не попадали в логи.
- **Урок 10.** Dashboard балансирует вызовы по нескольким подам `Fleet.Api` через client-side LB или L7-proxy.

И вот проблема. Все эти вызовы пока анонимны. В `Teleop` может зайти кто угодно, кто знает адрес. Робот `r7` может выгрузить телеметрию от имени `r9`, и на дашборде появится робот, который «стоит» там, где его нет. Сервис и пользователь неотличимы. Для системы, которая двигает железо весом 80 кг по складу с людьми, это неприемлемо.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| JWT-политики `teleop` и `robot` на `Fleet.Api` | Урок 13: тот же манифест в Kubernetes, секреты и Keycloak в кластере |
| Сертификаты роботов от своего CA | Урок 13: cert-manager выпускает сертификаты подам; урок 18: «украли робота» в практикуме |
| Решение «где терминируется TLS» | Урок 13: Gateway API и mesh |
| Client credentials Dashboard → Api | Урок 16: SignalR-хаб Dashboard сам проверяет JWT операторов |
| Правило «не логировать authorization» | Урок 8 (interceptor) дополняется; урок 18: разбор логов в практикуме |
| Связка «claim робота ↔ данные в сообщении» | Урок 12: при версионировании контракта поле `robot_id` нельзя «потерять» |

## Термины

- **TLS** (Transport Layer Security) — протокол, который шифрует соединение и доказывает клиенту подлинность сервера по его сертификату. Во время рукопожатия стороны договариваются через **ALPN** о протоколе `h2`, то есть HTTP/2, без которого gRPC не работает. Пример: Dashboard открывает `https://api.fleet.local` и проверяет, что сертификат выдан именно на `api.fleet.local`.
- **Сертификат** — «паспорт» сервера или клиента: открытый ключ плюс имя (CN, SAN) плюс подпись того, кто выдал (CA). Пример: сертификат `CN=robot-r7`, подписанный «Fleet Robots CA».
- **CA** (certificate authority, удостоверяющий центр) — тот, кто подписывает сертификаты. Публичные CA (Let's Encrypt и другие) подписывают сертификаты сайтов. **Внутренний CA** — свой, для роботов и сервисов компании. Пример: «Fleet Robots CA» существует только у нас, и сертификат, подписанный им, может получить только наш робот.
- **mTLS** (mutual TLS, взаимный TLS) — TLS, в котором клиент тоже показывает сертификат, а сервер проверяет его цепочку до доверенного CA. Пример: робот `r7` подключается к `Fleet.Api` и предъявляет `robot-r7.pfx`.
- **`ChannelCredentials`** — настройка безопасности канала в `Grpc.Net.Client`: `SecureSsl` или `Insecure`. Одна на весь канал.
- **`CallCredentials`** — способ добавлять metadata, обычно токен, к **каждому** вызову. Токен может меняться между вызовами, например обновиться перед истечением.
- **Bearer token** — токен в заголовке `authorization: Bearer <jwt>`. «Bearer» значит «предъявитель»: у кого токен, тот и прав. Поэтому токен нельзя светить в логах и слать по незашифрованному каналу.
- **JWT** (JSON Web Token) — подписанный токен с claims: кто (`sub`), для кого (`aud`), до когда (`exp`), какие роли. Пример: оператор Анна получила JWT с ролью `operator` от Keycloak.
- **Claim** — одно утверждение в токене или сертификате: `role = operator`, `robot_id = r7`.
- **Client credentials flow** — способ OAuth 2.0 получить токен сервису без пользователя: сервис предъявляет свой client id и секрет (или сертификат) и получает токен. Пример: `Fleet.Dashboard` получает токен для вызова `Fleet.Api`.
- **Token exchange** (RFC 8693) / **On-Behalf-Of** — обмен токена пользователя на новый токен для следующего сервиса с более узкими правами. Пример: Dashboard обменивает токен Анны на токен с audience `fleet-api`.
- **SPIFFE / SVID** — стандарт идентичности рабочих нагрузок (workloads): имя вида `spiffe://fleet/ns/prod/sa/api` и выданный под него сертификат (SVID). Обычно его выдаёт service mesh или SPIRE.
- **Certificate pinning / allow-list** — проверка, что сертификат выдан именно нашим CA или совпадает по отпечатку (thumbprint), а не просто «любым доверенным».
- **`Unauthenticated` (16) / `PermissionDenied` (7)** — коды статуса gRPC: «я не знаю, кто ты» и «я знаю, кто ты, но тебе нельзя».

## Теория

### 1. Что может пойти не так без защиты: одна смена на складе

Представь утро на складе, где работает Fleet. 100 роботов развозят коробки, в диспетчерской 50 операторов следят за дашбордом. Пройдём по трём неприятным сценариям, которые возможны, пока всё анонимно.

**Сценарий А: «подслушали».** Робот выгружает телеметрию по складскому Wi-Fi через `http://`. Любой ноутбук в той же сети видит координаты, маршруты и заряд всех роботов. Хуже того, он может **изменить** пакеты по дороге: это атака «человек посередине» (MITM). Защищает от этого **TLS**: соединение шифруется, а клиент проверяет сертификат сервера и не станет разговаривать с подделкой.

**Сценарий Б: «самозванец».** TLS есть, но сервер не спрашивает, кто клиент. Стажёр со своим скриптом открывает `Teleop` и отправляет команды роботу `r7`. Канал зашифрован, но говорит в нём не тот. Защищает от этого **аутентификация вызова**: JWT оператора с ролью `operator`. Без роли сервер ответит `PermissionDenied`.

**Сценарий В: «робот выдаёт себя за другого».** Робот `r7` (или украденная плата с его прошивкой) выгружает пачку телеметрии, где в каждом сообщении написано `robot_id = r9`. Если сервер верит полю в сообщении, на дашборде появляется ложное положение `r9`. Защищает **идентичность устройства** из сертификата (mTLS) плюс проверка: `robot_id` в данных должен совпадать с тем, что в сертификате.

Каждый сценарий закрывается своим слоем. Отсюда главное правило урока: **канал и вызов защищаются отдельно**, и одно не заменяет другое.

### 2. Аналогия: офисное здание

Представь бизнес-центр.

- **TLS** — это фирменная вывеска и охрана на входе, которую ты можешь проверить. Ты (клиент) убеждаешься, что зашёл в настоящее здание компании, а не в подделку напротив. Разговоры внутри здания не слышно с улицы.
- **mTLS** — охрана на входе ещё и проверяет **твой** паспорт. Без паспорта, выданного «правильным» ведомством (нашим CA), тебя не пустят даже в холл.
- **JWT** — пропуск с перечнем комнат. Паспорт говорит, **кто ты**. Пропуск говорит, **куда тебе можно**: в диспетчерскую (роль `operator`) да, в серверную нет. Пропуск выдают на день (`exp`), паспорт действует годами.
- **`Unauthenticated`** — «покажите паспорт или пропуск, я вас не знаю». **`PermissionDenied`** — «я вас знаю, но в эту комнату ваш пропуск не пускает».

Роботу удобнее паспорт: у него нет браузера и логина, а идентичность долгая. Человеку удобнее пропуск: роли меняются, пропуск можно не продлить. Сервису часто нужны оба.

### 3. Кто есть кто во Fleet

```mermaid
flowchart LR
    OP[Оператор: браузер / Dashboard] -->|JWT пользователя, TLS| DASH[Fleet.Dashboard]
    DASH -->|JWT client credentials или token exchange, TLS / mesh mTLS| API[Fleet.Api]
    ROB[Робот Pi] -->|mTLS: сертификат robot r7| API
    API -->|mesh mTLS| MAPS[Maps]
    KC[(Keycloak / Entra ID)] -. токены .-> OP & DASH
    CA[(Внутренний CA / cert-manager)] -. сертификаты .-> ROB & API
```

Пройдём по стрелкам.

- **Оператор → Dashboard.** Человек входит через OIDC (Keycloak или Entra ID) и получает JWT с ролями. Дашборд в браузере и SignalR-хаб (урок 16) видят его роли.
- **Dashboard → Api.** Тут два варианта. Если Api должен знать, **какой человек** командует роботом (для аудита «кто отправил стоп»), Dashboard передаёт токен оператора: пробрасывает исходный или обменивает его (token exchange). Если Api достаточно знать, что зовёт **сервис** Dashboard (например, для подписки на общую телеметрию), хватит client credentials.
- **Робот → Api.** Только mTLS. У робота нет человека, который введёт пароль, а секрет в конфиге прошивки рано или поздно утечёт. Приватный ключ сертификата лежит на борту и никуда не отправляется.
- **Api → Maps.** Сервис к сервису внутри кластера. Здесь удобнее всего mesh: он сам делает mTLS между подами (урок 13).
- **Keycloak и CA** — две «фабрики удостоверений»: первая выпускает пропуска (токены), вторая — паспорта (сертификаты).

### 4. Что выбрать для кого — и почему

Теперь та же логика в таблице. Колонка «Почему» — главное: она объясняет, какое свойство участника определяет выбор.

| Кто вызывает | Аутентификация | Почему |
|---|---|---|
| Пользователь через UI | JWT (OIDC) пользователя, проброшенный или обменянный | Нужны роли/claims человека |
| Сервис → сервис | Mesh mTLS (идентичность workload) + при необходимости JWT client credentials | mTLS — «кто сервис», JWT — scopes/роли |
| Устройство (робот) | mTLS-сертификат на устройство | Нет браузера/логина, долгоживущая идентичность, отзыв через CRL/короткий срок |
| Внешний партнёр | OAuth client credentials (+ mTLS по договору) | Стандарт, ротация секретов |

Как читать строки:

- **Пользователь.** Человеку нужны роли, которые меняются (Анну перевели из операторов в аналитики), и вход через корпоративный логин. Это работа OIDC и JWT.
- **Сервис → сервис.** mTLS отвечает на вопрос «это действительно под `fleet-dashboard`, а не что-то, запущенное рядом». JWT client credentials добавляет «что этому сервису можно» (scopes). Если mesh есть, первая половина достаётся бесплатно.
- **Устройство.** Ключевое слово — «долгоживущая». Робот работает годами, его не переспросишь «введите пароль». Идентичность — сертификат, а для потери или кражи — отзыв (CRL) или короткий срок жизни сертификата с автопродлением.
- **Внешний партнёр.** Например, компания, которая арендует у нас роботов и хочет забирать телеметрию своих машин. Стандартный OAuth понятен любому партнёру, а секреты можно ротировать. mTLS добавляют, если этого требует договор.

### 5. Почему клиент не отправил токен: call credentials и `http://`

Частая история первого дня: в лаборатории сервер слушает `http://localhost:5000` (h2c, HTTP/2 без TLS), клиент настроен с `CallCredentials`, а сервер всё равно отвечает `Unauthenticated`.

Причина — защита в `Grpc.Net.Client`: **по незашифрованному каналу он не отправляет call credentials**. Bearer-токен — это «пропуск предъявителя». Отправить его открытым текстом по сети — всё равно что передать пропуск через громкоговоритель.

Внутри service mesh так бывает законно: приложение слушает h2c на localhost, а шифрование делает sidecar. Тогда отправку включают явно и осознанно: `UnsafeUseInsecureChannelCallCredentials = true` в `GrpcChannelOptions`. Слово `Unsafe` в имени — напоминание, что ответственность за канал теперь на mesh.

### 6. Где терминируется TLS

«Терминировать TLS» значит «в этой точке соединение расшифровывается». От того, где это происходит, зависит, увидит ли приложение сертификат клиента.

- **End-to-end**: TLS идёт до самого Kestrel в поде. Проще для mTLS-клиентов: Kestrel сам видит сертификат робота и проверяет его.
- **На ingress / gateway**: TLS заканчивается на входе в кластер, дальше идёт h2c или mesh mTLS. Сертификат клиента до приложения доходит только **через заголовок от прокси** (`X-Forwarded-Client-Cert` у Envoy, `ssl-client-cert` у nginx). Такому заголовку можно доверять **только** если он пришёл от прокси, иначе его подделает кто угодно.
- **Mesh** (Linkerd/Istio): sidecar'ы делают mTLS прозрачно, приложение слушает h2c на localhost. Идентичность — SPIFFE ID, авторизация — политиками mesh.

Для Fleet разумно так: роботы ходят **end-to-end** на отдельный порт `Fleet.Api` (Kestrel сам проверяет сертификаты), операторы и Dashboard — через gateway с обычным TLS и JWT, а сервис-к-сервису внутри кластера — через mesh. Подробнее о манифестах — в уроке 13.

### 7. Связь с курсом про OAuth и Keycloak

Здесь мы не повторяем, как работает OIDC и как настроить Keycloak. База по протоколам — [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]], настройка Keycloak и .NET шаг за шагом — [[Windows Auth и Kerberos — курс/08 — Keycloak и .NET|Keycloak и .NET]]. Для gRPC важно одно: **токен — это просто заголовок `authorization` в metadata**, и ASP.NET Core проверяет его тем же `AddJwtBearer`, что и для REST.

## Практика

Включим защиту Fleet в четыре шага: JWT на сервере → токен на клиенте → mTLS для роботов → локальные сертификаты для разработки.

### Шаг 1. JWT на сервере

```csharp
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = "https://keycloak.fleet.local/realms/fleet";
        o.Audience = "fleet-api";
        o.MapInboundClaims = false;
        // Без этого RequireRole не увидит роли: при MapInboundClaims = false
        // роль ищется в claim с типом ClaimTypes.Role, а в токене она лежит в "roles".
        o.TokenValidationParameters.RoleClaimType = "roles";   // ⚠️ в Keycloak нужен mapper ролей в плоский claim "roles"
        o.TokenValidationParameters.NameClaimType = "preferred_username";
    })
    .AddCertificate(/* настройка — шаг 3 */);

builder.Services.AddAuthorizationBuilder()
    .AddPolicy("teleop", p => p.RequireRole("operator"))
    .AddPolicy("robot", p => p
        .AddAuthenticationSchemes(CertificateAuthenticationDefaults.AuthenticationScheme) // робот приходит с сертификатом, не с JWT
        .RequireClaim("robot_id"));

builder.Services.AddGrpc();
var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();
app.MapGrpcService<RobotApiService>().RequireAuthorization();
```

```csharp
[Authorize]
public sealed class RobotApiService : RobotService.RobotServiceBase
{
    [Authorize(Policy = "teleop")]
    public override Task Teleop(...) { ... }

    [Authorize(Policy = "robot")]
    public override async Task<UploadSummary> UploadTelemetry(IAsyncStreamReader<Telemetry> s, ServerCallContext ctx)
    {
        var robotId = ctx.GetHttpContext().User.FindFirst("robot_id")!.Value; // и сверять с данными в сообщениях
        var accepted = 0;
        await foreach (var t in s.ReadAllAsync(ctx.CancellationToken))
        {
            if (t.RobotId != robotId)
                throw new RpcException(new Status(StatusCode.PermissionDenied,
                    $"Robot {robotId} cannot upload telemetry for {t.RobotId}"));
            accepted++;
            // ... сохранить
        }
        return new UploadSummary { Accepted = accepted };
    }
}
```

Без токена → `Unauthenticated` (16), без роли → `PermissionDenied` (7). Детали настройки Keycloak — [[Windows Auth и Kerberos — курс/08 — Keycloak и .NET|Keycloak и .NET]], база — [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]].

**Что заметить:**

- **Роли и `MapInboundClaims = false`.** Отключать переименование claims правильно: иначе `sub` превращается в длинный URI `http://schemas.xmlsoap.org/...`. Но тогда надо явно сказать, в каком claim лежат роли (`RoleClaimType`), иначе `RequireRole("operator")` всегда ответит «нет». Это одна из самых частых причин «у меня есть роль, а сервер говорит PermissionDenied». В Keycloak роли по умолчанию лежат во вложенном объекте `realm_access.roles`; удобнее настроить mapper, который кладёт их в плоский claim `roles` ⚠️ (сверь с версией Keycloak).
- **У политики `robot` своя схема аутентификации.** Робот приходит не с JWT, а с сертификатом. Если не указать `AddAuthenticationSchemes(Certificate...)`, политика будет проверять пользователя из схемы по умолчанию (JWT), которого у робота нет. ⚠️ Комбинация `[Authorize]` на классе и `[Authorize(Policy = "robot")]` на методе объединяет требования; если поведение покажется неочевидным, проще вынести робот-методы в отдельный сервис или на отдельный порт (см. шаг 3).
- **Сверка claim и данных.** Сертификат доказывает, что звонит `r7`. Но поле `robot_id` внутри сообщения пишет сам клиент. Если не сверить, `r7` выгрузит данные «за» `r9`. Это и есть сценарий В из раздела 1.

### Шаг 2. Токен на клиенте

```csharp
// Через фабрику: токен на каждый вызов, кешируется провайдером
builder.Services.AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new("https://api.fleet.local"))
    .AddCallCredentials(async (context, metadata, sp) =>
    {
        var tokens = sp.GetRequiredService<ITokenProvider>();       // client credentials + кеш до exp
        metadata.Add("Authorization", $"Bearer {await tokens.GetAsync(context.CancellationToken)}");
    });

// Вручную
var callCreds = CallCredentials.FromInterceptor(async (ctx, md) =>
    md.Add("Authorization", $"Bearer {await tokens.GetAsync(ctx.CancellationToken)}"));
var channel = GrpcChannel.ForAddress("https://api.fleet.local", new GrpcChannelOptions
{
    Credentials = ChannelCredentials.Create(new SslCredentials(), callCreds)
});
```

Минимальный `ITokenProvider` с кешем, чтобы не ходить в Keycloak на каждый вызов:

```csharp
public interface ITokenProvider { ValueTask<string> GetAsync(CancellationToken ct); }

internal sealed class ClientCredentialsTokenProvider(HttpClient http, IOptions<KeycloakClientOptions> o, TimeProvider clock)
    : ITokenProvider
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private string? _token;
    private DateTimeOffset _expiresAt;

    public async ValueTask<string> GetAsync(CancellationToken ct)
    {
        if (_token is not null && clock.GetUtcNow() < _expiresAt) return _token;
        await _gate.WaitAsync(ct);
        try
        {
            if (_token is not null && clock.GetUtcNow() < _expiresAt) return _token;
            using var resp = await http.PostAsync(o.Value.TokenEndpoint, new FormUrlEncodedContent(new Dictionary<string, string>
            {
                ["grant_type"] = "client_credentials",
                ["client_id"] = o.Value.ClientId,
                ["client_secret"] = o.Value.ClientSecret,
            }), ct);
            resp.EnsureSuccessStatusCode();
            var body = await resp.Content.ReadFromJsonAsync<TokenResponse>(ct);
            _token = body!.AccessToken;
            _expiresAt = clock.GetUtcNow().AddSeconds(body.ExpiresIn - 30);   // обновить за 30 с до истечения
            return _token;
        }
        finally { _gate.Release(); }
    }

    private sealed record TokenResponse(
        [property: JsonPropertyName("access_token")] string AccessToken,
        [property: JsonPropertyName("expires_in")] int ExpiresIn);
}
```

> [!warning] Call credentials и незашифрованный канал
> По умолчанию `Grpc.Net.Client` **не отправляет** call credentials по `http://` (защита от утечки токена). Внутри mesh с h2c это включается явно: `UnsafeUseInsecureChannelCallCredentials = true` в `GrpcChannelOptions` (или `.ConfigureChannel(...)`) — осознанно и только если канал защищён mesh'ем.

Проброс токена пользователя дальше (Dashboard → Api): либо forward исходного JWT (если audience подходит), либо **token exchange** (RFC 8693) / On-Behalf-Of — правильнее для least privilege.

**Что заметить:**

- **Токен на каждый вызов, но не запрос в Keycloak на каждый вызов.** `CallCredentials` вызываются перед каждым RPC, поэтому провайдер обязан кешировать токен до истечения. Иначе при 100 роботах и 5 Гц телеметрии Keycloak получит сотни запросов в секунду. `SemaphoreSlim` не даёт десяти параллельным вызовам одновременно пойти за новым токеном.
- **Обновление заранее.** Токен обновляется за 30 с до `exp`. Если ждать до последней секунды, вызов, ушедший с почти истёкшим токеном, получит `Unauthenticated` уже на сервере.
- **Forward или exchange.** Пробросить токен Анны как есть просто, но тогда Api получает токен, рассчитанный на Dashboard, со всеми его правами. Token exchange выдаёт новый токен «Анна, для `fleet-api`, только телеуправление»: это и есть least privilege, принцип минимальных прав.

### Шаг 3. mTLS: сервер (Kestrel)

```csharp
builder.WebHost.ConfigureKestrel(k => k.ConfigureHttpsDefaults(https =>
{
    https.ClientCertificateMode = ClientCertificateMode.RequireCertificate;
    // доверяем только своему CA, а не всем корневым в системе
    https.ClientCertificateValidation = (cert, chain, errors) => true; // валидацию делает handler ниже
}));

builder.Services.AddAuthentication(CertificateAuthenticationDefaults.AuthenticationScheme)
    .AddCertificate(o =>
    {
        o.AllowedCertificateTypes = CertificateTypes.Chained;
        o.ChainTrustValidationMode = X509ChainTrustMode.CustomRootTrust;
        o.CustomTrustStore.Add(X509CertificateLoader.LoadCertificateFromFile("/certs/fleet-robots-ca.crt"));
        o.RevocationMode = X509RevocationMode.NoCheck; // короткоживущие сертификаты вместо CRL — или Online
        o.Events = new CertificateAuthenticationEvents
        {
            OnCertificateValidated = ctx =>
            {
                var cn = ctx.ClientCertificate.GetNameInfo(X509NameType.SimpleName, false); // "robot-r7"
                if (!cn.StartsWith("robot-", StringComparison.Ordinal))
                {
                    ctx.Fail("Not a robot certificate");
                    return Task.CompletedTask;
                }
                ctx.Principal = new ClaimsPrincipal(new ClaimsIdentity(
                    [new Claim("robot_id", cn["robot-".Length..])], ctx.Scheme.Name));
                ctx.Success();
                return Task.CompletedTask;
            }
        };
    });
```

Для смешанного сценария (операторы с JWT и роботы с сертификатом на одном хосте) — `ClientCertificateMode.AllowCertificate` + две схемы аутентификации и policies с `AddAuthenticationSchemes(...)`, либо разные порты.

Вариант с разными портами, который проще понять и проверить:

```csharp
builder.WebHost.ConfigureKestrel(k =>
{
    k.ListenAnyIP(5001, l => l.UseHttps(https =>           // операторы и Dashboard: обычный TLS + JWT
    {
        https.ClientCertificateMode = ClientCertificateMode.NoCertificate;
    }));
    k.ListenAnyIP(5002, l => l.UseHttps(https =>           // роботы: mTLS обязателен
    {
        https.ClientCertificateMode = ClientCertificateMode.RequireCertificate;
        https.ClientCertificateValidation = (_, _, _) => true;  // цепочку проверит AddCertificate
    }));
});
// ⚠️ при нескольких Listen* сертификат сервера задаётся в UseHttps(...) или через конфигурацию Kestrel
```

**Что заметить:**

- **Почему `ClientCertificateValidation` возвращает `true`.** Это проверка на уровне TLS-рукопожатия в Kestrel. Если оставить её по умолчанию, Kestrel проверит цепочку по **системному** хранилищу корневых сертификатов, а нашего «Fleet Robots CA» там нет — робот не подключится. Поэтому на уровне TLS мы пропускаем сертификат дальше, а настоящую проверку делает `AddCertificate` с `CustomRootTrust`. Важно: `RequireCertificate` при этом всё равно требует, чтобы сертификат **был** предъявлен.
- **`CustomRootTrust` против системного хранилища.** Если доверять системным корням, пройдёт любой сертификат от любого публичного CA: кто-то купит сертификат на `robot-r7.example.com` за 10 долларов. Доверие только своему CA — это и есть «паспорт от правильного ведомства».
- **Проверка формы CN.** Сертификат может быть выпущен тем же CA для сервиса, а не робота. Проверка префикса `robot-` не даёт сервисному сертификату получить claim `robot_id`.
- **`RevocationMode = NoCheck`.** Проверка отзыва через CRL требует, чтобы сервер мог скачать список отзыва, и это ещё одна зависимость. Альтернатива — **короткие сертификаты** (например, на 30 дней или даже сутки) с автопродлением: украденный сертификат быстро «протухнет». Если сроки длинные, нужен `Online` и доступный CRL.
- **Разные порты.** Два порта — два понятных «входа в здание»: на 5001 паспорт не спрашивают, на 5002 без него не пустят. Политики проще, ошибки нагляднее. Сочетание `AllowCertificate` на одном порту возможно, но сложнее в отладке.

### Шаг 4. mTLS: клиент (робот)

```csharp
var cert = X509CertificateLoader.LoadPkcs12FromFile("/etc/fleet/robot-r7.pfx", password);
var handler = new SocketsHttpHandler
{
    SslOptions = new SslClientAuthenticationOptions
    {
        ClientCertificates = new X509CertificateCollection { cert },
        // если сервер с сертификатом внутреннего CA:
        RemoteCertificateValidationCallback = (_, c, chain, errors) => ValidateAgainstFleetCa(c, chain, errors)
    }
};
var channel = GrpcChannel.ForAddress("https://api.fleet.local:5002", new() { HttpHandler = handler });
```

`ValidateAgainstFleetCa` — проверка сертификата **сервера** по нашему CA (сервер тоже может быть подписан внутренним CA, а не публичным):

```csharp
static readonly X509Certificate2 FleetServerCa =
    X509CertificateLoader.LoadCertificateFromFile("/etc/fleet/fleet-server-ca.crt");

static bool ValidateAgainstFleetCa(X509Certificate? certificate, X509Chain? _, SslPolicyErrors errors)
{
    if (certificate is null) return false;
    // имя должно совпасть: если ошибка именно в имени, не прощаем
    if (errors.HasFlag(SslPolicyErrors.RemoteCertificateNameMismatch)) return false;

    using var chain = new X509Chain();
    chain.ChainPolicy.TrustMode = X509ChainTrustMode.CustomRootTrust;
    chain.ChainPolicy.CustomTrustStore.Add(FleetServerCa);
    chain.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
    return chain.Build(new X509Certificate2(certificate));
}
```

Выпуск сертификатов: `cert-manager` в Kubernetes (Issuer на внутреннем CA), для устройств — step-ca / Vault PKI с короткими сроками и автопродлением.

**Что заметить:**

- **Тот же `SocketsHttpHandler`, что в курсе Resilient HTTP.** gRPC-клиент .NET работает поверх обычного HTTP-стека: сертификат клиента — это `SslOptions` хендлера, пул соединений и `PooledConnectionLifetime` действуют так же. Подробно о хендлере — [[Resilient HTTP Communication в .NET — курс/01 — Анатомия HTTP-вызова в .NET|урок 1 курса Resilient HTTP]].
- **Не `return true` в `RemoteCertificateValidationCallback`.** Соблазн «чтобы заработало» велик, но тогда робот поверит любому серверу, и вся затея с TLS бессмысленна. Проверяем имя и цепочку до своего CA.
- **Пароль от `.pfx` на роботе.** Он тоже секрет. На устройстве лучше хранить ключ в защищённом хранилище (TPM, secure element) или хотя бы читать пароль из файла с правами только для сервиса робота, а не из кода.

### Шаг 5. Локальная разработка

```bash
dotnet dev-certs https --trust
# для mTLS — свой CA:
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -subj "/CN=Fleet Robots CA" -days 365
openssl req -newkey rsa:2048 -nodes -keyout r7.key -out r7.csr -subj "/CN=robot-r7"
openssl x509 -req -in r7.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out r7.crt -days 30
openssl pkcs12 -export -out robot-r7.pfx -inkey r7.key -in r7.crt
```

**Что заметить:**

- Первая команда делает доверенным dev-сертификат для `localhost`: Dashboard и симулятор смогут ходить по `https://` без отключения проверки.
- Дальше — «игрушечный» удостоверяющий центр: создаём CA, запрос на сертификат робота (`r7.csr`), подписываем его CA на 30 дней и упаковываем в `.pfx` для .NET. Срок 30 дней выбран специально: так ты увидишь, что сертификаты устройств живут недолго и их нужно продлевать.
- Сделай так же второй сертификат `robot-r9` и третий, подписанный **другим** CA — он пригодится, чтобы проверить отказ в задании 3.

## Грабли

> [!warning] `DangerousAcceptAnyServerCertificateValidator` в проде
> **Симптом:** «в dev не работало, поставили — заработало», и строка уехала в production. **Почему плохо:** клиент принимает любой сертификат сервера, значит атака «человек посередине» снова возможна, TLS только шифрует разговор с неизвестно кем. **Что делать:** только для локальной отладки, а лучше доверить dev-CA явно (`dotnet dev-certs https --trust` или своя проверка по CA, как в шаге 4).

> [!warning] Доверие системному хранилищу для клиентских сертификатов
> **Симптом:** mTLS включён, но подключается клиент с сертификатом, который мы не выпускали. **Почему плохо:** любой сертификат от публичного CA пройдёт проверку цепочки. **Что делать:** для mTLS — `CustomRootTrust` со своим CA и проверка формы имени (`robot-*`).

> [!warning] `X-Forwarded-Client-Cert` без проверки источника
> **Симптом:** TLS терминируется на прокси, приложение берёт сертификат клиента из заголовка. **Почему плохо:** если Kestrel доступен не только через прокси (например, по IP пода), заголовок подделывается curl'ом за минуту. **Что делать:** сетевые политики, чтобы к поду можно было достучаться только от прокси, и доверие заголовку только от известного прокси (`ForwardedHeadersOptions.KnownProxies`/`KnownNetworks`).

> [!warning] Токен в логах metadata
> **Симптом:** в логах видны строки `authorization: Bearer eyJ...`. **Почему плохо:** любой, у кого есть доступ к логам, может выдать себя за оператора, пока токен не истёк. **Что делать:** не логировать `RequestHeaders` целиком; фильтровать `authorization` в interceptor'ах из урока 8.

> [!warning] Долгий стрим и истёкший токен
> **Симптом:** оператор ушёл со смены, его роль отозвали, а подписка на телеметрию продолжает идти. **Почему плохо:** JWT проверяется **при открытии** вызова. Подписка на 8 часов переживёт токен на 5 минут. **Что делать:** ограничивать длительность стримов (например, переподключение раз в 30 минут с новым токеном), периодически перепроверять права на сервере или закрывать стрим, когда истекает `exp`.

> [!warning] Роли не проверяются из-за `MapInboundClaims`
> **Симптом:** у оператора роль `operator` в токене, а `Teleop` отвечает `PermissionDenied`. **Почему:** при `MapInboundClaims = false` ASP.NET Core ищет роли в claim типа `ClaimTypes.Role`, а в токене они лежат в `roles` или вложены в `realm_access`. **Что делать:** задать `TokenValidationParameters.RoleClaimType` и настроить mapper в Keycloak (шаг 1).

> [!warning] Доверие `robot_id` из сообщения
> **Симптом:** на дашборде робот «прыгает» в чужую зону. **Почему:** сервер верит полю `robot_id`, которое пишет клиент, а не идентичности из сертификата. **Что делать:** сверять каждое сообщение с claim из сертификата и отвечать `PermissionDenied` при расхождении (шаг 1).

> [!tip] .NET-аналогия
> `CallCredentials` ≈ `DelegatingHandler`, добавляющий `Authorization`; mTLS-сервер ≈ `AddCertificate` в обычном ASP.NET Core API — gRPC тут ничего не меняет.

## 💡 Архитектор-угол

- Разделяйте **идентичность workload'а** (mTLS/SPIFFE от mesh) и **идентичность пользователя** (JWT). Zero trust = обе проверяются на каждом хопе. На ревью архитектор задаёт два вопроса к каждой стрелке схемы: «как сервер узнаёт, кто клиент?» и «как он решает, что клиенту можно?». Если на какой-то стрелке ответ «никак, он же внутри сети», это и есть будущая дыра.
- Mesh снимает с команд 80 % работы с сертификатами; без mesh — cert-manager + единая библиотека настройки Kestrel/клиента. Решение «ставим mesh или нет» стоит записать в ADR: mesh — это ещё и операционная сложность.
- Для устройств ключевое — **жизненный цикл сертификата**: выпуск при производстве/онбординге, автопродление, отзыв украденного робота. Это часть архитектуры, а не DevOps-мелочь. Если робота украли со склада, сколько минут проходит до того, как он перестанет быть «своим» для `Fleet.Api`? Ответ на этот вопрос и определяет срок жизни сертификата и нужен ли CRL.
- Безопасность — это ещё и безопасность людей. Для Fleet `PermissionDenied` на `Teleop` важнее, чем на отчёте: ошибочная команда двигает железо рядом с людьми. Самые опасные вызовы получают самые строгие политики и аудит «кто, когда, какому роботу что отправил».

## Самопроверка

> [!question]- Чем `ChannelCredentials` отличается от `CallCredentials`?
> Channel — защита соединения (TLS), одна на канал. Call — metadata для каждого вызова (токен), может меняться между вызовами.

> [!question]- Почему клиент не отправил JWT на `http://api:5000`?
> `Grpc.Net.Client` не шлёт call credentials по незашифрованному каналу без `UnsafeUseInsecureChannelCallCredentials = true`. Bearer-токен — «пропуск предъявителя», и открытым текстом его отправлять нельзя. Включать флаг можно только если канал защищён иначе, например mesh'ем.

> [!question]- Что даёт mTLS, чего не даёт JWT?
> Аутентификацию на уровне соединения без секретов в запросе, сложную для кражи (приватный ключ не покидает устройство), и защиту канала. JWT даёт богатые claims/scopes и делегирование пользователя.

> [!question]- Какой статус, если токен валиден, но нет роли `operator`?
> `PermissionDenied`. Нет/невалидный токен — `Unauthenticated`.

> [!question]- Почему робота опознают сертификатом, а оператора — JWT?
> У робота нет человека для входа, а идентичность живёт годами: удобен долгий «паспорт», ключ которого не покидает борт. У человека роли меняются, вход идёт через корпоративный логин, пропуск выдаётся на короткий срок — это OIDC и JWT.

> [!question]- Робот `r7` с правильным сертификатом выгружает сообщения с `robot_id = r9`. Что должен сделать сервер и почему?
> Отклонить с `PermissionDenied`. Сертификат доказывает, кто звонит (`r7`), а поле в сообщении пишет сам клиент. Сервер обязан сверять данные с идентичностью из сертификата, иначе один робот может испортить картину другого.

> [!question]- TLS терминируется на ingress, сертификат клиента приходит в `X-Forwarded-Client-Cert`. Что обязательно сделать?
> Доверять заголовку только от известного прокси и закрыть доступ к поду в обход прокси сетевыми политиками. Иначе заголовок подделывается, и любой «станет» роботом.

> [!question]- Оператор открыл подписку на 8 часов, а его токен живёт 5 минут. Что произойдёт и как это исправить?
> JWT проверяется только при открытии вызова, поэтому подписка продолжит работать после истечения токена и даже после отзыва роли. Исправляют ограничением длительности стрима и переподключением с новым токеном или периодической перепроверкой прав на сервере.

## Задание

> [!info] Перед началом
> Задания продолжают лабораторию Fleet: `Fleet.Api` с `RobotService`, `Fleet.Dashboard`, `Fleet.Robot.Sim`. Для JWT подойдёт Keycloak из курса Kerberos (docker-контейнер с realm `fleet`) или dev-токены через `dotnet user-jwts`. Заметки по лабораторной — в `lab/11-auth.md`.

- [ ] **1.** Подключить JWT (Keycloak из курса Kerberos или dev-token) к `Fleet.Api`; `Teleop` — только `operator`.

> [!info] Как делать задание 1
> **Зачем.** Телеуправление — самый опасный вызов во Fleet: он двигает железо. Первым делом закрываем именно его и учимся отличать «не знаю тебя» от «тебе нельзя».
>
> **Как это выглядит на реальных проектах.** Роли заводятся в identity provider (Keycloak, Entra ID), а не в коде. В коде — только политики с понятными именами (`teleop`, `robot`, `read-telemetry`). Проверка ролей покрыта интеграционными тестами: «без токена → 16, без роли → 7, с ролью → OK».
>
> **Как делать.**
> 1. Подними Keycloak, создай realm `fleet`, клиента `fleet-api` (audience) и роль `operator`. Двух пользователей: `anna` с ролью и `intern` без неё.
> 2. Настрой mapper, который кладёт роли в плоский claim `roles` (или используй `dotnet user-jwts create --role operator`).
> 3. Добавь `AddJwtBearer` с `RoleClaimType = "roles"` и политику `teleop` (шаг 1 Практики).
> 4. Повесь `[Authorize(Policy = "teleop")]` на `Teleop`.
> 5. Вызови `Teleop` тремя способами: без токена, с токеном `intern`, с токеном `anna`. Можно через `grpcurl -H "authorization: Bearer ..."`.
>
> **Шаблон записи в `lab/11-auth.md`:**
>
> ```markdown
> ## Задание 1
> | Вызов | Токен | Ожидаемый статус | Получено |
> |---|---|---|---|
> | Teleop | нет | Unauthenticated (16) | |
> | Teleop | intern (без роли) | PermissionDenied (7) | |
> | Teleop | anna (operator) | OK | |
> Что пошло не так по дороге и как починил: ...
> ```
>
> **Готово, когда:** все три строки таблицы совпадают с ожиданием; ты можешь объяснить, зачем нужен `RoleClaimType`; в логах сервера нет значения заголовка `authorization`.
>
> **Время:** 45–60 мин.

- [ ] **2.** `Fleet.Dashboard` → `Fleet.Api` через client credentials с кешем токена.

> [!info] Как делать задание 2
> **Зачем.** Сервис должен опознаваться так же строго, как человек, но без человека. И заодно не положить Keycloak сотнями запросов за токеном.
>
> **Как это выглядит на реальных проектах.** У каждого сервиса свой client в identity provider со своими scopes. Секрет лежит в хранилище секретов (Key Vault, Kubernetes Secret), а не в `appsettings.json`. Токен кешируется до истечения, обновляется заранее.
>
> **Как делать.**
> 1. В Keycloak создай confidential client `fleet-dashboard` с включённым client credentials и scope для `fleet-api`.
> 2. Реализуй `ITokenProvider` из шага 2 Практики (кеш + `SemaphoreSlim` + обновление за 30 с).
> 3. Подключи его через `AddGrpcClient<...>().AddCallCredentials(...)`.
> 4. Добавь счётчик запросов к токен-эндпоинту (лог или метрика) и запусти подписку на телеметрию 100 симулированных роботов на 10 минут.
> 5. Проверь, что произойдёт, если сервер слушает `http://`: клиент не пришлёт токен. Запиши, как это выглядит в ошибке.
>
> **Начало:**
>
> ```csharp
> builder.Services.AddHttpClient<ITokenProvider, ClientCredentialsTokenProvider>();
> builder.Services.Configure<KeycloakClientOptions>(builder.Configuration.GetSection("Keycloak"));
> builder.Services.AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new("https://localhost:5001"))
>     .AddCallCredentials(async (ctx, md, sp) => { /* ... */ });
> ```
>
> **Готово, когда:** Dashboard вызывает Api с токеном сервиса; за 10 минут к токен-эндпоинту ушло столько запросов, сколько раз истекал токен (единицы, а не тысячи); секрет не лежит в репозитории; ты видел и объяснил отказ слать токен по `http://`.
>
> **Время:** 45–60 мин.

- [ ] **3.** Выпустить свой CA и сертификат `robot-r7`, включить mTLS для `UploadTelemetry`, проверить, что чужой сертификат отклоняется.

> [!info] Как делать задание 3
> **Зачем.** Почувствовать руками, как устроен «паспорт» устройства и почему доверять надо своему CA, а не всем подряд.
>
> **Как это выглядит на реальных проектах.** Отдельный внутренний CA для устройств, сертификаты на короткий срок с автопродлением (step-ca, Vault PKI), отдельный порт или хост для устройств. Отзыв украденного устройства описан в runbook.
>
> **Как делать.**
> 1. Выполни команды шага 5 Практики. Сделай ещё `robot-r9` и сертификат `robot-x`, подписанный **другим** CA.
> 2. Добавь в Kestrel второй порт 5002 с `RequireCertificate` (шаг 3 Практики) и `AddCertificate` с `CustomRootTrust`.
> 3. Политика `robot` — со схемой `Certificate`.
> 4. Подключи `Fleet.Robot.Sim` с `robot-r7.pfx` (шаг 4 Практики) и выгрузи пачку телеметрии.
> 5. Попробуй три отказа: без сертификата, с `robot-x` (чужой CA), с сертификатом сервиса (CN без `robot-`).
>
> **Шаблон записи:**
>
> ```markdown
> ## Задание 3
> | Клиент | Сертификат | Ожидание | Получено |
> |---|---|---|---|
> | Sim | robot-r7 (наш CA) | OK | |
> | Sim | нет | соединение отклонено | |
> | Sim | robot-x (чужой CA) | Unauthenticated | |
> | Sim | service (наш CA, не robot-*) | Unauthenticated | |
> Срок сертификата: ... Как продлевать: ... Как отозвать украденный: ...
> ```
>
> **Готово, когда:** все четыре строки совпадают с ожиданием; сервер не доверяет системному хранилищу; ты записал, как бы отзывал украденного робота при выбранном сроке сертификата.
>
> **Время:** 1–1,5 ч.

- [ ] **4.** Проверить, что робот не может залить телеметрию от имени `r9` (claim vs данные).

> [!info] Как делать задание 4
> **Зачем.** Сертификат отвечает «кто звонит», но не «правду ли он пишет». Это задание закрывает сценарий В из Теории: подмену чужого `robot_id` в данных.
>
> **Как это выглядит на реальных проектах.** Каждый метод, принимающий данные «от имени» сущности, сверяет эту сущность с идентичностью вызывающего. Это проверяется отдельным негативным тестом, потому что в позитивных сценариях такая ошибка не видна.
>
> **Как делать.**
> 1. В `UploadTelemetry` добавь сверку `t.RobotId == claim robot_id` (шаг 1 Практики).
> 2. В симуляторе сделай режим «подделка»: подключиться как `r7`, а в сообщениях писать `r9`.
> 3. Напиши интеграционный тест (WebApplicationFactory + тестовый сертификат или тестовая схема аутентификации с claim `robot_id`), который ждёт `PermissionDenied`.
> 4. Подумай, что сделать с уже принятыми до подделки сообщениями пачки: принять частично или отклонить всю пачку. Запиши решение.
>
> **Готово, когда:** подделка отклоняется с `PermissionDenied` и понятным сообщением; есть автоматический тест на это; решение про частичную пачку записано в `lab/11-auth.md` с объяснением.
>
> **Время:** 30–45 мин.
