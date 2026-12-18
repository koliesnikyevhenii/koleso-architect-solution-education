# Abstract class vs interface — the modern answer

> [!success] Short answer (30 seconds)
> - The textbook answer ("an interface is only a contract with no code; an abstract class has code and state") has been **outdated since C# 8**. Interfaces can now have **default method bodies**, **static members**, and **private/protected helpers**. Since C# 11 they can also have **static abstract members**, which is what generic math (`INumber<T>`) is built on.
> - What still separates them is **state and identity**. An interface **can't have instance fields, constructors or instance state**, and a type can implement **many** interfaces. An abstract class **has fields, constructors and protected state**, and a class can inherit **only one** of them.
> - Rule of thumb: use an **interface for the contract** (DI, mocking, multiple capabilities, structs) and an **abstract base class for shared implementation and state** (the template method pattern). Very often you use both: `IRepository<T>` + `RepositoryBase<T>`.

---

## 1. The classic picture (still true for state)

```csharp
public interface IShape
{
    double Area();                       // contract only
}

public abstract class Shape : IShape
{
    private static int _created;         // fields ✅
    protected string Name { get; }       // protected state ✅

    protected Shape(string name)         // constructor ✅ (make it protected)
    {
        Name = name;
        _created++;
    }

    public abstract double Area();       // must be overridden
    public virtual string Describe() => $"{Name}: {Area():F2}";   // shared code, can be overridden
}

public sealed class Circle(double r) : Shape("circle")   // primary constructor: C# 12
{
    public override double Area() => Math.PI * r * r;
}
```

- **Single inheritance**: `class Circle : Shape, OtherBase` is a compile error. `class Circle : Shape, IShape, IComparable<Circle>, IDisposable` is fine.
- An abstract class can't be instantiated (`new Shape(...)` ❌), but its constructor runs as part of every derived constructor, so it can enforce invariants.
- An abstract class can implement an interface and leave members for derived classes: `public abstract double Area();` satisfies `IShape.Area()`.

---

## 2. Default interface methods (C# 8)

```csharp
public interface ILogger
{
    void Log(LogLevel level, string message);               // abstract, as before

    void LogError(string message) => Log(LogLevel.Error, message);   // default body ✅
}

public class ConsoleLogger : ILogger
{
    public void Log(LogLevel level, string message) => Console.WriteLine($"[{level}] {message}");
    // LogError is NOT implemented here, and that's fine
}

var c = new ConsoleLogger();
// c.LogError("x");            // ❌ CS1061: the class does NOT inherit the default method
ILogger logger = c;
logger.LogError("x");          // ✅ reachable only through the interface type
```

**How it works inside**
- A default method is a **virtual method with a body on the interface itself**. The class doesn't get a copy of it; the runtime's interface dispatch finds the "most specific implementation" (the class's own one if it has it, otherwise the interface's default).
- It needs **runtime support**: .NET Core 3.0+ / .NET 5+ (and .NET Standard 2.1). It is **not available on .NET Framework** or .NET Standard 2.0, even if you set `<LangVersion>` higher. You can check `RuntimeFeature.DefaultImplementationsOfInterfaces`.
- The main motivation is **versioning**: you can add a member to a published interface without breaking every existing implementer. Before C# 8, adding a member to an interface was a breaking change for everyone who implemented it.
- A class can still provide its own `LogError`, and then it wins over the default.

---

## 3. Other members interfaces can have now (C# 8+)

```csharp
public interface IPriceCalculator
{
    const decimal VatRate = 0.20m;                // constants (always allowed)
    static int Instances;                          // static field ✅ (C# 8)
    static IPriceCalculator Default { get; } = new StandardCalculator();   // static property ✅

    decimal Net(decimal price);

    decimal Gross(decimal price) => Round(Net(price) * (1 + VatRate));   // default method

    private static decimal Round(decimal v) => Math.Round(v, 2);   // private helper ✅ (C# 8)

    // int _count;                 // ❌ CS0525: interfaces can't contain instance fields
    // IPriceCalculator() { }      // ❌ interfaces can't have instance constructors
}
```

- Allowed since C# 8: `static` members (fields, methods, properties, a static constructor), `private` members (helpers for default methods), access modifiers like `protected`/`internal`, `sealed` (a non-overridable member with a body), and `virtual`/`abstract` explicitly.
- `protected` interface members are meant for **derived interfaces**, not as "protected state" for classes.
- Still **not** allowed: **instance fields**, **instance constructors**, a finalizer. So an interface can have behaviour but **no per-object state**. A property like `int Count { get; set; }` in an interface is only a declaration; the implementer decides where the value lives.

---

## 4. Static abstract and static virtual members (C# 11, .NET 7)

```csharp
public interface IParsable2<TSelf> where TSelf : IParsable2<TSelf>
{
    static abstract TSelf Parse(string s);         // each implementer MUST provide a static Parse
    static virtual TSelf Empty => TSelf.Parse(""); // static virtual: has a default, can be re-implemented
}

public readonly record struct Money(decimal Amount) : IParsable2<Money>
{
    public static Money Parse(string s) => new(s.Length == 0 ? 0 : decimal.Parse(s));
}

static T ParseAll<T>(string s) where T : IParsable2<T> => T.Parse(s);   // call a static via T ✅
```

Generic math is built on this (.NET 7):
```csharp
static T Sum<T>(IEnumerable<T> items) where T : INumber<T>
{
    T total = T.Zero;                 // static abstract property
    foreach (var x in items)
        total += x;                   // static abstract operator + (IAdditionOperators)
    return total;
}

Sum(new[] { 1, 2, 3 });        // int     → 6
Sum(new[] { 1.5m, 2.5m });     // decimal → 4.0
```

- Static abstract members are called **through a type parameter** (`T.Parse`), not through an instance or the interface name. This is something an abstract class **can't** do at all: static members are never virtual on classes.
- They give you "the type has a factory / an operator / a constant" contracts with no virtual calls and no boxing; the JIT specializes the code for value types.

---

## 5. Structs implement interfaces (and the boxing trap)

```csharp
public struct Point : IComparable<Point>
{
    public int X, Y;
    public int CompareTo(Point other) => X.CompareTo(other.X);
}

IComparable<Point> boxed = new Point();     // 📦 BOXING: the struct is copied to the heap

static T Max<T>(T a, T b) where T : IComparable<T>
    => a.CompareTo(b) >= 0 ? a : b;          // ✅ no boxing: a constrained call on T

Max(new Point { X = 1 }, new Point { X = 2 });
```

- A struct **can't inherit from an abstract class** (only from `ValueType`), but it **can implement any number of interfaces**. That's one more reason contracts are interfaces.
- Using a struct **through an interface-typed variable** boxes it: a heap allocation, and changes to the box don't affect the original.
- A **generic constraint** (`where T : IComparable<T>`) avoids boxing: the JIT generates a specialized version for each value type and calls the method directly.
- C# 13 / .NET 9: even `ref struct` types can implement interfaces, but they can never be converted to the interface type (that would box them); you use them only through generics with the `allows ref struct` anti-constraint.

---

## 6. Explicit interface implementation

```csharp
public interface IFileWriter { void Write(string text); }
public interface IConsoleWriter { void Write(string text); }

public class Output : IFileWriter, IConsoleWriter
{
    void IFileWriter.Write(string text) => File.AppendAllText("log.txt", text);
    void IConsoleWriter.Write(string text) => Console.WriteLine(text);
}

var o = new Output();
// o.Write("x");                   // ❌ not part of the class's public surface
((IFileWriter)o).Write("x");       // ✅ only through the interface
```

Use it to:
- resolve a **name clash** between two interfaces with the same member;
- **hide** a member from the class's public API (e.g. the non-generic `IEnumerable.GetEnumerator()` next to the generic one, or `IDisposable.Dispose` when the class exposes `Close()`);
- implement a member with a **different return type** than a public member of the same name.

Explicit implementations have **no access modifier** and **can't be `virtual` or `abstract`**. If derived classes need to customize them, forward to a `protected virtual` method.

---

## 7. The diamond problem with default methods

```csharp
public interface IA { void Hello() => Console.WriteLine("A"); }
public interface IB : IA { void IA.Hello() => Console.WriteLine("B"); }   // overrides the default
public interface IC : IA { void IA.Hello() => Console.WriteLine("C"); }

public class D : IB, IC { }
// ❌ CS8705: Interface member 'IA.Hello()' does not have a most specific implementation.
//    Neither 'IB.IA.Hello()', nor 'IC.IA.Hello()' are most specific.

public class D2 : IB, IC
{
    public void Hello() => Console.WriteLine("D");   // ✅ the class resolves the ambiguity
}
```

- C# only ever **inherits behaviour** from interfaces, never state, so the classic C++ diamond (two copies of the base's fields) can't happen. The only question is **which method body runs**.
- The rule is **"most specific implementation"**: the class's own implementation wins; otherwise one interface's override that is more derived than all the others. If there's no single most specific one, it's a **compile error**, so the ambiguity never reaches runtime silently.
- You fix it by implementing the member in the class, or in a new interface that derives from both (`interface ID : IB, IC { void IA.Hello() => ...; }`).

---

## 8. The big idea: why behaviour was allowed, but not state

Since C# 8/11 an interface can hold almost everything: instance methods with bodies, static members, private helpers, operators. The one thing still forbidden is **per-instance state**: instance fields, constructors, finalizers. So interfaces got **behaviour**, never **data**.

### Why behaviour was added: three different motivations

**1. Evolving an API without breaking changes (the main reason for default methods, C# 8)**
```csharp
public interface ILogger
{
    void Log(string msg);
    // added in v2: before C# 8 this broke every implementer in every NuGet package
    void Log(string msg, Exception ex) => Log($"{msg}: {ex}");   // ✅ non-breaking now
}
```
Think of a DB migration that adds a column with a `DEFAULT`: the new column exists and the old rows keep working. Interop with Java interfaces (which have had default methods since Java 8) and Swift protocols in Xamarin (Android/iOS) was the second official reason.

**2. Reusing behaviour without a base class (traits)**
C# allows only one base class but any number of interfaces. A default method is a piece of logic **written in terms of the contract**, like an extension method that the implementer **can override**: an extension method is bound statically, while a default method is called through virtual (interface) dispatch.

**3. Abstracting over static members (static abstract, C# 11)**
This is a different motivation: generic math. Generic constraints used to describe only instance members, so `T.Zero`, `a + b` and `T.Parse(s)` were impossible. Now `where T : INumber<T>` makes them possible (see section 4).

### Why state was still not allowed

1. **The diamond problem with data has no clean solution.** With methods, an ambiguity is resolved by the "most specific implementation" rule, or the class must override (section 7). With fields it can't be: if `IA` and `IB` both derive from an `IBase` that has a field, it's unclear whether the object holds one copy or two. C++ needed **virtual inheritance** for exactly this, one of its most painful features, and C# deliberately avoided it.
2. **CLR object layout.** The class defines where its fields sit in memory. A type, including a struct, can implement dozens of interfaces. If each interface brought its own fields, the layout would have to be assembled from pieces, plus rules for the order in which interface "constructors" run. That's a big runtime complication.
3. **An interface stays a contract.** A default method can only rely on other interface members, so it's expressed through the contract. Storing data is the class's job. **Static** fields *are* allowed because they belong to the interface type itself, not to each instance, so they don't affect object layout.

> [!success] One sentence for the interview
> "Interfaces got behaviour so APIs can evolve without breaking changes and so generic code can abstract over static members. They didn't get state, because a diamond with data can't be resolved cleanly and because data belongs to the class. That's the real boundary today: shared fields, protected state or a constructor → abstract class; a contract → interface."

---

## 9. Practical guidance: interface + abstract base class together

```csharp
// The contract: what consumers depend on, what DI registers, what tests mock
public interface IRepository<T> where T : class, IEntity
{
    Task<T?> GetAsync(int id, CancellationToken ct = default);
    Task AddAsync(T entity, CancellationToken ct = default);
}

// The shared implementation: state + the template method pattern
public abstract class RepositoryBase<T>(AppDbContext db) : IRepository<T>
    where T : class, IEntity
{
    protected AppDbContext Db { get; } = db;          // shared state
    protected DbSet<T> Set => Db.Set<T>();

    public virtual Task<T?> GetAsync(int id, CancellationToken ct = default)
        => Set.FirstOrDefaultAsync(e => e.Id == id, ct);

    public async Task AddAsync(T entity, CancellationToken ct = default)   // the template: fixed steps
    {
        Validate(entity);                             // hook
        await Set.AddAsync(entity, ct);
        await Db.SaveChangesAsync(ct);
        await OnAddedAsync(entity, ct);               // hook
    }

    protected abstract void Validate(T entity);       // MUST be provided
    protected virtual Task OnAddedAsync(T entity, CancellationToken ct) => Task.CompletedTask;   // CAN be provided
}

public sealed class OrderRepository(AppDbContext db) : RepositoryBase<Order>(db)
{
    protected override void Validate(Order o)
    {
        if (o.Lines.Count == 0) throw new ValidationException("Empty order");
    }
}

// DI: consumers see only the interface
builder.Services.AddScoped<IRepository<Order>, OrderRepository>();
```

- The **interface** keeps consumers decoupled: `OrdersService(IRepository<Order> repo)` can be given a mock (`Substitute.For<IRepository<Order>>()`) or a completely different implementation that doesn't use the base class at all.
- The **abstract class** removes duplication between implementations and fixes the algorithm's order (template method), with `abstract` hooks that must be filled and `virtual` hooks that may be.
- Default interface methods are **not a replacement** for a base class: they can't touch state and aren't visible on the class. Use them mostly to **evolve a published interface** or to add small convenience overloads built on the abstract members.

---

## Comparison table

| | Interface (C# 12) | Abstract class |
|---|---|---|
| Multiple inheritance | ✅ a type implements many | ❌ only one base class |
| Structs can use it | ✅ implement | ❌ can't inherit |
| Instance fields / state | ❌ | ✅ |
| Constructors | ❌ (only a static constructor) | ✅ (usually `protected`) |
| Method bodies | ✅ default methods (C# 8, needs .NET Core 3.0+) | ✅ |
| Default body visible on the class | ❌ only through the interface type | ✅ inherited members are on the class |
| Abstract members | ✅ (the default) | ✅ `abstract` |
| Static members | ✅ (C# 8) | ✅ |
| Static abstract / virtual members | ✅ (C# 11, .NET 7) | ❌ static is never virtual on a class |
| Private helpers | ✅ (C# 8) | ✅ |
| `protected` members | only for derived interfaces | ✅ protected state and methods for subclasses |
| Explicit implementation | ✅ | n/a |
| Adding a member later | non-breaking if it has a default body | non-breaking if it's virtual/non-abstract; breaking if `abstract` |
| Typical role | contract, capability, DI, mocking, generic constraints | shared implementation, template method, protected state |

---

## Pitfalls

> [!warning] Pitfall 1: the default method isn't on the class
> ```csharp
> var logger = new ConsoleLogger();
> logger.LogError("x");               // ❌ CS1061
> ((ILogger)logger).LogError("x");    // ✅
> ```
> Code that uses `var` or the concrete type won't see default methods. Depend on the interface type (which you should do anyway with DI).

> [!warning] Pitfall 2: default methods don't work on .NET Framework
> A library targeting `netstandard2.0` or `net48` can't declare default interface methods: the runtime doesn't support them, and you get a compile error even with a new `LangVersion`. If you need the library on .NET Framework, version interfaces the old way (a new `IFoo2 : IFoo`) or use an abstract class.

> [!warning] Pitfall 3: calling a struct through an interface boxes it
> ```csharp
> var list = new List<IComparable<Point>>();   // every Add boxes a Point 📦
> IDisposable d = myStructEnumerator;          // boxed copy: Dispose runs on the copy
> ```
> Use generic constraints (`where T : struct, IFoo`) on hot paths.

> [!warning] Pitfall 4: an interface with static abstract members can't be a type argument
> ```csharp
> List<INumber<int>> list;              // ❌ CS8920: the interface can't be used as a type argument
>                                       //    (its static abstract members have no implementation to call)
> INumber<int> n = 5;                   // compiles, but boxes, and you can't call n.Zero / n + n through it
> ```
> These interfaces only make sense as constraints: `where T : INumber<T>`.

> [!warning] Pitfall 5: calling a virtual method from the abstract class's constructor
> ```csharp
> public abstract class Base
> {
>     protected Base() => Init();          // runs BEFORE the derived constructor body
>     protected abstract void Init();
> }
> public class Derived : Base
> {
>     private readonly List<int> _items;
>     public Derived() => _items = [];
>     protected override void Init() => _items.Add(1);   // 💥 NullReferenceException
> }
> ```
> Analyzer CA2214. Keep base constructors simple, or use a factory method.

> [!warning] Pitfall 6: "fake state" through a static field in an interface
> A static field in an interface is **shared by every implementer**, not per object. It's not a way to give an interface instance state.

---

## Likely follow-up questions

- [ ] **Since C# 8 interfaces have bodies, is an abstract class still needed?** Yes: interfaces still have no instance fields, constructors or protected state, and their default methods aren't visible on the class. Shared state and the template method pattern need an abstract class.
- [ ] **Why were default interface methods added?** Mainly for API versioning: to add a member to a published interface (e.g. in the BCL) without breaking every implementer. Interop with Java/Swift interfaces (Xamarin) was a second reason.
- [ ] **Why can interfaces have methods with bodies but still no instance fields?** Behaviour can be disambiguated (the most specific implementation, or the class overrides); state can't: a diamond with fields means one copy or two, which is the C++ virtual-inheritance problem. Fields would also complicate object layout in the CLR. Static fields are fine because they belong to the interface type, not to each instance. See section 8.
- [ ] **Why can't you call a default method on the class instance?** The default body belongs to the interface, not the class; the class doesn't inherit it as a member. It's reached only by interface dispatch, so you need an interface-typed reference.
- [ ] **How does C# solve the diamond problem?** Interfaces carry no state, so only the method body is ambiguous. The runtime picks the most specific implementation; if there isn't a single one, the compiler gives CS8705 and you must implement the member in the class (or in a derived interface).
- [ ] **What are static abstract members for?** Contracts on the type itself: factories (`T.Parse`), constants (`T.Zero`) and operators (`+`), callable through a generic type parameter. That's generic math (`INumber<T>`, C# 11 / .NET 7). Abstract classes can't do it.
- [ ] **Interface or abstract class for DI and unit tests?** An interface. Mocking libraries can mock abstract classes too, but only their virtual/abstract members, and the constructor still runs. An interface keeps the consumer independent of any implementation.
- [ ] **Does a struct implementing an interface allocate?** Not by itself. It allocates (boxes) when converted to the interface type; calls through a generic `T` constrained to the interface don't box.
- [ ] **When do you use explicit interface implementation?** To resolve a name clash between two interfaces, to hide a member from the class's public surface, or to implement a member with a different return type. It's callable only through the interface and can't be virtual.
- [ ] **Which is better for versioning a library?** Historically an abstract class (adding a virtual method doesn't break subclasses). Since C# 8, an interface member with a default body is also non-breaking, but only on runtimes that support default methods.
- [ ] **Can an abstract class implement an interface without implementing its members?** Yes: it maps them to `abstract` members (`public abstract double Area();`) and leaves them to derived classes.

> [!note] .NET analogy in one sentence
> An interface is the socket standard (any number of devices can plug into it, and since C# 8 it can come with a default adapter, but it holds no current); an abstract class is a half-built appliance with its own wiring and state that you finish by inheriting from it, and you can only start from one.
