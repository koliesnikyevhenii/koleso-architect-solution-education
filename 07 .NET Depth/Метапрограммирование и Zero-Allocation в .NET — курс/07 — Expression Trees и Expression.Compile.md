[[06 — Reflection vs Compiled Delegates|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Runtime Code Generation — DynamicMethod и IL Emit]]

# Урок 7 — Expression Trees и Expression.Compile

> [!summary] Коротко
> **Expression Tree** — код, представленный как дерево объектов (`Expression`): параметры, вызовы, присваивания, блоки, циклы. Его можно **анализировать** (так EF Core переводит LINQ в SQL) или **скомпилировать** `Compile()` в обычный делегат — так мапперы, биндеры и DI-контейнеры получают скорость рукописного кода для типов, которые узнали только в рантайме. Цена: компиляция дорогая (сотни микросекунд — миллисекунды) → **строить один раз и кэшировать**; в Native AOT `Compile()` превращается в интерпретатор.

## Цель

Уметь строить Expression Trees вручную (не только из лямбд), скомпилировать маппер `DbDataReader → T` в один делегат, понимать стоимость `Compile()`, кэширование, `preferInterpretation` и FastExpressionCompiler.

## Термины

- **`Expression<TDelegate>`** — лямбда как дерево; компилятор C# строит её из `x => x.Amount > 10`.
- **Node types** — `ParameterExpression`, `MemberExpression`, `MethodCallExpression`, `BinaryExpression`, `ConditionalExpression`, `BlockExpression`, `NewExpression`, `MemberInitExpression`, `LoopExpression`.
- **`Expression.Lambda<T>(body, params)`** — собрать лямбду из узлов.
- **`Compile()`** — превратить дерево в делегат (через `DynamicMethod` + IL под капотом).
- **`Compile(preferInterpretation: true)`** — интерпретировать без генерации IL (быстрый старт, медленные вызовы).
- **`ExpressionVisitor`** — обход/переписывание дерева (анализ, оптимизация, подстановка).
- **FastExpressionCompiler** — сторонний пакет (`CompileFast()`), компилирует в разы быстрее стандартного.
- **Closure constant** — значение, захваченное в дерево через `Expression.Constant(obj)`.

## Теория

### Два применения Expression Trees

```mermaid
flowchart LR
    subgraph Analyze["Анализ: код → данные"]
        L1["db.Orders.Where(o => o.Amount > 10)"] --> T1["Expression tree"] --> SQL["EF Core: SELECT ... WHERE Amount > 10"]
    end
    subgraph Generate["Генерация: данные → код"]
        M["Метаданные: свойства T + колонки ридера"] --> T2["Построить дерево вручную"] --> C["Compile()"] --> DEL["Func&lt;DbDataReader, T&gt;<br/>скорость рукописного кода"]
    end
```

### Что генерируем для маппера

Цель — получить делегат, эквивалентный рукописному:

```csharp
(DbDataReader r) => new Order
{
    OrderId    = r.GetInt64(0),
    CustomerId = r.GetInt32(1),
    Amount     = r.GetDecimal(3),
    Comment    = r.IsDBNull(5) ? null : r.GetString(5)
}
```

Один делегат на строку, внутри — прямые вызовы типизированных методов, никакого `object`.

### Цена компиляции и где её платить

| Что | Порядок |
|---|---|
| Построение дерева | микросекунды |
| `Compile()` стандартный | 100 мкс – несколько мс (зависит от размера) |
| `CompileFast()` (FastExpressionCompiler) | в несколько раз быстрее |
| `Compile(preferInterpretation: true)` | быстро, но вызовы в 10–100 раз медленнее |
| Вызов скомпилированного делегата | ~ рукописный код |

→ Компилировать при первом обращении к типу и **кэшировать навсегда** (или по ключу «тип + схема колонок»).

## Практика (C#)

Маппер `DbDataReader → T` на Expression Trees:

```csharp
using System.Linq.Expressions;

public static class ExpressionMapper
{
    private static readonly ConcurrentDictionary<(Type, string), Delegate> Cache = new();

    public static IEnumerable<T> Map<T>(DbDataReader reader) where T : new()
    {
        string schemaKey = string.Join('|', Enumerable.Range(0, reader.FieldCount)
            .Select(i => $"{reader.GetName(i)}:{reader.GetFieldType(i).Name}"));

        var map = (Func<DbDataReader, T>)Cache.GetOrAdd((typeof(T), schemaKey), _ => Build<T>(reader));

        while (reader.Read())
            yield return map(reader);
    }

    private static Func<DbDataReader, T> Build<T>(DbDataReader reader) where T : new()
    {
        ParameterExpression r = Expression.Parameter(typeof(DbDataReader), "r");
        var bindings = new List<MemberBinding>();

        foreach (PropertyInfo prop in typeof(T).GetProperties(BindingFlags.Public | BindingFlags.Instance).Where(p => p.CanWrite))
        {
            int ordinal;
            try { ordinal = reader.GetOrdinal(prop.Name); } catch (IndexOutOfRangeException) { continue; }

            Type target = prop.PropertyType;
            Type underlying = Nullable.GetUnderlyingType(target) ?? target;
            ConstantExpression ord = Expression.Constant(ordinal);

            // r.GetFieldValue<TUnderlying>(ordinal) — типизированное чтение
            Expression read = Expression.Call(r,
                typeof(DbDataReader).GetMethod(nameof(DbDataReader.GetFieldValue))!.MakeGenericMethod(underlying),
                ord);
            if (underlying != target) read = Expression.Convert(read, target);   // int → int?

            // r.IsDBNull(ordinal) ? default : read — только для nullable
            if (!target.IsValueType || underlying != target)
            {
                read = Expression.Condition(
                    Expression.Call(r, typeof(DbDataReader).GetMethod(nameof(DbDataReader.IsDBNull))!, ord),
                    Expression.Default(target),
                    read);
            }

            bindings.Add(Expression.Bind(prop, read));
        }

        // new T { A = ..., B = ... }
        Expression body = Expression.MemberInit(Expression.New(typeof(T)), bindings);
        var lambda = Expression.Lambda<Func<DbDataReader, T>>(body, r);
        return lambda.Compile();
    }
}
```

Посмотреть, что построили (отладка):

```csharp
Console.WriteLine(lambda.ToString());
// r => new Order() {OrderId = r.GetFieldValue(0), ... , Comment = IIF(r.IsDBNull(5), null, r.GetFieldValue(5))}
```

Expression Trees для анализа — свой «мини-EF»: имя свойства из лямбды:

```csharp
static string PropertyName<T, TProp>(Expression<Func<T, TProp>> selector) =>
    selector.Body is MemberExpression m ? m.Member.Name
    : selector.Body is UnaryExpression { Operand: MemberExpression um } ? um.Member.Name   // boxing-конверсия
    : throw new ArgumentException("Expected property access", nameof(selector));

PropertyName<Order, decimal>(o => o.Amount);   // "Amount" — типобезопасно, переживает рефакторинг
```

Быстрая компиляция (если стартовое время важно):

```csharp
// dotnet add package FastExpressionCompiler
using FastExpressionCompiler;
var fn = lambda.CompileFast();
```

## Грабли

> [!warning] `Compile()` без кэша
> Самая частая ошибка: строить и компилировать дерево на каждый запрос. Компиляция в тысячи раз дороже вызова — API «тормозит» и растёт память (каждый `Compile` — новый `DynamicMethod`).

> [!warning] Захват объектов через `Expression.Constant`
> Константа-объект держит ссылку из делегата — и из кэша навсегда. Захватили `DbConnection` или большой массив — утечка памяти.

> [!warning] Ключ кэша без схемы
> Кэш только по `typeof(T)`: второй запрос с другим порядком колонок получит делегат со «старыми» ordinals — данные поедут в чужие свойства. Ключ = тип + сигнатура колонок (как делает Dapper).

> [!warning] Native AOT
> `Compile()` в AOT молча работает через интерпретатор — функционально верно, но в 10–100 раз медленнее. Если важна скорость в AOT — Source Generator (урок 9).

> [!warning] Ограничения языка деревьев из лямбд
> Компилятор C# не строит дерево из лямбды с телом-блоком, `async`, `?.`, присваиваниями и т.п. Вручную через API (`Expression.Block`, `Expression.Assign`) это возможно.

## Самопроверка

> [!question]- Почему compiled expression обычно быстрее маппера на делегатах (урок 6)?
> Один делегат на строку с прямыми вызовами внутри вместо N косвенных вызовов (по делегату на поле). JIT оптимизирует тело целиком.

> [!question]- Что делает `Compile(preferInterpretation: true)` и когда это полезно?
> Не генерирует IL, а интерпретирует дерево. Полезно для одноразовых выражений (вызываются 1–10 раз), где компиляция дороже выполнения, и на платформах без JIT.

> [!question]- Как EF Core использует Expression Trees по-другому, чем маппер?
> EF анализирует дерево (`ExpressionVisitor`) и переводит его в SQL — код как данные. Маппер, наоборот, строит дерево из метаданных и компилирует — данные в код. (EF тоже компилирует — свои shaper'ы для материализации результатов.)

> [!question]- Почему ключ кэша маппера должен включать схему колонок?
> Ordinals и типы колонок зашиты в скомпилированный делегат как константы. Другая схема → неверные индексы и типы.

## Задание

- [ ] Реализовать `ExpressionMapper`, сравнить с `ReflectionMapper` и `DelegateMapper` (время вызова и **время первого вызова**).
- [ ] Замерить `Compile()` vs `CompileFast()` vs `Compile(preferInterpretation: true)` — время построения и время 1 млн вызовов.
- [ ] Написать `ExpressionVisitor`, который заменяет `o.Amount` на `o.Amount * rate` в произвольном выражении.
