# What are records (and record structs)?

> [!success] Short answer (30 seconds)
> - A **`record`** (C# 9) is a **class with value equality**: two records are equal when their type and all their fields are equal, not when they're the same reference. `record class` (C# 10) is the same thing written explicitly.
> - A **`record struct`** / **`readonly record struct`** (C# 10) is the value-type version: a struct with compiler-generated `==`, `Equals`, `GetHashCode` and `ToString`.
> - From a **positional** declaration `record Person(string Name, int Age);` the compiler generates the constructor, the properties, `Deconstruct`, equality members, `ToString`, and support for **`with`** expressions (non-destructive mutation, a **shallow** copy).
> - Use them for **data**: DTOs, value objects, messages/events, composite keys. Don't use them for **entities with identity** (EF Core entities).

---

## 1. The four flavours

```csharp
public record Person(string Name, int Age);                  // C# 9:  reference type, init-only properties
public record class Person2(string Name, int Age);           // C# 10: same as above, written explicitly
public record struct Point(int X, int Y);                    // C# 10: value type, MUTABLE properties (get; set;)
public readonly record struct Money(decimal Amount, string Currency); // C# 10: value type, init-only properties

var a = new Person("Ann", 30);
var b = new Person("Ann", 30);
Console.WriteLine(a == b);                 // True: value equality
Console.WriteLine(ReferenceEquals(a, b));  // False: two different objects
Console.WriteLine(a);                      // Person { Name = Ann, Age = 30 }

var p = new Point(1, 2);
p.X = 10;                                  // ✅ positional record struct properties are mutable
var m = new Money(5m, "EUR");
// m.Amount = 6m;                          // ❌ compile error: init-only
```

Records don't have to be positional. A **nominal** record is written with ordinary properties:

```csharp
public record Customer
{
    public required string Email { get; init; }   // `required`: C# 11
    public string? Phone { get; init; }
}

var c = new Customer { Email = "a@b.c" };
```

---

## 2. What the compiler generates (how it works inside)

For `public record Person(string Name, int Age);` the compiler emits roughly this:

```csharp
public class Person : IEquatable<Person>
{
    public Person(string Name, int Age) { this.Name = Name; this.Age = Age; }  // primary constructor

    public string Name { get; init; }       // init-only for record class / readonly record struct
    public int Age { get; init; }           // { get; set; } for a plain positional record struct

    public void Deconstruct(out string Name, out int Age) { Name = this.Name; Age = this.Age; }

    protected virtual Type EqualityContract => typeof(Person);

    public virtual bool Equals(Person? other) =>
        (object)this == other ||
        (other is not null &&
         EqualityContract == other.EqualityContract &&
         EqualityComparer<string>.Default.Equals(Name, other.Name) &&
         EqualityComparer<int>.Default.Equals(Age, other.Age));

    public override bool Equals(object? obj) => Equals(obj as Person);
    public override int GetHashCode() => /* combines EqualityContract + every field */ 0;
    public static bool operator ==(Person? l, Person? r) => (object?)l == r || (l?.Equals(r) ?? false);
    public static bool operator !=(Person? l, Person? r) => !(l == r);

    public override string ToString() { /* "Person { " + PrintMembers(sb) + " }" */ return ""; }
    protected virtual bool PrintMembers(StringBuilder builder) { /* "Name = Ann, Age = 30" */ return true; }

    protected Person(Person original) { /* copies every field */ }   // copy constructor
    public virtual Person <Clone>$() => new Person(this);           // unspeakable name, used by `with`
}
```

- **Equality compares all instance fields** (positional or not, including private ones), each through `EqualityComparer<T>.Default`.
- **`EqualityContract`** is the runtime type. It's part of `Equals` and `GetHashCode`, so objects of different record types are never equal.
- **`with`** on a record class calls `<Clone>$` (→ the copy constructor), then runs the `init` setters from the `{ ... }` block. You can write your own copy constructor to customize cloning.
- **`record struct` differences:** there's no `EqualityContract` and no `<Clone>$` (structs have no inheritance, and copying a struct is already a copy), `PrintMembers` is `private`, and the generated `Equals` avoids the slow reflection-based `ValueType.Equals`.
- You can **replace** any generated member by writing it yourself, e.g. your own `ToString` or a property with validation:

```csharp
public record Person(string Name, int Age)
{
    public string Name { get; init; } = !string.IsNullOrWhiteSpace(Name)
        ? Name : throw new ArgumentException("Name is required");
}
```

---

## 3. `with` expressions: non-destructive mutation

```csharp
var ann = new Person("Ann", 30);
var older = ann with { Age = 31 };    // new object; `ann` is unchanged
var copy = ann with { };              // a copy that's equal but not the same reference

var pt = new Point(1, 2) with { Y = 5 };        // ✅ structs, C# 10
var anon = new { Id = 1, Name = "x" };
var anon2 = anon with { Name = "y" };           // ✅ anonymous types, C# 10
```

The copy is **shallow**: fields are copied as-is, so reference-type members point at the same object (see Pitfall 1).

---

## 4. Inheritance

```csharp
public abstract record Shape(string Color);
public record Circle(string Color, double Radius) : Shape(Color);
public sealed record Square(string Color, double Side) : Shape(Color)
{
    public sealed override string ToString() => $"Square {Side}";   // `sealed` ToString: C# 10
}

// public record Bad : SomeClass { }   // ❌ a record can inherit only from a record (or implicitly object)
// public class AlsoBad : Circle { }   // ❌ a class can't inherit from a record
```

- A record can inherit **only from another record**; a class can't inherit from a record. Both can implement interfaces.
- `record struct`s can't inherit at all (they're structs), but they can implement interfaces.
- `sealed override ToString()` (C# 10) stops derived records from regenerating `ToString`.
- `Equals` is virtual and checks `EqualityContract`, so equality stays correct through a base-type reference.

---

## 5. Serialization: System.Text.Json

```csharp
public record UserDto(int Id, string Name);

var json = JsonSerializer.Serialize(new UserDto(1, "Ann"));   // {"Id":1,"Name":"Ann"}
var dto  = JsonSerializer.Deserialize<UserDto>(json);         // ✅ via the parameterized constructor

// attributes on positional parameters need the `property:` target
public record UserDto2([property: JsonPropertyName("user_id")] int Id, string Name);
```

System.Text.Json (.NET 5+) deserializes positional records through their single public parameterized constructor, matching JSON properties to constructor parameters by name. ASP.NET Core model binding works with them too.

---

## Comparison table

| | `class` | `record` / `record class` | `record struct` | `readonly record struct` |
|---|---|---|---|---|
| Appeared in | C# 1 | C# 9 (`record class` spelling: C# 10) | C# 10 | C# 10 |
| Kind | reference type | reference type | value type | value type |
| `Equals` / `GetHashCode` | reference (unless you override) | value, generated | value, generated (fast, no reflection) | value, generated |
| `==` / `!=` | reference | value, generated | value, generated | value, generated |
| Positional properties | — (C# 12 primary ctor params are **not** properties) | `{ get; init; }` | `{ get; set; }` mutable | `{ get; init; }` |
| `Deconstruct` (positional) | ❌ | ✅ | ✅ | ✅ |
| `ToString` | type name | `Person { Name = Ann, Age = 30 }` | same format | same format |
| `with` | ❌ | ✅ (`<Clone>$`) | ✅ (struct copy) | ✅ |
| `EqualityContract` | ❌ | ✅ | ❌ | ❌ |
| Inheritance | classes | records only | ❌ | ❌ |
| Can be `null` | yes | yes | no (only `T?`) | no (only `T?`) |
| Typical use | entities, services | DTOs, events, value objects | small mutable data, hot paths | small immutable values, keys |

---

## Pitfalls

> [!warning] Pitfall 1: `with` is a shallow copy
> ```csharp
> public record Order(int Id, List<string> Items);
>
> var o1 = new Order(1, new List<string> { "apple" });
> var o2 = o1 with { Id = 2 };
> o2.Items.Add("pear");
> Console.WriteLine(o1.Items.Count);   // 2 😱 both orders share the same List
> ```
> Use immutable collections (`ImmutableArray<T>`, `IReadOnlyList<T>` with a fresh copy), or copy the list yourself: `o1 with { Items = [..o1.Items] }` (collection expressions: C# 12).

> [!warning] Pitfall 2: collections compare by reference
> ```csharp
> var a = new Order(1, ["apple"]);
> var b = new Order(1, ["apple"]);
> Console.WriteLine(a == b);   // False 😱 List<T> uses reference equality
> Console.WriteLine(a);        // Order { Id = 1, Items = System.Collections.Generic.List`1[System.String] }
> ```
> Value equality is only as deep as each field's own `Equals`. For collections, override `Equals(Order? other)` and `GetHashCode` (use `SequenceEqual`), or wrap the collection in a type with value equality.

> [!warning] Pitfall 3: a derived record is never equal to a base record
> ```csharp
> public record Person(string Name);
> public record Student(string Name, int Grade) : Person(Name);
>
> Person p = new Person("Ann");
> Person s = new Student("Ann", 5);
> Console.WriteLine(p == s);   // False: different EqualityContract
> Console.WriteLine(p.Equals(s) || s.Equals(p));   // False, and symmetric
> ```
> That's by design: it keeps `Equals` symmetric. Don't expect "same data in the base part" to mean equal.

> [!warning] Pitfall 4: immutability is shallow; `init` isn't deep immutability
> `init` only stops you from **reassigning** the property after construction. The object it points to can still change (`order.Items.Add(...)`). Also, a plain positional `record struct` is **mutable**; write `readonly record struct` when you want immutability. And a nominal record can declare `{ get; set; }` properties, so "record" doesn't automatically mean "immutable".

> [!warning] Pitfall 5: mutable records as dictionary keys
> ```csharp
> var key = new Point(1, 2);              // record struct: mutable
> var set = new HashSet<Point> { key };
> // fine for a struct (the set holds a copy), but with a record class that has { get; set; }:
> // change a property after adding it → GetHashCode changes → the item is "lost" in the set
> ```
> Keys must not change while they're in a `Dictionary`/`HashSet`. See [[Dictionary and GetHashCode]].

> [!warning] Pitfall 6: records as EF Core entities
> An entity has **identity** (its key), is **mutable**, and is tracked by the change tracker by reference. Value equality fights that: two different rows with the same data look equal, `with` creates a **new untracked** instance instead of changing the tracked one, and a hash that changes with the data breaks hash-based collections of entities. Use classes for entities; records fit DTOs, query projections and value objects.

---

## When to use what

| Situation | Choice |
|---|---|
| API request/response DTO, anything serialized | ✅ `record` (positional or nominal with `required`) |
| Value object in DDD (`Money`, `Address`, `DateRange`) | ✅ `record` or `readonly record struct` with validation in the constructor |
| Message / event / command (MediatR, MassTransit, domain events) | ✅ `record`: immutable, with a readable `ToString` for logs |
| Composite key in a `Dictionary` / `HashSet` | ✅ `readonly record struct` (or `ValueTuple` for internal code), see [[Dictionary and GetHashCode]] |
| A private method returns 2–3 values | `ValueTuple` is enough, see [[Tuple vs ValueTuple]] |
| EF Core entity, service, anything with identity or behaviour | ❌ a regular `class` |
| Small, frequently copied data on a hot path | `readonly record struct` (keep it small, structs are copied) |

---

## Likely follow-up questions

- [ ] **`record` vs `record class`: any difference?** None. `record class` (C# 10) is the explicit spelling, added so it reads symmetrically with `record struct`.
- [ ] **Why is a positional `record struct` mutable but a `record class` isn't?** To match how tuples and ordinary structs behave. A struct is copied by value, so mutating it is less dangerous. Write `readonly record struct` for init-only properties.
- [ ] **What is `EqualityContract`?** A `protected virtual Type` property that returns the record's runtime type. `Equals` and `GetHashCode` include it, so records of different types are never equal. Record structs don't have it.
- [ ] **How does `with` work?** For a record class: it calls the compiler-generated `<Clone>$` method (which calls the copy constructor), then applies the `init` setters. For a struct: it copies the value and applies the setters. Either way the copy is shallow.
- [ ] **Can a record inherit from a class, or a class from a record?** No in both directions. A record can inherit only from another record; any type can implement interfaces.
- [ ] **Records vs tuples?** Both have structural equality. A record is a **named type**: names survive at runtime and in JSON, and it can have methods, validation and documentation. Tuples are for local, internal grouping. See [[Tuple vs ValueTuple]].
- [ ] **Records vs C# 12 primary constructors on classes?** A class primary constructor only gives you parameters in scope; it generates no properties, no equality, no `ToString`, no `Deconstruct`. A record generates all of them.
- [ ] **Does a record compare private fields too?** Yes. The generated `Equals` compares every instance field, not only the positional properties.
- [ ] **Can I customise equality?** Yes. Declare `public virtual bool Equals(Person? other)` (in a sealed record or struct, non-virtual) and `GetHashCode` yourself, and the compiler won't generate them; `==` still calls your `Equals`.
- [ ] **Do records work with System.Text.Json?** Yes (.NET 5+): serialization writes the properties, and deserialization uses the positional constructor. Use `[property: ...]` to put attributes on positional properties.

> [!note] .NET analogy in one sentence
> A record is a class (or struct) where the compiler writes the boring "data class" code for you — constructor, `Equals`/`GetHashCode`/`==`, `ToString`, `Deconstruct` and `with` — so two records with the same type and data are equal, but the copy and the immutability are only one level deep.
