# Outbox vs CDC — how do you reliably publish events from a database change?

> [!success] Short answer (30 seconds)
> - Both solve the **dual-write problem**: you can't atomically commit to a database *and* publish to a broker, so one of them can fail and the other not.
> - **Transactional Outbox:** the app writes the business row **and** an event row to an `Outbox` table in the **same transaction**; a relay (polling or log-tailing) publishes outbox rows. Events are **explicit, domain-shaped** contracts.
> - **CDC (Change Data Capture):** a tool (Debezium, SQL Server CDC, DynamoDB Streams, Cosmos change feed) reads the **database's transaction log** and emits every row change. No app code, but events are **table-shaped** — your schema leaks into the contract.
> - Best of both: **Outbox + CDC** — write domain events to an outbox table and let Debezium's *Outbox Event Router* tail it. Use raw CDC for **data integration** (replication, search index, analytics), outbox for **domain integration** between services.

---

## 1. The dual-write problem

```csharp
await db.SaveChangesAsync(ct);                   // 1. committed
await bus.Publish(new OrderPlaced(order.Id), ct); // 2. crash here → event lost forever
```
Swap the lines and you can publish an event for a transaction that later rolls back. A distributed transaction (2PC/MSDTC) across DB and broker is usually unavailable (Kafka, SQS, Service Bus don't take part) and hurts availability anyway.

```mermaid
flowchart LR
    subgraph Outbox
      A[App] -->|one TX| DB1[(Orders + Outbox)]
      DB1 --> R[Relay: poll or log-tail] --> B1[[Broker]]
    end
    subgraph CDC
      A2[App] --> DB2[(Orders)]
      DB2 -->|WAL / binlog / CDC tables| D[Debezium / change feed] --> B2[[Kafka]]
    end
```

---

## 2. Outbox in .NET (hand-rolled)

```csharp
public sealed class OutboxMessage
{
    public Guid Id { get; init; } = Guid.CreateVersion7();   // .NET 9+: time-ordered
    public required string Type { get; init; }
    public required string Payload { get; init; }
    public DateTime OccurredUtc { get; init; } = DateTime.UtcNow;
    public DateTime? ProcessedUtc { get; set; }
}

// In the command handler — same DbContext, same SaveChanges → same transaction
order.Place();
db.Outbox.Add(new OutboxMessage
{
    Type = nameof(OrderPlaced),
    Payload = JsonSerializer.Serialize(new OrderPlaced(order.Id, order.Total))
});
await db.SaveChangesAsync(ct);
```

```csharp
// Relay: BackgroundService polling with row locking so N instances don't double-send
public sealed class OutboxRelay(IServiceScopeFactory scopes, IPublisher publisher) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        while (await timer.WaitForNextTickAsync(ct))
        {
            await using var scope = scopes.CreateAsyncScope();
            var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
            await using var tx = await db.Database.BeginTransactionAsync(ct);

            var batch = await db.Outbox
                .FromSql($"""
                    SELECT * FROM outbox WHERE processed_utc IS NULL
                    ORDER BY occurred_utc LIMIT 100 FOR UPDATE SKIP LOCKED
                    """)
                .ToListAsync(ct);

            foreach (var m in batch)
            {
                await publisher.PublishAsync(m.Type, m.Payload, messageId: m.Id, ct);
                m.ProcessedUtc = DateTime.UtcNow;
            }
            await db.SaveChangesAsync(ct);
            await tx.CommitAsync(ct);   // crash before this → republish → consumers dedup
        }
    }
}
```
In production prefer a library: **MassTransit** EF outbox, **NServiceBus** outbox, **Wolverine** durable messaging, or **CAP** (DotNetCore.CAP). They also handle cleanup, retries and the consumer-side inbox.

---

## 3. CDC: how it works inside

| Source | Mechanism |
|---|---|
| PostgreSQL | Logical replication slot + `pgoutput` plugin reads the WAL |
| SQL Server | Built-in CDC: capture job reads the transaction log into `cdc.*` change tables; Debezium polls them |
| MySQL | Row-based binlog |
| DynamoDB | DynamoDB Streams (24 h retention) → Lambda / Kinesis |
| Cosmos DB | Change feed (latest-version mode by default; deletes need TTL soft-delete or all-versions mode ⚠️ preview status varies) |
| MongoDB | Change streams (oplog) |

Debezium runs on **Kafka Connect** (or Debezium Server → Kinesis/Pub/Sub/Redis/…). It takes an initial **snapshot**, then streams changes with the log position as an offset, so it resumes after restarts. Output: `before`, `after`, `op` (c/u/d), source metadata.

**Outbox Event Router** (Debezium SMT): tails only the `outbox` table and routes each row to a topic by `aggregatetype`, using `aggregateid` as the Kafka key → per-aggregate ordering, no polling, no app-side relay.

---

## 4. Choosing — the architect's view

| Concern | Outbox (polling relay) | Raw CDC | Outbox + CDC (Event Router) |
|---|---|---|---|
| Event shape | Domain event, explicit contract | Row diff; schema = contract | Domain event |
| App code | Write outbox row | None | Write outbox row |
| Latency | Polling interval (~100 ms–seconds) | Near-real-time | Near-real-time |
| DB load | Polling queries | Log reading (cheap), slot retention risk | Log reading |
| Infra | None extra | Kafka Connect / Debezium, ops skills | Same as CDC |
| Captures changes made outside the app (scripts, legacy, Umbraco) | ❌ | ✅ | ❌ |
| Intent ("OrderCancelledByCustomer") | ✅ | ❌ only "status changed" | ✅ |
| Best for | Service-to-service domain events, small teams | Search index, cache invalidation, DWH, strangler migration off a legacy DB | High-volume domain events with Kafka already in place |

ADR heuristic: **Is the consumer another bounded context?** → outbox (don't couple them to your tables). **Is the consumer a copy of your data** (Elasticsearch, lakehouse, read model)? → CDC is fine and often simpler. **Legacy DB you can't change the code of?** → CDC is the only option (pair it with an Anti-Corruption Layer that translates row changes to events).

---

## Pitfalls

> [!warning] Pitfall 1: CDC leaks your schema
> Renaming a column breaks every consumer. If you expose CDC across teams, put a translation step (Kafka Streams / a small service) that maps rows to a versioned contract.

> [!warning] Pitfall 2: replication slot bloat (PostgreSQL)
> If Debezium is down, the logical slot holds WAL forever and the disk fills up. Monitor slot lag; set `max_slot_wal_keep_size` (PG 13+).

> [!warning] Pitfall 3: polling relay ordering
> Multiple relay instances with `SKIP LOCKED` can publish events of the same aggregate out of order. Partition relay work by aggregate ID, or use a single relay per partition, or let consumers check versions.

> [!warning] Pitfall 4: outbox table never cleaned
> Millions of processed rows slow polling. Delete or archive processed rows on a schedule; index `(processed_utc, occurred_utc)`.

> [!warning] Pitfall 5: assuming either is exactly-once
> Both are at-least-once. Consumers still need an inbox or idempotent handling — see [[Exactly-once delivery — myth or reality]].

---

## Likely follow-up questions

- [ ] **Why not just use a distributed transaction?** Most brokers don't support XA/2PC, it blocks on coordinator failure, and it couples availability of DB and broker.
- [ ] **What's the "listen to yourself" alternative?** Publish first, then consume your own event to update the DB. Works, but the service can't read its own write immediately.
- [ ] **How does CDC handle deletes?** As `op = d` with the `before` image, plus a tombstone in Kafka for compaction. Some sources (Cosmos latest-version change feed) don't emit deletes — use soft deletes.
- [ ] **How do you guarantee ordering per aggregate?** Use the aggregate ID as the partition key (Kafka key / Service Bus session / SQS FIFO group).
- [ ] **What about schema evolution of outbox events?** Version the event type, keep changes backward compatible, use a schema registry for Avro/Protobuf.
- [ ] **When would you use CDC in a migration?** Strangler fig: CDC from the legacy DB feeds the new service's store until cut-over.

> [!note] One-line analogy
> Outbox is writing a letter and putting it in your own out-tray in the same motion; CDC is someone photocopying every page of your ledger as you write it.

## Related in the vault
- [[Transactional Outbox]] · [[Idempotency]] · [[At-Least-Once Delivery]]
- [[DDD и модульный монолит — курс/08 — Domain events и outbox|DDD — domain events and outbox]]
- [[Архитектура данных — курс/07 — CDC и интеграция данных|Data architecture — CDC]] · [[Архитектура данных — курс/08 — Read models, CQRS-проекции и материализованные представления|Read models]]
- [[Миграции и модернизация — курс/02 — Strangler Fig и Branch by Abstraction|Strangler Fig]] · [[Миграции и модернизация — курс/03 — Anti-Corruption Layer|Anti-Corruption Layer]]
- Sibling questions: [[Exactly-once delivery — myth or reality]], [[Saga orchestration vs choreography]]
