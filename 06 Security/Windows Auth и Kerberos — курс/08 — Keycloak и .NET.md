[[07 — Kerberos vs OpenID Connect|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Практикум и итоговый тест]]

# Урок 8 — Keycloak и .NET

> [!summary] Коротко
> **Keycloak** — open-source OpenID Provider (OIDC / OAuth 2.0 / SAML), который ставится **у себя**: Docker, Kubernetes, VM. Это on-prem / self-hosted альтернатива Entra ID — и одновременно **мост из мира Kerberos**: Keycloak умеет брать пользователей из **Active Directory (LDAP)** и логинить их **по Kerberos (SPNEGO)** без пароля, а приложениям отдавать уже обычные **JWT**. ASP.NET Core подключается к нему стандартными `AddJwtBearer` / `AddOpenIdConnect` — специальная библиотека не обязательна.

> [!info] Актуальность
> Факты проверены 2026-12-18: Keycloak **26.8.3** (15.12.2026), NuGet `Keycloak.AuthServices.*` **3.0.0**, Aspire-интеграция Keycloak — **preview**. Keycloak выпускает минорные версии примерно раз в квартал — перед практикой сверь [keycloak.org/docs](https://www.keycloak.org/documentation) и release notes.

## Цель

Поднять Keycloak локально, понять его модель (realm → client → roles / scopes → mappers), подключить к нему ASP.NET Core Web API и веб-приложение, разобраться с ролями в токене, service-to-service и token exchange, и связать всё это с AD/Kerberos из уроков 1–6.

## Термины

- **Realm** — изолированное пространство: свои users, clients, roles, ключи подписи. Аналог **tenant** в Entra / **domain (realm)** в Kerberos. Realm `master` — только для администрирования Keycloak, приложения туда не кладут.
- **Client** — приложение, зарегистрированное в realm (≈ app registration в Entra).
  - **Confidential client** — есть секрет / ключ (Client authentication = On): серверное веб-приложение, API, сервис.
  - **Public client** — секрета нет (SPA, mobile, CLI) → обязателен **PKCE**.
- **Realm roles / Client roles** — роли уровня realm и уровня конкретного клиента (≈ app roles в Entra).
- **Client scope** — набор claims/mappers, который подмешивается в токен (`profile`, `email`, `roles`, свои scopes).
- **Protocol mapper** — правило «что и под каким именем положить в токен»: Audience, Group Membership, User Attribute, Hardcoded claim…
- **Service account** — у confidential client можно включить: это его собственная учётка для **client credentials** (≈ service principal / gMSA).
- **User Federation** — подключение внешнего каталога пользователей: **LDAP / Active Directory**, **Kerberos**.
- **Identity Brokering** — вход через внешний IdP (Entra ID, Google, другой Keycloak, SAML IdP).
- **Authentication flow** — настраиваемая цепочка шагов логина (Cookie → **Kerberos** → форма → OTP / passkey).
- **Organizations** — мультиарендность B2B внутри одного realm (организации, домены, приглашения).

## Теория

### Модель Keycloak на одной схеме

```mermaid
flowchart TB
    subgraph KC[Keycloak]
        M[realm master<br/>только админы]
        subgraph R[realm lab]
            U[Users / Groups]
            RR[Realm roles]
            C1[client: web-app<br/>confidential, Auth Code + PKCE]
            C2[client: orders-api<br/>audience для токенов]
            C3[client: worker<br/>service account]
            CS[Client scopes + mappers]
            UF[User Federation:<br/>LDAP → AD, Kerberos]
        end
    end
    AD[(Active Directory<br/>DC01)] -->|LDAP sync / bind| UF
    UF --> U
    C1 -->|access token aud=orders-api| C2
```

### Endpoints, которые надо знать

Всё выводится из **issuer** `https://<host>/realms/<realm>`:

| Endpoint | Путь |
|---|---|
| Discovery | `/realms/lab/.well-known/openid-configuration` |
| Authorize | `/realms/lab/protocol/openid-connect/auth` |
| Token | `/realms/lab/protocol/openid-connect/token` |
| JWKS | `/realms/lab/protocol/openid-connect/certs` |
| UserInfo | `/realms/lab/protocol/openid-connect/userinfo` |
| Logout | `/realms/lab/protocol/openid-connect/logout` |
| Admin REST API | `/admin/realms/lab/...` |

В .NET достаточно указать `Authority = issuer` — остальное middleware достанет из discovery.

### Как выглядит access token Keycloak

```json
{
  "iss": "http://localhost:8080/realms/lab",
  "aud": ["orders-api", "account"],
  "sub": "5b1c…",            // UUID пользователя в Keycloak
  "azp": "web-app",          // какой client запросил токен
  "typ": "Bearer",
  "scope": "openid profile email orders.read",
  "preferred_username": "ivan",
  "realm_access":    { "roles": ["employee", "offline_access"] },
  "resource_access": { "orders-api": { "roles": ["orders-reader"] } },
  "groups": ["/sales"]       // только если добавлен Group Membership mapper
}
```

Отличия от Entra, о которые спотыкаются:

1. **Роли вложены в JSON** (`realm_access.roles`, `resource_access.<client>.roles`), а не плоский массив `roles`. ASP.NET Core сам их **не увидит** — `[Authorize(Roles = "...")]` не сработает без маппинга.
2. **`aud` по умолчанию** — часто только `account` (или вообще нет нужного API). Для API нужен **Audience mapper** (или client scope с ним).
3. `sub` — UUID Keycloak; если пользователь из AD — в атрибутах есть `LDAP_ID` (objectGUID) и `LDAP_ENTRY_DN`.

### Kerberos → Keycloak → OIDC: мост из прошлых уроков

Это то, ради чего урок стоит в этом курсе. Keycloak может быть **on-prem аналогом Entra application proxy наоборот**: пользователь в домене входит **без пароля по Kerberos**, а приложения (в том числе на Linux, в контейнерах, вне домена) получают **JWT**.

```mermaid
sequenceDiagram
    participant B as Браузер (CLIENT01, LAB\ivan)
    participant App as ASP.NET Core (любой хост, не в домене)
    participant KC as Keycloak (SPN HTTP/keycloak.lab.local)
    participant DC as DC01 (KDC + LDAP)
    B->>App: GET /
    App-->>B: 302 → KC /auth (OIDC, PKCE)
    B->>KC: GET /auth
    KC-->>B: 401 WWW-Authenticate: Negotiate
    B->>DC: TGS-REQ для HTTP/keycloak.lab.local
    DC-->>B: Service ticket
    B->>KC: Authorization: Negotiate YII… (Kerberos)
    KC->>KC: Расшифровать ticket ключом из keytab
    KC->>DC: LDAP lookup LAB\ivan (атрибуты, группы)
    KC-->>B: 302 → App ?code=…
    B->>App: callback ?code
    App->>KC: /token (code + PKCE verifier + client secret)
    KC-->>App: id_token + access_token (JWT)
```

Что нужно:
- В AD — учётка для Keycloak (лучше отдельная, не пользовательская) + **SPN** `HTTP/keycloak.lab.local` + **keytab** (`ktpass`). Всё из [[03 — Service Principal Name (SPN)]]: имя хоста в URL = имя в SPN, без дублей.
- В Keycloak — **User Federation → LDAP** (vendor *Active Directory*) с включённым **Allow Kerberos authentication**, Kerberos realm `LAB.LOCAL`, principal `HTTP/keycloak.lab.local@LAB.LOCAL`, путь к keytab.
- В **Authentication → browser flow** шаг **Kerberos** перевести из *Disabled* в *Alternative*.
- В браузере — `keycloak.lab.local` в зоне **Local intranet** ([[01 — Windows Integrated Authentication]]).

> [!tip] Delegation через Keycloak
> Если включить **Kerberos credential delegation** в LDAP-провайдере, Keycloak кладёт делегированный Kerberos credential в токен (claim `gss_delegation_credential`) — приложение может пойти к SQL под пользователем. Это фактически **unconstrained delegation** через JWT ([[05 — Constrained Delegation (KCD)]]): по умолчанию — **не включать**, предпочитать trusted subsystem.

### Service-to-service и token exchange

| Задача | Kerberos / Entra | Keycloak |
|---|---|---|
| Сервис ходит под собой | gMSA / managed identity | Confidential client + **Service account** → `grant_type=client_credentials` |
| Middle-tier → downstream API от имени пользователя | KCD / **OBO** | **Standard Token Exchange** (RFC 8693, `grant_type=urn:ietf:params:oauth:grant-type:token-exchange`) |
| Привязка токена к клиенту | Session key / authenticator | **DPoP** или mTLS (client certificate bound tokens) |

> [!note] Token exchange в Keycloak
> Начиная с 26.2 есть **Standard Token Exchange (V2)** — поддерживаемая фича, включается в настройках клиента (*Standard Token Exchange: On*). Она обменивает токен **внутри одного realm** на токен с нужным `audience`/`scope` — ровно OBO. Старый **Legacy token exchange (V1)** (impersonation, внешние IdP) — preview-фича, в новых проектах не опираться. Проверь актуальный статус в docs перед использованием.

### Keycloak vs Entra ID — когда что

| Критерий | Keycloak | Microsoft Entra ID |
|---|---|---|
| Где живёт | У тебя (Docker/K8s/VM), нужна PostgreSQL | SaaS Microsoft |
| Стоимость | Бесплатно (Apache 2.0) + твоя эксплуатация | Лицензии (P1/P2 для Conditional Access) |
| Эксплуатация | HA, бэкапы БД, обновления, ключи, мониторинг — **на тебе** | На Microsoft |
| AD on-prem | LDAP federation + Kerberos напрямую | Entra Connect / Cloud Sync, Kerberos через app proxy |
| Air-gapped / data residency | ✅ | ❌ |
| M365, Conditional Access, Intune, PRT | ❌ | ✅ |
| Кастомизация логина / темы / SPI-расширения на Java | ✅ полная | Ограниченная (Entra External ID — брендинг) |
| B2C / клиенты извне | ✅ Organizations, Identity Brokering | Entra External ID |

**Правило Lead'а:** если компания уже в M365 — сотрудникам Entra ID. Keycloak — когда нужен self-hosted (регулятор, air-gap, on-prem продукт клиента), B2B/B2C с полной кастомизацией, или когда продукт поставляется клиентам вместе со своим IdP.

## Практика

### 1. Поднять Keycloak в Docker

```yaml
# docker-compose.yml — dev-режим
services:
  keycloak:
    image: quay.io/keycloak/keycloak:26.8
    command: start-dev --import-realm
    environment:
      KC_BOOTSTRAP_ADMIN_USERNAME: admin      # временный админ (с 26.0; раньше KEYCLOAK_ADMIN)
      KC_BOOTSTRAP_ADMIN_PASSWORD: admin
      KC_HEALTH_ENABLED: "true"
    ports:
      - "8080:8080"   # приложение
      - "9000:9000"   # management: /health, /metrics
    volumes:
      - ./realm:/opt/keycloak/data/import     # lab-realm.json импортируется при старте
```

```bash
docker compose up -d
# http://localhost:8080/admin → admin/admin
```

В админке (realm `lab`):
1. **Create realm** `lab`.
2. **Users** → `ivan` (пароль, *Temporary = Off*). **Realm roles** → `employee`, назначить ivan.
3. **Clients → Create** `orders-api`: только чтобы был audience; *Client roles* → `orders-reader`, назначить ivan.
4. **Clients → Create** `web-app`: *Client authentication = On*, *Standard flow* (Authorization Code), PKCE method `S256`, Valid redirect URIs `https://localhost:5001/signin-oidc`, Post logout `https://localhost:5001/signout-callback-oidc`.
5. **Client scopes → Create** `orders.read` → Mappers → **Audience** (Included Client Audience = `orders-api`). Добавить scope в `web-app` как *Optional*.
6. **Realm settings → Action → Partial export** → сохранить `realm/lab-realm.json` в репо (без секретов) — стенд воспроизводим.

> [!warning] Dev ≠ prod
> `start-dev` = HTTP, H2 в файле, кэши локальные. Прод: `start` + `--optimized` образ, **PostgreSQL**, HTTPS, `KC_HOSTNAME`, отдельный management-порт закрыт снаружи, ≥2 узла.

### 2. Web API: принимает токен от Keycloak

```csharp
// dotnet add package Microsoft.AspNetCore.Authentication.JwtBearer
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = "http://localhost:8080/realms/lab";
        o.Audience  = "orders-api";                 // ≈ SPN: токен выдан именно для меня
        o.RequireHttpsMetadata = builder.Environment.IsProduction();
        o.MapInboundClaims = false;                 // оставить имена claims как в JWT
        o.TokenValidationParameters.NameClaimType = "preferred_username";
        o.TokenValidationParameters.RoleClaimType = ClaimTypes.Role;
    });

builder.Services.AddTransient<IClaimsTransformation, KeycloakRolesTransformation>();

builder.Services.AddAuthorizationBuilder()
    .AddPolicy("orders:read", p => p.RequireRole("orders-reader"));

app.MapGet("/orders", (ClaimsPrincipal u) => $"orders for {u.Identity!.Name}")
   .RequireAuthorization("orders:read");
```

```csharp
// Разворачиваем realm_access / resource_access в плоские role-claims
public sealed class KeycloakRolesTransformation : IClaimsTransformation
{
    private const string ClientId = "orders-api";

    public Task<ClaimsPrincipal> TransformAsync(ClaimsPrincipal principal)
    {
        if (principal.Identity is not ClaimsIdentity id || id.HasClaim(c => c.Type == ClaimTypes.Role))
            return Task.FromResult(principal);   // уже сделано (TransformAsync зовётся многократно)

        AddRoles(id, principal.FindFirst("realm_access")?.Value, "roles");
        var resource = principal.FindFirst("resource_access")?.Value;
        if (resource is not null)
        {
            using var doc = JsonDocument.Parse(resource);
            if (doc.RootElement.TryGetProperty(ClientId, out var client))
                AddRoles(id, client.GetRawText(), "roles");
        }
        return Task.FromResult(principal);
    }

    private static void AddRoles(ClaimsIdentity id, string? json, string prop)
    {
        if (json is null) return;
        using var doc = JsonDocument.Parse(json);
        if (!doc.RootElement.TryGetProperty(prop, out var roles)) return;
        foreach (var r in roles.EnumerateArray())
            id.AddClaim(new Claim(ClaimTypes.Role, r.GetString()!));
    }
}
```

> [!tip] Альтернатива без кода
> Вместо `IClaimsTransformation` можно в Keycloak на client scope `roles` добавить mapper *User Realm Role* / *User Client Role* с **Token Claim Name = `roles`** и *Multivalued = On* — тогда в токене плоский массив `roles`, и достаточно `RoleClaimType = "roles"`. Решение «где маппить» — на уровне IdP (одно место для всех API) или в коде (API не зависит от настроек realm) — запиши в ADR.

### 3. Веб-приложение с логином (OIDC)

```csharp
builder.Services.AddAuthentication(o =>
    {
        o.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
        o.DefaultChallengeScheme = OpenIdConnectDefaults.AuthenticationScheme;
    })
    .AddCookie()
    .AddOpenIdConnect(o =>
    {
        o.Authority    = "http://localhost:8080/realms/lab";
        o.ClientId     = "web-app";
        o.ClientSecret = builder.Configuration["Keycloak:ClientSecret"]; // user-secrets / Key Vault
        o.ResponseType = OpenIdConnectResponseType.Code;  // + PKCE включён по умолчанию
        o.SaveTokens   = true;                            // access token для вызова API
        o.MapInboundClaims = false;
        o.RequireHttpsMetadata = builder.Environment.IsProduction();
        o.Scope.Add("orders.read");                       // → aud=orders-api в access token
        o.TokenValidationParameters.NameClaimType = "preferred_username";
    });
```

```csharp
// Вызов API от имени пользователя
var token = await HttpContext.GetTokenAsync("access_token");
http.DefaultRequestHeaders.Authorization = new("Bearer", token);
```

Для продакшена добавь обновление access token по refresh token (например, `Duende.AccessTokenManagement.OpenIdConnect`) — иначе через 5 мин (дефолтный lifespan Keycloak) вызовы API начнут падать с 401.

### 4. Service-to-service: client credentials

```bash
curl -s -X POST http://localhost:8080/realms/lab/protocol/openid-connect/token \
  -d grant_type=client_credentials -d client_id=worker -d client_secret=$SECRET
```

```csharp
// В .NET — typed HttpClient + DelegatingHandler, который кэширует токен до exp
// (готовое: Duende.AccessTokenManagement → AddClientCredentialsTokenManagement)
```

Роли сервису назначаются на вкладке **Service account roles** клиента `worker`.

### 5. Готовые обёртки (по желанию)

| Пакет | Что даёт | Когда брать |
|---|---|---|
| `Keycloak.AuthServices.Authentication` (3.0.0) | `AddKeycloakWebApiAuthentication(config)` / `AddKeycloakWebAppAuthentication` из секции `Keycloak` (формат keycloak.json) | Быстрый старт, команда хочет конфиг «как в Keycloak» |
| `Keycloak.AuthServices.Authorization` | Маппинг ролей, **Authorization Services** (UMA, resource/scope permissions на стороне Keycloak) | Если права решаются в Keycloak, а не в коде |
| `Keycloak.AuthServices.Sdk` | Typed-клиент **Admin REST API** (users, groups, roles) | Провижининг пользователей из приложения |
| `Aspire.Hosting.Keycloak` + `Aspire.Keycloak.Authentication` | `builder.AddKeycloak("keycloak", 8080).WithRealmImport("./realm")` в AppHost; `AddKeycloakJwtBearer("keycloak", realm: "lab", …)` в сервисе | Локальная разработка на Aspire (**preview**) |

> [!warning] Версии обёрток
> `Keycloak.AuthServices` — community-библиотека (не Red Hat), мажор 3.0 мог поменять API относительно 2.x-примеров из интернета; Aspire-интеграция — preview. Сверяй имена методов с README / docs текущей версии. Стандартные `AddJwtBearer` / `AddOpenIdConnect` из примеров выше от версий Keycloak не зависят.

### 6. (Стенд) Подключить AD и Kerberos

```powershell
# DC01: учётка и SPN для Keycloak (по аналогии с уроком 3)
New-ADUser svc-keycloak -AccountPassword (Read-Host -AsSecureString) -Enabled $true `
    -PasswordNeverExpires $true -KerberosEncryptionType AES256
setspn -S HTTP/keycloak.lab.local LAB\svc-keycloak

# keytab для Keycloak (Linux-контейнер не в домене — keytab заменяет членство в домене)
ktpass /out keycloak.keytab /princ HTTP/keycloak.lab.local@LAB.LOCAL `
       /mapuser LAB\svc-keycloak /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL /pass *
```

В Keycloak: *User Federation → Add LDAP provider* → Vendor **Active Directory**, Connection URL `ldap://dc01.lab.local`, Bind DN `svc-keycloak`, Users DN `CN=Users,DC=lab,DC=local`, *Allow Kerberos authentication = On*, Kerberos realm `LAB.LOCAL`, Server principal `HTTP/keycloak.lab.local@LAB.LOCAL`, KeyTab `/opt/keycloak/conf/keycloak.keytab`. Затем *Authentication → browser → Kerberos = Alternative*. Добавить mapper **group-ldap-mapper**, чтобы AD-группы стали группами/ролями Keycloak.

## Грабли

> [!warning] Issuer mismatch в Docker
> API в контейнере ходит к `http://keycloak:8080`, а токен выдан с `iss = http://localhost:8080/realms/lab` → `IDX10205: Issuer validation failed`. Решение: один публичный hostname для всех (`KC_HOSTNAME`, `keycloak.lab.local` в DNS/hosts), либо `MetadataAddress` на внутренний адрес + `ValidIssuer` = публичный. Не отключай `ValidateIssuer`.

> [!warning] Нет нужного `aud`
> По умолчанию в access token нет audience твоего API → `IDX10214: Audience validation failed`. Не лечи `ValidateAudience = false` — добавь **Audience mapper** (это ровно SPN из урока 7: токен для чужого API не должен приниматься).

> [!warning] Роли «пропали»
> `[Authorize(Roles = "admin")]` всегда 403, хотя роль в токене есть — она лежит в `realm_access.roles`. Нужен маппинг (код выше или mapper в Keycloak). И помни про `MapInboundClaims`: без `false` имена claims переписываются в длинные URI.

> [!warning] Realm `master` для приложений
> Клиенты и пользователи приложений в `master` = админы Keycloak и приложения в одном security boundary. Всегда отдельный realm.

> [!warning] Kerberos не срабатывает, показывается форма
> Те же причины, что в уроках 1–3: hostname не в Intranet-зоне, SPN не совпадает с hostname в URL (или CNAME), keytab от другой kvno после смены пароля учётки, часы контейнера расходятся с DC > 5 мин, в flow шаг Kerberos *Disabled*. Логи: `KC_LOG_LEVEL=org.keycloak.federation.kerberos:debug`.

> [!warning] Короткий токен без refresh
> Access token Keycloak по умолчанию живёт **5 минут**. Без refresh-логики в веб-приложении — «через 5 минут всё сломалось». Не лечи увеличением lifespan до часов.

> [!tip] Lead-угол
> Keycloak бесплатен в лицензии, но не в эксплуатации: HA-кластер, PostgreSQL с бэкапами, ротация ключей realm, обновления каждые ~3 месяца (security-релизы чаще), мониторинг, DR. В ADR «Keycloak vs Entra vs Auth0» считай **TCO**, а не цену лицензии, и назначь владельца IdP.

## Самопроверка

> [!question]- Что в Keycloak соответствует Kerberos realm и tenant в Entra?
> **Realm** — изолированный набор users, clients, roles и ключей подписи; issuer = `…/realms/<realm>`.

> [!question]- Почему `[Authorize(Roles = "...")]` не работает «из коробки» с токеном Keycloak?
> Роли лежат во вложенных JSON-claims `realm_access.roles` и `resource_access.<client>.roles`, а ASP.NET Core ищет плоские role-claims. Нужен `IClaimsTransformation` или mapper в Keycloak, кладущий плоский claim `roles`.

> [!question]- Как сделать, чтобы токен для `web-app` принимался API `orders-api`?
> Добавить **Audience mapper** (Included Client Audience = `orders-api`) — напрямую в клиент или через client scope, который `web-app` запрашивает. API валидирует `aud = orders-api`.

> [!question]- Чем confidential client отличается от public и что обязательно для public?
> У confidential есть секрет/ключ для аутентификации на `/token` (серверное приложение). Public (SPA, mobile) секрет хранить не может → обязательно **PKCE**, только Authorization Code flow.

> [!question]- Какой механизм Keycloak соответствует KCD / OBO и какой — gMSA?
> KCD/OBO → **Standard Token Exchange** (RFC 8693) внутри realm. gMSA / managed identity → **service account** confidential client с **client credentials**.

> [!question]- Что нужно, чтобы пользователь домена входил в приложение через Keycloak без пароля?
> SPN `HTTP/<hostname keycloak>` на учётке + keytab; LDAP federation (Active Directory) с *Allow Kerberos authentication*; шаг Kerberos в browser flow = Alternative; hostname Keycloak в Intranet-зоне браузера; синхронизированное время.

> [!question]- Приложение в Docker получает `IDX10205 Issuer validation failed`. Причина?
> Токен выдан с публичным hostname (`localhost` / `keycloak.lab.local`), а приложение обращается к Keycloak по внутреннему имени контейнера и ждёт другой issuer. Нужен единый hostname (`KC_HOSTNAME`) или `MetadataAddress` + `ValidIssuer`.

> [!question]- Когда Keycloak, а когда Entra ID?
> Entra — сотрудники компании в M365, нужен Conditional Access / Intune / PRT, нет желания эксплуатировать IdP. Keycloak — self-hosted / air-gapped / data residency, продукт с собственным IdP для клиентов, глубокая кастомизация логина, B2B/B2C без лицензий за пользователя — при готовности эксплуатировать HA-кластер.

## Задание

- [ ] Поднять Keycloak в Docker, создать realm `lab`, клиенты `web-app`, `orders-api`, `worker`; экспортировать realm в `lab-realm.json`.
- [ ] Web API c `AddJwtBearer` + `KeycloakRolesTransformation`: `/orders` доступен только с ролью `orders-reader`. Проверить 401 (без токена), 403 (без роли), 200.
- [ ] Веб-приложение с `AddOpenIdConnect`, вызывающее `/orders` с access token пользователя; декодировать токен на jwt.io и найти `aud`, `azp`, `realm_access`.
- [ ] `worker` получает токен по client credentials и вызывает API.
- [ ] Включить Standard Token Exchange и обменять токен `web-app` на токен с `aud` downstream-API — сравнить с OBO из урока 7.
- [ ] (Со стендом из [[09 — Практикум и итоговый тест]]) подключить AD через LDAP + Kerberos и войти под `LAB\ivan` без пароля.
- [ ] Набросать ADR «Keycloak vs Entra ID» для своего проекта: требования, TCO, кто эксплуатирует.
