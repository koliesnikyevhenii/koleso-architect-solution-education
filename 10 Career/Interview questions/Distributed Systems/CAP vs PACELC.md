# CAP vs PACELC — what's the difference, and which one helps you design?

> [!success] Short answer (30 seconds)
> - **CAP** (Brewer 2000, proved by Gilbert & Lynch 2002): when a **network Partition** happens, a replicated system must choose between **Consistency** (linearizable reads) and **Availability** (every non-failed node answers). You can't "pick two" — partitions aren't optional, so the real choice is **CP or AP during a partition**.
> - **PACELC** (Abadi 2010/2012) adds the part CAP ignores: **Else** — when there is *no* partition — you still trade **Latency vs Consistency**, because synchronous replication costs round-trips.
> - PACELC is more useful in design: partitions are rare, but the latency/consistency trade-off is paid **on every request**.
> - Real systems are tunable per operation (Cosmos DB consistency levels, DynamoDB `ConsistentRead`, Cassandra quorum), so the architect's answer is "which operations need which guarantee", not "is the database CP or AP".

---

## 1. CAP precisely

| Letter | Formal meaning (Gilbert & Lynch) | Common misreading |
|---|---|---|
| **C** | Linearizability: every read sees the latest completed write, as if there were one copy | "ACID consistency" — that's a different C (invariants) |
| **A** | Every request to a **non-failed** node gets a non-error response (no time bound) | "99.99% uptime" — that's an SLA, not CAP-A |
| **P** | The system keeps working although messages between nodes are lost | Something you can "choose not to have" |

```mermaid
flowchart LR
    C1[Client A] --> N1[(Node 1<br/>x = 2)]
    C2[Client B] --> N2[(Node 2<br/>x = 1)]
    N1 -. "partition ✂" .- N2
```

Client A wrote `x = 2` to Node 1. Client B reads from Node 2. During the partition Node 2 can:
- **refuse / time out** → stays consistent, loses availability (**CP**);
- **answer `x = 1`** → stays available, returns stale data (**AP**).

That's the whole theorem. It says nothing about a healthy network, nothing about latency, and nothing about single-node systems.

---

## 2. PACELC: the missing half

```
if (Partition)  choose Availability  or Consistency   → PA / PC
else            choose Latency       or Consistency   → EL / EC
```

Why "Else" matters: to give linearizable reads without a partition, a write must reach a quorum (or a leader must confirm it's still the leader) **before** acknowledging. Cross-AZ that's ~1–2 ms; cross-region it's 50–150 ms per write. Most "AP" databases are really chosen for **EL** — low latency every day — not for their behaviour during the rare partition.

| System (default config) | PACELC | Notes |
|---|---|---|
| DynamoDB | PA/EL | Eventually consistent reads by default; `ConsistentRead = true` → strongly consistent within a region (2× read cost) |
| Cassandra | PA/EL | Tunable: `QUORUM` reads + writes → R + W > N |
| Cosmos DB | PA/EL … PC/EC | 5 levels: Strong, Bounded Staleness, Session (default), Consistent Prefix, Eventual |
| MongoDB (majority write/read concern) | PC/EC | Primary-based; failover election makes it briefly unavailable |
| PostgreSQL with sync replica | PC/EC | `synchronous_commit = on` + `synchronous_standby_names` |
| PostgreSQL with async replica | PC/EL-ish | Primary is the truth; replicas lag |
| Spanner / CockroachDB | PC/EC | Consensus (Paxos/Raft) per range; Spanner uses TrueTime |

---

## 3. How it shows up in .NET code

**Per-request consistency in Cosmos DB** — the decision is made per operation, not per database:

```csharp
// Account default = Session (read-your-writes for this client's session token)
var options = new ItemRequestOptions
{
    ConsistencyLevel = ConsistencyLevel.Eventual   // can only RELAX the account default
};
var item = await container.ReadItemAsync<Product>(id, new PartitionKey(category), options);
```

**DynamoDB: pay for consistency only where you need it**

```csharp
var response = await dynamo.GetItemAsync(new GetItemRequest
{
    TableName = "Orders",
    Key = new() { ["OrderId"] = new AttributeValue(orderId) },
    ConsistentRead = true          // checkout page: must see the payment status just written
});
```

**Read-your-writes with an async replica (EF Core)** — route reads after a write to the primary:

```csharp
public sealed class OrderQueries(PrimaryDbContext primary, ReplicaDbContext replica, IHttpContextAccessor http)
{
    public Task<Order?> GetAsync(Guid id, CancellationToken ct)
    {
        // a cookie/header set for ~5 s after the user wrote something
        var justWrote = http.HttpContext?.Request.Cookies.ContainsKey("rw-sticky") == true;
        var db = justWrote ? (DbContext)primary : replica;
        return db.Set<Order>().AsNoTracking().FirstOrDefaultAsync(o => o.Id == id, ct);
    }
}
```

---

## 4. How a CP system "chooses C" inside

- **Quorum:** with N replicas, write to W and read from R; if **R + W > N** every read set overlaps the latest write set. N = 3, W = 2, R = 2 is the classic.
- **Leader + lease:** Raft/Paxos elect a leader; a minority side of a partition can't elect one, so it **stops accepting writes** (that's the "loss of A").
- **AP side:** accepts writes on both sides, then reconciles with **last-writer-wins** (clock-based, loses data), **vector clocks / version vectors** (detects conflicts, app merges), or **CRDTs** (merge is mathematically conflict-free: counters, OR-sets).

---

## 5. Architect framing: decide per business operation

| Operation | Needs | Choice |
|---|---|---|
| Debit an account / reserve stock | No double spend | CP: single leader, sync commit, or conditional write |
| Product catalogue page | Fast, slightly stale is fine | AP/EL: replicas, CDN, cache |
| "My orders" right after checkout | Read-your-writes | Session consistency / sticky primary reads |
| Like counter, view counter | Convergence only | CRDT counter, eventual |
| Unique username | Global uniqueness | CP (unique index / conditional put) |

In an ADR, write it as: *"During a regional partition, checkout fails closed (CP); catalogue serves stale data up to 5 min (AP). In normal operation we accept replica lag ≤ 1 s for reads except post-write reads (EC for those)."*

---

## Comparison table

| | CAP | PACELC |
|---|---|---|
| Author / year | Brewer 2000; proof Gilbert & Lynch 2002 | Abadi 2010 (paper 2012) |
| Scope | Only during a partition | Partition **and** normal operation |
| Trade-offs | C vs A | C vs A (P) + C vs L (E) |
| Practical frequency | Rare (partitions) | Every request (latency) |
| Granularity in real DBs | Often presented per DB | Better per operation |
| Usefulness in design reviews | Vocabulary | Actual decision tool |

---

## Pitfalls

> [!warning] Pitfall 1: "Pick any two of three"
> A CA distributed system doesn't exist — you can't opt out of partitions. "CA" only describes a single node (or a system that gives up when the network fails, i.e. not A).

> [!warning] Pitfall 2: confusing the two Cs
> CAP-C is linearizability of a single register. ACID-C is "invariants hold after a transaction". A database can be ACID and still serve stale reads from an async replica.

> [!warning] Pitfall 3: labelling a whole product
> "MongoDB is CP" depends on write/read concern; "Cosmos is AP" depends on the chosen level. Always say *in which configuration*.

> [!warning] Pitfall 4: forgetting the cache
> A CP database behind a 60-second Redis cache is an AP system from the user's point of view. Consistency is end-to-end. See [[Consistency models in practice]].

---

## Likely follow-up questions

- [ ] **Is a single PostgreSQL instance CP or AP?** Neither in CAP terms — there's no replication, so no partition between replicas. Add an async replica and reads from it are EL.
- [ ] **What does R + W > N give you?** Read and write quorums overlap, so a read sees the latest acknowledged write (assuming no sloppy quorum / hinted handoff).
- [ ] **How does Spanner claim "effectively CA"?** It's CP, but Google's private network makes partitions so rare that availability is 99.999%+. It still loses A on the minority side.
- [ ] **What's Cosmos DB's default and why?** Session consistency — read-your-writes and monotonic reads per client, at near-eventual cost.
- [ ] **How do you handle conflicting writes in AP?** LWW (simple, loses data), version vectors + app merge, or CRDTs.
- [ ] **Where does PACELC show up in your SLOs?** p99 latency of writes with sync replication vs async; cross-region strong consistency multiplies write latency.
- [ ] **What's linearizability vs serializability?** Linearizability = real-time order for single objects; serializability = transactions look serial (no real-time guarantee). Strict serializability = both.

> [!note] One-line analogy
> CAP is the fire drill — what you do when the building is cut in half; PACELC also asks how long everyone queues at the door on a normal day.

## Related in the vault
- [[Архитектура данных — курс/03 — Модели согласованности, CAP и PACELC|Data architecture — CAP & PACELC lesson]]
- [[Архитектура данных — курс/04 — Replication|Replication]] · [[Архитектура данных — курс/05 — Partitioning и sharding|Partitioning]]
- [[Azure для архитектора — курс/05 — Данные — Azure SQL, Cosmos DB, Blob, Redis|Azure data (Cosmos DB levels)]] · [[AWS для архитектора (SAA) — курс/06 — Базы данных — RDS, Aurora, DynamoDB, ElastiCache|AWS databases]]
- Sibling questions: [[Consistency models in practice]], [[Exactly-once delivery — myth or reality]]
