# Cohesion vs coupling — the OOP question that separates juniors from mid-levels

> [!success] Short answer (30 seconds)
> - **Cohesion** is how strongly the things **inside** one class or module belong together. A highly cohesive class has **one job and one reason to change**.
> - **Coupling** is how much one class or module **depends on others**, and especially on their internals. With low coupling you can change, replace or test a class without touching its neighbours.
> - The goal is **high cohesion and low coupling**, and the two reinforce each other: when related code lives together, fewer wires have to cross module boundaries.
> - **Zero coupling is impossible**, because a system with no dependencies does nothing. The goal is coupling that is **loose** (through abstractions and data, not internals), **stable** (on things that rarely change) and **explicit** (visible in the constructor, not hidden in `static` calls).

---

## 1. Junior vs mid-level: what the interviewer is checking

| | Junior answer | Mid-level answer |
|---|---|---|
| Definitions | Recites "high cohesion, low coupling" | Explains them through **reasons to change** and **the cost of change** |
| Real code | Can't point to it | Spots it in a PR: a `Utils` class, `new SmtpClient()` inside a method, `DateTime.Now`, `order.Customer.Address.City` |
| Trade-offs | "Coupling is bad" | "Some coupling is necessary; I want it on stable abstractions, and I don't add an interface where there's only one implementation and no seam is needed" |
| Fixes | "Use interfaces" | Split responsibilities first (cohesion), then invert dependencies (coupling), then check the tests got easier |
| Scale | Classes only | The same ideas at the level of methods, projects, and microservices (a distributed monolith) |

---

## 2. Cohesion: types from worst to best

The classic scale comes from *Structured Design* (Stevens, Myers, Constantine). It describes why the elements of a module are grouped together:

| # | Type | Elements are together because… | Example |
|---|---|---|---|
| 1 | **Coincidental** (worst) | no reason at all | `Utils` with `FormatDate`, `SendSms`, `HashPassword` |
| 2 | **Logical** | they're the same *kind* of thing, chosen by a flag | `Handle(int kind)` → `switch` on email/SMS/push |
| 3 | **Temporal** | they run at the same *time* | `Startup.InitEverything()`: logger, cache, DB, feature flags |
| 4 | **Procedural** | they run in a fixed *order*, but on different data | "validate → log → send a metric → save" in one method |
| 5 | **Communicational** | they work on the *same data* | build an invoice report and an invoice email from the same `Invoice` |
| 6 | **Sequential** | the output of one step is the input of the next | parse CSV → map → validate rows |
| 7 | **Functional** (best) | everything contributes to *one well-defined task* | `PasswordHasher`, `TaxCalculator` |

**Coincidental cohesion: the `Utils` / `Helpers` god class**
```csharp
public static class Helpers
{
    public static string FormatDate(DateTime d) => d.ToString("dd.MM.yyyy");
    public static string HashPassword(string p) => /* ... */ "";
    public static void SendSms(string phone, string text) { /* HTTP call */ }
    public static decimal ApplyDiscount(decimal price, int percent) => price * (100 - percent) / 100m;
}
// Every feature in the solution references Helpers → it changes for every reason
// and everything depends on it.
```

**Logical cohesion: one method, many unrelated branches selected by a flag**
```csharp
public void Notify(User user, string text, int channel) // 0 = email, 1 = SMS, 2 = push
{
    switch (channel)
    {
        case 0: /* SMTP */ break;
        case 1: /* SMS gateway */ break;
        case 2: /* Firebase */ break;
    }
}
// Better: an INotificationChannel per channel (each one is functionally cohesive).
```

**Low cohesion in a service: `OrderService` doing DB + PDF + email**
```csharp
public class OrderService
{
    public void PlaceOrder(Order order)
    {
        // 1. validation rules
        // 2. SQL: insert order and lines
        // 3. PDF: build the invoice layout
        // 4. SMTP: send the email
    }
}
// Four reasons to change: business rules, DB schema, invoice design, mail provider.
```

---

## 3. Coupling: types/degrees from strongest to weakest

| # | Type | What it means | In C# terms |
|---|---|---|---|
| 1 | **Content** (strongest) | one module reaches into another's internals | reflection on private fields; `InternalsVisibleTo` used as a shortcut; editing another class's mutable state directly |
| 2 | **Common** (global state) | modules share global mutable data | `static` mutable fields, static singletons (`AppState.Current.User`), one shared DB table written by several services |
| 3 | **External** | modules share an externally imposed format/protocol/device | both depend on the same file format or third-party API shape |
| 4 | **Control** | one module tells another *how* to behave via a flag | `Save(order, bool sendEmail, bool skipValidation)` |
| 5 | **Stamp** | a whole structure is passed, but only part is used | `CalculateShipping(Order order)` that only reads `order.Address.Country` |
| 6 | **Data** | only the needed primitive/simple data is passed | `CalculateShipping(string country, decimal weightKg)` |
| 7 | **Message** (weakest) | communication only through messages/events, no direct calls | `IPublisher.Publish(new OrderPlaced(...))`, MediatR notifications, a message broker |

**Hidden coupling you should spot in a code review**
```csharp
public class InvoiceService
{
    public void Send(Order order)
    {
        var smtp = new SmtpClient("smtp.company.com");      // ❌ `new` of a concrete class: can't replace or mock it
        var rate = CurrencyCache.Instance.Get("EUR");        // ❌ static singleton = global state, invisible dependency
        if (DateTime.Now.Hour > 18) { /* ... */ }            // ❌ ambient time: tests depend on the clock
        var city = order.Customer.Address.City.Name;         // ❌ a.B.C.D: depends on 4 types' shapes (Law of Demeter)
    }
}
```

- **Law of Demeter** ("talk only to your immediate friends"): a method should call methods of `this`, its parameters, objects it creates and its fields, not objects returned by them. `order.Customer.Address.City.Name` couples `InvoiceService` to `Customer`, `Address` and `City`. Fix: `order.ShippingCityName()`, or pass the data that's actually needed. (Fluent APIs and LINQ chains like `list.Where().Select()` are not a violation: they return the same kind of object, not a walk through the object graph.)
- **Temporal coupling**: calls must happen in a specific order, and nothing in the API enforces it.
```csharp
var exporter = new ReportExporter();
exporter.Init(connectionString);   // forget this → NullReferenceException at runtime
exporter.Export();

// ✅ make the order impossible to get wrong: take the dependency in the constructor
var exporter = new ReportExporter(connectionString);
exporter.Export();
```
- **Microservices**: two services reading and writing the same DB table is common coupling across process boundaries. One service can't change its schema without breaking the other. Each service should own its data and expose it through an API or events.

---

## 4. Before → after refactoring

**Before: low cohesion + tight coupling**
```csharp
public class OrderService
{
    public void PlaceOrder(Order order)
    {
        if (order.Lines.Count == 0) throw new InvalidOperationException("Empty order");
        order.CreatedAt = DateTime.Now;                                   // ambient time

        using var conn = new SqlConnection("Server=...;Database=Shop");  // concrete DB + hardcoded config
        conn.Open();
        // ... INSERT INTO Orders ...

        var pdf = new PdfInvoiceBuilder().Build(order);                   // concrete PDF library

        var smtp = new SmtpClient("smtp.company.com");                    // concrete mail
        smtp.Send("shop@company.com", order.CustomerEmail, "Your invoice", "See attachment");
    }
}
// Testing PlaceOrder needs a real SQL Server, a PDF library and an SMTP server.
```

**After: split responsibilities (cohesion) + depend on abstractions (coupling)**
```csharp
public interface IOrderRepository { Task AddAsync(Order order, CancellationToken ct); }
public interface IInvoiceGenerator { byte[] Generate(Order order); }
public interface IEmailSender { Task SendAsync(string to, string subject, byte[] attachment, CancellationToken ct); }

public sealed class OrderService(
    IOrderRepository orders,
    IInvoiceGenerator invoices,
    IEmailSender email,
    TimeProvider time)                                   // .NET 8: abstraction over the clock
{
    public async Task PlaceOrderAsync(Order order, CancellationToken ct)
    {
        if (order.Lines.Count == 0) throw new InvalidOperationException("Empty order");
        order.CreatedAt = time.GetUtcNow();

        await orders.AddAsync(order, ct);
        var pdf = invoices.Generate(order);
        await email.SendAsync(order.CustomerEmail, "Your invoice", pdf, ct);
    }
}

// Each implementation is functionally cohesive and owns one technology:
public sealed class SqlOrderRepository(ShopDbContext db) : IOrderRepository { /* EF Core */ }
public sealed class PdfInvoiceGenerator : IInvoiceGenerator { /* PDF library */ }
public sealed class SmtpEmailSender(IOptions<SmtpOptions> options) : IEmailSender { /* SMTP */ }
```

**Composition root (ASP.NET Core `Program.cs`)**: the only place that knows the concrete types.
```csharp
builder.Services.AddDbContext<ShopDbContext>(o => o.UseSqlServer(builder.Configuration.GetConnectionString("Shop")));
builder.Services.Configure<SmtpOptions>(builder.Configuration.GetSection("Smtp"));

builder.Services.AddScoped<IOrderRepository, SqlOrderRepository>();
builder.Services.AddScoped<IInvoiceGenerator, PdfInvoiceGenerator>();
builder.Services.AddScoped<IEmailSender, SmtpEmailSender>();
builder.Services.AddScoped<OrderService>();
builder.Services.AddSingleton(TimeProvider.System);
```

**The test gets easy, which is the real proof**
```csharp
// FakeTimeProvider: NuGet Microsoft.Extensions.TimeProvider.Testing
var time = new FakeTimeProvider(new DateTimeOffset(2026, 1, 1, 12, 0, 0, TimeSpan.Zero));
var sut = new OrderService(fakeRepo, fakeInvoices, fakeEmail, time);
await sut.PlaceOrderAsync(order, CancellationToken.None);
Assert.Equal(time.GetUtcNow(), order.CreatedAt);
```

> [!tip] Next step if `OrderService` keeps growing
> Sending the email doesn't have to be part of placing the order. Publish an `OrderPlaced` event and let a handler send the invoice. That moves from data coupling to message coupling, at the cost of eventual consistency and harder debugging.

---

## 5. Links to SOLID and other principles

| Principle | Mostly about | Connection |
|---|---|---|
| **SRP** (Single Responsibility) | cohesion | "one reason to change" *is* functional cohesion stated as a rule |
| **ISP** (Interface Segregation) | coupling (+ cohesion of interfaces) | small, focused interfaces → clients depend only on what they use, not on a fat `IRepository` with 30 methods |
| **DIP** (Dependency Inversion) | coupling | high-level policy depends on abstractions it owns; details plug in from the composition root |
| **OCP** (Open/Closed) | coupling | new behaviour via a new implementation, not an edit to a `switch` everyone depends on |
| **Law of Demeter** | coupling | don't depend on the structure of your neighbours' neighbours |
| **Composition over inheritance** | coupling | **inheritance is the strongest coupling** in OOP: a subclass depends on the base class's implementation details, including protected state and the order of calls (the fragile base class problem). See [[Composition over inheritance]] |
| **Abstract class vs interface** | coupling | an interface is a pure contract; an abstract base class also couples you to shared implementation. See [[Abstract class vs interface]] |

---

## 6. Signs and metrics

**Code smells (from Fowler's *Refactoring*)**

| Smell | What you see | What it says |
|---|---|---|
| **Divergent change** | one class changes for many unrelated reasons (DB change, UI change, tax change…) | low **cohesion** |
| **Shotgun surgery** | one change forces small edits in many classes | high **coupling** / a responsibility scattered across modules |
| **Feature envy** | a method uses another class's data more than its own | the method lives in the wrong class (both) |
| **Hard-to-mock tests** | you need a DB, a clock, or 10 mocks to test one method | hidden or excessive coupling |
| **Huge constructor** | 8–12+ injected dependencies | low cohesion (the class does too much) |

**Metrics**
- **LCOM** (Lack of Cohesion of Methods, Chidamber & Kemerer): roughly, how many method pairs in a class share no fields. High LCOM = the class is really several classes. Variants like LCOM4 count the groups of methods and fields that are connected to each other; more than 1 group suggests a split.
- **Afferent coupling (Ca)**: how many other modules depend on *this* one (incoming). **Efferent coupling (Ce)**: how many modules *this* one depends on (outgoing).
- **Instability** (Robert C. Martin): `I = Ce / (Ca + Ce)`, from 0 (stable, many dependents) to 1 (unstable). Rule: depend in the direction of stability, so a core domain project should have low Ce.
- Tooling: Visual Studio's **Code Metrics** shows *Class Coupling*; NDepend computes LCOM, Ca/Ce and instability.

**Microservices angle: the distributed monolith**
- Services that must be **deployed together**, share a database, or call each other synchronously in long chains are tightly coupled, even if they are separate processes.
- You pay the costs of distribution (network failures, latency, versioning) without the benefit of independent change.
- Cohesion at this level = a service is built around one **bounded context** / business capability, not around a technical layer ("the DB service", "the email service" used by everyone).

---

## Pitfalls

> [!warning] Pitfall 1: over-abstraction ("an interface for every class")
> ```csharp
> public interface IOrderTotalCalculator { decimal Calculate(Order o); }
> public sealed class OrderTotalCalculator : IOrderTotalCalculator { /* pure math */ }
> ```
> An interface is worth it at a **seam**: I/O, external systems, time, randomness, or several real implementations. A pure, deterministic class with no side effects can be used directly and tested directly. A 1:1 interface per class adds indirection and files without reducing any real coupling.

> [!warning] Pitfall 2: splitting too fine ruins cohesion
> `OrderValidator`, `OrderLineValidator`, `OrderTotalSetter`, `OrderStatusChanger`, each with one 3-line method, plus an anemic `Order` with only getters and setters. The logic of one concept is now spread across many files, and every change touches several of them, which is **shotgun surgery**, created on purpose. Keep behaviour that changes together **together**, often inside the domain object itself (`order.AddLine(...)`, `order.Cancel()`).

> [!warning] Pitfall 3: DI doesn't automatically mean low coupling
> ```csharp
> public class OrderService(IRepo a, IMailer b, IPdf c, ICache d, ILogger<OrderService> e,
>     IPayment f, IStock g, IShipping h, ITax i, IAudit j, IFeatureFlags k, ISms l) { }
> ```
> Twelve constructor dependencies is a **low-cohesion** class with its coupling made visible. DI only moved the `new` calls; it didn't fix the design. Also, injecting `IServiceProvider` and calling `GetService<T>()` inside methods (the service locator pattern) hides dependencies again.

> [!warning] Pitfall 4: an interface that leaks the implementation
> `IOrderRepository.GetByIdAsync(int id, SqlTransaction tx)` or returning `IQueryable<OrderEntity>` from a domain-facing interface still couples the caller to SQL / EF Core. Loose coupling means the **abstraction** is stable, not just that a type starting with `I` exists.

> [!warning] Pitfall 5: "DRY" across boundaries creates coupling
> Two services sharing a `Common.Models` NuGet package with DTOs, or two features reusing one method that happens to look similar today. When their reasons to change diverge, the shared code couples them. Some duplication is cheaper than the wrong shared abstraction.

---

## Likely follow-up questions

- [ ] **Can you have zero coupling?** No. Something has to call something. The aim is coupling on stable abstractions and simple data, made explicit (constructor parameters) and kept in one direction (no cycles).
- [ ] **How are cohesion and coupling related?** When a class does one thing, the related logic stays inside it, so fewer calls cross class boundaries. Low cohesion usually forces high coupling, because a scattered responsibility has to be wired back together.
- [ ] **Is a `static` helper always bad?** No. A pure static function with no state (`Math.Clamp`, an extension method that formats a value) is functionally cohesive and harmless to depend on. The problem is static *mutable state* and static calls to I/O, which create hidden, unmockable coupling.
- [ ] **Why replace `DateTime.Now` with `TimeProvider`?** `DateTime.Now` is a hidden dependency on the system clock, so time-dependent logic can't be tested deterministically. `TimeProvider` (.NET 8) is injectable; tests use `FakeTimeProvider` and can advance time.
- [ ] **Is inheritance coupling?** It's the strongest kind: the subclass depends on the base class's implementation, not just its public contract, and changes to the base class can break subclasses (fragile base class). Prefer composition unless there's a true "is-a" relationship with a stable base.
- [ ] **How do you measure cohesion in practice?** Look for divergent change in git history (one file changed for unrelated tickets), large constructors, fields used by only some of the methods (high LCOM), and names like `Manager`, `Helper`, `Utils`, `Processor`.
- [ ] **What's a distributed monolith?** Microservices that can't be deployed or changed independently because of a shared DB, shared DTO libraries, or chains of synchronous calls. High coupling at the architecture level.
- [ ] **Events vs direct calls: always better?** Message coupling is the loosest, but you lose a visible call flow, gain eventual consistency, and need idempotency and monitoring. Use events where the publisher really shouldn't care who reacts.
- [ ] **Which SOLID principles map to which?** SRP → cohesion; DIP and ISP → coupling; OCP benefits from both.

> [!note] .NET analogy in one sentence
> High cohesion is a well-named NuGet package that does one thing; low coupling is your code depending on its interface through DI, so you can swap it for another package by changing one line in `Program.cs`.
