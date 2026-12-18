[[11 — Security в CI-CD и пентест-процесс|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Практикум и итоговый тест]]

# Урок 12 — Security Review Checklist архитектора

> [!summary] Коротко
> Security review архитектора — это не повторный пентест и не code review по строкам, а проверка **решений**: правильные ли trust boundaries, identity-потоки, модель данных, изоляция, секреты, supply chain, наблюдаемость и AI-компоненты. Урок собирает всё из курса в один чек-лист на ~60 пунктов, описывает, **когда** и **как** проводить review, и показывает, как часть пунктов автоматизировать архитектурными тестами.

## Цель

Получить переиспользуемый чек-лист и процедуру security design review, которую можно провести за 1.5–2 часа на любом проекте агентства и выдать результат в формате, понятном команде и клиенту.

## Термины

- **Design review** — ревью архитектуры до/во время реализации; **readiness review** — перед продом.
- **Finding** — замечание с severity и рекомендацией.
- **Severity** — Blocker / Major / Minor / Observation.
- **Architecture test** — автотест, проверяющий структурное правило (все эндпоинты с авторизацией, нет ссылки Web → Infrastructure.Secrets и т.п.).
- **OWASP Top 10 for LLM Applications (2025)** — каталог рисков LLM-приложений (LLM01 Prompt Injection … LLM10 Unbounded Consumption).

## Теория

### Когда проводить

```mermaid
flowchart LR
    D[Discovery<br/>data inventory,<br/>требования ASVS] --> A[Architecture review<br/>threat model,<br/>identity ADR]
    A --> I[Реализация<br/>review значимых<br/>изменений]
    I --> R[Readiness review<br/>перед продом<br/>и пентестом]
    R --> P[Пентест]
    P --> O[Эксплуатация<br/>ежегодный review,<br/>после инцидентов]
    O -. новая фича / AI / интеграция .-> A
```

Триггеры внепланового review: новый тип данных (здоровье, платежи), новая внешняя интеграция, AI-фича с tools, multi-tenancy, смена IdP или облака, инцидент.

### Процедура (90–120 минут)

1. **Подготовка (команда, до встречи)**: DFD с trust boundaries, data inventory, identity ADR, список внешних зависимостей, результаты последнего пентеста/сканов.
2. **Walkthrough (30 мин)**: лид проводит по DFD по пути данных пользователя от браузера до хранилища и обратно, включая AI-путь.
3. **Чек-лист (45 мин)**: по доменам ниже; отмечаем ✅ / ❌ / N/A / «неизвестно» (неизвестно = finding).
4. **Findings (15 мин)**: severity, owner, срок; Blocker блокирует релиз.
5. **Отчёт**: `docs/security/security-review-YYYY-MM-DD.md` + обновлённая threat model.

### Чек-лист

**1. Контекст и риск**
- [ ] Assets и data inventory актуальны; классы данных определены (урок 9)
- [ ] Threat model обновлена за последнее значимое изменение (урок 2)
- [ ] Выбран уровень ASVS, есть срез требований с проверками (урок 4)
- [ ] Риски с treatment «accept» подписаны владельцем

**2. Identity и доступ**
- [ ] Браузерный клиент — BFF или обоснованное исключение; токенов нет в localStorage (урок 5)
- [ ] API проверяет `iss`, `aud`, `exp`, разрешённые алгоритмы
- [ ] Deny-by-default; публичные эндпоинты помечены явно
- [ ] Object-level и function-level авторизация централизованы (урок 3)
- [ ] Backoffice/админка — MFA, отдельный путь/ограничение доступа
- [ ] Сервис-сервис — managed identity / client credentials с минимальными scopes
- [ ] AI-tools действуют от имени пользователя (token exchange), без «God token»

**3. Сеть и периметр**
- [ ] Хранилища данных без публичного доступа (private endpoints) (урок 6)
- [ ] Вход через WAF; origin не доступен в обход
- [ ] Egress ограничен allowlist (LLM, партнёры)
- [ ] TLS 1.2+ везде, включая внутренние соединения; HSTS
- [ ] Security headers (HSTS, X-Content-Type-Options, X-Frame-Options / `frame-ancestors`, Referrer-Policy, Permissions-Policy) и CSP настроены

**4. Секреты и ключи**
- [ ] Нет секретов в репо, appsettings, CI-переменных без необходимости (урок 7)
- [ ] Identity вместо секретов там, где ресурс это поддерживает
- [ ] Реестр оставшихся секретов: владелец, ротация, дата
- [ ] Data Protection key ring общий и защищённый; Key Vault с purge protection
- [ ] Отдельные vault/аккаунты на окружения

**5. Данные**
- [ ] Шифрование at rest на нужном уровне (TDE / CMK / column / app) — обосновано (урок 9)
- [ ] PII редактируется в логах и телеметрии
- [ ] Erasure/DSAR покрывает все копии (индексы, кеши, RAG, бэкапы)
- [ ] Retention настроен; прод-данные не уходят на dev
- [ ] DPA со всеми processors, включая LLM-провайдера; учтены GDPR / Amendment 13

**6. Multi-tenancy** (если применимо)
- [ ] Модель изоляции выбрана в ADR (урок 10)
- [ ] Tenant context только из доверенного claim
- [ ] Два слоя изоляции данных (query filter + RLS / отдельные БД)
- [ ] Кеши, файлы, очереди, фоновые задачи, RAG — с тенантом
- [ ] Тест изоляции в CI

**7. Supply chain и CI/CD**
- [ ] Lock files, аудит зависимостей с gate, source mapping (урок 8)
- [ ] Actions/образы закреплены по SHA/digest
- [ ] SBOM и provenance на релиз; проверка при деплое
- [ ] CI без долгоживущих облачных секретов (OIDC)
- [ ] Security-gates в PR определены и работают (урок 11)
- [ ] Branch protection, обязательный review

**8. Устойчивость и ошибки**
- [ ] Rate limiting и квоты (логин, формы, API, AI-токены) (см. [[11 — Rate Limiting]])
- [ ] Лимиты размеров запросов/файлов/страниц
- [ ] Fail closed при отказе зависимостей авторизации (OWASP A10:2025)
- [ ] Ошибки без внутренних деталей наружу

**9. Логирование, обнаружение, реагирование**
- [ ] Audit log security-событий: логин, отказ в доступе, смена прав, экспорт данных, действия AI-tools
- [ ] Алерты на аномалии (всплеск 401/403, брутфорс, рост расхода токенов) — не просто логи (A09:2025)
- [ ] Логи защищены от изменения и доступны для расследования нужный срок
- [ ] Есть runbook инцидента: кто, как отзывает ключи/сессии, кто уведомляет клиента и регулятора (см. [[Observability]])

**10. AI-компоненты** (OWASP Top 10 for LLM Applications 2025 ⚠️ сверить нумерацию)
- [ ] LLM01 Prompt injection: недоверенный контент (RAG, письма, тикеты) отделён; модель не принимает решений о доступе
- [ ] LLM02 Sensitive information disclosure: минимизация и маскирование контекста
- [ ] LLM05 Improper output handling: вывод модели кодируется/валидируется перед рендером, SQL, вызовом tool
- [ ] LLM06 Excessive agency: минимальный набор tools, минимальные права, human-in-the-loop для необратимых действий
- [ ] LLM07 System prompt leakage: в system prompt нет секретов и правил доступа
- [ ] LLM08 Vector/embedding weaknesses: фильтр прав/тенанта в retrieval
- [ ] LLM10 Unbounded consumption: квоты токенов на пользователя/тенанта, бюджет-алерты
- [ ] MCP-серверы проверены по чек-листу из [[Этап 3 — MCP-трек (.NET Lead)]] (дни 13–14)

## Практика

Часть чек-листа автоматизируется **архитектурными тестами**. Пример: ни один эндпоинт Portal API не остаётся без явного решения об авторизации:

```csharp
public class EndpointSecurityTests(WebApplicationFactory<Program> factory)
    : IClassFixture<WebApplicationFactory<Program>>
{
    [Fact]
    public void Every_endpoint_has_explicit_authorization_decision()
    {
        using var scope = factory.Services.CreateScope();
        var endpoints = scope.ServiceProvider.GetRequiredService<EndpointDataSource>()
            .Endpoints.OfType<RouteEndpoint>();

        var offenders = endpoints
            .Where(e => e.Metadata.GetMetadata<IAuthorizeData>() is null &&
                        e.Metadata.GetMetadata<IAllowAnonymous>() is null)
            .Select(e => e.RoutePattern.RawText)
            .ToList();

        Assert.True(offenders.Count == 0, "Без авторизации: " + string.Join(", ", offenders));
    }

    [Fact]
    public async Task Security_headers_are_present()
    {
        var resp = await factory.CreateClient().GetAsync("/health");
        Assert.Equal("nosniff", resp.Headers.GetValues("X-Content-Type-Options").Single());
        Assert.True(resp.Headers.Contains("Content-Security-Policy"));
        Assert.False(resp.Headers.Contains("Server"));
    }
}
```

Формат отчёта:

```markdown
# Security review — Agency Portal — 2026-12-18
Участники: Architect, BE lead, FE lead, DevOps. Scope: v1.4 (AI chat + tool «статус заявки»).
| ID | Домен | Finding | Severity | Рекомендация | Owner | Срок |
|---|---|---|---|---|---|---|
| SR-1 | AI | Tool вызывает API сервисным токеном с orders.write | Blocker | Token exchange, scope orders.read | AI dev | до релиза |
| SR-2 | Данные | Промпты логируются целиком в App Insights | Major | Редакция PII, sampling | BE lead | 2 нед |
| SR-3 | Сеть | Key Vault доступен публично | Major | Private endpoint + disable public | DevOps | 2 нед |
```

## Грабли

> [!warning] Review превращается в code review
> Обсуждение имени переменной съедает час. Держи уровень решений; кодовые замечания — в PR.

> [!warning] «Неизвестно» засчитывается как ✅
> Если никто не знает, выключен ли публичный доступ к storage, это finding, а не пропуск.

> [!warning] Чек-лист без контекста
> Пункты N/A без причины и формальные ✅ без доказательства (ссылка на тест, конфиг, скрин) обесценивают review.

> [!warning] Review раз в жизни проекта
> Без триггеров повторного review AI-фича, добавленная через полгода, проходит мимо.

## 💡 Архитектор-угол

Этот чек-лист — **продукт** архитектора в агентстве. Положи его в шаблон репозитория (`docs/security/review-checklist.md`), проведи на двух проектах, собери обратную связь и сократи до того, что реально находит проблемы. Через год у тебя будет статистика: какие домены чаще всего дают Blocker — это готовые темы для обучения команды и инвестиций в платформу. На интервью архитектора рассказ «я ввёл security design review, и число High на пентестах упало с N до M» — сильнее любого сертификата.

## Самопроверка

> [!question]- Чем security design review отличается от пентеста и code review?
> Проверяет архитектурные решения (boundaries, identity, данные, изоляция, процессы), а не эксплуатирует систему (пентест) и не построчный код (code review).

> [!question]- Какие события должны запускать внеплановый review?
> Новый тип чувствительных данных, внешняя интеграция, AI-фича с tools, multi-tenancy, смена IdP/облака, инцидент.

> [!question]- Почему «неизвестно» — это finding?
> Неизвестный контроль на практике не проверен и может отсутствовать; нужно выяснить и задокументировать.

> [!question]- Какие пункты чек-листа можно автоматизировать?
> Явная авторизация на всех эндпоинтах, security headers, отсутствие публичного доступа (IaC-сканы/политики), секреты, зависимости, изоляция тенантов (тесты).

> [!question]- Какие риски LLM особенно важны для чата с tools?
> Prompt injection, improper output handling, excessive agency, sensitive information disclosure, unbounded consumption.

## Задание

- [ ] Скопируй чек-лист в лабу (`docs/security/review-checklist.md`) и адаптируй под Umbraco-проекты агентства.
- [ ] Проведи review Agency Portal по всем 10 доменам; запиши findings с severity.
- [ ] Реализуй 2 архитектурных теста из практики.
- [ ] Определи триггеры повторного review и добавь их в Definition of Done команды.
