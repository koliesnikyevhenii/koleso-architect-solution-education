[[03 — OWASP Top 10 и API Security Top 10 для ASP.NET Core|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Identity Architecture — OAuth 2.1, OIDC, BFF, DPoP]]

# Урок 4 — OWASP ASVS как чек-лист требований

> [!summary] Коротко
> Top 10 говорит, **чего бояться**; ASVS (Application Security Verification Standard) говорит, **что именно должно быть сделано и проверено**. Версия **5.0.0** (май 2025) — около 350 требований в 17 главах и трёх уровнях (L1–L3). Архитектор использует ASVS как каталог: выбирает уровень под проект, отбирает применимые требования, превращает их в acceptance criteria и договаривается с пентестерами проверять по тому же списку.

## Цель

Уметь выбрать уровень ASVS для проекта агентства, собрать «срез» требований на 30–60 пунктов, привязать их к тикетам, тестам и пентесту.

## Термины

- **Verification level** — L1 (базовый, проверяемый в основном «снаружи»), L2 (стандарт для большинства бизнес-приложений с чувствительными данными), L3 (критичные системы: финансы, здоровье, инфраструктура).
- **Requirement ID** — вида `V8.2.1`; в ссылках рекомендуется указывать версию: `v5.0.0-8.2.1`.
- **Tailoring** — осознанный отбор применимых требований с обоснованием исключений.
- **Acceptance criterion** — проверяемое условие в тикете.
- **Security champion** — разработчик в команде, отвечающий за соблюдение требований.

## Теория

### Структура ASVS 5.0

| Глава | Тема | Что важно для Agency Portal |
|---|---|---|
| V1 | Encoding and Sanitization | Razor-encoding, sanitization rich text из Umbraco RTE, LLM-вывод перед рендером |
| V2 | Validation and Business Logic | Серверная валидация, бизнес-лимиты, анти-автоматизация |
| V3 | Web Frontend Security | CSP, cookies, headers (ср. заметки из папки PT) |
| V4 | API and Web Service | Методы, content-type, GraphQL/WebSocket |
| V5 | File Handling | Загрузка медиа в Umbraco, размеры, типы, хранение вне webroot |
| V6 | Authentication | Пароли, MFA, восстановление доступа |
| V7 | Session Management | Таймауты, инвалидация, cookie-флаги |
| V8 | Authorization | Function/object/field-level, многоуровневая проверка |
| V9 | Self-contained Tokens | JWT: подпись, алгоритм, срок, audience |
| V10 | OAuth and OIDC | Клиент, resource server, authorization server (урок 5) |
| V11 | Cryptography | Алгоритмы, ключи, случайность (урок 9) |
| V12 | Secure Communication | TLS везде, включая внутренние вызовы (урок 6) |
| V13 | Configuration | Секреты, debug-фичи, зависимости (уроки 7–8) |
| V14 | Data Protection | Классификация, PII, кеши, утечки (урок 9) |
| V15 | Secure Coding and Architecture | Зависимости, безопасные паттерны, изоляция опасного кода |
| V16 | Security Logging and Error Handling | Что логировать, защита логов, fail securely |
| V17 | WebRTC | Обычно N/A для агентства |

Заметные изменения 5.0 относительно 4.0.3: отдельные главы для **OAuth/OIDC** и **self-contained tokens**, меньше «документируйте то-то» и больше проверяемых требований, главы переупорядочены — старые номера требований **не совпадают** с новыми. ⚠️ Конкретные ID требований в этом уроке — ориентир; сверяй по `github.com/OWASP/ASVS/tree/master/5.0/en`.

### Как выбрать уровень

```mermaid
flowchart TD
    Q1{PII, платежи,<br/>медданные, учётки?} -- нет --> L1[L1<br/>брошюрный сайт]
    Q1 -- да --> Q2{Финансы, здоровье,<br/>гос, критичная инфра?}
    Q2 -- нет --> L2[L2<br/>кабинеты, порталы, API]
    Q2 -- да --> L3[L3 для критичных частей<br/>+ L2 для остального]
```

Для Agency Portal — **L2**: есть PII членов и личный кабинет. Уровень можно смешивать: L3 для платёжного модуля, L1 для маркетинговых лендингов.

### От ASVS к работе команды

1. **Tailoring**: пройди главы, отметь N/A с причиной (V17 — нет WebRTC).
2. **Распредели**: требования «платформы» (headers, логирование, TLS) — в шаблон проекта; «фичевые» (авторизация объекта) — в acceptance criteria конкретных историй.
3. **Привяжи к проверке**: автотест, конфигурационная проверка в CI, ручной пентест или code review.
4. **Отдай пентестерам** тот же список — отчёт возвращается с ссылками на ID, а не «нашли XSS».

## Практика

Фрагмент `docs/security/asvs-checklist.md` (L2, срез):

```markdown
| ASVS (v5.0.0) ⚠️ID | Требование (своими словами) | Где | Как проверяется | Статус |
|---|---|---|---|---|
| 8.2.x | Доступ к объекту проверяется по владельцу/тенанту на сервере | Portal API | Integration tests IDOR | ✅ |
| 9.1.x | JWT: проверяется подпись, разрешён только ожидаемый alg | Portal API | Unit test на alg=none/HS256 | ✅ |
| 7.x | Сессионная cookie: Secure, HttpOnly, SameSite | BFF | ZAP baseline + тест заголовков | ✅ |
| 13.x | Секреты не в репо и не в appsettings | все | gitleaks в CI | 🟡 |
| 16.x | Неудачные логины и отказы в доступе логируются с correlation id | все | Тест логов + алерт | ❌ |
| 5.x | Загружаемые файлы: allowlist типов, лимит размера, хранение вне webroot | Umbraco media | Ручной тест + конфиг | ✅ |
| 17.* | WebRTC | — | N/A: не используется | N/A |
```

Требование превращается в тест. Пример для V9 (self-contained tokens) — токен с неожиданным алгоритмом не принимается:

```csharp
[Fact]
public async Task Token_signed_with_HS256_using_public_key_is_rejected()
{
    // атака «algorithm confusion»: подписать HS256, используя публичный ключ как секрет
    var forged = TestTokens.CreateHs256(secret: TestKeys.PublicKeyBytes, sub: "attacker");
    var client = _factory.CreateClient();
    client.DefaultRequestHeaders.Authorization = new("Bearer", forged);

    var resp = await client.GetAsync("/orders/" + Guid.NewGuid());

    Assert.Equal(HttpStatusCode.Unauthorized, resp.StatusCode);
}
```

Настройка, которая делает тест зелёным:

```csharp
builder.Services.AddAuthentication().AddJwtBearer(o =>
{
    o.Authority = cfg["Auth:Authority"];
    o.Audience = "portal-api";
    o.MapInboundClaims = false;
    o.TokenValidationParameters = new()
    {
        ValidAlgorithms = [SecurityAlgorithms.RsaSha256, SecurityAlgorithms.EcdsaSha256],
        ValidateIssuer = true, ValidateAudience = true, ValidateLifetime = true,
        ClockSkew = TimeSpan.FromSeconds(30)
    };
});
```

Acceptance criterion в тикете (Jira) — шаблон:

```text
Security AC (ASVS v5.0.0-8.x ⚠️):
- Given member B is authenticated, When B requests order of member A, Then 404 and audit event "authz.denied".
- Covered by: OrdersAuthorizationTests.Other_member_gets_404
```

## Грабли

> [!warning] Весь ASVS L3 «на всякий случай»
> 350 требований без tailoring = никто их не читает. Срез 40–80 пунктов с обоснованием N/A полезнее.

> [!warning] Ссылки на ID без версии
> «V2.1.1» в 4.0 и 5.0 — разные требования. Всегда пиши версию.

> [!warning] Требование без способа проверки
> Если для пункта не указано «как проверяем», он не будет проверен. Минимум — «code review по чек-листу» с именем ревьюера.

> [!warning] ASVS вместо threat model
> ASVS — каталог общих мер. Специфические угрозы (prompt injection в вашем tool, бизнес-абьюз акции) он не найдёт — для этого урок 2.

## 💡 Архитектор-угол

ASVS — отличный инструмент **продаж и scope**: «мы делаем по ASVS L2» — понятная клиенту договорённость, измеримая и проверяемая пентестом. Внутри агентства один раз собери **базовый срез L2 для Umbraco-проектов** (headers, members auth, media upload, backoffice) и переиспользуй его, добавляя только специфику проекта. Это экономит дни на каждом проекте и прямо снижает число повторяющихся замечаний пентестов.

## Самопроверка

> [!question]- Чем ASVS отличается от OWASP Top 10?
> Top 10 — рейтинг классов риска для awareness. ASVS — каталог проверяемых требований с уровнями, по которому строят спецификацию и проверку.

> [!question]- Какой уровень ASVS для портала с личным кабинетом и PII и почему?
> L2 — стандарт для приложений с чувствительными данными. L3 — только для критичных систем или их частей.

> [!question]- Какие две главы в ASVS 5.0 выделены для токенов и протоколов?
> V9 Self-contained Tokens и V10 OAuth and OIDC.

> [!question]- Что такое tailoring и почему важно фиксировать N/A?
> Отбор применимых требований. Явное N/A с причиной показывает, что пункт рассмотрен, а не забыт, и даёт пентестерам scope.

> [!question]- Как требование ASVS попадает в работу команды?
> Платформенные — в шаблон проекта и CI-проверки; фичевые — в acceptance criteria историй с указанием теста.

## Задание

- [ ] Выбери уровень ASVS для Agency Portal и запиши обоснование в `docs/security/asvs-checklist.md`.
- [ ] Пройди 17 глав, отметь N/A с причинами, выбери 40+ применимых требований.
- [ ] Для каждого укажи «где» и «как проверяется»; минимум 10 — автотестами.
- [ ] Реализуй тест на algorithm confusion и настрой `ValidAlgorithms`.
