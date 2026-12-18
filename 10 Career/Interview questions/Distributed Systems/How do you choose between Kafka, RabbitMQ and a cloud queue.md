# How do you choose between Kafka, RabbitMQ and a cloud queue?

> [!success] Short answer (30 seconds)
> - They are different **models**: **Kafka** is a **distributed log** (messages are retained and **replayable**, consumers track offsets, ordering per partition, huge throughput). **RabbitMQ** is a **smart broker** (flexible routing via exchanges, per-message ack, message is gone once consumed). **Cloud queues** (SQS/SNS/EventBridge, Azure Service Bus/Event Grid) are **managed** — no ops, pay per use, integrated with IAM and serverless.
> - Choose by: **(1) replay / event streaming needed?** → Kafka (or Kinesis / Event Hubs). **(2) task queues, routing, request/reply, priorities?** → RabbitMQ or Service Bus. **(3) small team, cloud-native, no broker ops?** → SQS/SNS or Service Bus.
> - In .NET, put **MassTransit / NServiceBus / Wolverine** on top so the transport is a config choice, and record the decision in an ADR with throughput, ordering, retention, ops cost and lock-in.

---

## 1. The mental models

```
RabbitMQ (queue / smart broker)          Kafka (log / dumb broker, smart consumer)
 Producer → Exchange ──binding──► Queue    Producer → Topic [P0][P1][P2] (append-only, retained N days)
                      └─binding─► Queue    Consumer group A reads offsets 120..   Consumer group B replays from 0
 consumer acks → message deleted          nothing deleted on read; retention/compaction cleans up
```

- **Queue semantics:** competing consumers, each message processed by one consumer, then removed. Great for **work distribution** (commands, jobs).
- **Log semantics:** every consumer group gets **all** messages and can **rewind**. Great for **event streaming**, event sourcing feeds, analytics, CDC, rebuilding read models.
- **Pub/sub services** (SNS, EventBridge, Event Grid): fan-out and content-based routing, usually in front of queues.

---

## 2. Decision criteria

| Criterion | Kafka | RabbitMQ | AWS SQS/SNS/EventBridge | Azure Service Bus |
|---|---|---|---|---|
| Model | Partitioned log | Exchanges + queues (+ Streams since 3.9) | Queue / topic fan-out / event bus | Queues + topics/subscriptions |
| Replay | ✅ by offset, retention or compaction | ❌ (✅ with RabbitMQ Streams) | ❌ (EventBridge archive & replay ✅) | ❌ |
| Ordering | Per partition | Per queue (single consumer) | FIFO queues per message group | Sessions per session ID |
| Throughput | Very high (millions msg/s cluster) | High (tens of thousands msg/s per node) | Standard SQS ~unlimited; FIFO limited ⚠️ check current quotas | Tier-dependent (Premium = dedicated MUs) |
| Routing | By key → partition; consumers filter | Rich: direct/topic/fanout/headers | SNS filter policies, EventBridge rules | SQL/correlation filters on subscriptions |
| Delay / scheduling | ❌ native | Delayed-message plugin / TTL+DLX | SQS delay ≤ 15 min, EventBridge Scheduler | ✅ scheduled messages |
| Transactions / dedup | EOS (idempotent producer + transactions) | Publisher confirms | FIFO dedup (5 min) | Transactions, duplicate detection |
| DLQ | Pattern (retry/DLT topics) | ✅ DLX | ✅ redrive policy | ✅ built in |
| Ops | Heavy (managed: Confluent, MSK, Event Hubs Kafka API) | Moderate (Amazon MQ / CloudAMQP) | None | None |
| Lock-in | Low (protocol widely supported) | Low (AMQP 0-9-1) | High | High (AMQP 1.0 helps a bit) |

---

## 3. Typical answers by scenario

| Scenario | Pick | Why |
|---|---|---|
| Background jobs, email sending, PDF generation in an ASP.NET Core app on AWS | **SQS** (+ Lambda or worker) | Zero ops, scales to zero, DLQ built in |
| Enterprise integration on Azure with ordered per-customer processing, sessions, scheduled messages | **Azure Service Bus** | Sessions, transactions, scheduling |
| Event-driven microservices, 5–20 services, on-prem or k8s, rich routing, request/reply | **RabbitMQ** | Flexible routing, mature .NET clients, cheap to run |
| Clickstream / IoT telemetry, multiple downstream consumers, replay to rebuild projections, CDC | **Kafka** (or Kinesis / Event Hubs) | Retention + replay + partition scaling |
| SaaS/integration events between AWS services and partners | **EventBridge** | Rules, schema registry, archive/replay, cross-account |
| IoT devices (ESP32) | **MQTT** broker bridged to AMQP/Kafka | Lightweight protocol for constrained devices |

---

## 4. Keep the transport swappable in .NET

```csharp
builder.Services.AddMassTransit(x =>
{
    x.AddConsumers(typeof(Program).Assembly);

    if (builder.Environment.IsDevelopment())
        x.UsingRabbitMq((ctx, cfg) => cfg.ConfigureEndpoints(ctx));
    else
        x.UsingAmazonSqs((ctx, cfg) =>
        {
            cfg.Host("eu-central-1", _ => { });   // credentials from IAM role
            cfg.ConfigureEndpoints(ctx);
        });
});
```
Kafka in MassTransit is a **Rider** (log semantics differ — offsets, partitions), so it's not a drop-in swap; many teams use **Confluent.Kafka** directly for streaming and MassTransit for commands. ⚠️ MassTransit v9 is commercially licensed; evaluate Wolverine / NServiceBus / raw SDKs accordingly.

How Kafka scales inside: a topic has **P partitions**; a consumer group has at most P active consumers; the key hash picks the partition, so **same key = same order**. Increasing partitions later re-maps keys (breaks ordering for existing keys) — size partitions up front.

How RabbitMQ scales inside: queues live on a node (quorum queues replicate via Raft); scale by more queues/consumers; one hot queue is a bottleneck. Use **quorum queues** (not classic mirrored, removed in 4.0) for durability.

---

## 5. ADR template (short)

```
Context: 12 services, ~2k msg/s peak, AWS, team of 6 with no Kafka experience.
Need: commands + integration events, per-order ordering, 7-day replay for one analytics consumer.
Options: SQS/SNS+EventBridge | Amazon MQ (RabbitMQ) | MSK (Kafka)
Decision: SNS → SQS FIFO for commands/events; EventBridge archive for the analytics replay.
Consequences: no broker ops; AWS lock-in mitigated by MassTransit; FIFO throughput quota to monitor;
revisit Kafka/MSK if > 3 consumers need replay or throughput > 10k msg/s.
```

---

## Pitfalls

> [!warning] Pitfall 1: Kafka as a job queue
> One slow message blocks its partition (head-of-line blocking), no per-message ack, no native delay/retry. Use a queue for work, a log for events.

> [!warning] Pitfall 2: RabbitMQ as an event store
> Once consumed, the message is gone. A new consumer can't catch up on history. Use Streams or Kafka if replay is a requirement.

> [!warning] Pitfall 3: choosing by CV appeal
> Kafka's ops cost (partitions, rebalancing, retention, schema registry) is real. For < a few thousand msg/s and no replay need, a managed queue wins on TCO.

> [!warning] Pitfall 4: ignoring payload limits
> SQS 256 KB, Service Bus 256 KB (Standard) / up to 100 MB (Premium), Kafka 1 MB default. Use the **claim-check** pattern (store blob in S3/Blob, send a reference).

> [!warning] Pitfall 5: no DLQ / poison-message strategy
> Without one, a bad message is retried forever or silently dropped. Define retry → DLQ → alert → replay as part of the design.

---

## Likely follow-up questions

- [ ] **How do you get ordering in SQS / Service Bus?** SQS FIFO with `MessageGroupId`; Service Bus sessions with `SessionId`. Order is per group/session, not global.
- [ ] **What's log compaction?** Kafka keeps only the latest record per key — a table-like topic for state (e.g. latest customer profile).
- [ ] **How do consumer groups rebalance?** When members join/leave, partitions are reassigned; cooperative rebalancing (incremental) reduces stop-the-world pauses.
- [ ] **Kafka vs Event Hubs vs Kinesis?** Same log model; Event Hubs exposes a Kafka-compatible endpoint; Kinesis uses shards with per-shard limits. Managed = less ops, more lock-in.
- [ ] **When is RabbitMQ Streams enough?** Moderate replay needs within an existing RabbitMQ estate, without running Kafka.
- [ ] **How do you version message contracts?** Additive changes, tolerant readers, schema registry (Avro/Protobuf), AsyncAPI docs.
- [ ] **What would make you switch later?** Replay needed by multiple consumers, throughput beyond quotas, or multi-cloud requirements.

> [!note] One-line analogy
> RabbitMQ is a post office that routes letters and forgets them after delivery; Kafka is a newspaper archive where every subscriber reads at their own pace and can go back to last week's issue; a cloud queue is the courier service you rent instead of running a post office.

## Related in the vault
- [[Event-Driven Architecture и брокеры — курс/14 — Выбор брокера и ADR|EDA — Choosing a broker + ADR]] · [[Event-Driven Architecture и брокеры — курс/02 — RabbitMQ глубже|RabbitMQ deeper]] · [[Event-Driven Architecture и брокеры — курс/03 — Kafka для .NET-архитектора|Kafka for .NET architects]]
- [[Event-Driven Architecture и брокеры — курс/04 — Azure Service Bus|Azure Service Bus]] · [[Event-Driven Architecture и брокеры — курс/05 — AWS SQS, SNS и EventBridge|SQS, SNS, EventBridge]] · [[Event-Driven Architecture и брокеры — курс/07 — Ordering и partitioning|Ordering & partitioning]] · [[Event-Driven Architecture и брокеры — курс/12 — MQTT для IoT и мост в AMQP|MQTT bridge]]
- [[RabbitMQ — basic]] · [[At-Least-Once Delivery]]
- Sibling questions: [[Exactly-once delivery — myth or reality]], [[Outbox vs CDC]]
