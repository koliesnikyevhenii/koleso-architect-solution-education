[[02 — Threat Modeling и STRIDE|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — OWASP ASVS как чек-лист требований]]

# Урок 3 — OWASP Top 10 и API Security Top 10 для ASP.NET Core

> [!summary] Коротко
> OWASP Top 10 — не чек-лист, а **рейтинг классов риска** по данным реальных приложений. В редакции **2025** появились две новые категории — **Software Supply Chain Failures** и **Mishandling of Exceptional Conditions**, а SSRF влился в Broken Access Control. Для API есть отдельный **API Security Top 10 (2023)**, где первые места — про авторизацию объектов и свойств. Архитектору важно не «помнить список», а знать, **на каком слое** каждая категория закрывается системно.

## Цель

Знать OWASP Top 10:2025 и API Security Top 10:2023, понимать, какие из них решаются архитектурой (а не точечным фиксом), и обновить командный чек-лист уязвимостей с маппинга 2021 на 2025.

## Термины

- **BOLA** (Broken Object Level Authorization) — API-имя для IDOR: доступ к чужому объекту по id.
- **BOPLA** (Broken Object Property Level Authorization) — чтение/запись свойств, которые клиенту нельзя (mass assignment + excessive data exposure).
- **BFLA** (Broken Function Level Authorization) — вызов админской функции обычным пользователем.
- **Mass assignment** — биндинг тела запроса прямо в сущность, включая `IsAdmin`, `Price`.
- **SSRF** — сервер ходит по URL, который контролирует атакующий.
- **Fail open** — при ошибке система пропускает, а не запрещает.

## Теория

### OWASP Top 10:2025 и где закрывать

| # | Категория 2025 | Было в 2021 | Где закрывается системно (.NET) |
|---|---|---|---|
| A01 | Broken Access Control (+ SSRF) | A01 + A10 | Policy-based authorization, resource-based checks, deny-by-default, egress allowlist для исходящих вызовов |
| A02 | Security Misconfiguration | A05 | Infrastructure as code, baseline headers, отключённые dev-фичи, policy-as-code в облаке |
| A03 | Software Supply Chain Failures | расширение A06 | Lock files, NuGetAudit, SBOM, подписи, защищённый CI (урок 8) |
| A04 | Cryptographic Failures | A02 | TLS везде, Data Protection API, KMS/Key Vault, никаких самописных алгоритмов (урок 9) |
| A05 | Injection | A03 | EF Core/параметры, Razor-encoding, CSP; для LLM — prompt injection как отдельный класс |
| A06 | Insecure Design | A04 | Threat modeling (урок 2), бизнес-лимиты, abuse cases |
| A07 | Authentication Failures | A07 | Делегировать identity провайдеру (OIDC), MFA, rate limiting логина (урок 5) |
| A08 | Software or Data Integrity Failures | A08 | Подписанные артефакты, безопасная десериализация, проверка webhooks |
| A09 | Security Logging & Alerting Failures | A09 (Monitoring → Alerting) | Структурированный audit log + **алерты**, а не просто логи |
| A10 | Mishandling of Exceptional Conditions | новая | Fail closed, единый exception handler, таймауты, отсутствие утечек в ошибках |

Две новинки важны именно архитектору. **A03** — признание, что большинство кода в проекте чужое (NuGet, npm, Docker-образы, Umbraco-пакеты, GitHub Actions). **A10** — про то, что система при исключении, таймауте или переполнении должна **отказывать безопасно**: не пропускать запрос, если упал сервис авторизации; не отдавать стек; не оставлять полуобработанную транзакцию.

### OWASP API Security Top 10:2023

| # | Риск | Пример в Portal API | Системное решение |
|---|---|---|---|
| API1 | BOLA | `GET /orders/{id}` чужого заказа | Resource-based authorization в одном месте (handler/фильтр), тесты на каждый эндпоинт |
| API2 | Broken Authentication | Принимаем токен другого audience | Строгая валидация `iss/aud/exp/alg`, только через стандартный JwtBearer |
| API3 | BOPLA | `PATCH /profile` с `{"role":"admin"}`; ответ отдаёт `PasswordHash` | Отдельные request/response DTO, никогда не биндить entity |
| API4 | Unrestricted Resource Consumption | `?pageSize=100000`, большой upload, бесконечные токены LLM | Лимиты страниц/тела/времени, rate limiting, квоты токенов |
| API5 | BFLA | `DELETE /admin/users/5` с токеном члена | Политики на группы маршрутов, scope/roles |
| API6 | Unrestricted Access to Sensitive Business Flows | Скрипт скупает все слоты записи | Бизнес-лимиты, анти-автоматизация, device fingerprint |
| API7 | SSRF | «Импорт аватара по URL» → `169.254.169.254` | Egress allowlist, запрет приватных диапазонов, отдельный fetcher без доступа к IMDS |
| API8 | Security Misconfiguration | Swagger и CORS `*` в проде | Окружение-специфичная конфигурация, IaC |
| API9 | Improper Inventory Management | Забытый `/api/v1` без авторизации | Каталог API, версионирование, удаление старых версий, API gateway |
| API10 | Unsafe Consumption of APIs | Доверяем ответу партнёра/LLM без валидации | Валидировать ответы внешних систем как пользовательский ввод |

API10 особенно актуален для AI: ответ LLM — это ответ внешнего API, и строить из него SQL, HTML или вызов tool без валидации — та же ошибка.

```mermaid
flowchart TB
    R[Запрос] --> AN[AuthN<br/>JwtBearer/cookie<br/>API2]
    AN --> FL[Function-level<br/>policy на группу маршрутов<br/>API5]
    FL --> VAL[Валидация и лимиты<br/>DTO, размеры<br/>API3, API4]
    VAL --> OB[Object-level<br/>владелец/тенант<br/>API1]
    OB --> BL[Бизнес-логика]
    BL --> OUT[Response DTO<br/>без лишних полей<br/>API3]
    BL --> EG[Исходящие вызовы<br/>allowlist<br/>API7, API10]
```

## Практика

Resource-based authorization (BOLA) — проверка в одном месте, а не `if` в каждом эндпоинте:

```csharp
public sealed record OrderOwnerRequirement : IAuthorizationRequirement;

public sealed class OrderOwnerHandler : AuthorizationHandler<OrderOwnerRequirement, Order>
{
    protected override Task HandleRequirementAsync(
        AuthorizationHandlerContext ctx, OrderOwnerRequirement req, Order order)
    {
        var sub = ctx.User.FindFirstValue("sub");
        if (sub is not null && order.OwnerSub == sub) ctx.Succeed(req);
        return Task.CompletedTask; // не Succeed → 403
    }
}

app.MapGet("/orders/{id:guid}", async (Guid id, ClaimsPrincipal user,
    PortalDb db, IAuthorizationService authz) =>
{
    var order = await db.Orders.AsNoTracking().FirstOrDefaultAsync(o => o.Id == id);
    if (order is null) return Results.NotFound();
    var result = await authz.AuthorizeAsync(user, order, new OrderOwnerRequirement());
    return result.Succeeded ? Results.Ok(OrderDto.From(order)) : Results.NotFound(); // 404, не 403: не подтверждаем существование
}).RequireAuthorization("orders:read");
```

BOPLA — отдельные DTO и лимиты (API3/API4):

```csharp
public sealed record UpdateProfileRequest(
    [property: MaxLength(100)] string DisplayName,
    [property: Phone] string? Phone);           // нет Role, нет Email-confirmed, нет Id

builder.WebHost.ConfigureKestrel(k => k.Limits.MaxRequestBodySize = 1 * 1024 * 1024);
```

SSRF (A01/API7) — исходящий `HttpClient` с проверкой адреса после DNS-резолва:

```csharp
builder.Services.AddHttpClient("fetcher").ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
{
    ConnectCallback = async (ctx, ct) =>
    {
        var addrs = await Dns.GetHostAddressesAsync(ctx.DnsEndPoint.Host, ct);
        var ip = addrs.First();
        if (IPAddress.IsLoopback(ip) || IsPrivateOrLinkLocal(ip))   // 10/8, 172.16/12, 192.168/16, 169.254/16, fc00::/7
            throw new HttpRequestException("Blocked destination");
        var s = new Socket(ip.AddressFamily, SocketType.Stream, ProtocolType.Tcp);
        await s.ConnectAsync(new IPEndPoint(ip, ctx.DnsEndPoint.Port), ct);
        return new NetworkStream(s, ownsSocket: true);
    },
    AllowAutoRedirect = false   // редирект может увести на внутренний адрес
});
```

Проверка в `ConnectCallback`, а не по строке URL, закрывает DNS rebinding: проверяется именно тот IP, к которому подключаемся.

## Грабли

> [!warning] Маппинг в Vulnerabilities устарел
> Если в командном чек-листе уязвимостей таблица маппинга OWASP Top 10 — по редакции 2021, она устарела. Номера сдвинулись (Injection теперь A05, Misconfiguration — A02). Обнови маппинг, иначе отчёты пентестеров и ваш чек-лист будут говорить на разных языках.

> [!warning] 403 vs 404 на чужом объекте
> 403 подтверждает, что объект существует (enumeration). Для чужих ресурсов чаще отдают 404.

> [!warning] GUID — не авторизация
> GUID вместо инкрементного id снижает угадываемость, но id утекают в логах, URL, письмах. Проверка владения обязательна всегда.

> [!warning] Swagger в проде
> Открытый Swagger UI — подарок для API9 и разведки. Включай только в Development или закрывай авторизацией.

## 💡 Архитектор-угол

Большинство категорий Top 10 закрываются **платформенными решениями один раз**, а не дисциплиной каждого разработчика: общий шаблон API-проекта агентства с authorization handlers, DTO-конвенцией, лимитами Kestrel, exception handler, egress-клиентом и security headers. Это и есть вклад архитектора: сделать безопасный путь самым лёгким («paved road»). Точечные пункты остаются в командном чек-листе уязвимостей для ревью.

## Самопроверка

> [!question]- Какие две новые категории в OWASP Top 10:2025 и куда делся SSRF?
> A03 Software Supply Chain Failures и A10 Mishandling of Exceptional Conditions. SSRF вошёл в A01 Broken Access Control.

> [!question]- Чем BOLA отличается от BFLA?
> BOLA — доступ к чужому **объекту** через разрешённую функцию (`GET /orders/чужой`). BFLA — вызов **функции**, которая роли не положена (`DELETE /admin/...`).

> [!question]- Как одним приёмом закрыть mass assignment и excessive data exposure?
> Отдельные request и response DTO с явным набором полей; никогда не биндить и не сериализовать EF-сущность напрямую.

> [!question]- Почему проверка SSRF по строке URL недостаточна?
> DNS может вернуть внутренний IP (rebinding), а редирект — увести на другой адрес. Проверять нужно фактический IP подключения и отключать auto-redirect.

> [!question]- Как API10 относится к AI-чату?
> Ответ LLM — потребляемый внешний ответ. Его нельзя без валидации рендерить как HTML, подставлять в запросы или превращать в вызов tool.

## Задание

- [ ] Сделай в лабе `docs/security/owasp-mapping.md`: для каждой категории Top 10:2025 и API Top 10 — где и чем закрыто в Agency Portal или «gap».
- [ ] Реализуй `OrderOwnerHandler` и интеграционный тест: пользователь B получает 404 на заказ пользователя A.
- [ ] Добавь egress-клиент с SSRF-защитой и тест на `http://169.254.169.254/`.
- [ ] Подготовь (не применяй без команды) обновлённую таблицу маппинга 2025 для своего чек-листа уязвимостей.
