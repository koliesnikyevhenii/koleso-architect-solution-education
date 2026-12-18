[[04 — Azure Service Bus|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Delivery semantics]]

# Урок 5 — AWS SQS, SNS и EventBridge

> [!summary] Коротко
> В AWS нет одного «брокера» — есть кубики. **SQS** — очередь (standard: at-least-once, без порядка, почти без лимитов; FIFO: порядок по `MessageGroupId` + дедупликация 5 минут). **SNS** — pub/sub fan-out с фильтрацией подписок. **EventBridge** — шина событий с правилами по содержимому, archive/replay, schema registry, **Pipes** (source → filter → enrich → target) и Scheduler. Классика: **SNS → SQS fan-out** для своих сервисов, **EventBridge** — для маршрутизации между доменами, аккаунтами и SaaS. Для Kafka-нагрузки — Amazon MSK, для RabbitMQ — Amazon MQ.

## Цель

Уметь собрать event-driven архитектуру из сервисов AWS (основное облако работодателя и израильского рынка), знать их гарантии и лимиты и не перепутать, где очередь, где шина, а где лог.

## Термины

- **Visibility timeout** — аналог lock: сообщение скрыто после `ReceiveMessage` (по умолчанию 30 с, максимум 12 ч).
- **Long polling** — `WaitTimeSeconds` до 20 с: меньше пустых ответов и денег.
- **Redrive policy / `maxReceiveCount`** — после N получений без удаления → DLQ; **DLQ redrive** — вернуть сообщения обратно.
- **MessageGroupId / MessageDeduplicationId** — ключ порядка / ключ дедупликации в FIFO.
- **Content-based deduplication** — дедуп по SHA-256 тела.
- **SNS subscription filter policy** — фильтр по атрибутам или телу сообщения.
- **Event bus / rule / event pattern / target** — шина EventBridge / правило / JSON-шаблон совпадения / куда доставить.
- **Archive & replay** — хранение событий шины и повторная доставка.
- **EventBridge Pipes** — точка-точка интеграция из источника (SQS, Kinesis, DynamoDB Streams, MSK…) с фильтрацией и обогащением.

## Теория

### Карта сервисов

```mermaid
flowchart LR
    OA[Orders.Api] -->|PutEvents| EB{{EventBridge<br/>bus: eventlab}}
    EB -->|rule: detail-type=OrderPlaced,<br/>detail.total > 1000| FR[SQS fraud-check]
    EB -->|rule: source=eventlab.orders| SN((SNS orders))
    SN --> Q1[SQS shipping.fifo?]
    SN --> Q2[SQS analytics]
    EB -->|archive| AR[(Archive 30d)]
    Q2 --> DLQ[SQS analytics-dlq]
    K[Kinesis / DynamoDB Stream] --> P[Pipe: filter → Lambda enrich] --> EB
```

### SQS standard vs FIFO (лимиты — проверены 2026-12-18)

| | Standard | FIFO (`.fifo`) |
|---|---|---|
| Доставка | At-least-once, возможны дубли | Exactly-once *processing* в окне дедупликации 5 мин |
| Порядок | Best-effort (нет гарантии) | Строгий внутри `MessageGroupId` |
| Throughput | Почти неограниченный | 300 TPS на API-действие на partition (3000 msg/s с batching); high-throughput mode — до 700k msg/s в крупных регионах |
| Размер сообщения | До **1 MiB** (с августа 2025; больше — Extended Client через S3) | То же |
| Retention | 4 дня по умолчанию, до 14 | То же |

> FIFO «exactly-once» — это дедупликация *отправки* + блокировка группы, пока сообщение в полёте. Если consumer упал после побочного эффекта, но до `DeleteMessage`, сообщение придёт снова. Идемпотентность нужна всё равно.

### SNS vs EventBridge

| | SNS | EventBridge |
|---|---|---|
| Модель | Topic → подписки | Bus → rules → targets |
| Фильтрация | Filter policy по атрибутам/телу | Event patterns по любому полю JSON (prefix, numeric, exists, anything-but…) |
| Цели | SQS, Lambda, HTTP, email/SMS, Firehose | 20+ сервисов AWS, API destinations (HTTP), другие шины/аккаунты |
| Хранение / replay | Нет (SNS FIFO — archive ⚠️) | Archive & replay |
| Латентность / throughput | Низкая, очень высокий throughput | Выше латентность, квоты PutEvents на регион |
| SaaS-события | Нет | Partner event sources |
| Когда | Быстрый fan-out внутри домена | Маршрутизация между доменами/аккаунтами, интеграции, «event backbone» |

### EventBridge Pipes и Scheduler

- **Pipes** заменяют «Lambda-клей»: SQS → (filter) → (enrichment: Lambda / Step Functions / API destination) → target (EventBridge, Step Functions, SQS…). Батчинг и ретраи — управляемые.
- **Scheduler** — отложенные и cron-задачи с миллионами расписаний: «отправить напоминание через 24 ч после OrderPlaced» без своей таблицы таймеров.

## Практика

Fan-out: SNS → SQS с фильтром (Terraform/CDK обычно, здесь — суть):

```json
// filter policy подписки analytics: только заказы в EUR и USD
{ "currency": ["EUR", "USD"] }
```

Публикация в SNS (AWS SDK for .NET, `AWSSDK.SimpleNotificationService`):

```csharp
var sns = new AmazonSimpleNotificationServiceClient(); // креды из профиля / IAM role
await sns.PublishAsync(new PublishRequest
{
    TopicArn = ordersTopicArn,
    Message = JsonSerializer.Serialize(evt),
    MessageAttributes = new Dictionary<string, MessageAttributeValue>
    {
        ["type"] = new() { DataType = "String", StringValue = "OrderPlaced.v1" },
        ["currency"] = new() { DataType = "String", StringValue = evt.Currency }
    }
}, ct);
```

SQS consumer как `BackgroundService` с long polling и явным удалением:

```csharp
public sealed class AnalyticsSqsWorker(IAmazonSQS sqs, IServiceScopeFactory scopes,
    ILogger<AnalyticsSqsWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            var resp = await sqs.ReceiveMessageAsync(new ReceiveMessageRequest
            {
                QueueUrl = QueueUrl,
                MaxNumberOfMessages = 10,
                WaitTimeSeconds = 20,           // long polling
                VisibilityTimeout = 60,
                MessageSystemAttributeNames = ["ApproximateReceiveCount"] // ⚠️ имя свойства в SDK v4
            }, ct);

            foreach (var m in resp.Messages ?? [])   // SDK v4: коллекции могут быть null ⚠️
            {
                try
                {
                    await using var scope = scopes.CreateAsyncScope();
                    var handler = scope.ServiceProvider.GetRequiredService<IOrderEventHandler>();
                    await handler.HandleAsync(Unwrap(m.Body), ct);   // идемпотентно по EventId
                    await sqs.DeleteMessageAsync(QueueUrl, m.ReceiptHandle, ct);
                }
                catch (Exception ex)
                {
                    // не удаляем → вернётся после visibility timeout → после maxReceiveCount в DLQ
                    log.LogWarning(ex, "Failed {Id}", m.MessageId);
                }
            }
        }
    }
}
```

> SNS → SQS кладёт в тело SQS **конверт SNS** (`Type`, `Message`, `MessageAttributes`), если не включён `RawMessageDelivery`. `Unwrap` — про это.

PutEvents в EventBridge и правило:

```csharp
await eventBridge.PutEventsAsync(new PutEventsRequest
{
    Entries =
    [
        new PutEventsRequestEntry
        {
            EventBusName = "eventlab",
            Source = "eventlab.orders",
            DetailType = "OrderPlaced",
            Detail = JsonSerializer.Serialize(evt),
            TraceHeader = Activity.Current?.Id  // ⚠️ поле для X-Ray trace header
        }
    ]
}, ct);
// Проверяй resp.FailedEntryCount — PutEvents частично успешен, не бросает исключение!
```

```json
{
  "source": ["eventlab.orders"],
  "detail-type": ["OrderPlaced"],
  "detail": { "total": [{ "numeric": [">", 1000] }] }
}
```

> [!tip] Высокоуровневый вариант
> **AWS Message Processing Framework for .NET** (`AWS.Messaging`) даёт publisher/handler-абстракцию над SQS/SNS/EventBridge в стиле MassTransit-lite — проверь статус и версию ⚠️. MassTransit тоже поддерживает транспорт Amazon SQS (урок 10). Локально — LocalStack.

## Грабли

> [!warning] Visibility timeout меньше времени обработки
> Сообщение становится видимым и обрабатывается параллельно вторым инстансом. Timeout ≥ 6× среднего времени обработки или продление (`ChangeMessageVisibility`).

> [!warning] PutEvents «успешен», а событий нет
> `PutEvents` возвращает 200 при частичных ошибках. Проверять `FailedEntryCount` и ретраить failed entries.

> [!warning] FIFO-группа = вся система
> Один `MessageGroupId` на всё — строгий порядок и throughput одного потока. Группа — по сущности.

> [!warning] Lambda + SQS без partial batch response
> Одна ошибка в батче из 10 → все 10 вернутся. Включить `ReportBatchItemFailures` и возвращать только упавшие id.

## 💡 Архитектор-угол

AWS-подход — **композиция управляемых примитивов**, а не один брокер. На ревью архитектуры в AWS спрашивай: (1) где *хранится* событие и сколько — SQS (14 дней), EventBridge archive, Kinesis/MSK; (2) кто владеет шиной — один «enterprise bus» или шина на домен с cross-account правилами; (3) как события попадают из БД — outbox + relay, или DynamoDB Streams → Pipes. Хорошее правило по умолчанию: **внутри домена — SNS+SQS, между доменами — EventBridge, потоки/аналитика — Kinesis или MSK**.

## Самопроверка

> [!question]- Чем FIFO-дедупликация SQS отличается от идемпотентного consumer'а?
> Дедупликация отбрасывает повторную *отправку* с тем же `MessageDeduplicationId` в течение 5 минут. Повторная *доставка* после падения consumer'а до `DeleteMessage` всё равно возможна.

> [!question]- Когда EventBridge, а когда SNS?
> SNS — быстрый fan-out с простыми фильтрами внутри домена. EventBridge — богатые правила по содержимому, межаккаунтная маршрутизация, SaaS-источники, archive & replay.

> [!question]- Почему SNS без SQS — плохая идея для сервисов?
> SNS не хранит сообщения: если HTTP/Lambda-подписчик недоступен, доставка ограничена политикой ретраев. SQS даёт буфер, DLQ и управление скоростью потребления.

> [!question]- Что делает EventBridge Pipes, чего нет у rule?
> Pipe — точка-точка из *источника с опросом* (SQS, Kinesis, DynamoDB Streams, MSK) с фильтром и шагом обогащения; rule — реакция на события, уже пришедшие в шину.

> [!question]- Как отложить событие на 24 часа?
> EventBridge Scheduler (one-time schedule), или SQS delay (только до 15 минут), или Step Functions Wait. Своя таблица таймеров — последний вариант.

## Задание

- [ ] «AWS-ветка» EventLab на LocalStack: шина `eventlab`, правило → SQS `fraud-check`, SNS `orders` → SQS `analytics` (+ DLQ `maxReceiveCount=3`).
- [ ] Реализовать `AnalyticsSqsWorker` с long polling; намеренно уронить обработку — увидеть сообщение в DLQ и сделать redrive.
- [ ] Сделать FIFO-очередь `shipping.fifo` с `MessageGroupId = orderId` и проверить порядок.
- [ ] Обработать частичный отказ `PutEvents`.
- [ ] Нарисовать (mermaid) AWS-вариант EventLab и сравнить с Azure-вариантом из урока 4.
