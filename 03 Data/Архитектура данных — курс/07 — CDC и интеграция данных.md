[[06 — Индексы и планы запросов PostgreSQL|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Read models, CQRS-проекции и материализованные представления]]

# Урок 7 — CDC и интеграция данных

> [!summary] Коротко
> Любая производная копия — поиск, read model, кэш, аналитика, векторный индекс, другой сервис — должна получать изменения **надёжно и по порядку**. Dual write («пишем в БД и в брокер») расходится при первом сбое. Правильные варианты: **Transactional Outbox** (событие пишется в той же транзакции), **CDC** (изменения читаются из журнала БД — WAL через logical decoding) и их сочетание — **outbox + CDC** (Debezium читает таблицу outbox из WAL вместо polling). Чистый CDC доменных таблиц хорош для внутренних копий (поиск, аналитика), но публикует **внутреннюю схему** наружу — для контрактов между сервисами нужен outbox. ⏱️ ~2 ч.

## Цель

Выбирать между polling outbox, log-based outbox и CDC таблиц; поднять Debezium для PostgreSQL; написать идемпотентного .NET-потребителя и знать операционные риски (слоты, снапшоты, схема).

## Термины

- **Dual write** — запись в два хранилища из приложения без общей транзакции.
- **CDC (Change Data Capture)** — захват изменений строк (insert/update/delete) из журнала БД.
- **Logical decoding** — механизм PostgreSQL, декодирующий WAL в логические изменения через output plugin (`pgoutput` — встроенный).
- **Publication** — набор таблиц, изменения которых публикуются.
- **Replication slot** — курсор потребителя в WAL; держит WAL до подтверждения (урок 4).
- **Snapshot (initial load)** — начальная выгрузка существующих данных перед потоковой частью.
- **Debezium** — набор CDC-коннекторов для Kafka Connect (или Debezium Server без Kafka).
- **Outbox Event Router** — SMT (Single Message Transform) Debezium, превращающий строки outbox в события с нужным топиком и ключом.
- **REPLICA IDENTITY** — какие старые значения строки пишутся в WAL при UPDATE/DELETE (`DEFAULT` = PK, `FULL` = вся строка).
- **Tombstone** — сообщение с ключом и `null`-значением, сигнал удаления для compacted-топиков.

## Теория

### Четыре способа вынести изменения

| Способ | Как | Плюсы | Минусы |
|---|---|---|---|
| Dual write | `SaveChanges()` + `producer.Publish()` | Просто | Расхождение при сбое между записями; нет порядка |
| **Polling outbox** | Транзакция пишет `outbox_messages`; worker `SELECT ... FOR UPDATE SKIP LOCKED` → брокер ([[Transactional Outbox]]) | Нет инфраструктуры кроме БД; MassTransit/NServiceBus умеют из коробки | Нагрузка polling, задержка = интервал, порядок нужно продумать |
| **Log-based outbox** (outbox + CDC) | Та же таблица outbox, но читает Debezium из WAL | Низкая задержка, без polling, порядок по WAL | Kafka Connect / Debezium в эксплуатации |
| **CDC доменных таблиц** | Debezium публикует изменения `orders`, `customers` | Ноль изменений в коде, ловит и ручные правки, и миграции | Наружу уходит **внутренняя схема**; события «строка изменилась», а не «заказ оплачен» |

```mermaid
flowchart LR
    API[DataLab.Api] -->|одна транзакция| DB[(PostgreSQL<br/>orders + outbox)]
    DB -->|WAL / pgoutput| SLOT[Replication slot]
    SLOT --> DBZ[Debezium<br/>PostgresConnector]
    DBZ -->|Outbox Event Router:<br/>outbox.event.Order| K[(Kafka / Redpanda)]
    DBZ -->|CDC таблиц:<br/>datalab.public.products| K
    K --> P[DataLab.Projector<br/>read models]
    K --> ES[Поисковый индекс]
    K --> LAKE[Lakehouse / OLAP]
    K --> VEC[Векторный индекс RAG]
    K --> OTHER[Другие сервисы<br/>только outbox-топики]
```

### Правило выбора

- **Контракт с другими командами/сервисами** → outbox (доменные, версионируемые события; [[Event-Driven Architecture и брокеры — курс/01 — События vs команды vs запросы|события vs команды]]).
- **Своя производная копия** (поиск, аналитика, векторный индекс того же bounded context) → CDC таблиц допустим и удобен.
- **Нет Kafka и небольшой поток** → polling outbox; когда задержка/нагрузка станут проблемой — переключение на log-based outbox без изменения кода записи.

### Гарантии и их следствия

- **At-least-once**: после рестарта коннектор перечитывает с последнего подтверждённого offset → дубликаты. Потребители **идемпотентны** ([[Idempotency]], [[At-Least-Once Delivery]]).
- **Порядок**: WAL упорядочен, но в Kafka порядок есть только **внутри партиции** → ключ сообщения = id агрегата.
- **Транзакционность**: события одной транзакции приходят как отдельные сообщения; потребитель может увидеть «половину» транзакции между сообщениями. Для read models это обычно допустимо; если нет — группировать по `txId`.
- **Схема**: `ALTER TABLE` меняет формат CDC-сообщений; без schema registry и правил совместимости потребители ломаются.
- **Delete**: при `REPLICA IDENTITY DEFAULT` в delete-событии только PK; для «before»-образа при update — `FULL` (больше WAL).
- **TOAST**: большие неизменённые значения (`jsonb`, `text`) в update-событии могут прийти как placeholder (`__debezium_unavailable_value`), если нет `REPLICA IDENTITY FULL`.

### Операционные риски

- Слот держит WAL: коннектор лежит → диск primary растёт (урок 4). Мониторинг `pg_replication_slots` + `max_slot_wal_keep_size`.
- **Failover**: до PostgreSQL 17 логические слоты не переживали failover на реплику; в PG 17 появились failover-слоты (`failover = true` + синхронизация слотов на standby). ⚠️ в managed-сервисах поддержка зависит от провайдера.
- Initial snapshot большой таблицы — часы и нагрузка; планируй окно или incremental snapshot (сигнальная таблица Debezium).

## Практика

### Outbox-таблица в формате Debezium Outbox Event Router

```csharp
public sealed class OutboxMessage
{
    public Guid Id { get; set; } = Guid.CreateVersion7();
    public string AggregateType { get; set; } = "";   // → топик outbox.event.<AggregateType>
    public string AggregateId { get; set; } = "";     // → ключ сообщения (порядок по агрегату)
    public string Type { get; set; } = "";            // OrderPaid, OrderCancelled
    public string Payload { get; set; } = "";         // jsonb, версионируемый контракт
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
}

// в обработчике — одна транзакция с бизнес-изменением
order.MarkPaid(paymentId);
db.Outbox.Add(new OutboxMessage
{
    AggregateType = "Order", AggregateId = order.Id.ToString(), Type = "OrderPaid.v1",
    Payload = JsonSerializer.Serialize(new OrderPaidV1(order.Id, order.TenantId, order.Total, DateTime.UtcNow))
});
await db.SaveChangesAsync(ct);
```

Строки outbox можно удалять сразу или периодически — Debezium уже прочитал INSERT из WAL.

### Redpanda + Debezium Connect в DataLab

```yaml
  redpanda:
    image: docker.redpanda.com/redpandadata/redpanda:latest   # ⚠️ зафиксируй версию
    command: redpanda start --mode dev-container --kafka-addr 0.0.0.0:9092 --advertise-kafka-addr redpanda:9092
    ports: ["9092:9092"]
  connect:
    image: quay.io/debezium/connect:3.6      # ⚠️ проверь актуальный тег (3.6.x — стабильная на 2026-12-18)
    depends_on: [redpanda, pg]
    environment:
      BOOTSTRAP_SERVERS: redpanda:9092
      GROUP_ID: datalab-connect
      CONFIG_STORAGE_TOPIC: _connect_configs
      OFFSET_STORAGE_TOPIC: _connect_offsets
      STATUS_STORAGE_TOPIC: _connect_status
    ports: ["8083:8083"]
```

```json
{
  "name": "datalab-pg",
  "config": {
    "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
    "database.hostname": "pg", "database.port": "5432",
    "database.user": "postgres", "database.password": "secret", "database.dbname": "datalab",
    "topic.prefix": "datalab",
    "plugin.name": "pgoutput",
    "slot.name": "debezium_datalab",
    "publication.autocreate.mode": "filtered",
    "table.include.list": "public.outbox_messages,public.products",
    "transforms": "outbox",
    "transforms.outbox.type": "io.debezium.transforms.outbox.EventRouter",
    "transforms.outbox.predicate": "isOutbox",
    "transforms.outbox.table.field.event.key": "aggregate_id",
    "transforms.outbox.table.fields.additional.placement": "type:header:eventType",
    "transforms.outbox.route.by.field": "aggregate_type",
    "predicates": "isOutbox",
    "predicates.isOutbox.type": "org.apache.kafka.connect.transforms.predicates.TopicNameMatches",
    "predicates.isOutbox.pattern": "datalab.public.outbox_messages"
  }
}
```

```bash
curl -X POST -H "Content-Type: application/json" --data @connector.json http://localhost:8083/connectors
curl http://localhost:8083/connectors/datalab-pg/status
```

> ⚠️ Имена колонок outbox в snake_case (`aggregate_id`, `aggregate_type`) требуют явных `table.field.event.*`/`route.by.field` — дефолты Router рассчитаны на `aggregateid`/`aggregatetype`. Имена параметров сверь с debezium.io/documentation (outbox-event-router) для своей версии.

### Идемпотентный потребитель (.NET, Confluent.Kafka)

```csharp
public sealed class OrderEventsConsumer(IServiceScopeFactory scopes, ILogger<OrderEventsConsumer> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        var cfg = new ConsumerConfig
        {
            BootstrapServers = "localhost:9092", GroupId = "projector-orders",
            EnableAutoCommit = false, AutoOffsetReset = AutoOffsetReset.Earliest
        };
        using var consumer = new ConsumerBuilder<string, string>(cfg).Build();
        consumer.Subscribe("outbox.event.Order");

        while (!ct.IsCancellationRequested)
        {
            var msg = consumer.Consume(ct);
            var eventId = Encoding.UTF8.GetString(msg.Message.Headers.GetLastBytes("id"));
            await using var scope = scopes.CreateAsyncScope();
            var db = scope.ServiceProvider.GetRequiredService<ProjectionDb>();

            // inbox: уникальный ключ на event_id — повтор не применится дважды
            var inserted = await db.Database.ExecuteSqlInterpolatedAsync(
                $"INSERT INTO inbox (event_id, processed_at) VALUES ({eventId}, now()) ON CONFLICT DO NOTHING", ct);
            if (inserted == 1) await Apply(db, msg.Message, ct);   // в той же транзакции, что и inbox

            consumer.Commit(msg);
        }
    }
}
```

> ⚠️ Заголовок `id` выставляет Outbox Event Router по умолчанию (id строки outbox) — проверь в своей версии. Вставку в inbox и применение проекции оберни в одну транзакцию БД проекции.

### Альтернатива без Kafka

Npgsql умеет читать logical replication напрямую (`LogicalReplicationConnection` + `pgoutput`) — подходит для небольшого .NET-воркера, который сам ведёт слот. Но всё, что даёт Kafka Connect (offsets, рестарты, снапшоты, SMT), придётся писать самому.

## Грабли

> [!warning] CDC доменных таблиц как публичный контракт
> Переименовал колонку — сломал три чужих сервиса. Наружу — только outbox с версионируемыми событиями.

> [!warning] Ключ сообщения не равен id агрегата
> События одного заказа уходят в разные партиции → `OrderPaid` обработан раньше `OrderCreated`.

> [!warning] Коннектор остановлен на выходные
> Слот держит WAL, диск primary заполнен в понедельник. Алерт на размер удерживаемого WAL обязателен.

> [!warning] Потребитель не идемпотентен
> Рестарт коннектора или ребаланс консьюмеров → повторная доставка → двойное начисление. Inbox-таблица или идемпотентные upsert'ы.

## 💡 Архитектор-угол

В design doc зафиксируй **карту потоков данных**: SoT → механизм (outbox / CDC / polling) → транспорт → потребители → допустимый lag → владелец. Каждая стрелка — это SLO и алерт. Для агентских проектов без Kafka разумная эволюция: polling outbox (MassTransit EF Outbox, как в [[pet project How to learn microservices|пет-проекте]]) → log-based outbox, когда понадобится больше потребителей. Managed-варианты на AWS: MSK Connect с Debezium или DMS; на Azure: Event Hubs (Kafka API) + Debezium. ⚠️ проверь поддержку logical replication у конкретного managed PostgreSQL (параметр `rds.logical_replication` в RDS/Aurora, `wal_level` в Azure Flexible Server).

## Самопроверка

> [!question]- Почему dual write ненадёжен?
> Две записи без общей транзакции: сбой между ними оставляет копии в разных состояниях навсегда; к тому же порядок публикаций не совпадает с порядком коммитов.

> [!question]- Чем log-based outbox лучше polling outbox, и что общего?
> Общее — событие пишется в одной транзакции с данными. Log-based читает WAL: нет нагрузки polling, задержка меньше, порядок соответствует коммитам. Цена — Debezium/Kafka Connect в эксплуатации.

> [!question]- Когда CDC доменных таблиц допустим?
> Для внутренних производных копий своего контекста: поиск, аналитика, векторный индекс. Не для контрактов с другими сервисами.

> [!question]- Как гарантировать порядок событий одного заказа в Kafka?
> Ключ сообщения = id агрегата → одна партиция → порядок сохраняется; потребитель обрабатывает партицию последовательно.

> [!question]- Что такое REPLICA IDENTITY FULL и когда она нужна?
> Режим, при котором в WAL пишется полный старый образ строки при UPDATE/DELETE. Нужна, если потребителю важен before-образ или неключевые поля удалённой строки; цена — больше WAL.

## Задание

- [ ] Добавить `outbox_messages` в DataLab и запись `OrderCreated.v1` / `OrderPaid.v1` в той же транзакции.
- [ ] Поднять Redpanda + Debezium, зарегистрировать коннектор с Outbox Event Router и CDC таблицы `products`.
- [ ] Написать в `DataLab.Projector` идемпотентного потребителя с inbox-таблицей.
- [ ] Эксперименты: убить Connect посреди потока (увидеть повторы), остановить на 15 минут (рост WAL), сделать `ALTER TABLE products ADD COLUMN` (что увидел потребитель).
- [ ] В `docs/data-design.md` раздел **7. Data flows**: карта потоков с механизмом, lag-SLO и владельцем.
