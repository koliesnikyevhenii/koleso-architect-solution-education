# Consistency models in practice — which guarantees do you actually need?

> [!success] Short answer (30 seconds)
> - A **consistency model** is a contract about **which values a read may return** given the writes that happened. From strongest to weakest: **linearizable (strong)** → **sequential** → **causal** → **session guarantees** (read-your-writes, monotonic reads, monotonic writes, writes-follow-reads) → **eventual**.
> - Stronger = simpler reasoning but more **latency** and less **availability** (see PACELC). Weaker = faster and more available, but the app must tolerate stale or reordered data.
> - In practice most user-facing systems need **read-your-writes + monotonic reads** (session consistency), **strong** only for invariants (money, uniqueness, stock), and **eventual** for read models, caches, search and analytics.
> - The architect's job: map each **business operation** to the weakest model that keeps it correct, and make staleness **visible and bounded** (UX, SLOs).

---

## 1. The ladder of models

| Model | Guarantee | Example of what it forbids |
|---|---|---|
| **Linearizable** | Every op appears at one instant between call and return; reads see the latest completed write | Reading `x = 1` after someone else's `x = 2` returned |
| **Sequential** | All nodes see ops in the same order, consistent with each client's program order (no real-time) | Two observers disagreeing on order |
| **Causal** | If A could have caused B, everyone sees A before B; concurrent ops may differ | Seeing a reply before the comment it answers |
| **Read-your-writes** | A client sees its own writes | Profile edit "disappears" after save |
| **Monotonic reads** | A client never sees older data after newer | Order status Paid → Pending on refresh |
| **Monotonic writes** | A client's writes apply in order | Rename then delete applied as delete then rename |
| **Bounded staleness** | Reads lag by ≤ K versions or T seconds | Data older than 5 s |
| **Eventual** | If writes stop, replicas converge | Nothing short-term |

And for transactions (a separate axis): **serializable**, **snapshot isolation**, **read committed**. **Strict serializability** = serializable + linearizable.

---

## 2. Where inconsistency comes from in a typical .NET system

```mermaid
flowchart LR
    U[User] --> API[ASP.NET Core API]
    API -->|writes| P[(Primary DB)]
    P -.async replication 50–500 ms.-> R[(Read replica)]
    API -->|reads| R
    API --> C[(Redis cache, TTL 60 s)]
    P -.CDC / outbox.-> ES[(Elasticsearch read model)]
    API --> ES
```

Each dotted arrow is a source of staleness: replica lag, cache TTL, projection lag. The user experiences the **weakest link** on the read path.

---

## 3. Implementing session guarantees

**Read-your-writes with a version token** (works with replicas, caches and read models):

```csharp
// After a write, return the version/LSN the client must see
app.MapPut("/profiles/{id}", async (Guid id, ProfileDto dto, AppDbContext db, HttpResponse res) =>
{
    var p = await db.Profiles.FindAsync(id);
    p!.Update(dto);
    await db.SaveChangesAsync();
    res.Headers["X-Min-Version"] = p.Version.ToString();   // rowversion / xmin / event sequence
    return Results.NoContent();
});

// Read path: if the replica/projection is behind the token → fall back to primary (or wait briefly)
app.MapGet("/profiles/{id}", async (Guid id, [FromHeader(Name = "X-Min-Version")] long? minVersion,
                                   ReplicaDb replica, AppDbContext primary) =>
{
    var p = await replica.Profiles.AsNoTracking().FirstOrDefaultAsync(x => x.Id == id);
    if (minVersion is not null && (p is null || p.Version < minVersion))
        p = await primary.Profiles.AsNoTracking().FirstOrDefaultAsync(x => x.Id == id);
    return p is null ? Results.NotFound() : Results.Ok(p);
});
```
This is exactly what **Cosmos DB session tokens** do for you: the SDK keeps the token per client and the replica waits until it has caught up.

**Monotonic reads:** pin a user to one replica (sticky routing) or carry the highest seen version as above.

**Causal consistency in UI:** after posting a comment, **optimistically render** it from local state; the feed reload may lag, but the user doesn't notice.

---

## 4. Strong consistency where invariants live

```csharp
// Optimistic concurrency: the invariant "stock >= 0" is protected by a version check
public sealed class StockItem
{
    public Guid Id { get; init; }
    public int Available { get; private set; }
    [Timestamp] public uint Version { get; set; }   // PostgreSQL: map to xmin

    public void Reserve(int qty)
    {
        if (qty > Available) throw new DomainException("Out of stock");
        Available -= qty;
    }
}
// SaveChanges throws DbUpdateConcurrencyException if someone else changed the row → retry
```
Alternatives: a unique index (uniqueness), `SELECT … FOR UPDATE` (pessimistic), DynamoDB `ConditionExpression`, single-writer per aggregate (actor / partition owner).

---

## 5. Mapping operations to models (architect view)

| Operation | Minimum model | Mechanism |
|---|---|---|
| Payment / balance | Linearizable on the aggregate | Single primary, transaction, optimistic concurrency |
| Unique email | Linearizable | Unique index / conditional put |
| "My profile" after edit | Read-your-writes | Session token, primary fallback |
| Order status page | Monotonic reads | Sticky replica or version token |
| Comments thread | Causal | Ordering by parent; optimistic UI |
| Product catalogue / CMS pages | Bounded staleness (minutes) | CDN + cache TTL, publish invalidation |
| Search results | Eventual (seconds) | CDC/outbox → Elasticsearch |
| Dashboards, analytics | Eventual (minutes–hours) | ETL / lakehouse |

Make it explicit in the ADR and in SLOs: *"Search index freshness p99 < 5 s; catalogue cache ≤ 10 min; checkout strongly consistent."*

---

## Comparison table

| | Strong (linearizable) | Session / causal | Eventual |
|---|---|---|---|
| Correctness reasoning | Like one machine | Per user / per causal chain | App handles staleness and conflicts |
| Latency | Highest (quorum, leader round-trip) | Low | Lowest |
| Availability in partitions | Lower (CP) | High | Highest (AP) |
| Cost (e.g. Cosmos RU, DynamoDB reads) | Highest | Medium | Lowest |
| Typical tools | Primary DB, Spanner, etcd, Cosmos Strong | Cosmos Session, sticky routing, version tokens | Replicas, caches, CDN, search, DynamoDB default |
| Use for | Invariants, money, locks | User-facing CRUD | Read models, analytics, feeds |

---

## Pitfalls

> [!warning] Pitfall 1: "eventually" without a bound
> Eventual consistency with no measured lag is a bug report waiting to happen. Monitor replica lag, projection lag and cache age; alert on them.

> [!warning] Pitfall 2: strong DB, weak path
> A linearizable database behind a cache or a CDN is not linearizable for the user. Consistency is end-to-end, per read path.

> [!warning] Pitfall 3: making everything strong "to be safe"
> Global strong consistency across regions multiplies write latency and cost. Reserve it for invariants.

> [!warning] Pitfall 4: confusing isolation with consistency
> `READ COMMITTED` doesn't prevent lost updates. Use optimistic concurrency or `SERIALIZABLE`/`REPEATABLE READ` where an invariant spans rows.

> [!warning] Pitfall 5: last-writer-wins by wall clock
> Clock skew silently drops writes. Use versions, vector clocks or CRDTs for multi-writer data.

---

## Likely follow-up questions

- [ ] **Linearizable vs serializable?** Linearizable = single-object, real-time order. Serializable = multi-object transactions in some serial order, not necessarily real-time.
- [ ] **What are Cosmos DB's five levels?** Strong, Bounded Staleness, Session, Consistent Prefix, Eventual. Session is the default.
- [ ] **How do you give read-your-writes with a CQRS read model?** Return the event sequence/version from the command, and have the query wait/poll or fall back to the write model until the projection reaches it.
- [ ] **What's a CRDT?** A data type whose merge is commutative, associative and idempotent (G-Counter, OR-Set), so replicas converge without coordination.
- [ ] **How do you explain eventual consistency to the business?** In time units and UX: "search shows a new product within 5 seconds; the product page shows it immediately".
- [ ] **How do you test consistency guarantees?** Jepsen-style tests for databases; for apps, integration tests with injected replica lag and concurrent writers.
- [ ] **How does this relate to CAP/PACELC?** Those describe the trade-off; consistency models describe what you get on each side of it. See [[CAP vs PACELC]].

> [!note] One-line analogy
> Strong consistency is everyone reading the same whiteboard; session consistency is your own notebook that's always up to date for you; eventual consistency is the newsletter — everyone gets it, just not at the same minute.

## Related in the vault
- [[Архитектура данных — курс/03 — Модели согласованности, CAP и PACELC|Data architecture — consistency models, CAP, PACELC]] · [[Архитектура данных — курс/02 — Транзакции и isolation levels на практике|Transactions & isolation levels]] · [[Архитектура данных — курс/04 — Replication|Replication]]
- [[Архитектура данных — курс/08 — Read models, CQRS-проекции и материализованные представления|Read models & projections]] · [[DDD и модульный монолит — курс/10 — CQRS|DDD — CQRS]]
- [[Caching Patterns — архитектура и согласованность|Caching patterns & consistency]] · [[Distributed Locks]] · [[Race condition]]
- Sibling questions: [[CAP vs PACELC]], [[Outbox vs CDC]]
