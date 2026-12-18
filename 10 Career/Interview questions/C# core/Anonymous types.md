# What are anonymous types?

> [!success] Short answer (30 seconds)
> - An **anonymous type** is a class the **compiler generates for you** from an expression like `new { Id = 1, Name = "Ann" }`. You never write or name the type, so you hold it in a **`var`**. It appeared in **C# 3.0** (.NET 3.5) together with LINQ.
> - The generated type is an **`internal sealed class`** with **read-only properties** (immutable), and it overrides `Equals` / `GetHashCode` / `ToString` over **all properties**. `Equals` is **value equality**, but `==` still compares **references**.
> - Use it **inside one method**: LINQ / EF Core projections (`Select(u => new { u.Id, u.Name })`), composite `GroupBy` keys, and "property bags" for APIs that read objects by reflection (route values, Dapper parameters, `Results.Ok(new { ... })`). To return data from a method, use a [[Tuple vs ValueTuple|ValueTuple]] or a [[Records and record structs|record]].

---

## 1. Syntax: `new { ... }` and `var`

```csharp
var user = new { Id = 1, Name = "Ann" };
Console.WriteLine(user.Name);     // Ann: real, strongly typed property, IntelliSense works
// user.Name = "Bob";             // ❌ CS0200: the property is read-only

// Projection initializers: the property name is inferred from the expression
var name = "Ann";
var u = GetUser();
var a = new { u.Id, u.Address.City, name };
// → a.Id, a.City, a.name

// var is required: the type has no name you can write
// SomeType x = new { Id = 1 };   // there is no "SomeType" to write here

// Implicitly typed arrays of anonymous objects (same shape → same type)
var items = new[] { new { Id = 1, Name = "Ann" }, new { Id = 2, Name = "Bob" } };
```

- The property **types are inferred** from the values. `new { X = null }` is an error (CS0828): `null` has no type, so you write `new { X = (string?)null }`.
- Two properties with the same name (written or inferred) is an error (CS0833): `new { a.Id, b.Id }` → name one of them, `new { a.Id, OtherId = b.Id }`.
- Only **properties**: no methods, no events, no custom constructors.

---

## 2. What the compiler generates (how it works inside)

For `new { Id = 1, Name = "Ann" }` the compiler emits roughly this (simplified; the real type is generic over the property types and has an unspeakable name like `<>f__AnonymousType0<...>`):

```csharp
[CompilerGenerated]
internal sealed class <>f__AnonymousType0<TId, TName>   // derives from object
{
    public TId Id { get; }          // get-only → immutable
    public TName Name { get; }

    public <>f__AnonymousType0(TId id, TName name) { Id = id; Name = name; }

    public override bool Equals(object? obj) =>          // value equality over ALL properties
        obj is <>f__AnonymousType0<TId, TName> other
        && EqualityComparer<TId>.Default.Equals(Id, other.Id)
        && EqualityComparer<TName>.Default.Equals(Name, other.Name);

    public override int GetHashCode() => /* combines the hash of every property */;

    public override string ToString() => $"{{ Id = {Id}, Name = {Name} }}";
}
```

```csharp
var x = new { Id = 1, Name = "Ann" };
var y = new { Id = 1, Name = "Ann" };

Console.WriteLine(x.Equals(y));   // True:  overridden Equals, compares the properties
Console.WriteLine(x == y);        // False: no operator ==, so it's a reference comparison
Console.WriteLine(x);             // { Id = 1, Name = Ann }
Console.WriteLine(x.GetHashCode() == y.GetHashCode());   // True
```

- **A class** (reference type): heap allocation, can be `null`.
- **Immutable**: the properties are get-only. Because `Equals`/`GetHashCode` depend on all properties and they can't change, an anonymous object is a **safe key** for a `Dictionary` / `HashSet` / `GroupBy` (see [[Dictionary and GetHashCode]]).

---

## 3. Type identity: when two anonymous objects share a type

```csharp
var a = new { Id = 1, Name = "Ann" };
var b = new { Id = 2, Name = "Bob" };
var c = new { Name = "Ann", Id = 1 };   // different ORDER

Console.WriteLine(a.GetType() == b.GetType());  // True:  same names, same types, same order
Console.WriteLine(a.GetType() == c.GetType());  // False: different order → different type
Console.WriteLine(a.Equals(c));                 // False: different types

a = b;      // ✅ compiles: same type
// a = c;   // ❌ CS0029: cannot convert
```

- Within **one assembly**, anonymous object initializers with the **same property names, the same types and the same order** share **one generated type**.
- Names are **case-sensitive**: `new { id = 1 }` and `new { Id = 1 }` are different types.
- Two different assemblies each generate their own type, even for the same shape.

---

## 4. Scope: why it stays inside the method

```csharp
// ❌ You can't name the type in a signature
// ??? GetUser() => new { Id = 1, Name = "Ann" };

// Compiles, but bad: the caller loses the static type
object GetUserObj() => new { Id = 1, Name = "Ann" };
dynamic GetUserDyn() => new { Id = 1, Name = "Ann" };    // no IntelliSense, errors move to runtime

// ✅ Return a named type instead
(int Id, string Name) GetUserTuple() => (1, "Ann");       // private/internal helpers
public record UserDto(int Id, string Name);               // public API, JSON, contracts
```

- The type is **unspeakable**: you can't write it as a parameter, return type, field or property type.
- It still flows through **generic type inference** inside the method: `items.Where(...)`, `List<T>` via `items.ToList()`, `Dictionary` via `ToDictionary(...)` all work with `T` = the anonymous type.
- Rule of thumb: an anonymous type is a **local, temporary shape**. Once it crosses a method boundary, give it a name.

---

## 5. Main use: LINQ and EF Core

```csharp
// Projection: EF Core translates it into SELECT Id, Name (only the columns you need)
var users = await db.Users
    .Where(u => u.IsActive)
    .Select(u => new { u.Id, u.Name, OrderCount = u.Orders.Count })
    .ToListAsync();

// Composite key in GroupBy: works because Equals/GetHashCode cover all properties
var stats = orders
    .GroupBy(o => new { o.CustomerId, o.CreatedAt.Year })
    .Select(g => new { g.Key.CustomerId, g.Key.Year, Total = g.Sum(o => o.Amount) });

// Joins on several columns: both sides must produce the SAME anonymous type
var q = from o in db.Orders
        join s in db.Shipments
            on new { o.Id, o.Region } equals new { Id = s.OrderId, s.Region }
        select new { o.Id, s.TrackingNumber };
```

- **Works in expression trees.** `new { u.Id }` is a `NewExpression`, which EF Core understands. A tuple literal `(u.Id, u.Name)` is **not allowed** in an expression tree (CS8143). This is the main reason anonymous types are still everywhere in EF Core code (see [[Tuple vs ValueTuple#Pitfalls]]).

---

## 6. Use as a "property bag" (ASP.NET Core, Dapper)

Many APIs take `object` and read its **public properties by reflection**. An anonymous object is the shortest way to pass named values:

```csharp
// Minimal API: serialized to {"id":1,"name":"Ann"}
app.MapGet("/users/{id}", (int id) => Results.Ok(new { Id = id, Name = "Ann" }));

// MVC: route values
return RedirectToAction("Details", new { id = 5, tab = "orders" });   // /Users/Details/5?tab=orders
var url = Url.Action("Details", "Users", new { id = 5 });

// Tag helpers / HTML helpers: HTML attributes
@Html.TextBoxFor(m => m.Name, new { @class = "form-control", placeholder = "Name" })

// Dapper: SQL parameters by property name
var user = await conn.QuerySingleAsync<User>(
    "SELECT * FROM Users WHERE Id = @Id AND TenantId = @TenantId",
    new { Id = 5, TenantId = tenantId });
```

- Reflection (`GetType().GetProperties()`) works fine on anonymous types, because the **properties are public** even though the class is `internal`. `dynamic` is different, see the pitfalls.

---

## 7. `with` on anonymous types (C# 10)

```csharp
var a = new { Id = 1, Name = "Ann" };
var b = a with { Name = "Bob" };    // C# 10+: a NEW object, a is unchanged

Console.WriteLine(a);   // { Id = 1, Name = Ann }
Console.WriteLine(b);   // { Id = 1, Name = Bob }
```

- `with` creates a **copy** with some properties replaced (non-destructive mutation), same as for records and structs.
- It's a shallow copy: a reference-type property (e.g. a `List<T>`) is shared between `a` and `b`.

---

## 8. JSON serialization

```csharp
var json = JsonSerializer.Serialize(new { Id = 1, Name = "Ann" });
// {"Id":1,"Name":"Ann"}  ✅ public properties are serialized (camelCase in ASP.NET Core by default)

// Deserializing INTO an anonymous type is awkward: you have no type to pass to Deserialize<T>.
// Newtonsoft.Json has a "by example" helper:
var shape = new { Id = 0, Name = "" };
var obj = JsonConvert.DeserializeAnonymousType(json, shape);
Console.WriteLine(obj!.Name);   // Ann
```

- Serializing an anonymous object is fine and common (ad-hoc API responses, logging).
- For **reading** JSON, deserialize into a named `record` / DTO, or use `JsonDocument` / `JsonNode` for one-off access.

---

## Comparison table

| | Anonymous type | `ValueTuple` | `record` / `record struct` |
|---|---|---|---|
| Syntax | `new { Id = 1, Name = "Ann" }` | `(Id: 1, Name: "Ann")` | `record User(int Id, string Name);` then `new User(1, "Ann")` |
| Kind | `internal sealed` class | struct | class (`record`) or struct (`record struct`) |
| Named type you can write | ❌ only `var` | ✅ `(int Id, string Name)` | ✅ `User` |
| Can be returned from a method | ❌ (only as `object` / `dynamic`) | ✅ | ✅ |
| Mutability | immutable (get-only properties) | mutable (public fields) | `record`: immutable (`init`) by default; `record struct`: mutable unless `readonly record struct` |
| Members | properties | fields `Item1…` + compile-time names | properties, plus your own methods, validation, interfaces |
| Names at runtime / in JSON | ✅ real properties | ❌ only `Item1…` (fields) | ✅ real properties |
| `Equals` | value equality | value equality | value equality |
| `==` | ❌ reference comparison | ✅ element by element (C# 7.3+) | ✅ value equality (generated operator) |
| `ToString` | `{ Id = 1, Name = Ann }` | `(1, Ann)` | `User { Id = 1, Name = Ann }` |
| `with` | ✅ C# 10+ | ✅ C# 10+ | ✅ C# 9+ (`record`), C# 10+ (`record struct`) |
| Deconstruction | ❌ | ✅ | ✅ (positional records) |
| Expression trees (EF Core) | ✅ | ❌ CS8143 for tuple literals | ✅ (constructor call / object initializer) |
| Appeared in | C# 3.0 (2007) | C# 7.0 (2017) | C# 9 (`record`), C# 10 (`record struct`) |
| Best for | LINQ projections, local grouping, property bags | multiple return values of private methods, local composite keys | public APIs, DTOs, anything serialized or shared |

---

## Pitfalls

> [!warning] Pitfall 1: `==` compares references
> ```csharp
> var a = new { Id = 1 };
> var b = new { Id = 1 };
> Console.WriteLine(a == b);        // False 😱 two different objects
> Console.WriteLine(a.Equals(b));   // True
> ```
> Only `Equals` (and everything built on it: `Dictionary`, `HashSet`, `GroupBy`, `Distinct`, `Contains`) uses value equality. Records, by contrast, generate `==`.

> [!warning] Pitfall 2: `dynamic` across assemblies → `RuntimeBinderException`
> ```csharp
> // Assembly A (class library)
> public static object GetUser() => new { Id = 1, Name = "Ann" };
>
> // Assembly B (the app)
> dynamic user = Library.GetUser();
> Console.WriteLine(user.Name);
> // 💥 RuntimeBinderException: 'object' does not contain a definition for 'Name'
> ```
> The anonymous type is **`internal`** to assembly A, and the runtime binder respects accessibility, so code in assembly B can't see its properties. The classic case is a Razor view with `@model dynamic` (or `ViewBag.X = new { ... }`) where the anonymous object was created in **another assembly** than the one the view is compiled into. Fixes: use a named model class / record (best), or `[InternalsVisibleTo]` (a workaround). Reflection (`GetProperty("Name")`) still works, because the properties are public.

> [!warning] Pitfall 3: a different property order means a different type
> ```csharp
> var list = new[] { new { Id = 1, Name = "Ann" }, new { Name = "Bob", Id = 2 } };
> // ❌ CS0826: no best type found for the implicitly typed array
> ```
> The same applies to `join ... on new { ... } equals new { ... }`: both sides must have the same names, types and order, otherwise the query doesn't compile. Rename with `Id = s.OrderId` to make the shapes match.

> [!warning] Pitfall 4: returning `object` / `dynamic` to "get around" the type
> It compiles, but you lose compile-time checking, IntelliSense and refactoring support, and you open the door to Pitfall 2. If the data leaves the method, give it a name: a `ValueTuple` for private code, a `record` for anything public.

> [!warning] Pitfall 5: EF Core projections and client evaluation
> ```csharp
> db.Users.Select(u => new { u.Id, Display = FormatName(u) })   // FormatName is your C# method
> ```
> EF Core can only translate what it understands into SQL. A custom method in the **final** `Select` is evaluated on the client (allowed), but the same anonymous object used later in `Where` / `OrderBy` makes the query fail with "could not be translated". Keep projections translatable, or call `AsEnumerable()` deliberately.

---

## Likely follow-up questions

- [ ] **Are anonymous types value types or reference types?** Reference types: the compiler generates an `internal sealed class` deriving from `object`. Not to be confused with tuples, which are structs.
- [ ] **Can you modify an anonymous object?** No, the properties are get-only. Since C# 10 you can create a modified copy with `with { ... }`.
- [ ] **How does `GroupBy(x => new { x.A, x.B })` work?** The generated `Equals`/`GetHashCode` compare all properties, so two keys with equal `A` and `B` land in the same group. EF Core translates it into `GROUP BY A, B`.
- [ ] **Why do we still use anonymous types in EF Core instead of tuples?** Expression trees can't contain tuple literals (CS8143), while `new { ... }` is a normal `NewExpression` that the LINQ provider can translate.
- [ ] **When do two anonymous objects have the same type?** In the same assembly, when they have the same property names (case-sensitive), the same property types and the same order.
- [ ] **Can you return an anonymous type from a method?** Only as `object` or `dynamic`, which throws away static typing. Use a `ValueTuple` or a `record` instead.
- [ ] **Why does `dynamic` fail on an anonymous object from another assembly?** The type is `internal`, and the runtime binder enforces accessibility, so you get `RuntimeBinderException`. Reflection still works because the properties themselves are public.
- [ ] **Anonymous type vs `record`?** Both are immutable classes with value-based `Equals` and a readable `ToString`. A record is a **named** type: you can return it, add methods and validation, it has `==` and deconstruction, and it's the right choice for DTOs and public contracts.
- [ ] **Anonymous type vs ValueTuple?** Anonymous type: class, immutable, real property names at runtime, works in expression trees, can't be returned. ValueTuple: struct, mutable fields, names only at compile time, can be returned, not allowed in expression trees.
- [ ] **Can an anonymous type have methods or implement an interface?** No. Only properties. If you need behaviour, write a class or record.

> [!note] .NET analogy in one sentence
> An anonymous type is a throwaway, immutable "record without a name" that the compiler writes for you: perfect for shaping data inside one LINQ query, useless as soon as it has to leave the method.
