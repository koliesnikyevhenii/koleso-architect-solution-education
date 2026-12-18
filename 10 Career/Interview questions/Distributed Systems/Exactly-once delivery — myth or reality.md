# Exactly-once delivery — myth or reality?

> [!success] Short answer (30 seconds)
> - **Exactly-once *delivery*** over an unreliable network is impossible: the sender can't distinguish "message lost" from "ack lost" (Two Generals), so it either retries (→ duplicates) or doesn't (→ loss).
> - What you *can* build is **exactly-once *processing* / effect**: **at-least-once delivery + idempotent consumer** (dedup by message ID, or naturally idempotent operations).
> - Kafka's "exactly-once semantics" (idempotent producer + transactions + `read_committed`) is real, but only **inside Kafka** (consume-transform-produce). The moment you call an external API or write to SQL, you need idempotency again.
> - Architect's rule: design every consumer to be safe on redelivery, and make the side effect and the "I've processed this" record **commit atomically**.

---

## 1. Why delivery can't be exactly-once

```mermaid
sequenceDiagram
    participant P as Producer
    participant B as Broker
    P->>B: publish(msg 42)
    B-->>B: stored ✅
    B--xP: ack (lost on the network)
    Note over P: timeout — was it stored?
    P->>B: retry publish(msg 42)
    B-->>B: stored again ❗ duplicate
```

The same thing happens broker → consumer: the consumer processes the message, crashes **before** acking, and the broker redelivers. There are three possible semantics:

| Semantics | How | Risk |
|---|---|---|
| At-most-once | Ack before processing / no retry | Loss |
| At-least-once | Ack after processing + retries | Duplicates |
| Exactly-once (effect) | At-least-once + dedup / idempotency | Complexity, dedup storage |

---

## 2. Exactly-once effect: the idempotent consumer

The key is that the **business write and the dedup record are in the same transaction**:

```csharp
public sealed class PaymentCapturedHandler(AppDbContext db, ILogger<PaymentCapturedHandler> log)
{
    public async Task HandleAsync(PaymentCaptured msg, CancellationToken ct)
    {
        await using var tx = await db.Database.BeginTransactionAsync(ct);

        // Inbox table with PK (MessageId, Consumer)
        db.InboxMessages.Add(new InboxMessage(msg.MessageId, nameof(PaymentCapturedHandler)));

        var order = await db.Orders.SingleAsync(o => o.Id == msg.OrderId, ct);
        order.MarkPaid(msg.Amount);

        try
        {
            await db.SaveChangesAsync(ct);
            await tx.CommitAsync(ct);
        }
        catch (DbUpdateException ex) when (ex.IsUniqueViolation())   // your helper: SQL 2627 / PG 23505
        {
            log.LogInformation("Duplicate {MessageId} ignored", msg.MessageId);
            // roll back; then ACK the message — it's already processed
        }
    }
}
```

Alternatives when you can't share a transaction:
- **Naturally idempotent operations:** `SET status = 'Paid' WHERE id = @id` instead of `balance = balance + @x`.
- **Conditional writes / optimistic concurrency:** `WHERE version = @expected`, DynamoDB `ConditionExpression`.
- **Idempotency keys to external APIs:** Stripe-style `Idempotency-Key` header, so the provider dedups for you.

---

## 3. Producer side: don't lose, don't double-publish

The **dual-write problem**: `SaveChanges()` then `bus.Publish()` — a crash between them loses the event; reversing the order publishes an event for a rolled-back write. Fix: **Transactional Outbox** — write the event to an `Outbox` table in the same DB transaction, a relay publishes it at-least-once. Duplicates from the relay are fine because consumers are idempotent. See [[Outbox vs CDC]].

```csharp
// MassTransit EF Core outbox (v8): Publish inside the handler is stored, sent after commit
builder.Services.AddMassTransit(x =>
{
    x.AddEntityFrameworkOutbox<AppDbContext>(o =>
    {
        o.UsePostgres();
        o.UseBusOutbox();              // producer outbox
    });
    x.AddConsumer<PaymentCapturedConsumer>();
    x.UsingRabbitMq((ctx, cfg) => cfg.ConfigureEndpoints(ctx));
});
```
The same outbox config also gives an **inbox** (consumer dedup by `MessageId`) for consumers on endpoints that use it. ⚠️ check MassTransit licensing: v9+ is commercial; v8 remains Apache 2.0.

---

## 4. What Kafka's EOS actually guarantees (inside)

- **Idempotent producer** (`enable.idempotence=true`, default since Kafka 3.0): the broker dedups retries by (producer ID, partition, sequence number). Fixes the "ack lost → retry → duplicate" on the produce path.
- **Transactions:** `InitTransactions / BeginTransaction / SendOffsetsToTransaction / CommitTransaction` atomically write output records **and** the consumer offsets.
- **Consumers with `isolation.level=read_committed`** don't see aborted records.

```csharp
producer.BeginTransaction();
producer.Produce("orders-enriched", new Message<string, string> { Key = key, Value = enriched });
producer.SendOffsetsToTransaction(
    consumer.Assignment.Select(tp => new TopicPartitionOffset(tp, consumer.Position(tp))),
    consumer.ConsumerGroupMetadata, TimeSpan.FromSeconds(10));
producer.CommitTransaction();
```

Boundary: if the handler also calls an HTTP API or writes to SQL Server, that side effect is **not** in the Kafka transaction. A crash after the HTTP call and before commit → reprocessing → the call is repeated.

Other "exactly-once" features are similarly scoped: **SQS FIFO** dedups by `MessageDeduplicationId` within a **5-minute** window; **Azure Service Bus** duplicate detection uses `MessageId` within a configurable window. Both are producer-side dedup windows, not end-to-end guarantees.

---

## 5. Dedup store design

| Store | Pros | Cons |
|---|---|---|
| Inbox table in the same DB | Atomic with the business write | Grows: needs a TTL/cleanup job |
| Redis `SET NX` with TTL | Fast, shared across services | Not atomic with the DB write → small window |
| Unique business key (e.g. `PaymentId` unique index) | No extra table | Only works when the domain has a natural key |
| Broker dedup window (SQS FIFO, ASB) | Zero code | Time-bounded, producer-only |

Retention rule: keep dedup records **longer than the maximum redelivery horizon** (retries + DLQ replay). Replaying a DLQ after 30 days with a 7-day inbox TTL re-applies effects.

---

## Comparison table

| | At-most-once | At-least-once | "Exactly-once" (effect) |
|---|---|---|---|
| Loss | Possible | No | No |
| Duplicates | No | Possible | Absorbed by consumer |
| Ack timing | Before processing | After processing | After processing + dedup commit |
| Cost | Lowest | Low | Dedup storage, transactions |
| Typical use | Metrics, telemetry | Most integrations | Payments, inventory, billing |
| Tooling | Fire-and-forget | Retries, DLQ | Outbox + inbox, Kafka EOS, idempotency keys |

---

## Pitfalls

> [!warning] Pitfall 1: trusting the broker's marketing
> "Exactly-once" in a product page is always scoped (inside Kafka, within 5 minutes, per producer). Ask: *exactly-once between which two points?*

> [!warning] Pitfall 2: dedup check outside the transaction
> `if (!processed) { DoWork(); MarkProcessed(); }` without a transaction or unique constraint has a race: two consumers both see "not processed".

> [!warning] Pitfall 3: generating the message ID in the consumer
> The ID must be assigned **once by the producer** (or derived from the business event). A `Guid.NewGuid()` on each retry defeats dedup.

> [!warning] Pitfall 4: non-idempotent side effects in a retry loop
> Sending an email or charging a card inside a handler that may be retried. Put those behind their own idempotency key or a separate outbox step.

---

## Likely follow-up questions

- [ ] **What is the Two Generals problem?** Two parties over a lossy channel can never be certain they agree; any finite number of acks can be lost. Hence no exactly-once delivery.
- [ ] **What's the difference between delivery and processing semantics?** Delivery = how many times the message arrives; processing = how many times its effect is applied. Idempotency bridges them.
- [ ] **How does Kafka's idempotent producer work?** Producer ID + per-partition sequence numbers; the broker rejects duplicates and out-of-order sequences.
- [ ] **Does MassTransit's outbox give exactly-once?** It gives at-least-once publish without dual-write loss, and the inbox dedups consumption — together, exactly-once effect within the DB.
- [ ] **How long should the inbox keep IDs?** Longer than the longest possible redelivery (retry policy + DLQ replay window); clean up with a scheduled job.
- [ ] **What about ordering?** Retries can reorder messages; use partition keys / sessions / FIFO groups, and version checks in the consumer.
- [ ] **How do you test it?** Inject failures between the side effect and the ack (chaos / Testcontainers), replay the same message N times, assert state unchanged.

> [!note] One-line analogy
> The postman may ring twice; exactly-once means your door has a "parcel already signed for" list, not that the postman never makes mistakes.

## Related in the vault
- [[Event-Driven Architecture и брокеры — курс/06 — Delivery semantics|EDA — Delivery semantics]] · [[Event-Driven Architecture и брокеры — курс/11 — DLQ, poison messages и replay|DLQ and replay]] · [[Event-Driven Architecture и брокеры — курс/10 — MassTransit|MassTransit]]
- [[At-Least-Once Delivery]] · [[Idempotency]] · [[Transactional Outbox]]
- [[Distributed Systems Resilience — курс/05 — Idempotency для безопасного retry|Resilience — idempotency for retry]]
- Sibling questions: [[Outbox vs CDC]], [[How do you choose between Kafka, RabbitMQ and a cloud queue]]
