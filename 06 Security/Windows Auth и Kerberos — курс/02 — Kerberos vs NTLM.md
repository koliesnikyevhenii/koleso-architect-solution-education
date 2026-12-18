[[01 — Windows Integrated Authentication|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Service Principal Name (SPN)]]

# Урок 2 — Kerberos vs NTLM

> [!summary] Коротко
> **NTLM** — старый challenge-response протокол: сервер проверяет ответ клиента, спрашивая DC. **Kerberos** — протокол с доверенной третьей стороной (**KDC**), которая выдаёт **tickets**; сервер проверяет ticket сам. Kerberos быстрее, безопаснее, умеет **mutual authentication** и **delegation**. NTLM — fallback, который Microsoft объявила deprecated.

## Цель

Понимать оба протокола на уровне сообщений, уметь определить, какой из них реально сработал, и знать, почему NTLM — это технический долг.

## Термины

- **NT hash** — MD4 от пароля. Для NTLM это фактически и есть «пароль».
- **Challenge / Response** — сервер шлёт случайное число, клиент шифрует его своим ключом.
- **Pass-through authentication** — сервер пересылает ответ клиента на DC через **Netlogon**.
- **KDC** = **AS** (Authentication Service) + **TGS** (Ticket-Granting Service), живёт на каждом DC.
- **krbtgt** — служебная учётка, ключом которой зашифрованы все TGT в домене.
- **TGT**, **Service Ticket**, **Session Key**, **Authenticator**.
- **Pre-authentication** — клиент доказывает знание пароля зашифрованным timestamp уже в первом запросе.
- **PAC** (Privilege Attribute Certificate) — SID пользователя и групп внутри ticket.
- **Mutual authentication** — клиент тоже убеждается, что говорит с настоящим сервером.

## Теория

### NTLM: три сообщения

```mermaid
sequenceDiagram
    participant C as Клиент
    participant S as Сервер
    participant DC as Domain Controller
    C->>S: Type 1 NEGOTIATE
    S-->>C: Type 2 CHALLENGE (nonce)
    C->>S: Type 3 AUTHENTICATE (ответ = f(NT hash, nonce))
    S->>DC: Netlogon: проверь ответ
    DC-->>S: OK + SID и группы
```

Особенности:
- Сервер **каждый раз** обращается к DC (для доменных учёток) → нагрузка и латентность.
- Сервер не доказывает свою подлинность → нет mutual auth → **NTLM relay**-атаки.
- Знание NT hash = знание пароля → **pass-the-hash**.
- Сервер не получает ничего, что можно предъявить дальше → **delegation невозможна** (ключ к уроку 4).
- Плюс: работает без DNS, по IP, в workgroup, с локальными учётками.

### Kerberos: три обмена

```mermaid
sequenceDiagram
    participant C as Клиент
    participant AS as KDC - AS
    participant TGS as KDC - TGS
    participant S as Сервис (SPN)
    Note over C,AS: 1. При входе в Windows
    C->>AS: AS-REQ (user + timestamp, зашифрованный ключом из пароля)
    AS-->>C: AS-REP: TGT (зашифрован ключом krbtgt) + session key
    Note over C,TGS: 2. При обращении к сервису
    C->>TGS: TGS-REQ: TGT + authenticator + SPN HTTP/web01
    TGS-->>C: TGS-REP: service ticket (зашифрован ключом сервиса) + новый session key
    Note over C,S: 3. Собственно аутентификация
    C->>S: AP-REQ: service ticket + authenticator
    S-->>C: AP-REP (mutual auth, опционально)
```

Ключевые идеи:
- **Пароль по сети не ходит**, даже в виде хеша-ответа — только зашифрованные timestamp.
- Клиент **не может прочитать** service ticket — он зашифрован ключом сервиса. Клиент лишь «носит» его.
- Сервис расшифровывает ticket своим ключом, видит имя пользователя и **PAC** (группы) — **DC не нужен**.
- **Authenticator** содержит timestamp → ticket нельзя просто переиграть, отсюда требование синхронизации часов (**clock skew ≤ 5 минут** по умолчанию).
- TGT живёт ~10 часов (renew до 7 дней) — это и есть SSO.

### Negotiate: кто выбирает

`Negotiate` пытается Kerberos. **Fallback на NTLM** происходит молча, если:
- нет SPN или он дублирован (урок 3);
- обращение по IP или по имени, не совпадающему с SPN;
- клиент не видит DC (VPN, DMZ, внешний пользователь);
- клиент или сервер не в домене / нет trust между лесами;
- часы разъехались больше чем на 5 минут;
- порт **88** (TCP/UDP) закрыт файрволом.

### Как понять, что сработало

| Где смотреть | Kerberos | NTLM |
|---|---|---|
| `Authorization` header | `Negotiate YII…` (ASN.1 SPNEGO) | `Negotiate TlRMTVNTUA…` или `NTLM TlRM…` (base64 от `NTLMSSP`) |
| `klist` на клиенте | Есть ticket для `HTTP/web01…` | Ticket нет |
| Security log сервера, Event **4624** | `Authentication Package: Kerberos` | `NTLM`, плюс `Package Name: NTLM V2` |
| ASP.NET Core | `User.Identity.AuthenticationType == "Kerberos"` | `"NTLM"` |
| SQL Server | `sys.dm_exec_connections.auth_scheme = KERBEROS` | `NTLM` |

### Сравнение

| | NTLM | Kerberos |
|---|---|---|
| Модель | Challenge-response | Trusted third party (KDC), tickets |
| Проверка на сервере | Через DC (Netlogon) каждый раз | Локально, ключом сервиса |
| Mutual authentication | Нет | Да |
| Delegation | Нет | Да (unconstrained / constrained / RBCD) |
| Нужен DNS-имя и SPN | Нет | Да |
| Нужна связь клиента с DC | Нет (сервер ходит) | Да (порт 88) |
| Синхронизация часов | Не критична | Критична (±5 мин) |
| Работа по IP / в workgroup | Да | По умолчанию нет |
| Криптография | MD4/HMAC-MD5 (NTLMv2) | AES256/AES128 (RC4 выводится) |
| Типичные атаки | Relay, pass-the-hash, brute force | Kerberoasting, golden/silver ticket, AS-REP roasting |
| Статус | **Deprecated** (Microsoft, 2024) | Основной протокол AD |

> [!info] Статус NTLM
> Microsoft объявила все версии NTLM deprecated; NTLMv1 удалён начиная с Windows 11 24H2 и Windows Server 2025. Развиваются **IAKerb** и **local KDC**, чтобы закрыть сценарии, где сегодня нужен fallback. RC4 в Kerberos тоже выводится из употребления в пользу AES. Перед тем как опираться на точные сроки — проверь актуальные анонсы на learn.microsoft.com.

## Практика (PowerShell)

```powershell
klist                       # все tickets текущей logon session
klist tgt                   # детали TGT
klist get HTTP/web01.contoso.com   # явно запросить service ticket — проверка SPN
klist purge                 # сбросить tickets (после правки SPN/групп)
w32tm /query /status        # проверить синхронизацию времени

# какие аутентификации приходили на сервер
Get-WinEvent -FilterHashtable @{LogName='Security'; Id=4624} -MaxEvents 20 |
  ForEach-Object { '{0}  {1}' -f $_.Properties[5].Value, $_.Properties[10].Value }   # TargetUserName, AuthenticationPackageName
```

> [!tip] Аудит NTLM
> GPO `Network security: Restrict NTLM: Audit NTLM authentication in this domain` + лог `Microsoft-Windows-NTLM/Operational` — показывает, кто ещё живёт на NTLM, прежде чем его запрещать.

## Грабли

> [!warning] «Kerberos работает» ≠ «Kerberos используется»
> Negotiate молча откатывается на NTLM. Сайт «работает», а через полгода ломается delegation (урок 4). Всегда проверяй `AuthenticationType`.

> [!warning] Изменил группы пользователя — доступа нет
> Группы лежат в PAC внутри ticket. Пока ticket не истёк — сервис видит старые группы. `klist purge` или перелогин.

> [!warning] Часы
> Виртуалка после восстановления из snapshot → clock skew → `KRB_AP_ERR_SKEW`. Синхронизируй время с DC (PDC emulator).

## Самопроверка

> [!question]- Почему при NTLM сервер обязан ходить на DC, а при Kerberos — нет?
> В NTLM только DC знает NT hash пользователя и может проверить ответ на challenge. В Kerberos service ticket зашифрован ключом самого сервиса, и всё нужное (имя, PAC) уже внутри — DC «поручился» заранее.

> [!question]- Что содержит PAC и чему это аналогично в .NET?
> SID пользователя и групп (плюс доп. атрибуты). Аналог — **claims** в `ClaimsPrincipal`; в ASP.NET Core они видны как `ClaimTypes.GroupSid`.

> [!question]- Почему Kerberos чувствителен ко времени?
> Authenticator содержит timestamp, и сервер отбрасывает «слишком старые» — это защита от replay. По умолчанию допускается расхождение 5 минут.

> [!question]- Назови три причины тихого fallback на NTLM.
> Нет/дубль SPN; обращение по IP или CNAME, не совпадающему с SPN; клиент не видит DC (порт 88). Также — нет trust, clock skew.

## Задание

- [ ] Выполнить `klist` до и после открытия intranet-сайта, найти новый ticket.
- [ ] Открыть тот же сайт по IP и убедиться, что `AuthenticationType` стал `NTLM`.
- [ ] Записать в заметку: какие сервисы в текущем проекте/компании, вероятно, работают на NTLM.
