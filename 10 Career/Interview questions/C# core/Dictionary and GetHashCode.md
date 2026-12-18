# What is a Dictionary — and how does GetHashCode make it work?

> [!success] Short answer (30 seconds)
> - `Dictionary<TKey, TValue>` is a **hash table**: it stores key → value pairs and finds a value by key in **O(1) on average**.
> - When you add or look up a key, the dictionary calls **`GetHashCode()`** on it, turns that number into a **bucket index**, and goes straight to that bucket instead of scanning everything.
> - Different keys can land in the same bucket (a **collision**), so inside the bucket the dictionary compares keys with **`Equals()`** to find the right one.
> - The contract: **if two objects are equal, their hash codes must be equal**, and a key's hash code **must not change** while it's in the dictionary. Break it and the dictionary "loses" entries.

---

## 1. Basic usage

```csharp
var ages = new Dictionary<string, int>
{
    ["Ann"] = 30,
    ["Bob"] = 25
};

ages.Add("Kate", 41);        // throws ArgumentException if the key already exists
ages["Bob"] = 26;            // indexer set = add or overwrite (upsert)
ages.TryAdd("Ann", 99);      // false, the existing value stays

int a = ages["Ann"];         // KeyNotFoundException if the key is missing

if (ages.TryGetValue("Tom", out int tom))   // ✅ one lookup, no exception
    Console.WriteLine(tom);

ages.Remove("Kate");
```

> [!tip] `TryGetValue` instead of `ContainsKey` + indexer
> ```csharp
> if (dict.ContainsKey(k)) x = dict[k];      // ❌ two hash lookups
> if (dict.TryGetValue(k, out var x)) { }    // ✅ one lookup
> ```

---

## 2. How it works inside (.NET Core / .NET 8)

A dictionary keeps two arrays:

```csharp
private int[]   _buckets;   // bucket → index of the first entry in its chain
private Entry[] _entries;   // the actual data, stored one after another

private struct Entry
{
    public uint   hashCode;  // cached hash of the key
    public int    next;      // index of the next entry in the same bucket (-1 = end)
    public TKey   key;
    public TValue value;
}
```

```
_buckets (size = prime number, e.g. 7)       _entries
 [0] ─┐                                       [0] { hash=…, key="Ann",  value=30, next=-1 }
 [1]  │  (empty)                              [1] { hash=…, key="Bob",  value=26, next=0  }
 [2] ─┼──────────────────────────────────►    [2] { hash=…, key="Kate", value=41, next=-1 }
 [3]  └──► [1] "Bob" ──next──► [0] "Ann"      ...
 ...
```
"Bob" and "Ann" collided in bucket 3, so they are chained through `next`.

### Lookup step by step: `dict["Bob"]`
1. **Hash:** `uint h = comparer.GetHashCode("Bob")`
2. **Bucket:** `int b = h % _buckets.Length`. This is why the size is a **prime number**: it spreads hashes more evenly.
3. **Walk the chain:** follow the bucket to its first entry. For each entry:
   - compare `entry.hashCode == h` first (a cheap int comparison),
   - and only if those match, call `comparer.Equals(entry.key, "Bob")`.
4. Found → return `value`. End of the chain → `KeyNotFoundException` (or `false` from `TryGetValue`).

**Add** does the same search. If the key isn't found, the new entry goes into the next free slot of `_entries` and becomes the head of the bucket's chain.

**Remove** unlinks the entry from its chain and puts the slot on an internal **free list**, so the next `Add` reuses it.

### Resizing
- When `_entries` is full, the dictionary grows to the **next prime ≥ 2 × count** and **rehashes**: every entry is redistributed into new buckets, which is O(n).
- That's why `Add` is **O(1) amortized**, as with `List<T>` (see [[Array vs List vs ArrayList]]).
- If you know the size, use `new Dictionary<K, V>(capacity)`.

| Operation | Average | Worst case (all keys in one bucket) |
|---|---|---|
| `Add` / `TryAdd` | O(1) | O(n) |
| `this[key]` / `TryGetValue` / `ContainsKey` | O(1) | O(n) |
| `Remove` | O(1) | O(n) |
| `ContainsValue` | O(n) | O(n): it doesn't use the hash |

---

## 3. GetHashCode and Equals: the contract

| Rule | Why |
|---|---|
| `a.Equals(b)` → `a.GetHashCode() == b.GetHashCode()` | Otherwise equal keys land in different buckets, and the dictionary never finds the key. |
| Equal hash codes **don't** mean the objects are equal | Collisions are normal; `Equals` decides. |
| The hash must not change while the object is a key | Otherwise the key "moves" to another bucket and the dictionary looks in the wrong place. |
| `GetHashCode` should be fast and spread values well | Bad distribution means long chains, and then O(1) becomes O(n). |

### What you get by default
- **Classes (`object`)**: `Equals` compares **references** and `GetHashCode` is based on object identity. Two different `new User("Ann")` objects are different keys.
- **Structs (`ValueType`)**: equality is field by field, but the default implementation may use **reflection**, which is slow, and its hash can be poor. For struct keys, implement `IEquatable<T>` or use a `record struct`.
- **`string`**: compares content. In .NET Core the hash is **randomized per process**, so the same string gets a different hash on every run. **Never save hash codes** to a database or file.
- **`record` / `record struct`**: the compiler generates `Equals` and `GetHashCode` over all the properties. ✅ The easiest way to get a correct key.

### Implementing it correctly

```csharp
public sealed class Point : IEquatable<Point>
{
    public int X { get; }
    public int Y { get; }
    public Point(int x, int y) => (X, Y) = (x, y);

    public bool Equals(Point? other) =>
        other is not null && X == other.X && Y == other.Y;

    public override bool Equals(object? obj) => Equals(obj as Point);

    public override int GetHashCode() => HashCode.Combine(X, Y); // ✅ built-in mixer
}

// Or simply:
public record Point(int X, int Y);
```

> [!warning] Pitfall 1: overriding `Equals` but not `GetHashCode`
> ```csharp
> class User { public string Email = "";
>     public override bool Equals(object? o) => o is User u && u.Email == Email; }
>     // GetHashCode NOT overridden → it's based on the reference
>
> var dict = new Dictionary<User, int> { [new User { Email = "a@x" }] = 1 };
> dict.ContainsKey(new User { Email = "a@x" });   // false 😱 different hash → different bucket
> ```
> The compiler warns about this (CS0659). Always override both together.

> [!warning] Pitfall 2: a mutable key
> ```csharp
> var key = new MutablePoint { X = 1 };
> var dict = new Dictionary<MutablePoint, string> { [key] = "A" };
>
> key.X = 2;                       // the hash changed, but the entry is still in the old bucket
> dict.ContainsKey(key);           // false: it looks in the new bucket
> dict.Count;                      // 1: the entry is still there, "lost" forever
> ```
> Keys should be **immutable**: `string`, `int`, `Guid`, `record`, readonly struct.

> [!warning] Pitfall 3: a bad hash
> ```csharp
> public override int GetHashCode() => 1;   // valid by the contract, but…
> ```
> All the keys end up in one bucket, so the dictionary becomes a linked list and every operation is O(n).

### Custom comparison: `IEqualityComparer<T>`
You don't have to change the key type itself. Pass a comparer to the dictionary:
```csharp
var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
headers["Content-Type"] = "json";
headers["content-type"];   // ✅ found
```
The dictionary always uses **the comparer's** `GetHashCode` / `Equals` (by default `EqualityComparer<TKey>.Default`).

---

## 4. Related collections

| Type | When to use it |
|---|---|
| `Dictionary<K,V>` | The default. Fast lookups; **order is not guaranteed**. |
| `HashSet<T>` | The same hash table but keys only, for "is X in the set?" |
| `ConcurrentDictionary<K,V>` | Several threads read and write. `Dictionary` is **not thread-safe** for writes. |
| `FrozenDictionary<K,V>` (.NET 8+) | Built once, then only read: config, lookup tables. Lookups are even faster. |
| `ImmutableDictionary<K,V>` | Immutable; every change returns a new instance. |
| `SortedDictionary<K,V>` | Keys sorted; a red-black tree, O(log n), uses `IComparer` instead of a hash. |
| `Hashtable` | ❌ Legacy, non-generic, boxing: the "ArrayList of dictionaries". |

> [!tip] .NET 6+: avoiding the double lookup on "get or add"
> ```csharp
> ref int count = ref CollectionsMarshal.GetValueRefOrAddDefault(counts, word, out _);
> count++;   // one hash lookup instead of TryGetValue + set
> ```

---

## Likely follow-up questions

- [ ] **What happens if two keys have the same hash code?** A collision. Both go into the same bucket's chain, and `Equals` tells them apart. The dictionary still works, only slower.
- [ ] **Why compare `hashCode` before calling `Equals`?** Comparing ints is almost free, and `Equals` can be expensive (e.g. a long string), so most mismatches are rejected before `Equals` runs.
- [ ] **Why is the bucket count a prime number?** `hash % prime` spreads the values more evenly, especially when hashes follow a pattern (multiples of 2, 4, …).
- [ ] **Can two unequal objects have the same hash code?** Yes, that's a normal collision. The reverse isn't allowed: equal objects must have equal hashes.
- [ ] **Why can't you store `string.GetHashCode()` in a database?** In .NET Core it's randomized per process (to protect against hash-flooding attacks). Use a stable hash (`SHA256`, `XxHash64`) for anything you persist.
- [ ] **Is iteration order guaranteed?** No. In practice it often matches insertion order until you call `Remove`, but don't rely on it. If you need order, sort it or use `SortedDictionary`.
- [ ] **Is a `Dictionary` thread-safe?** Several threads can read at once if nobody writes. With any writes, use `ConcurrentDictionary` or a `lock`.
- [ ] **`Dictionary` vs `Hashtable`?** The same idea, but `Hashtable` is non-generic (`object`), boxes value types and has no type safety. It's legacy, just like `ArrayList`.

> [!note] .NET analogy in one sentence
> A Dictionary is a phone book with tabbed sections: `GetHashCode` tells you which section to open (the bucket), and `Equals` finds the exact name inside it.
