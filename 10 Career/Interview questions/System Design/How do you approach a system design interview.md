# How do you approach a system design interview?

> [!success] Short answer (30 seconds)
> - I follow a fixed structure so I never get lost: **1) clarify requirements → 2) estimate scale → 3) define the API and data model → 4) high-level design → 5) deep-dive into 1–2 hard parts → 6) bottlenecks, failure modes and evolution**.
> - I spend the first **5–8 minutes asking questions**: who the users are, the core use cases, and the **quality attributes** (latency, availability, consistency, cost, compliance). The non-functional requirements decide the architecture, not the feature list.
> - I **say trade-offs out loud**: "I pick X because of requirement Y; the cost is Z; if Y changes I would switch to W." The interviewer grades reasoning, not the "right" diagram.
> - I start **simple** (one service + one database) and add parts only when a number or a requirement forces it.

---

## 1. What the interviewer actually evaluates

| Signal | What they look for | How to show it |
|---|---|---|
| Problem scoping | You don't design before you understand | Ask about users, use cases, scale, NFRs; write them down |
| Structured thinking | A plan, not a stream of boxes | Announce the steps and keep a visible agenda |
| Trade-off reasoning | Every choice has a cost | "Option A vs B; I choose A because…" |
| Depth | You can go below the box level | Deep-dive: data partitioning, cache invalidation, idempotency |
| Pragmatism | No over-engineering | Start with a monolith + DB; scale out when numbers demand it |
| Communication | You lead the discussion and listen to hints | Check in every ~10 minutes: "Shall I go deeper here or move on?" |

For a **Solution Architect** role add: cost awareness, security/compliance, team and delivery constraints (who builds and runs it), and an evolution path (v1 → v2).

---

## 2. The framework with a time budget (45–60 min)

```mermaid
flowchart LR
    A[1. Clarify<br/>5–8 min] --> B[2. Estimate<br/>3–5 min]
    B --> C[3. API + data model<br/>5 min]
    C --> D[4. High-level design<br/>10 min]
    D --> E[5. Deep dive<br/>15 min]
    E --> F[6. Bottlenecks, failures,<br/>evolution 5 min]
```

### Step 1 — Clarify requirements
- **Functional:** the 3–5 core use cases. Explicitly park the rest: "Out of scope: analytics, admin UI."
- **Non-functional:** read/write ratio, latency target (p99), availability (99.9 vs 99.99), consistency needs, data retention, regions, compliance (GDPR, PII).
- **Constraints:** team size, existing stack (.NET, Umbraco, AWS), budget, time to market.

Write them as **quality-attribute scenarios**: "When 10k users open the home page at once, p99 < 300 ms."

### Step 2 — Back-of-envelope estimation
QPS (average and peak), storage per year, bandwidth, cache size. Round aggressively. See [[Back-of-envelope estimation]].

### Step 3 — API and data model
```csharp
// Sketch the contract first: it fixes the scope and reveals access patterns
app.MapPost("/api/urls", (CreateUrlRequest req) => ...);      // write path
app.MapGet("/{code}", (string code) => ...);                   // hot read path

public sealed record CreateUrlRequest(string LongUrl, DateTimeOffset? ExpiresAt);
public sealed record UrlMapping(string Code, string LongUrl, DateTimeOffset CreatedAt, DateTimeOffset? ExpiresAt);
```
Access patterns ("get by code", "list by user") drive the storage choice and the partition key.

### Step 4 — High-level design
Client → CDN → load balancer → stateless API → cache → database, plus async parts (queue, workers). Keep it to ~6–8 boxes. Name the **data flow** for one read and one write.

### Step 5 — Deep dive
Pick the 1–2 hardest parts (or the ones the interviewer points at): ID generation, hot keys, fan-out, consistency between services, search indexing. This is where seniority shows.

### Step 6 — Bottlenecks, failures, evolution
- **Single points of failure**, what happens when the cache / DB / queue is down.
- **Observability**: what you measure (RED metrics, SLOs).
- **Evolution**: "At 10× I would shard by X, add read replicas, move Y to async."

---

## 3. How it works inside: turning requirements into decisions

| Requirement | Typical decision |
|---|---|
| Read-heavy (100:1) | Cache-aside + CDN, read replicas |
| Write-heavy, bursty | Queue + workers, batch writes, partitioning |
| Strong consistency on money/stock | Single-leader SQL, transactions, idempotency keys |
| Global low latency | CDN, edge cache, multi-region read replicas |
| Many independent teams | Modular monolith → services along bounded contexts |
| Long-running workflows | Durable execution / saga, not a synchronous chain |
| Unpredictable traffic, small team | Managed/serverless services |

The architect's habit: **every box must be justified by a row in this table**. If no requirement asks for Kafka, Kafka is not on the diagram.

---

## 4. Phrases that show trade-off thinking

- "There are two options here. **A** gives us X but costs Y. **B**… Given our requirement of Z, I'd go with A."
- "This is a **one-way door** (hard to reverse: data model, partition key), so I'd spend more time on it. That one is a **two-way door**, I'd pick the simplest and move on."
- "I'd record this as an **ADR**: context, decision, consequences."
- "What would make me change my mind: if writes grow beyond ~5k/s."

---

## Comparison table: weak vs strong candidate

| | Weak answer | Strong answer |
|---|---|---|
| First 5 minutes | Draws boxes immediately | Asks questions, writes NFRs |
| Scale | "It needs to scale" | "~2k QPS peak, 500 GB/year → one Postgres + replicas is enough" |
| Technology | Name-drops Kafka, K8s, microservices | Picks the simplest thing that meets the numbers |
| Trade-offs | One option, presented as truth | 2 options, explicit choice and its cost |
| Failure modes | Ignored | Timeouts, retries, idempotency, degraded mode |
| Time | Runs out before the deep dive | Keeps an agenda, checks in with the interviewer |
| Ending | "That's it" | Summary + what to do next at 10× |

---

## Pitfalls

> [!warning] Pitfall 1: designing for Google scale
> Sharding, multi-region and Kafka for 50 requests per second. Over-engineering is read as poor judgement. Let the numbers from step 2 justify every scaling component.

> [!warning] Pitfall 2: monologue
> Talking for 20 minutes without checking in. The interviewer often hints at the part they want to explore ("what about hot keys?"). Pause, ask, follow.

> [!warning] Pitfall 3: skipping non-functional requirements
> Without latency, availability and consistency targets every design is "correct", so none is. NFRs are what make the problem an architecture problem.

> [!warning] Pitfall 4: technology instead of concepts
> "We'll use Redis" is not a design. Say *what* it does ("cache-aside with a 10-minute TTL, invalidated by an event on update") and *why*.

> [!warning] Pitfall 5: no failure story
> A design that only works when everything is up is a junior design. Always cover: what fails, how we detect it, how we degrade.

---

## Likely follow-up questions

- [ ] **What if the requirements are vague and the interviewer won't clarify?** State assumptions explicitly ("I'll assume 10M users, 100:1 read/write"), design for them, and note what changes if they are wrong.
- [ ] **How do you decide what to deep-dive into?** The riskiest or least obvious part (one-way doors, the hot path, consistency boundaries), or whatever the interviewer hints at.
- [ ] **How is an architect interview different from a senior developer one?** More weight on NFRs, cost, security, team/organisational fit, evolution and ADR-style communication; less on algorithms.
- [ ] **How do you handle a component you don't know well?** Say so, describe the property you need ("a log-based broker with replay"), and reason from first principles.
- [ ] **When do you introduce microservices in a design?** When independent deployability or scaling of a bounded context is a real requirement; otherwise start with a modular monolith. See [[Monolith vs microservices vs modular monolith]].
- [ ] **How do you show you've done this in real life?** Anchor decisions in your own experience: "On an Umbraco site with 1M monthly users we cached at the CDN and kept one SQL primary…"

## Related in the vault
- [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design course]] — especially [[Архитектурное мышление и System Design — курс/04 — Метод System Design|04 — Method]], [[Архитектурное мышление и System Design — курс/02 — Quality attributes и сценарии|02 — Quality attributes]], [[Архитектурное мышление и System Design — курс/08 — Trade-off analysis|08 — Trade-off analysis]], [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records|06 — ADR]]
- Katas: [[Design a URL shortener]], [[Design a rate limiter]], [[Design a notification system]], [[Design a CMS-backed website for 1M users]]
- [[Back-of-envelope estimation]]

> [!note] Analogy in one sentence
> A system design interview is a mini architecture review where you are both the architect and the moderator: clarify, quantify, decide, defend, and keep the clock.
