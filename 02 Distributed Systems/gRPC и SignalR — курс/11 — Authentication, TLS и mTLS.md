[[10 — Load Balancing|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Версионирование контрактов]]

# Урок 11 — Authentication, TLS и mTLS

> [!summary] Коротко
> Безопасность gRPC — два слоя. **Channel security**: TLS шифрует соединение и аутентифицирует сервер; **mTLS** вдобавок аутентифицирует **клиента** сертификатом (service-to-service, роботы). **Call security**: токен (обычно JWT Bearer) в metadata каждого вызова — кто пользователь/сервис и что ему можно. В ASP.NET Core gRPC использует ту же authentication/authorization, что и REST: `[Authorize]`, policies, `context.GetHttpContext().User`.

## Цель

Защитить Fleet: операторы — JWT от Keycloak/Entra, сервисы — client credentials, роботы — mTLS-сертификаты; уметь настроить Kestrel, клиентов `CallCredentials`, и понимать, где терминируется TLS в Kubernetes.

## Термины

- **TLS** — шифрование + аутентификация сервера по сертификату (ALPN `h2` выбирает HTTP/2).
- **mTLS** (mutual TLS) — клиент тоже предъявляет сертификат; сервер проверяет его цепочку.
- **`ChannelCredentials`** — безопасность канала (`SecureSsl`, `Insecure`); **`CallCredentials`** — добавление metadata (токена) к каждому вызову.
- **Bearer token** — `authorization: Bearer <jwt>` в metadata.
- **Client credentials flow** — OAuth 2.0 для сервисов без пользователя.
- **SPIFFE / SVID** — стандарт идентичности workload'ов (`spiffe://fleet/ns/prod/sa/api`), выдаётся mesh'ем/SPIRE.
- **Certificate pinning / thumbprint allow-list** — проверка, что это именно наш сертификат/CA.

## Теория

```mermaid
flowchart LR
    OP[Оператор: браузер / Dashboard] -->|JWT пользователя, TLS| DASH[Fleet.Dashboard]
    DASH -->|JWT client credentials или token exchange, TLS / mesh mTLS| API[Fleet.Api]
    ROB[Робот Pi] -->|mTLS: сертификат robot r7| API
    API -->|mesh mTLS| MAPS[Maps]
    KC[(Keycloak / Entra ID)] -. токены .-> OP & DASH
    CA[(Внутренний CA / cert-manager)] -. сертификаты .-> ROB & API
```

### Что выбрать для кого

| Кто вызывает | Аутентификация | Почему |
|---|---|---|
| Пользователь через UI | JWT (OIDC) пользователя, проброшенный или обменянный | Нужны роли/claims человека |
| Сервис → сервис | Mesh mTLS (идентичность workload) + при необходимости JWT client credentials | mTLS — «кто сервис», JWT — scopes/роли |
| Устройство (робот) | mTLS-сертификат на устройство | Нет браузера/логина, долгоживущая идентичность, отзыв через CRL/короткий срок |
| Внешний партнёр | OAuth client credentials (+ mTLS по договору) | Стандарт, ротация секретов |

### Где терминируется TLS

- **End-to-end**: TLS до Kestrel в pod. Проще для mTLS-клиентов (Kestrel видит сертификат).
- **На ingress / gateway**: дальше h2c или mesh mTLS. Сертификат клиента до приложения доходит только через заголовок от прокси (`X-Forwarded-Client-Cert` у Envoy, `ssl-client-cert` у nginx) — его надо доверять **только** от прокси.
- **Mesh** (Linkerd/Istio): sidecar'ы делают mTLS прозрачно; приложение слушает h2c на localhost. Идентичность — SPIFFE ID, авторизация — политиками mesh.

## Практика

### JWT на сервере

```csharp
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = "https://keycloak.fleet.local/realms/fleet";
        o.Audience = "fleet-api";
        o.MapInboundClaims = false;
    });
builder.Services.AddAuthorizationBuilder()
    .AddPolicy("teleop", p => p.RequireRole("operator"))
    .AddPolicy("robot", p => p.RequireClaim("robot_id"));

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
    public override Task<UploadSummary> UploadTelemetry(IAsyncStreamReader<Telemetry> s, ServerCallContext ctx)
    {
        var robotId = ctx.GetHttpContext().User.FindFirst("robot_id")!.Value; // и сверять с данными в сообщениях
        ...
    }
}
```

Без токена → `Unauthenticated` (16), без роли → `PermissionDenied` (7). Детали настройки Keycloak — [[Windows Auth и Kerberos — курс/08 — Keycloak и .NET|Keycloak и .NET]], база — [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]].

### Токен на клиенте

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

> [!warning] Call credentials и незашифрованный канал
> По умолчанию `Grpc.Net.Client` **не отправляет** call credentials по `http://` (защита от утечки токена). Внутри mesh с h2c это включается явно: `UnsafeUseInsecureChannelCallCredentials = true` в `GrpcChannelOptions` (или `.ConfigureChannel(...)`) — осознанно и только если канал защищён mesh'ем.

Проброс токена пользователя дальше (Dashboard → Api): либо forward исходного JWT (если audience подходит), либо **token exchange** (RFC 8693) / On-Behalf-Of — правильнее для least privilege.

### mTLS: сервер (Kestrel)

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
                ctx.Principal = new ClaimsPrincipal(new ClaimsIdentity(
                    [new Claim("robot_id", cn.Replace("robot-", ""))], ctx.Scheme.Name));
                ctx.Success();
                return Task.CompletedTask;
            }
        };
    });
```

Для смешанного сценария (операторы с JWT и роботы с сертификатом на одном хосте) — `ClientCertificateMode.AllowCertificate` + две схемы аутентификации и policies с `AddAuthenticationSchemes(...)`, либо разные порты.

### mTLS: клиент (робот)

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
var channel = GrpcChannel.ForAddress("https://api.fleet.local:5001", new() { HttpHandler = handler });
```

Выпуск сертификатов: `cert-manager` в Kubernetes (Issuer на внутреннем CA), для устройств — step-ca / Vault PKI с короткими сроками и автопродлением.

### Локальная разработка

```bash
dotnet dev-certs https --trust
# для mTLS — свой CA:
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -subj "/CN=Fleet Robots CA" -days 365
openssl req -newkey rsa:2048 -nodes -keyout r7.key -out r7.csr -subj "/CN=robot-r7"
openssl x509 -req -in r7.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out r7.crt -days 30
openssl pkcs12 -export -out robot-r7.pfx -inkey r7.key -in r7.crt
```

## Грабли

> [!warning] `DangerousAcceptAnyServerCertificateValidator` в проде
> Отключает проверку сервера → MITM. Только для локальной отладки, и лучше доверить dev-CA явно.

> [!warning] Доверие системному хранилищу для клиентских сертификатов
> Любой сертификат от публичного CA пройдёт. Для mTLS — `CustomRootTrust` со своим CA.

> [!warning] `X-Forwarded-Client-Cert` без проверки источника
> Если приложение доверяет заголовку с сертификатом, а Kestrel доступен не только через прокси — заголовок подделывается. Сетевые политики + доверие только известному прокси.

> [!warning] Токен в логах metadata
> Логирование `RequestHeaders` целиком выводит `authorization`. Фильтровать в interceptor'ах.

> [!warning] Долгий стрим и истёкший токен
> JWT проверяется **при открытии** вызова. Подписка на 8 часов переживёт токен на 5 минут. Ограничивать длительность стримов / перепроверять периодически / переподключать.

> [!tip] .NET-аналогия
> `CallCredentials` ≈ `DelegatingHandler`, добавляющий `Authorization`; mTLS-сервер ≈ `AddCertificate` в обычном ASP.NET Core API — gRPC тут ничего не меняет.

## 💡 Архитектор-угол

- Разделяйте **идентичность workload'а** (mTLS/SPIFFE от mesh) и **идентичность пользователя** (JWT). Zero trust = обе проверяются на каждом хопе.
- Mesh снимает с команд 80 % работы с сертификатами; без mesh — cert-manager + единая библиотека настройки Kestrel/клиента.
- Для устройств ключевое — **жизненный цикл сертификата**: выпуск при производстве/онбординге, автопродление, отзыв украденного робота. Это часть архитектуры, а не DevOps-мелочь.

## Самопроверка

> [!question]- Чем `ChannelCredentials` отличается от `CallCredentials`?
> Channel — защита соединения (TLS), одна на канал. Call — metadata для каждого вызова (токен), может меняться между вызовами.

> [!question]- Почему клиент не отправил JWT на `http://api:5000`?
> `Grpc.Net.Client` не шлёт call credentials по незашифрованному каналу без `UnsafeUseInsecureChannelCallCredentials = true`.

> [!question]- Что даёт mTLS, чего не даёт JWT?
> Аутентификацию на уровне соединения без секретов в запросе, сложную для кражи (приватный ключ не покидает устройство), и защиту канала. JWT даёт богатые claims/scopes и делегирование пользователя.

> [!question]- Какой статус, если токен валиден, но нет роли `operator`?
> `PermissionDenied`. Нет/невалидный токен — `Unauthenticated`.

## Задание

- [ ] Подключить JWT (Keycloak из курса Kerberos или dev-token) к `Fleet.Api`; `Teleop` — только `operator`.
- [ ] `Fleet.Dashboard` → `Fleet.Api` через client credentials с кешем токена.
- [ ] Выпустить свой CA и сертификат `robot-r7`, включить mTLS для `UploadTelemetry`, проверить, что чужой сертификат отклоняется.
- [ ] Проверить, что робот не может залить телеметрию от имени `r9` (claim vs данные).
