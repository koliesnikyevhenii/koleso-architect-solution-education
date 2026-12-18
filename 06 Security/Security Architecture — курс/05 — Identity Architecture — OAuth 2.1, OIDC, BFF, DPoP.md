[[04 — OWASP ASVS как чек-лист требований|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Zero Trust и сетевая сегментация]]

# Урок 5 — Identity Architecture: OAuth 2.1, OIDC, BFF, DPoP

> [!summary] Коротко
> Протоколы ты знаешь (см. [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]] и [[08 — Keycloak и .NET]]). Архитектурный вопрос другой: **какой поток для какого клиента, где живут токены, как они ограничены и как identity пользователя доходит до API, сервисов и AI-агента**. Короткий ответ 2026 года: для браузерных приложений — **BFF** (RFC 10017 называет его самым безопасным вариантом), для сервисов — **workload identity / client credentials**, для цепочек — **token exchange / on-behalf-of**, для повышенного риска — **sender-constrained токены (DPoP или mTLS)**.

## Цель

Уметь выбрать identity-архитектуру для системы «Umbraco + Vue/Nuxt + API + AI chat», обосновать её в ADR и реализовать BFF на ASP.NET Core.

## Термины

- **OAuth 2.1** — консолидация OAuth 2.0 + лучших практик; на 2026-12 всё ещё Internet-Draft (draft-ietf-oauth-v2-1), но де-факто стандарт.
- **RFC 9700** — OAuth 2.0 Security Best Current Practice (BCP).
- **RFC 10017** — OAuth 2.0 for Browser-Based Applications (BCP 212, август 2026): BFF, token-mediating backend, browser-only клиент.
- **PKCE** — защита authorization code от перехвата; в OAuth 2.1 обязателен для всех клиентов.
- **BFF** — серверный confidential client, держит токены, браузеру отдаёт только сессионную cookie и проксирует API.
- **DPoP** (RFC 9449) — токен привязан к ключу клиента; каждый запрос подписан DPoP-proof JWT.
- **Token exchange** (RFC 8693) — обмен токена пользователя на токен для другого audience.
- **Resource indicators** (RFC 8707) — указание, для какого ресурса нужен токен (обязательно в MCP-авторизации).

## Теория

### Что изменил OAuth 2.1 относительно 2.0

| Было в 2.0 | В 2.1 |
|---|---|
| Implicit flow для SPA | Удалён |
| Resource Owner Password Credentials | Удалён |
| PKCE — для мобильных | Обязателен для authorization code у всех клиентов |
| Redirect URI с wildcard / частичным совпадением | Только точное совпадение |
| Bearer token в query string | Запрещён |
| Refresh token для public client как угодно | Должен быть sender-constrained или ротироваться при каждом использовании |

### Три архитектуры для браузерного приложения (RFC 10017)

```mermaid
flowchart LR
    subgraph A[1. BFF — рекомендован]
      B1[Browser] -- cookie<br/>__Host-, HttpOnly, SameSite --> BFF[BFF<br/>confidential client]
      BFF -- access token --> API1[API]
    end
    subgraph Bm[2. Token-mediating backend]
      B2[Browser] -- получает access token --> TMB[Backend<br/>получает токены]
      B2 -- access token --> API2[API]
    end
    subgraph C[3. Browser-only client]
      B3[Browser<br/>public client + PKCE] -- access token --> API3[API]
    end
```

RFC перечисляет их **в порядке убывания безопасности**. В варианте 3 любой XSS даёт атакующему токены (и не только из localStorage — скрипт может сам пройти silent-flow). В BFF XSS всё ещё опасен (атакующий может делать запросы через сессию), но **токены не утекают** за пределы вкладки и не живут дольше сессии. Требования к cookie BFF по RFC: `Secure`, `HttpOnly` (MUST), `SameSite=Strict`, `Path=/`, без `Domain`, префикс `__Host-` (SHOULD); защита от CSRF обязательна — например, требовать кастомный заголовок, чтобы срабатывал CORS preflight.

### Карта потоков для Agency Portal

| Клиент | Поток | Токены где | Комментарий |
|---|---|---|---|
| Vue/Nuxt в составе Umbraco-сайта | Authorization code + PKCE через **BFF** (сам Umbraco-хост) | Сервер, в сессии | Члены входят через OIDC (Entra External ID / Keycloak / Cognito) |
| Редакторы backoffice | OIDC external login Umbraco + MFA | Cookie Umbraco | Отдельный tenant/realm, conditional access |
| BFF → Portal API | Access token пользователя (audience `portal-api`) | В BFF | Пользовательский контекст сохраняется |
| AI chat → Portal API (tool) | **Token exchange / on-behalf-of**: токен пользователя → токен с узким scope `orders.read` | В chat-сервисе, на время запроса | Никакого «сервисного» супер-токена для tool |
| Фоновые задачи → API | Client credentials или managed identity | Платформа | Отдельный client, минимальные scopes |
| Мобильное приложение | Authorization code + PKCE, refresh token с ротацией или DPoP | Secure storage устройства | |

### Sender-constrained токены: DPoP vs mTLS

Bearer-токен — как наличные: кто держит, тот и платит. **DPoP** привязывает токен к паре ключей клиента: AS выдаёт токен с `cnf.jkt` (thumbprint ключа), а клиент к каждому запросу прикладывает заголовок `DPoP` — JWT, подписанный приватным ключом, с методом, URL, временем и (для RS) хэшем токена `ath`. Украденный токен без ключа бесполезен. **mTLS-bound tokens** (RFC 8705) делают то же через клиентский сертификат — проще для service-to-service, сложнее для браузеров. DPoP имеет смысл для публичных клиентов (мобильные, SPA без BFF) и для высокорисковых API (финансы, open banking, FAPI 2.0). В BFF-архитектуре токены и так не покидают сервер, поэтому DPoP там — дополнительный слой, а не необходимость.

## Практика

BFF на ASP.NET Core: cookie-сессия + OIDC + YARP-прокси к API с подстановкой токена. ⚠️ Альтернатива — пакет Duende.BFF (готовые anti-forgery, управление сессиями, token management; **коммерческая лицензия** для компаний выше порога выручки — проверь условия).

```csharp
builder.Services.AddAuthentication(o =>
{
    o.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
    o.DefaultChallengeScheme = OpenIdConnectDefaults.AuthenticationScheme;
})
.AddCookie(o =>
{
    o.Cookie.Name = "__Host-portal";
    o.Cookie.SecurePolicy = CookieSecurePolicy.Always;
    o.Cookie.HttpOnly = true;
    o.Cookie.SameSite = SameSiteMode.Strict;
    o.Cookie.Path = "/";
    o.ExpireTimeSpan = TimeSpan.FromHours(8);
    o.SlidingExpiration = true;
    o.Events.OnRedirectToLogin = ctx =>   // для /api — 401, а не 302 на IdP
    {
        if (ctx.Request.Path.StartsWithSegments("/api")) ctx.Response.StatusCode = 401;
        else ctx.Response.Redirect(ctx.RedirectUri);
        return Task.CompletedTask;
    };
})
.AddOpenIdConnect(o =>
{
    o.Authority = cfg["Oidc:Authority"];
    o.ClientId = cfg["Oidc:ClientId"];
    o.ClientSecret = cfg["Oidc:ClientSecret"];   // лучше private_key_jwt (урок 7)
    o.ResponseType = "code";
    o.UsePkce = true;
    o.SaveTokens = true;                          // токены в зашифрованной auth-cookie/сессии
    o.Scope.Add("portal-api.orders");
    o.Scope.Add("offline_access");
    o.MapInboundClaims = false;
    o.PushedAuthorizationBehavior = PushedAuthorizationBehavior.UseIfAvailable; // PAR, .NET 9+ ⚠️
});

builder.Services.AddReverseProxy()
    .LoadFromConfig(cfg.GetSection("ReverseProxy"))
    .AddTransforms(t => t.AddRequestTransform(async ctx =>
    {
        var token = await ctx.HttpContext.GetTokenAsync("access_token");
        if (token is not null)
            ctx.ProxyRequest.Headers.Authorization = new("Bearer", token);
        ctx.ProxyRequest.Headers.Remove("Cookie");   // cookie сайта не уходит в API
    }));

var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();

// CSRF: SPA обязана слать кастомный заголовок → браузер делает CORS preflight
app.Use(async (ctx, next) =>
{
    if (ctx.Request.Path.StartsWithSegments("/api") && !HttpMethods.IsGet(ctx.Request.Method) &&
        ctx.Request.Headers["X-CSRF"] != "1")
    { ctx.Response.StatusCode = 400; return; }
    await next();
});
app.MapReverseProxy().RequireAuthorization();
```

Что в этом коде осталось за кадром и должно быть в проекте: **обновление access token по refresh token** до истечения (иначе через час API начнёт отвечать 401) и **хранение токенов** — при `SaveTokens` они лежат в auth-cookie (зашифрованы Data Protection, но cookie растёт); для больших токенов используй `ITicketStore` с серверным хранилищем (Redis). ⚠️ Имя свойства `PushedAuthorizationBehavior` — из .NET 9; сверь с документацией.

Token exchange для AI-tool (RFC 8693) — вызов к Keycloak (в Keycloak token exchange — см. [[08 — Keycloak и .NET]]):

```csharp
var form = new Dictionary<string, string>
{
    ["grant_type"] = "urn:ietf:params:oauth:grant-type:token-exchange",
    ["subject_token"] = userAccessToken,
    ["subject_token_type"] = "urn:ietf:params:oauth:token-type:access_token",
    ["audience"] = "portal-api",
    ["scope"] = "orders.read"                    // уже, чем у исходного токена
};
using var resp = await http.PostAsync(tokenEndpoint, new FormUrlEncodedContent(form));
```

## Грабли

> [!warning] Токены в localStorage «потому что так проще»
> Любой XSS или скомпрометированный npm-пакет = эксфильтрация токенов. Для бизнес-приложений с PII — BFF.

> [!warning] Один «God token» для AI-агента
> Если chat-сервис ходит в API с сервисным токеном с полными правами, prompt injection превращается в Elevation of Privilege. Tool должен действовать **от имени пользователя** и с минимальным scope.

> [!warning] Не проверяется audience
> API, который принимает любой токен «нашего» IdP, примет и токен для другого приложения. `Audience` обязателен; в MCP — плюс resource indicators.

> [!warning] OAuth 2.1 как «новый протокол»
> Это не новая версия, требующая миграции, а набор уже существующих лучших практик. Проверяй соответствие, а не «переходи».

## 💡 Архитектор-угол

Identity — решение, которое почти невозможно поменять после запуска: от него зависят cookie, CORS, домены, мобильные клиенты и интеграции. Фиксируй его в **ADR** до первой строки кода: IdP (Entra External ID / Keycloak / Cognito — на AWS-проектах Cognito часто выбирают по умолчанию), архитектура браузерного клиента, потоки сервисов, кто выдаёт токены AI-агентам. Сравнение IdP — в [[06 — Active Directory vs Microsoft Entra ID]] и [[08 — Keycloak и .NET]]; MCP-авторизация — в [[Этап 3 — MCP-трек (.NET Lead)]].

## Самопроверка

> [!question]- Какие три архитектуры браузерного клиента описывает RFC 10017 и какую он рекомендует?
> BFF, token-mediating backend, browser-only клиент — в порядке убывания безопасности; BFF сильно рекомендован для бизнес-приложений и приложений с PII.

> [!question]- Что OAuth 2.1 убрал из OAuth 2.0?
> Implicit flow и password grant; запретил bearer-токены в query и неточные redirect URI; сделал PKCE обязательным.

> [!question]- Как DPoP защищает украденный токен?
> Токен привязан к thumbprint ключа клиента (`cnf.jkt`); без приватного ключа нельзя сделать валидный DPoP-proof на конкретный метод и URL.

> [!question]- Почему AI-tool должен получать токен через token exchange, а не использовать сервисный?
> Чтобы API проверял права конкретного пользователя и узкий scope; тогда prompt injection не даёт доступа шире, чем у пользователя.

> [!question]- Зачем BFF требует кастомный заголовок на изменяющих запросах?
> Это CSRF-защита: кросс-доменный запрос с кастомным заголовком вызывает CORS preflight, который BFF не разрешит для чужих origin.

## Задание

- [ ] Напиши `docs/security/adr-001-identity.md`: IdP, архитектура браузерного клиента, потоки для 6 клиентов из таблицы, обоснование, последствия.
- [ ] Реализуй BFF на Umbraco/ASP.NET Core хосте по образцу, включая refresh токена.
- [ ] Реализуй token exchange для tool «статус заявки» и проверь, что токен tool не даёт доступа к `orders.write`.
- [ ] Добавь в threat model угрозы S/E для каждого потока.
