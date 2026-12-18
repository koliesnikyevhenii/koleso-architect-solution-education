[[08 — Serverless .NET — Lambda, Native AOT, API Gateway|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Security services — KMS, Secrets Manager, WAF, GuardDuty]]

# Урок 9 — Observability: CloudWatch, X-Ray, OpenTelemetry

> [!summary] Коротко
> На AWS три слоя наблюдаемости: **CloudWatch** (метрики, логи, алармы, дашборды, Logs Insights, Application Signals, Synthetics), **X-Ray** (распределённые трейсы и service map) и **CloudTrail** (аудит API-вызовов — «кто что сделал», не про производительность). Инструментировать .NET сегодня правильно через **OpenTelemetry**: X-Ray SDK и daemon с 25.02.2026 в maintenance mode, end of support — 25.02.2027. Сбор — **ADOT / CloudWatch Agent / OTel Collector**, экспорт в CloudWatch/X-Ray (или в Grafana/Datadog — код не меняется). Архитектор задаёт SLO, алармы по симптомам и стандарт корреляции через всю цепочку ALB → ECS → SQS → Lambda → Aurora.

**SAA-домены:** 2 (мониторинг для HA/авто-восстановления), 3 (метрики для масштабирования), 1 (CloudTrail, аудит). **⏱️ 3 ч**

## Цель

- Подключить OTel в OrderApi и InvoiceWorker с экспортом трейсов/метрик/логов в CloudWatch и X-Ray.
- Протащить trace context через SQS.
- Построить алармы по SLO (burn rate), composite alarms и дашборд.
- Знать для экзамена: CloudWatch vs CloudTrail vs Config, detailed monitoring, метрики памяти EC2.

## Термины

- **Metric / namespace / dimension** — числовой ряд / группа (`AWS/ECS`) / разрез (`ServiceName`).
- **Standard vs high-resolution metric** — 1 мин vs 1 с.
- **EMF (Embedded Metric Format)** — метрики, записанные как структурированный JSON-лог; CloudWatch извлекает их сам — дешевле `PutMetricData`.
- **Logs Insights** — язык запросов по логам; **Live Tail**; **metric filters** — метрика из логов.
- **Alarm / composite alarm / anomaly detection** — порог / логика AND-OR над алармами / динамическая полоса.
- **Application Signals** — APM-уровень CloudWatch: сервисы, SLO, RED-метрики из OTel-инструментирования ⚠️ (поддержка .NET — проверь матрицу).
- **Container Insights** — метрики ECS/EKS на уровне задач/подов.
- **Synthetics canaries** — скрипты, проверяющие endpoint снаружи по расписанию.
- **CloudTrail** — журнал API-вызовов (management events по умолчанию, data events — отдельно и платно).
- **AWS Config** — история конфигураций ресурсов и правила соответствия.
- **ADOT** — AWS Distro for OpenTelemetry (сборка Collector и SDK-расширений).

## Теория

### Кто за что

| Вопрос | Инструмент |
|---|---|
| Сервис медленный/падает? | CloudWatch Metrics + Alarms, Application Signals |
| Где именно в цепочке? | X-Ray traces / service map (через OTel) |
| Что в логах этого запроса? | CloudWatch Logs Insights по `traceId` |
| Кто удалил security group? | **CloudTrail** |
| Как выглядела конфигурация бакета вчера, соответствует ли она правилам? | **AWS Config** |
| Доступен ли сайт снаружи? | CloudWatch Synthetics, Route 53 health checks |

### Архитектура сбора

```mermaid
flowchart LR
    subgraph ECS task
      APP[OrderApi<br/>OpenTelemetry SDK] -- OTLP --> SC[ADOT / CW Agent<br/>sidecar]
    end
    subgraph Lambda
      FN[InvoiceWorker<br/>OTel SDK] -- OTLP --> LX[ADOT Lambda layer ⚠️]
    end
    SC --> XR[X-Ray / CloudWatch traces]
    SC --> CWM[CloudWatch Metrics]
    APP -- stdout JSON --> CWL[CloudWatch Logs]
    FN -- stdout JSON --> CWL
    XR & CWM & CWL --> AS[Application Signals / Dashboards / Alarms]
    AS --> SNS[SNS → PagerDuty / Slack]
```

Альтернатива без сайдкара — OTLP напрямую в CloudWatch OTLP endpoints (traces/logs) с SigV4 ⚠️ (появились в 2025; проверь поддержку метрик и регионов). Сайдкар даёт батчинг, tail sampling и независимость от бэкенда.

### Что мерить и на что алертить

- **RED** для сервисов (Rate, Errors, Duration p50/p95/p99), **USE** для ресурсов (Utilization, Saturation, Errors), для очередей — `ApproximateAgeOfOldestMessage` (лучше, чем глубина: показывает реальную задержку).
- Алармы по **симптомам пользователя** (ошибки 5xx ALB, p99 > SLO, возраст сообщения), а не по причинам (CPU 80 %). CPU — для масштабирования, не для будильника в 3 ночи.
- **SLO + burn rate**: «99.9 % запросов < 500 мс за 30 дней»; алерт, когда бюджет ошибок сгорает в 14× быстрее за 1 ч и в 6× за 6 ч ⚠️ (классика Google SRE). Application Signals умеет SLO нативно.
- **Composite alarm** — будить, только если `5xx-high AND latency-high`, подавить во время деплоя.

### Экзаменационные факты

- EC2 по умолчанию шлёт метрики раз в 5 мин; **detailed monitoring** — раз в 1 мин (платно).
- **Память и диск EC2 не видны** без CloudWatch Agent — частый вопрос.
- CloudTrail: включи **organization trail** в отдельный лог-аккаунт с S3 Object Lock (урок 14); data events S3/Lambda — по необходимости, они дорогие.
- Алармы умеют действия: SNS, Auto Scaling, **EC2 recover/reboot**, Systems Manager.

## Практика

OpenTelemetry в OrderApi (трейсы + метрики + логи, X-Ray-совместимые ID):

```csharp
// пакеты: OpenTelemetry.Extensions.Hosting, OpenTelemetry.Instrumentation.AspNetCore,
// OpenTelemetry.Instrumentation.Http, OpenTelemetry.Instrumentation.AWS, OpenTelemetry.Extensions.AWS,
// OpenTelemetry.Exporter.OpenTelemetryProtocol, Npgsql.OpenTelemetry
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;
using OpenTelemetry.Metrics;
using OpenTelemetry.Logs;

builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r
        .AddService("orderapi", serviceVersion: typeof(Program).Assembly.GetName().Version?.ToString())
        .AddAttributes([new("deployment.environment.name", builder.Environment.EnvironmentName)]))
    .WithTracing(t => t
        .AddXRayTraceId()                 // ID в формате X-Ray  ⚠️ имя метода из OpenTelemetry.Extensions.AWS
        .AddAspNetCoreInstrumentation(o => o.Filter = ctx => !ctx.Request.Path.StartsWithSegments("/health"))
        .AddHttpClientInstrumentation()
        .AddAWSInstrumentation()          // вызовы SDK: SQS, S3, DynamoDB
        .AddNpgsql()
        .AddSource("OrderFlow.*")
        .AddOtlpExporter())               // → сайдкар на localhost:4317
    .WithMetrics(m => m
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation()
        .AddRuntimeInstrumentation()
        .AddMeter("OrderFlow.Orders")
        .AddOtlpExporter());

builder.Logging.AddOpenTelemetry(o => { o.IncludeScopes = true; o.AddOtlpExporter(); });

Sdk.SetDefaultTextMapPropagator(new AWSXRayPropagator()); // ⚠️ или Composite(W3C + X-Ray) — смотри, что ждут соседние сервисы
```

Бизнес-метрика:

```csharp
public sealed class OrderMetrics(IMeterFactory factory)
{
    private readonly Counter<long> _placed = factory.Create("OrderFlow.Orders").CreateCounter<long>("orders.placed");
    private readonly Histogram<double> _amount = factory.Create("OrderFlow.Orders").CreateHistogram<double>("orders.amount", "EUR");

    public void Placed(Order o) { _placed.Add(1, new("currency", o.Currency)); _amount.Record((double)o.Total); }
}
```

Trace context через SQS: `AddAWSInstrumentation` пробрасывает контекст в атрибут `AWSTraceHeader` ⚠️; если используешь «голый» SDK или своё сообщение — положи `traceparent` в message attributes и в потребителе создай `Activity` с `ActivityContext` родителя (или span link для батчей — один батч Lambda содержит сообщения из разных трейсов, поэтому **links**, а не parent).

Logs Insights — найти медленные запросы и их trace id:

```
fields @timestamp, @message, traceId, http.route, duration_ms
| filter service = "orderapi" and duration_ms > 1000
| sort duration_ms desc
| limit 20
```

Аларм на возраст сообщений в очереди (Terraform):

```hcl
resource "aws_cloudwatch_metric_alarm" "orders_age" {
  alarm_name          = "orders-placed-oldest-age"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.orders_placed.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 300
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.oncall.arn]
}
```

## Грабли

> [!warning] Логи без retention
> Лог-группа по умолчанию хранит **вечно**. Через год логи стоят дороже приложения. Retention 14–30 дней + экспорт в S3 для долгого хранения.

> [!warning] Высокая кардинальность
> Измерение `userId` или `orderId` в метрике = тысячи кастомных метрик = большой счёт. ID — в трейсы и логи, в метрики — только низкокардинальные атрибуты.

> [!warning] Логирование тел запросов
> PII и секреты в CloudWatch Logs — инцидент. Используй data protection policies лог-групп (маскирование) ⚠️ и не логируй тела.

> [!warning] Новый проект на X-Ray SDK
> SDK в maintenance mode с 2026-02-25, поддержка заканчивается 2027-02-25. Только OpenTelemetry.

## 💡 Архитектор-угол

Наблюдаемость — это контракт платформы с командами: единый набор resource-атрибутов (`service.name`, `deployment.environment.name`, `team`), единый формат логов (JSON с `traceId`), обязательные RED-метрики, SLO на каждый пользовательский путь и правило «каждый аларм ведёт в runbook». Инструмент (CloudWatch, Grafana, Datadog) вторичен — OTel делает его заменяемым, это важный аргумент в ADR для мультиоблачного агентства. Концепции — в [[Observability]] и [[Distributed Systems Resilience — курс/13 — Observability и OpenTelemetry для отказов|уроке 13 курса Resilience]].

## Самопроверка

> [!question]- Нужно мониторить использование памяти на EC2 и алертить. Что сделать?
> Установить CloudWatch Agent (метрики памяти/диска не собираются по умолчанию), создать аларм на `mem_used_percent`.

> [!question]- Кто-то удалил продовый бакет. Где искать?
> CloudTrail (management event `DeleteBucket`: кто, откуда, когда). AWS Config покажет историю конфигурации; CloudWatch — нет.

> [!question]- Алерт CPU > 80 % будит дежурного каждую ночь при пакетной обработке, а пользователи не страдают. Как переделать?
> Алертить по симптомам (5xx, latency SLO, возраст очереди), CPU использовать для автоскейлинга; composite alarm для подавления шума.

> [!question]- Почему в батче SQS-сообщений в Lambda используют span links, а не parent?
> Сообщения батча принадлежат разным исходным трейсам; у span может быть только один родитель, links связывают обработку со всеми источниками.

> [!question]- Что выбрать для новых .NET-сервисов: X-Ray SDK или OpenTelemetry?
> OpenTelemetry (+ ADOT/Collector): X-Ray SDK в maintenance mode и теряет поддержку 25.02.2027; OTel ещё и вендор-нейтрален.

## Задание

- [ ] Подключить OTel в OrderApi (ECS + сайдкар CloudWatch Agent/ADOT) и InvoiceWorker (Lambda); увидеть единый трейс `POST /orders → SQS → Lambda → S3` в X-Ray/CloudWatch.
- [ ] Логи в JSON с `traceId`; retention 14 дней на все лог-группы (в Terraform).
- [ ] Алармы: ALB 5xx > 1 % за 5 мин, p95 `POST /orders` > 800 мс, возраст очереди > 5 мин, DLQ > 0 → SNS.
- [ ] Определить SLO для `POST /orders` (доступность и латентность) и записать в `docs/slo.md` вместе с бюджетом ошибок.
