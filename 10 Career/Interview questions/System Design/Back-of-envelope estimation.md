# Back-of-envelope estimation — how do you do it?

> [!success] Short answer (30 seconds)
> - Back-of-envelope estimation is a **2–5 minute calculation** that turns "many users" into **QPS, storage, bandwidth and memory** numbers, so the design is driven by facts, not by fashion.
> - The recipe: **DAU × actions per user ÷ 86,400 s = average QPS; × 2–10 = peak QPS**. Storage = **writes/day × record size × retention**. Cache = **hot 20% of the daily read set**.
> - Use **powers of ten** and round hard: 1 day ≈ 10⁵ s, 1M requests/day ≈ 12 QPS. Precision doesn't matter, the **order of magnitude** does.
> - Then compare with **capacity anchors**: one Postgres primary ≈ thousands of simple writes/s, one Redis node ≈ 100k ops/s, one ASP.NET Core instance ≈ thousands of light requests/s. If the number fits one box, don't shard.

---

## 1. Numbers to remember

| Item | Value | Rounded for mental math |
|---|---|---|
| Seconds in a day | 86,400 | **~10⁵** |
| Seconds in a month | 2.6M | ~2.5 × 10⁶ |
| 1M requests/day | 11.6 QPS | **~12 QPS** |
| 100M requests/day | 1,157 QPS | ~1.2k QPS |
| 1 KB × 1M | 1 GB | |
| 1 KB × 1B | 1 TB | |

### Latency anchors (order of magnitude ⚠️ hardware-dependent)
| Operation | Rough time |
|---|---|
| L1 cache / main memory reference | ~1 ns / ~100 ns |
| Read 1 MB sequentially from memory | ~10–50 µs |
| Redis GET in the same AZ | ~0.2–1 ms |
| Round trip within a data centre / AZ | ~0.5 ms |
| Indexed SQL lookup | ~1–5 ms |
| Read 1 MB from SSD | ~0.2–1 ms |
| Cross-region round trip (EU ↔ US) | ~70–150 ms |
| LLM call (first token / full answer) | ~0.3–2 s / 2–30 s |

### Capacity anchors (very rough, for "does it fit on one box?")
| Component | Ballpark |
|---|---|
| ASP.NET Core API, light JSON endpoint, one instance | thousands–tens of thousands RPS |
| Postgres / SQL Server primary, simple indexed writes | ~1k–10k writes/s |
| Redis single node | ~100k ops/s |
| Kafka partition | ~10 MB/s order of magnitude |
| RabbitMQ queue | ~10k–50k msg/s depending on persistence/acks |

> [!tip] Say the anchor out loud
> "One Postgres primary handles a few thousand writes per second, we need 300, so a single primary with a replica is enough." That sentence is worth more than the exact number.

---

## 2. The method step by step

```mermaid
flowchart TD
    A[Users: MAU, DAU] --> B[Actions per user per day<br/>reads, writes]
    B --> C[Average QPS = total / 10^5]
    C --> D[Peak QPS = avg × 2–10]
    B --> E[Storage = writes/day × size × retention]
    C --> F[Bandwidth = QPS × response size]
    D --> G[Instances = peak / per-instance capacity + headroom]
    E --> H[Cache = 20% of daily hot data]
```

1. **Users.** MAU → DAU (DAU/MAU is often 10–50%).
2. **Actions.** Reads and writes per user per day; compute the **read:write ratio**.
3. **QPS.** Average, then peak (×2 for steady B2B traffic, ×5–10 for spiky consumer or event-driven traffic, e.g. a newsletter blast).
4. **Storage.** Record size × writes/day × 365 × years, + indexes/replication overhead (×2–3).
5. **Bandwidth.** Peak QPS × payload size.
6. **Memory / cache.** Pareto: ~20% of objects serve ~80% of reads.
7. **Servers.** Peak / capacity per instance, + 30–50% headroom, + N+1 for availability.

---

## 3. Worked example: URL shortener

Assumptions: 100M new URLs/month, read:write = 100:1, record ≈ 500 bytes, keep 5 years.

| Quantity | Calculation | Result |
|---|---|---|
| Writes/s | 100M / 2.5×10⁶ s | **~40 writes/s** (peak ~200) |
| Reads/s | 40 × 100 | **~4k reads/s** (peak ~20k) |
| Storage | 100M × 12 × 5 × 500 B | **3 TB** (+ indexes ≈ 5–6 TB) |
| Read bandwidth | 4k × 500 B | ~2 MB/s |
| Cache | 20% of daily reads' unique URLs | a few GB → one Redis node |

**Conclusion:** writes are trivial, reads are cache-friendly, storage needs a partitionable store or a big SQL instance over 5 years. The interesting parts are **ID generation** and **caching redirects**, not throughput. See [[Design a URL shortener]].

A small helper you can actually run to sanity-check numbers:

```csharp
static class Envelope
{
    const double SecondsPerDay = 86_400;

    public static double AvgQps(long dailyActiveUsers, double actionsPerUser) =>
        dailyActiveUsers * actionsPerUser / SecondsPerDay;

    public static double StorageTb(double writesPerDay, int recordBytes, int years) =>
        writesPerDay * recordBytes * 365 * years / 1e12;
}

// 10M DAU × 20 page views → ~2.3k QPS average, ~10k peak
Console.WriteLine(Envelope.AvgQps(10_000_000, 20));
```

---

## 4. Example 2: Umbraco site, 1M monthly users

- 1M MAU, ~5 page views per visit, ~3 visits/month → 15M page views/month ≈ **6 QPS average**, peak (campaign) ×20 ≈ **120 QPS**.
- With a CDN hit ratio of 90%+, the origin sees **~10–20 QPS** at peak.
- **Conclusion:** two small App Service / ECS instances behind a CDN are plenty; the real risks are cache invalidation on publish, Examine index consistency across instances and back-office load, not raw throughput. See [[Design a CMS-backed website for 1M users]].

---

## 5. Example 3: LLM-backed feature (cost estimation)

Architects increasingly estimate **tokens and money**, not just QPS:
- 5k users × 10 questions/day = 50k calls/day.
- Each call: ~3k input tokens (prompt + RAG context) + ~500 output tokens.
- Daily tokens ≈ 150M input + 25M output → multiply by the **current per-million-token price** of the chosen model (check the pricing page; don't memorise prices).
- Levers: prompt caching for the static prefix, smaller model for routing, shorter context. See [[LLM cost and latency optimization]].

---

## Comparison table: what each estimate drives

| Estimate | Drives the decision about |
|---|---|
| Peak QPS | Number of instances, autoscaling, need for a CDN / cache |
| Read:write ratio | Cache strategy, read replicas, CQRS |
| Storage growth | SQL vs NoSQL, partitioning, archiving/retention |
| Bandwidth | CDN, compression, object storage |
| Latency budget | Sync vs async, number of hops, region placement |
| Tokens/day | Model choice, caching, budget alerts |

---

## Pitfalls

> [!warning] Pitfall 1: false precision
> "We need 1,157.4 QPS." Nobody cares. Say "~1k QPS, peaks of ~5k" and move on. The interviewer checks the method and the order of magnitude.

> [!warning] Pitfall 2: forgetting the peak
> Averages hide the problem. A ticket sale or a push notification can be 50× average. Design for peak, pay for average (autoscaling, queues).

> [!warning] Pitfall 3: forgetting replication and indexes
> Raw data × 3 replicas × index overhead can be 5× the "storage" number. Also backups and logs.

> [!warning] Pitfall 4: estimating and then ignoring it
> The point of the estimate is a **conclusion**: "fits one primary", "needs sharding", "CDN offloads 90%". Always say what the number changes in the design.

---

## Likely follow-up questions

- [ ] **How do you get peak from average?** Use a peak factor: ~2–3× for steady business traffic, 5–10× or more for consumer/event-driven spikes; better, use real analytics data if it exists.
- [ ] **How many servers do you need?** Peak QPS / measured capacity per instance (from a load test), + 30–50% headroom, + one extra for failure (N+1), at least two per AZ for HA.
- [ ] **How would you validate the estimate?** A load test (k6, NBomber) against a production-like environment, then compare with real telemetry after launch.
- [ ] **How big should the cache be?** Start with ~20% of the daily hot working set; then tune by hit ratio and eviction metrics.
- [ ] **What's Little's law and why does it matter?** Concurrency = throughput × latency. 1k RPS at 200 ms → 200 requests in flight; that sizes thread pools, connection pools and DB connections.
- [ ] **How do you estimate cost?** Instances × hours + storage + egress + managed services + tokens; compare reserved/savings plans vs on-demand. Always state assumptions.

## Related in the vault
- [[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки|System Design course — 03 Back-of-envelope]]
- [[How do you approach a system design interview]] · [[Design a URL shortener]] · [[Design a CMS-backed website for 1M users]]
- [[AWS для архитектора (SAA) — курс/12 — Стоимость и FinOps|AWS — Cost and FinOps]] · [[CI-CD, Platform Engineering и SRE — курс/12 — FinOps basics|FinOps basics]]
- [[dotnet-performance-tips-1m-users]]

> [!note] Analogy in one sentence
> Back-of-envelope estimation is the architect's version of `BenchmarkDotNet` before writing code: you measure the problem's size first, then decide whether it even needs optimising.
