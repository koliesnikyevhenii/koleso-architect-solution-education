[[02 — RabbitMQ глубже|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Azure Service Bus]]

# Урок 3 — Kafka для .NET-архитектора

> [!summary] Коротко
> Kafka — не очередь, а **распределённый, реплицированный, append-only лог**. Топик делится на **partitions**; порядок гарантирован только внутри partition; параллелизм потребления ограничен числом partitions; брокер не удаляет сообщения после чтения — потребитель хранит свой **offset**. Отсюда всё остальное: consumer groups, rebalance, retention vs **compaction**, replay. В .NET клиент один — `Confluent.Kafka` (обёртка над librdkafka). С Kafka 4.0 ZooKeeper больше нет (только KRaft), а с 4.2 появились production-ready **share groups** («очереди в Kafka»).

## Цель

Понимать модель лога настолько, чтобы правильно выбрать число partitions и ключ, настроить producer/consumer под нужные гарантии и не устроить rebalance storm.

## Термины

- **Topic / partition / offset** — именованный лог / его шард / позиция записи в шарде.
- **Replication factor, ISR** — число копий partition / набор синхронных реплик.
- **`acks=all` + `min.insync.replicas`** — запись подтверждается, когда её получили минимум N синхронных реплик.
- **Idempotent producer** — брокер отбрасывает дубли повторной отправки (PID + sequence number).
- **Consumer group** — потребители с общим `group.id` делят partitions: одна partition → один consumer группы.
- **Rebalance** — перераспределение partitions при изменении состава группы.
- **Commit offset** — сохранение позиции группы (в топике `__consumer_offsets`).
- **Retention / compaction** — удаление старых сегментов по времени/размеру / сохранение только последнего значения по ключу.
- **Share group** (KIP-932) — группа, где записи раздаются потребителям по одной с per-record ack, без привязки partition → consumer.

## Теория

### Модель

```mermaid
flowchart LR
    P1[Orders.Relay<br/>key=orderId] -->|hash(key) % 6| T
    subgraph T[topic orders.v1 — 6 partitions, RF=3]
      p0[p0] 
      p1[p1]
      p2[p2]
      p3[p3]
      p4[p4]
      p5[p5]
    end
    subgraph G1[group analytics — 3 инстанса]
      c1[c1: p0,p1]
      c2[c2: p2,p3]
      c3[c3: p4,p5]
    end
    subgraph G2[group shipping — 1 инстанс]
      s1[s1: p0..p5]
    end
    T --> G1
    T --> G2
```

- Каждая группа читает топик **независимо** со своими offsets — это и есть pub/sub без копирования данных.
- В группе не может быть активных consumer'ов больше, чем partitions: 6 partitions + 8 инстансов = 2 простаивают.
- Partitions можно добавить, но **нельзя убрать**, а добавление меняет `hash(key) % N` → порядок по ключу ломается на переходе. Число partitions выбирается с запасом заранее.

### Гарантии producer'а

| Настройка | Эффект |
|---|---|
| `acks=all` | Ждать все ISR |
| `min.insync.replicas=2` (на топике, RF=3) | Писать, только если живы ≥ 2 реплики; иначе ошибка, а не тихая потеря |
| `enable.idempotence=true` (дефолт в librdkafka 2.x ⚠️) | Повторы producer'а не создают дублей и не ломают порядок |
| `linger.ms`, `batch.size`, `compression.type=zstd` | Throughput ценой латентности |
| Transactions (`transactional.id`) | Атомарная запись в несколько partitions + commit offsets (read-process-write) |

### Гарантии consumer'а и offsets

- Авто-commit (`enable.auto.commit=true`) коммитит **периодически в фоне** — после падения часть сообщений либо повторится, либо (если commit ушёл раньше обработки) потеряется.
- Архитекторский дефолт: `EnableAutoCommit = true` + `EnableAutoOffsetStore = false` и явный `StoreOffset` **после** обработки — at-least-once без синхронного commit на каждое сообщение. Или ручной `Commit` батчами.
- **Exactly-once** в Kafka — только внутри Kafka (read → process → write в другой топик в транзакции). Как только побочный эффект во внешней БД — это at-least-once + идемпотентность (урок 6).

### Rebalance

- Classic protocol: «stop-the-world» — при входе/выходе инстанса вся группа отдаёт partitions. Лечилось `CooperativeSticky` assignor + static membership (`group.instance.id`).
- **Новый consumer group protocol (KIP-848)** — GA в Kafka 4.0: инкрементальный, координируется брокером (`group.protocol=consumer`). Поддержку в librdkafka/Confluent.Kafka проверь по версии ⚠️.
- Долгая обработка > `max.poll.interval.ms` → consumer выкинут из группы → rebalance → его partitions обработаются повторно. Тяжёлую работу — в отдельный пайплайн (Channels) с контролем offset.

### Retention vs compaction

| | `cleanup.policy=delete` | `cleanup.policy=compact` |
|---|---|---|
| Хранит | Всё за N дней/байт | Последнее значение по ключу (+ tombstone `null` для удаления) |
| Для чего | События, телеметрия, аудит | Состояние: справочники, «текущий статус устройства», CDC-таблицы |
| Replay | За окно retention | Полное текущее состояние с нуля |

### Share groups (Queues for Kafka)

С Kafka 4.2 share groups — production-ready: потребители берут записи по одной, ack/release/reject per record, счётчик попыток доставки. Это закрывает кейс «work queue на Kafka», но **без порядка по ключу** и (на момент проверки) без exactly-once. Клиентская поддержка в .NET — проверь отдельно ⚠️.

## Практика

Producer (`Confluent.Kafka` 2.x):

```csharp
var producerConfig = new ProducerConfig
{
    BootstrapServers = "localhost:9092",
    Acks = Acks.All,
    EnableIdempotence = true,
    LingerMs = 5,
    CompressionType = CompressionType.Zstd,
    ClientId = "orders-relay"
};

using var producer = new ProducerBuilder<string, byte[]>(producerConfig).Build();

var msg = new Message<string, byte[]>
{
    Key = evt.OrderId.ToString(),                 // порядок по заказу
    Value = JsonSerializer.SerializeToUtf8Bytes(evt),
    Headers = new Headers
    {
        { "ce_id", Encoding.UTF8.GetBytes(evt.EventId.ToString()) },
        { "ce_type", "com.eventlab.order.placed.v1"u8.ToArray() }
    }
};

DeliveryResult<string, byte[]> dr = await producer.ProduceAsync("orders.v1", msg, ct);
// dr.Status == PersistenceStatus.Persisted → можно пометить outbox-строку отправленной
```

Consumer с явным store offset (at-least-once):

```csharp
var consumerConfig = new ConsumerConfig
{
    BootstrapServers = "localhost:9092",
    GroupId = "analytics",
    GroupInstanceId = Environment.MachineName,          // static membership
    AutoOffsetReset = AutoOffsetReset.Earliest,
    EnableAutoCommit = true,
    EnableAutoOffsetStore = false,                      // offset сохраняем сами после обработки
    PartitionAssignmentStrategy = PartitionAssignmentStrategy.CooperativeSticky,
    MaxPollIntervalMs = 300_000
};

using var consumer = new ConsumerBuilder<string, byte[]>(consumerConfig)
    .SetPartitionsAssignedHandler((c, parts) => log.LogInformation("Assigned {P}", parts))
    .SetPartitionsRevokedHandler((c, parts) => log.LogInformation("Revoked {P}", parts))
    .Build();

consumer.Subscribe("orders.v1");
while (!ct.IsCancellationRequested)
{
    var cr = consumer.Consume(ct);
    await handler.HandleAsync(cr.Message, ct);   // идемпотентно (inbox, урок 6)
    consumer.StoreOffset(cr);                    // фоновый auto-commit заберёт его
}
consumer.Close(); // корректно покинуть группу → быстрый rebalance
```

Compacted-топик для «последнего состояния устройства» (CLI в контейнере `apache/kafka`):

```bash
/opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create \
  --topic devices.state --partitions 6 --replication-factor 1 \
  --config cleanup.policy=compact --config min.compaction.lag.ms=60000
```

> [!note] Consume — синхронный
> `IConsumer.Consume` блокирующий; гоняйте его в `BackgroundService` в отдельном потоке (`Task.Run` / `LongRunning`), не в request-пути.

## Грабли

> [!warning] Ключ = null
> Без ключа записи раскладываются sticky-partitioner'ом по партициям — порядка по сущности нет. Для событий агрегата ключ обязателен.

> [!warning] Hot partition
> Ключ `tenantId` при одном огромном клиенте → одна partition на пределе, остальные пустые. Ключ — по сущности с высокой кардинальностью (`orderId`, `deviceId`).

> [!warning] Обработка дольше `max.poll.interval.ms`
> Consumer «живой», но выкинут из группы; его сообщения обрабатывает другой — дубли и ощущение «Kafka сходит с ума».

> [!warning] Kafka как база данных запросов
> Лог отлично хранит, но не ищет. Запросы — по проекциям в БД/Elasticsearch, а не `seek` по offset'ам.

## 💡 Архитектор-угол

Kafka — это **центральная нервная система данных**, а не «быстрый RabbitMQ». Её ценность: replay, много независимых потребителей, интеграция с аналитикой (Connect, CDC через Debezium, stream processing). Цена: эксплуатация кластера (или Confluent Cloud / Amazon MSK / Event Hubs Kafka endpoint), дисциплина ключей и схем, отсутствие per-message маршрутизации и DLQ «из коробки». Если в ADR нет слов «replay», «несколько независимых потребителей» или «поток в аналитику» — проверь, не хватит ли очереди.

## Самопроверка

> [!question]- Почему порядок в Kafka гарантирован только внутри partition?
> Partitions — независимые логи на разных брокерах; глобального порядка между ними нет. Порядок «по сущности» достигается ключом: все события одного ключа попадают в одну partition.

> [!question]- Что сломается при увеличении partitions с 6 до 12?
> Новые записи с тем же ключом могут попасть в другую partition; пока старые не дочитаны, порядок по ключу нарушается. Поэтому partitions закладывают с запасом.

> [!question]- Чем compaction отличается от retention?
> Retention удаляет старое по времени/размеру; compaction оставляет последнее значение для каждого ключа бессрочно — топик становится «таблицей» состояния.

> [!question]- Почему exactly-once Kafka не спасает запись в PostgreSQL?
> Транзакции Kafka атомарны только для операций внутри Kafka. Запись в внешнюю БД и commit offset — две системы; нужна идемпотентность или хранение offset в той же БД-транзакции.

> [!question]- Когда share groups лучше consumer groups?
> Для work-queue нагрузки, где порядок не важен, обработка неравномерна по времени, и нужно больше параллельных потребителей, чем partitions, плюс per-record ack.

## Задание

- [ ] Добавить в compose `apache/kafka` (KRaft, single node) и создать `orders.v1` (6 partitions) и `devices.state` (compacted).
- [ ] Реализовать `Orders.Relay` → `orders.v1` с ключом `orderId`, `acks=all`, idempotence.
- [ ] Поднять 3 инстанса `Analytics.Worker`; убить один — засечь время rebalance с eager и с cooperative-sticky.
- [ ] Сымитировать обработку 400 с > `max.poll.interval.ms` и найти дубли в логах.
- [ ] Перечитать топик новой группой `analytics-replay` с начала и построить агрегат заново.
