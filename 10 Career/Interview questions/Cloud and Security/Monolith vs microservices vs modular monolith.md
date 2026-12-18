# Monolith vs microservices vs modular monolith — how do you choose?

> [!success] Short answer (30 seconds)
> - These are **deployment and team-topology choices**, not quality levels. A monolith is one deployable unit; microservices are many independently deployable units, each owning its data; a **modular monolith** is one deployable unit with **hard internal module boundaries** (own schema, public contracts, no reaching into another module's tables).
> - Microservices buy **independent deployment, independent scaling and team autonomy**. They cost **network failures, distributed data consistency, observability, platform work** — the "microservice premium".
> - My default for a new product or a team under ~30 engineers: **modular monolith first**, boundaries found with DDD (bounded contexts), then **extract a service only when a module has a real driver**: a different scaling profile, a different release cadence, a separate team, or a different security/compliance boundary.
> - The decision is reversible only if boundaries are clean. A **distributed monolith** (services that must deploy together and share a database) is the worst of both worlds.

---

## 1. The three styles in one picture

```mermaid
flowchart LR
  subgraph M[Classic monolith]
    UI1[UI] --> BL1[Business logic - everything calls everything] --> DB1[(One schema)]
  end
  subgraph MM[Modular monolith]
    API[Host] --> O[Orders module] & C[Catalog module] & P[Payments module]
    O -. public contract / in-process events .-> P
    O --> S1[(orders schema)]
    C --> S2[(catalog schema)]
    P --> S3[(payments schema)]
  end
  subgraph MS[Microservices]
    GW[API gateway] --> OS[Orders svc] & CS[Catalog svc] & PS[Payments svc]
    OS -- events via broker --> PS
    OS --> D1[(DB)]
    CS --> D2[(DB)]
    PS --> D3[(DB)]
  end
```

The modular monolith and microservices have the **same logical boundaries**. The only difference is whether a boundary crossing is a **method call** or a **network call**. That is why the modular monolith is the cheapest way to keep the microservices option open.

---

## 2. How a modular monolith works inside (.NET)

Rules that make the boundaries real, not just folders:

1. **One project per module**, with `internal` everything except a small `Contracts` surface.
2. **One DB schema (or DbContext) per module**; no cross-module joins, no shared entities.
3. Modules talk via **public interfaces** (sync) or **in-process domain/integration events** (async), ideally through an outbox so that extraction later is just swapping the transport.
4. **Architecture tests** fail the build when a module references another module's internals.

```csharp
// Orders.Contracts — the only thing other modules may reference
public interface IOrdersApi
{
    Task<OrderSummary?> GetSummaryAsync(Guid orderId, CancellationToken ct);
}
public sealed record OrderPlaced(Guid OrderId, decimal Total) : IIntegrationEvent;

// Orders module registration — everything else is internal
public static class OrdersModule
{
    public static IServiceCollection AddOrdersModule(this IServiceCollection services, IConfiguration cfg)
    {
        services.AddDbContext<OrdersDbContext>(o =>
            o.UseNpgsql(cfg.GetConnectionString("Main"),
                        x => x.MigrationsHistoryTable("__ef_history", "orders")));
        services.AddScoped<IOrdersApi, OrdersApi>();      // OrdersApi is internal sealed
        return services;
    }
}

// Program.cs
builder.Services.AddOrdersModule(builder.Configuration)
                .AddCatalogModule(builder.Configuration)
                .AddPaymentsModule(builder.Configuration);
```

```csharp
// Architecture test (NetArchTest) — boundaries enforced in CI
[Fact]
public void Payments_must_not_depend_on_Orders_internals() =>
    Types.InAssembly(typeof(PaymentsModule).Assembly)
         .ShouldNot().HaveDependencyOn("Orders.Core")
         .GetResult().IsSuccessful.Should().BeTrue();
```

**Extraction path** (strangler fig): the module already owns its schema and talks via contracts → move the project into its own host → replace `IOrdersApi` in-process implementation with an HTTP/gRPC client → switch in-process events to a broker (the outbox already exists) → move the schema to its own database.

---

## 3. What microservices really cost

| Concern | In-process | Over the network |
|---|---|---|
| Call failure | exception, same process | timeouts, retries, partial failure, retry storms |
| Consistency | one ACID transaction | sagas, outbox, idempotent consumers, eventual consistency |
| Debugging | stack trace | distributed tracing (OpenTelemetry), correlation IDs |
| Refactoring a boundary | IDE rename | versioned contracts, consumer-driven tests, parallel versions |
| Deployment | one pipeline | N pipelines, platform (K8s / Container Apps / ECS), service discovery |
| Local dev | F5 | Aspire / docker compose, test doubles |

Conway's law runs both ways: services map to **teams**. Ten services for four developers means everyone works on everything and pays the distribution tax without getting autonomy.

---

## 4. Decision drivers I use

- **Team size and count.** One team → monolith or modular monolith. Several teams that block each other on releases → candidates for separation.
- **Different scaling profiles.** An image-processing or search-indexing module with 50× the CPU of the rest.
- **Different release cadence or risk.** A pricing engine released daily vs a stable back office.
- **Isolation boundary.** PCI/PII data, a tenant-dedicated component, untrusted plugin code.
- **Technology mismatch.** A Python ML service next to .NET.
- **Organisational maturity.** CI/CD, observability and on-call in place *before* splitting. If you can't run one service well, you can't run twenty.

For CMS-backed sites (Umbraco): the CMS is a monolith by nature; put **satellite services** around it (search indexer, import jobs, notification service) only where a driver exists.

---

## Comparison table

| | Monolith | Modular monolith | Microservices |
|---|---|---|---|
| Deployable units | 1 | 1 | N |
| Boundaries | conventions, usually eroded | enforced (projects, schemas, arch tests) | enforced by the network |
| Data | shared schema | schema per module, one DB server | DB per service |
| Transactions | ACID | ACID inside a module; events between | sagas / eventual consistency |
| Scaling | whole app | whole app | per service |
| Team autonomy | low | medium | high |
| Ops cost | low | low | high (platform, tracing, on-call) |
| Failure modes | in-process | in-process | network, partial, cascading |
| Best for | small apps, MVPs | most products, 1–5 teams | many teams, divergent scaling/compliance |

---

## Pitfalls

> [!warning] Pitfall 1: the distributed monolith
> Services that share a database, call each other synchronously in long chains and must be deployed in a fixed order. You pay for distribution and get none of the independence. Test: "Can I deploy service A today without touching B?"

> [!warning] Pitfall 2: splitting by technical layer
> "UserService, EmailService, DataService" split by layer instead of business capability produces chatty, tightly coupled services. Split by **bounded context**.

> [!warning] Pitfall 3: microservices as a fix for a messy codebase
> A big ball of mud split across the network becomes a distributed big ball of mud. Fix boundaries in-process first; the modular monolith is that exercise.

> [!warning] Pitfall 4: a modular monolith without enforcement
> Without architecture tests and per-module schemas, modules decay into a classic monolith within a year. Boundaries need a CI gate.

---

## Likely follow-up questions

- [ ] **When would you go straight to microservices?** Multiple teams from day one, clearly known bounded contexts (e.g. a rewrite of a well-understood system), very different scaling or compliance needs, and a platform team already in place.
- [ ] **How do you find module boundaries?** Event Storming and bounded contexts: look for language changes, different owners, different rates of change. Validate by checking which data each use case touches.
- [ ] **How do modules communicate in a modular monolith?** Sync through public contracts (interfaces/mediator), async through in-process events with an outbox, so extraction later only swaps the transport.
- [ ] **How do you extract a service safely?** Strangler fig: route a slice of traffic through a facade, add an anti-corruption layer, dual-run, move data via CDC or a one-off migration, then cut over.
- [ ] **One database or many in a modular monolith?** One server, separate schemas and DbContexts. No cross-schema joins; read models via events if a module needs another's data.
- [ ] **What is the microservice premium?** The fixed cost of distribution — platform, observability, contract versioning, eventual consistency — that pays back only above a certain team/scale size.
- [ ] **How does Conway's law apply?** System structure mirrors team communication; design service boundaries and team boundaries together (inverse Conway manoeuvre).
- [ ] **What metrics tell you the split worked?** DORA metrics per team (deployment frequency, lead time), fewer cross-team release dependencies, independent scaling cost.

> [!note] .NET analogy in one sentence
> A modular monolith is a solution where each module is a project with `internal` everything and a thin `Contracts` assembly; microservices are what you get when you replace those project references with `HttpClient`s — and inherit everything that can go wrong on a network.

## Related in the vault

- [[DDD и модульный монолит — курс/06 — Модульный монолит в .NET|DDD course — modular monolith in .NET]]
- [[DDD и модульный монолит — курс/04 — Bounded contexts и context mapping|DDD — bounded contexts]]
- [[DDD и модульный монолит — курс/12 — Выделение сервиса из монолита|DDD — extracting a service]]
- [[Архитектурное мышление и System Design — курс/09 — Архитектурные стили|System Design — architecture styles]]
- [[Архитектурное мышление и System Design — курс/10 — Fitness functions и architecture tests|Fitness functions and architecture tests]]
- [[Миграции и модернизация — курс/02 — Strangler Fig и Branch by Abstraction|Strangler Fig]]
- [[Transactional Outbox]] · [[Saga Pattern]] · [[Idempotency]]
- [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience]]
- Sibling: [[Choosing compute on AWS or Azure for ASP.NET Core]], [[Multi-region and DR — RTO and RPO]]
