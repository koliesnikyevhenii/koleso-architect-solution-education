[[06 — Базы данных — RDS, Aurora, DynamoDB, ElastiCache|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Serverless .NET — Lambda, Native AOT, API Gateway]]

# Урок 7 — Интеграция: SQS, SNS, EventBridge, Step Functions, Kinesis

> [!summary] Коротко
> Пять инструментов, пять разных задач. **SQS** — очередь «один потребитель забирает работу» (буфер, сглаживание пиков, retry, DLQ). **SNS** — pub/sub fan-out «одно сообщение — многим» (push в SQS, Lambda, HTTP, email/SMS). **EventBridge** — шина событий с маршрутизацией по содержимому, схемами, архивом/replay, интеграциями SaaS и планировщиком. **Step Functions** — оркестрация многошаговых процессов с состоянием, retry и компенсациями (саги). **Kinesis Data Streams** — упорядоченный поток с replay для аналитики и высокого throughput. Экзамен проверяет, знаешь ли ты, какой из них «decouple», какой «fan-out», какой «order», какой «workflow».

**SAA-домены:** 2 (Resilient — слабая связанность, 26 %), 3 (High-Performing — потоки). **⏱️ 4 ч**

## Цель

- Выбирать инструмент интеграции по семантике (команда vs событие, порядок, fan-out, replay).
- Настраивать SQS правильно: visibility timeout, long polling, DLQ + redrive, FIFO и дедупликация.
- Построить в OrderFlow цепочку `OrderApi → SQS → InvoiceWorker` и `OrderPaid → EventBridge → подписчики`, процесс возврата — на Step Functions.

## Термины

- **Visibility timeout** — сколько сообщение невидимо после получения; не удалил за это время — вернётся в очередь.
- **Long polling** (`WaitTimeSeconds` до 20) — меньше пустых ответов и запросов (= денег).
- **DLQ / redrive policy** — после `maxReceiveCount` попыток сообщение уходит в DLQ; **DLQ redrive** — вернуть обратно после фикса.
- **FIFO queue** — строгий порядок внутри `MessageGroupId`, exactly-once processing в окне дедупликации 5 мин (`MessageDeduplicationId`).
- **Message filtering (SNS)** — подписчик получает только сообщения, подходящие под filter policy.
- **Event bus / rule / target** — шина EventBridge, правило с event pattern, цель (Lambda, SQS, Step Functions, API destination…).
- **EventBridge Pipes** — точка-точка source → filter → enrich → target без кода.
- **EventBridge Scheduler** — cron/one-time расписания на миллионы задач.
- **Standard vs Express workflow** — Step Functions: долгие (до 1 года), exactly-once, аудит / короткие (до 5 мин), высокочастотные, at-least-once.
- **Shard** — единица ёмкости Kinesis (1 МБ/с или 1 000 записей/с на вход); порядок — в пределах partition key.

## Теория

### Таблица выбора

| Нужно | Инструмент | Почему не соседний |
|---|---|---|
| Буфер работы для воркеров, сгладить пик | SQS Standard | SNS не хранит сообщения |
| Строгий порядок по заказу | SQS FIFO (`MessageGroupId = orderId`) | Standard — best-effort порядок |
| Одно событие → 5 разных систем | SNS → SQS на каждого (fan-out) или EventBridge | SQS — один потребитель на сообщение |
| Маршрутизация по полям события, много команд-потребителей, SaaS-события | EventBridge | SNS фильтрует только по атрибутам/телу проще ⚠️, нет архива/schema registry |
| Многошаговый процесс с компенсациями, ожиданием человека | Step Functions | хореография событиями плохо видна и отлаживается |
| Клики/телеметрия, 100k событий/с, replay, несколько аналитических потребителей | Kinesis Data Streams (или MSK для Kafka-экосистемы) | SQS не даёт replay и порядка на масштабе |
| Доставить поток в S3/Redshift/OpenSearch без кода | Data Firehose | — |
| Миграция с RabbitMQ/ActiveMQ без переписывания | Amazon MQ | — |

```mermaid
flowchart LR
    API[OrderApi] -- SendMessage --> Q[SQS orders-placed]
    Q --> W[InvoiceWorker Lambda]
    Q -. 5 неудач .-> DLQ[DLQ]
    API -- PutEvents OrderPaid --> EB[EventBridge bus orderflow]
    EB -- rule: detail-type=OrderPaid --> LOY[Loyalty SQS]
    EB -- rule: amount > 1000 --> FRAUD[Fraud check Lambda]
    EB -- rule: OrderRefundRequested --> SF[Step Functions Refund saga]
    SF --> PAY[Payment provider] & STOCK[Restock] & MAIL[Notify]
    EB -. archive .-> AR[(Archive / Replay)]
```

### SQS — правила, которые экономят инциденты

1. **Visibility timeout ≥ 6 × время обработки** для Lambda-триггера ⚠️ (рекомендация AWS — минимум 6× timeout функции), для воркеров — с запасом и с продлением (`ChangeMessageVisibility`) для долгих задач.
2. **DLQ всегда.** `maxReceiveCount` 3–5. Алерт на `ApproximateNumberOfMessagesVisible` DLQ > 0.
3. **At-least-once**: Standard-очередь может доставить дубликат → обработчик **идемпотентен** ([[Idempotency]], [[At-Least-Once Delivery]]).
4. **Partial batch failure** для Lambda: возвращай `batchItemFailures`, иначе один плохой месседж вернёт весь батч.
5. Лимиты: сообщение до 1 МиБ (лимит подняли с 256 КБ в 2025 ⚠️ — экзаменационные материалы могут ещё говорить 256 КБ; для больших — claim-check: payload в S3, в очереди ссылка), retention до 14 дней.
6. Отправка из транзакции БД — только через **[[Transactional Outbox]]**, иначе «заказ сохранён, сообщение потеряно» или наоборот.

### EventBridge

- Event pattern фильтрует по любому полю: префиксы, числовые диапазоны, `anything-but`, exists.
- **Cross-account**: шина в аккаунте-получателе разрешает `events:PutEvents` через resource policy — основа событийной интеграции между командами в landing zone.
- **Archive & replay** — переиграть события за период после бага в потребителе.
- **Schema Registry** — схемы событий, генерация классов (в т.ч. C#) ⚠️.
- Ограничение: задержка выше, чем у SQS/SNS (обычно сотни мс), есть квоты на PutEvents в регионе.

### Step Functions

Оркестрация как код на JSON/YAML (Amazon States Language, теперь и с **JSONata**-выражениями ⚠️). Состояния: Task, Choice, Parallel, Map (в т.ч. Distributed Map — миллионы элементов из S3), Wait, Pass, Fail/Succeed. **Retry** и **Catch** на каждом Task, **callback pattern** (`.waitForTaskToken`) — ждать внешнего события или человека. **SDK integrations** вызывают 200+ сервисов AWS без Lambda-прослойки. Это реализация паттерна [[Saga Pattern]] с центральным оркестратором и [[Durable Execution]] из коробки.

### Kinesis Data Streams — коротко для экзамена

Порядок в пределах shard (partition key), retention 24 ч–365 дней, несколько независимых потребителей (enhanced fan-out — выделенные 2 МБ/с на потребителя), режим **on-demand** без управления шардами. Hot shard — та же проблема, что с горячим ключом DynamoDB.

## Практика

Сначала — **AWS Message Processing Framework for .NET** (`AWS.Messaging`): публикация и обработка SQS/SNS/EventBridge с типизированными сообщениями, ретраями видимости и DI.

```csharp
// dotnet add package AWS.Messaging
builder.Services.AddAWSMessageBus(bus =>
{
    bus.AddSQSPublisher<OrderPlaced>(builder.Configuration["Queues:OrdersPlaced"], "OrderPlaced");
    bus.AddEventBridgePublisher<OrderPaid>(builder.Configuration["Buses:OrderFlowArn"], "OrderPaid"); // ⚠️ сверь сигнатуру
});

public sealed record OrderPlaced(Guid OrderId, decimal Amount, string Currency);

app.MapPost("/orders", async (CreateOrder cmd, OrdersDb db, IMessagePublisher publisher, CancellationToken ct) =>
{
    var order = Order.Create(cmd);
    db.Orders.Add(order);
    await db.SaveChangesAsync(ct);
    // Учебно — прямо после SaveChanges. В проде — outbox-релей публикует из таблицы outbox.
    await publisher.PublishAsync(new OrderPlaced(order.Id, order.Total, order.Currency), ct);
    return Results.Accepted($"/orders/{order.Id}", new { order.Id });
});
```

Обработчик (в долгоживущем воркере, например ECS-сервис):

```csharp
builder.Services.AddAWSMessageBus(bus =>
{
    bus.AddSQSPoller(builder.Configuration["Queues:OrdersPlaced"], o => o.MaxNumberOfConcurrentMessages = 10);
    bus.AddMessageHandler<OrderPlacedHandler, OrderPlaced>("OrderPlaced");
});

public sealed class OrderPlacedHandler(InvoiceGenerator gen, ILogger<OrderPlacedHandler> log) : IMessageHandler<OrderPlaced>
{
    public async Task<MessageProcessStatus> HandleAsync(MessageEnvelope<OrderPlaced> env, CancellationToken ct = default)
    {
        await gen.GenerateIfNotExistsAsync(env.Message.OrderId, ct); // идемпотентно: ключ S3 = orderId
        return MessageProcessStatus.Success();
    }
}
```

Если нужен «голый» SDK — long polling и удаление после успеха:

```csharp
var resp = await sqs.ReceiveMessageAsync(new ReceiveMessageRequest
{
    QueueUrl = queueUrl, MaxNumberOfMessages = 10, WaitTimeSeconds = 20,
    MessageSystemAttributeNames = ["ApproximateReceiveCount"] // ⚠️ в SDK v4 вместо AttributeNames
}, ct);
foreach (var m in resp.Messages ?? [])
{
    await HandleAsync(m, ct);
    await sqs.DeleteMessageAsync(queueUrl, m.ReceiptHandle, ct);
}
```

Очередь с DLQ в Terraform:

```hcl
resource "aws_sqs_queue" "orders_placed_dlq" {
  name                      = "orders-placed-dlq"
  message_retention_seconds = 1209600
}
resource "aws_sqs_queue" "orders_placed" {
  name                       = "orders-placed"
  visibility_timeout_seconds = 180   # 6 × таймаут Lambda 30 c
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({ deadLetterTargetArn = aws_sqs_queue.orders_placed_dlq.arn, maxReceiveCount = 5 })
}
```

Фрагмент саги возврата (ASL):

```json
{
  "StartAt": "RefundPayment",
  "States": {
    "RefundPayment": {
      "Type": "Task", "Resource": "arn:aws:states:::lambda:invoke",
      "Parameters": { "FunctionName": "refund-payment", "Payload.$": "$" },
      "Retry": [{ "ErrorEquals": ["States.TaskFailed"], "MaxAttempts": 3, "BackoffRate": 2, "IntervalSeconds": 2, "JitterStrategy": "FULL" }],
      "Catch": [{ "ErrorEquals": ["States.ALL"], "Next": "ManualReview" }],
      "Next": "Restock"
    },
    "Restock": { "Type": "Task", "Resource": "arn:aws:states:::dynamodb:updateItem", "Parameters": { "...": "..." }, "Next": "Notify" },
    "ManualReview": { "Type": "Task", "Resource": "arn:aws:states:::sqs:sendMessage.waitForTaskToken", "Parameters": { "QueueUrl": "…", "MessageBody": { "token.$": "$$.Task.Token" } }, "Next": "Notify" },
    "Notify": { "Type": "Task", "Resource": "arn:aws:states:::sns:publish", "Parameters": { "TopicArn": "…", "Message.$": "$.summary" }, "End": true }
  }
}
```

## Грабли

> [!warning] Visibility timeout меньше времени обработки
> Сообщение «возвращается» и обрабатывается вторым воркером параллельно → двойные счета. Симптом: `ApproximateReceiveCount > 1` без ошибок.

> [!warning] FIFO как «exactly once везде»
> Дедупликация FIFO действует 5 минут и только на отправке. Побочные эффекты обработчика всё равно должны быть идемпотентными. И FIFO-throughput ограничен (high-throughput mode поднимает лимит ⚠️).

> [!warning] Fan-out через одну SQS
> Две службы читают одну очередь → каждая видит ~половину сообщений. Fan-out — SNS/EventBridge → очередь на каждого подписчика.

> [!warning] Хореография без карты
> Десять сервисов реагируют на события друг друга, никто не знает полного процесса. Для бизнес-процессов с компенсациями — оркестрация (Step Functions), события — для уведомлений между контекстами.

## 💡 Архитектор-угол

Ключевое решение — **команды vs события** и **кто владеет контрактом**. Команды (сделай счёт) — в SQS очередь владельца-исполнителя. События (заказ оплачен) — в EventBridge-шину владельца-источника, подписчики приходят со своими правилами, без согласования с источником. Стандартизируй envelope (CloudEvents-подобный: `id`, `source`, `type`, `time`, `correlationId`, версия схемы) и правила эволюции схем — это стоит дешевле, чем любая конкретная технология. Сравни свой выбор с n8n/Temporal/Durable Functions в [[n8n и Workflow Orchestration — курс/00 — Оглавление|курсе n8n и Workflow Orchestration]].

## Самопроверка

> [!question]- Сайт принимает заказы, обработка платежа иногда занимает минуты, нагрузка пиковая. Как развязать?
> API кладёт команду в SQS и возвращает 202; воркеры (ASG/ECS/Lambda) масштабируются по глубине очереди. DLQ для неудачных.

> [!question]- Одно событие загрузки файла должно обработать 3 независимые системы. Решение?
> SNS-топик (или EventBridge-правила) с fan-out на 3 SQS-очереди — каждая система получает свою копию и обрабатывает в своём темпе.

> [!question]- Платёжные события одного клиента должны обрабатываться строго по порядку. Что выбрать?
> SQS FIFO с `MessageGroupId = customerId` (или Kinesis с partition key). Порядок гарантируется внутри группы, группы обрабатываются параллельно.

> [!question]- Сообщения с ошибками бесконечно возвращаются в очередь и тормозят обработку. Что настроить?
> Redrive policy с DLQ и `maxReceiveCount`; алерт на DLQ; после фикса — DLQ redrive в исходную очередь.

> [!question]- Многошаговый процесс с ожиданием одобрения менеджера до 7 дней и компенсациями. Инструмент?
> Step Functions Standard workflow: callback pattern с task token для одобрения, Catch → компенсирующие шаги.

## Задание

- [ ] Создать `orders-placed` + DLQ, подключить `AWS.Messaging` publisher в OrderApi.
- [ ] Реализовать идемпотентную генерацию счёта (ключ S3 = `orderId`, проверка `HeadObject` или conditional write `If-None-Match` ⚠️ — S3 поддерживает conditional writes с 2024).
- [ ] Создать шину `orderflow`, правило `OrderPaid` → очередь `loyalty`, включить archive на 7 дней, проверить replay.
- [ ] Набросать Step Functions сагу возврата (Workflow Studio), запустить с ошибкой в `RefundPayment` и посмотреть Catch.
- [ ] Сломать обработчик (exception) и убедиться, что сообщение через 5 попыток оказалось в DLQ, а алерт сработал.
