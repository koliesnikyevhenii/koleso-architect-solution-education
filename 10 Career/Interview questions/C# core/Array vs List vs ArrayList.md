# Array vs List\<T\> vs ArrayList — when to use what?

> [!success] Short answer (30 seconds)
> - **`T[]` (array)** — fixed size, typed, one contiguous block of memory. The fastest and leanest option. Use it when the size is known and won't change, on hot paths, for buffers and interop.
> - **`List<T>`** — resizable, typed, generic. Internally it is an array that grows. **The default choice ~99% of the time.**
> - **`ArrayList`** — resizable but **untyped** (`object`), boxes every value type, no compile-time type safety. A .NET 1.0 leftover from before generics. **Don't use it in new code.**

---

## 1. Array — `T[]`

```csharp
int[] numbers = new int[3];          // { 0, 0, 0 } — size fixed forever
int[] primes  = [2, 3, 5, 7];        // C# 12 collection expression
numbers[0] = 42;
// numbers.Add(1);                   // doesn't exist — the size can't change
Array.Resize(ref numbers, 10);       // allocates a NEW array and copies into it
```

**How it works**
- The array itself is a **reference type** (it lives on the heap), even when it is `int[]`.
- The elements sit **inline, one after another**: `int[1000]` is one object holding 4000 bytes of data. That's good for the CPU cache.
- `Length` is fixed when the array is created.
- The JIT can **remove bounds checks** in a `for (i < arr.Length)` loop.

**Pros:** minimum memory overhead, fastest indexer, works with `Span<T>`, `ArrayPool<T>`, P/Invoke.

**Cons:** you can't add or remove items; resizing means making a new array.

> [!warning] Pitfall: array covariance
> ```csharp
> object[] arr = new string[2];   // compiles (covariance)
> arr[0] = 42;                    // ArrayTypeMismatchException at RUNTIME
> ```
> Arrays of reference types are covariant, so every write to them carries a hidden type check. `List<T>` is not covariant, so this bug can't happen there.

**When to use it**
- The size is known and fixed:
  - **a matrix**: `int[,] board = new int[8, 8];` (a chessboard is always 8×8)
  - **a lookup table**: values you look up by index, e.g. `static readonly int[] DaysInMonth = [31, 28, 31, ...];` → `DaysInMonth[month - 1]`
  - **a snapshot via `ToArray()`**: a copy of a collection at one moment. Later changes to the source list don't affect it.

> [!warning] A snapshot is not immutable
> `ToArray()` gives you an *independent copy*, but anyone can still overwrite its elements (`snapshot[0] = x;` works). For real immutability use `ImmutableArray<T>` / `ImmutableList<T>`, or `FrozenSet<T>` / `FrozenDictionary<K,V>` (.NET 8+). `list.AsReadOnly()` is only a read-only *view*: changes to the original still show through it.
- Hot paths and low-level code: parsers, buffers (`ArrayPool<byte>.Shared.Rent`), `Span<T>`, interop.
- An empty result: `Array.Empty<T>()` (no allocation).

---

## 2. `List<T>` — the default choice

```csharp
var users = new List<User>(capacity: 100); // if you know the size, set capacity up front
users.Add(new User("Ann"));
users.Remove(user);
users.Sort();
var adults = users.Where(u => u.Age >= 18).ToList();
```

**How it works inside (simplified):**
```csharp
public class List<T>
{
    private T[] _items;   // the real storage is an array
    private int _size;    // Count
    private int _version; // used to detect changes during foreach
}
```
- `Count` is how many items are in the list. `Capacity` is the size of the internal array.
- When the array is full, `Add` creates a new array **twice as large** (0 → 4 → 8 → 16 …) and copies the items over. That makes `Add` **O(1) on average** (amortized), but a single `Add` can be O(n).
- For value types there is **no boxing**: `List<int>` stores its `int`s inside an `int[]`.

| Operation | Complexity |
|---|---|
| `list[i]` get/set | O(1) |
| `Add` | O(1) amortized |
| `Insert(0, x)` / `RemoveAt(0)` | O(n): shifts the items |
| `Contains` / `IndexOf` / `Remove(x)` | O(n) |
| `Sort` | O(n log n) |

> [!tip] Things worth mentioning in the interview
> - If you know the item count, pass `new List<T>(capacity)`. That avoids repeated reallocations and copies.
> - If you change the list inside `foreach`, you get `InvalidOperationException: Collection was modified` (that's what `_version` checks).
> - `List<T>.Enumerator` is a **struct**, so `foreach` over a `List<T>` doesn't allocate (unless you go through `IEnumerable<T>`).
> - .NET 5+: `CollectionsMarshal.AsSpan(list)` gives you a `Span<T>` over the internal array with no copying (as long as you don't change the list's size).
> - `List<T>` is **not thread-safe**. For concurrent code use `ConcurrentBag<T>` / `ConcurrentQueue<T>`, a `lock`, or `ImmutableList<T>`.
> - In a public API, return `IReadOnlyList<T>` / `IEnumerable<T>` instead of `List<T>` so callers can't change your internal state.

---

## 3. `ArrayList` — legacy

```csharp
using System.Collections;

var list = new ArrayList();
list.Add(1);          // boxing: int → object (an allocation on the heap)
list.Add("hello");    // compiles fine: any type can go in
int x = (int)list[0]; // unboxing + an explicit cast
int y = (int)list[1]; // InvalidCastException at RUNTIME
```

**Why it's bad**
1. **No type safety.** Errors only show up at runtime, not at compile time.
2. **Boxing / unboxing.** Every `int`, `double` or `struct` becomes a separate object on the heap. That costs memory, puts pressure on the GC and adds casts.
3. **Worse cache locality.** For value types the internal `object[]` holds **references** to scattered objects, not the values themselves.
4. It only appeared because **.NET 1.0 had no generics**. Generics arrived in .NET 2.0 (2005), and `List<T>` replaced `ArrayList`.

In .NET Core / .NET 5+ it still exists (`System.Collections.NonGeneric`) **only for backward compatibility**. The only time you deal with it is when maintaining old code or old APIs that return it.

---

## Comparison table

| | `T[]` | `List<T>` | `ArrayList` |
|---|---|---|---|
| Size | fixed | dynamic | dynamic |
| Typed | ✅ | ✅ | ❌ (`object`) |
| Boxing of value types | no | no | **yes** |
| Type errors caught | compile time* | compile time | runtime |
| Memory overhead | minimal | array + spare capacity | array of references + boxed objects |
| Speed | 🥇 | 🥈 (almost the same) | 🥉 |
| Status | modern | modern, default | legacy |

\* except for writes through a covariant array (see the pitfall above)

---

## Likely follow-up questions

- [ ] **What's the difference between `Capacity` and `Count`?** Capacity is the size of the internal array; Count is how many items are actually in it. `TrimExcess()` shrinks Capacity down to Count.
- [ ] **Why does List double in size instead of growing by +1?** Growing geometrically makes `Add` amortized O(1). With +1 every `Add` would copy the whole array, so n additions would cost O(n²).
- [ ] **What is boxing?** Wrapping a value type in an object on the heap so it can be treated as an `object` or an interface. Unboxing copies the value back out.
- [ ] **Is an array a value type or a reference type?** A reference type, even `int[]`.
- [ ] **`List<T>` vs `LinkedList<T>`?** LinkedList inserts/removes in O(1) when you already have the node, but it has no O(1) indexer, has poor cache locality and allocates per node. In practice `List<T>` is almost always faster.
- [ ] **What should a method return: `T[]`, `List<T>`, `IEnumerable<T>`, `IReadOnlyList<T>`?** If the data is already in memory, `IReadOnlyList<T>`. If it's lazy or streaming, `IEnumerable<T>`. A concrete `List<T>` only if the caller is supposed to modify it.
- [ ] **What are `Span<T>` / `Memory<T>`?** A "window" over an array, part of an array or stack memory, with no copying. Used with arrays and `List<T>` (via `CollectionsMarshal.AsSpan`) on hot paths.

> [!note] .NET analogy in one sentence
> `T[]` is the raw building block, `List<T>` is a convenient wrapper around `T[]` with automatic growth, and `ArrayList` is that same wrapper from before generics existed, around `object[]`.
