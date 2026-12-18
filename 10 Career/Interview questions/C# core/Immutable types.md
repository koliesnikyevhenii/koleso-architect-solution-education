# What are immutable types and why do they matter?

> [!success] Short answer (30 seconds)
> - An **immutable type** is one whose **state can't change after construction**. "Modifying" it returns a **new instance**: `string.Replace`, `DateTime.AddDays`, `record with { ... }`.
> - **Why it matters:** thread safety without locks, stable hash codes (safe dictionary keys), no defensive copies, no aliasing bugs, and code that's easier to reason about and test. It's the natural fit for value objects (DDD), caches and configuration.
> - **Language tools:** `readonly` fields, get-only and `init` properties (C# 9), `required` (C# 11), `readonly struct` (C# 7.2), records + `with` (C# 9/10). **Collections:** `System.Collections.Immutable` (`ImmutableArray<T>`, `ImmutableList<T>`) and `FrozenDictionary/FrozenSet` (.NET 8).
> - **Watch out:** `readonly` is **shallow**, and `IReadOnlyList<T>` is a **read-only view**, not an immutable collection. The cost is extra allocations and GC pressure.

---

## 1. What "immutable" means

```csharp
string s = "hello";
string t = s.Replace('h', 'j');   // a NEW string
Console.WriteLine(s);             // "hello": the original didn't change
Console.WriteLine(t);             // "jello"

var today = DateTime.Today;
today.AddDays(1);                 // ❌ result discarded, today is unchanged
var tomorrow = today.AddDays(1);  // ✅ the new value is returned
```

- Every "change" is a **method that returns a new instance**. The old instance stays valid and unchanged.
- Built-in immutable types: `string`, `DateTime`, `DateTimeOffset`, `TimeSpan`, `DateOnly`/`TimeOnly` (.NET 6), `Guid`, `decimal`, `Uri`, `Version`, all the primitive numeric types, delegates.
- Forgetting to use the return value (`today.AddDays(1);`) is the most common "immutability bug" in juniors' code.

---

## 2. Why it matters

| Benefit | Why |
|---|---|
| **Thread safety without locks** | Nobody can write, so there are no data races. Any number of threads can read the same instance. |
| **Safe dictionary keys / hash stability** | `GetHashCode` never changes after the object is inserted, so the key can't get "lost" in its bucket (see [[Dictionary and GetHashCode]]). |
| **No defensive copies** | You can hand the object to anyone, return it from a getter or cache it without cloning. |
| **No aliasing bugs** | Two references to the same object can't surprise each other: nobody "changes it under your feet". |
| **Easier reasoning and testing** | The state is fixed in the constructor, validated once, and the invariants hold forever. No "what state is it in now?" |
| **Value objects (DDD)** | `Money`, `Address`, `DateRange` are defined by their values, compared by value and replaced, not edited. |
| **Caching / sharing** | One instance can be shared safely (string interning, `static readonly` lookups, cached config). |

**The cost**
- Every change **allocates a new object** → more allocations and **more GC pressure**.
- Building something step by step from immutable pieces can be O(n²) (string concatenation in a loop). The fix is a mutable **builder** (`StringBuilder`, `ImmutableList<T>.Builder`) and then one freeze at the end.
- Large immutable structs get copied on every assignment.

```csharp
// Shared state with no lock: replace the whole reference atomically
private ImmutableList<string> _subscribers = ImmutableList<string>.Empty;

public void Subscribe(string name) =>
    ImmutableInterlocked.Update(ref _subscribers, list => list.Add(name)); // CAS retry loop

public void Notify()
{
    foreach (var s in _subscribers) { /* readers see a consistent snapshot */ }
}
```

---

## 3. Language tools for writing immutable types

```csharp
public sealed class Money
{
    private readonly decimal _amount;                 // readonly field: set only in ctor/initializer

    public string Currency { get; }                   // get-only auto-property (C# 6)
    public decimal Amount => _amount;

    public Money(decimal amount, string currency)
    {
        if (amount < 0) throw new ArgumentOutOfRangeException(nameof(amount));
        _amount = amount;
        Currency = currency;
    }

    public Money Add(Money other) =>                  // "modification" = new instance
        other.Currency == Currency
            ? new Money(_amount + other.Amount, Currency)
            : throw new InvalidOperationException("Currency mismatch");
}
```

**`init` accessors (C# 9) and `required` members (C# 11)**
```csharp
public sealed class UserSettings
{
    public required string Theme { get; init; }       // must be set in the initializer (C# 11)
    public int PageSize { get; init; } = 20;          // can only be set during initialization (C# 9)
}

var s = new UserSettings { Theme = "dark" };          // ✅
// s.Theme = "light";                                 // ❌ CS8852: init-only property
// new UserSettings { PageSize = 50 };                // ❌ CS9035: required member Theme not set
```

**Records and `with`** (record class C# 9, `record struct` and `with` on structs / anonymous types C# 10; more in [[Records and record structs]])
```csharp
public record Address(string City, string Street);    // positional → init-only properties

var a = new Address("Kyiv", "Khreshchatyk");
var b = a with { Street = "Sahaidachnoho" };           // a shallow copy with one change
Console.WriteLine(a == b);                             // False: value-based equality
```

**`readonly struct` (C# 7.2) and `readonly` members (C# 8)**
```csharp
public readonly struct Point                           // the compiler requires every field to be readonly
{
    public double X { get; }
    public double Y { get; }
    public Point(double x, double y) => (X, Y) = (x, y);
    public double Length => Math.Sqrt(X * X + Y * Y);
}

public struct Counter                                   // a mutable struct...
{
    private int _value;
    public void Increment() => _value++;
    public readonly int Value => _value;               // ...with a readonly member (C# 8): promises not to mutate
}
```

**`in` parameters and defensive copies** (`in` since C# 7.2)
```csharp
public struct BigMutable { public long A, B, C, D; public long Sum() => A + B + C + D; }
public readonly struct BigReadonly { public readonly long A, B, C, D; public long Sum() => A + B + C + D; }

long F(in BigMutable m) => m.Sum();    // ⚠️ hidden COPY: the compiler can't prove Sum() doesn't mutate
long G(in BigReadonly r) => r.Sum();   // ✅ no copy: readonly struct guarantees nothing mutates
```
- `in` passes the struct by reference, but **read-only**. For a non-readonly struct, every call to a non-`readonly` member makes a **defensive copy**, which eats the benefit of `in`.
- Fix: make the struct `readonly`, or mark the members you call as `readonly` (C# 8).

| Tool | Version | What it guarantees |
|---|---|---|
| `readonly` field | C# 1 | Assigned only in the constructor/initializer |
| get-only auto-property | C# 6 | Set only in the constructor |
| `init` accessor | C# 9 | Set only in the constructor, object initializer or `with` |
| `required` member | C# 11 | Caller **must** set it during initialization |
| `readonly struct` | C# 7.2 | All fields readonly; no defensive copies |
| `readonly` struct members | C# 8 | That member doesn't mutate `this` |
| `record` / `with` | C# 9 (class), C# 10 (struct) | Init-only positional properties, value equality, non-destructive mutation |
| `readonly record struct` | C# 10 | Immutable positional record struct |

---

## 4. Shallow vs deep immutability

```csharp
public sealed class Order
{
    public readonly List<string> Items = new();        // the REFERENCE is readonly...
    public required List<string> Tags { get; init; }   // ...init only protects the property itself
}

var o = new Order { Tags = ["new"] };
// o.Items = new();      // ❌ can't reassign
o.Items.Add("phone");    // ✅ compiles: the list itself is mutable 😱
o.Tags.Clear();          // ✅ compiles too
```

- `readonly`, `init`, records and `readonly struct` are all **shallow**: they freeze the field (the reference), not the object it points to.
- A type is **deeply immutable** only if every field is itself immutable: primitives, `string`, other immutable types, immutable collections.

```csharp
public sealed record Order(string Id, ImmutableArray<string> Items);   // ✅ deep (as long as the elements are immutable)
```

---

## 5. Read-only vs immutable collections

```csharp
var source = new List<int> { 1, 2, 3 };

IReadOnlyList<int> view1 = source;                  // just an interface over the same List
ReadOnlyCollection<int> view2 = source.AsReadOnly(); // a wrapper over the same List

source.Add(4);
Console.WriteLine(view1.Count);   // 4: the view sees the change
Console.WriteLine(view2.Count);   // 4: the wrapper sees it too

((List<int>)view1).Add(5);        // ✅ works: it IS a List underneath 😱
// ((List<int>)(object)view2)     // ❌ InvalidCastException: it's a ReadOnlyCollection
// ((IList<int>)view2).Add(5);    // ❌ NotSupportedException at runtime

ImmutableArray<int> snapshot = source.ToImmutableArray();
source.Add(6);
Console.WriteLine(snapshot.Length); // 5: a real snapshot, nothing can change it
```

- **Read-only** = *you* can't change it through this reference. The owner still can.
- **Immutable** = *nobody* can change it, ever.
- A plain `ToArray()` gives an independent copy, but it's still writable (see [[Array vs List vs ArrayList]]).

---

## 6. `System.Collections.Immutable`

```csharp
using System.Collections.Immutable;

ImmutableArray<int> arr = [1, 2, 3];                 // C# 12 collection expression
ImmutableArray<int> arr2 = arr.Add(4);               // NEW array: copies all n items, O(n)

ImmutableList<int> list = ImmutableList.Create(1, 2, 3);
ImmutableList<int> list2 = list.Add(4);              // O(log n): shares most nodes with `list`

// Bulk building: mutate a builder, then freeze once
var builder = ImmutableArray.CreateBuilder<int>(initialCapacity: 1000);
for (int i = 0; i < 1000; i++) builder.Add(i);
ImmutableArray<int> result = builder.MoveToImmutable(); // no copy (requires Count == Capacity); ToImmutable() copies

var lb = ImmutableList.CreateBuilder<string>();
lb.Add("a"); lb.Add("b");
ImmutableList<string> names = lb.ToImmutable();
```

**How they work inside**
- **`ImmutableArray<T>`** is a **struct wrapping a plain `T[]`**. Reads are as fast as an array (O(1) indexer, no extra allocation for the wrapper, a struct enumerator). Every `Add`/`Remove`/`SetItem` **copies the whole array**. Best for "build once, read many times" small or medium lists.
- **`ImmutableList<T>`** is an **AVL tree** (a balanced binary tree). `Add`, `Insert`, `Remove`, indexer: O(log n). A change creates only O(log n) new nodes and **reuses the rest of the tree (structural sharing)**, so old and new versions live side by side cheaply. Reads are slower than an array and have worse cache locality.
- `ImmutableDictionary<K,V>`, `ImmutableHashSet<T>`, `ImmutableSortedDictionary` and the rest follow the same tree-based idea, with O(log n) operations.

**`FrozenDictionary` / `FrozenSet` (.NET 8, `System.Collections.Frozen`)**
```csharp
using System.Collections.Frozen;

private static readonly FrozenDictionary<string, int> StatusCodes =
    new Dictionary<string, int> { ["ok"] = 200, ["notfound"] = 404 }
        .ToFrozenDictionary();                         // slow to create, very fast to read

private static readonly FrozenSet<string> Reserved =
    new[] { "admin", "root" }.ToFrozenSet(StringComparer.OrdinalIgnoreCase);
```
- Built once and analyzed for the given keys to optimize lookups. Creation is expensive; reads are faster than `Dictionary`.
- **No "modified copy" methods at all.** For data that never changes after startup: lookups, config, routing tables.

| Collection | Kind | Read by index / key | "Change" | Use it for |
|---|---|---|---|---|
| `IReadOnlyList<T>` (over `List<T>`) | interface, view | O(1) | owner mutates in place | API return types, intent only |
| `ReadOnlyCollection<T>` (`AsReadOnly`) | wrapper, view | O(1) | owner mutates in place | encapsulating an internal list |
| `T[]` via `ToArray()` | copy | O(1) | writable copy | cheap snapshot inside your code |
| `ImmutableArray<T>` | struct over `T[]` | O(1) | O(n) copy | read-heavy, rarely changed |
| `ImmutableList<T>` | AVL tree | O(log n) | O(log n), structural sharing | frequently "changed" shared state |
| `FrozenDictionary/FrozenSet` (.NET 8) | optimized table | O(1), fastest | not possible | build once, read many |

---

## 7. `string` — the classic immutable type

```csharp
string a = "hello";
string b = "hello";
Console.WriteLine(ReferenceEquals(a, b));    // True: literals are interned

string c = new string("hello".AsSpan());
Console.WriteLine(ReferenceEquals(a, c));    // False: built at runtime, not interned
Console.WriteLine(ReferenceEquals(a, string.Intern(c))); // True

// ❌ O(n²): every += allocates a new string and copies everything
string s = "";
for (int i = 0; i < 10_000; i++) s += i;

// ✅ StringBuilder is the mutable builder; ToString() freezes the result
var sb = new StringBuilder();
for (int i = 0; i < 10_000; i++) sb.Append(i);
string result = sb.ToString();
```

- Interning (one shared instance per literal value) is only safe **because** strings can't change.
- Immutability also makes strings safe as dictionary keys and safe to pass across threads and security checks (a validated path can't be changed afterwards).
- On hot paths, avoid creating substrings at all: `ReadOnlySpan<char>` / `AsSpan()`.

---

## Pitfalls

> [!warning] Pitfall 1: `readonly` field of a mutable struct → defensive copies and lost mutations
> ```csharp
> public struct Counter { public int Value; public void Increment() => Value++; }
>
> class Service
> {
>     private readonly Counter _counter;
>     public void Hit() => _counter.Increment();   // compiles, but runs on a COPY
>     public int Hits => _counter.Value;           // always 0 😱
> }
> ```
> Every method call on a `readonly` field of a non-readonly struct is made on a hidden copy. The mutation is lost, and for large structs the copy is a hidden performance cost. Make the struct `readonly`, or don't mark the field `readonly` if it's meant to change.

> [!warning] Pitfall 2: `default(ImmutableArray<T>)` is not empty
> ```csharp
> ImmutableArray<int> arr = default;     // e.g. an uninitialized field
> Console.WriteLine(arr.IsDefault);      // True: the inner array is null
> // arr.Length / foreach / arr.Add(1)   // ❌ throw
>
> ImmutableArray<int> ok = ImmutableArray<int>.Empty;   // ✅ or []
> if (arr.IsDefaultOrEmpty) { /* ... */ }
> ```
> It's a struct, so it can never be `null`, but its default value wraps a `null` array.

> [!warning] Pitfall 3: a record is not automatically immutable
> ```csharp
> public record Person { public string Name { get; set; } = ""; }   // mutable record
> public record struct Pos(int X, int Y);                            // positional record struct: get; set; ❗
>
> var p = new Person { Name = "Ann" };
> var set = new HashSet<Person> { p };
> p.Name = "Bob";                        // hash code changed
> Console.WriteLine(set.Contains(p));    // False 😱: the key is "lost"
> ```
> Use `init`, positional `record class`, or `readonly record struct`. And a record with a `List<T>` property compares that list **by reference** in `Equals`, and `with` copies only the reference.

> [!warning] Pitfall 4: exposing a `List<T>` through a getter
> ```csharp
> public class Cart
> {
>     public List<Item> Items { get; } = new();     // ❌ "get-only", yet anyone can Add/Clear
> }
>
> public class BetterCart
> {
>     private readonly List<Item> _items = new();
>     public IReadOnlyList<Item> Items => _items.AsReadOnly();   // ✅ a wrapper, can't be cast back to List
>     public void Add(Item item) { /* validate */ _items.Add(item); }
> }
> ```
> Returning `_items` directly as `IReadOnlyList<Item>` is weaker: the caller can cast it back to `List<Item>`. If callers need a stable snapshot, return an `ImmutableArray<Item>`.

> [!warning] Pitfall 5: primary constructor parameters are not readonly (C# 12)
> ```csharp
> public class Greeter(string name)
> {
>     public void Rename() => name = "changed";   // ✅ compiles: captured parameters are mutable
> }
> ```
> If you need immutability, assign the parameter to a `readonly` field or a get-only property explicitly. (In a positional `record`, by contrast, the generated properties are init-only.)

---

## When to use what

| Situation | Choice |
|---|---|
| A value object (`Money`, `Address`, `DateRange`) | ✅ `sealed record` / `readonly record struct` with validation |
| A small value type passed around a lot | ✅ `readonly struct` |
| A DTO / options class | `init` + `required` properties |
| Returning internal collection data from a class | `IReadOnlyList<T>` via `AsReadOnly()`, or `ImmutableArray<T>` for a snapshot |
| Shared state read by many threads, updated rarely | ✅ `ImmutableList<T>` / `ImmutableDictionary` + `ImmutableInterlocked.Update` |
| A lookup table built at startup | ✅ `FrozenDictionary` / `FrozenSet` (.NET 8) |
| Building a big collection or string | mutable builder (`StringBuilder`, `ImmutableArray.CreateBuilder`) → freeze once |
| A hot loop that updates millions of items | mutable `T[]` / `List<T>` / `Span<T>`: immutability costs too much here |

---

## Likely follow-up questions

- [ ] **Is `readonly` the same as immutable?** No. `readonly` only stops the field from being reassigned. If the field holds a mutable object (a `List<T>`), that object can still change. Immutability has to be deep.
- [ ] **`IReadOnlyList<T>` vs `ImmutableList<T>`?** `IReadOnlyList<T>` is an interface: a view that prevents *you* from changing it, while the owner (or a cast back to `List<T>`) still can. `ImmutableList<T>` can't be changed by anyone; "changes" return a new list.
- [ ] **How can an immutable collection's `Add` be cheap?** Structural sharing: `ImmutableList<T>` is an AVL tree, and `Add` creates only the O(log n) nodes on the path to the change and reuses the rest of the tree.
- [ ] **`ImmutableArray<T>` vs `ImmutableList<T>`?** `ImmutableArray<T>` is a struct over an array: fastest reads, but every change copies everything (O(n)). `ImmutableList<T>` is a tree: O(log n) for reads and changes. Read-heavy → `ImmutableArray`; frequently changed → `ImmutableList`.
- [ ] **`FrozenDictionary` vs `ImmutableDictionary`?** Frozen (.NET 8) is optimized for reads, is expensive to create, and has no "modified copy" operations. Immutable supports cheap "add/remove → new version" but reads are O(log n).
- [ ] **Why should dictionary keys be immutable?** The dictionary puts the key in a bucket by its hash code at insertion time. If the key's state (and so its hash) changes later, lookups go to the wrong bucket and the entry is effectively lost.
- [ ] **What is a defensive copy?** A hidden copy the compiler makes of a struct when it can't prove a member call won't mutate a read-only location (`readonly` field, `in` parameter, `ref readonly`). `readonly struct` and `readonly` members (C# 8) remove it.
- [ ] **Are immutable objects always thread-safe?** Reading them is. But the *reference* to them can still be swapped by several threads, so updating shared state needs an atomic swap (`Interlocked.CompareExchange`, `ImmutableInterlocked.Update`) or a lock. Deep immutability is also required: a mutable child object isn't protected.
- [ ] **Is `ValueTuple` immutable?** No: its elements are public mutable fields. `System.Tuple` is immutable (see [[Tuple vs ValueTuple]]).
- [ ] **What does `with` do on a record?** It calls the compiler-generated copy constructor (a shallow member-by-member copy) and then sets the listed `init` properties. Reference-type members are shared between the original and the copy.

> [!note] .NET analogy in one sentence
> An immutable object is like a published NuGet package version: once `1.2.0` is out nobody can change it, you can only publish `1.2.1`, and that's exactly why everyone can depend on it safely at the same time.
