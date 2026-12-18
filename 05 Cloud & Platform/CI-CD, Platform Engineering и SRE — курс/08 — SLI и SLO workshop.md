[[07 — IDP и golden paths — platform as product|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Error budgets и error budget policy]]

# Урок 8 — SLI и SLO workshop

> [!summary] Коротко
> **SLI** — число, которое показывает, хорошо ли пользователю (доля успешных и быстрых запросов). **SLO** — цель по этому числу за окно (99.5% за 28 дней). SLO — не про «у нас 99.99% uptime», а про **договорённость**: сколько ненадёжности мы готовы терпеть, чтобы выпускать фичи. Урок построен как воркшоп: от пользовательского пути — к SLI-формуле — к запросу в Prometheus/KQL — к цели.

## Цель

Уметь провести SLO-воркшоп для сервиса: выбрать user journeys, определить SLI (availability, latency, freshness, correctness), выбрать request- или window-based подход, инструментировать .NET-сервис и записать SLO в виде, пригодном для алертов (урок 9).

## Термины

- **SLI (Service Level Indicator)** — `good events / valid events`, всегда доля от 0 до 100%.
- **SLO (Service Level Objective)** — целевое значение SLI за окно (rolling 28/30 дней).
- **SLA** — внешнее контрактное обещание с санкциями; SLA ≤ SLO (SLO строже, чтобы был запас).
- **CUJ (Critical User Journey)** — путь пользователя, важный для бизнеса: «оформить заказ».
- **Valid events** — события, которые считаются вообще (без health checks, без 4xx от клиента).
- **Request-based SLI** — считаем запросы: `good / total`.
- **Window-based SLI** — считаем интервалы (минуты): «минута хорошая, если p95 < 300 мс».
- **SLI specification vs implementation** — что мы хотим мерить vs как реально мерим (LB-логи, метрики приложения, synthetic, RUM).

## Теория

### Четыре типа SLI

| Тип | Вопрос пользователя | Формула (пример для OrderFlow) |
|---|---|---|
| **Availability** | Ответило? | `POST /orders` не 5xx и не timeout / все `POST /orders` |
| **Latency** | Быстро? | `POST /orders` с длительностью < 800 мс / все успешные |
| **Freshness** | Данные свежие? | Заказы, статус которых обновлён < 60 с после события оплаты / все оплаченные |
| **Correctness** | Правильно? | Заказы без расхождения суммы с Payments (сверка) / все заказы |

Для pipeline-систем (Notifications, импорт) добавляется **throughput/coverage**: доля сообщений, обработанных за N минут.

### Где мерить

```mermaid
flowchart LR
    U[Пользователь] --> CDN[Front Door / CDN] --> LB[Ingress / Gateway YARP] --> APP[Orders.Api] --> DB[(DB)]
    RUM[RUM — браузер] -.-> U
    SYN[Synthetic probe] -.-> CDN
    LBM[Метрики LB/Gateway] -.-> LB
    APM[Метрики приложения OTel] -.-> APP
```

Чем ближе к пользователю — тем честнее (RUM видит и DNS, и CDN), но шумнее. **Практичный выбор**: метрики на **gateway** (YARP / ingress) для availability и latency + synthetic для «сервис вообще жив». Метрики самого приложения пропускают случаи, когда под упал и запрос до него не дошёл.

### Request-based vs window-based

- **Request-based** — точно отражает долю пострадавших пользователей; ночью при малом трафике 3 ошибки из 10 дают сильный всплеск — это честно.
- **Window-based** — устойчив к низкому трафику, понятнее бизнесу («99.9% минут были хорошими»), но минута с 1 ошибкой из 10 000 и с 10 000 из 10 000 весят одинаково.

Дефолт — **request-based**; window-based — для сервисов с очень неравномерным трафиком или для latency-перцентилей.

### Как выбрать цель

1. Посмотри **историю** за 4–8 недель: если реальный SLI 99.7%, ставить 99.99% бессмысленно — бюджет будет всегда исчерпан.
2. Спроси бизнес: что происходит при 1 сбое из 200? из 1000? Где начинают звонить клиенты?
3. Учитывай **зависимости**: SLO сервиса не может быть выше, чем произведение SLO его критических синхронных зависимостей (Orders 99.9% × Payments 99.9% ≈ 99.8%).
4. Начни с **достижимого** и ужесточай. Каждая «девятка» стоит примерно на порядок дороже.

| SLO | Бюджет за 30 дней |
|---|---|
| 99% | 7 ч 12 мин |
| 99.5% | 3 ч 36 мин |
| 99.9% | 43 мин |
| 99.95% | 21.6 мин |
| 99.99% | 4.3 мин |

### Latency: гистограммы, а не средние

Среднее скрывает хвост. Перцентили нельзя усреднять между подами. Поэтому SLI latency считают по **histogram buckets**: «доля запросов в бакетах ≤ 800 мс». Значит, **граница SLO должна совпадать с границей бакета** — иначе интерполяция даст неточность.

## Практика

### .NET: метрики под SLI

ASP.NET Core 8+ уже публикует `http.server.request.duration` (meter `Microsoft.AspNetCore.Hosting`). Для бизнес-SLI (freshness, correctness) — свои инструменты:

```csharp
using System.Diagnostics.Metrics;

public sealed class OrderSliMetrics
{
    public const string MeterName = "OrderFlow.Orders";
    private readonly Histogram<double> _statusLag;
    private readonly Counter<long> _reconciled;

    public OrderSliMetrics(IMeterFactory meterFactory)
    {
        var meter = meterFactory.Create(MeterName);
        _statusLag = meter.CreateHistogram<double>(
            "orderflow.order.status_lag", unit: "s",
            description: "Время от события оплаты до обновления статуса заказа",
            advice: new InstrumentAdvice<double> { HistogramBucketBoundaries = [1, 5, 15, 30, 60, 120, 300] });
        _reconciled = meter.CreateCounter<long>("orderflow.order.reconciled", description: "Сверка заказов с платежами");
    }

    public void StatusUpdated(TimeSpan lag) => _statusLag.Record(lag.TotalSeconds);
    public void Reconciled(bool matches) =>
        _reconciled.Add(1, new KeyValuePair<string, object?>("result", matches ? "match" : "mismatch"));
}
```

`InstrumentAdvice` появился в .NET 9 ⚠️; в .NET 8 бакеты задаются через OTel `AddView`:

```csharp
builder.Services.AddSingleton<OrderSliMetrics>();
builder.Services.AddOpenTelemetry()
    .WithMetrics(m => m
        .AddAspNetCoreInstrumentation()
        .AddMeter(OrderSliMetrics.MeterName)
        .AddView("http.server.request.duration",
            new ExplicitBucketHistogramConfiguration { Boundaries = [0.05, 0.1, 0.25, 0.5, 0.8, 1, 2.5, 5] })
        .AddOtlpExporter());
```

Граница `0.8` = SLO latency 800 мс.

### PromQL: availability и latency

```promql
# Availability SLI за 28 дней, только POST /orders, 5xx = плохо
1 - (
  sum(increase(http_server_request_duration_seconds_count{http_route="/orders", http_request_method="POST", http_response_status_code=~"5.."}[28d]))
  /
  sum(increase(http_server_request_duration_seconds_count{http_route="/orders", http_request_method="POST"}[28d]))
)

# Latency SLI: доля успешных запросов быстрее 800 мс
sum(increase(http_server_request_duration_seconds_bucket{http_route="/orders", http_request_method="POST", le="0.8", http_response_status_code!~"5.."}[28d]))
/
sum(increase(http_server_request_duration_seconds_count{http_route="/orders", http_request_method="POST", http_response_status_code!~"5.."}[28d]))
```

Имена метрик зависят от экспортёра (OTLP → Prometheus переводит точки в `_`, добавляет единицы) ⚠️ — проверь в `/metrics`.

### KQL (Application Insights)

```kusto
requests
| where timestamp > ago(28d) and name == "POST /orders"
| summarize total = count(),
            good = countif(toint(resultCode) < 500 and duration < 800)
| extend sli = todouble(good) / total
```

### SLO как код

```yaml
# Sloth ⚠️ (генерирует recording rules + multi-burn-rate алерты для Prometheus)
version: "prometheus/v1"
service: "orders-api"
slos:
  - name: "create-order-availability"
    objective: 99.5
    sli:
      events:
        error_query: sum(rate(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST",http_response_status_code=~"5.."}[{{.window}}]))
        total_query: sum(rate(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST"}[{{.window}}]))
    alerting: { name: OrdersAvailability, page_alert: { labels: { severity: page } }, ticket_alert: { labels: { severity: ticket } } }
```

Альтернатива — спецификация **OpenSLO** (vendor-neutral YAML, `kind: SLO`) ⚠️ — полезна как документ, но инструменты её поддерживают неравномерно.

## Грабли

> [!warning] 4xx в знаменателе как «плохие»
> Клиент шлёт невалидный JSON → 400 → SLO горит. 4xx (кроме 429 от твоего rate limiter и, возможно, 408) — исключай из valid events или считай хорошими.

> [!warning] Health checks в SLI
> `/healthz` каждые 5 секунд — 17 000 «успешных» запросов в сутки, размывающих реальные ошибки. Фильтруй по route.

> [!warning] SLO на всё подряд
> 40 SLO на сервис = никто не смотрит ни на один. 1–3 SLO на CUJ.

> [!warning] SLO = текущий uptime
> «У нас было 99.97%, поставим 99.97%» — и первый же нормальный релиз съест бюджет. Цель — то, что **нужно пользователю**, с запасом от SLA.

> [!warning] Граница latency между бакетами
> SLO 750 мс при бакетах 500/1000 = Prometheus интерполирует, SLI «плавает». Выравнивай бакеты под SLO.

## 💡 Архитектор-угол

SLO — инструмент **переговоров**, а не мониторинга. Архитектор приносит на воркшоп продакт-менеджера, а не только разработчиков: «согласен ли бизнес, что 1 из 200 оформлений заказа может упасть в месяц?». После этого SLO становится нефункциональным требованием, которое трассируется в архитектуру: 99.95% на синхронной цепочке из 4 сервисов недостижимо — значит, нужна асинхронность (outbox, очередь) или кэш/fallback из [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience-курса]]. SLO для агентства — ещё и инструмент продаж: «мы гарантируем 99.5% доступности публичного сайта и мерим это» звучит иначе, чем «у нас всё стабильно».

## Самопроверка

> [!question]- Почему SLI — это доля, а не «время ответа»?
> Доля `good/valid` сопоставима между сервисами, напрямую даёт error budget и не страдает от выбросов, как среднее. Latency превращается в долю через порог: «доля запросов < 800 мс».

> [!question]- Где мерить availability для `POST /orders` и почему не только в приложении?
> На gateway/ingress (+ synthetic): приложение не видит запросы, до него не дошедшие (под упал, OOM, ошибка маршрутизации).

> [!question]- Когда window-based SLI лучше request-based?
> Низкий/неравномерный трафик, где единичные ошибки дают огромные всплески; или когда бизнесу понятнее «доля хороших минут».

> [!question]- SLO Orders = 99.9%, синхронно зовёт Payments (99.9%) и Inventory (99.9%). Реалистично?
> Нет: ≈ 0.999³ ≈ 99.7% без учёта собственных ошибок. Нужны асинхронность, fallback или ослабление цели.

> [!question]- Почему границы гистограммы важны для latency SLO?
> SLI считается по бакету `le="0.8"`; если границы SLO нет среди бакетов, значение интерполируется и неточно.

## Задание

- [ ] Провести мини-воркшоп для OrderFlow: 2 CUJ («оформить заказ», «получить подтверждение»), для каждого — SLI-спецификация и реализация.
- [ ] Добавить `OrderSliMetrics` (freshness `status_lag` + correctness) и бакеты гистограммы под SLO.
- [ ] Написать PromQL (или KQL) запросы SLI и вывести их на Grafana-дашборд `orders-slo`.
- [ ] Зафиксировать SLO в `slo/orders-api.yaml` (Sloth или OpenSLO) в репозитории сервиса; ссылку добавить в `catalog-info.yaml` из урока 7.
