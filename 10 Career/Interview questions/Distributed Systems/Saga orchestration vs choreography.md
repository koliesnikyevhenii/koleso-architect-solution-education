# Saga: orchestration vs choreography — which do you choose?

> [!success] Short answer (30 seconds)
> - A **saga** replaces one distributed ACID transaction with a **sequence of local transactions**, each with a **compensating action** that semantically undoes it if a later step fails.
> - **Choreography:** no central brain; each service reacts to events and emits new ones. Low coupling, easy to start, but the flow is **implicit** — hard to see, test and change when it has more than ~3–4 steps.
> - **Orchestration:** a central **orchestrator** (state machine) sends commands and tracks state. The flow is **explicit**, observable and easy to change, at the cost of a coordinating component that knows all participants.
> - Rule of thumb: choreography for short, stable flows with loose ownership; orchestration for business-critical, multi-step flows with timeouts, compensations and humans in the loop — often with a **durable execution** engine (MassTransit state machine, Temporal, Durable Functions, Step Functions).

---

## 1. The problem

Place order = reserve stock (Inventory DB) + charge card (Payments) + create shipment (Shipping). Three databases, no 2PC. If payment fails after stock is reserved, stock must be released.

Sagas give **ACD, not I**: there's no isolation — other transactions can see intermediate states ("stock reserved, not yet paid"). You design around it with **semantic locks** (status `Pending`), commutative updates, and re-reading values.

---

## 2. Choreography

```mermaid
sequenceDiagram
    participant O as Orders
    participant I as Inventory
    participant P as Payments
    participant S as Shipping
    O->>I: OrderPlaced (event)
    I->>P: StockReserved
    P->>S: PaymentCaptured
    S->>O: ShipmentCreated
    Note over P,I: on failure: PaymentFailed → Inventory releases stock → Orders cancels
```

```csharp
// Inventory reacts to OrderPlaced and to PaymentFailed — it knows only events, not the flow
public sealed class InventoryConsumers(InventoryDb db, IPublishEndpoint bus)
    : IConsumer<OrderPlaced>, IConsumer<PaymentFailed>
{
    public async Task Consume(ConsumeContext<OrderPlaced> ctx)
    {
        var ok = await db.TryReserveAsync(ctx.Message.OrderId, ctx.Message.Lines);
        await (ok
            ? bus.Publish(new StockReserved(ctx.Message.OrderId, ctx.Message.Total))
            : bus.Publish(new StockReservationFailed(ctx.Message.OrderId)));
    }

    public Task Consume(ConsumeContext<PaymentFailed> ctx) =>
        db.ReleaseAsync(ctx.Message.OrderId);   // compensation
}
```

**Pros:** no single point of control, services evolve independently, natural fit for EDA.
**Cons:** "where is my order?" requires correlating logs across services; cyclic event dependencies; adding a step means changing several services; timeouts ("payment never answered") have no obvious owner.

---

## 3. Orchestration

```mermaid
stateDiagram-v2
    [*] --> ReservingStock
    ReservingStock --> Charging: StockReserved
    ReservingStock --> Cancelled: StockReservationFailed
    Charging --> Shipping: PaymentCaptured
    Charging --> Compensating: PaymentFailed / timeout
    Compensating --> Cancelled: StockReleased
    Shipping --> Completed: ShipmentCreated
```

```csharp
// MassTransit saga state machine (v8): state persisted in EF Core / Redis / Mongo
public sealed class OrderSaga : MassTransitStateMachine<OrderState>
{
    public State Reserving { get; private set; } = null!;
    public State Charging  { get; private set; } = null!;
    public Event<OrderPlaced> Placed { get; private set; } = null!;
    public Event<StockReserved> Reserved { get; private set; } = null!;
    public Event<PaymentFailed> PayFailed { get; private set; } = null!;

    public OrderSaga()
    {
        InstanceState(x => x.CurrentState);
        Event(() => Placed,    e => e.CorrelateById(m => m.Message.OrderId));
        Event(() => Reserved,  e => e.CorrelateById(m => m.Message.OrderId));
        Event(() => PayFailed, e => e.CorrelateById(m => m.Message.OrderId));

        Initially(When(Placed)
            .Send(ctx => new ReserveStock(ctx.Message.OrderId, ctx.Message.Lines))
            .TransitionTo(Reserving));

        During(Reserving, When(Reserved)
            .Send(ctx => new ChargeCard(ctx.Message.OrderId, ctx.Message.Total))
            .TransitionTo(Charging));

        During(Charging, When(PayFailed)
            .Send(ctx => new ReleaseStock(ctx.Message.OrderId))   // compensation command
            .Finalize());
    }
}
```

How it works inside: the orchestrator's state row is loaded by correlation ID, the transition runs, outgoing commands go through the **outbox**, and state + outbox commit in one transaction. Concurrency uses optimistic (row version) or pessimistic locking per saga instance. Timeouts are **scheduled messages** (Quartz/Hangfire/broker delayed delivery).

**Durable execution** engines go further: you write normal `async` code and the engine checkpoints and replays it:

```csharp
// Azure Durable Functions (isolated worker) orchestrator
[Function(nameof(PlaceOrder))]
public static async Task PlaceOrder([OrchestrationTrigger] TaskOrchestrationContext ctx)
{
    var order = ctx.GetInput<Order>()!;
    await ctx.CallActivityAsync(nameof(ReserveStock), order);
    try { await ctx.CallActivityAsync(nameof(ChargeCard), order); }
    catch (TaskFailedException)
    {
        await ctx.CallActivityAsync(nameof(ReleaseStock), order);   // compensation
        throw;
    }
    await ctx.CallActivityAsync(nameof(CreateShipment), order);
}
```
Orchestrator code must be **deterministic** (no `DateTime.Now`, `Guid.NewGuid()`, direct I/O) because it's replayed from history.

---

## 4. Compensation design

| Step | Action | Compensation | Notes |
|---|---|---|---|
| 1 | Reserve stock | Release stock | Compensatable |
| 2 | Charge card | Refund | Compensatable, but costs fees → do it late |
| 3 | Create shipment | — | **Pivot**: after this the saga only goes forward |
| 4 | Send confirmation email | — | Retriable, can't be undone → put last |

Order steps as **compensatable → pivot → retriable**. Compensations must be **idempotent** and **retried until success** — they can't "fail" in a business sense.

---

## Comparison table

| | Choreography | Orchestration |
|---|---|---|
| Control | Distributed, event reactions | Central state machine |
| Coupling | Services know events only | Orchestrator knows all participants' commands |
| Visibility of the flow | Implicit; needs tracing to reconstruct | Explicit; state queryable per instance |
| Adding a step | Change several services | Change the orchestrator |
| Timeouts / deadlines | Awkward, no owner | Natural (scheduled messages, timers) |
| Testing | Integration tests across services | Unit-test the state machine |
| Single point of failure | No | Orchestrator (mitigated: it's just a scalable service + DB) |
| Best for | 2–4 steps, stable, cross-team autonomy | Long-running, many steps, compensations, human approval |
| .NET tooling | MassTransit/NServiceBus consumers, Wolverine | MassTransit state machines, NServiceBus sagas, Temporal .NET SDK, Durable Functions, Step Functions |

---

## Pitfalls

> [!warning] Pitfall 1: forgetting the lack of isolation
> A customer sees "stock reserved" and another saga reads the same inventory. Use semantic locks (`Pending` status), and design reads that tolerate in-flight sagas.

> [!warning] Pitfall 2: non-idempotent steps
> Every step and compensation receives commands at-least-once. A double refund is as bad as a missed one. See [[Idempotency]].

> [!warning] Pitfall 3: the orchestrator becomes a god service
> Business rules creep in. Keep the orchestrator about **sequencing**; domain decisions stay in the participating services.

> [!warning] Pitfall 4: choreography "event spaghetti"
> Ten services reacting to each other's events with no diagram. If you can't draw the flow from memory, switch to orchestration or at least document it with AsyncAPI.

> [!warning] Pitfall 5: non-deterministic orchestrator code (durable engines)
> `DateTime.UtcNow` or HTTP calls inside a Durable Functions / Temporal workflow break replay. Use `ctx.CurrentUtcDateTime` and activities.

---

## Likely follow-up questions

- [ ] **Why not 2PC?** Blocking coordinator, poor availability, not supported by most brokers/NoSQL/cloud services.
- [ ] **What is a pivot transaction?** The go/no-go step; once it commits, the saga can only complete forward.
- [ ] **How do you show the user progress?** The orchestrator's state (or a read model built from saga events) exposed via an API/SignalR.
- [ ] **Can you mix both?** Yes, commonly: orchestration inside a bounded context, choreography (integration events) between contexts.
- [ ] **How do you handle a timeout from Payments?** Schedule a timeout message on entering `Charging`; if it fires first, query payment status (it might have succeeded), then compensate or continue.
- [ ] **Temporal vs MassTransit state machine?** Temporal = code-as-workflow with replay, own cluster; MassTransit = explicit state machine on your broker + DB. Temporal is better for very long, complex flows; MassTransit if you already run it.
- [ ] **Where does n8n fit?** Low-code orchestration for integrations; it lacks replay-based durability, so keep money-moving sagas in code.

> [!note] One-line analogy
> Choreography is a jazz jam where everyone listens and reacts; orchestration is a conductor with a score — easier to rehearse, but someone has to hold the baton.

## Related in the vault
- [[Saga Pattern]] · [[Durable Execution]] · [[Job Orchestration]] · [[Transactional Outbox]] · [[Idempotency]]
- [[Event-Driven Architecture и брокеры — курс/10 — MassTransit|EDA — MassTransit]] · [[Event-Driven Architecture и брокеры — курс/01 — События vs команды vs запросы|Events vs commands]]
- [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n & workflow orchestration]] · [[AWS для архитектора (SAA) — курс/07 — Интеграция — SQS, SNS, EventBridge, Step Functions, Kinesis|Step Functions]]
- Sibling questions: [[Outbox vs CDC]], [[Exactly-once delivery — myth or reality]]
