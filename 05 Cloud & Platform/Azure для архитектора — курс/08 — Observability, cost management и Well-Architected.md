[[07 — Microsoft Foundry, Azure OpenAI и AI Search для RAG|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Практикум и итоговый тест]]

# Урок 8 — Observability, cost management и Well-Architected

> [!summary] Коротко
> В Azure наблюдаемость = **Application Insights** (APM поверх **Log Analytics workspace**) + **Azure Monitor** (метрики платформы, алерты, action groups). Современный путь для .NET — **Azure Monitor OpenTelemetry Distro** (`Azure.Monitor.OpenTelemetry.AspNetCore`): стандартный OTel-код, экспорт в App Insights, а при желании — в любой OTLP-бэкенд. Деньги — **Cost Management**: теги, бюджеты, anomaly alerts, рекомендации Advisor, резервирования/savings plans. Проверка архитектуры — **Azure Well-Architected Framework** (5 столпов) и Well-Architected Review / Assessment. Архитектор связывает три вещи: что мерим (SLI), сколько это стоит (включая сам мониторинг!) и какие компромиссы приняты по столпам.

## Цель

Подключить SiteHub к App Insights через OpenTelemetry, построить запросы KQL и алерты, настроить бюджеты и теги стоимости, провести self-review SiteHub по Well-Architected и записать компромиссы.

## Термины

- **Log Analytics workspace** — хранилище логов/трейсов, запросы на **KQL**; платишь за ingestion и retention.
- **Workspace-based Application Insights** — App Insights поверх workspace (классический режим выведен).
- **Azure Monitor OpenTelemetry Distro** — сборка OTel SDK + экспортер в Azure Monitor + live metrics.
- **Sampling** — сохранение доли телеметрии; fixed-rate / rate-limited ⚠️.
- **Data Collection Rule (DCR)** — правила сбора/трансформации логов до ingestion.
- **Basic / Auxiliary logs** — дешёвые классы таблиц с ограниченными запросами ⚠️.
- **Action group** — куда уходит алерт (email, Teams, webhook, PagerDuty).
- **Budget / anomaly alert** — порог расходов / автоматическое обнаружение всплеска.
- **Reservation / Savings plan** — обязательство на 1–3 года за скидку.
- **WAF pillars** — Reliability, Security, Cost Optimization, Operational Excellence, Performance Efficiency.

## Теория

### Поток телеметрии SiteHub

```mermaid
flowchart LR
    subgraph Apps
      A[sitehub-admin]
      P[sitehub-public ×N]
      F[Functions]
    end
    A & P & F -- OTel traces/metrics/logs --> AI[Application Insights]
    AI --> LA[(Log Analytics<br/>workspace)]
    PLAT[Метрики платформы:<br/>App Service, SQL, Redis, SB, FD] --> AM[Azure Monitor metrics]
    PLAT -- diagnostic settings --> LA
    LA --> WB[Workbooks / Grafana]
    AM & LA --> AL[Alert rules] --> AG[Action group → Teams / on-call]
    LA -. ingestion GB .-> COST[Cost Management]
```

Связь сквозная: запрос с Front Door (`X-Azure-Ref`) → App Service → SQL/Redis/Service Bus → Function. W3C `traceparent` передаётся через Service Bus автоматически в Azure SDK ⚠️ — в App Insights видна единая транзакция «форма → CRM».

### Что мерить для Umbraco

| Сигнал | Источник | Зачем |
|---|---|---|
| Availability / latency публичных страниц | Requests + availability tests (standard test) | SLI для SLO (см. [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление\|SRE-курс]]) |
| Ошибки 5xx по маршрутам | Requests | Отличить 404-боты от реальных отказов |
| Cache hit Front Door / output cache | FD metrics, custom metric | Главный рычаг latency и стоимости |
| Время публикации и распространения на SUBSCRIBER | Custom metric (cache refresher) | Редактор: «опубликовал, а на сайте старое» |
| DLQ форм, lag индексатора | Service Bus metrics, custom | Тихие потери |
| Токены/стоимость «Спроси сайт» | `gen_ai.*` метрики из `Microsoft.Extensions.AI` | AI-бюджет |

### Деньги: модель FinOps в Azure

1. **Inform** — теги `client`, `env`, `app`, `owner` через Azure Policy (deny/modify без тегов); cost view по тегам; showback по клиентам агентства.
2. **Optimize** — правильный размер плана App Service (CPU < 20% месяцами = переплата), serverless SQL для dev, auto-shutdown dev-окружений, lifecycle Blob, **sampling и retention логов** (Log Analytics легко становится самой дорогой строкой), savings plan на стабильную базу.
3. **Operate** — бюджеты с алертами на 80/100/120%, anomaly alerts, ежемесячный review.

Типичная структура счёта Umbraco-проекта ⚠️ (ориентир, проверь в калькуляторе): App Service Plans 35–50%, Azure SQL 15–25%, Front Door Premium + WAF 10–20%, Log Analytics 5–20% (!), остальное — storage, Redis, Service Bus, AI.

### Well-Architected: компромиссы — это и есть архитектура

| Столп | Вопрос для SiteHub | Типичный компромисс |
|---|---|---|
| Reliability | Что при отказе зоны / региона? | Zone-redundant план + SQL дороже ~×2 |
| Security | Есть ли публичные endpoints и секреты? | Private endpoints → Premium-тиры (SB, FD) |
| Cost | Платим ли за простаивающее? | Serverless dev vs холодный старт |
| Operational Excellence | Деплой без ручных шагов, IaC, runbooks? | Время команды на Bicep/pipelines |
| Performance | p95, кэш, scale-out правила | Больше кэша → сложнее инвалидация |

Инструменты: **Azure Well-Architected Review** (опросник), **Azure Advisor** (рекомендации по 5 столпам, Advisor Score), service guides для App Service / SQL / Front Door.

## Практика

Подключение OTel distro (+ ресурс и свои метрики):

```csharp
using Azure.Monitor.OpenTelemetry.AspNetCore;
using OpenTelemetry.Resources;
using System.Diagnostics.Metrics;

builder.Services.AddOpenTelemetry()
    .UseAzureMonitor(o =>
    {
        o.ConnectionString = builder.Configuration["APPLICATIONINSIGHTS_CONNECTION_STRING"];
        o.Credential = new DefaultAzureCredential();   // Entra ID-аутентификация ingestion
        o.SamplingRatio = 0.25f;                        // ⚠️ проверь актуальные опции sampling в distro
    })
    .ConfigureResource(r => r.AddService("sitehub-public", serviceVersion: AppVersion.Value)
        .AddAttributes([new("deployment.environment", builder.Environment.EnvironmentName)]))
    .WithMetrics(m => m.AddMeter("SiteHub", "Microsoft.Extensions.AI"))
    .WithTracing(t => t.AddSource("SiteHub", "Microsoft.Extensions.AI"));

public static class SiteHubMetrics
{
    private static readonly Meter Meter = new("SiteHub");
    public static readonly Histogram<double> PublishPropagation =
        Meter.CreateHistogram<double>("sitehub.publish.propagation", unit: "s",
            description: "Время от publish в backoffice до обновления кэша на subscriber");
}
```

KQL: доля успешных запросов публичного сайта (SLI) по 5 минут, без ботовых 404:

```kusto
AppRequests
| where AppRoleName == "sitehub-public" and TimeGenerated > ago(24h)
| where Url !has "/umbraco/" and ResultCode != "404"
| summarize total = count(), good = countif(Success == true and DurationMs < 800)
    by bin(TimeGenerated, 5m)
| extend sli = todouble(good) / total
| render timechart
```

Самые дорогие таблицы в workspace:

```kusto
Usage
| where TimeGenerated > ago(30d) and IsBillable
| summarize GB = sum(Quantity) / 1024 by DataType
| top 10 by GB
```

Бюджет и тег-политика (CLI):

```bash
az consumption budget create --budget-name sitehub-prod --amount 800 --time-grain Monthly \
  --category Cost --resource-group rg-sitehub-prod \
  --start-date 2027-01-01 --end-date 2027-12-31   # ⚠️ уведомления — через portal/Bicep (notifications)

az policy assignment create --name require-client-tag \
  --policy "871b6d14-10aa-478d-b590-94f262ecfa99" \
  --params '{"tagName":{"value":"client"}}' --resource-group rg-sitehub-prod
# 871b... = built-in "Require a tag on resources" ⚠️ сверь ID
```

## Грабли

> [!warning] Log Analytics дороже приложения
> Verbose-логи Umbraco + dependency-трейсы каждого SQL-запроса без sampling → гигабайты в день. Ставь sampling, уровень логов `Warning` для `Umbraco.*` в проде, DCR-трансформации, basic logs для шумных таблиц, разумный retention.

> [!warning] Health check в availability-тесте бьёт по БД
> Тест каждые 5 минут из 5 локаций на `/health` с проверкой SQL — нормально; на тяжёлую главную без кэша — лишняя нагрузка и стоимость.

> [!warning] Один workspace на всё агентство без RBAC
> Клиент A видит логи клиента B. Либо workspace на клиента/окружение, либо resource-context RBAC и table-level access.

> [!warning] Бюджет без action group
> Бюджет, который шлёт письмо на общий ящик, никто не читает. Алерт должен попадать туда же, где on-call.

## 💡 Архитектор-угол

Стоимость наблюдаемости — часть архитектуры: заранее реши, какие сигналы нужны для SLO и расследований, и плати за них, а не за «всё подряд». Выбор Azure Monitor OTel Distro вместо классического App Insights SDK — решение про **переносимость**: тот же код отправляет OTLP в Grafana/Datadog или в AWS (ADOT) — что важно агентству с клиентами в обоих облаках. Well-Architected review полезен не как чек-лист, а как способ **явно записать компромиссы** в ADR, чтобы через год не спорить, «почему у нас нет второго региона».

## Самопроверка

> [!question]- Почему Azure Monitor OpenTelemetry Distro, а не классический App Insights SDK?
> Стандартный OTel API (ActivitySource, Meter), переносимость на другие бэкенды, единая модель для логов/метрик/трейсов; классический SDK — путь только в App Insights.

> [!question]- Что чаще всего неожиданно раздувает счёт за мониторинг?
> Ingestion в Log Analytics: verbose-логи, dependency-трейсы без sampling, diagnostic settings «всё в workspace», длинный retention.

> [!question]- Назови 5 столпов Azure Well-Architected Framework.
> Reliability, Security, Cost Optimization, Operational Excellence, Performance Efficiency.

> [!question]- Как сделать showback расходов по клиентам агентства?
> Обязательные теги (`client`, `env`) через Azure Policy, cost analysis с группировкой по тегу, отдельные resource groups/subscriptions на клиента.

> [!question]- Какую кастомную метрику Umbraco стоит добавить и почему?
> Время распространения публикации на SUBSCRIBER-инстансы — прямой сигнал проблем load balancing / cache refresh, который не видно в стандартных метриках.

## Задание

- [ ] Подключить `Azure.Monitor.OpenTelemetry.AspNetCore` в admin, public и Functions; общий workspace на окружение; Entra-аутентификация ingestion.
- [ ] Метрика `sitehub.publish.propagation`; workbook: SLI публичного сайта, DLQ форм, токены «Спроси сайт», top-таблицы по GB.
- [ ] Алерты: SLI < 99.5% за 1 ч, DLQ > 0, 5xx Front Door; action group → Teams.
- [ ] Теги через Policy, бюджет на prod RG, anomaly alert. Прогнать Azure Advisor и Well-Architected Review; в ADR `0005-waf-tradeoffs.md` — по одному принятому компромиссу на столп.
