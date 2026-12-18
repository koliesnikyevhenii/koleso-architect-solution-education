[[09 — Практикум и итоговый тест|← Урок 9]] · [[00 — Оглавление|Оглавление]]

# Урок 10 — OAuth 2.1, BFF, DPoP и авторизация MCP

> [!summary] Коротко
> Урок-дополнение: современный OAuth глазами того, кто **реализует** его на Keycloak + ASP.NET Core. **OAuth 2.1** убирает implicit и password grant и делает **PKCE обязательным для всех**. Браузерные приложения — через **BFF** (RFC 10017 / BCP 212): токены живут на сервере, в браузере только `__Host-` cookie. Высокорисковые токены — **DPoP** (RFC 9449): украденный токен бесполезен без приватного ключа. Сервисы — **workload identity** без секретов (managed identity, federated credentials, `private_key_jwt`), цепочки — **token exchange** (RFC 8693). И главный новый потребитель всего этого — **MCP-сервер**: по спецификации MCP он OAuth resource server с **Protected Resource Metadata** (RFC 9728) и строгой проверкой **audience**; Keycloak выступает authorization server.

> [!info] Как связан с курсом Security Architecture
> Архитектурный выбор (какой поток для какого клиента, где живут токены) разобран в [[Security Architecture — курс/05 — Identity Architecture — OAuth 2.1, OIDC, BFF, DPoP|Security Architecture, урок 5]]. Здесь — **реализация**: настройки Keycloak, код ASP.NET Core, проверки на стенде из [[08 — Keycloak и .NET]]. Не дублируй: сначала там «почему», здесь «как».

## Цель

Добавить к стенду (realm `lab`, клиенты `web-app`, `orders-api`, `worker`) BFF-приложение, DPoP-защищённый API, сервис без секрета, обмен токена и MCP-сервер `orders-mcp`, к которому подключается Claude Code через Keycloak.

## Термины

- **OAuth 2.1** — консолидация OAuth 2.0 + Security BCP (RFC 9700). На 2026-12 — всё ещё Internet-Draft (`draft-ietf-oauth-v2-1`; MCP 2026-07-28 ссылается на `-13`).
- **PKCE** (RFC 7636) — `code_verifier`/`code_challenge` (S256), защищает authorization code от перехвата и инъекции.
- **BFF** (Backend for Frontend) — серверная часть SPA, которая сама является confidential OAuth-клиентом и выдаёт браузеру только сессионную cookie. RFC 10017 (BCP 212, 2026) — «OAuth 2.0 for Browser-Based Applications».
- **DPoP** (RFC 9449) — токен привязан к ключу клиента (`cnf.jkt`), каждый запрос сопровождает подписанный proof JWT.
- **Workload identity** — идентичность процесса (pod, App Service, GitHub job), выданная платформой, без хранимого секрета.
- **Federated credential** — доверие app registration/identity к внешнему issuer'у (K8s OIDC, GitHub, другой IdP) по `iss` + `sub`.
- **`private_key_jwt`** (RFC 7523) — клиент аутентифицируется на `/token` подписанным JWT вместо секрета.
- **Token exchange** (RFC 8693) — обмен `subject_token` на токен для другого audience/scope (OBO).
- **Protected Resource Metadata** (RFC 9728) — `/.well-known/oauth-protected-resource`: resource server сообщает, какой AS его обслуживает и какие scopes есть.
- **Resource indicators** (RFC 8707) — параметр `resource`, задающий audience токена.
- **RFC 9207** — параметр `iss` в authorization response против mix-up атак.

## Теория

### OAuth 2.0 → 2.1: что поменялось на практике

| Было в 2.0 | В 2.1 | Что сделать в Keycloak / .NET |
|---|---|---|
| PKCE — для public-клиентов | **Обязателен для всех**, включая confidential | Keycloak: *Advanced → PKCE Method = S256* на каждом клиенте; `OpenIdConnectOptions.UsePkce = true` (по умолчанию) |
| Implicit grant | **Удалён** | *Implicit Flow Enabled = Off*; SPA → BFF или Code + PKCE |
| Resource Owner Password | **Удалён** | *Direct Access Grants = Off* (кроме тестов) |
| Redirect URI по префиксу/wildcard | **Точное совпадение** | Никаких `https://app/*` в *Valid redirect URIs* |
| Токен в query string | Запрещено | Только заголовок `Authorization` (SignalR — отдельный компромисс) |
| Refresh token у public-клиента | Только sender-constrained **или** с ротацией | *Revoke Refresh Token = On* (rotation) или DPoP |

### Четыре потока стенда

```mermaid
flowchart LR
    subgraph Browser
      SPA[Vue/Nuxt SPA]
    end
    SPA -- "__Host-bff cookie + X-CSRF" --> BFF[bff: ASP.NET Core + YARP]
    BFF -- "Code + PKCE (confidential)" --> KC[(Keycloak realm lab)]
    BFF -- "Bearer, aud=orders-api" --> API[orders-api]
    MOB[CLI / mobile] -- "DPoP-bound token" --> API
    W[worker pod] -- "private_key_jwt / federated SA token" --> KC
    API -- "token exchange → aud=billing-api" --> KC
    CC[Claude Code] -- "401 → PRM → Keycloak → PKCE + resource" --> MCP[orders-mcp]
    MCP -. "НЕ пробрасывает токен; свой exchange" .-> API
```

### MCP authorization: что требует спецификация (2026-07-28)

Проверено 2026-12-18 по modelcontextprotocol.io/specification/2026-07-28/basic/authorization:

1. MCP-сервер — **resource server**; авторизация для HTTP-транспорта, stdio берёт креды из окружения.
2. Сервер **MUST** отдавать PRM (RFC 9728) и на запрос без токена отвечать `401` с `WWW-Authenticate: Bearer resource_metadata="…", scope="…"`.
3. AS **MUST** иметь RFC 8414 или OIDC Discovery; клиент обязан поддерживать оба.
4. Регистрация клиента: **Client ID Metadata Documents** (SHOULD), pre-registration, **Dynamic Client Registration — deprecated**, оставлен для совместимости.
5. Клиент **MUST** слать `resource` (канонический URI MCP-сервера) и в authorize, и в token; PKCE обязателен; `iss` проверяется по RFC 9207.
6. Сервер **MUST** проверять, что токен выпущен **для него** (audience), и **MUST NOT** принимать или пробрасывать чужие токены — запрет token passthrough.
7. Нехватка прав в рантайме — `403` + `error="insufficient_scope"` + нужные scopes одним списком → клиент делает step-up.

Статус Keycloak (docs, «Integrating with MCP», ветка 26.6–26.8, проверено 2026-12-18): AS metadata, DCR, RFC 9207 — поддерживаются; **CIMD** — experimental (`--features=cimd`); **RFC 8707** — experimental (`--features=resource-indicators`); соответствие ревизиям 2025-06-18 / 2025-11-25 / 2026-07-28 — experimental. Без resource indicators audience привязывают **Audience mapper** на client scope.

## Практика

### 1. BFF на ASP.NET Core + YARP

```csharp
builder.Services.AddAuthentication(o =>
{
    o.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
    o.DefaultChallengeScheme = OpenIdConnectDefaults.AuthenticationScheme;
})
.AddCookie(o =>
{
    o.Cookie.Name = "__Host-bff";               // Secure + Path=/ + без Domain
    o.Cookie.SameSite = SameSiteMode.Strict;
    o.Cookie.HttpOnly = true;
    o.Cookie.SecurePolicy = CookieSecurePolicy.Always;
    o.Events.OnRedirectToLogin = ctx => { ctx.Response.StatusCode = 401; return Task.CompletedTask; };
})
.AddOpenIdConnect(o =>
{
    o.Authority = "https://keycloak.lab.local/realms/lab";
    o.ClientId = "bff";
    o.ClientSecret = builder.Configuration["Bff:Secret"];   // лучше private_key_jwt, см. п.3
    o.ResponseType = "code";
    o.UsePkce = true;
    o.SaveTokens = true;                        // токены — в зашифрованной cookie-сессии на сервере
    o.Scope.Add("orders.read");
    o.MapInboundClaims = false;
});

// обновление access token по refresh token (⚠️ проверь актуальную версию/API пакета)
builder.Services.AddOpenIdConnectAccessTokenManagement();   // Duende.AccessTokenManagement.OpenIdConnect

builder.Services.AddReverseProxy()
    .LoadFromConfig(builder.Configuration.GetSection("ReverseProxy"))
    .AddTransforms(t => t.AddRequestTransform(async ctx =>
    {
        var token = await ctx.HttpContext.GetUserAccessTokenAsync();
        ctx.ProxyRequest.Headers.Authorization = new("Bearer", token.AccessToken);
    }));

var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();

// CSRF: API BFF принимает только запросы с кастомным заголовком → браузер делает CORS preflight
app.Use(async (ctx, next) =>
{
    if (ctx.Request.Path.StartsWithSegments("/api") && ctx.Request.Headers["X-CSRF"] != "1")
    { ctx.Response.StatusCode = 403; return; }
    await next();
});
app.MapReverseProxy().RequireAuthorization();
app.MapGet("/bff/login", () => TypedResults.Challenge(new() { RedirectUri = "/" }));
```

> [!note] Готовые решения
> Duende BFF делает это из коробки (сессии на сервере, back-channel logout, CSRF), но требует коммерческой лицензии для большинства компаний ⚠️ — сверь условия на duendesoftware.com. Для агентских проектов на Umbraco + Nuxt вариант выше (YARP + cookie) часто достаточен.

### 2. DPoP: Keycloak + проверка на resource server

Keycloak: DPoP **официально поддерживается с 26.4** (раньше preview). На клиенте: *Advanced → Require DPoP bound tokens = On*. Для public-клиентов Keycloak привязывает к ключу только refresh token.

ASP.NET Core `JwtBearer` сам DPoP-proof не проверяет ⚠️ (на .NET 10 встроенной поддержки не нашёл), поэтому — проверка в событии `OnTokenValidated`:

```csharp
o.Events = new JwtBearerEvents
{
    OnMessageReceived = ctx =>
    {   // схема "DPoP <token>" вместо "Bearer"
        var h = ctx.Request.Headers.Authorization.ToString();
        if (h.StartsWith("DPoP ", StringComparison.Ordinal)) ctx.Token = h[5..];
        return Task.CompletedTask;
    },
    OnTokenValidated = async ctx =>
    {
        var jkt = ctx.Principal!.FindFirst("cnf")?.Value is { } cnf
            ? JsonDocument.Parse(cnf).RootElement.GetProperty("jkt").GetString() : null;
        if (jkt is null) return;                               // не DPoP-токен: решает политика API
        var proof = ctx.Request.Headers["DPoP"].ToString();
        var ok = await dpopValidator.ValidateAsync(proof, new DPoPExpectation(
            Method: ctx.Request.Method,
            Url: $"{ctx.Request.Scheme}://{ctx.Request.Host}{ctx.Request.Path}",
            AccessToken: ctx.SecurityToken.UnsafeToString(),   // для ath = SHA-256(token)
            ExpectedJkt: jkt,
            MaxAge: TimeSpan.FromSeconds(60)));
        if (!ok) ctx.Fail("invalid DPoP proof");
    }
};
```

`IDPoPValidator` проверяет: `typ=dpop+jwt`, подпись ключом из заголовка `jwk`, thumbprint (RFC 7638) этого ключа == `cnf.jkt`, `htm`/`htu` совпадают с запросом, `iat` свежий, `ath` = base64url(SHA-256(access token)), `jti` не повторялся (кеш на время окна — Redis для нескольких инстансов).

### 3. Сервис без секрета: `private_key_jwt` и federated credentials

```csharp
// worker → Keycloak: client credentials с подписанным assertion вместо секрета
var now = DateTime.UtcNow;
var assertion = new JsonWebTokenHandler().CreateToken(new SecurityTokenDescriptor
{
    Issuer = "worker", Audience = "https://keycloak.lab.local/realms/lab",
    Claims = new Dictionary<string, object> { ["sub"] = "worker", ["jti"] = Guid.NewGuid().ToString() },
    IssuedAt = now, Expires = now.AddMinutes(2),
    SigningCredentials = signingCredentials   // ключ из Key Vault / KMS, не из файла
});
var res = await http.PostAsync(tokenEndpoint, new FormUrlEncodedContent(new Dictionary<string, string>
{
    ["grant_type"] = "client_credentials",
    ["client_assertion_type"] = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
    ["client_assertion"] = assertion,
    ["scope"] = "orders.write"
}));
```

Keycloak: клиент `worker` → *Credentials → Client Authenticator = Signed JWT*, JWKS URL сервиса. Ещё лучше, когда ключа нет вовсе:

| Платформа | Механизм | В .NET |
|---|---|---|
| Azure App Service / VM | Managed identity → токен Entra | `ManagedIdentityCredential` / `DefaultAzureCredential` |
| AKS | Workload Identity: SA token pod'а ↔ federated credential на user-assigned MI | `WorkloadIdentityCredential` |
| EKS | EKS Pod Identity / IRSA → роль IAM | AWS SDK default credential chain |
| GitHub Actions / Bitbucket | OIDC-токен job'а → federated credential / IAM role | см. [[CI-CD, Platform Engineering и SRE — курс/03 — OIDC federation и секреты в CI\|OIDC federation в CI]] |
| Keycloak | SA token K8s как client assertion ⚠️ (federated client authentication появилась в 26.x как preview — проверь статус в своей версии) | form post как выше |

### 4. Token exchange (Keycloak Standard Token Exchange V2, 26.2+)

```csharp
var exchanged = await http.PostAsync(tokenEndpoint, new FormUrlEncodedContent(new Dictionary<string, string>
{
    ["grant_type"] = "urn:ietf:params:oauth:grant-type:token-exchange",
    ["client_id"] = "orders-api", ["client_secret"] = secret,   // или assertion
    ["subject_token"] = incomingAccessToken,
    ["subject_token_type"] = "urn:ietf:params:oauth:token-type:access_token",
    ["audience"] = "billing-api",
    ["scope"] = "billing.read"
}));
```

V2 работает в пределах realm и только сужает права (audience/scope), что и нужно для OBO. `orders-api` должен быть в audience исходного токена — иначе exchange отклоняется.

### 5. MCP-сервер `orders-mcp` с Keycloak

Keycloak (без feature flags): client scope `mcp:orders` + **Audience mapper** *Included Custom Audience* = `https://mcp.lab.local/mcp`; клиент для Claude Code — pre-registered public client с PKCE (или DCR/CIMD, если включены). С `--features=resource-indicators` — клиент `orders-mcp` с атрибутом `resource_url`, Keycloak сам ставит `aud` и отвечает `invalid_target` на чужой `resource`.

```csharp
// ModelContextProtocol.AspNetCore 1.x (имена — по docs csharp-sdk, проверены 2026-12-18; ⚠️ сверь с sample ProtectedMcpServer)
const string McpUrl = "https://mcp.lab.local/mcp";

builder.Services.AddAuthentication(o =>
{
    o.DefaultAuthenticateScheme = JwtBearerDefaults.AuthenticationScheme;
    o.DefaultChallengeScheme = McpAuthenticationDefaults.AuthenticationScheme; // 401 + resource_metadata
})
.AddJwtBearer(o =>
{
    o.Authority = "https://keycloak.lab.local/realms/lab";
    o.TokenValidationParameters.ValidAudience = McpUrl;   // главное: токен выпущен ДЛЯ этого сервера
    o.MapInboundClaims = false;
})
.AddMcp(o => o.ResourceMetadata = new ProtectedResourceMetadata
{
    Resource = new Uri(McpUrl),
    AuthorizationServers = { new Uri("https://keycloak.lab.local/realms/lab") },
    ScopesSupported = ["mcp:orders"]
});

builder.Services.AddAuthorization(o =>
    o.AddPolicy("orders.write", p => p.RequireAssertion(c =>
        c.User.FindFirst("scope")?.Value.Split(' ').Contains("orders.write") == true)));

builder.Services.AddMcpServer().WithHttpTransport().WithTools<OrderTools>();
var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();
app.MapMcp("/mcp").RequireAuthorization();
```

Downstream: tool `CancelOrder` вызывает `orders-api` **не** входящим токеном, а токеном из exchange (п. 4) с `audience=orders-api`. Деструктивные tools — отдельный scope и `403 insufficient_scope` для step-up.

## Грабли

> [!warning] Audience по умолчанию `account`
> Keycloak кладёт в `aud` то, что дали mappers. Без Audience mapper MCP-сервер либо отвергнет токен, либо (хуже) вы отключите проверку `ValidateAudience` — и сервер начнёт принимать токены, выпущенные для любого клиента realm.

> [!warning] Token passthrough
> MCP-сервер, который пробрасывает полученный токен в `orders-api`, превращается в confused deputy: `orders-api` не знает, что запрос пришёл через AI-агента. Спецификация это прямо запрещает — только exchange.

> [!warning] DPoP без кеша `jti`
> Proof можно переиграть в течение окна `iat`. Кеш использованных `jti` должен быть общим для всех инстансов API.

> [!warning] BFF без CSRF-защиты
> `SameSite=Strict` защищает не во всех сценариях (поддомены, старые браузеры). Кастомный заголовок + CORS — обязательная вторая линия.

> [!warning] Experimental-фичи Keycloak в проде
> `cimd` и `resource-indicators` — experimental: поведение и флаги могут поменяться в минорной версии. Для прода — Audience mapper + pre-registered клиенты, а experimental — на стенде.

## 💡 Архитектор-угол

- **Выбор по клиенту**, а не «у нас OAuth»: браузер → BFF; CLI/mobile → Code + PKCE (+ DPoP для чувствительных API); сервис → workload identity; цепочка → exchange; AI-агент → MCP authorization + exchange на каждом хопе.
- **Kerberos-аналогии из курса работают**: KCD ≈ token exchange (сужение до конкретного сервиса), PAC ≈ claims, SPN ≈ audience. Double hop в мире OAuth — это ровно запрет token passthrough.
- **IdP-стратегия агентства**: Keycloak — для on-prem и клиентов без Entra; Entra ID — Azure-клиенты (managed identity бесплатно закрывает service-to-service); Cognito — AWS. MCP-серверы должны работать с любым AS — поэтому только стандарты (PRM, RFC 8414), никаких Keycloak-специфичных claims в коде.
- Запиши решение ADR: «потоки по типам клиентов + где проверяется audience + политика DPoP».

## Самопроверка

> [!question]- Что OAuth 2.1 меняет для confidential-клиента серверного веб-приложения?
> PKCE становится обязательным и для него; точное совпадение redirect URI; никаких implicit/password. Секрет клиента не заменяет PKCE — они защищают от разных атак.

> [!question]- Почему в BFF-схеме XSS всё ещё опасен, но токены не утекают?
> Скрипт может слать запросы через сессию BFF, пока вкладка открыта, но не может прочитать HttpOnly cookie и не получает access/refresh token — после закрытия вкладки атака заканчивается.

> [!question]- Что именно проверяет resource server в DPoP-proof?
> Подпись ключом из `jwk`, thumbprint ключа = `cnf.jkt` токена, `htm`/`htu` = текущий запрос, свежий `iat`, уникальный `jti`, `ath` = хэш предъявленного токена.

> [!question]- Как MCP-клиент узнаёт, куда идти за токеном?
> Запрос без токена → `401` с `resource_metadata` → PRM (`authorization_servers`) → metadata AS (RFC 8414/OIDC) → регистрация (CIMD / pre-registered / DCR) → Code + PKCE + `resource` → токен с audience = MCP-сервер.

> [!question]- Как получить в Keycloak токен с `aud` = URL MCP-сервера без experimental-фич?
> Client scope (например `mcp:orders`) с Audience mapper *Included Custom Audience* = канонический URL сервера; клиент запрашивает этот scope.

> [!question]- Чем token exchange лучше проброса токена в downstream?
> Новый токен имеет правильный audience и суженные scopes, downstream видит, кто вызывающий (`azp`/`act`), а утечка токена на одном хопе не даёт доступа к остальным.

## Задание

- [ ] Включить PKCE S256 на всех клиентах realm `lab`, выключить implicit и direct access grants; проверить, что `web-app` без PKCE получает ошибку.
- [ ] Поднять `bff` (YARP + cookie `__Host-bff`) перед `orders-api`; убедиться в DevTools, что в браузере нет ни одного токена.
- [ ] Включить *Require DPoP bound tokens* для CLI-клиента, реализовать `IDPoPValidator` в `orders-api`, проверить replay того же proof.
- [ ] Перевести `worker` на Signed JWT (`private_key_jwt`), удалить client secret.
- [ ] Сделать `orders-mcp` (PRM + audience) и подключить из Claude Code: пройти поток 401 → PRM → Keycloak → вызов tool; добавить `CancelOrder` со scope `orders.write` и проверить step-up `403 insufficient_scope`.
- [ ] Связать с [[Этап 3 — MCP-трек (.NET Lead)]] (Дни 9–10): этот стенд — готовая база для заметок `MCP Authorization.md` и `MCP Authorization — .NET.md`.

> [!note] Facts checked 2026-12-18
> MCP authorization 2026-07-28 — modelcontextprotocol.io; Keycloak MCP guide (CIMD/RFC 8707 experimental) и DPoP GA в 26.4 — keycloak.org; RFC 10017 / BCP 212 — как в [[Security Architecture — курс/00 — Оглавление|Security Architecture]]; API `ModelContextProtocol.AspNetCore` (`AddMcp`, `McpAuthenticationDefaults`, `ProtectedResourceMetadata`) — csharp.sdk.modelcontextprotocol.io. ⚠️ Duende-лицензия, Keycloak federated client authentication, отсутствие DPoP в JwtBearer — не перепроверены. Код не компилировался.
