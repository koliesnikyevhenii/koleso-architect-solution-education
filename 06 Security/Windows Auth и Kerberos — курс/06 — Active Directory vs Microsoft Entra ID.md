[[05 — Constrained Delegation (KCD)|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Kerberos vs OpenID Connect]]

# Урок 6 — Active Directory vs Microsoft Entra ID

> [!summary] Коротко
> **Active Directory Domain Services (AD DS)** — on-prem каталог для сети: LDAP, Kerberos/NTLM, Group Policy, компьютеры в домене. **Microsoft Entra ID** (бывший Azure AD, переименован в 2023) — облачный **Identity Provider** для приложений и интернета: OIDC/OAuth 2.0/SAML, MFA, Conditional Access. Это **разные продукты с разной моделью**, а не «AD в облаке». В большинстве компаний они живут вместе — **hybrid identity**.

## Цель

Уметь объяснить разницу на собеседовании и архитектурном ревью, сопоставить понятия один-к-одному и понимать, как работают hybrid-сценарии.

## Термины

- **Forest / Domain / OU** — иерархия AD DS; **Trust** — доверие между доменами/лесами.
- **Domain Controller (DC)** — сервер AD DS: LDAP, KDC, репликация.
- **Group Policy (GPO)** — централизованные настройки машин и пользователей.
- **Tenant** — экземпляр Entra ID организации (плоский, без OU).
- **App registration / Service principal / Enterprise application** — описание приложения и его «экземпляр» в tenant.
- **Managed identity** — identity Azure-ресурса без секретов (аналог gMSA).
- **Conditional Access** — политики «кто, откуда, с какого устройства, с каким риском».
- **PRT** (Primary Refresh Token) — SSO-артефакт на Entra joined / registered устройствах (аналог TGT).
- **Microsoft Entra Connect Sync / Cloud Sync** — синхронизация AD → Entra ID.
- **PHS / PTA / Federation** — Password Hash Sync, Pass-through Authentication, федерация через AD FS.
- **Microsoft Entra Domain Services** — managed AD DS в Azure (LDAP, Kerberos, NTLM без своих DC).
- **Entra Kerberos** — Entra ID выдаёт Kerberos tickets (Azure Files, Windows Hello for Business cloud Kerberos trust).

## Теория

### Две модели

```mermaid
flowchart TB
    subgraph OnPrem[Корпоративная сеть]
        DC[(AD DS / DC)]
        PC[Domain-joined PC]
        IIS[IIS app, IWA]
        SQL[(SQL Server)]
        PC -- Kerberos/NTLM --> IIS
        PC -- LDAP, GPO --> DC
        IIS -- Kerberos --> SQL
    end
    subgraph Cloud[Интернет]
        ENTRA[(Microsoft Entra ID)]
        SPA[Web/SPA/Mobile]
        API[ASP.NET Core API]
        M365[Microsoft 365 / SaaS]
        SPA -- OIDC/OAuth --> ENTRA
        SPA -- Bearer token --> API
        M365 -- SAML/OIDC --> ENTRA
    end
    DC == Entra Connect Sync ==> ENTRA
```

- AD DS построен вокруг **сети и машин**: line-of-sight к DC, порты 88/389/445, доверие к компьютерам домена.
- Entra ID построен вокруг **HTTP и приложений**: всё через HTTPS, редиректы браузера, токены, работает из любой точки интернета.

### Сопоставление понятий

| Active Directory DS | Microsoft Entra ID |
|---|---|
| Domain / Forest | Tenant |
| OU | Administrative Units (только для делегирования администрирования) |
| User, Group | User, Group (+ dynamic groups) |
| Computer account, domain join | Device object, **Entra join** / hybrid join / registered |
| Service account / **gMSA** | **Service principal** / **Managed identity** |
| SPN | Application ID URI / `aud` + scopes |
| GPO | **Intune** + Conditional Access |
| LDAP | **Microsoft Graph** API |
| Kerberos / NTLM | **OIDC / OAuth 2.0 / SAML / WS-Fed** |
| TGT | **PRT** / refresh token + SSO-сессия IdP |
| Service ticket | Access token |
| Kerberos delegation (KCD) | **On-Behalf-Of** flow |
| Trust | B2B collaboration / cross-tenant access |
| Security log, 4624/4769 | Sign-in logs, Audit logs |
| Ручные пароли, lockout policy | MFA, passwordless, Identity Protection (risk-based) |

### Чего у Entra ID нет (и наоборот)

| В AD DS есть, в Entra ID нет | В Entra ID есть, в AD DS нет |
|---|---|
| LDAP, Kerberos, NTLM для приложений | OIDC/OAuth 2.0 «из коробки» |
| OU, GPO, schema extensions (на уровне AD) | Conditional Access, MFA, risk detection |
| Иерархия доменов, trusts | App gallery, SSO к тысячам SaaS |
| Работа без интернета | Managed identities, Workload identity federation |

Нужен LDAP/Kerberos в облаке для legacy? → **Microsoft Entra Domain Services** (managed-домен) или свои DC в Azure VM.

### Hybrid identity: как они соединяются

| Механизм | Что делает |
|---|---|
| **Entra Connect Sync / Cloud Sync** | Синхронизирует пользователей/группы из AD в Entra ID |
| **Password Hash Sync (PHS)** | Хэш от хэша пароля уходит в Entra → облако аутентифицирует само. Рекомендация по умолчанию |
| **Pass-through Authentication (PTA)** | Пароль проверяется агентом on-prem против AD |
| **Federation (AD FS)** | Entra перенаправляет вход на on-prem AD FS. Уходящая модель — Microsoft рекомендует мигрировать на PHS/PTA |
| **Seamless SSO** | Доменный ПК входит в Entra по **Kerberos** (учётка `AZUREADSSOACC`) |
| **Hybrid join + PRT** | Устройство в обоих мирах: TGT для on-prem и PRT для облака |
| **Entra application proxy / Private Access** | Публикует on-prem IWA-приложения наружу через **KCD** (урок 5) |
| **Entra Kerberos** | Entra выдаёт Kerberos tickets для Azure Files и cloud Kerberos trust |

> [!tip] .NET-ракурс
> - On-prem API: `AddNegotiate()` → `User` с `GroupSid`.
> - Облачный API: `AddMicrosoftIdentityWebApi(...)` (Microsoft.Identity.Web) → `User` с claims `oid`, `tid`, `roles`, `scp`.
> - Доступ к каталогу: `System.DirectoryServices.Protocols` (LDAP) vs `Microsoft.Graph` SDK.
> - Секреты к БД: gMSA + Integrated Security vs **Managed identity** + `Authentication=Active Directory Managed Identity` в connection string к Azure SQL.

## Практика

```powershell
# AD DS
Get-ADUser ivan -Properties MemberOf, servicePrincipalName
Get-ADDomain | Select DNSRoot, DomainMode

# Состояние устройства: AD / Entra / hybrid, есть ли PRT
dsregcmd /status   # AzureAdJoined, DomainJoined, AzureAdPrt
```

```csharp
// Entra ID: API, защищённый токеном
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddMicrosoftIdentityWebApi(builder.Configuration.GetSection("AzureAd"));

// Azure SQL без пароля через managed identity
var cs = "Server=tcp:shop.database.windows.net;Database=Shop;Authentication=Active Directory Managed Identity;";
```

## Грабли

> [!warning] «Перенесём AD в Entra ID»
> Нельзя «перенести» приложения, которые зависят от LDAP/Kerberos/NTLM/GPO, — Entra ID этих протоколов приложениям не даёт. Для них: переписать на OIDC, опубликовать через application proxy (KCD), или Entra Domain Services.

> [!warning] Groups overage
> В JWT от Entra максимум ~200 групп (в SAML — ~150); больше — в токене ссылка на Graph вместо списка. В Kerberos PAC групп больше, но тоже есть предел (MaxTokenSize). Используйте **app roles** вместо групп для авторизации в приложении.

> [!warning] Azure AD = Entra ID
> Старые доки, NuGet-пакеты и порталы ещё пишут «Azure AD». Это тот же продукт. `Microsoft.Identity.Web`, MSAL — актуальны; ADAL — мёртв.

## Самопроверка

> [!question]- Почему Entra ID — не «AD в облаке»?
> Другие протоколы (OIDC/OAuth/SAML вместо Kerberos/LDAP), плоская структура (tenant без OU и GPO), фокус на приложениях и интернете, а не на машинах в сети. Managed-аналог AD в облаке — это Entra Domain Services.

> [!question]- Что является аналогом TGT в мире Entra ID?
> **Primary Refresh Token (PRT)** на устройстве (и SSO-сессия/refresh token в браузере) — даёт получать access tokens к разным приложениям без повторного ввода пароля.

> [!question]- Что такое Seamless SSO и при чём тут Kerberos?
> Доменный ПК в корпоративной сети автоматически входит в Entra ID: браузер получает Kerberos ticket для учётки `AZUREADSSOACC`, Entra проверяет его. Kerberos → облачный токен.

> [!question]- Аналог gMSA в Azure?
> **Managed identity**: identity ресурса без хранимых секретов, ротация на стороне платформы.

## Задание

- [ ] `dsregcmd /status` на рабочем ноутбуке — определить: domain joined, Entra joined или hybrid, есть ли PRT.
- [ ] Для своего проекта записать: где identity живёт в AD, где в Entra, какие приложения используют IWA.
