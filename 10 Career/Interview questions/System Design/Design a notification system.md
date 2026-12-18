# Design a notification system

> [!success] Short answer (30 seconds)
> - A notification system takes **events from many producers** ("order shipped", "password reset", "campaign") and delivers them to users over **channels**: email, SMS, push, in-app, Slack/Teams.
> - Core shape: **Notification API / event consumer → preferences + templating → per-channel queues → channel workers → providers** (SES/SendGrid, Twilio, FCM/APNs), with a **delivery status store**.
> - The hard parts are not sending, but **reliability and correctness**: at-least-once delivery + **idempotency keys** (no duplicate SMS), **user preferences and quiet hours**, **priorities** (OTP must not wait behind a 1M-user campaign), **provider rate limits and failover**, and **retries with DLQ**.
> - Producers publish via a **Transactional Outbox** so a notification is never lost or sent for a rolled-back transaction.

---

## 1. Requirements

**Functional**
- Send transactional (OTP, password reset, order status) and bulk (marketing, digest) notifications.
- Channels: email, SMS, mobile push, in-app inbox; extensible.
- User preferences per category and channel, opt-out/unsubscribe, quiet hours, locale.
- Templates with localisation; delivery status tracking.

**Non-functional**
- Transactional: p99 end-to-end < 10 s; OTP < 5 s.
- Bulk: 1M recipients within ~1 hour without hurting transactional traffic.
- **No lost** notifications for critical categories; **no duplicates** for SMS/push (cost + user annoyance).
- Compliance: GDPR, unsubscribe link (CAN-SPAM), PII retention.

**Numbers (example):** 10M users, ~5 notifications/user/day ≈ 50M/day ≈ 600/s average, campaign bursts of 10k/s.

---

## 2. High-level design

```mermaid
flowchart LR
    subgraph Producers
      O[Order service] -->|outbox| B
      A[Auth service] -->|outbox| B
      M[Marketing / campaign tool] --> NAPI
    end
    B[[Event bus]] --> NC[Notification consumer]
    NAPI[Notification API] --> NC
    NC --> P[(Preferences<br/>+ templates)]
    NC --> S[(Notification store<br/>status, idempotency)]
    NC --> QH[[High-priority queues]]
    NC --> QL[[Bulk queues]]
    QH --> EW[Email worker] & SW[SMS worker] & PW[Push worker]
    QL --> EW & SW & PW
    EW --> SES[Email provider]
    SW --> TW[SMS provider A / B]
    PW --> FCM[FCM / APNs]
    SES -. webhooks: delivered, bounced .-> WH[Status webhook API] --> S
```

### Flow for one notification
1. Producer commits business data + an `OrderShipped` event in the **same transaction** (outbox) → relay publishes to the bus.
2. **Notification consumer** maps the event to a notification type, loads user **preferences** (cached), resolves channels, renders the **template** (locale), writes a `Notification` row with an **idempotency key** (`eventId + channel + userId`).
3. Pushes a message to the **channel queue by priority**.
4. **Channel worker** calls the provider with timeout + retry + circuit breaker; records `Sent`/`Failed`.
5. Provider **webhooks** update to `Delivered`/`Bounced`/`Opened`; hard bounces mark the address invalid.

---

## 3. Deep dive: reliability and no duplicates

At-least-once delivery means **any step can repeat**. Make each step idempotent:

```csharp
public sealed class SmsWorker(AppDbContext db, ISmsProvider provider, ILogger<SmsWorker> log)
{
    public async Task HandleAsync(SendSms msg, CancellationToken ct)
    {
        // 1. Claim the notification atomically: only one worker moves Pending → Sending
        var claimed = await db.Notifications
            .Where(n => n.Id == msg.NotificationId && n.Status == NotificationStatus.Pending)
            .ExecuteUpdateAsync(s => s.SetProperty(n => n.Status, NotificationStatus.Sending), ct);

        if (claimed == 0) { log.LogInformation("Duplicate {Id}, skipping", msg.NotificationId); return; }

        // 2. Provider-level idempotency key, if the provider supports it
        var result = await provider.SendAsync(msg.Phone, msg.Text, idempotencyKey: msg.NotificationId.ToString(), ct);

        await db.Notifications.Where(n => n.Id == msg.NotificationId)
            .ExecuteUpdateAsync(s => s
                .SetProperty(n => n.Status, result.Ok ? NotificationStatus.Sent : NotificationStatus.Failed)
                .SetProperty(n => n.ProviderMessageId, result.MessageId), ct);
    }
}
```

- The gap between "provider accepted" and "status saved" can still produce a duplicate after a crash. That window is acceptable for email, should be minimised for SMS (provider idempotency keys, short timeouts), and is the reason "exactly-once" is really **effectively-once**. See [[Exactly-once delivery — myth or reality]].
- Stuck `Sending` rows → a sweeper job retries after a timeout.
- Retries: exponential backoff + jitter; after N attempts → **DLQ** + alert; failover to a **secondary SMS provider** if the primary's circuit is open.

---

## 4. Deep dive: priorities, bulk and rate limits

- **Separate queues per priority** (and often per channel): OTP never waits behind a campaign. With RabbitMQ use separate queues + dedicated consumers; with Kafka use separate topics.
- **Bulk fan-out:** a campaign for 1M users is not 1M API calls from the marketing tool. The API accepts **one campaign job**; a fan-out worker pages through the audience segment and enqueues in batches.
- **Provider limits:** email providers and SMS providers have per-second quotas; workers use an outbound **rate limiter** (token bucket) per provider account. See [[Design a rate limiter]].
- **Quiet hours / digest:** non-urgent notifications are delayed (scheduled delivery) or batched into a digest. Needs a scheduler (delayed messages, a `scheduled_at` column + poller, or a job scheduler).

---

## 5. Data model

| Table | Key fields |
|---|---|
| `notification_types` | code, category (transactional/marketing), default channels, priority |
| `templates` | type, channel, locale, version, body |
| `user_preferences` | user_id, category, channel, enabled, quiet_hours, timezone |
| `notifications` | id, idempotency_key (unique), user_id, type, channel, status, attempts, provider_message_id, created_at |
| `device_tokens` | user_id, platform, token, last_seen |

The `notifications` table grows fast: partition by date, keep ~90 days hot, archive the rest (and strip PII).

---

## Comparison table: build vs buy

| Option | Pros | Cons | When |
|---|---|---|---|
| Build on queues + providers | Full control, cheap at scale, fits existing EDA | You own retries, preferences, templates, UI | Platform team, many products |
| Managed (AWS SNS/Pinpoint-like, Azure Communication Services, Notification Hubs) | Less code, built-in channels | Vendor limits, less control over preferences | Small team, few channels ⚠️ check current service names/features |
| SaaS notification platforms (Novu, Knock, Courier…) | Preferences, inbox, templates out of the box | Per-message cost, data residency | Fast time-to-market |
| Workflow tool (n8n) | Quick for internal notifications | Not for high volume / OTP | Ops/internal alerts |

---

## Pitfalls

> [!warning] Pitfall 1: one queue for everything
> A 1M-message campaign blocks password-reset emails for an hour. Separate priorities physically (queues/topics/consumers), not just with a priority field.

> [!warning] Pitfall 2: publishing the event outside the transaction
> `SaveChanges()` then `bus.Publish()` — if the process dies between them, the user never gets "order shipped"; publish before commit and you may notify about a rolled-back order. Use the outbox.

> [!warning] Pitfall 3: ignoring preferences and unsubscribe
> Legal risk (GDPR, CAN-SPAM) and domain reputation damage. Preferences are a core part of the design, not a UI afterthought.

> [!warning] Pitfall 4: retrying hard failures
> Retrying an invalid phone number or a hard-bounced email wastes money and hurts sender reputation. Classify errors: transient → retry; permanent → mark invalid, stop.

---

## Likely follow-up questions

- [ ] **How do you guarantee an OTP arrives fast?** Dedicated high-priority queue and workers, short provider timeout, failover to a second provider, monitor end-to-end latency SLO.
- [ ] **How do you avoid sending the same notification twice?** Idempotency key per (event, user, channel) with a unique constraint + atomic status transition; provider idempotency keys where available.
- [ ] **How do you implement an in-app inbox?** Store notifications per user, read via a paginated API; real-time update via SignalR/WebSockets; unread counter cached in Redis.
- [ ] **How do you handle device token churn for push?** Update tokens on app start, remove tokens on "unregistered" responses from FCM/APNs.
- [ ] **How do you send at 9:00 in each user's timezone?** Store timezone in preferences; schedule per timezone bucket; a scheduler releases batches at local time.
- [ ] **How would you observe it?** Per channel: sent/delivered/failed rates, end-to-end latency, queue depth, DLQ size, provider error rate; trace from producer event to provider call.

## Related in the vault
- [[Архитектурное мышление и System Design — курс/12 — Kata — Notification platform и RAG platform|System Design course — Kata 12]]
- [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA course]] — [[Event-Driven Architecture и брокеры — курс/11 — DLQ, poison messages и replay|DLQ and replay]]
- [[Transactional Outbox]] · [[Idempotency]] · [[At-Least-Once Delivery]] · [[Saga Pattern]]
- [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience course]]
- [[Design a rate limiter]] · [[Exactly-once delivery — myth or reality]] · [[Outbox vs CDC]]

> [!note] Analogy in one sentence
> A notification system is a post office: accepting letters is easy; sorting by priority, respecting "no junk mail" stickers, never delivering twice and tracking every parcel is the actual job.
