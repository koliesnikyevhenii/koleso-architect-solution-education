[[03 — Service Principal Name (SPN)|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Constrained Delegation (KCD)]]

# Урок 4 — Kerberos Double Hop Problem

> [!summary] Коротко
> Пользователь аутентифицировался на веб-сервере (**hop 1**). Веб-сервер хочет обратиться к SQL / файловой шаре / другому API **от имени пользователя** (**hop 2**) — и получает `ANONYMOUS LOGON`. Причина: у веб-сервера есть только service ticket **для себя**, а не пароль и не TGT пользователя. Предъявить дальше нечего — пока это явно не разрешено через **delegation**.

## Цель

Понять, почему impersonation ≠ delegation, узнать проблему по симптомам и выбрать правильное решение: не передавать identity вообще или настроить delegation.

## Термины

- **Hop** — один «прыжок» аутентификации между машинами.
- **Impersonation** — поток выполняется с токеном пользователя **на этой же машине** (доступ к локальным ресурсам).
- **Delegation** — сервис может аутентифицироваться **на других машинах** от имени пользователя.
- **Trusted subsystem** — сервис ходит к ресурсам под **своей** учёткой, а авторизацию пользователя делает сам.
- **Flowing identity** — передача личности пользователя по всей цепочке (end-to-end).
- **ANONYMOUS LOGON** — так SQL/шара видят запрос, у которого не оказалось credentials для сети.

## Теория

### Картина

```mermaid
sequenceDiagram
    participant U as Пользователь (CONTOSO\ivan)
    participant W as WEB01 (IIS, svc-web)
    participant S as SQL01 (MSSQLSvc)
    U->>W: Hop 1: AP-REQ, ticket для HTTP/web01 ✔
    Note over W: Есть: имя ivan, его группы, impersonation-токен.<br/>Нет: пароля ivan и его TGT.
    W->>S: Hop 2: подключение как ivan (Integrated Security)
    Note over W,S: Чтобы попросить ticket для MSSQLSvc/sql01 от имени ivan,<br/>нужен TGT ivan — а его нет
    S-->>W: Login failed for user 'NT AUTHORITY\ANONYMOUS LOGON'
```

Почему так задумано: если бы любой сервис, куда ты зашёл, мог без ограничений ходить от твоего имени куда угодно — скомпрометированный веб-сервер получил бы права всех своих пользователей. Kerberos по умолчанию **запрещает** второй hop.

> [!note] Почему «hop 1» работает
> Hop 1 — это клиент со своим TGT. Он сам просит ticket. Проблема появляется только когда **посредник** хочет сделать то же самое за клиента.

### С NTLM — ещё хуже

У NTLM вообще нет механизма delegation: сервер получил только ответ на challenge, который не переиспользовать. Если hop 1 прошёл по NTLM (тихий fallback из урока 2) — delegation в режиме «Kerberos only» **не сработает никогда**, даже если всё настроено. Поэтому первым делом убедись, что hop 1 — Kerberos.

### Где встречается

| Сценарий | Симптом |
|---|---|
| IIS/ASP.NET → SQL Server с `Integrated Security=true` и impersonation | `Login failed for user 'NT AUTHORITY\ANONYMOUS LOGON'` |
| Веб-приложение читает файлы с `\\fileserver\share` от имени пользователя | `Access denied` |
| ASP.NET API → другой Windows-auth API через `UseDefaultCredentials` | 401 на втором API |
| PowerShell Remoting: `Enter-PSSession srv1`, затем `dir \\srv2\c$` | Access denied — та же проблема |
| SSRS / Power BI Report Server → источники данных | «Учётные данные не переданы» |

### Варианты решения

| Решение | Суть | Когда |
|---|---|---|
| **1. Trusted subsystem** | Веб ходит к SQL под своей учёткой (gMSA), права пользователя проверяет приложение | **По умолчанию.** Большинство API так и работают |
| **2. Constrained Delegation (KCD / RBCD)** | Разрешить svc-web получать tickets к конкретным SPN от имени пользователя | Нужен аудит/Row-Level Security по реальному пользователю в SQL, файловые ACL |
| 3. Unconstrained delegation | svc-web получает **TGT** пользователя и может всё | Не использовать — урок 5 |
| 4. Basic auth / CredSSP | Сервер получает пароль и логинится заново | Только как исключение; пароль на сервере |
| 5. OAuth **On-Behalf-Of** | Обмен access token пользователя на token для downstream API | Облако / Entra ID — урок 7 |

> [!tip] Архитектурный совет
> Прежде чем чинить double hop, спроси: **нужно ли SQL знать конкретного пользователя?** Обычно нет — пул соединений под одной учёткой быстрее (impersonation убивает connection pooling: отдельный пул на каждого пользователя) и проще. Delegation — когда безопасность реально живёт в downstream-системе.

## Практика

### Воспроизвести проблему (ASP.NET Core на IIS/Windows)

```csharp
app.MapGet("/orders", async (HttpContext ctx) =>
{
    var user = (WindowsIdentity)ctx.User.Identity!;

    return await WindowsIdentity.RunImpersonatedAsync(user.AccessToken, async () =>
    {
        // Локально — работает (impersonation).
        // По сети к SQL — без delegation: ANONYMOUS LOGON.
        await using var conn = new SqlConnection(
            "Server=sql01.contoso.com;Database=Shop;Integrated Security=true;TrustServerCertificate=true");
        await conn.OpenAsync();

        var cmd = new SqlCommand(
            "SELECT SUSER_SNAME(), auth_scheme FROM sys.dm_exec_connections WHERE session_id = @@SPID", conn);
        await using var r = await cmd.ExecuteReaderAsync();
        await r.ReadAsync();
        return Results.Ok(new { Login = r.GetString(0), Scheme = r.GetString(1) });
    });
});
```

Ожидаемо после исправления (урок 5): `Login = CONTOSO\ivan`, `Scheme = KERBEROS`.

### Trusted subsystem (вариант 1) — что обычно правильно

```csharp
// Пул IIS под CONTOSO\gmsa-web$, БЕЗ impersonation.
// SQL видит gmsa-web$, приложение само проверяет права ivan:
app.MapGet("/orders", [Authorize(Roles = @"CONTOSO\Sales")] async (ShopDb db, HttpContext ctx) =>
    await db.Orders.Where(o => o.Owner == ctx.User.Identity!.Name).ToListAsync());
```

### Диагностика

```sql
-- SQL Server: кто подключился и как
SELECT s.login_name, c.auth_scheme
FROM sys.dm_exec_sessions s
JOIN sys.dm_exec_connections c ON s.session_id = c.session_id;
```

```powershell
# Был ли hop 1 Kerberos? — Event 4624 на WEB01, поле Authentication Package
# Есть ли у svc-web право delegation? — урок 5:
Get-ADUser svc-web -Properties TrustedForDelegation, msDS-AllowedToDelegateTo, TrustedToAuthForDelegation
```

## Грабли

> [!warning] Impersonation ≠ delegation
> `RunImpersonated` успешно отрабатывает, `WindowsIdentity.GetCurrent().Name` показывает `CONTOSO\ivan` — и всё равно SQL видит ANONYMOUS. Токен impersonation-уровня годится только для локальной машины.

> [!warning] Async и impersonation
> В .NET impersonation живёт в `ExecutionContext`; используй `RunImpersonatedAsync` (.NET 5+), а не ручные `Impersonate()`/`Undo()` вокруг `await`.

> [!warning] Тесты «на своей машине» врут
> Если веб и SQL на одном сервере — второго hop нет, всё работает. Ломается на проде, где SQL отдельно.

## Самопроверка

> [!question]- Почему веб-сервер не может просто «переслать» service ticket пользователя в SQL?
> Ticket зашифрован ключом **веб-сервиса** и выписан на SPN `HTTP/web01`. SQL его не расшифрует, и он не для него. Нужен новый ticket на `MSSQLSvc/sql01`, а для этого — TGT пользователя или явное право delegation.

> [!question]- Hop 1 прошёл по NTLM, KCD настроен. Сработает ли hop 2?
> Нет, если KCD настроен в режиме «Kerberos only». Сработает только с **protocol transition** («Use any authentication protocol»), см. урок 5.

> [!question]- Почему impersonation ломает connection pooling?
> Пул ключуется по connection string **и** identity. У каждого пользователя свой пул → сотни мелких пулов, много соединений к SQL.

> [!question]- Какое решение double hop выбрать по умолчанию?
> Trusted subsystem: сервис ходит под своей gMSA, авторизацию делает приложение. Delegation — только если downstream обязан знать конкретного пользователя.

## Задание

- [ ] Нарисовать цепочку hops своего проекта (браузер → … → БД/шара) и отметить, где identity пользователя реально нужна.
- [ ] Воспроизвести ANONYMOUS LOGON на стенде из [[09 — Практикум и итоговый тест]].
