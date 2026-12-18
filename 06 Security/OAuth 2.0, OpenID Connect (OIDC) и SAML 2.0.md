# OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0

## Введение

Практически любой современный веб-сервис использует:

- аутентификацию;
- авторизацию;
- Single Sign-On (SSO);
- вход через Google/GitHub/Microsoft;
- доступ приложений к API от имени пользователя.

Чаще всего за этим стоят:

- OAuth 2.0
- OpenID Connect (OIDC)
- SAML 2.0

---

# Кратко

| Технология | Назначение |
|---|---|
| OAuth 2.0 | Делегирование доступа к API |
| OpenID Connect | Аутентификация пользователя |
| SAML 2.0 | Enterprise SSO |

---

# OAuth 2.0

## Что это

OAuth 2.0 — это **протокол авторизации**.

Он отвечает на вопрос:

> Может ли приложение получить доступ к ресурсу пользователя?

---

## Пример

Приложение хочет доступ к Google Drive пользователя.

OAuth позволяет:

- не отдавать пароль приложению;
- выдать ограниченный доступ;
- ограничить scope прав.

---

# Основные роли OAuth 2.0

| Роль | Описание |
|---|---|
| Resource Owner | Пользователь |
| Client | Приложение |
| Authorization Server | Сервер авторизации |
| Resource Server | API/ресурс |

---

# Authorization Code Flow

Самый популярный flow.

## Как работает

1. Пользователь нажимает Login
2. Приложение редиректит на Authorization Server
3. Пользователь логинится
4. Даёт разрешение
5. Приложение получает authorization code
6. Backend меняет code на access token
7. Access token используется для API

---

# Access Token

Используется для доступа к API.

Особенности:

- обычно JWT;
- short-lived;
- содержит scopes.

---

# Refresh Token

Позволяет:

- получать новый access token;
- не логинить пользователя повторно.

---

# OAuth 2.0 Grant Types

## Authorization Code Flow

Используется для:

- web apps;
- SPA;
- mobile apps.

Часто вместе с PKCE.

---

## Client Credentials Flow

Server-to-server взаимодействие.

Без пользователя.

Пример:

- microservice → API.

---

## Device Code Flow

Для:

- Smart TV;
- консоли;
- IoT.

---

# PKCE

Proof Key for Code Exchange.

Дополнительная защита для:

- SPA;
- mobile apps.

Сегодня считается обязательным.

---

# Важно

OAuth 2.0 НЕ занимается аутентификацией.

OAuth НЕ знает:

- кто пользователь;
- вошёл ли он;
- identity пользователя.

Для этого существует OpenID Connect.

---

# OpenID Connect (OIDC)

## Что это

OIDC — это слой аутентификации поверх OAuth 2.0.

Отвечает на вопрос:

> Кто этот пользователь?

---

# Что добавляет OIDC

Главное:

## ID Token

JWT токен с информацией о пользователе.

Пример:

```json
{
  "sub": "123",
  "name": "John Doe",
  "email": "john@example.com"
}
```

Типичный полный набор claims в ID Token:

| Claim | Значение |
|---|---|
| `iss` | Кто выпустил токен (issuer, URL сервера авторизации) |
| `sub` | Стабильный уникальный id пользователя у этого issuer'а |
| `aud` | Для кого токен — `client_id` приложения |
| `exp` / `iat` | Срок действия / время выпуска |
| `nonce` | Значение из запроса — защита от replay |
| `auth_time`, `amr`, `acr` | Когда и как пользователь аутентифицировался (пароль, MFA…) |
| `name`, `email`, … | Профиль — зависит от запрошенных scopes |

> [!warning] ID Token ≠ Access Token
> - **ID Token** — для **клиента** (приложения): «кто вошёл». Его не отправляют в API.
> - **Access Token** — для **API (resource server)**: «что этому клиенту разрешено». Клиент не должен разбирать access token — для клиента он непрозрачен.
> Частая ошибка — слать ID Token в `Authorization: Bearer` к своему API. API должен принимать только access token с правильным `aud`.

---

# Scopes OIDC

OIDC включается scope'ом `openid`. Остальные стандартные scopes управляют набором claims:

| Scope | Что даёт |
|---|---|
| `openid` | Обязателен — превращает OAuth-запрос в OIDC, выдаётся ID Token |
| `profile` | `name`, `family_name`, `given_name`, `picture`, `locale`… |
| `email` | `email`, `email_verified` |
| `address`, `phone` | Адрес, телефон |
| `offline_access` | Refresh token для работы без пользователя |

---

# Ключевые элементы OIDC

| Элемент | Зачем |
|---|---|
| **Discovery** — `/.well-known/openid-configuration` | JSON со всеми endpoint'ами (authorize, token, userinfo, jwks), поддерживаемыми алгоритмами и scopes. .NET-middleware настраивается по одному `Authority` |
| **JWKS** (`jwks_uri`) | Публичные ключи для проверки подписи токенов; поддерживает ротацию ключей по `kid` |
| **UserInfo endpoint** | Дополнительные claims о пользователе по access token |
| **Логаут** | RP-Initiated Logout (`end_session_endpoint`), Front-/Back-Channel Logout — выход из всех приложений |

---

# OIDC Authorization Code Flow + PKCE (по шагам)

```mermaid
sequenceDiagram
    participant U as Браузер
    participant C as Приложение (Client / RP)
    participant AS as Authorization Server (IdP)
    participant API as API (Resource Server)
    U->>C: Login
    C->>U: 302 → /authorize?response_type=code&scope=openid profile api&code_challenge=…&state=…&nonce=…
    U->>AS: логин (+MFA), согласие
    AS->>U: 302 → redirect_uri?code=…&state=…
    U->>C: code
    C->>AS: POST /token (code + code_verifier [+ client_secret])
    AS->>C: id_token + access_token (+ refresh_token)
    C->>C: проверить id_token: подпись (JWKS), iss, aud, exp, nonce
    C->>API: Authorization: Bearer access_token
```

Что проверяет клиент в ID Token: подпись по ключу из JWKS, `iss` = ожидаемый issuer, `aud` содержит свой `client_id`, `exp` не истёк, `nonce` совпадает с отправленным. В ASP.NET Core всё это делает middleware.

---

# OIDC в ASP.NET Core

**Web-приложение (логин пользователя, cookie-сессия):**

```csharp
builder.Services
    .AddAuthentication(options =>
    {
        options.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
        options.DefaultChallengeScheme = OpenIdConnectDefaults.AuthenticationScheme;
    })
    .AddCookie()
    .AddOpenIdConnect(options =>
    {
        options.Authority = "https://login.example.com/realms/demo"; // discovery берётся отсюда
        options.ClientId = "web-app";
        options.ClientSecret = builder.Configuration["Oidc:ClientSecret"];
        options.ResponseType = OpenIdConnectResponseType.Code;       // Authorization Code (+PKCE по умолчанию)
        options.Scope.Add("profile");
        options.Scope.Add("api");
        options.SaveTokens = true;                                   // access/refresh token в cookie-сессии
        options.GetClaimsFromUserInfoEndpoint = true;
        options.MapInboundClaims = false;                            // оставить имена claims как есть (sub, email)
    });
```

**API (проверка access token):**

```csharp
builder.Services
    .AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(options =>
    {
        options.Authority = "https://login.example.com/realms/demo";
        options.Audience = "orders-api";                             // токен должен быть выпущен для этого API
    });

builder.Services.AddAuthorization(o =>
    o.AddPolicy("orders:write", p => p.RequireClaim("scope", "orders:write")));
```

> [!tip] SPA
> Для SPA сегодня рекомендуется **BFF (Backend for Frontend)**: токены живут на сервере, браузер получает только HttpOnly cookie. Хранить access/refresh token в `localStorage` — риск XSS. Implicit flow устарел (OAuth 2.0 Security BCP, OAuth 2.1).

---

# SAML 2.0

## Что это

**SAML 2.0** (Security Assertion Markup Language, OASIS, 2005) — XML-стандарт для **Single Sign-On** между организациями и enterprise-приложениями. Он старше OAuth/OIDC и до сих пор доминирует в корпоративном мире: ADFS, Okta, Entra ID, Ping, Shibboleth, SaaS вроде Salesforce/Workday.

Отвечает на тот же вопрос, что OIDC:

> Кто этот пользователь и какие у него атрибуты (группы, роли, отдел)?

---

## Роли SAML

| Роль | Описание | Аналог в OIDC |
|---|---|---|
| **Principal** | Пользователь | End-User |
| **Identity Provider (IdP)** | Аутентифицирует и выпускает assertion (ADFS, Entra ID, Okta, Keycloak) | OpenID Provider |
| **Service Provider (SP)** | Приложение, которое доверяет IdP | Relying Party (Client) |

Доверие настраивается обменом **metadata** (XML): entityID, endpoint'ы, X.509-сертификаты для подписи/шифрования.

---

## SAML Assertion

Ответ IdP — XML-документ **Assertion**, подписанный XML Signature (и опционально зашифрованный):

```xml
<saml:Assertion ID="_a1b2" IssueInstant="2026-12-18T10:00:00Z" Version="2.0">
  <saml:Issuer>https://idp.example.com</saml:Issuer>
  <ds:Signature>…</ds:Signature>
  <saml:Subject>
    <saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">john@example.com</saml:NameID>
    <saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">
      <saml:SubjectConfirmationData InResponseTo="_req42" NotOnOrAfter="2026-12-18T10:05:00Z"
                                    Recipient="https://app.example.com/saml/acs"/>
    </saml:SubjectConfirmation>
  </saml:Subject>
  <saml:Conditions NotBefore="2026-12-18T09:59:00Z" NotOnOrAfter="2026-12-18T10:05:00Z">
    <saml:AudienceRestriction><saml:Audience>https://app.example.com</saml:Audience></saml:AudienceRestriction>
  </saml:Conditions>
  <saml:AuthnStatement AuthnInstant="2026-12-18T10:00:00Z"/>
  <saml:AttributeStatement>
    <saml:Attribute Name="groups"><saml:AttributeValue>Finance</saml:AttributeValue></saml:Attribute>
  </saml:AttributeStatement>
</saml:Assertion>
```

Части assertion: **Subject** (кто), **Conditions** (для кого и до какого времени), **AuthnStatement** (когда и как вошёл), **AttributeStatement** (атрибуты: группы, email, отдел).

---

## Как работает SP-initiated SSO

```mermaid
sequenceDiagram
    participant U as Браузер
    participant SP as Приложение (SP)
    participant IdP as IdP (ADFS / Entra ID / Okta)
    U->>SP: открыть /app
    SP->>U: AuthnRequest (HTTP-Redirect binding) → IdP
    U->>IdP: AuthnRequest
    IdP->>U: логин (или уже есть сессия IdP → без ввода пароля)
    IdP->>U: HTML-форма с SAMLResponse (HTTP-POST binding)
    U->>SP: POST /saml/acs (Assertion Consumer Service)
    SP->>SP: проверить подпись, Audience, Recipient, время, InResponseTo
    SP->>U: своя cookie-сессия
```

- **Bindings** — как сообщения переносятся: HTTP-Redirect (в query string), HTTP-POST (автосабмит формы), Artifact (по ссылке, back-channel).
- **IdP-initiated SSO** — пользователь стартует с портала IdP (плитка приложения). Удобно, но нет `InResponseTo` → выше риск подмены/replay; по возможности используйте SP-initiated.
- **Single Logout (SLO)** — есть в спецификации, но на практике работает ненадёжно.

---

## SAML в .NET

В ASP.NET Core встроенного SAML-хендлера нет (в отличие от OIDC). Варианты:

- **Sustainsys.Saml2** (open source, `AddSaml2()` как схема аутентификации);
- **ITfoxtec Identity SAML2**, коммерческие ComponentSpace SAML;
- чаще всего архитектурно лучше — **брокер**: приложение говорит только на OIDC, а SAML-федерацию с ADFS/партнёрами делает Keycloak / Entra ID / Duende IdentityServer (см. [[08 — Keycloak и .NET]]).

> [!warning] Типичные уязвимости SAML
> - **XML Signature Wrapping** — подпись проверяется на одном элементе, а приложение читает другой. Не пишите разбор SAML руками, используйте проверенную библиотеку.
> - Не проверяются `Audience`, `Recipient`, `NotOnOrAfter`, `InResponseTo` → replay и подмена assertion от другого SP.
> - Принимается неподписанная assertion или подпись не тем сертификатом; забытая ротация сертификата IdP ломает вход всем.

---

# Сравнение

| | OAuth 2.0 | OpenID Connect | SAML 2.0 |
|---|---|---|---|
| Назначение | Авторизация: делегирование доступа к API | Аутентификация (+ авторизация через OAuth) | Аутентификация / SSO (+ атрибуты) |
| Год / организация | 2012, IETF (RFC 6749) | 2014, OpenID Foundation | 2005, OASIS |
| Формат токена | Не определён (обычно JWT или opaque) | ID Token = JWT (JSON) | Assertion = XML |
| Транспорт | HTTP redirect + REST/JSON | HTTP redirect + REST/JSON | Браузерные redirect/POST формы, XML |
| Подпись | JWS (если JWT) | JWS | XML Signature |
| Mobile / SPA / API | ✅ | ✅ | ❌ неудобно (рассчитан на браузер) |
| Server-to-server | ✅ Client Credentials | через OAuth | ❌ |
| Discovery | RFC 8414 metadata | `/.well-known/openid-configuration` | XML metadata (обмен вручную/по URL) |
| Где встречается | Любые API, интеграции | Современные web/mobile, «Login with Google/Microsoft», B2C | Enterprise SSO, ADFS, старые SaaS, B2B-федерация, госсектор/универы |
| Поддержка в ASP.NET Core | JwtBearer | `AddOpenIdConnect` встроен | Только сторонние библиотеки |

---

# Когда что использовать

| Сценарий | Выбор |
|---|---|
| Новое web-приложение, нужен логин | **OIDC** (Authorization Code + PKCE) |
| SPA / mobile | **OIDC** + PKCE; для SPA — BFF |
| API должен проверять, кто и что может | **OAuth 2.0** access token (JwtBearer), scopes/roles |
| Сервис → сервис без пользователя | **OAuth 2.0 Client Credentials** (или mTLS / Managed Identity в облаке) |
| Сервис вызывает другой сервис от имени пользователя | **OAuth 2.0 Token Exchange** (RFC 8693) / On-Behalf-Of (Entra ID) |
| Корпоративный клиент требует «подключите наш ADFS / Okta по SAML» | **SAML 2.0** — лучше через брокер (Keycloak / Entra ID), а приложение остаётся на OIDC |
| Устройства без браузера (TV, CLI, IoT) | **OAuth 2.0 Device Code** |
| Внутренняя сеть Windows, AD, вход «без пароля» | **Kerberos / Windows Auth**, а снаружи — OIDC (см. [[07 — Kerberos vs OpenID Connect]]) |

> [!tip] Правило архитектора
> Приложения говорят на **одном** протоколе — OIDC/OAuth 2.0. Всё разнообразие (SAML-партнёры, AD/Kerberos, соцсети, MFA) прячется за **identity broker'ом** (Keycloak, Entra ID, Duende IdentityServer, Auth0/Okta). Тогда добавление нового корпоративного IdP — это конфигурация брокера, а не изменение кода в каждом сервисе.

---

# Самопроверка

- [ ] Почему OAuth 2.0 сам по себе не протокол аутентификации? → Он выдаёт access token для API, но не стандартизирует, **кто** пользователь; ID Token и claims добавляет OIDC.
- [ ] Чем ID Token отличается от access token и кто их потребляет? → ID Token — клиенту, access token — API.
- [ ] Зачем PKCE, если есть client_secret? → Публичные клиенты (SPA, mobile) не могут хранить секрет; PKCE защищает от перехвата authorization code. OAuth 2.1 требует PKCE для всех клиентов.
- [ ] Что проверить в SAML assertion? → Подпись (правильный сертификат), Audience, Recipient, NotBefore/NotOnOrAfter, InResponseTo.
- [ ] Клиент просит SAML, а у вас всё на OIDC — что делать? → Поставить брокер (Keycloak/Entra ID), который принимает SAML от IdP клиента и выдаёт OIDC вашим приложениям.

---

# Связанные заметки

- [[08 — Keycloak и .NET]] — realm, clients, mappers, JwtBearer/OIDC, token exchange, федерация с AD
- [[07 — Kerberos vs OpenID Connect]] — когда Windows Auth, когда OIDC
- [[Windows Auth и Kerberos — курс/00 — Оглавление|Windows Auth и Kerberos — курс]]

# Ссылки

- [RFC 6749 — OAuth 2.0](https://www.rfc-editor.org/rfc/rfc6749)
- [RFC 7636 — PKCE](https://www.rfc-editor.org/rfc/rfc7636)
- [OAuth 2.0 Security Best Current Practice (RFC 9700)](https://www.rfc-editor.org/rfc/rfc9700)
- [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html)
- [SAML 2.0 Technical Overview (OASIS)](https://docs.oasis-open.org/security/saml/Post2.0/sstc-saml-tech-overview-2.0.html)
- [Sustainsys.Saml2](https://github.com/Sustainsys/Saml2)
