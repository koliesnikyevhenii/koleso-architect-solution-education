[[06 — Active Directory vs Microsoft Entra ID|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Keycloak и .NET]]

# Урок 7 — Kerberos vs OpenID Connect

> [!summary] Коротко
> Kerberos и **OpenID Connect (OIDC)** решают одну задачу — SSO через доверенную третью сторону, — но для разных миров. Kerberos: бинарный протокол для **корпоративной сети**, симметричные ключи, ticket привязан к session key. OIDC (поверх **OAuth 2.0**): HTTP-протокол для **интернета и приложений**, подписанные **JWT**, браузерные редиректы, bearer tokens. Почти каждое понятие Kerberos имеет аналог в OIDC.

## Цель

Перекладывать знания Kerberos на OIDC и обратно, понимать фундаментальные отличия (ключи, транспорт, bearer vs proof) и выбирать протокол под задачу.

> [!note] База
> Основы OAuth 2.0/OIDC — в [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]]. Здесь — только сравнение.

## Термины

- **IdP / OpenID Provider (OP)** — сервер аутентификации (Entra ID, Keycloak, AD FS, Auth0). Self-hosted вариант на практике — [[08 — Keycloak и .NET]].
- **Relying Party (RP) / Client** — приложение, которое доверяет IdP.
- **ID token** — JWT «кто вошёл» для клиента; **Access token** — «пропуск» к API (resource server).
- **Refresh token** — для получения новых access tokens без повторного входа.
- **JWKS** — публичные ключи IdP для проверки подписи JWT (`/.well-known/openid-configuration` → `jwks_uri`).
- **Audience (`aud`)**, **scope (`scp`)**, **claims**.
- **Bearer token** — кто держит, тот и прав.
- **Sender-constrained token** — токен привязан к ключу клиента: **DPoP** (RFC 9449) или **mTLS** (RFC 8705).
- **On-Behalf-Of (OBO)** / **Token Exchange** (RFC 8693) — обмен токена пользователя на токен к downstream API.

## Теория

### Один и тот же сюжет

```mermaid
sequenceDiagram
    participant U as Пользователь/Клиент
    participant IdP as KDC ↔ OpenID Provider
    participant R as Сервис ↔ API
    U->>IdP: Kerberos: AS-REQ ↔ OIDC: /authorize + логин + MFA
    IdP-->>U: TGT ↔ SSO-cookie IdP + refresh token (PRT)
    U->>IdP: TGS-REQ для SPN ↔ /token для scope/audience
    IdP-->>U: Service ticket ↔ Access token (JWT)
    U->>R: AP-REQ ↔ Authorization: Bearer eyJ...
    R->>R: Расшифровать ключом сервиса ↔ проверить подпись по JWKS
    R-->>U: Ответ
```

### Словарь соответствий

| Kerberos | OIDC / OAuth 2.0 |
|---|---|
| KDC (AS + TGS) | Authorization Server / OpenID Provider (`/authorize`, `/token`) |
| Realm / domain | Tenant / issuer (`iss`) |
| Principal | Subject (`sub`, в Entra также `oid`) |
| AS-REQ, pre-auth | Интерактивный логин: пароль, MFA, passkey |
| **TGT** | SSO-сессия IdP + **refresh token** (на Windows — **PRT**) |
| **Service ticket** | **Access token** |
| **SPN** | **Audience** (`aud`) / App ID URI + **scopes** |
| PAC (SID групп) | Claims: `groups`, `roles`, `scp` |
| Ключ сервиса (shared с KDC) | Публичный ключ IdP (JWKS) — **ничего общего секретного** |
| Authenticator (доказательство session key) | Нет — bearer; опционально DPoP / mTLS |
| AP-REP (mutual auth) | TLS-сертификат сервера |
| Ticket lifetime ~10 ч | Access token ~60–90 мин, refresh — дни/недели |
| **KCD / S4U2Proxy** | **On-Behalf-Of** / Token Exchange |
| **Protocol transition / S4U2Self** | Нет прямого аналога; ближе — client credentials + доверие приложению |
| Service account → сервис | **Client credentials flow** (service principal / managed identity) |
| Clock skew 5 мин | `nbf`/`exp` + допуск (`ClockSkew` в .NET по умолчанию 5 мин) |
| Порт 88, ASN.1, UDP/TCP | HTTPS, JSON, браузерные редиректы |

### Фундаментальные отличия

**1. Криптография и доверие.**
Kerberos — **симметричный**: KDC знает ключи всех сервисов. OIDC — **асимметричный**: IdP подписывает приватным ключом, любой API проверяет публичным, IdP не знает «секретов» API, а API может не иметь сетевого доступа к IdP (кроме загрузки JWKS).

**2. Proof vs bearer.**
Kerberos ticket бесполезен без session key: клиент каждый раз доказывает его authenticator'ом. Access token — **bearer**: украли из логов/localStorage — можно использовать до `exp`. Отсюда: короткая жизнь токенов, HTTPS везде, DPoP / mTLS для чувствительных API.

**3. Прозрачность.**
Service ticket клиенту не читается (зашифрован). JWT access token **подписан, но не зашифрован** — любой может base64-декодировать и прочитать claims. Не кладите туда секреты. (И клиент не должен парсить access token — он для API.)

**4. Транспорт и топология.**
Kerberos требует line-of-sight к DC, DNS, синхронизированных часов, домена/trust. OIDC работает через интернет, между организациями, с мобилками и SPA.

**5. UX и безопасность входа.**
OIDC-IdP добавляет MFA, Conditional Access, passkeys, risk-based policies, consent. Kerberos знает только «есть TGT — значит вошёл».

### Когда что

| Ситуация | Выбор |
|---|---|
| Новое веб-приложение / API / SPA / mobile | **OIDC + OAuth 2.0** |
| Внутренний сервис, все в домене, нужен прозрачный SSO, нет интернета | Kerberos (IWA) допустимо |
| Legacy IWA-приложение, нужен доступ извне с MFA | Entra application proxy / Private Access (OIDC снаружи → **KCD** внутри) |
| Microservice → microservice в облаке | Client credentials / managed identity / workload identity federation |
| Middle-tier API → downstream API от имени пользователя | **OBO** (облако) ↔ **KCD** (on-prem) |
| SQL Server / файловые шары on-prem | Kerberos |
| B2B / клиенты извне / социальные логины | OIDC |

## Практика: одно и то же в ASP.NET Core

```csharp
// --- Kerberos / IWA ---
builder.Services.AddAuthentication(NegotiateDefaults.AuthenticationScheme)
    .AddNegotiate();
// User.Identity.Name = "CONTOSO\\ivan", группы = ClaimTypes.GroupSid

// --- OIDC: веб-приложение с логином ---
builder.Services.AddAuthentication(OpenIdConnectDefaults.AuthenticationScheme)
    .AddMicrosoftIdentityWebApp(builder.Configuration.GetSection("AzureAd"));

// --- OAuth 2.0: API принимает access token ---
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddMicrosoftIdentityWebApi(builder.Configuration.GetSection("AzureAd"))
    // аналог KCD: включить OBO для вызова downstream API
    .EnableTokenAcquisitionToCallDownstreamApi()
    .AddInMemoryTokenCaches();
```

```csharp
// OBO вручную через MSAL — аналог S4U2Proxy
var cca = ConfidentialClientApplicationBuilder.Create(clientId)
    .WithClientSecret(secret)                 // в проде — сертификат или managed identity
    .WithAuthority($"https://login.microsoftonline.com/{tenantId}")
    .Build();

var result = await cca.AcquireTokenOnBehalfOf(
        new[] { "api://orders-api/Orders.Read" },          // ≈ SPN бэкенда
        new UserAssertion(incomingAccessToken))             // ≈ ticket пользователя ко мне
    .ExecuteAsync();
```

```csharp
// Клиент: Kerberos vs Bearer
new HttpClientHandler { UseDefaultCredentials = true };            // Kerberos
http.DefaultRequestHeaders.Authorization =
    new AuthenticationHeaderValue("Bearer", result.AccessToken);    // OAuth
```

## Грабли

> [!warning] ID token ≠ access token
> ID token — для клиента («кто вошёл»), не отправляй его в API. Для API — access token с правильным `aud`. Это как предъявить TGT вместо service ticket.

> [!warning] Проверка audience
> API обязан проверять `aud` (и `iss`). Без этого токен, выданный для другого API, будет принят — аналог «принять ticket для чужого SPN».

> [!warning] Bearer в логах
> Логирование заголовков `Authorization` = утечка сессий. В Kerberos украденный ticket без session key бесполезен; JWT — нет.

> [!tip] Lead-угол
> На архитектурном ревью формулировка «мы используем Windows Auth» должна сразу вызывать вопросы: **Kerberos или NTLM на самом деле? Есть ли double hop? Как будет работать за пределами сети / в контейнерах / на Linux? Какой план миграции на OIDC?**

## Самопроверка

> [!question]- Что в OIDC играет роль SPN?
> Audience (`aud`) / Application ID URI плюс scopes — «для какого API и с какими правами выдан токен».

> [!question]- Почему украденный JWT опаснее украденного Kerberos ticket?
> JWT — bearer: достаточно им владеть. Kerberos ticket требует session key для authenticator, а он у клиента в памяти LSASS, а не в ticket. (Атаки pass-the-ticket существуют, но требуют извлечь ключ вместе с ticket с машины.)

> [!question]- Какой OAuth-flow соответствует KCD?
> **On-Behalf-Of** (Entra) / **Token Exchange** RFC 8693: middle-tier обменивает токен пользователя на токен к downstream API, IdP проверяет, что это разрешено.

> [!question]- Почему API в OIDC может не ходить к IdP на каждый запрос, как и сервис в Kerberos?
> Токен подписан, API проверяет подпись по закэшированному JWKS. Аналогично Kerberos-сервису, который расшифровывает ticket своим ключом без DC.

> [!question]- Как опубликовать старое IWA-приложение для внешних пользователей с MFA, не переписывая его?
> Entra application proxy / Private Access: снаружи пользователь входит через OIDC + Conditional Access, коннектор внутри делает KCD с protocol transition к приложению.

## Задание

- [ ] Взять JWT access token из своего проекта (dev), декодировать на jwt.ms и сопоставить claims с полями Kerberos ticket/PAC из таблицы.
- [ ] Для одного внутреннего IWA-сервиса записать план миграции на OIDC: что меняется на клиенте, в API, в доступе к БД.
