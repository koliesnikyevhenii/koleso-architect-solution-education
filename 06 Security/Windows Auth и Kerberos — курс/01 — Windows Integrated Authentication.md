[[00 — Оглавление|← К оглавлению]] · Следующий: [[02 — Kerberos vs NTLM]]

# Урок 1 — Windows Integrated Authentication

> [!summary] Коротко
> **Windows Integrated Authentication (IWA)** — это не протокол, а зонтичное название: веб-сервер просит клиента доказать личность через уже выполненный вход в Windows. Под капотом — HTTP-схема **Negotiate** (SPNEGO), которая выбирает **Kerberos**, а если не получилось — **NTLM**.

## Цель

Понять, что происходит, когда пользователь открывает `http://intranet` и сразу оказывается залогинен, и уметь включить это в IIS и ASP.NET Core.

## Термины

- **IWA / Windows Authentication** — общий термин Microsoft для входа по Windows-учётке.
- **SSO** (Single Sign-On) — один вход в Windows → доступ ко многим сервисам.
- **SPNEGO** (Simple and Protected GSS-API Negotiation, RFC 4178) — механизм выбора протокола.
- **Negotiate** — HTTP-схема аутентификации поверх SPNEGO (RFC 4559).
- **SSPI** (Security Support Provider Interface) — Windows API, через который приложения вызывают Kerberos/NTLM. Аналог в Linux — **GSSAPI**.
- **Challenge / 401** — сервер отвечает `401 Unauthorized` + заголовок `WWW-Authenticate`.
- **Intranet Zone** — зона браузера, в которой он соглашается автоматически отдавать Windows-креды.

## Теория

### Идея

Пользователь уже ввёл пароль (или PIN Windows Hello) при входе в Windows. ОС держит в памяти (процесс **LSASS**) его ключи и Kerberos tickets. Браузер не знает пароля — он просит ОС через SSPI: «дай мне токен для сервера X». ОС возвращает непрозрачный blob, браузер кладёт его в заголовок.

### HTTP-рукопожатие (Negotiate → Kerberos)

```mermaid
sequenceDiagram
    participant B as Браузер
    participant OS as Windows (LSASS, SSPI)
    participant KDC as Domain Controller (KDC)
    participant W as IIS / ASP.NET Core
    B->>W: GET /
    W-->>B: 401, WWW-Authenticate: Negotiate
    B->>OS: InitializeSecurityContext для HTTP/web01.contoso.com
    OS->>KDC: TGS-REQ (нужен service ticket)
    KDC-->>OS: TGS-REP (ticket для HTTP/web01)
    OS-->>B: SPNEGO token
    B->>W: GET /, Authorization: Negotiate YII...
    W->>W: AcceptSecurityContext - расшифровка ticket своим ключом
    W-->>B: 200 OK (+ WWW-Authenticate: Negotiate для mutual auth)
```

Обрати внимание: **веб-сервер не ходит к DC** при Kerberos — он сам расшифровывает ticket своим ключом. При NTLM — ходит (см. [[02 — Kerberos vs NTLM]]).

### Когда браузер отдаёт креды автоматически

| Клиент | Условие |
|---|---|
| Edge / Chrome на Windows | Сайт в зоне **Local intranet** (Internet Options) — dotless-имя `http://intranet` или явный список через GPO. Chrome также слушает политику `AuthServerAllowlist` |
| Firefox | `network.negotiate-auth.trusted-uris` |
| `HttpClient` в .NET | `UseDefaultCredentials = true` |
| `curl` | `curl --negotiate -u : https://web01.contoso.com` |

Если сайт не в доверенной зоне — браузер покажет **окно логина** (это не баг сервера, а политика клиента).

### Connection-based auth

NTLM (и в IIS по умолчанию Negotiate) аутентифицирует **TCP-соединение**, а не отдельный запрос. Последствия:
- прокси/балансировщик, мультиплексирующий соединения, ломает NTLM;
- **HTTP/2 не поддерживает Windows Auth** — IIS и Kestrel откатывают такие запросы на HTTP/1.1.

## Практика

### IIS

```xml
<!-- web.config / applicationHost.config -->
<system.webServer>
  <security>
    <authentication>
      <anonymousAuthentication enabled="false" />
      <windowsAuthentication enabled="true" useKernelMode="true" useAppPoolCredentials="true">
        <providers>
          <clear />
          <add value="Negotiate" />
          <add value="NTLM" />
        </providers>
      </windowsAuthentication>
    </authentication>
  </security>
</system.webServer>
```

- Порядок providers важен: `Negotiate` первым, иначе Kerberos не будет использоваться.
- `useAppPoolCredentials="true"` — расшифровывать ticket ключом **identity пула**, а не computer account. Нужен, когда SPN висит на доменной service account (урок 3).

### ASP.NET Core

```csharp
// dotnet add package Microsoft.AspNetCore.Authentication.Negotiate
builder.Services
    .AddAuthentication(NegotiateDefaults.AuthenticationScheme)
    .AddNegotiate();

builder.Services.AddAuthorization(o =>
    o.FallbackPolicy = o.DefaultPolicy); // всё закрыто по умолчанию

app.UseAuthentication();
app.UseAuthorization();

app.MapGet("/whoami", (HttpContext ctx) => new
{
    Name = ctx.User.Identity?.Name,                         // CONTOSO\ivan
    Type = ctx.User.Identity?.AuthenticationType,           // Kerberos / NTLM
    Groups = ctx.User.FindAll(ClaimTypes.GroupSid).Count()  // SID групп из PAC
});
```

- **IIS in-process**: аутентификацию делает IIS, в коде достаточно `AddAuthentication(IISDefaults.AuthenticationScheme)`; `AddNegotiate()` тоже работает — он определит хостинг.
- **Kestrel на Windows**: всё делает Negotiate handler через SSPI.
- **Kestrel на Linux**: нужен **keytab** и пакет `krb5`; NTLM на Linux практически не работает — только Kerberos.

### Клиент на .NET

```csharp
var handler = new HttpClientHandler { UseDefaultCredentials = true };
using var http = new HttpClient(handler);
var me = await http.GetStringAsync("https://web01.contoso.com/whoami");
```

## Грабли

> [!warning] Окно логина в браузере
> Почти всегда: сайт не в Intranet zone, имя содержит точку и не добавлено в список, или Kerberos упал и NTLM не разрешён. Сначала проверь зону, потом — SPN.

> [!warning] Обращение по IP
> `http://10.0.0.5` → Kerberos по умолчанию **не используется** (SPN строится из имени хоста) → тихий откат на NTLM.

> [!warning] Reverse proxy / балансировщик
> L7-прокси, который пересобирает соединения, ломает NTLM. Kerberos переживает прокси лучше (каждый запрос несёт ticket), но SPN должен соответствовать **публичному имени**, а все ноды — расшифровывать ticket одним ключом (одна service account).

> [!tip] .NET-аналогия
> `Negotiate` — это как `AddAuthentication()` с двумя зарегистрированными схемами и автоматическим fallback: Kerberos — «JWT», NTLM — «legacy cookie».

## Самопроверка

> [!question]- Почему IWA — «не протокол»?
> Это общее название механизма. Реальные протоколы — Kerberos и NTLM, выбор между ними делает SPNEGO через HTTP-схему `Negotiate`.

> [!question]- Сервер ответил 401 — это ошибка?
> Нет. Первый `401 + WWW-Authenticate: Negotiate` — нормальный шаг рукопожатия. Ошибка — если после отправки `Authorization` снова приходит 401.

> [!question]- Почему Windows Auth не работает через HTTP/2?
> Аутентификация привязана к соединению, а HTTP/2 мультиплексирует много запросов в одно соединение. Сервер откатывает на HTTP/1.1.

> [!question]- Ходит ли веб-сервер к DC при Kerberos-аутентификации?
> Нет. Ticket зашифрован ключом сервиса, сервер расшифровывает его сам. К DC ходит только клиент (за ticket).

## Задание

- [ ] Сделать минимальный ASP.NET Core API с `AddNegotiate()` и `/whoami`, запустить на доменной машине (или на стенде из [[09 — Практикум и итоговый тест]]).
- [ ] Открыть в DevTools → Network и найти пару `WWW-Authenticate` / `Authorization`.
- [ ] Посмотреть, с чего начинается токен: `YII…` или `TlRMTVNTUA…` — ответ будет в уроке 2.
