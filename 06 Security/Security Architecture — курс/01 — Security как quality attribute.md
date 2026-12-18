[[00 — Оглавление|← Оглавление]] · [[00 — Оглавление|Оглавление]] · Следующий: [[02 — Threat Modeling и STRIDE]]

# Урок 1 — Security как quality attribute

> [!summary] Коротко
> Для архитектора безопасность — не «фича» и не отдел, а **quality attribute**, как производительность или доступность: у неё есть измеримые сценарии, цена и компромиссы с другими атрибутами. Задача — не «сделать безопасно», а **снизить риск до приемлемого уровня за разумные деньги** и записать это решение. Инструменты урока: CIA/AAA, модель риска, принципы secure by design и security-сценарии в формате quality attribute scenario.

## Цель

Научиться формулировать безопасность как требования и риски, понятные бизнесу и команде, и применять принципы secure by design в ASP.NET Core по умолчанию, а не после пентеста.

## Термины

- **CIA** — Confidentiality (никто лишний не прочитает), Integrity (никто лишний не изменит), Availability (доступно тем, кому положено).
- **AAA** — Authentication, Authorization, Accounting (audit): кто ты, что тебе можно, что ты сделал.
- **Asset** — то, что защищаем: данные членов клуба, деньги, репутация клиента, ключи, доступ к LLM-бюджету.
- **Threat** — что может пойти не так; **vulnerability** — слабость, через которую это случится; **risk** — вероятность × ущерб.
- **Attack surface** — все точки входа недоверенных данных и действий.
- **Risk appetite** — какой остаточный риск бизнес готов принять.
- **Defense in depth** — несколько независимых слоёв защиты, каждый из которых может отказать.
- **Secure by default** — безопасная конфигурация без дополнительных действий разработчика.

## Теория

### Безопасность в ISO 25010

В модели качества ISO/IEC 25010 security раскладывается на подхарактеристики: **confidentiality, integrity, non-repudiation, accountability, authenticity** и (в редакции 2023) **resistance** — устойчивость к атакам. Это полезно на review: вместо «а безопасно ли?» спрашивать «как обеспечена non-repudiation изменения статуса заказа?» — то есть «докажем ли мы, кто это сделал?». ⚠️ Состав подхарактеристик сверяй с актуальной редакцией стандарта.

### Риск, а не «уязвимость»

Пентест приносит список уязвимостей. Архитектор переводит его в **риски**:

| Шаг | Вопрос | Пример (Agency Portal) |
|---|---|---|
| Asset | Что ценно? | PII членов (имя, телефон, адрес) |
| Threat | Что может случиться? | Утечка через IDOR в `GET /orders/{id}` |
| Likelihood | Насколько легко? | Высокая: id инкрементный, эндпоинт публичный |
| Impact | Чем грозит? | Уведомление регулятора, штраф, потеря клиента агентства |
| Treatment | Что делаем? | Mitigate (проверка владения), transfer (страховка), accept (с подписью владельца риска), avoid (не храним) |
| Residual | Что осталось? | Низкий, при условии теста на IDOR в CI |

Варианты обработки риска: **mitigate, transfer, accept, avoid**. «Accept» — легитимное решение, но его принимает владелец бизнеса, а не разработчик в пятницу вечером. Для оценки удобна **OWASP Risk Rating Methodology** (likelihood/impact факторы по шкале 0–9); старая DREAD почти не используется — слишком субъективна.

### Quality attribute scenario для безопасности

Формат из SEI (Bass, Clements, Kazman) превращает «должно быть безопасно» в проверяемое утверждение:

```mermaid
flowchart LR
    S[Source<br/>аутентифицированный член<br/>с чужим id] --> ST[Stimulus<br/>запрашивает чужой заказ]
    ST --> A[Artifact<br/>Portal API<br/>/orders/id]
    A --> E[Environment<br/>прод, нормальная работа]
    E --> R[Response<br/>403/404, событие в audit log,<br/>алерт при >10 попытках/мин]
    R --> M[Measure<br/>0 утечек в тестах IDOR,<br/>алерт < 5 мин]
```

Такой сценарий можно оценить, протестировать и обсудить с клиентом. Он же становится критерием приёмки (урок 4).

### Принципы secure by design

Классика Saltzer & Schroeder (1975) по-прежнему работает — в переводе на ASP.NET Core:

| Принцип | Смысл | В .NET / Umbraco |
|---|---|---|
| **Least privilege** | Минимум прав каждому | SQL-логин приложения без `db_owner`; managed identity с ролью только на нужный контейнер |
| **Fail-safe defaults** | По умолчанию — запрет | `FallbackPolicy = RequireAuthenticatedUser`, явный `[AllowAnonymous]` |
| **Complete mediation** | Проверять каждый доступ | Авторизация ресурса в каждом обработчике, а не только на «входе» в раздел |
| **Economy of mechanism** | Простое проверяемо | Одна библиотека JWT-валидации, а не самописная |
| **Separation of privilege** | Два ключа на опасное | Деплой в прод — PR + approval; ротация ключа — два человека |
| **Least common mechanism** | Меньше общего между тенантами | Отдельные storage-контейнеры на тенанта (урок 10) |
| **Psychological acceptability** | Безопасность не должна мешать | SSO вместо пяти паролей, иначе их запишут на стикер |
| **Defense in depth** | Слои | WAF + валидация + параметризованный SQL + минимальные права БД |

### Security vs другие атрибуты

Безопасность почти всегда торгуется: с **usability** (MFA), **performance** (TLS до каждого пода, проверка токена на каждом hop), **cost** (private endpoints, WAF, Defender), **time-to-market**. Архитектор не выбирает «максимум безопасности» — он делает компромисс **явным** и записывает его в ADR.

## Практика

Secure defaults в `Program.cs` портального API — то, что ставится до первого эндпоинта:

```csharp
var builder = WebApplication.CreateBuilder(args);

builder.Services.AddAuthentication().AddJwtBearer(); // параметры — в уроке 5
builder.Services.AddAuthorization(o =>
{
    // fail-safe default: всё закрыто, открытое помечаем явно
    o.FallbackPolicy = new AuthorizationPolicyBuilder()
        .RequireAuthenticatedUser()
        .Build();
    o.AddPolicy("orders:read", p => p.RequireClaim("scope", "orders.read"));
});

builder.Services.AddProblemDetails(); // единый формат ошибок без стектрейсов
builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    o.AddFixedWindowLimiter("public", w => { w.PermitLimit = 60; w.Window = TimeSpan.FromMinutes(1); });
});

var app = builder.Build();

if (!app.Environment.IsDevelopment())
{
    app.UseExceptionHandler();   // без деталей исключения наружу
    app.UseHsts();
}
app.UseHttpsRedirection();
app.UseAuthentication();
app.UseAuthorization();
app.UseRateLimiter();

app.MapGet("/health", () => "ok").AllowAnonymous().RequireRateLimiting("public");
app.MapGet("/orders/{id:guid}", GetOrder).RequireAuthorization("orders:read");
app.Run();
```

Шаблон security-требования для `docs/security/security-requirements.md`:

```markdown
## SR-07 Доступ к заказам только владельцу
- Asset: заказы и PII членов
- Scenario: член A запрашивает заказ члена B → 404, запись в audit log
- Measure: интеграционный тест IDOR зелёный в CI; алерт при >10 отказах/мин на пользователя
- Owner: Tech Lead проекта; ASVS: V8.2.2 ⚠️ (номер сверить с ASVS 5.0)
```

## Грабли

> [!warning] «Безопасностью займёмся после MVP»
> Самые дорогие уязвимости — архитектурные: модель тенантов, где хранятся токены, кто кому доверяет. Их не закрыть патчем после пентеста — только переделкой.

> [!warning] Fallback policy ломает Umbraco
> Глобальный `FallbackPolicy` в Umbraco-проекте закроет публичные страницы и статику, если Umbraco-пайплайн не помечает их анонимными. В Umbraco-сайте ставь политики на свои контроллеры/группу маршрутов API, а не глобально ⚠️ (проверь на своей версии Umbraco).

> [!warning] Риск без владельца
> «Принимаем риск» в чате команды — не решение. Риск принимает тот, кто отвечает за последствия (PO/клиент), и это записано.

> [!warning] Availability забывают
> CIA включает A. Отсутствие rate limiting на форме логина или на AI-чате (стоимость токенов!) — это security-проблема, а не только перфоманс.

## 💡 Архитектор-угол

Для агентства безопасность — ещё и **коммерческий** вопрос: пентест клиента почти всегда случается перед запуском, и каждое найденное «🔴» — это незапланированные часы. Включай в оценку проекта отдельной строкой «security baseline» (headers, policies, logging, threat model — 1–2 дня) и показывай клиенту security requirements в начале. Это снижает число находок на пентесте и превращает безопасность из «расходов на исправление» в видимую ценность.

## Самопроверка

> [!question]- Чем risk отличается от vulnerability?
> Vulnerability — слабость (нет проверки владения). Risk — оценка последствий её эксплуатации: вероятность × ущерб для конкретного asset. Одна и та же уязвимость может быть критичным риском в портале с PII и низким — в демо-стенде.

> [!question]- Какие четыре варианта обработки риска и кто принимает «accept»?
> Mitigate, transfer, accept, avoid. Accept принимает владелец риска (бизнес/клиент) осознанно и письменно.

> [!question]- Как fail-safe defaults выглядит в ASP.NET Core?
> `FallbackPolicy`, требующая аутентификации, плюс явный `AllowAnonymous` для публичного; `UseExceptionHandler` без деталей; HTTPS/HSTS по умолчанию.

> [!question]- Почему rate limiting AI-чата — security-требование?
> Это availability и финансовый риск: без лимитов бот или атакующий сожжёт бюджет LLM (denial of wallet) и сделает сервис недоступным для остальных.

> [!question]- Из каких шести частей состоит quality attribute scenario?
> Source, stimulus, artifact, environment, response, response measure.

## Задание

- [ ] Создай в лабе `docs/security/security-requirements.md`: перечисли assets Agency Portal (минимум 6, включая AI-бюджет и ключи).
- [ ] Напиши 5 security-сценариев в формате source → … → measure (IDOR, брутфорс логина членов, утечка ключа LLM, недоступность AI-чата, изменение контента в backoffice без следа).
- [ ] Оцени каждый риск по likelihood/impact (low/med/high) и выбери treatment.
- [ ] Настрой secure defaults в Portal API по образцу выше.
