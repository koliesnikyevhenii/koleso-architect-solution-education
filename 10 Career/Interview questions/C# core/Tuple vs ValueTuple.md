# Tuple vs ValueTuple — what's the difference?

> [!success] Short answer (30 seconds)
> - **`System.Tuple<...>`** (.NET 4.0) is a **class**: it's allocated on the heap, it's **immutable**, and its elements are only `Item1`, `Item2`… It has no language syntax. Legacy.
> - **`System.ValueTuple<...>`** (C# 7.0) is a **struct**: no heap allocation, its elements are **mutable public fields**, and it has **language syntax** `(int Id, string Name)` with **named elements**, deconstruction and `==`.
> - Use `ValueTuple` for quick internal grouping, such as returning several values from a private method or a composite dictionary key. In a **public API** use a `record` / `record struct`. Use `Tuple` only when an old API makes you.

---

## 1. `Tuple` — the old reference type

```csharp
Tuple<int, string> t = Tuple.Create(1, "Ann");
Console.WriteLine(t.Item1);   // 1, names are only Item1, Item2…
// t.Item1 = 2;               // ❌ compile error: read-only properties

Tuple<int, string> Get() => Tuple.Create(1, "Ann");
var r = Get();
Console.WriteLine(r.Item2);   // what's Item2? the name says nothing
```

- A **class**, so every `Tuple.Create` is a heap allocation and work for the GC.
- **Immutable**: its properties are get-only.
- `Equals` compares the **contents** (structurally), not the reference. `==` compares **references**, because it's a class with no overloaded operator.
- No names, no syntax: hard to read.

---

## 2. `ValueTuple` — the modern struct with syntax

```csharp
(int Id, string Name) user = (1, "Ann");
Console.WriteLine(user.Name);       // named elements ✅
Console.WriteLine(user.Item2);      // Item2 still works too

user.Name = "Bob";                  // ✅ mutable: these are public fields

(int Id, string Name) GetUser() => (1, "Ann");

var (id, name) = GetUser();         // deconstruction
var (_, onlyName) = GetUser();      // discard the parts you don't need

(a, b) = (b, a);                    // swap without a temp variable

var p = (x: 1, y: 2);
var q = (1, 2);
Console.WriteLine(p == q);          // True: C# 7.3+, compares element by element

var count = 5; var title = "x";
var t = (count, title);             // C# 7.1+: names are inferred → t.count, t.title
```

**How it works inside**
```csharp
public struct ValueTuple<T1, T2> : IEquatable<ValueTuple<T1, T2>>, IComparable, ITuple /* … */
{
    public T1 Item1;   // fields, not properties
    public T2 Item2;
}
```
- A **struct**: it lives on the stack or inside the object that contains it, with no separate allocation.
- **The names exist only at compile time.** In IL the elements are always `Item1`, `Item2`. The compiler stores the names in a `[TupleElementNames]` attribute on the method signature, so other assemblies can see them, but there are **no names at runtime**.
- The names don't affect the type: `(int Id, string Name)` and `(int X, string Y)` are the same type, `ValueTuple<int, string>`.

---

## Comparison table

| | `Tuple<...>` | `ValueTuple<...>` |
|---|---|---|
| Kind | class (reference type) | struct (value type) |
| Memory | heap allocation | no allocation (copied by value) |
| Mutability | immutable (properties) | mutable (public fields) |
| Element names | only `Item1…` | `(int Id, string Name)`, compile time only |
| Language syntax | ❌ `Tuple.Create(...)` | ✅ `(1, "Ann")` |
| Deconstruction | via the `TupleExtensions.Deconstruct` extension methods | ✅ built in |
| `==` | compares references | compares elements (C# 7.3+) |
| `Equals` | structural | structural (`IEquatable<T>`, no boxing) |
| Can be `null` | yes | no (only `(int, string)?`) |
| More than 7 elements | nested `TRest` | nested `TRest` (the compiler hides it) |
| Appeared in | .NET 4.0 (2010) | C# 7.0 / .NET 4.7 / .NET Core (2017) |
| Status | legacy | modern |

---

## Pitfalls

> [!warning] Pitfall 1: the names disappear at runtime (JSON, reflection)
> ```csharp
> var data = (Id: 1, Name: "Ann");
> JsonSerializer.Serialize(data);
> // "{}" 😱 System.Text.Json ignores fields by default
> // with IncludeFields = true: {"Item1":1,"Item2":"Ann"}, still no names
> ```
> Don't return tuples from controllers or APIs and don't serialize them. Use a `record`.

> [!warning] Pitfall 2: it's a mutable struct, so you edit a copy
> ```csharp
> var list = new List<(int X, int Y)> { (1, 2) };
> list[0].X = 10;          // ❌ CS1612: the indexer returns a COPY
> list[0] = list[0] with { X = 10 };   // ✅ replace the whole element (C# 10+)
>
> var arr = new (int X, int Y)[] { (1, 2) };
> arr[0].X = 10;           // ✅ works with an array: an array element is a variable
> ```

> [!warning] Pitfall 3: mismatched names are only a warning
> ```csharp
> (int Width, int Height) size = (Height: 10, Width: 20);
> // warning CS8123: the names are ignored, assignment goes by POSITION
> // size.Width == 10 😱
> ```

> [!warning] Pitfall 4: not allowed in expression trees (EF Core)
> ```csharp
> db.Users.Select(u => (u.Id, u.Name));   // ❌ CS8143: an expression tree can't contain a tuple literal
> db.Users.Select(u => new { u.Id, u.Name });   // ✅ anonymous type
> ```

> [!warning] Pitfall 5: large tuples get copied
> A struct is copied on every assignment and every pass into a method. A tuple of 6–7 large fields that gets passed around a lot can end up slower than a class.

---

## When to use what

| Situation | Choice |
|---|---|
| A private/internal method returns 2–3 values | ✅ `ValueTuple`: `(bool Ok, string Error) Validate()` |
| A composite key in a `Dictionary` / `HashSet` | ✅ `ValueTuple`: `Dictionary<(int UserId, DateOnly Day), int>`, with `Equals`/`GetHashCode` already correct (see [[Dictionary and GetHashCode]]) |
| A swap or temporary grouping in LINQ | ✅ `ValueTuple` |
| A public API, DTO, response, anything serialized | ✅ `record` / `record struct`: real names, documentation, versioning |
| A LINQ projection in EF Core | anonymous type or DTO |
| An old API that takes or returns `Tuple<>` | `Tuple`, and convert it with `.ToValueTuple()` / `.ToTuple()` |
| A `Try` pattern | often better as an `out` parameter: `bool TryParse(string s, out int value)` |

---

## Likely follow-up questions

- [ ] **Where do the element names "live"?** Only in the compiler. In IL the elements are `Item1/Item2`, and the names are kept in a `[TupleElementNames]` attribute on the method or property signature. Reflection on the value itself won't show them.
- [ ] **Why is `ValueTuple` mutable when "structs should be immutable"?** A deliberate design choice: a tuple is a "bag of variables" with public fields so it can be built and deconstructed cheaply and modified in place. Its scope is meant to be local.
- [ ] **Is `ValueTuple` always faster than `Tuple`?** No heap allocation and no GC work. But with many large elements, copying a struct around can cost more than passing a reference.
- [ ] **How does `(1, "a") == (1, "a")` work?** The compiler expands it into an element-by-element `==` (C# 7.3+). It's not a method call.
- [ ] **ValueTuple vs anonymous type?** An anonymous type is a class with properties; it's immutable, it can't be returned from a method with a meaningful type, and it works in expression trees. A ValueTuple is a struct; it can be returned from a method, but it doesn't work in expression trees.
- [ ] **ValueTuple vs `record struct`?** Both are value types with structural equality. A `record struct` is a **named type**: its names survive at runtime and in JSON, it can have methods and validation, and it's the better choice for a public contract.
- [ ] **How do you handle more than 7 elements?** The 8th parameter is `TRest`, a nested tuple. The C# syntax hides this, but the IL contains `Item8` → `Rest.Item1`. If you need 8+ elements, you need a class or record.

> [!note] .NET analogy in one sentence
> `Tuple` is a nameless sealed box from .NET 4 on the heap; `ValueTuple` is a lightweight "bundle of variables" on the stack with names you can read, but those names only exist in the source code.
