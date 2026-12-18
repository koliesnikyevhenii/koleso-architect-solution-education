[[04 — Kerberos Double Hop Problem|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Active Directory vs Microsoft Entra ID]]

# Урок 5 — Constrained Delegation (KCD)

> [!summary] Коротко
> **Kerberos Constrained Delegation (KCD)** разрешает сервису A получать у KDC tickets **от имени пользователя**, но **только к заранее перечисленным SPN** сервиса B. Механика — расширения **S4U2Proxy** (и опционально **S4U2Self** для protocol transition). Современный вариант — **Resource-Based KCD (RBCD)**: разрешение настраивает не A, а владелец B.

## Цель

Знать три вида delegation, уметь настроить KCD и RBCD для цепочки IIS → SQL и понимать риски каждого режима.

## Термины

- **Unconstrained delegation** — флаг `TrustedForDelegation`: сервис получает **TGT** пользователя.
- **Constrained delegation (classic KCD)** — атрибут `msDS-AllowedToDelegateTo` на **фронт-сервисе** (список SPN).
- **Resource-Based Constrained Delegation (RBCD)** — атрибут `msDS-AllowedToActOnBehalfOfOtherIdentity` на **бэкенд-ресурсе** (кому он доверяет).
- **S4U2Proxy** (Service-for-User-to-Proxy) — «дай мне ticket к SPN X для пользователя U, вот его ticket ко мне в доказательство».
- **S4U2Self** (Service-for-User-to-Self) — «дай мне ticket к **себе** для пользователя U», без участия пользователя.
- **Protocol transition** — `TrustedToAuthForDelegation`: пользователь вошёл не по Kerberos (forms, OIDC, сертификат, NTLM), а сервис всё равно делает delegation.
- **Forwardable flag** — флаг ticket, необходимый для classic KCD.
- **Protected Users / «Account is sensitive and cannot be delegated»** — запрет delegation для конкретной учётки.

## Теория

### Три поколения delegation

| | Unconstrained | Classic KCD | RBCD |
|---|---|---|---|
| Появилось | Windows 2000 | Windows Server 2003 | Windows Server 2012 |
| Где настраивается | Фронт (`TrustedForDelegation`) | Фронт (`msDS-AllowedToDelegateTo`) | **Бэкенд** (`msDS-AllowedToActOnBehalfOfOtherIdentity`) |
| Куда может ходить фронт | **Куда угодно** | Только в перечисленные SPN | Только в ресурсы, которые разрешили |
| Кто может настроить | Domain Admin | Domain Admin (`SeEnableDelegationPrivilege`) | Владелец объекта бэкенда |
| Между доменами/лесами | — | Только в одном домене | Да (при trust) |
| Безопасность | ❌ Опасно | ✅ | ✅ Рекомендуется |

### Почему unconstrained — плохо

Фронт-сервис получает **TGT** пользователя и хранит его в памяти. Если сервер скомпрометирован, атакующий извлекает TGT всех, кто заходил, включая админов, — и ходит **куда угодно**. Плюс атаки «coerce authentication» заставляют DC аутентифицироваться на такой сервер → TGT контроллера домена. **Unconstrained delegation есть по умолчанию только у DC — и больше нигде не должно быть.**

### Classic KCD: S4U2Proxy

```mermaid
sequenceDiagram
    participant U as ivan
    participant W as svc-web (HTTP/web01)
    participant K as KDC
    participant S as svc-sql (MSSQLSvc/sql01)
    U->>W: AP-REQ: forwardable ticket к HTTP/web01
    W->>K: TGS-REQ S4U2Proxy: ticket ivan→web01 + хочу MSSQLSvc/sql01
    K->>K: MSSQLSvc/sql01 есть в msDS-AllowedToDelegateTo у svc-web?
    K-->>W: Ticket ivan → MSSQLSvc/sql01
    W->>S: AP-REQ от имени ivan
    S-->>W: OK, SUSER_SNAME() = CONTOSO\ivan
```

Пароля и TGT ivan у веб-сервера по-прежнему нет. KDC выдаёт ticket **только** в разрешённые SPN.

### Protocol transition: S4U2Self + S4U2Proxy

Пользователь вошёл через **OIDC / форму / сертификат** — Kerberos ticket к фронту не существует. С флагом «Use any authentication protocol» фронт сначала делает **S4U2Self** (ticket ivan → себе, без участия ivan), затем S4U2Proxy.

> [!warning] Protocol transition — сильное право
> Сервис может представиться **любым** пользователем домена (кроме защищённых) перед разрешёнными SPN, даже если тот никогда не заходил. Давать только когда без этого нельзя и только на минимальный список SPN.

> [!example] Где это используется в реальной жизни
> **Microsoft Entra application proxy / Entra Private Access**: пользователь входит в облаке через OIDC/MFA, коннектор on-prem делает S4U2Self + S4U2Proxy и открывает legacy IWA-приложение. Мост между уроками 6–7 и этим.

### RBCD: разрешение со стороны ресурса

Вместо «web может ходить в SQL» → «SQL доверяет web». Логика как у ACL: ресурс сам решает, кто может к нему прийти от чужого имени. Это удобно в организациях, где фронт и бэкенд принадлежат разным командам, и работает между доменами.

## Практика

### Чек-лист перед настройкой

- [ ] Hop 1 — **Kerberos** (урок 2): `AuthenticationType == "Kerberos"`.
- [ ] SPN фронта и бэкенда корректны, без дублей (урок 3).
- [ ] Знаешь учётки: фронт работает под `gmsa-web$`, SQL — под `gmsa-sql$`.
- [ ] Пользователь **не** в Protected Users и без флага «sensitive and cannot be delegated».

### Classic KCD (PowerShell)

```powershell
# Kerberos only (пользователь пришёл с Kerberos ticket)
Set-ADServiceAccount gmsa-web -Add @{ 'msDS-AllowedToDelegateTo' = @(
    'MSSQLSvc/sql01.contoso.com:1433',
    'MSSQLSvc/sql01.contoso.com') }

# + protocol transition (пользователь пришёл с OIDC/forms) — только если нужно
Set-ADAccountControl -Identity 'gmsa-web$' -TrustedToAuthForDelegation $true

# проверка
Get-ADServiceAccount gmsa-web -Properties msDS-AllowedToDelegateTo, TrustedToAuthForDelegation
```

В GUI (ADUC, для user/computer): вкладка **Delegation** → «Trust this user for delegation to specified services only» → «Use Kerberos only» / «Use any authentication protocol» → Add → выбрать SPN бэкенда.

### RBCD (PowerShell)

```powershell
# Настраивается на учётке, которой принадлежит SPN бэкенда
$front = Get-ADServiceAccount gmsa-web
Set-ADServiceAccount gmsa-sql -PrincipalsAllowedToDelegateToAccount $front
# если SQL под computer account:
# Set-ADComputer SQL01 -PrincipalsAllowedToDelegateToAccount $front

Get-ADServiceAccount gmsa-sql -Properties PrincipalsAllowedToDelegateToAccount
```

### Код ASP.NET Core — тот же, что в уроке 4

```csharp
var user = (WindowsIdentity)ctx.User.Identity!;
await WindowsIdentity.RunImpersonatedAsync(user.AccessToken, async () =>
{
    await using var conn = new SqlConnection(cs);   // Integrated Security=true
    await conn.OpenAsync();                          // теперь CONTOSO\ivan, KERBEROS
});
```

Delegation — это **настройка AD**, а не код. Код только делает impersonation.

### Проверка

```powershell
klist purge     # на веб-сервере для учётки пула: перезапуск пула / iisreset
```
```sql
SELECT SUSER_SNAME() AS who, auth_scheme
FROM sys.dm_exec_connections WHERE session_id = @@SPID;   -- CONTOSO\ivan | KERBEROS
```

## Грабли

> [!warning] Hop 1 по NTLM
> Самая частая причина «KCD настроен, но не работает». Classic KCD в режиме «Kerberos only» требует forwardable Kerberos ticket. Проверь SPN фронта и зону браузера.

> [!warning] Опечатка в SPN бэкенда
> `msDS-AllowedToDelegateTo` должен совпадать с SPN, который **реально запрашивает** клиент (SqlClient строит `MSSQLSvc/fqdn:port`). Добавь оба варианта: с портом и без.

> [!warning] Кэш tickets
> После изменения delegation на фронте старые tickets ещё живут. Перезапусти пул IIS / службу или подожди.

> [!warning] Админы и delegation
> Включи привилегированные учётки в **Protected Users** — их нельзя делегировать. Это правильно и защищает от злоупотребления KCD.

> [!tip] .NET/облачная аналогия
> KCD = **OAuth On-Behalf-Of**: middle-tier обменивает «токен пользователя ко мне» на «токен пользователя к downstream API», а IdP проверяет, что такой обмен разрешён. Список SPN в `msDS-AllowedToDelegateTo` ≈ API permissions в app registration.

## Самопроверка

> [!question]- Чем classic KCD отличается от RBCD с точки зрения «кто решает»?
> Classic: админ домена на **фронте** пишет, куда фронт может ходить. RBCD: **бэкенд** пишет, кому разрешено приходить к нему от чужого имени.

> [!question]- Что делает S4U2Self и зачем он нужен?
> Получает ticket пользователя «к самому себе» без участия пользователя. Нужен для protocol transition — когда пользователь аутентифицировался не через Kerberos, а потом нужен S4U2Proxy.

> [!question]- Почему unconstrained delegation опасна?
> Сервер получает TGT пользователей и может ходить от их имени куда угодно. Компрометация такого сервера = компрометация всех, кто на него заходил (включая админов/DC при coerce-атаках).

> [!question]- KCD настроен, но SQL видит ANONYMOUS. Три первых проверки?
> 1) hop 1 — Kerberos, а не NTLM; 2) SPN бэкенда в списке совпадает с тем, что запрашивает SqlClient (с портом); 3) пользователь не в Protected Users / не «sensitive»; плюс сброс кэша tickets.

## Задание

- [ ] На стенде настроить classic KCD web → SQL, получить `KERBEROS` + имя пользователя в SQL.
- [ ] Удалить classic KCD, настроить то же через RBCD.
- [ ] `Get-ADComputer -Filter {TrustedForDelegation -eq $true}` и `Get-ADUser -Filter {TrustedForDelegation -eq $true}` (в доступном домене) — найти unconstrained delegation вне DC.
