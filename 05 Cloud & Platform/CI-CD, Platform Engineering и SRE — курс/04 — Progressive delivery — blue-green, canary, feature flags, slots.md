[[03 — OIDC federation и секреты в CI|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — GitOps и environment promotion]]

# Урок 4 — Progressive delivery: blue/green, canary, feature flags, slots

> [!summary] Коротко
> Progressive delivery — это **ограничение blast radius** релиза плюс **автоматическое решение** на основе метрик. Blue/green даёт мгновенный откат целиком, canary — постепенный сдвиг трафика с анализом, feature flags — управление поведением без деплоя (по пользователю, тенанту, проценту). App Service deployment slots — дешёвый blue/green для Umbraco-сайтов. Важно разделять: **деплой** меняет бинарник, **релиз** меняет то, что видит пользователь.

## Цель

Уметь выбрать стратегию выката под тип системы, настроить canary с автоматическим анализом (Argo Rollouts), feature flags в .NET (`Microsoft.FeatureManagement`, OpenFeature) и безопасный swap слотов App Service.

## Термины

- **Blue/green** — две полные среды, трафик переключается целиком.
- **Canary** — новая версия получает малую долю трафика, доля растёт по шагам.
- **Analysis** — автоматическая проверка метрик (error rate, p99) на шаге canary.
- **Feature filter** (`Microsoft.FeatureManagement`) — правило включения: `Percentage`, `TimeWindow`, `Targeting`, свои.
- **Targeting** — включение по пользователю/группе с процентом (`TargetingFilter`).
- **OpenFeature** — vendor-neutral API флагов (CNCF); провайдеры: flagd, LaunchDarkly, Flagsmith, Azure App Configuration ⚠️.
- **Slot swap with preview** — двухфазный swap: применить конфиг prod к staging, проверить, завершить.
- **Sticky (slot) setting** — настройка, остающаяся в слоте при swap.

## Теория

### Выбор стратегии

| Стратегия | Откат | Стоимость | Риск для данных | Хорошо для |
|---|---|---|---|---|
| Rolling update (K8s default) | Медленный (ещё один rolling) | Низкая | Две версии одновременно | Stateless сервисы с хорошими тестами |
| **Blue/green** | Мгновенный | 2× ресурсов на время | Обе версии на одной БД → expand/contract | Монолиты, CMS, релизы «целиком» |
| **Canary** | Быстрый, автоматический | +1 набор подов | Две версии одновременно | Сервисы с большим трафиком и метриками |
| **Feature flag** | Мгновенный, без деплоя | Сложность кода | Зависит от кода | Бизнес-фичи, A/B, kill switch |
| **Slots (App Service)** | Swap обратно | Слот в том же плане (бесплатно, но делит CPU/RAM) | Общая БД | Umbraco, ASP.NET на App Service |

Canary без метрик — это просто медленный rolling update. Нужны SLI (урок 8) и **достаточный трафик**: при 2 rps 5% канарейки — 6 запросов в минуту, статистически это шум. Для маленьких сайтов — blue/green + smoke tests + flags.

### Canary с анализом

```mermaid
flowchart LR
    S0[Rollout v2] --> S1[5% трафика<br/>pause 5m]
    S1 --> A1{Analysis:<br/>error rate < 1%<br/>p99 < 400ms}
    A1 -->|ok| S2[25% pause 10m] --> A2{Analysis} -->|ok| S3[50%] --> S4[100%]
    A1 -->|fail| RB[Abort → 100% stable]
    A2 -->|fail| RB
```

### Feature flags — уровни

1. **Release toggle** — краткоживущий, прячет незаконченное (урок 1).
2. **Ops toggle / kill switch** — выключить тяжёлую функцию при деградации (связь с [[09 — Graceful Degradation и Fallback]]).
3. **Experiment** — A/B.
4. **Permission toggle** — фича для тарифа/тенанта (долгоживущий, по сути конфигурация продукта).

## Практика

### Argo Rollouts canary для Orders.Api

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata: { name: orders-api }
spec:
  replicas: 4
  selector: { matchLabels: { app: orders-api } }
  template:
    metadata: { labels: { app: orders-api } }
    spec:
      containers:
        - name: orders-api
          image: ghcr.io/acme/orderflow/orders-api@sha256:REPLACE_WITH_DIGEST
          readinessProbe: { httpGet: { path: /health/ready, port: 8080 } }
  strategy:
    canary:
      canaryService: orders-api-canary
      stableService: orders-api-stable
      trafficRouting:
        nginx: { stableIngress: orders-api }   # или Gateway API plugin ⚠️
      steps:
        - setWeight: 5
        - pause: { duration: 5m }
        - analysis: { templates: [ { templateName: orders-slo } ] }
        - setWeight: 25
        - pause: { duration: 10m }
        - analysis: { templates: [ { templateName: orders-slo } ] }
        - setWeight: 50
        - pause: { duration: 10m }
---
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata: { name: orders-slo }
spec:
  metrics:
    - name: error-rate
      interval: 1m
      count: 5
      failureLimit: 1
      successCondition: result[0] < 0.01
      provider:
        prometheus:
          address: http://prometheus.monitoring:9090
          query: |
            sum(rate(http_server_request_duration_seconds_count{service="orders-api",rollouts_pod_template_hash="{{args.canary-hash}}",http_response_status_code=~"5.."}[2m]))
            /
            sum(rate(http_server_request_duration_seconds_count{service="orders-api",rollouts_pod_template_hash="{{args.canary-hash}}"}[2m]))
  args:
    - name: canary-hash
```

⚠️ Передача `canary-hash` через `valueFrom: podTemplateHashValue: Latest` в шаге `analysis` и nginx-ingress как traffic router (ingress-nginx объявлен к retirement) — сверь с argo-rollouts.readthedocs.io; для новых кластеров предпочти Gateway API plugin. Имя метрики — по OTel semantic conventions для ASP.NET Core (`http.server.request.duration`), экспорт в Prometheus превращает точки в `_`.

### Feature flags: `Microsoft.FeatureManagement`

```json
// appsettings.json
{
  "feature_management": {
    "feature_flags": [
      {
        "id": "NewPricingEngine",
        "enabled": true,
        "conditions": {
          "client_filters": [
            {
              "name": "Microsoft.Targeting",
              "parameters": {
                "Audience": {
                  "Users": [ "qa@acme.dev" ],
                  "Groups": [ { "Name": "beta-tenants", "RolloutPercentage": 50 } ],
                  "DefaultRolloutPercentage": 5
                }
              }
            }
          ]
        }
      },
      { "id": "RecommendationsWidget", "enabled": true }
    ]
  }
}
```

```csharp
builder.Services.AddFeatureManagement()
    .WithTargeting<HttpContextTargetingContextAccessor>();   // кто «пользователь»

public sealed class HttpContextTargetingContextAccessor(IHttpContextAccessor http) : ITargetingContextAccessor
{
    public ValueTask<TargetingContext> GetContextAsync()
    {
        var user = http.HttpContext?.User;
        return ValueTask.FromResult(new TargetingContext
        {
            UserId = user?.FindFirst("sub")?.Value ?? "anonymous",
            Groups = user?.FindAll("tenant").Select(c => c.Value).ToArray() ?? []
        });
    }
}

// kill switch на endpoint
app.MapGet("/recommendations", GetRecommendations)
   .WithFeatureGate("RecommendationsWidget");  // ⚠️ метод для Minimal API — в Microsoft.FeatureManagement.AspNetCore 4.x
```

Схема `feature_management` (snake_case) — схема Microsoft Feature Flag (v4+), старая `FeatureManagement` тоже поддерживается. В проде флаги хранят в **Azure App Configuration** с refresh, чтобы переключать без рестарта.

### OpenFeature — когда нужен vendor-neutral API

```csharp
using OpenFeature;
using OpenFeature.Model;

await Api.Instance.SetProviderAsync(new FlagdProvider());   // пакет OpenFeature.Contrib.Providers.Flagd ⚠️
var client = Api.Instance.GetClient("orders-api");

var ctx = EvaluationContext.Builder()
    .SetTargetingKey(userId)
    .Set("tenant", tenantId)
    .Build();

bool useNew = await client.GetBooleanValueAsync("new-pricing-engine", false, ctx);
```

Выбор: внутри Azure/.NET-экосистемы — `Microsoft.FeatureManagement` + App Configuration; если флаги общие для .NET-бэка и Nuxt-фронта или планируется смена вендора — OpenFeature (есть JS SDK) поверх провайдера. ⚠️ Наличие официального OpenFeature-провайдера для Microsoft.FeatureManagement / App Configuration проверь на openfeature.dev/ecosystem.

### App Service slots: swap с warm-up

```bash
# 1. деплой в слот staging (урок 3) → 2. warm-up → 3. swap с preview
az webapp deployment slot swap -g rg-sitehub-prod -n sitehub-public \
  --slot staging --target-slot production --action preview
curl -fsS https://sitehub-public-staging.azurewebsites.net/health/ready
az webapp deployment slot swap -g rg-sitehub-prod -n sitehub-public \
  --slot staging --target-slot production --action swap
# откат = swap обратно
```

App settings для warm-up (применяются при swap):

```text
WEBSITE_SWAP_WARMUP_PING_PATH=/health/ready
WEBSITE_SWAP_WARMUP_PING_STATUSES=200
```

Для Umbraco: slot-sticky настройки (`slotSetting: true`) — всё, что указывает на окружение (Examine, server role, `UMBRACO__CMS__Global__MainDomLock`), а строка подключения к **одной** prod-БД для обоих слотов означает, что миграции Umbraco должны быть обратно совместимыми ⚠️ (уточни поведение unattended upgrade при swap в [[Azure для архитектора — курс/00 — Оглавление|Azure-курсе]], урок 2).

## Грабли

> [!warning] Схема БД ломает откат
> Blue/green и canary означают, что старая и новая версия одновременно работают с одной БД. Миграция `DROP COLUMN` в том же релизе делает откат невозможным. Expand → migrate → contract.

> [!warning] Canary без sticky routing
> Пользователь прыгает между v1 и v2 на каждом запросе — ломаются сессии, кэши, UX. Нужна консистентность (header/cookie-based routing или targeting по userId).

> [!warning] Флаги в `IOptions` без refresh
> Значение прочитано при старте — «переключение» требует рестарта. Используй `IFeatureManager` / `IVariantFeatureManager` + провайдер с refresh.

> [!warning] Swap без warm-up
> Холодный .NET + Umbraco (кэш контента, Examine) отвечает секундами; после swap пользователи получают таймауты. Warm-up path обязателен.

> [!warning] Analysis по «зелёным» метрикам
> Ошибки, замаскированные retry/fallback, не видны в 5xx. Анализируй и latency, и бизнес-метрику (заказы/мин), см. [[13 — Observability и OpenTelemetry для отказов]].

## 💡 Архитектор-угол

Выбор стратегии выката — это функция трёх вещей: **трафик** (хватит ли для статистики), **совместимость данных** (можно ли двум версиям жить на одной БД) и **стоимость отката**. Для агентства с Umbraco-сайтами реалистичная зрелость: слоты + warm-up + smoke tests + flags для рискованных фич; canary с автоматическим анализом — для продуктовых сервисов с трафиком. Флаги — это долг: в ADR зафиксируй типы флагов, владельцев, срок жизни release-флагов и где они хранятся.

## Самопроверка

> [!question]- Почему canary бессмысленен для сайта на 1 rps?
> Доля 5% даёт единицы запросов в минуту — метрики шумят, анализ не отличит регрессию от случайности. Лучше blue/green + smoke + flags.

> [!question]- Чем release toggle отличается от permission toggle?
> Release — временный, прячет незаконченное, удаляется после релиза. Permission — постоянная продуктовая конфигурация (тариф, тенант).

> [!question]- Что делает swap with preview?
> Применяет sticky-настройки целевого слота к исходному и перезапускает его, давая проверить; затем завершает swap или отменяет.

> [!question]- Почему миграции БД — главный риск blue/green?
> Обе версии работают с одной схемой; несовместимое изменение ломает либо старую версию, либо откат.

> [!question]- Когда выбрать OpenFeature вместо `Microsoft.FeatureManagement`?
> Когда флаги общие для разных стеков (.NET + JS), нужен vendor-neutral API или вероятна смена провайдера.

## Задание

- [ ] Перевести `Orders.Api` в kind-кластере на Argo Rollouts с canary 5 → 25 → 50 → 100 и AnalysisTemplate по error rate.
- [ ] Выкатить версию со встроенным `?fail=0.05` (5% ошибок) и убедиться, что rollout автоматически абортится.
- [ ] Включить `NewPricingEngine` через Targeting для группы `beta-tenants` 50%.
- [ ] SiteHub: настроить slot `staging`, warm-up path, swap with preview; сделать откат swap'ом и замерить время.
