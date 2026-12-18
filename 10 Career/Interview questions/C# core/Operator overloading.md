# What is operator overloading?

> [!success] Short answer (30 seconds)
> - **Operator overloading** means defining what `+`, `-`, `==`, `<` and similar operators do **for your own type**. You write a `public static` method with the `operator` keyword, e.g. `public static Money operator +(Money a, Money b)`. The compiler turns `a + b` into a call to that method.
> - Rules: it must be **`public static`**, and **at least one parameter must be the containing type**. Some operators come **in pairs** (`==`/`!=`, `<`/`>`, `<=`/`>=`, `true`/`false`). If you overload `==`, also override `Equals` and `GetHashCode`.
> - You **can't** overload `=`, `&&`, `||`, `?:`, `??`, `.`, `new`, `typeof`, `is`/`as`. Indexing is done with **indexers**, and casts with **`implicit`/`explicit` conversion operators**.
> - Modern additions: **`checked` operators** and **static abstract operators in interfaces** (generic math: `INumber<T>`) in C# 11. Use it for value-like types (money, vectors, units), not for "clever" semantics.

---

## 1. Syntax and rules

```csharp
public readonly struct Money
{
    public static Money operator +(Money a, Money b) => /* ... */;
    //     ^^^^^^ ^^^^^^ ^^^^^ ^^^^^^^^ ^^^^^^^^^^^^^^^
    //   always  always  return keyword  at least one parameter
    //   public  static  type    + symbol must be Money (or Money?)
}
```

- **`public static`** is required. An operator belongs to the type, not to an instance, so there is no `this`.
- **At least one parameter must be the containing type** (`T` or `T?`). For a unary operator, the single parameter must be that type. That's why you can't redefine `int + int`: neither parameter would be your type.
- The return type can be anything (except `void` for normal operators). `DateTime - DateTime` returns `TimeSpan`.
- Operator **precedence and associativity can't be changed**. `a + b * c` is always `a + (b * c)`.
- You can't invent new operator symbols (no `**`, no `<=>`).

**How it works inside**
```csharp
var c = a + b;
// compiles to:
var c = Money.op_Addition(a, b);   // a normal static method with a special name
```
In IL, operators are static methods with reserved names: `op_Addition`, `op_Subtraction`, `op_Multiply`, `op_UnaryNegation`, `op_Equality`, `op_Inequality`, `op_LessThan`, `op_Implicit`, `op_Explicit`, `op_CheckedAddition`… Languages without operator syntax can call them directly as methods. Overload resolution (which `+` to call) happens **at compile time**, based on the static types of the operands.

---

## 2. Worked example: a `Money` readonly struct

```csharp
public readonly struct Money : IEquatable<Money>, IComparable<Money>
{
    public decimal Amount { get; }
    public string Currency { get; }

    public Money(decimal amount, string currency)
    {
        Amount = amount;
        Currency = currency ?? throw new ArgumentNullException(nameof(currency));
    }

    // --- arithmetic ---
    public static Money operator +(Money a, Money b)
    {
        EnsureSameCurrency(a, b);
        return new Money(a.Amount + b.Amount, a.Currency);
    }

    public static Money operator -(Money a, Money b)
    {
        EnsureSameCurrency(a, b);
        return new Money(a.Amount - b.Amount, a.Currency);
    }

    // multiplication by a number: declare BOTH orders if you want it to be commutative
    public static Money operator *(Money m, decimal factor) => new(m.Amount * factor, m.Currency);
    public static Money operator *(decimal factor, Money m) => m * factor;

    // unary minus
    public static Money operator -(Money m) => new(-m.Amount, m.Currency);

    // --- equality (pair: == and !=) ---
    public bool Equals(Money other) => Amount == other.Amount && Currency == other.Currency;
    public override bool Equals(object? obj) => obj is Money other && Equals(other);
    public override int GetHashCode() => HashCode.Combine(Amount, Currency);

    public static bool operator ==(Money a, Money b) => a.Equals(b);
    public static bool operator !=(Money a, Money b) => !a.Equals(b);

    // --- comparison (pairs: < and >, <= and >=) ---
    public int CompareTo(Money other)
    {
        EnsureSameCurrency(this, other);
        return Amount.CompareTo(other.Amount);
    }

    public static bool operator <(Money a, Money b)  => a.CompareTo(b) < 0;
    public static bool operator >(Money a, Money b)  => a.CompareTo(b) > 0;
    public static bool operator <=(Money a, Money b) => a.CompareTo(b) <= 0;
    public static bool operator >=(Money a, Money b) => a.CompareTo(b) >= 0;

    private static void EnsureSameCurrency(Money a, Money b)
    {
        if (a.Currency != b.Currency)
            throw new InvalidOperationException($"Currency mismatch: {a.Currency} vs {b.Currency}");
    }

    public override string ToString() => $"{Amount} {Currency}";
}
```

```csharp
var price = new Money(100m, "EUR");
var tax   = price * 0.2m;          // 20 EUR
var total = price + tax;           // 120 EUR
var refund = -total;               // -120 EUR

Console.WriteLine(total > price);                    // True
Console.WriteLine(total == new Money(120m, "EUR"));  // True: value equality
// price + new Money(5, "USD");                      // InvalidOperationException
```

Pattern to remember: put the real logic in `Equals` / `CompareTo`, and make the operators **one-line wrappers** around them. Then `==`, `Equals`, `Dictionary`, `List.Sort` and LINQ `OrderBy` all agree with each other.

---

## 3. Operators that must be overloaded in pairs

| If you define | You must also define | Otherwise |
|---|---|---|
| `==` | `!=` | compile error CS0216 |
| `<` | `>` | CS0216 |
| `<=` | `>=` | CS0216 |
| `true` | `false` | CS0216 |

And for `==`:
- If you overload `==`/`!=` but don't override **`Equals(object)`** and **`GetHashCode()`**, the compiler warns (CS0660 / CS0661). Do override them: collections (`Dictionary`, `HashSet`, `Contains`, LINQ `Distinct`) use `Equals`/`GetHashCode`, **never `==`**. Equal objects must have equal hash codes, see [[Dictionary and GetHashCode]].
- Also implement **`IEquatable<T>`**, so structs are compared without boxing.
- **Records do this for you**: a `record` (C# 9) and a `record struct` (C# 10) generate `Equals`, `GetHashCode`, `==` and `!=` based on their members, see [[Records and record structs]]. A plain `struct` has **no `==` at all** (`CS0019`) until you define it.

```csharp
public readonly record struct Money(decimal Amount, string Currency)
{
    // == / != / Equals / GetHashCode are generated.
    // You only add the arithmetic:
    public static Money operator +(Money a, Money b) => new(a.Amount + b.Amount, a.Currency);
}
```

---

## 4. Compound assignment and `++` / `--`

```csharp
var total = new Money(0, "EUR");
total += new Money(10, "EUR");   // you never declared +=
// the compiler expands it to: total = total + new Money(10, "EUR");
```

- `+=`, `-=`, `*=`… are **derived automatically** from the binary operator. Up to C# 13 you can't declare them yourself.
- `++` and `--` are declared once (`public static Counter operator ++(Counter c)`), and the compiler handles the prefix/postfix difference (which value the expression returns).
- **C# 14 (.NET 10)** adds **user-defined compound assignment operators**: instance (non-static) `void` methods like `public void operator +=(Money other)`, which mutate the object in place instead of creating a new one. That's useful for big mutable types (buffers, matrices). For an immutable `readonly struct` like `Money` you don't need them: `x = x + y` is exactly what you want.

---

## 5. What can and can't be overloaded

| Operators | Overloadable? | Notes |
|---|---|---|
| Unary `+ - ! ~ ++ --` | ✅ | one parameter of the containing type |
| `true`, `false` | ✅ (as a pair) | used by `if (x)`, `&&`, `\|\|` |
| Binary `+ - * / %` | ✅ | |
| Bitwise `& \| ^` | ✅ | |
| Shift `<< >>` | ✅ | `>>>` (unsigned right shift) since C# 11 |
| `== != < > <= >=` | ✅ (in pairs) | |
| `implicit` / `explicit` conversions | ✅ | see section 6 |
| `checked` versions of `+ - * /`, unary `-`, `++ --`, explicit conversions | ✅ C# 11 | see section 7 |
| `+= -= *=` … | ⚠️ derived from `+ - *` | user-defined instance versions since C# 14 |
| `&&`, `\|\|` | ❌ | evaluated via `&` / `\|` plus `true` / `false` |
| `[]` indexing | ❌ | use an **indexer** `this[int i]`, see [[Indexers]] |
| `(T)x` cast | ❌ directly | use `explicit operator` |
| `=` | ❌ | assignment is always a copy (value) or a reference copy |
| `?:`, `??`, `??=`, `.`, `?.` | ❌ | |
| `new`, `typeof`, `sizeof`, `default`, `nameof` | ❌ | |
| `is`, `as`, `=>`, `with`, `switch` | ❌ | |

**How `&&` works on a user type**
```csharp
public readonly struct Flag(bool value)
{
    private readonly bool _value = value;

    public static bool operator true(Flag f)  => f._value;
    public static bool operator false(Flag f) => !f._value;
    public static Flag operator &(Flag a, Flag b) => new(a._value && b._value);
    public static Flag operator |(Flag a, Flag b) => new(a._value || b._value);
}

// x && y  is evaluated as:  Flag.false(x) ? x : (x & y)   → short-circuit
// x || y  is evaluated as:  Flag.true(x)  ? x : (x | y)
```
For this to compile, `&` must take and return the same type, and that type must have `true` and `false`. In practice this is rare; it mostly exists for three-valued logic types.

---

## 6. Conversion operators: `implicit` vs `explicit`

```csharp
public readonly struct UserId(Guid value)
{
    public Guid Value { get; } = value;

    // implicit: safe, lossless, never throws
    public static implicit operator Guid(UserId id) => id.Value;

    // explicit: the caller has to write a cast, it's a conscious decision
    public static explicit operator UserId(Guid value) =>
        value == Guid.Empty ? throw new ArgumentException("Empty id") : new UserId(value);
}

// inside Money from section 2:
// explicit: the currency is LOST, so make the caller write the cast
public static explicit operator decimal(Money m) => m.Amount;

Guid g = new UserId(Guid.NewGuid());   // implicit: no cast needed
var id = (UserId)g;                    // explicit: cast required, may throw
decimal raw = (decimal)total;          // explicit
```

| | `implicit` | `explicit` |
|---|---|---|
| Call site | `Guid g = id;` | `var id = (UserId)g;` |
| When to use | **lossless and never throws** (like `int` → `long`) | can lose information or throw (like `double` → `int`, `long` → `int`) |
| Risk | the compiler inserts it silently, also during overload resolution | none: it's visible in the code |

Rules:
- The conversion must be **to or from the containing type**.
- You **can't** define conversions to/from an **interface**, to/from a **base or derived class**, or to/from `object`. Those conversions already exist in the language.
- In IL these are `op_Implicit` / `op_Explicit`, overloaded by **return type** (a special case the CLR allows).

---

## 7. `checked` operators (C# 11)

```csharp
public readonly struct Int24(int value)
{
    public const int MaxValue = 8_388_607;
    public int Value { get; } = value;

    // default (unchecked) version: wraps around
    public static Int24 operator +(Int24 a, Int24 b) => new(Wrap(a.Value + b.Value));

    // checked version: throws on overflow
    public static Int24 operator checked +(Int24 a, Int24 b)
    {
        var sum = a.Value + b.Value;
        if (sum > MaxValue || sum < -MaxValue - 1) throw new OverflowException();
        return new(sum);
    }

    private static int Wrap(int v) => (v << 8) >> 8;   // keep the low 24 bits, sign-extended
}

var x = new Int24(Int24.MaxValue);
var a = x + new Int24(1);              // unchecked context → calls operator +
var b = checked(x + new Int24(1));     // checked context → calls operator checked + → OverflowException
```

- Works for `+ - * /`, unary `-`, `++`, `--` and **explicit** conversions.
- A `checked` operator **requires** the regular one to also be declared. The compiler picks the version by the context: a `checked(...)` expression / block, or the project setting `<CheckForOverflowUnderflow>`.
- It was added mainly for generic math, so that `checked(a + b)` in generic code with `T : INumber<T>` behaves the same as for `int`.

---

## 8. Static abstract operators in interfaces: generic math (C# 11 / .NET 7)

Before C# 11 you couldn't write `a + b` for a generic `T`: operators are static, and interfaces couldn't contain static members to call. C# 11 added **static abstract interface members**, and .NET 7 used them to describe every operator as an interface:

```csharp
public interface IAdditionOperators<TSelf, TOther, TResult>
    where TSelf : IAdditionOperators<TSelf, TOther, TResult>?
{
    static abstract TResult operator +(TSelf left, TOther right);
    // + a static virtual "checked +" with a default implementation
}
```

```csharp
// works for int, long, double, decimal, BigInteger, Half, your own types…
static T Sum<T>(IEnumerable<T> values) where T : INumber<T>
{
    T total = T.Zero;            // static abstract property from INumberBase<T>
    foreach (var v in values)
        total += v;              // calls T.op_Addition, no boxing, no reflection
    return total;
}

Sum([1, 2, 3]);                  // 6
Sum([1.5m, 2.5m]);               // 4.0
```

A narrower constraint, if you only need `+`:
```csharp
static T SumOnly<T>(IEnumerable<T> values)
    where T : IAdditionOperators<T, T, T>, IAdditiveIdentity<T, T>
{
    T total = T.AdditiveIdentity;
    foreach (var v in values) total += v;
    return total;
}
```

Your own type can join in:
```csharp
public readonly record struct Money(decimal Amount, string Currency)
    : IAdditionOperators<Money, Money, Money>
{
    public static Money operator +(Money a, Money b) => new(a.Amount + b.Amount, a.Currency);
}
```

Key interfaces (`System.Numerics`): `INumber<T>`, `INumberBase<T>`, `IAdditionOperators<,,>`, `ISubtractionOperators<,,>`, `IMultiplyOperators<,,>`, `IDivisionOperators<,,>`, `IUnaryNegationOperators<,>`, `IEqualityOperators<,,>`, `IComparisonOperators<,,>`, `IAdditiveIdentity<,>`.

**How it works inside**: a call like `T.Zero` or `a + b` on a constrained `T` is a **constrained call** in IL. For value types the JIT generates specialised code per `T`, so `Sum<int>` is as fast as a hand-written `int` loop.

---

## 9. Real examples in .NET

| Type | Operator | What it does |
|---|---|---|
| `string` | `==`, `!=` | compares **contents** (ordinal), not references, although `string` is a class |
| `DateTime` | `DateTime - DateTime` | returns a **`TimeSpan`** (a different return type) |
| `DateTime` | `DateTime + TimeSpan` | returns a `DateTime` |
| `decimal` | all arithmetic, conversions | `decimal` isn't a CLR primitive: its `+` is a real user-defined `op_Addition`. `int` → `decimal` is implicit, `decimal` → `int` is explicit |
| `BigInteger` | arithmetic, comparisons | `int`/`long` → `BigInteger` is implicit (lossless), `BigInteger` → `int` is explicit (throws `OverflowException`) |
| `Vector<T>`, `Vector2`, `Vector3`, `Matrix4x4` | `+ - * /`, `==` | SIMD math in `System.Numerics` |
| `TimeSpan` | `+ - * /`, comparisons, unary `-` | |
| `Nullable<T>` | lifted operators | `int? + int?` → `int?`, `null` if either is `null`: the compiler "lifts" `T`'s operators |

---

## Pitfalls

> [!warning] Pitfall 1: `==` on a class that calls itself (StackOverflowException)
> ```csharp
> public class Customer
> {
>     public string Name { get; init; } = "";
>
>     public static bool operator ==(Customer? a, Customer? b)
>     {
>         if (a == null) return b == null;   // ❌ calls operator == again → infinite recursion
>         return a.Equals(b);
>     }
>     public static bool operator !=(Customer? a, Customer? b) => !(a == b);
>     // + Equals / GetHashCode overrides
> }
> ```
> Fix: check for `null` with something that **doesn't** use your operator:
> ```csharp
> if (a is null) return b is null;              // ✅ `is null` ignores user-defined ==
> if (ReferenceEquals(a, b)) return true;       // ✅ also fine
> return a.Equals(b);
> ```
> Same rule inside `Equals`: use `is null`, not `== null`.

> [!warning] Pitfall 2: operators are static, so they aren't polymorphic
> ```csharp
> string s1 = "hello";
> string s2 = new string("hello".ToCharArray());   // same text, different object
>
> Console.WriteLine(s1 == s2);                // True: string.op_Equality
>
> object o1 = s1, o2 = s2;
> Console.WriteLine(o1 == o2);                // False 😱 object ==, compares references
> Console.WriteLine(o1.Equals(o2));           // True: Equals IS virtual
> ```
> The operator is chosen at **compile time** from the **static type** of the operands. Through `object`, a base class or an interface, your overloaded `==` is not called. If you need polymorphic equality, use `Equals`.

> [!warning] Pitfall 3: `==` on generics without a constraint
> ```csharp
> static bool Same<T>(T a, T b) => a == b;                 // ❌ CS0019: no == for an unconstrained T
> static bool Same2<T>(T a, T b) where T : class => a == b; // ⚠️ compiles, but ALWAYS compares references,
>                                                           //    even for string
> ```
> Fix:
> ```csharp
> static bool Same3<T>(T a, T b) => EqualityComparer<T>.Default.Equals(a, b);           // ✅ uses Equals
> static bool Same4<T>(T a, T b) where T : IEqualityOperators<T, T, bool> => a == b;    // ✅ C# 11: real ==
> ```

> [!warning] Pitfall 4: surprising semantics
> - An operator should do what a reader **expects from the symbol**. `list + item` that mutates the list, `user == admin` that checks permissions, `order * 2` that means "send twice" are all bad.
> - Keep the usual algebra: if `a + b` works, `a - b` should usually exist too; `==` must be consistent with `Equals` and `GetHashCode`; `a < b` must match `CompareTo`.
> - If the meaning needs a sentence to explain, use a **named method** (`Merge`, `Apply`) instead.

> [!warning] Pitfall 5: implicit conversions that lose data or throw
> An `implicit` conversion runs silently, including during overload resolution, so the compiler may pick an overload you didn't expect. If the conversion can throw or lose information (currency, precision, validation), make it `explicit`.

> [!warning] Pitfall 6: forgetting `Equals` / `GetHashCode`
> You overload `==` but not `Equals`/`GetHashCode`: `a == b` is `True`, but `list.Contains(b)` is `False` and the `Dictionary` can't find the key. The compiler warns (CS0660/CS0661), so don't ignore the warning.

---

## Likely follow-up questions

- [ ] **Why must operators be `static`?** So they work symmetrically on both operands and even when the left operand is `null` (for classes) or a different type (`2 * money`). There is no `this`. The exception is C# 14's instance compound assignment operators (`void operator +=`), which mutate the left operand in place.
- [ ] **Why must one parameter be the containing type?** So you can't change the meaning of operators on types you don't own (e.g. `int + int`) and so the compiler knows where to look for the overload.
- [ ] **Can you overload `+=`?** Up to C# 13, no: it's derived from `+` as `x = x + y`. C# 14 adds user-defined compound assignment operators as instance `void` methods.
- [ ] **Why can't you overload `&&` and `||`?** Because they short-circuit. You get them for free by overloading `&` / `|` together with `true` / `false`: `x && y` becomes `T.false(x) ? x : x & y`.
- [ ] **How do you make `obj[i]` work?** Not with an operator but with an **indexer**: `public T this[int index] { get; set; }`.
- [ ] **What's the difference between `==` and `Equals`?** `==` is a static operator chosen at compile time (for classes without an overload it compares references). `Equals` is virtual and chosen at runtime. Collections use `Equals`/`GetHashCode`.
- [ ] **Do `struct`s have `==` by default?** No: `CS0019`. You have to define it, or use a `record struct`, which generates it. (Tuples get `==` from the compiler since C# 7.3.)
- [ ] **Do operators get inherited?** They're static members, so a derived class can **use** the base class's operator (with implicit conversion to the base type), but the result is the base type and it isn't overridden polymorphically.
- [ ] **How are operators visible to other .NET languages?** As static methods with special names: `op_Addition`, `op_Equality`, `op_Implicit`… A language without operator syntax calls them directly.
- [ ] **What is generic math?** C# 11 / .NET 7: static abstract interface members let interfaces like `INumber<T>` and `IAdditionOperators<TSelf,TOther,TResult>` declare operators, so you can write `T.Zero` and `a + b` in generic code with a constraint instead of separate overloads for `int`, `double`, `decimal`.
- [ ] **When would you use a `checked` operator?** For a custom numeric type that can overflow, so `checked(a + b)` throws `OverflowException` while the normal `a + b` wraps, matching how `int` behaves (C# 11).

> [!note] .NET analogy in one sentence
> An overloaded operator is just a `public static` method with a fancy name (`op_Addition`) that the compiler calls when it sees the symbol, chosen at compile time like an extension method, not at runtime like a `virtual` method.
