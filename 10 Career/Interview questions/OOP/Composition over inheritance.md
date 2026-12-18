# Composition over inheritance — what's the principle?

> [!success] Short answer (30 seconds)
> - The principle comes from the **Gang of Four** book *Design Patterns* (1994): **"Favor object composition over class inheritance."** It says *favor*, not *never*.
> - **Inheritance** models **is-a** and gives **white-box reuse**: the subclass sees and depends on the parent's internals. **Composition** models **has-a / can-do** and gives **black-box reuse**: an object uses other objects only through their public contract (usually an interface).
> - Inheritance couples you to the parent's **implementation**, fixes behavior **at compile time**, and leads to fragile base classes, class explosion and LSP violations. Composition lets you **swap behavior at runtime**, test parts in isolation and combine features freely (Strategy, Decorator, delegation).
> - In .NET, composition is everywhere: DI, the middleware pipeline, `DelegatingHandler`, `Stream` decorators. Inheritance is still right for a true is-a that obeys LSP and for framework extension points (`ControllerBase`, `BackgroundService`, `Exception`). Make classes `sealed` by default.

---

## 1. The principle: is-a vs has-a / can-do

```csharp
// Inheritance: "a Manager IS an Employee" → white-box reuse
public class Employee
{
    protected decimal BaseSalary;                  // the child sees internals
    public virtual decimal CalculatePay() => BaseSalary;
}

public class Manager : Employee
{
    public override decimal CalculatePay() => BaseSalary * 1.2m;  // depends on HOW the parent works
}

// Composition: "an OrderService HAS a notifier / CAN notify" → black-box reuse
public interface INotifier { Task SendAsync(string to, string message); }

public sealed class OrderService(INotifier notifier)   // C# 12 primary constructor
{
    public Task PlaceAsync(Order order) =>
        notifier.SendAsync(order.CustomerEmail, $"Order {order.Id} placed"); // only the public contract
}
```

- **White-box reuse** (GoF term): the internals of the parent are visible to the subclass (`protected` fields, the order of `virtual` calls). "Inheritance breaks encapsulation."
- **Black-box reuse**: the composed object is used only through its interface; its internals can change freely.
- A quick test: if you can say "X **is a** Y, everywhere a Y is expected" → inheritance may fit. If it's "X **has a** Y" or "X **can do** Y" → compose.

---

## 2. The problems with inheritance

### 2.1 Fragile base class

```csharp
public class Repository
{
    public virtual void Save(Item item) { /* insert */ }
    public virtual void SaveAll(IEnumerable<Item> items)
    {
        foreach (var i in items) Save(i);          // v1: SaveAll calls Save
    }
}

public class CountingRepository : Repository
{
    public int Count { get; private set; }
    public override void Save(Item item)           { Count++;                    base.Save(item); }
    public override void SaveAll(IEnumerable<Item> items) { Count += items.Count(); base.SaveAll(items); }
}
// v1: SaveAll(3 items) → Count == 6 😱 (counted twice, because SaveAll calls Save)
// v2: the base author changes SaveAll to a bulk insert that no longer calls Save → Count == 3
// The subclass's correctness depends on an implementation detail of the parent.
```

A change inside the parent that keeps its public contract can still break every subclass. (The classic version of this example is `InstrumentedHashSet` in Bloch's *Effective Java*.)

### 2.2 Class explosion

```csharp
// Every combination of behaviors becomes a new class
class Duck { }
class FlyingDuck : Duck { }
class QuackingDuck : Duck { }
class QuackingFlyingDuck : Duck { }   // no multiple inheritance → copy-paste
class RubberDuck : Duck { }           // squeaks, doesn't fly
class WoodenDuck : Duck { }           // silent, doesn't fly
class RocketDuck : FlyingDuck { }     // flies differently...
// N fly behaviors × M quack behaviors → N × M classes
```

With composition it's **N + M** small classes, combined at construction time.

### 2.3 Single inheritance in C#

A class can have **one** base class (but many interfaces). Once you spend the base class on `BaseEntity`, you can't also inherit `AuditableThing` and `SoftDeletableThing`. Composition has no such limit.

### 2.4 LSP violations: Square / Rectangle

```csharp
public class Rectangle
{
    public virtual int Width  { get; set; }
    public virtual int Height { get; set; }
    public int Area => Width * Height;
}

public class Square : Rectangle                     // "a square IS a rectangle" in math...
{
    public override int Width  { set { base.Width = base.Height = value; } }
    public override int Height { set { base.Width = base.Height = value; } }
}

void Resize(Rectangle r) { r.Width = 5; r.Height = 4; Debug.Assert(r.Area == 20); }
Resize(new Square());                               // Area == 16 😱 the assertion fails
```

"Is-a" in the real world is not "is substitutable" in code. The **Liskov Substitution Principle**: a subtype must work everywhere the base type is expected, without surprises.

### 2.5 Other problems

- **Behavior fixed at compile time**: a `FlyingDuck` can't become grounded at runtime; you'd need a new object of a different class.
- **Deep hierarchies**: to understand `PremiumGoldCustomerAccount.Save()` you read five classes, jumping up and down through `virtual`/`override`/`base` calls (the "yo-yo problem").
- **Inherited baggage**: the child gets *every* public member of the parent, including ones that make no sense for it.

---

## 3. Before → after: an inheritance hierarchy → composed strategies

**Before**
```csharp
public abstract class Notifier { public abstract Task SendAsync(string to, string msg); }
public class EmailNotifier : Notifier { /* ... */ }
public class SmsNotifier : Notifier { /* ... */ }
public class EmailAndSmsNotifier : EmailNotifier { /* SMS logic copy-pasted */ }
public class LoggingEmailNotifier : EmailNotifier { /* ... */ }
public class RetryingLoggingSmsNotifier : SmsNotifier { /* ... */ }  // explosion again
```

**After: Strategy (each channel is a small class) + composition**
```csharp
public interface INotificationChannel
{
    string Name { get; }
    Task SendAsync(string to, string message, CancellationToken ct = default);
}

public sealed class EmailChannel(ISmtpClient smtp) : INotificationChannel
{
    public string Name => "email";
    public Task SendAsync(string to, string message, CancellationToken ct = default) =>
        smtp.SendAsync(to, message, ct);
}

public sealed class SmsChannel(ISmsGateway gateway) : INotificationChannel { /* ... */ }
public sealed class SlackChannel(HttpClient http) : INotificationChannel { /* ... */ }

// The notifier HAS channels and delegates to them
public sealed class Notifier(IEnumerable<INotificationChannel> channels)
{
    public Task NotifyAsync(string to, string message, CancellationToken ct = default) =>
        Task.WhenAll(channels.Select(c => c.SendAsync(to, message, ct)));
}

// Program.cs: DI resolves IEnumerable<T> with every registration
builder.Services.AddScoped<INotificationChannel, EmailChannel>();
builder.Services.AddScoped<INotificationChannel, SlackChannel>();
builder.Services.AddScoped<Notifier>();
```

**Changing behavior at runtime** (the classic duck version)
```csharp
public interface IFlyBehavior   { string Fly(); }
public interface IQuackBehavior { string Quack(); }

public sealed class FlyWithWings : IFlyBehavior   { public string Fly()   => "Flap flap"; }
public sealed class NoFly        : IFlyBehavior   { public string Fly()   => "I can't fly"; }
public sealed class Squeak       : IQuackBehavior { public string Quack() => "Squeak"; }

public sealed class Duck(IFlyBehavior fly, IQuackBehavior quack)
{
    public IFlyBehavior Fly { get; set; } = fly;   // swappable
    public string PerformFly()   => Fly.Fly();     // delegation
    public string PerformQuack() => quack.Quack();
}

var duck = new Duck(new FlyWithWings(), new Squeak());
duck.PerformFly();        // "Flap flap"
duck.Fly = new NoFly();   // broken wing: behavior changed at RUNTIME, same object
duck.PerformFly();        // "I can't fly"
```

---

## 4. Decorator: add behavior by wrapping, not by subclassing

```csharp
public interface IProductRepository
{
    Task<Product?> GetAsync(int id, CancellationToken ct = default);
}

public sealed class SqlProductRepository(AppDbContext db) : IProductRepository
{
    public Task<Product?> GetAsync(int id, CancellationToken ct = default) =>
        db.Products.FindAsync([id], ct).AsTask();
}

// Same interface, wraps another implementation
public sealed class CachingProductRepository(IProductRepository inner, IMemoryCache cache)
    : IProductRepository
{
    public Task<Product?> GetAsync(int id, CancellationToken ct = default) =>
        cache.GetOrCreateAsync($"product:{id}", _ => inner.GetAsync(id, ct));
}
```

**Registration in ASP.NET Core DI.** The built-in container has no `Decorate` method, so either wire it by hand:
```csharp
builder.Services.AddMemoryCache();
builder.Services.AddScoped<SqlProductRepository>();
builder.Services.AddScoped<IProductRepository>(sp =>
    new CachingProductRepository(
        sp.GetRequiredService<SqlProductRepository>(),
        sp.GetRequiredService<IMemoryCache>()));
```
or use the **Scrutor** package:
```csharp
builder.Services.AddScoped<IProductRepository, SqlProductRepository>();
builder.Services.Decorate<IProductRepository, CachingProductRepository>();
```

- Decorators **stack**: `Logging(Retrying(Caching(Sql)))`. Each one does one thing, and the order is chosen at composition time.
- Consumers depend on `IProductRepository` and don't know whether it's cached.
- **Strategy** = choose *which* algorithm; **Decorator** = add behavior *around* an object with the same interface; **delegation** = the general mechanism behind both (forward the call to a contained object).

---

## 5. .NET in the real world

**Composition**

| Where | How it composes |
|---|---|
| ASP.NET Core middleware | Each middleware gets the `next` `RequestDelegate` and wraps it: a chain of functions, not a class hierarchy |
| `HttpClient` + `DelegatingHandler` | Handlers wrap an `InnerHandler`: `services.AddHttpClient<GitHubClient>().AddHttpMessageHandler<AuthHandler>()` |
| `Stream` decorators | `new GZipStream(fileStream, CompressionMode.Compress)`, `BufferedStream`, `CryptoStream`: each wraps another `Stream` |
| DI everywhere | Services receive their collaborators through the constructor instead of inheriting them |
| Options, logging | `IOptions<T>`, `ILogger<T>` are injected, not inherited from a "BaseService" |

```csharp
await using var file = File.Create("data.json.gz");
await using var gzip = new GZipStream(file, CompressionLevel.Optimal);   // wraps the file stream
await JsonSerializer.SerializeAsync(gzip, data);                          // writer doesn't know about compression
```

**Inheritance used sensibly**

| Where | Why it works |
|---|---|
| `ControllerBase` | A framework extension point: shared plumbing (`Ok()`, `NotFound()`, `ModelState`), shallow hierarchy |
| `BackgroundService` | **Template method**: the base implements `StartAsync`/`StopAsync`, you override only `ExecuteAsync` |
| `Exception` hierarchy | A real is-a: `catch (IOException)` also catches `FileNotFoundException`, and that's exactly the LSP contract |
| `Stream` itself | An abstract base class with lots of shared plumbing (`CopyToAsync`, default async over sync); the *features* are then added by composition |
| `DbContext` | You derive once to declare your `DbSet`s; one level deep |

---

## 6. When inheritance IS the right tool

- A **true is-a** that **obeys LSP**: the subtype can be used anywhere the base is, with no surprises.
- **Framework extension points** designed for it: `ControllerBase`, `BackgroundService`, `DbContext`, `JsonConverter<T>`, `DelegatingHandler`.
- **Shallow hierarchies** (1–2 levels) that you own.
- **Abstract base classes for shared plumbing**, with a template method and `protected abstract` hooks, where the base class controls the flow (see [[Abstract class vs interface]]).
- Make classes **`sealed` by default** and open them deliberately. Sealing keeps the design intent clear, lets the JIT devirtualize calls, and the analyzer **CA1852** (.NET 7+) suggests sealing internal types that have no subtypes.

```csharp
public abstract class ImportJob(ILogger logger)        // shared plumbing, template method
{
    public async Task RunAsync(CancellationToken ct)
    {
        logger.LogInformation("Starting {Job}", GetType().Name);
        var rows = await ReadAsync(ct);                 // hook
        await WriteAsync(rows, ct);                     // hook
        logger.LogInformation("Done: {Count} rows", rows.Count);
    }
    protected abstract Task<IReadOnlyList<Row>> ReadAsync(CancellationToken ct);
    protected abstract Task WriteAsync(IReadOnlyList<Row> rows, CancellationToken ct);
}

public sealed class CsvImportJob(ILogger<CsvImportJob> logger) : ImportJob(logger) { /* ... */ }
```

---

## 7. C# features that make composition cheap

```csharp
// C# 12 primary constructors: no field + constructor boilerplate
public sealed class OrderService(IOrderRepository repo, INotifier notifier, TimeProvider clock) { /* ... */ }

// C# 8 default interface methods: share a default without a base class (.NET Core 3.0+)
public interface INotificationChannel
{
    Task SendAsync(string to, string message, CancellationToken ct = default);
    Task SendManyAsync(IEnumerable<string> to, string message, CancellationToken ct = default) =>
        Task.WhenAll(to.Select(t => SendAsync(t, message, ct)));   // default implementation
}

// Extension methods: add behavior to a type you can't (or shouldn't) subclass
public static class StringExtensions
{
    public static string Truncate(this string s, int max) => s.Length <= max ? s : s[..max];
}

// Records (C# 9): data composed of other data; with-expressions instead of "derived variants"
public sealed record Address(string City, string Street);
public sealed record Customer(string Name, Address Address);
var moved = customer with { Address = customer.Address with { City = "Haifa" } };
```

- Default interface methods are called through the **interface type** (`INotificationChannel c = ...; c.SendManyAsync(...)`); they are not members of the class itself.
- Records can only inherit from other records; for data models prefer **sealed records composed of other records**.

---

## Comparison table

| | Inheritance | Composition |
|---|---|---|
| Relationship | is-a | has-a / can-do |
| Reuse style | white-box (sees internals) | black-box (public contract only) |
| Coupling | strongest: to the parent's implementation (see [[Cohesion vs coupling]]) | to an interface |
| When behavior is chosen | compile time | construction time or runtime |
| How many | one base class in C# | any number of collaborators |
| Combining features | N × M subclasses | N + M parts |
| Testing | must test through the hierarchy | mock/fake each collaborator |
| Encapsulation | broken by `protected` and `virtual` call order | preserved |
| Boilerplate | low: members come for free | forwarding methods (less with primary constructors) |
| Reading the code | jump up and down the hierarchy | follow the wiring (DI registrations) |
| Typical .NET examples | `Exception`, `ControllerBase`, `BackgroundService` | middleware, `DelegatingHandler`, `GZipStream`, DI |
| Best for | true LSP-safe subtypes, framework hooks, template method | varying behavior, cross-cutting concerns, business logic |

---

## Pitfalls

> [!warning] Pitfall 1: composition overkill
> Ten single-method interfaces, five decorators and a factory to send one email. Every extra layer is indirection: "Go to definition" lands on an interface and you have to read `Program.cs` to find what actually runs. Compose where behavior really **varies** or needs to be **tested in isolation**; a `private` method is still fine.

> [!warning] Pitfall 2: forwarding boilerplate
> ```csharp
> public sealed class LoggingRepository(IRepository inner, ILogger log) : IRepository
> {
>     public Task<Item?> GetAsync(int id) => inner.GetAsync(id);   // forward
>     public Task AddAsync(Item i)        => inner.AddAsync(i);    // forward
>     public Task DeleteAsync(int id)     { log.LogInformation("Delete {Id}", id); return inner.DeleteAsync(id); }
>     // ... 15 more forwarding methods for a fat interface
> }
> ```
> C# has no built-in delegation keyword. Keep interfaces small (ISP), or use a source generator / Scrutor, or ask whether a decorator is the right tool here.

> [!warning] Pitfall 3: "never inherit" dogma
> GoF wrote *favor*, not *forbid*. Wrapping `BackgroundService` or `Exception` in composition just to avoid `:` is worse code. Use inheritance for real is-a relationships and for framework extension points that are designed for it.

> [!warning] Pitfall 4: a "BaseService" god class
> ```csharp
> public abstract class BaseService { protected ILogger Log; protected AppDbContext Db; protected IMapper Mapper; /* ... */ }
> ```
> Inheriting a bag of dependencies hides what each service really needs and couples them all to one class. Inject what you use.

> [!warning] Pitfall 5: unsealed classes become accidental extension points
> If a public class isn't `sealed`, someone will derive from it and override a `virtual` member, and now you can't change its internals without breaking them (fragile base class again). Seal by default; design for inheritance explicitly or prohibit it.

---

## Likely follow-up questions

- [ ] **Who said it, and what exactly?** The Gang of Four (Gamma, Helm, Johnson, Vlissides), *Design Patterns*, 1994: "Favor object composition over class inheritance." It's one of their two core principles, with "Program to an interface, not an implementation."
- [ ] **What is the fragile base class problem?** A change inside a base class (one that keeps its public API) breaks subclasses, because they depend on its implementation details, such as which `virtual` method calls which.
- [ ] **What is white-box vs black-box reuse?** White-box: the subclass sees the parent's internals (inheritance). Black-box: you use an object only through its interface, its internals are hidden (composition).
- [ ] **Explain LSP with an example.** Subtypes must be substitutable for their base type. `Square : Rectangle` breaks it: code that sets `Width = 5; Height = 4` and expects area 20 gets 16.
- [ ] **Strategy vs Decorator?** Strategy picks *one of several* interchangeable algorithms behind an interface. Decorator *wraps* an object with the same interface to add behavior before/after it (caching, logging, retries).
- [ ] **How do you register a decorator in ASP.NET Core DI?** The built-in container has no `Decorate`: register the inner type and a factory lambda that builds the decorator, or use Scrutor's `services.Decorate<IService, CachingService>()`.
- [ ] **Where does .NET use composition?** Middleware pipeline (`next` delegate), `DelegatingHandler` chains for `HttpClient`, `Stream` wrappers like `GZipStream`/`CryptoStream`, and DI throughout.
- [ ] **Where does .NET use inheritance, and why is that OK?** `Exception` (real is-a, `catch` relies on it), `ControllerBase` and `BackgroundService` (framework extension points, template method), `Stream` (abstract base with shared plumbing). They're shallow and designed for it.
- [ ] **Why make classes `sealed` by default?** It makes the intent explicit, prevents accidental fragile-base-class coupling, and lets the JIT devirtualize calls. CA1852 flags internal types that could be sealed.
- [ ] **Do default interface methods replace abstract classes?** No. They add a default to an interface (C# 8, .NET Core 3.0+) without state (no instance fields) and without constructors. For shared state and a controlled flow, an abstract base class still fits. See [[Abstract class vs interface]].
- [ ] **Why is inheritance the strongest coupling?** The child depends on the parent's public API *and* its protected members, its constructor, and the order of its `virtual` calls. Any change ripples into every subclass. See [[Cohesion vs coupling]].
- [ ] **Is composition always better?** No. It costs indirection and forwarding code. Too many tiny interfaces make the code harder to follow. Prefer it where behavior varies; use inheritance for stable, LSP-safe is-a relationships.

> [!note] .NET analogy in one sentence
> Inheritance is deriving from a base class and living with everything it does inside; composition is how ASP.NET Core itself is built: small pieces behind interfaces, injected through DI and wrapped like `GZipStream` around a `Stream`, so you swap or stack them without touching anyone's internals.
