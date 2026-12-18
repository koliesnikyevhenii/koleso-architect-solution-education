[[12 — MQTT для IoT и мост в AMQP|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Выбор брокера и ADR]]

# Урок 13 — Observability событий

> [!summary] Коротко
> В синхронной системе трейс строится сам: HTTP-клиент передаёт `traceparent`, сервер продолжает. В событийной трейс **рвётся на каждом брокере**, если контекст не положить в заголовки сообщения и не достать на стороне consumer'а. Вторая особенность: главные метрики здесь — не latency запроса, а **consumer lag, возраст старейшего сообщения, end-to-end latency события, размер DLQ и rate повторов**. OpenTelemetry даёт стандарт (W3C Trace Context + messaging semantic conventions — на 2026-12 ещё в статусе *Development*), но половину инструментирования для брокеров .NET-инженер пишет или проверяет сам.

## Цель

Получить в Aspire Dashboard / Jaeger один трейс «HTTP POST /orders → outbox → relay → Kafka → Analytics» и «ESP32 → MQTT → RabbitMQ → Ingest → outbox → Kafka», и набор метрик/алертов, которые ловят деградацию событийного потока раньше пользователей.

## Термины

- **Context propagation** — перенос `traceparent`/`tracestate`/baggage через границу процесса.
- **Producer / consumer span kind** — виды span'ов для отправки и обработки сообщений.
- **Span link** — связь span'а с другим трейсом без отношения parent/child (батчи, outbox, fan-in).
- **Consumer lag** — сколько сообщений (или секунд) потребитель отстаёт от головы лога/очереди.
- **End-to-end latency** — `now - event.time` в момент обработки: сколько событие шло через систему.
- **Messaging semantic conventions** — имена атрибутов OTel: `messaging.system`, `messaging.destination.name`, `messaging.operation.type`, `messaging.consumer.group.name`, `messaging.message.id` ⚠️ (статус Development — имена могут меняться).

## Теория

### Как выглядит правильный трейс

```mermaid
sequenceDiagram
    participant API as Orders.Api
    participant DB as Outbox
    participant R as Relay
    participant K as Kafka
    participant A as Analytics
    Note over API: span: POST /orders (server)
    API->>DB: INSERT order + outbox(traceparent)
    Note over R: span: outbox publish (producer)<br/>link → trace POST /orders
    R->>K: produce, headers: traceparent
    Note over A: span: orders.v1 process (consumer)<br/>parent = producer span
    K->>A: consume
    A->>A: span: DB upsert (client)
```

Два выбора, которые надо сделать осознанно:

| Ситуация | Parent или link | Почему |
|---|---|---|
| 1 сообщение → 1 обработка | Parent (из заголовка) | Один непрерывный трейс — удобно |
| Outbox relay публикует пачку | Producer span на сообщение с **parent = сохранённый traceparent** или link | Иначе трейс API обрывается на `INSERT outbox` |
| Batch consume (100 сообщений) | Один process span + **links** на 100 контекстов | У span'а только один parent |
| Долгая сага (часы) | Links между шагами | Трейс на часы — плохо для хранения и UI |

### Метрики событийного потока

| Метрика | Источник | Алерт |
|---|---|---|
| **Consumer lag** (сообщения / секунды) | Kafka: `kafka-consumer-groups` / exporter; RabbitMQ: `messages_ready`; ASB: `ActiveMessages`; SQS: `ApproximateNumberOfMessagesVisible` | Lag растёт N минут подряд |
| **Возраст старейшего сообщения** | SQS: `ApproximateAgeOfOldestMessage`; своя метрика `now - event.time` | > SLO доставки |
| **End-to-end latency** (p50/p99) | Histogram в consumer'е: `now - ce.time` | p99 > SLO |
| **Processing duration / rate / errors** | OTel histogram на process span | RED по consumer'у |
| **Retry / redelivery rate** | Счётчик попыток, `redelivered` флаг | > X% |
| **DLQ size / age** | Брокер | > 0 для критичных |
| **Outbox backlog** | `SELECT count(*) WHERE published_at IS NULL` | Растёт → relay стоит |
| **Publish confirm failures** | Счётчик в publisher | > 0 |

Lag в сообщениях вводит в заблуждение (1000 сообщений — это 1 секунда или час?). Для SLO используйте **lag во времени** / end-to-end latency.

### Что уже инструментировано (проверь версии ⚠️)

| Библиотека | Трейсинг |
|---|---|
| `RabbitMQ.Client` 7.x | Встроенный `ActivitySource` (`RabbitMQ.Client.Publisher` / `.Subscriber`), propagation через заголовки; пакет `RabbitMQ.Client.OpenTelemetry` ⚠️ |
| `Confluent.Kafka` | Встроенного нет; contrib-инструментация `OpenTelemetry.Instrumentation.ConfluentKafka` (pre-release) или своя обёртка ⚠️ |
| `Azure.Messaging.ServiceBus` | `ActivitySource` `Azure.Messaging.ServiceBus.*`, включается флагом `Azure.Experimental.EnableActivitySource` ⚠️ |
| AWS SDK | Инструментация `OpenTelemetry.Instrumentation.AWS`; для SQS propagation через message attributes ⚠️ |
| MassTransit | `AddSource("MassTransit")` + метрики `AddMeter("MassTransit")` |

## Практика

Ручная propagation для Kafka (универсальный шаблон, работает для любого брокера с заголовками):

```csharp
public static class KafkaTracing
{
    public static readonly ActivitySource Source = new("EventLab.Messaging");
    private static readonly TextMapPropagator Propagator = Propagators.DefaultTextMapPropagator;

    public static Activity? StartProduce(string topic, Message<string, byte[]> msg, ActivityContext? parent = null)
    {
        var act = Source.StartActivity($"{topic} publish", ActivityKind.Producer,
                                       parent ?? Activity.Current?.Context ?? default);
        act?.SetTag("messaging.system", "kafka");
        act?.SetTag("messaging.destination.name", topic);
        act?.SetTag("messaging.operation.type", "send");
        act?.SetTag("messaging.kafka.message.key", msg.Key);

        msg.Headers ??= new Headers();
        Propagator.Inject(new PropagationContext(act?.Context ?? default, Baggage.Current), msg.Headers,
            static (h, key, value) => { h.Remove(key); h.Add(key, Encoding.UTF8.GetBytes(value)); });
        return act;
    }

    public static Activity? StartProcess(ConsumeResult<string, byte[]> cr, string group)
    {
        var ctx = Propagator.Extract(default, cr.Message.Headers,
            static (h, key) => h.TryGetLastBytes(key, out var v) ? [Encoding.UTF8.GetString(v)] : []);
        Baggage.Current = ctx.Baggage;

        var act = Source.StartActivity($"{cr.Topic} process", ActivityKind.Consumer, ctx.ActivityContext);
        act?.SetTag("messaging.system", "kafka");
        act?.SetTag("messaging.destination.name", cr.Topic);
        act?.SetTag("messaging.operation.type", "process");
        act?.SetTag("messaging.consumer.group.name", group);
        act?.SetTag("messaging.destination.partition.id", cr.Partition.Value.ToString());
        act?.SetTag("messaging.kafka.offset", cr.Offset.Value);
        return act;
    }
}
```

Relay восстанавливает контекст из outbox-строки — трейс API продолжается:

```csharp
var parent = ActivityContext.TryParse(m.TraceParent, null, out var pc) ? pc : (ActivityContext?)null;
using var act = KafkaTracing.StartProduce("orders.v1", kafkaMsg, parent);
await producer.ProduceAsync("orders.v1", kafkaMsg, ct);
```

End-to-end latency и lag как метрики OTel:

```csharp
private static readonly Meter Meter = new("EventLab.Messaging");
private static readonly Histogram<double> E2E =
    Meter.CreateHistogram<double>("eventlab.event.e2e_latency", unit: "s",
        description: "Time from event occurrence to processing");

// в обработчике
E2E.Record((DateTimeOffset.UtcNow - evt.OccurredAt).TotalSeconds,
    new("messaging.destination.name", cr.Topic), new("event.type", "OrderPlaced"));
```

Регистрация в Aspire / OTel SDK:

```csharp
builder.Services.AddOpenTelemetry()
    .WithTracing(t => t
        .AddSource("EventLab.Messaging", "MassTransit", "RabbitMQ.Client.*", "Azure.Messaging.ServiceBus.*")
        .AddAspNetCoreInstrumentation()
        .AddNpgsql())                                  // ⚠️ пакет Npgsql.OpenTelemetry
    .WithMetrics(m => m
        .AddMeter("EventLab.Messaging", "MassTransit")
        .AddRuntimeInstrumentation())
    .UseOtlpExporter();
```

Для MQTT-участка: ESP32 не шлёт `traceparent` (можно, в MQTT 5 user properties, но дорого) — трейс начинается на Ingest с **link** на `deviceId+seq` как атрибутами; e2e latency считается от `ts` устройства.

## Грабли

> [!warning] Трейс, который длится сутки
> Parent-связь через сагу или replay создаёт гигантские трейсы, которые backend режет или не показывает. Для асинхронных границ с большим разрывом во времени — links.

> [!warning] Lag в сообщениях без контекста
> «Lag 50 000» — норма для батчевого ETL и катастрофа для платежей. Алерт — на lag во времени или возраст старейшего сообщения относительно SLO.

> [!warning] High-cardinality атрибуты в метриках
> `orderId` или `messaging.message.id` как тег метрики взрывает хранилище. В span'ы — да, в метрики — нет.

> [!warning] Baggage с PII
> Baggage уходит во все заголовки всех сообщений, включая внешние системы. Никаких email/телефонов.

## 💡 Архитектор-угол

Для событийной системы SLO формулируются как **«событие X обработано потребителем Y за N секунд в 99% случаев»**, а не как latency API. Зафиксируй в стандарте: обязательный `traceparent` в каждом сообщении (часть конверта CloudEvents, урок 8), обязательные метрики (e2e latency, lag во времени, DLQ, outbox backlog) и дашборд потока на каждую интеграцию. Общая база — [[Observability]] и урок 13 [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience — курса]] (retry amplification, masked failures).

## Самопроверка

> [!question]- Почему трейс рвётся на брокере и как это исправить?
> Брокер не знает о трейсинге; контекст живёт в памяти процесса. Нужно инжектить `traceparent` в заголовки сообщения у producer'а и извлекать у consumer'а.

> [!question]- Когда использовать span link вместо parent?
> Batch consume (несколько родителей), fan-in, outbox relay с пачками, долгие саги и replay — когда отношение «один родитель» неверно или трейс стал бы слишком длинным.

> [!question]- Чем end-to-end latency лучше consumer lag для SLO?
> Она в секундах и отражает пользовательский опыт; lag в сообщениях зависит от скорости потока и ничего не говорит о времени.

> [!question]- Какие метрики покажут, что outbox relay завис?
> Рост outbox backlog и возраста старейшей неотправленной строки при нулевом publish rate.

> [!question]- Почему messaging semantic conventions — риск для дашбордов?
> Статус Development: имена атрибутов уже менялись между версиями; дашборды и алерты надо привязывать к своим стабильным именам или фиксировать версию конвенций.

## Задание

- [ ] Подключить OTel ко всем сервисам EventLab, экспорт в Aspire Dashboard.
- [ ] Реализовать propagation для Kafka (обёртка) и проверить встроенную для RabbitMQ.Client 7.
- [ ] Сохранить `traceparent` в outbox и получить сквозной трейс POST /orders → Analytics.
- [ ] Добавить метрики e2e latency, outbox backlog, DLQ size; сделать дашборд (Grafana или Aspire).
- [ ] Остановить Analytics на 5 минут — увидеть рост lag/e2e и восстановление.
