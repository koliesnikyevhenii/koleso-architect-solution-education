# What are indexers?

> [!success] Short answer (30 seconds)
> - An **indexer** lets an object be accessed **like an array**: `obj[key]`. It's declared as `public T this[int index] { get; set; }`, a property **with parameters** and no name.
> - The parameters can be **any type and any number**: `dict["key"]`, `matrix[row, col]`. Indexers can be **overloaded** by parameter list, be get-only, virtual/abstract, and declared in interfaces (`IList<T>`, `IReadOnlyList<T>`).
> - Under the hood the compiler generates a property named **`Item`** with `get_Item` / `set_Item` methods (rename it with `[IndexerName]`, e.g. string's `Chars`).
> - Modern extras: C# 8 **`^1` / `1..3`** (Index and Range), and **ref-returning** indexers (`ref T this[int i]`, as in `Span<T>`) that let you modify elements in place.

---

## 1. Basic syntax

```csharp
public class Playlist
{
    private readonly List<string> _songs = new();

    public string this[int index]                 // the indexer: "this" + parameter list
    {
        get => _songs[index];
        set => _songs[index] = value ?? throw new ArgumentNullException(nameof(value));
    }

    public int Count => _songs.Count;
    public void Add(string song) => _songs.Add(song);
}

var p = new Playlist();
p.Add("Intro");
Console.WriteLine(p[0]);   // "Intro" → calls get
p[0] = "Overture";         // calls set, value = "Overture"
```

- Declared with the keyword **`this`** instead of a name. You can't call it by name in C#: only `obj[...]`.
- `get` / `set` work exactly as in a property; `value` is the new value in `set`.
- An indexer is an **instance** member: `static` indexers are not supported (CS0106).

---

## 2. Any parameter types, several parameters, overloading

```csharp
public class Matrix
{
    private readonly double[,] _data;
    public Matrix(int rows, int cols) => _data = new double[rows, cols];

    public int Rows => _data.GetLength(0);
    public int Cols => _data.GetLength(1);

    // several parameters
    public double this[int row, int col]
    {
        get => _data[row, col];
        set => _data[row, col] = value;
    }

    // overload by parameter list: a whole row
    public double[] this[int row] =>
        Enumerable.Range(0, Cols).Select(c => _data[row, c]).ToArray();
}

var m = new Matrix(2, 2);
m[0, 1] = 5;
double[] firstRow = m[0];
```

```csharp
public class Settings
{
    private readonly Dictionary<string, string> _values = new(StringComparer.OrdinalIgnoreCase);

    public string? this[string key]               // string key, like Dictionary
    {
        get => _values.TryGetValue(key, out var v) ? v : null;
        set => _values[key] = value ?? "";
    }
}
```

- Overloads differ by **parameter list** (count/types), never by return type only, the same rule as methods.
- `params` parameters are allowed: `this[params int[] path]`.
- `ref` / `out` parameters are **not** allowed in an indexer declaration (CS0631).

---

## 3. Get-only, expression-bodied, init

```csharp
public class Week
{
    private static readonly string[] Days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]; // C# 12 collection expression

    // get-only, expression-bodied (C# 6)
    public string this[int i] => Days[i];
}

public class Row
{
    private readonly int[] _cells = new int[3];

    // expression-bodied accessors (C# 7.0) + init accessor (C# 9)
    public int this[int i]
    {
        get => _cells[i];
        init => _cells[i] = value;
    }
}

var row = new Row { [0] = 10, [2] = 30 };   // index initializer (C# 6) calls init
// row[0] = 1;                              // ❌ CS8852: init-only, only in an object initializer
```

**Index initializers vs collection initializers (C# 6)**
```csharp
var a = new Dictionary<string, int> { ["x"] = 1, ["x"] = 2 };   // indexer set → upsert, x = 2
var b = new Dictionary<string, int> { { "x", 1 }, { "x", 2 } }; // Add → ArgumentException at runtime
```

---

## 4. How it works inside: `Item`, `get_Item`, `[IndexerName]`, `[DefaultMember]`

```csharp
// What you write
public string this[int index] { get => ...; set => ...; }

// What the compiler emits (conceptually)
[DefaultMember("Item")]
public class Playlist
{
    public string Item[int index]   // an indexed property named "Item" in metadata
    {
        get;   // → string get_Item(int index)
        set;   // → void set_Item(int index, string value)
    }
}
```

- An indexer is a **property with parameters**. In IL it's a property named **`Item`** with accessor methods `get_Item` / `set_Item`. `p[0]` compiles to `p.get_Item(0)`.
- The compiler puts **`[DefaultMember("Item")]`** on the type. This is how other languages (VB.NET "default property") and reflection find the indexer. You can't apply `[DefaultMember]` yourself to a type that has an indexer (CS0646).
- Because the name is `Item`, you **can't also declare a property called `Item`** in the same class (name conflict).
- Rename it with **`[IndexerName]`** (`System.Runtime.CompilerServices`). This only affects metadata/other languages; in C# you still write `obj[i]`:

```csharp
public sealed class String
{
    [IndexerName("Chars")]
    public char this[int index] { get { ... } }   // in IL: get_Chars(int)
}

typeof(string).GetProperty("Chars");               // reflection sees "Chars"
typeof(List<int>).GetProperty("Item");             // and "Item" for List<T>
```

- All overloads of an indexer in one type must use the **same** `IndexerName`.

---

## 5. Virtual, abstract, interfaces

```csharp
public interface IReadOnlyGrid<T>
{
    int Count { get; }
    T this[int index] { get; }                      // indexer in an interface
}

public abstract class Shape
{
    public abstract double this[string dimension] { get; }   // abstract indexer
}

public class Rect : Shape
{
    public double W, H;
    public override double this[string dimension] => dimension switch
    {
        "width"  => W,
        "height" => H,
        _ => throw new ArgumentOutOfRangeException(nameof(dimension))
    };
}
```

- BCL examples: `IList<T>` has `T this[int index] { get; set; }`, `IReadOnlyList<T>` has `T this[int index] { get; }`, `IDictionary<TKey, TValue>` has `TValue this[TKey key] { get; set; }`.
- An indexer can be `virtual`, `abstract`, `override`, `sealed`, and implemented explicitly (`T IList<T>.this[int index]`).

---

## 6. C# 8 Index and Range: `^1`, `1..3`

```csharp
int[] arr = [10, 20, 30, 40, 50];

int last  = arr[^1];       // 50: ^1 = "1 from the end" = arr[arr.Length - 1]
int[] mid = arr[1..3];     // [20, 30]: start inclusive, end EXCLUSIVE
int[] tail = arr[2..];     // [30, 40, 50]
// arr[^0]                 // ❌ IndexOutOfRangeException: ^0 = Length, past the end

Index i = ^2;              // System.Index
Range r = 1..^1;           // System.Range
```

**Implicit Index/Range support (no extra code needed)**

The compiler gives `^` and `..` to a type automatically if it follows a pattern:

| Feature | The type needs | `obj[^1]` / `obj[a..b]` becomes |
|---|---|---|
| `^` (Index) | a `Count` **or** `Length` property + an `int` indexer | `obj[obj.Count - 1]` |
| `..` (Range) | `Count`/`Length` + a `Slice(int start, int length)` method | `obj.Slice(a, b - a)` |

```csharp
public class Ring
{
    private readonly int[] _items = [1, 2, 3, 4];
    public int Count => _items.Length;                       // countable
    public int this[int i] => _items[i];                     // int indexer → ^ works
    public Ring Slice(int start, int length) => /* ... */ this;  // → .. works
}

var ring = new Ring();
int x = ring[^1];        // ✅ no Index-taking indexer was written
```

- Note: `Slice` takes **(start, length)**, not (start, end).
- `List<T>` gets `^` from `Count` + `this[int]`. Ranges on `List<T>` work in **.NET 8+**, where `List<T>.Slice(int, int)` was added (it returns a **copy**).
- `string` and arrays are special-cased: `str[1..3]` calls `Substring`, `arr[1..3]` creates a **new array** (copy). `Span<T>` slicing creates a view, no copy.
- You can also write an explicit `this[Index i]` / `this[Range r]`; then the pattern isn't used.

---

## 7. Ref-returning indexers (C# 7.0): modify in place

```csharp
public struct Point { public int X, Y; }

public class PointBuffer
{
    private readonly Point[] _points = new Point[10];

    public ref Point this[int i] => ref _points[i];   // returns a REFERENCE to the element
}

var buf = new PointBuffer();
buf[0].X = 10;              // ✅ modifies the element inside the array, no copy
ref Point p = ref buf[0];
p.Y = 20;                   // ✅ same element

int.TryParse("5", out buf[0].X);   // ✅ a ref-returning indexer is a variable
```

- This is how **`Span<T>`** works: `public ref T this[int index]`. `ReadOnlySpan<T>` uses `ref readonly T this[int index]`.
- A ref-returning indexer has **only `get`**: writing through the reference replaces the setter.
- Compare with `List<T>`: its indexer returns `T` **by value**, so for a struct you get a **copy** and `list[0].X = 10` is CS1612. Details in [[Tuple vs ValueTuple]] (pitfall 2) and [[Array vs List vs ArrayList]].
- .NET 5+ has `CollectionsMarshal.AsSpan(list)` to get a `Span<T>` over a list's internal array (don't add or remove items while you hold it).

---

## 8. Real-world indexers

```csharp
var list = new List<int> { 1, 2, 3 };
list[0] = 42;                                   // List<T>: ArgumentOutOfRangeException if out of range

var dict = new Dictionary<string, int>();
dict["a"] = 1;                                  // setter = add or overwrite
int v = dict["a"];                              // getter throws KeyNotFoundException if missing

char c = "hello"[1];                            // string: get-only, 'e' ([IndexerName("Chars")])

string? conn = configuration["ConnectionStrings:Default"];  // IConfiguration: ":" = section path, null if missing
string? port = configuration["Kestrel:Endpoints:Http:Url"];

httpContext.Items["CorrelationId"] = Guid.NewGuid();        // HttpContext.Items: IDictionary<object, object?>, per-request bag

matrix[1, 2] = 3.14;                                        // custom multi-dimensional indexer
```

- Dictionary internals (hashing, why the key needs good `GetHashCode`): [[Dictionary and GetHashCode]].

---

## Comparison table: indexer vs property vs method

| | Indexer | Property | Method |
|---|---|---|---|
| Declaration | `T this[int i] { get; set; }` | `T Name { get; set; }` | `T Get(int i)` |
| Call syntax | `obj[i]` | `obj.Name` | `obj.Get(i)` |
| Name | none in C# (`Item` in IL) | yes | yes |
| Parameters | 1 or more, any type | none | any |
| `ref` / `out` parameters | ❌ | n/a | ✅ |
| Overloading | by parameter list | ❌ | ✅ by parameter list |
| `static` | ❌ | ✅ | ✅ |
| Generic type parameters on the member | ❌ (only the class's) | ❌ | ✅ `Get<T>()` |
| In interfaces / virtual / abstract | ✅ | ✅ | ✅ |
| Can be passed as `ref`/`out` argument | ❌ (unless ref-returning) | ❌ (unless ref-returning) | n/a |
| `init` accessor | ✅ (C# 9) | ✅ (C# 9) | n/a |
| IL | `get_Item` / `set_Item` | `get_Name` / `set_Name` | `Get` |
| Expected cost | cheap, like array access | cheap, like field access | can be anything |

---

## Pitfalls

> [!warning] Pitfall 1: `List<T>` indexer returns a copy for structs
> ```csharp
> var list = new List<Point> { new() };
> list[0].X = 10;                 // ❌ CS1612: you'd be changing a temporary copy
>
> var tmp = list[0]; tmp.X = 10; list[0] = tmp;   // ✅ read, change, write back
> CollectionsMarshal.AsSpan(list)[0].X = 10;      // ✅ .NET 5+, in place via Span<T>
>
> var arr = new Point[1];
> arr[0].X = 10;                  // ✅ an array element is a variable, not an indexer call
> ```
> See [[Tuple vs ValueTuple]] and [[Array vs List vs ArrayList]].

> [!warning] Pitfall 2: Dictionary getter throws, setter upserts
> ```csharp
> var prices = new Dictionary<string, decimal>();
> prices["apple"] = 1.0m;
> prices["apple"] = 2.0m;          // no error: silently OVERWRITES
> var x = prices["pear"];          // 💥 KeyNotFoundException
>
> prices.TryGetValue("pear", out var p);          // ✅ safe read
> prices.GetValueOrDefault("pear");               // ✅ default if missing
> prices.Add("apple", 3.0m);                      // ✅ when a duplicate is a bug: throws ArgumentException
> prices.TryAdd("apple", 3.0m);                   // ✅ add only if missing
> ```

> [!warning] Pitfall 3: heavy work hidden behind an indexer
> `obj[i]` looks like O(1) array access, so callers will put it in loops:
> ```csharp
> for (int i = 0; i < repo.Count; i++)
>     Console.WriteLine(repo[i]);   // 😱 if the indexer runs a DB query, that's N queries
> ```
> An indexer must be **cheap and side-effect free** in `get`. For I/O, network or expensive computation use a method with an honest name: `GetByIdAsync(id)`. (Indexers can't be `async` anyway.)

> [!warning] Pitfall 4: bounds checking and validation are your job
> ```csharp
> public T this[int index]
> {
>     get
>     {
>         ArgumentOutOfRangeException.ThrowIfNegative(index);              // .NET 8+
>         ArgumentOutOfRangeException.ThrowIfGreaterThanOrEqual(index, _count);
>         return _items[index];
>     }
> }
> ```
> If you wrap a bigger internal array (like `List<T>` does), relying on the array's own check is **not** enough: `_items[_count]` is inside the array but outside your logical data, so you'd return garbage instead of throwing. Be consistent with the BCL: `ArgumentOutOfRangeException` for a bad index, `KeyNotFoundException` for a missing key.

> [!warning] Pitfall 5: an indexer is not a variable
> ```csharp
> int.TryParse("5", out list[0]);   // ❌ CS0206: a property or indexer can't be passed as out/ref
> int.TryParse("5", out arr[0]);    // ✅ array element
> list[0] += 1;                     // ✅ compiles to get_Item + set_Item (two calls, not atomic)
> ```

---

## Likely follow-up questions

- [ ] **What does the compiler generate for an indexer?** A property named `Item` with `get_Item(params)` / `set_Item(params, value)`, plus `[DefaultMember("Item")]` on the type. `[IndexerName("X")]` changes the name (string uses `Chars`).
- [ ] **Can an indexer be static?** No, C# doesn't support static indexers. Use a static method or a static property that returns a collection.
- [ ] **Can you overload indexers?** Yes, by parameter list (count/types), like methods. Not by return type.
- [ ] **Indexer vs property?** An indexer is a property with parameters and no name, accessed via `obj[...]`. A property has a name and no parameters.
- [ ] **When an indexer and when a method?** Indexer when the object is logically a collection/lookup and access is cheap. Method when access is expensive, async, has side effects, or needs `ref`/`out`/generic parameters.
- [ ] **How do you support `obj[^1]` in your own type?** Add a `Count` or `Length` property and an `int` indexer; the compiler does the rest (C# 8). For `obj[1..3]` also add `Slice(int start, int length)`.
- [ ] **Why does `list[0].X = 1` fail for a struct but `arr[0].X = 1` work?** `List<T>`'s indexer returns a copy (by value); an array element access is a direct variable. A `ref T this[int]` indexer (like `Span<T>`) fixes it.
- [ ] **Does `dict[key] = value` throw on duplicates?** No, the setter adds or overwrites. `Add` throws on duplicates. The getter throws `KeyNotFoundException` on a missing key.
- [ ] **Can interfaces declare indexers?** Yes: `IList<T>`, `IReadOnlyList<T>`, `IDictionary<TKey, TValue>` all do. They can also be virtual/abstract and implemented explicitly.
- [ ] **What's `obj?[i]`?** The null-conditional indexer (C# 6): returns `null` if `obj` is `null` instead of throwing `NullReferenceException`.

> [!note] .NET analogy in one sentence
> An indexer is just a property called `Item` that takes arguments, so `obj[i]` is compiler sugar for `obj.get_Item(i)` that lets your class look and feel like an array or dictionary.
