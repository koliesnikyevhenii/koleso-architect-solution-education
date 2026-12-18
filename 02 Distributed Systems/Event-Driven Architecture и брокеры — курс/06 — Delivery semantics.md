[[05 — AWS SQS, SNS и EventBridge|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Ordering и partitioning]]

# Урок 6 — Delivery semantics

> [!summary] Коротко
> Есть три гарантии: **at-most-once** (может потеряться, не повторится), **at-least-once** (не потеряется, может повториться), **exactly-once** (ровно один раз). Сквозное exactly-once *доставки* в распределённой системе недостижимо; достижимо **effectively-once обработки** = at-least-once доставка + идемпотентный эффект. Инженерно это две таблицы: **outbox** у издателя (событие не теряется между БД и брокером) и **inbox** у потребителя (повтор не создаёт второй эффект). Всё остальное — частные случаи.

## Цель

Уметь для любой цепочки «HTTP-запрос → БД → брокер → consumer → БД» назвать точку, где теряется или дублируется сообщение, и закрыть её outbox'ом, inbox'ом или идемпотентной операцией.

## Термины

- **At-most-once** — ack/commit **до** обработки или без повторов отправки.
- **At-least-once** — ack/commit **после** обработки, издатель повторяет до подтверждения ([[At-Least-Once Delivery]]).
- **Exactly-once delivery** — миф в общем случае (Two Generals); бывает внутри одной системы (Kafka transactions).
- **Effectively-once processing** — повторы есть, но бизнес-эффект один.
- **Dual write** — запись в БД и публикация в брокер как две независимые операции.
- **Transactional outbox** — событие пишется в таблицу outbox в той же транзакции, что и бизнес-данные; relay публикует ([[Transactional Outbox]]).
- **Inbox (idempotent receiver)** — таблица обработанных `MessageId` в той же транзакции, что и эффект ([[Idempotency]]).
- **CDC (Change Data Capture)** — relay читает outbox из лога БД (Debezium, DynamoDB Streams) вместо polling.

## Теория

### Где рвётся цепочка

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Orders.Api
    participant DB as Postgres
    participant B as Broker
    participant W as Consumer
    participant DB2 as Consumer DB
    C->>A: POST /orders
    A->>DB: INSERT order ✅
    Note over A,B: ❌ dual write: процесс упал здесь —<br/>заказ есть, события нет
    A->>B: publish OrderPlaced
    B->>W: deliver
    W->>DB2: INSERT shipment ✅
    Note over W,B: ❌ упал до ack — сообщение придёт снова → второй shipment
    W->>B: ack
```

| Разрыв | Симптом | Лечение |
|---|---|---|
| Между commit БД и publish | Потеря события | Outbox (+ relay / CDC) |
| Publish без подтверждения | Потеря или (при повторе) дубль | Publisher confirms / `acks=all` + повтор → дубли допустимы |
| Между эффектом и ack | Дубль | Inbox / идемпотентный upsert / естественный ключ |
| Повторная отправка outbox | Дубль | Стабильный `MessageId` + inbox (и dedup брокера как бонус) |

### Матрица выбора

| Гарантия | Цена | Где уместна |
|---|---|---|
| At-most-once | Дешево, быстро | Метрики, телеметрия высокой частоты, где потеря 0.1% не важна; MQTT QoS 0 |
| At-least-once | Нужны идемпотентные потребители | **Дефолт для бизнес-событий** |
| Effectively-once | Outbox + inbox, +1–2 записи в БД на сообщение | Деньги, склад, всё с внешним эффектом |
| Exactly-once (Kafka EOS) | Транзакции Kafka, только Kafka → Kafka | Stream processing (read-process-write) |

### Outbox: polling vs CDC

| | Polling relay | CDC (Debezium / log-based) |
|---|---|---|
| Сложность | Простой `BackgroundService` | Отдельная инфраструктура (Kafka Connect) |
| Латентность | Интервал опроса (100 мс – 1 с) | Миллисекунды |
| Нагрузка на БД | Запросы раз в N мс | Чтение WAL |
| Порядок | `ORDER BY id` + один relay на partition | Порядок лога |
| Когда | Большинство .NET-сервисов | Высокий объём, много сервисов, уже есть Kafka Connect |

### Идемпотентность эффекта — три способа

1. **Естественная идемпотентность**: `UPDATE devices SET last_seen = @ts WHERE last_seen < @ts`, `UPSERT` по бизнес-ключу.
2. **Inbox-таблица**: `INSERT INTO inbox(message_id, consumer)` с unique-констрейнтом в той же транзакции, что эффект.
3. **Версия/условие**: оптимистичная конкуренция по `version` агрегата.

Внешний эффект (вызов платёжного API, email) — inbox не спасает: нужен idempotency key у внешнего API или своя таблица «отправленных писем».

## Практика

Outbox в EF Core (Orders.Api):

```csharp
public sealed class OutboxMessage
{
    public long Id { get; set; }                       // bigserial — порядок
    public Guid MessageId { get; set; }                // стабильный, = EventId
    public string Type { get; set; } = default!;
    public string Key { get; set; } = default!;        // orderId → partition key
    public string Payload { get; set; } = default!;
    public string? TraceParent { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
    public DateTimeOffset? PublishedAt { get; set; }
}

app.MapPost("/orders", async (PlaceOrder cmd, OrdersDb db, CancellationToken ct) =>
{
    var order = Order.Place(cmd);
    db.Orders.Add(order);
    var evt = order.ToOrderPlacedV1();
    db.Outbox.Add(new OutboxMessage
    {
        MessageId = evt.EventId, Type = "OrderPlaced.v1", Key = order.Id.ToString(),
        Payload = JsonSerializer.Serialize(evt), TraceParent = Activity.Current?.Id,
        CreatedAt = DateTimeOffset.UtcNow
    });
    await db.SaveChangesAsync(ct);   // одна транзакция: заказ + событие
    return Results.Accepted($"/orders/{order.Id}", new { order.Id });
});
```

Relay (polling, несколько инстансов безопасно через `FOR UPDATE SKIP LOCKED`):

```csharp
protected override async Task ExecuteAsync(CancellationToken ct)
{
    using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(200));
    while (await timer.WaitForNextTickAsync(ct))
    {
        await using var scope = scopes.CreateAsyncScope();
        var db = scope.ServiceProvider.GetRequiredService<OrdersDb>();
        await using var tx = await db.Database.BeginTransactionAsync(ct);

        var batch = await db.Outbox
            .FromSql($"""
                SELECT * FROM outbox WHERE published_at IS NULL
                ORDER BY id LIMIT 100 FOR UPDATE SKIP LOCKED
                """)
            .ToListAsync(ct);

        foreach (var m in batch)
        {
            await publisher.PublishAsync(m, ct);   // Kafka acks=all / RabbitMQ confirms
            m.PublishedAt = DateTimeOffset.UtcNow;
        }
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        // упали между publish и commit → сообщения уйдут повторно → это ОК, есть inbox
    }
}
```

Inbox у потребителя (Analytics.Worker):

```csharp
public async Task HandleAsync(OrderPlacedV1 evt, CancellationToken ct)
{
    await using var tx = await db.Database.BeginTransactionAsync(ct);

    var inserted = await db.Database.ExecuteSqlAsync($"""
        INSERT INTO inbox (message_id, consumer, processed_at)
        VALUES ({evt.EventId}, 'analytics', now())
        ON CONFLICT (message_id, consumer) DO NOTHING
        """, ct);

    if (inserted == 0) { await tx.RollbackAsync(ct); return; }   // уже обработано

    db.DailyRevenue.Upsert(evt.OccurredAt.Date, evt.Currency, evt.Total);  // эффект
    await db.SaveChangesAsync(ct);
    await tx.CommitAsync(ct);
    // ack/StoreOffset — ПОСЛЕ commit
}
```

> Inbox растёт бесконечно — чистите записи старше максимального окна повторов (например, 14 дней — retention SQS / Kafka). Ретеншн inbox < ретеншн брокера = дыра для replay.

## Грабли

> [!warning] Publish внутри транзакции БД
> `BeginTransaction → INSERT → publish → Commit`: если commit упадёт, событие уже ушло про несуществующий заказ. Публикация — только после commit (outbox).

> [!warning] `MessageId = Guid.NewGuid()` в relay
> Каждый повтор — новый id, inbox и dedup брокера бессильны. Id создаётся вместе с событием и хранится в outbox.

> [!warning] Inbox в другой БД
> Inbox и эффект должны коммититься атомарно. Inbox в Redis + эффект в Postgres = снова dual write.

> [!warning] «У нас Kafka exactly-once»
> EOS Kafka не распространяется на HTTP-вызовы и записи в Postgres внутри обработчика.

## 💡 Архитектор-угол

Сформулируй **стандарт команды** одной строкой в ADR: «Все integration events публикуются через outbox; все consumer'ы идемпотентны (inbox или естественная идемпотентность); at-most-once допускается только для телеметрии с явной пометкой в AsyncAPI». Это убирает 80% инцидентов «потерялся заказ / списали дважды». Фреймворки (MassTransit, Wolverine, NServiceBus) реализуют outbox/inbox за вас — урок 10; но команда должна понимать, *что именно* они делают.

## Самопроверка

> [!question]- Почему exactly-once delivery невозможна в общем случае?
> Отправитель не может отличить «сообщение потеряно» от «потерян ack». Либо он повторяет (риск дубля), либо нет (риск потери). Ровно-один-раз достигается только на уровне эффекта (идемпотентность).

> [!question]- Что гарантирует outbox и чего он НЕ гарантирует?
> Гарантирует, что событие будет опубликовано, если бизнес-транзакция закоммичена (и только тогда). Не гарантирует отсутствие дублей и порядок между несколькими relay без доп. мер.

> [!question]- Зачем inbox, если брокер умеет dedup (ASB, SQS FIFO)?
> Dedup брокера — про повторную отправку в окне; inbox — про повторную доставку и обработку, без ограничения окна и независимо от брокера.

> [!question]- Какую гарантию выбрать для телеметрии температуры раз в секунду?
> Обычно at-most-once / at-least-once без inbox: потеря единичного замера не критична, а эффект (upsert последнего значения, агрегат) естественно идемпотентен.

> [!question]- Почему relay упал между publish и `SaveChanges` — это не баг?
> Сообщение будет опубликовано повторно — это at-least-once, ожидаемое поведение. Потребители идемпотентны; потери нет.

## Задание

- [ ] Добавить outbox в Orders.Api и relay в Orders.Relay (Kafka + RabbitMQ publisher за интерфейсом).
- [ ] Добавить inbox в Analytics.Worker и Telemetry.Ingest (для команд устройству).
- [ ] Chaos: убивать relay `kill -9` каждые 10 с под нагрузкой 1000 заказов — посчитать дубли на брокере и эффекты в БД (должно быть 0 лишних).
- [ ] Записать в лабе таблицу «сообщение → гарантия → механизм» для всех сообщений из урока 1.
