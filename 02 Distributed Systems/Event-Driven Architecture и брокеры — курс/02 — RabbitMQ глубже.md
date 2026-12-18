[[01 — События vs команды vs запросы|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Kafka для .NET-архитектора]]

# Урок 2 — RabbitMQ глубже

> [!summary] Коротко
> [[RabbitMQ — basic]] даёт модель «exchange → binding → queue → ack». Для продакшена нужно ещё четыре вещи: **publisher confirms** (издатель знает, что брокер *сохранил* сообщение), **quorum queues** (реплицированные очереди на Raft вместо classic), **prefetch** как реальный регулятор throughput и памяти consumer'а, и **streams** — лог внутри RabbitMQ, когда нужно перечитывание. Плюс топология: exchange-to-exchange, alternate exchange, DLX — то, что делает RabbitMQ «умным брокером».

## Цель

Сделать путь ESP32 → RabbitMQ → .NET из базовой заметки устойчивым к рестарту ноды, падению consumer'а и всплеску трафика — и понимать, когда RabbitMQ перестаёт быть правильным инструментом.

## Термины

- **Publisher confirms** — режим канала, в котором брокер подтверждает (`basic.ack`) или отвергает (`basic.nack`) каждое опубликованное сообщение.
- **Mandatory flag / basic.return** — если сообщение не попало ни в одну очередь, брокер вернёт его издателю.
- **Alternate exchange (AE)** — куда уходят немаршрутизируемые сообщения вместо потери.
- **Quorum queue** — очередь с репликацией через Raft на нечётное число нод; лидер + фолловеры.
- **Delivery limit** — число redelivery для quorum queue, после которого сообщение уходит в DLX или удаляется.
- **Stream** — append-only лог (`x-queue-type: stream`), неразрушающее чтение с offset.
- **Prefetch (QoS)** — сколько неподтверждённых сообщений брокер выдаёт consumer'у.
- **Single Active Consumer (SAC)** — из N consumer'ов очереди работает один, остальные — горячий резерв (сохраняет порядок).
- **Khepri** — новое Raft-хранилище метаданных RabbitMQ 4.x вместо Mnesia.

## Теория

### Где теряются сообщения

```mermaid
sequenceDiagram
    participant P as Publisher (.NET)
    participant X as Exchange
    participant Q as Quorum queue (3 ноды)
    participant C as Consumer
    P->>X: basic.publish (persistent, mandatory)
    alt нет подходящей очереди
        X-->>P: basic.return (или → alternate exchange)
    end
    X->>Q: route
    Q->>Q: Raft: запись на большинство нод
    Q-->>P: basic.ack (confirm) ✅ теперь «принято»
    Q->>C: deliver (до prefetch штук)
    C->>C: обработка + запись в БД
    C-->>Q: basic.ack ✅ теперь «обработано»
```

Три точки потерь и их лекарства:

| Где | Без защиты | Лекарство |
|---|---|---|
| Publisher → broker | Сеть порвалась после `publish` — издатель думает, что отправил | Publisher confirms + повтор (→ дубликаты → [[Idempotency]]) |
| Нет маршрута | Сообщение молча исчезает | `mandatory` + обработка return, или alternate exchange |
| Хранение | Classic queue на упавшей ноде | Quorum queue, `persistent` сообщения |
| Broker → consumer | `autoAck: true` + падение = потеря | Manual ack после коммита в БД ([[At-Least-Once Delivery]]) |

Confirm ≠ «обработано»: это только «брокер взял ответственность». Сквозная гарантия собирается outbox'ом на стороне издателя и идемпотентностью на стороне потребителя (урок 6).

### Classic vs Quorum vs Stream (RabbitMQ 4.x)

| | Classic | Quorum | Stream |
|---|---|---|---|
| Репликация | Нет (mirrored queues **удалены в 4.0**) | Raft, нечётное число реплик | Репликация лога |
| Чтение | Разрушающее | Разрушающее | Неразрушающее, с offset |
| Poison-защита | Нет | `delivery-limit` (в 4.x по умолчанию 20) | Нет — это лог |
| Приоритеты | Да | Да (с 4.x, упрощённые: normal/high) ⚠️ | Нет |
| Когда | Временные/эксклюзивные очереди, RPC-reply | **По умолчанию для бизнес-данных** | Replay, много читателей, большой объём, аудит |

Классика продакшена 2026: все durable-очереди — quorum; streams — там, где раньше хотели бы Kafka, но ставить её ради одного кейса дорого.

### Prefetch — регулятор, а не магия

- Prefetch = размер «конвейера» между брокером и consumer'ом. Мало (1) — consumer простаивает на каждом round-trip. Много (1000) — один consumer забирает всё, остальные голодают; при падении 1000 сообщений возвращаются в очередь; память процесса растёт.
- Ориентир: `prefetch ≈ throughput_одного_consumer'а × RTT × 2`, на практике 20–300. Для медленной обработки (секунды на сообщение) — 1–10.
- При параллельной обработке внутри consumer'а (`ConsumerDispatchConcurrency`) prefetch должен быть ≥ concurrency.

### Топология умного брокера

- **Exchange-to-exchange binding**: `telemetry` (topic) → `alerts` (headers) — переиспользование маршрутизации без копирования логики в код.
- **Alternate exchange** на главный exchange → очередь `unroutable` с алертом.
- **DLX** + `x-dead-letter-routing-key` — куда уходят rejected/expired/превысившие delivery limit сообщения (урок 11).
- **Policies** вместо аргументов в коде: TTL, max-length, DLX, delivery-limit задаются политикой по шаблону имени — меняются без передеплоя. Аргументы `x-queue-type` при этом остаются в декларации (тип очереди нельзя поменять политикой).

## Практика

Издатель с confirms на `RabbitMQ.Client` 7.x:

```csharp
using RabbitMQ.Client;
using RabbitMQ.Client.Exceptions;

var factory = new ConnectionFactory { HostName = "localhost", ClientProvidedName = "orders-relay" };
await using var connection = await factory.CreateConnectionAsync();

// ⚠️ 7.x: confirms включаются опциями канала; при tracking BasicPublishAsync
// ждёт ack брокера и бросает исключение при nack / return
var channelOpts = new CreateChannelOptions(
    publisherConfirmationsEnabled: true,
    publisherConfirmationTrackingEnabled: true);
await using var channel = await connection.CreateChannelAsync(channelOpts);

await channel.ExchangeDeclareAsync("orders", ExchangeType.Topic, durable: true,
    arguments: new Dictionary<string, object?> { ["alternate-exchange"] = "orders.unroutable" });

var props = new BasicProperties
{
    Persistent = true,
    MessageId = evt.EventId.ToString(),          // для дедупликации у потребителя
    ContentType = "application/json",
    Type = "OrderPlaced.v1",
    Headers = new Dictionary<string, object?> { ["traceparent"] = Activity.Current?.Id }
};

try
{
    await channel.BasicPublishAsync("orders", "order.placed", mandatory: true,
        basicProperties: props, body: JsonSerializer.SerializeToUtf8Bytes(evt));
}
catch (PublishException ex) // ⚠️ имя типа — по 7.x
{
    // nack или return: outbox-строка остаётся неотправленной, relay повторит
    logger.LogWarning(ex, "Publish not confirmed for {Id}", evt.EventId);
    throw;
}
```

Quorum queue + DLX + delivery limit + consumer с prefetch:

```csharp
await channel.QueueDeclareAsync("telemetry.ingest", durable: true, exclusive: false, autoDelete: false,
    arguments: new Dictionary<string, object?>
    {
        ["x-queue-type"] = "quorum",
        ["x-delivery-limit"] = 5,
        ["x-dead-letter-exchange"] = "telemetry.dlx",
        ["x-dead-letter-strategy"] = "at-least-once", // требует overflow reject-publish
        ["x-overflow"] = "reject-publish"
    });
await channel.QueueBindAsync("telemetry.ingest", "amq.topic", "sensors.#");
await channel.BasicQosAsync(prefetchSize: 0, prefetchCount: 50, global: false);
```

Stream для перечитывания телеметрии (AMQP-клиентом; для высокой нагрузки — `RabbitMQ.Stream.Client`):

```csharp
await channel.QueueDeclareAsync("telemetry.stream", durable: true, exclusive: false, autoDelete: false,
    arguments: new Dictionary<string, object?>
    {
        ["x-queue-type"] = "stream",
        ["x-max-age"] = "7D",
        ["x-stream-max-segment-size-bytes"] = 100_000_000
    });
await channel.BasicQosAsync(0, 100, false); // для stream prefetch обязателен
var consumer = new AsyncEventingBasicConsumer(channel);
consumer.ReceivedAsync += async (_, ea) =>
{
    await projector.ApplyAsync(ea.Body);
    await channel.BasicAckAsync(ea.DeliveryTag, multiple: false); // ack = кредит, не удаление
};
await channel.BasicConsumeAsync("telemetry.stream", autoAck: false,
    arguments: new Dictionary<string, object?> { ["x-stream-offset"] = "first" }, // или timestamp
    consumer: consumer);
```

## Грабли

> [!warning] Канал на каждое сообщение
> Открытие channel — сетевой round-trip. Каналы долгоживущие; конкурентная публикация в один канал без синхронизации — тоже ошибка. Пул каналов или канал на поток публикации.

> [!warning] Quorum queue на одной ноде в docker
> Работает, но не реплицирует — вы тестируете API, а не отказоустойчивость. Для урока 15 поднимите 3 ноды.

> [!warning] Бесконечная очередь
> Без `max-length`/`overflow` медленный consumer превращает RabbitMQ в базу данных, а ноду — в memory alarm, который блокирует **всех** издателей. Лимит + алерт на глубину.

> [!warning] Ack до коммита
> `BasicAckAsync` до `SaveChangesAsync` = at-most-once. Ack — последним действием.

## 💡 Архитектор-угол

RabbitMQ силён как **маршрутизатор задач и команд**: сложная маршрутизация, per-message ack, TTL, приоритеты, низкая латентность. Он слабее как **система записи событий**: streams помогают, но экосистема (connectors, stream processing, schema registry) у Kafka несравнимо богаче. Хорошее правило для ADR (урок 14): «RabbitMQ — для work queues и IoT-ingest; лог событий — Kafka (или RabbitMQ Streams, если объём мал и вторая платформа не окупается)».

## Самопроверка

> [!question]- Publisher получил confirm. Значит ли это, что сообщение обработано?
> Нет. Confirm означает, что брокер принял ответственность (для quorum — записал на большинство реплик). Обработка подтверждается consumer ack, и это отдельная граница.

> [!question]- Почему classic mirrored queues больше не вариант?
> Они удалены в RabbitMQ 4.0. Репликация — только quorum queues и streams.

> [!question]- Что произойдёт, если prefetch = 1000 и одна копия consumer'а падает?
> До 1000 неподтверждённых сообщений вернутся в очередь (redelivered = true), их получат другие consumer'ы — порядок нарушится, дубли возможны, а пока копия была жива, другие голодали.

> [!question]- Зачем quorum queue delivery limit?
> Защита от poison message: сообщение, которое роняет consumer, не будет крутиться бесконечно — после N попыток уйдёт в DLX.

> [!question]- Когда stream в RabbitMQ лучше отдельной Kafka?
> Когда нужен replay/fan-out для умеренного объёма, команда уже эксплуатирует RabbitMQ, и экосистема Kafka (Connect, Streams, registry) не нужна.

## Задание

- [ ] Перевести `telemetry.ingest` из базовой заметки на quorum queue с DLX и `x-delivery-limit = 5`.
- [ ] Добавить в `Orders.Relay` публикацию с confirms + `mandatory`, и alternate exchange `orders.unroutable`.
- [ ] Замерить throughput consumer'а при prefetch 1 / 10 / 50 / 500 (Devices.Sim шлёт 2000 msg/s); записать таблицу.
- [ ] Поднять 3-нодовый кластер в compose, убить лидера quorum queue под нагрузкой — убедиться, что confirms не теряются.
- [ ] Добавить `telemetry.stream` и проекцию, которая перечитывает последние 7 дней с `x-stream-offset = first`.
