[[03 — Kafka для .NET-архитектора|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — AWS SQS, SNS и EventBridge]]

# Урок 4 — Azure Service Bus

> [!summary] Коротко
> Azure Service Bus (ASB) — управляемый enterprise-брокер на AMQP 1.0: **queues** (point-to-point) и **topics + subscriptions** (pub/sub с SQL/correlation-фильтрами). Ключевые фичи, ради которых его выбирают: **sessions** (упорядоченная обработка по ключу + состояние сессии), встроенная **DLQ** на каждой сущности, **duplicate detection** по `MessageId`, peek-lock с `MaxDeliveryCount`, scheduled/deferred messages, транзакции. Для агентства, которое деплоит в Azure App Service, это самый короткий путь к надёжному messaging без эксплуатации кластера.

## Цель

Уметь спроектировать messaging на ASB: выбрать tier, настроить сущности под гарантии (sessions, dedup, DLQ), написать надёжный .NET-processor и понимать ограничения и цену.

## Термины

- **Namespace** — контейнер сущностей и единица масштабирования/биллинга (Basic / Standard / Premium).
- **Queue / Topic / Subscription** — очередь / pub-sub тема / «виртуальная очередь» подписчика с фильтром.
- **Peek-lock** — сообщение блокируется на `LockDuration`, затем `Complete` / `Abandon` / `DeadLetter` / `Defer`.
- **Receive-and-delete** — at-most-once режим.
- **MaxDeliveryCount** — после N неудачных доставок сообщение уходит в DLQ (по умолчанию 10).
- **Session** — группа сообщений с общим `SessionId`, обрабатываемая одним получателем по порядку; есть **session state**.
- **Duplicate detection** — брокер отбрасывает сообщения с повторным `MessageId` в окне.
- **Auto-forwarding** — пересылка из очереди/подписки в другую сущность.
- **Messaging Units (MU)** — выделенная мощность Premium.

## Теория

### Модель

```mermaid
flowchart LR
    API[Orders.Api] -->|MessageId=eventId<br/>SessionId=orderId| T[(topic: orders)]
    T -->|SQL filter: Total > 1000| S1[sub: fraud-check]
    T -->|Correlation filter: Subject='OrderPlaced'| S2[sub: shipping<br/>RequiresSession]
    T --> S3[sub: analytics]
    S1 --> DLQ1[[$DeadLetterQueue]]
    S2 --> DLQ2[[$DeadLetterQueue]]
    S2 --> W[Shipping worker<br/>SessionProcessor]
```

### Tiers (проверь актуальные лимиты перед ADR)

| | Basic | Standard | Premium |
|---|---|---|---|
| Topics/subscriptions | ❌ | ✅ | ✅ |
| Sessions, transactions, duplicate detection | ❌ | ✅ | ✅ |
| Макс. сообщение | 256 KB | 256 KB | 1 MB по умолчанию, до **100 MB** через AMQP (per entity) |
| Изоляция / предсказуемость | Shared | Shared, throttling | Выделенные MU, VNet/Private Endpoint, Geo-DR / geo-replication |
| Модель цены | За операции | Базовая плата + операции | За MU в час |

Для продакшен-систем клиентов с требованиями безопасности (Private Endpoint) — практически всегда **Premium**; для внутренних интеграций с малым трафиком — Standard.

### Sessions

- Сообщения с одним `SessionId` получает **один** session receiver одновременно и по порядку (FIFO в сессии).
- Разные сессии обрабатываются параллельно — это аналог partition key в Kafka, но гранулярный (миллионы сессий).
- **Session state** (`SetSessionStateAsync`) — до размера сообщения байт на сессию: можно хранить состояние маленького процесса (например, «какие шаги заказа уже пришли»).
- Сущность создаётся с `RequiresSession = true`, и тогда **каждое** сообщение обязано иметь `SessionId`.

### Duplicate detection

- Включается при создании сущности (**нельзя включить потом**), окно — от 20 секунд до 7 дней, по умолчанию 10 минут.
- Работает по `MessageId`: если издатель повторил отправку (таймаут, ретрай outbox'а), второй экземпляр тихо отбрасывается.
- Это защита **отправки**, а не обработки: consumer всё равно может получить сообщение дважды (lock истёк). Идемпотентный consumer остаётся обязательным.
- Большое окно снижает throughput — держите окно ≈ максимальное время ретраев издателя.

### Dead-lettering

Сообщение попадает в `<entity>/$DeadLetterQueue`, если: превышен `MaxDeliveryCount`; истёк TTL и включён `DeadLetteringOnMessageExpiration`; ошибка фильтра подписки (опция); consumer явно вызвал `DeadLetterMessageAsync(reason, description)`. DLQ не имеет TTL-очистки — за ней надо следить (урок 11).

## Практика

Создание сущностей (обычно — Bicep/Terraform, но `ServiceBusAdministrationClient` удобен для лабы):

```csharp
using Azure.Messaging.ServiceBus.Administration;

var admin = new ServiceBusAdministrationClient(connectionString);

await admin.CreateTopicAsync(new CreateTopicOptions("orders")
{
    RequiresDuplicateDetection = true,
    DuplicateDetectionHistoryTimeWindow = TimeSpan.FromMinutes(30)
});

await admin.CreateSubscriptionAsync(
    new CreateSubscriptionOptions("orders", "shipping")
    {
        RequiresSession = true,
        MaxDeliveryCount = 5,
        LockDuration = TimeSpan.FromSeconds(60),
        DeadLetteringOnMessageExpiration = true
    },
    new CreateRuleOptions("only-placed", new CorrelationRuleFilter { Subject = "OrderPlaced" }));
```

Отправка (`ServiceBusClient` — singleton, sender — переиспользуемый):

```csharp
builder.Services.AddAzureClients(b =>
{
    b.AddServiceBusClientWithNamespace("eventlab.servicebus.windows.net");
    b.UseCredential(new DefaultAzureCredential());   // Managed Identity вместо connection string
});

var sender = client.CreateSender("orders");
var message = new ServiceBusMessage(BinaryData.FromObjectAsJson(evt))
{
    MessageId = evt.EventId.ToString(),     // ключ duplicate detection
    SessionId = evt.OrderId.ToString(),     // порядок по заказу
    Subject = "OrderPlaced",
    ContentType = "application/json",
    ApplicationProperties = { ["schemaVersion"] = 1 }
};
await sender.SendMessageAsync(message, ct);
```

Session processor:

```csharp
var processor = client.CreateSessionProcessor("orders", "shipping", new ServiceBusSessionProcessorOptions
{
    MaxConcurrentSessions = 16,
    MaxConcurrentCallsPerSession = 1,      // порядок внутри сессии
    AutoCompleteMessages = false,
    SessionIdleTimeout = TimeSpan.FromSeconds(10)
});

processor.ProcessMessageAsync += async args =>
{
    try
    {
        var evt = args.Message.Body.ToObjectFromJson<OrderPlacedV1>();
        await shipping.HandleAsync(evt, args.CancellationToken);       // идемпотентно
        await args.CompleteMessageAsync(args.Message);
    }
    catch (ValidationException ex)   // не лечится ретраем → сразу в DLQ
    {
        await args.DeadLetterMessageAsync(args.Message, "ValidationFailed", ex.Message);
    }
    // прочие исключения → abandon по умолчанию → redelivery до MaxDeliveryCount
};
processor.ProcessErrorAsync += args =>
{
    logger.LogError(args.Exception, "ASB error {Source} {Entity}", args.ErrorSource, args.EntityPath);
    return Task.CompletedTask;
};
await processor.StartProcessingAsync(ct);
```

Чтение DLQ:

```csharp
var dlqReceiver = client.CreateReceiver("orders", "shipping",
    new ServiceBusReceiverOptions { SubQueue = SubQueue.DeadLetter });
foreach (var m in await dlqReceiver.PeekMessagesAsync(50))
    Console.WriteLine($"{m.MessageId} {m.DeadLetterReason} {m.DeadLetterErrorDescription}");
```

> [!tip] Локально
> Есть **Service Bus emulator** (docker-образ от Microsoft) для разработки — проверь текущие ограничения (нет части admin-операций, лимиты сущностей) ⚠️. Aspire умеет поднимать его через `AddAzureServiceBus(...).RunAsEmulator()` ⚠️.

## Грабли

> [!warning] Lock истёк во время обработки
> Обработка дольше `LockDuration` (макс. 5 мин) → сообщение доставят снова параллельно. Processor продлевает lock автоматически (`MaxAutoLockRenewalDuration`), но только пока процесс жив; длинные работы — разбивать.

> [!warning] Duplicate detection вместо идемпотентности
> Dedup ловит повторную *отправку* в окне, но не повторную *доставку* и не дубли с разными `MessageId`. Генерируйте `MessageId` из бизнес-ключа/eventId, а не `Guid.NewGuid()` при каждом ретрае.

> [!warning] Одна горячая сессия
> `SessionId = tenantId` при одном крупном клиенте сериализует всю его нагрузку в один поток. Ключ сессии — минимальная сущность, требующая порядка.

> [!warning] Забытая DLQ
> DLQ растёт молча и съедает квоту размера namespace. Метрика `DeadletteredMessages` + алерт обязательны.

## 💡 Архитектор-угол

ASB хорошо закрывает «enterprise-интеграцию» без своей эксплуатации: sessions + DLQ + dedup + транзакции + Managed Identity + Private Endpoint. Он плохо закрывает replay и аналитические потоки — для этого в Azure есть **Event Hubs** (в том числе с Kafka-протоколом). Типичная пара для клиентских проектов на Azure: **Service Bus для команд и бизнес-событий, Event Hubs для телеметрии**. Не путайте с Event Grid — это маршрутизатор уведомлений (push, webhook), а не очередь с хранением.

## Самопроверка

> [!question]- Чем session в ASB похожа на partition в Kafka и чем отличается?
> Обе дают порядок по ключу и параллелизм между ключами. Но сессий могут быть миллионы и они назначаются динамически, у сессии есть state; partitions фиксированы и назначаются группе.

> [!question]- Можно ли включить duplicate detection на существующей очереди?
> Нет, только при создании. Нужно пересоздать сущность (и мигрировать трафик).

> [!question]- Что отправить в DLQ сразу, не дожидаясь MaxDeliveryCount?
> Ошибки, которые не лечатся повтором: невалидная схема, нарушение бизнес-правила, неизвестный тип. Транзиентные ошибки — abandon и повтор.

> [!question]- Почему для клиентского проекта с требованием Private Endpoint выбирают Premium?
> VNet-интеграция / Private Endpoint, выделенные ресурсы и предсказуемая латентность, большие сообщения есть только в Premium.

> [!question]- Чем Service Bus отличается от Event Hubs и Event Grid?
> Service Bus — брокер сообщений с peek-lock и DLQ; Event Hubs — партиционированный лог для потоков (аналог Kafka); Event Grid — push-маршрутизация событий/уведомлений.

## Задание

- [ ] «Облачная ветка» EventLab: Service Bus emulator (или Standard namespace) с topic `orders` и подписками `shipping` (sessions) и `analytics`.
- [ ] Отправить 100 событий для 10 заказов вперемешку — проверить порядок внутри каждого заказа в shipping.
- [ ] Отправить одно событие дважды с одним `MessageId` — убедиться, что второе отброшено; затем с разными — увидеть дубль.
- [ ] Сделать consumer, бросающий исключение на «битом» заказе — найти сообщение в DLQ и прочитать `DeadLetterReason`.
- [ ] Записать в заметку лабы сравнение: ASB sessions vs Kafka key vs RabbitMQ SAC.
