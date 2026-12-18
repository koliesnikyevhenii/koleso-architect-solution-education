[[09 — Архитектурные стили|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener]]

# Урок 10 — Fitness functions и architecture tests

> [!summary] Коротко
> Архитектура разрушается не решениями, а **тысячей мелких PR**: «временно» сослались на чужой модуль, добавили синхронный вызов CRM в контроллер, убрали кэш-заголовок. **Fitness function** (Ford, Parsons, Kua — *Building Evolutionary Architectures*) — автоматическая проверка, что система сохраняет нужное свойство. Самые дешёвые — **architecture tests** на зависимости (ArchUnitNET, NetArchTest) в обычном `dotnet test`. Дальше — проверки производительности, безопасности, конфигурации и метрик прода. ADR + fitness function = решение, которое **само себя защищает**.

## Цель

Знать классификацию fitness functions, писать architecture tests на ArchUnitNET и NetArchTest для layered/modular monolith, добавлять проверки производительности и конфигурации в CI и связывать каждую проверку с ADR/QA-сценарием.

## Термины

- **Fitness function** — объективная функция, оценивающая, насколько система соответствует архитектурной характеристике.
- **Atomic vs holistic** — проверяет одно свойство / сочетание свойств (например, performance + security вместе).
- **Triggered vs continuous** — запускается событием (CI, релиз) / работает постоянно в проде (метрика + алерт).
- **Static vs dynamic** — фиксированный порог / порог зависит от контекста.
- **Architecture test** — unit-тест над метаданными сборок: зависимости, именование, видимость, наследование.
- **Freeze / baseline** — зафиксировать текущие нарушения и запрещать только новые (ArchUnit-подход для legacy).

## Теория

### Классификация и примеры

| Свойство (QA) | Fitness function | Тип | Инструмент |
|---|---|---|---|
| Modularity | Модуль A не зависит от B.Core | atomic, triggered (CI) | ArchUnitNET / NetArchTest |
| Layering | Domain не зависит от EF Core/ASP.NET | atomic, triggered | ArchUnitNET |
| Performance | p95 `GET /campaign/*` ≤ 300 мс при 300 RPS | atomic, triggered (pre-release) | k6 thresholds |
| Performance (prod) | SLO burn rate < 2 за 1 ч | continuous | App Insights / Azure Monitor alert |
| Security | Нет пакетов с известными уязвимостями High+ | triggered | `dotnet list package --vulnerable` |
| Security | Ответ содержит HSTS, CSP, X-Content-Type-Options | triggered | integration test |
| Deployability | Миграции EF backward-compatible (нет DROP COLUMN в том же релизе) | triggered | скрипт по SQL миграций |
| Cost | Стоимость окружения ≤ бюджета | continuous | Azure Budgets alert |
| Resilience | CRM 503 30 мин → 0 потерянных лидов | triggered (staging) | chaos-тест ([[Distributed Systems Resilience — курс/12 — Chaos Engineering\|Chaos Engineering]]) |
| Maintainability | Цикломатическая сложность метода ≤ N, нет циклов между модулями | triggered | анализаторы, ArchUnitNET slices |

```mermaid
flowchart LR
    QA[QA-сценарий<br/>урок 2] --> ADR[ADR<br/>урок 6]
    ADR --> FF[Fitness function]
    FF --> CI[CI: dotnet test,<br/>k6, scanners]
    FF --> PROD[Prod: метрики,<br/>алерты, budgets]
    CI -- нарушение --> PR[PR красный]
    PROD -- нарушение --> INC[Алерт / инцидент]
    PR & INC --> REV[Пересмотр ADR<br/>или исправление]
```

### Инструменты для .NET (проверено 2026-12-18)

| Пакет | Статус | Особенности |
|---|---|---|
| `TngTech.ArchUnitNET` (+ `.xUnit`, `.xUnitV3`, `.NUnit`, `.MSTestV2`, `.TUnit`) | активный, 0.13.x | Порт ArchUnit (Java), богатый fluent API, slices, правила на атрибуты/имена |
| `NetArchTest.Rules` | 1.3.2, **не обновлялся с 2021** | Простой API, много примеров в интернете |
| `NetArchTest.eNhancedEdition` | активный форк, 1.4.x | Совместим с NetArchTest «почти», добавлены slices и новые правила; **не 100% обратно совместим** |

Рекомендация: **ArchUnitNET** для новых проектов; NetArchTest.eNhancedEdition — если команда уже знает NetArchTest.

## Практика

Проект `tests/Architecture.Tests` (xUnit). ArchUnitNET (⚠️ имена методов `ResideInNamespace`/`ResideInNamespaceMatching` менялись между версиями 0.11–0.13 — сверь с README репозитория TNG/ArchUnitNET):

```csharp
using ArchUnitNET.Domain;
using ArchUnitNET.Loader;
using ArchUnitNET.xUnit;
using static ArchUnitNET.Fluent.ArchRuleDefinition;

public class ModularMonolithRules
{
    // Загружаем один раз — анализ сборок дорогой
    private static readonly Architecture Arch = new ArchLoader()
        .LoadAssemblies(
            typeof(Leads.Core.LeadsModuleRegistration).Assembly,
            typeof(Leads.Contracts.ILeadsModule).Assembly,
            typeof(Catalog.Core.CatalogModuleRegistration).Assembly,
            typeof(Catalog.Contracts.ICatalogModule).Assembly,
            typeof(Web.Program).Assembly)
        .Build();

    private static readonly IObjectProvider<IType> LeadsCore =
        Types().That().ResideInNamespace("Leads.Core").As("Leads.Core");
    private static readonly IObjectProvider<IType> CatalogCore =
        Types().That().ResideInNamespace("Catalog.Core").As("Catalog.Core");

    [Fact] // ADR-0006: модули общаются только через Contracts
    public void Catalog_does_not_depend_on_Leads_internals() =>
        Types().That().Are(CatalogCore)
            .Should().NotDependOnAny(LeadsCore)
            .Because("ADR-0006: межмодульные вызовы только через Leads.Contracts")
            .Check(Arch);

    [Fact] // ADR-0003: доставка в CRM только асинхронно
    public void Web_endpoints_do_not_call_Crm_client_directly() =>
        Types().That().ResideInNamespace("Web")
            .Should().NotDependOnAny(Types().That().HaveNameEndingWith("CrmClient"))
            .Because("ADR-0003: лиды доставляются через outbox, не синхронно")
            .Check(Arch);

    [Fact] // Реализации модулей скрыты
    public void Module_implementations_are_internal() =>
        Classes().That().ResideInNamespace("Leads.Core").And().ImplementInterface(typeof(Leads.Contracts.ILeadsModule))
            .Should().NotBePublic()
            .Check(Arch);
}
```

То же на NetArchTest.eNhancedEdition (⚠️ API близок к NetArchTest 1.3.2, сверь `GetResult()`/`FailingTypes` для 1.4.x):

```csharp
using NetArchTest.Rules;

public class LayeringRules
{
    [Fact] // Domain не знает об инфраструктуре
    public void Domain_has_no_infrastructure_dependencies()
    {
        var result = Types.InAssembly(typeof(Leads.Core.Domain.Lead).Assembly)
            .That().ResideInNamespace("Leads.Core.Domain")
            .ShouldNot().HaveDependencyOnAny(
                "Microsoft.EntityFrameworkCore",
                "Microsoft.AspNetCore",
                "Azure.Messaging.ServiceBus")
            .GetResult();

        Assert.True(result.IsSuccessful,
            "Нарушения: " + string.Join(", ", result.FailingTypes?.Select(t => t.FullName) ?? []));
    }
}
```

Fitness function на HTTP-заголовки безопасности (integration test, `Microsoft.AspNetCore.Mvc.Testing`):

```csharp
public class SecurityHeadersFitness(WebApplicationFactory<Web.Program> factory)
    : IClassFixture<WebApplicationFactory<Web.Program>>
{
    [Theory]
    [InlineData("/")]
    [InlineData("/api/v1/health")]
    public async Task Responses_have_security_headers(string url)
    {
        var response = await factory.CreateClient().GetAsync(url);
        Assert.True(response.Headers.Contains("X-Content-Type-Options"));
        Assert.True(response.Headers.Contains("Content-Security-Policy")
                    || response.Content.Headers.Contains("Content-Security-Policy"));
    }
}
```

CI (Azure Pipelines / GitHub Actions — шаги одинаковые):

```yaml
- run: dotnet test tests/Architecture.Tests --logger trx
- run: dotnet list package --vulnerable --include-transitive 2>&1 | tee vuln.txt
- run: "! grep -E 'High|Critical' vuln.txt"            # fitness: нет High/Critical уязвимостей
- run: k6 run perf/campaign.js -e BASE=$STAGING_URL    # thresholds = QA-сценарий p95
```

## Грабли

> [!warning] Правило без «Because»
> Через год никто не помнит, зачем тест. Всегда `.Because("ADR-NNNN: …")` — тест становится исполняемой документацией решения.

> [!warning] Включить 50 правил на legacy
> 2000 нарушений — команда отключит тесты. Начни с 3–5 правил для самых важных решений; для legacy — baseline (список допустимых нарушений), запрещай только новые.

> [!warning] Строковые namespace
> Переименовали namespace — правило молча перестало что-либо проверять (ни одного типа не попало под условие). Добавляй sanity-проверку «под правило попало > 0 типов» или используй `typeof(...)`.

> [!warning] Только статические проверки
> Зависимости в порядке, а p95 в проде вырос вдвое. Нужны и continuous fitness functions — SLO-алерты на ключевые QA-сценарии.

## 💡 Архитектор-угол

Fitness functions — ответ на вопрос «как архитектору не быть gate». Ты не ревьюишь каждый PR — **CI ревьюит за тебя** решения, которые уже приняты. Для агентства: набор стандартных правил (секреты не в конфиге, security-заголовки, нет уязвимых пакетов, домен без инфраструктуры) — шаблон `Architecture.Tests` для каждого нового проекта. Это измеримый стандарт качества, который можно показать клиенту.

## Самопроверка

> [!question]- Что такое fitness function?
> Автоматическая объективная проверка, насколько система соответствует архитектурной характеристике: тест зависимостей, порог производительности, проверка уязвимостей, SLO-алерт.

> [!question]- Чем triggered отличается от continuous fitness function?
> Triggered запускается событием (CI, релиз, ночной прогон). Continuous работает постоянно в проде — метрики и алерты (SLO burn rate, бюджет).

> [!question]- Почему для legacy нужен baseline?
> Существующих нарушений слишком много, чтобы исправить сразу; без baseline тесты красные и их отключат. Baseline фиксирует текущие нарушения и запрещает новые, долг сокращается постепенно.

> [!question]- Какой пакет выбрать в 2026 и почему?
> ArchUnitNET (TngTech.ArchUnitNET 0.13.x) — активно развивается, богатый API, адаптеры для xUnit v3/NUnit/MSTest/TUnit. NetArchTest.Rules не обновлялся с 2021; если нравится его API — форк NetArchTest.eNhancedEdition.

> [!question]- Как связать fitness function с ADR?
> В секции Confirmation ADR указывается проверка; в тесте — `.Because("ADR-NNNN …")`. Нарушение теста = либо баг, либо сигнал пересмотреть ADR новым решением.

## Задание

- [ ] Создать `tests/Architecture.Tests` в своём решении, подключить `TngTech.ArchUnitNET.xUnit` (или xUnitV3).
- [ ] Написать 3–5 правил для решений из своих ADR (с `.Because("ADR-…")`); если правило падает на текущем коде — оформить baseline.
- [ ] Добавить в CI: architecture tests, `dotnet list package --vulnerable`, k6 thresholds на staging.
- [ ] Для одного ключевого QA-сценария настроить continuous fitness function — алерт в Azure Monitor, и вписать ссылку в Confirmation соответствующего ADR.
