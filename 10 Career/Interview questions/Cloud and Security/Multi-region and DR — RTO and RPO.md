# Multi-region and DR — what are RTO and RPO, and how do you design for them?

> [!success] Short answer (30 seconds)
> - **RTO** (Recovery Time Objective) = how long the business can be **down**. **RPO** (Recovery Point Objective) = how much **data** (measured in time) it can afford to **lose**. Both are **business** numbers; I get them from the product owner per capability, not from engineering.
> - They drive one of four DR strategies, from cheap/slow to expensive/fast: **backup & restore** (hours, RPO = backup interval) → **pilot light** (tens of minutes) → **warm standby** (minutes) → **multi-site active-active** (near zero).
> - RPO is mostly a **data replication** decision (sync vs async); RTO is mostly an **automation and traffic** decision (IaC, pre-provisioned capacity, DNS/global load balancer failover).
> - Most outages are **not** region failures: bad deploys, bad config, deleted data. DR must cover **logical corruption** (point-in-time restore, immutable backups), and it only exists if it is **tested** with game days.

---

## 1. The timeline

```
        last good replica/backup            disaster              service restored
                  │                             │                         │
──────────────────●─────────────────────────────✖─────────────────────────●──────►
                  │◄──────── RPO (data lost) ───►│◄──── RTO (downtime) ────►│
```

- RPO 0 requires **synchronous** replication (every write committed in two places) — that adds write latency, and across regions that is usually tens of ms ⚠️ depending on distance.
- RTO includes detection, decision ("do we fail over?"), execution and verification. The human decision step is often the longest.

---

## 2. The four strategies

| Strategy | What runs in the DR region | Typical RTO | Typical RPO | Relative cost |
|---|---|---|---|---|
| Backup & restore | nothing; backups copied cross-region | hours | hours (backup interval) | $ |
| Pilot light | data replicated; compute off / scaled to zero | 10s of minutes | minutes / seconds | $$ |
| Warm standby | full stack at reduced size, data replicated | minutes | seconds | $$$ |
| Active-active | full stack serving traffic in both | ~0 – seconds | ~0 (sync) or seconds (async) | $$$$ |

Numbers are typical orders of magnitude, not guarantees; tiering is per capability — checkout may be warm standby while reporting is backup & restore.

---

## 3. How it works inside: the building blocks

**Data (decides RPO)**
- AWS: Aurora Global Database (async storage-level replication, ~1 s lag ⚠️), DynamoDB global tables (multi-writer, last-writer-wins), S3 Cross-Region Replication, AWS Backup cross-region copy.
- Azure: Azure SQL auto-failover groups / geo-replication (async), Cosmos DB multi-region writes with selectable consistency, GRS/GZRS storage, Azure Backup.
- Redis/caches: usually **rebuilt**, not replicated; design so a cold cache is survivable.

**Traffic (decides part of RTO)**
- AWS Route 53 health checks + failover routing, Global Accelerator; Azure Front Door / Traffic Manager.
- Keep DNS TTL low; prefer anycast/edge load balancers where clients cache DNS.

**Compute and config (decides the rest of RTO)**
- Everything in **IaC** (Terraform/Bicep/CDK) so the DR region is reproducible.
- Images in a replicated registry; secrets and keys available in both regions (KMS multi-region keys, Key Vault per region).

```mermaid
flowchart LR
  U[Users] --> FD[Front Door / Route 53<br/>health-checked]
  FD -->|primary| A[Region A<br/>App + Azure SQL primary]
  FD -.->|failover| B[Region B<br/>App scaled down + SQL geo-secondary]
  A -- async geo-replication --> B
  A -- backups / PITR --> V[(Immutable backup vault)]
```

**Application side (.NET)**: the app must tolerate a failover — reconnect, retry idempotently, not cache a stale primary endpoint.

```csharp
// Use the failover-group listener, not a server name, so failover is transparent
// "Server=tcp:myfog.database.windows.net;..."  (⚠️ verify listener DNS format)
builder.Services.AddDbContext<AppDbContext>(o =>
    o.UseSqlServer(cfg.GetConnectionString("Main"),
        sql => sql.EnableRetryOnFailure(maxRetryCount: 6,
                                        maxRetryDelay: TimeSpan.FromSeconds(10),
                                        errorNumbersToAdd: null)));

// Readiness check used by the global load balancer
builder.Services.AddHealthChecks()
    .AddDbContextCheck<AppDbContext>("db", tags: ["ready"]);
app.MapHealthChecks("/health/ready", new() { Predicate = r => r.Tags.Contains("ready") });
```

Writes that may be replayed after failover need **idempotency keys**, otherwise retries during the failover window create duplicates.

---

## 4. My design process

1. **Business impact analysis**: list capabilities, cost of an hour down, cost of losing N minutes of data → RTO/RPO per tier.
2. **Failure modes**: AZ loss (handled by multi-AZ, not DR), region loss, bad deploy, data corruption/ransomware, dependency (IdP, payment provider) outage.
3. **Pick a strategy per tier**; check that dependencies (identity provider, DNS, secrets, third-party APIs) meet the same RTO — the chain is as strong as its weakest link.
4. **Runbook + automation**: who declares disaster, the failover script, the **failback** plan.
5. **Test**: quarterly game day, restore drills (an untested backup is a hope), chaos experiments (AWS FIS, Azure Chaos Studio).

---

## Comparison table: HA vs DR vs backup

| | High availability | Disaster recovery | Backup |
|---|---|---|---|
| Protects against | instance/AZ failure | region loss, large-scale outage | deletion, corruption, ransomware |
| Mechanism | multi-AZ, load balancer, auto-healing | second region, replication, failover | point-in-time copies, immutable vault |
| Automatic? | yes | often semi-automatic (human decision) | manual restore |
| Measured by | availability SLO (99.9…) | RTO / RPO | RPO, restore time |
| Replicates mistakes? | yes | **yes** (a bad delete replicates too) | no — that's the point |

---

## Pitfalls

> [!warning] Pitfall 1: replication is not backup
> A `DELETE` without `WHERE` or a ransomware encryption is replicated to the secondary in seconds. You still need point-in-time restore and immutable, cross-account/cross-subscription backups.

> [!warning] Pitfall 2: the DR region can't actually take the load
> Pilot light assumes you can scale up in the DR region — during a regional event everyone else is scaling there too. Reserve capacity or check quotas for critical tiers.

> [!warning] Pitfall 3: forgotten dependencies
> The app fails over but the identity provider, secrets store, CI/CD, DNS zone or a hard-coded endpoint lives only in the failed region.

> [!warning] Pitfall 4: active-active without a conflict strategy
> Multi-writer databases need a conflict resolution rule (last-writer-wins, CRDTs, region-pinned ownership of records). Otherwise you silently lose updates.

> [!warning] Pitfall 5: never failing back
> The runbook covers failover but not failback; the team runs in the "temporary" region for months with no DR at all.

---

## Likely follow-up questions

- [ ] **Who sets RTO/RPO?** The business, per capability, based on cost of downtime and data loss; the architect translates them into a strategy and a cost, then negotiates.
- [ ] **How do you get RPO = 0 across regions?** Synchronous replication — high write latency and reduced availability (a CAP/PACELC trade-off). Usually RPO 0 is only within a region (multi-AZ sync), seconds across regions.
- [ ] **Is multi-AZ enough?** For most workloads yes for HA; it does not protect against a regional control-plane outage or logical corruption.
- [ ] **How do you test DR?** Scheduled game days that actually fail over production-like environments, restore drills measured against RTO, chaos experiments, and post-test action items.
- [ ] **Automatic or manual failover?** Automatic for stateless traffic (health checks), usually human-approved for the database to avoid split-brain and flapping.
- [ ] **What about the cache and sessions?** Make the app stateless (tokens, distributed session in a replicated store) and accept a cold cache; warm critical keys after failover.
- [ ] **How does this relate to SLOs?** SLOs cover day-to-day availability; RTO/RPO cover rare large incidents. Both feed the error budget discussion.

> [!note] .NET analogy in one sentence
> RPO is how far back your last `SaveChanges()` survives, RTO is how long until `app.Run()` is serving again somewhere else.

## Related in the vault

- [[AWS для архитектора (SAA) — курс/11 — Resilience и Disaster Recovery|AWS — Resilience and DR]]
- [[Azure для архитектора — курс/05 — Данные — Azure SQL, Cosmos DB, Blob, Redis|Azure — data services]]
- [[Azure для архитектора — курс/04 — Networking — VNet integration, private endpoints, Front Door, WAF|Azure — Front Door]]
- [[Архитектура данных — курс/04 — Replication|Data architecture — replication]]
- [[Архитектура данных — курс/03 — Модели согласованности, CAP и PACELC|CAP and PACELC]]
- [[Distributed Systems Resilience — курс/12 — Chaos Engineering|Chaos engineering]] · [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience]]
- [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|SRE]] · [[Idempotency]]
- Sibling: [[Choosing compute on AWS or Azure for ASP.NET Core]], [[Monolith vs microservices vs modular monolith]]
