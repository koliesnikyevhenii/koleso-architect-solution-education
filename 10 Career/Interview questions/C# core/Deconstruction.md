# What is deconstruction?

> [!success] Short answer (30 seconds)
> - **Deconstruction** (C# 7.0) splits one value into several variables in one statement: `var (id, name) = GetUser();`. It's the reverse of building a tuple.
> - **Tuples** deconstruct natively. **Any other type** needs a `Deconstruct(out T1 a, out T2 b, …)` method, either an instance method or an extension method. The compiler finds it **by pattern** (duck typing), with no interface involved.
> - **Positional records** get `Deconstruct` generated, and `KeyValuePair<K,V>` has one (.NET Core 2.0+), so `foreach (var (key, value) in dict)` works.
> - The same mechanism powers **positional patterns** (C# 8): `if (point is (0, 0))`, `(x, y) switch { … }`.
> - It's **positional**: the variable names don't matter, only the order. A wrong order compiles silently.

---

## 1. The syntax forms (C# 7.0 → C# 10)

```csharp
(int Id, string Name) GetUser() => (1, "Ann");

var (id, name) = GetUser();               // C# 7.0: declare new variables, types inferred
(int id2, string name2) = GetUser();      // C# 7.0: explicit types
(int id3, var name3) = GetUser();         // C# 7.0: explicit and var mixed per element

int a = 1, b = 2;
(a, b) = (b, a);                          // C# 7.0: assign into EXISTING variables → swap, no temp

int existing;
(existing, var fresh) = GetUser();        // C# 10: mix existing variables and new declarations
                                          //        (before C# 10: CS8184)

var (_, onlyName) = GetUser();            // C# 7.0: discard the parts you don't need
var (x, _, _) = (1, 2, 3);                // several discards are fine
```

Assignment targets can be anything assignable: locals, fields, properties, array elements.

```csharp
public sealed class Point
{
    public int X { get; }
    public int Y { get; }

    public Point(int x, int y) => (X, Y) = (x, y);   // common one-line constructor idiom
}
```

> [!tip] `var (a, b)` vs `(var a, var b)`
> Both mean the same thing. `var (a, b)` is shorter; the per-element form is needed only when you mix `var` with explicit types or existing variables.

---

## 2. How it works: tuples natively, everything else via `Deconstruct`

**Tuples** (`ValueTuple`, see [[Tuple vs ValueTuple]]) are understood by the compiler directly: it just reads `Item1`, `Item2`… For **every other type**, the compiler looks for an accessible method named `Deconstruct` with **only `out` parameters**, one per variable:

```csharp
public sealed class User
{
    public int Id { get; init; }
    public string FirstName { get; init; } = "";
    public string LastName { get; init; } = "";

    public void Deconstruct(out int id, out string fullName)
    {
        id = Id;
        fullName = $"{FirstName} {LastName}";
    }

    // overload by NUMBER of parameters: fine
    public void Deconstruct(out int id, out string firstName, out string lastName)
        => (id, firstName, lastName) = (Id, FirstName, LastName);
}

var user = new User { Id = 1, FirstName = "Ann", LastName = "Lee" };
var (id, full) = user;            // → user.Deconstruct(out var id, out var full)
var (id2, first, last) = user;    // → the 3-parameter overload
```

- **Pattern-based (duck typing)**: no interface, no attribute. The name `Deconstruct` plus `out` parameters is enough, like `GetEnumerator` for `foreach` or `GetAwaiter` for `await`.
- Overload resolution is by the **number of variables** on the left. Two overloads with the **same arity** that differ only in parameter types are ambiguous at the call site (see Pitfall 3).
- It's just a method call, so it can contain logic (computing `fullName` above), but keep it cheap and side-effect-free.

**Extension `Deconstruct` for a type you don't own**

```csharp
public static class DateTimeExtensions
{
    public static void Deconstruct(this DateTime dt, out int year, out int month, out int day)
        => (year, month, day) = (dt.Year, dt.Month, dt.Day);
}

var (year, month, day) = DateTime.Today;   // works: the compiler finds the extension method
```

The `using` for the namespace of the extension class must be in scope, as for any extension method.

---

## 3. Built-in and generated `Deconstruct`

```csharp
// Positional record (C# 9 record class, C# 10 record struct): Deconstruct is generated
public record Person(string FirstName, string LastName);
var (first, last) = new Person("Ann", "Lee");

// KeyValuePair<TKey, TValue>.Deconstruct: .NET Core 2.0+ (not in .NET Framework)
var prices = new Dictionary<string, decimal> { ["apple"] = 1.2m };
foreach (var (key, value) in prices)       // instead of kv.Key / kv.Value
    Console.WriteLine($"{key}: {value}");

// System.Tuple (the old class) via TupleExtensions.Deconstruct
var old = Tuple.Create(1, "Ann");
var (oldId, oldName) = old;
```

- Records: only **positional** records (with a primary-constructor parameter list) get `Deconstruct`, with parameters in the declared order. A record with only regular properties doesn't. See [[Records and record structs]].
- Dictionaries: `foreach (var (key, value) in dict)` is the modern idiom. See [[Dictionary and GetHashCode]].
- `DictionaryEntry` (from the non-generic `Hashtable`) also has `Deconstruct(out object key, out object? value)` since .NET Core 2.0.

---

## 4. Nested deconstruction and `foreach`

```csharp
var data = (1, ("Ann", "Lee"));
var (id, (first, last)) = data;                     // C# 7.0: nested

record Name(string First, string Last);
record Employee(int Id, Name Name);
var (empId, (f, l)) = new Employee(7, new Name("Bob", "Ray"));   // nested Deconstruct calls

var points = new List<(int X, int Y)> { (1, 2), (3, 4) };
foreach (var (x, y) in points)                      // C# 7.0: deconstruction in foreach
    Console.WriteLine(x + y);
```

**Lambda parameters cannot be deconstructed** (not supported up to and including C# 14):

```csharp
var sums = points.Select(((x, y)) => x + y);   // ❌ compile error
var sums2 = points.Select(p => p.X + p.Y);     // ✅ use the tuple element names
var sums3 = points.Select(p => { var (x, y) = p; return x + y; });   // ✅ deconstruct inside the body
```

---

## 5. Positional patterns (C# 8): deconstruction inside pattern matching

A **positional pattern** `(p1, p2, …)` deconstructs the value (tuple natively, otherwise via `Deconstruct`) and matches each part against a sub-pattern:

```csharp
public record Point(int X, int Y);

if (point is (0, 0)) Console.WriteLine("origin");            // calls Deconstruct, and checks null first
if (point is Point(> 0, var y)) Console.WriteLine($"y = {y}"); // type + positional; relational > is C# 9

string Quadrant(Point p) => p switch
{
    (0, 0)         => "origin",
    ( > 0, > 0)    => "I",
    ( < 0, > 0)    => "II",
    ( < 0, < 0)    => "III",
    ( > 0, < 0)    => "IV",
    _              => "on an axis",
};

// Tuple pattern: switch on several values at once, no need to declare a tuple type
string Classify(bool isAdmin, bool isActive) => (isAdmin, isActive) switch
{
    (true, true)  => "active admin",
    (true, false) => "disabled admin",
    (false, _)    => "user",
};
```

**Property patterns** (C# 8, extended form `{ A.B: … }` in C# 10) are the alternative that matches **by name**, not by position, and needs no `Deconstruct`:

```csharp
if (point is { X: 0, Y: 0 }) { }                 // same check as (0, 0), but explicit
if (order is { Customer.Country: "UA" }) { }      // C# 10 extended property pattern
```

> [!tip] Positional vs property pattern
> Positional is shorter and reads well for small, "obviously ordered" types (`Point(X, Y)`, tuples). Property patterns survive reordering and adding members, so they're safer for domain types with many fields.

---

## Which types support deconstruction and how

| Type | How | Since |
|---|---|---|
| `ValueTuple` `(int, string)` | natively by the compiler, no method call | C# 7.0 |
| `System.Tuple<...>` | `TupleExtensions.Deconstruct` extension methods | .NET Framework 4.7 / .NET Core 2.0 |
| Positional `record` / `record struct` | compiler-generated `Deconstruct`, in primary-constructor order | C# 9 / C# 10 |
| Non-positional record, ordinary class/struct | only if you write `Deconstruct(out …)` | C# 7.0 |
| `KeyValuePair<TKey, TValue>` | built-in `Deconstruct(out key, out value)` | .NET Core 2.0 (not .NET Framework) |
| `DictionaryEntry` | built-in `Deconstruct(out key, out value)` | .NET Core 2.0 |
| Types you don't own (`DateTime`, third-party) | your own extension `Deconstruct` | C# 7.0 |
| Pattern matching on these types | positional pattern `is (a, b)` / `switch` | C# 8 |
| Mixing existing variables and new declarations | `(existing, var fresh) = …` | C# 10 |

---

## Pitfalls

> [!warning] Pitfall 1: it's positional, the names mean nothing
> ```csharp
> public record Size(int Width, int Height);
> var (height, width) = new Size(Width: 1920, Height: 1080);
> // height == 1920, width == 1080 😱 compiles without a warning
> ```
> The names on the left are just new variable names. Unlike tuple literals with mismatched names (warning CS8123), there's no warning here. For types with several fields of the same type, prefer property access or property patterns.

> [!warning] Pitfall 2: changing `Deconstruct` (or a positional record) breaks callers
> ```csharp
> public record Person(string FirstName, string LastName);               // v1
> public record Person(string FirstName, string MiddleName, string LastName); // v2
> // every `var (first, last) = person;` → compile error (no 2-arg Deconstruct)
> // reordering two string parameters → no error at all, values silently swapped
> ```
> A positional record's parameter order **is** a public contract. Be careful with positional records in public libraries/APIs; for evolving types you can keep the old shape by adding an explicit `Deconstruct` overload.

> [!warning] Pitfall 3: overloads with the same arity are ambiguous
> ```csharp
> public void Deconstruct(out int id, out string name) { … }
> public void Deconstruct(out string name, out int id) { … }   // declaring it compiles…
>
> var (a, b) = user;   // ❌ …but the call is ambiguous: the compiler can't pick one
> ```
> Overload `Deconstruct` only by the **number** of parameters.

> [!warning] Pitfall 4: `null` throws, patterns don't
> ```csharp
> Point? p = null;
> var (x, y) = p;          // 💥 NullReferenceException: it's a method call on null (nullable warning too)
> if (p is (0, 0)) { }     // ✅ a positional pattern checks for null first → false
> ```

> [!warning] Pitfall 5: you get copies, not references
> ```csharp
> var (x, y) = point;
> x = 100;                  // point.X is unchanged: x is a copy (out parameters copy the values)
> ```
> - Deconstructing a struct through an extension `Deconstruct(this BigStruct s, …)` copies the whole struct into the method; for large structs use `this in BigStruct s` (C# 7.2) or an instance method.
> - A tuple deconstruction / swap `(a, b) = (b, a)` doesn't allocate: `ValueTuple` is a struct, and the compiler usually doesn't even build it. Deconstructing a class or record allocates nothing either; it's just a method call with `out` arguments.
> - A positional pattern on an `object` that has no `Deconstruct` falls back to `ITuple` (C# 8), which goes through `object` indexing, so value-type elements get **boxed**.

> [!warning] Pitfall 6: `_` is a discard only if no variable named `_` exists
> In `var (_, x) = …` the `_` is always a discard. But in assignment form `(_, x) = …`, if a local or parameter named `_` is in scope (old code, lambdas like `_ => …`), the value is **assigned** to it. Don't name variables `_`.

---

## Likely follow-up questions

- [ ] **Is deconstruction only for tuples?** No. Tuples are built in; any type works once it has an accessible `Deconstruct(out …)` method, instance or extension. Records and `KeyValuePair` already have one.
- [ ] **Is there an interface like `IDeconstructable`?** No, it's pattern-based like `GetEnumerator` (`foreach`), `GetAwaiter` (`await`) and `Dispose` for `ref struct` in `using`. The compiler looks for a method by name and shape.
- [ ] **What does `var (a, b) = obj;` compile to?** Roughly `obj.Deconstruct(out var a, out var b);` (or `Ext.Deconstruct(obj, out var a, out var b)` for an extension). For a tuple, it reads `Item1`/`Item2` directly.
- [ ] **Can you overload `Deconstruct`?** Yes, by the number of `out` parameters. Two overloads with the same count are ambiguous at the call site.
- [ ] **Does a non-positional record have `Deconstruct`?** No. Only records with a primary-constructor parameter list (`record Person(string Name)`) get it generated.
- [ ] **How do positional patterns relate to deconstruction?** `x is (0, 0)` and `switch` arms like `(> 0, var y)` call the same `Deconstruct` (or read tuple elements) and then match each part. They also null-check first.
- [ ] **Positional pattern vs property pattern?** Positional matches by order and needs `Deconstruct`; property `{ X: 0 }` matches by name, needs nothing extra and is safer when the type evolves.
- [ ] **Why does `foreach (var (k, v) in dict)` not compile on .NET Framework?** `KeyValuePair.Deconstruct` was added in .NET Core 2.0. On .NET Framework you can add your own extension `Deconstruct`.
- [ ] **Can you deconstruct a lambda parameter, like `((x, y)) => x + y`?** No, not supported. Use `p => p.X + p.Y` or deconstruct inside the lambda body.
- [ ] **How do you swap two variables?** `(a, b) = (b, a);`, no temporary variable and no allocation.
- [ ] **What changed in C# 10?** You can mix existing variables and new declarations in one deconstruction: `(existing, var fresh) = GetPair();`.

> [!note] .NET analogy in one sentence
> Deconstruction is the inverse of a constructor: a constructor takes N values and builds one object, `Deconstruct` takes one object and hands back N values through `out` parameters, and the compiler wires it up by name the same way `foreach` finds `GetEnumerator`.
