---
title: "Value Types vs Reference Types"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Value Types vs Reference Types

> [!summary] Коротко
> Разница не в «стек vs куча», а в **семантике идентичности и копирования**: переменная value type *содержит* данные (присваивание = копия всех байт), переменная reference type *содержит ссылку* на объект с заголовком и MethodTable (присваивание = копия указателя). Из этого следуют стоимость копирования, boxing, defensive copies, layout и поведение GC. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Выбор struct/class/record — решение о **контракте данных**: нужна ли идентичность, мутабельность, наследование, nullable-состояние, частота копирования. Правило для команды: `readonly record struct` для маленьких неизменяемых значений (≤ 16–24 байт: Money, Id, Range), `class`/`record` для сущностей и DTO.

## 1. Что это такое

| | Value type (`struct`, `enum`, примитивы, `record struct`) | Reference type (`class`, `record`, `interface`, `delegate`, массивы, `string`) |
|---|---|---|
| Переменная содержит | сами поля | ссылку (указатель, 8 байт на x64) |
| Присваивание / передача | копия всех полей | копия ссылки |
| Идентичность | нет (`ReferenceEquals` бессмысленно) | есть |
| `null` | только через `Nullable<T>` | да |
| Наследование | нет (только интерфейсы); sealed неявно | да |
| Заголовок | нет (в unboxed виде) | object header + MethodTable* (16 байт на x64) |
| Equals по умолчанию | `ValueType.Equals` — сравнение полей (рефлексия, если есть ссылки/padding) | ссылочное равенство |

## 2. Зачем это нужно

- **Производительность коллекций**: `List<Point>` (struct) — один массив с плотными данными, хорошая cache-locality; `List<PointClass>` — массив указателей + N объектов по куче, N объектов для GC.
- **Корректность**: изменение копии struct не меняет оригинал (`list[0].X = 5` — ошибка компиляции CS1612 именно поэтому).
- **GC-давление**: массив struct без ссылок GC не сканирует внутри; массив объектов — N ссылок для mark.

## 3. Как работает под капотом

**Метаданные.** Struct — тип, наследующий `System.ValueType`; в IL — `.class sealed ... extends [System.Runtime]System.ValueType`. Runtime строит для него MethodTable так же, как для класса, но экземпляры unboxed **не содержат** указателя на MT — тип известен статически JIT'у. MT нужен только для boxed-копии.

**Генерики.** Для reference-аргументов JIT компилирует **одну shared-реализацию** (`__Canon`) на все ссылочные типы; для каждого value-type аргумента — **отдельную специализацию**. Поэтому `List<int>` не боксит, а `Dictionary<MyStruct, X>` получает собственный код (и `EqualityComparer<T>.Default` devirtualize'ится, если struct реализует `IEquatable<T>`). Цена — рост объёма native-кода. Подробно: [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]].

**Копирование.** Struct передаётся по значению: маленькие (≤ 16 байт на SysV x64, ≤ 8 на Win x64 ⚠️ ABI-зависимо) — в регистрах; большие — через скрытый указатель на копию в caller-frame. JIT с .NET 8 делает *physical promotion* (поля struct в регистрах), .NET 10 улучшил передачу promoted-полей в общих регистрах. `in`/`ref readonly` позволяют не копировать большие struct.

**Defensive copy.** Если вызвать не-`readonly` метод/свойство на `readonly` поле или `in`-параметре struct, компилятор создаёт скрытую копию, чтобы метод не смог изменить оригинал. Лечится `readonly struct` или `readonly`-членами.

**Equals.** `ValueType.Equals` для struct без ссылочных полей и без padding делает побайтовое сравнение (fast path `CanCompareBits`), иначе — рефлексия по полям + boxing. Всегда реализуй `IEquatable<T>` или используй `record struct` (генерирует `Equals`/`GetHashCode`).

## 4. История и сравнение платформ

- **.NET Framework 1.0** — struct/class как сейчас; generics с .NET 2.0 сделали value types первоклассными в коллекциях (ArrayList боксил).
- **C# 7.2** — `readonly struct`, `in`, `ref struct`; **C# 10** — `record struct`; **C# 11** — `ref` fields, `scoped`, `required`; **C# 15 (.NET 11)** — `union`-типы генерируются как **struct**, хранящий `object?` (value-type case **боксится**) — см. [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]].
- **Java** до Valhalla не имеет пользовательских value types (только примитивы); Go — всё value, указатели явные; Rust — value по умолчанию + владение. .NET — гибрид с выбором на уровне типа.

## 5. Пример C# / IL

```csharp
public readonly record struct Money(decimal Amount, string Currency); // 24 байта: decimal 16 + ref 8
public sealed record MoneyRef(decimal Amount, string Currency);        // 16 header/MT + 24 = 40 байт в heap

var a = new Money(10, "EUR");
var b = a;                         // копия 24 байт
Console.WriteLine(a == b);         // True — сгенерированный Equals по полям

var r1 = new MoneyRef(10, "EUR");
var r2 = r1;                       // копия ссылки 8 байт
Console.WriteLine(ReferenceEquals(r1, r2)); // True

// Defensive copy
struct Counter { public int N; public int Next() => ++N; }
class Holder { public readonly Counter C; public int Bump() => C.Next(); } // всегда 1: метод вызван на копии
```

IL для `b = a` — `ldloc.0; stloc.1` (копия значения целиком, JIT превращает в `movdqu`/пару `mov`). Для `Holder.Bump`: `ldarg.0; ldfld Counter; stloc.0; ldloca.s 0; call Next` — видно, что вызов идёт на локальной копии (`ldfld`, а не `ldflda`).

## 6. Схема

```mermaid
flowchart LR
    subgraph S["Переменные (frame / поля)"]
        V1["Money a: Amount | Currency*"]
        V2["Money b: Amount | Currency* (копия)"]
        R1["MoneyRef r1: ptr"]
        R2["MoneyRef r2: ptr"]
    end
    subgraph H["GC heap"]
        O["header | MT* | Amount | Currency*"]
        STR["string 'EUR'"]
    end
    R1 --> O
    R2 --> O
    O --> STR
    V1 --> STR
    V2 --> STR
```

## 7. Частые ошибки

- Мутабельные struct (`struct Point { public int X; }`) в коллекциях, `foreach`, свойствах — изменения теряются на копиях.
- Struct > 32–64 байт, передаваемый по значению в hot path, — копирование дороже аллокации класса.
- Struct без `IEquatable<T>` как ключ `Dictionary` — рефлексия + boxing на каждом сравнении (старый .NET; в современном JIT частично devirtualize'ится, но не полагайтесь).
- Struct, реализующий интерфейс, передан как интерфейс → boxing. Используйте generic-ограничение `where T : IFoo`.
- `default(MyStruct)` всегда валиден — инварианты конструктора не гарантированы (особенно для `union` в C# 15: `default` содержит `null`).

## 8. Применение в проектах

- **ASP.NET Core:** `StringValues`, `CancellationToken`, `ValueTask`, `ReadOnlySpan<T>` — struct ради нулевых аллокаций на hot path. Ваши DTO для JSON оставляйте классами — System.Text.Json и model binding заточены под них, а копирование struct через слои дороже.
- **Микросервисы:** strongly-typed IDs (`readonly record struct OrderId(Guid Value)`) — бесплатная типобезопасность без аллокаций; EF Core 8+ поддерживает их через value converters / complex types.
- **Umbraco:** `IPublishedContent` — интерфейс над классами, кеш держит тысячи объектов; свои view-model'ы для Razor — классы; struct уместны в вычислениях (координаты, диапазоны дат, цены).

## 9. Практическое задание

1. BenchmarkDotNet (`[MemoryDiagnoser]`): сумма поля по `Point[]` (struct 8 байт) vs `PointClass[]` на 1 000 000 элементов. Ожидание: struct-вариант в разы быстрее за счёт локальности и 0 B Allocated.
2. Struct размером 8/32/128 байт как параметр по значению vs `in` — найти точку, где `in` выигрывает. `[DisassemblyDiagnoser]` покажет копирование (`vmovdqu` блоки).
3. `Holder.Bump` выше — в SharpLab посмотреть IL и убедиться в defensive copy; затем сделать `Counter` `readonly` и увидеть ошибку компиляции.
4. Запиши выводы и сравни с [[11 — Practical Labs/03--boxing-cost|Lab 03 — Boxing Cost]].

## 10. Senior/Lead вопросы

- Почему unboxed struct не имеет MethodTable-указателя, а boxed — имеет?
- Как generics-специализация для value types влияет на размер кода и startup (R2R/Native AOT)?
- Когда `record struct` хуже `record class`?
- Почему C# 15 union по умолчанию боксит value-type case и как этого избежать?

## 11. Официальные источники

- [Choosing between class and struct — Framework Design Guidelines](https://learn.microsoft.com/en-us/dotnet/standard/design-guidelines/choosing-between-class-and-struct)
- [Value types — C# reference](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/builtin-types/value-types)
- [Write safe and efficient C# code](https://learn.microsoft.com/en-us/dotnet/csharp/advanced-topics/performance/)
- [BOTR — Type System Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-system.md)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]] · [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[02 — Memory Management/Topics/ref-in-out-scoped|ref/in/out]]
- [[01 — CLR Architecture/Topics/type-system|Type System]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю разницу через семантику копирования и идентичности, а не «стек/куча».
- [ ] Показал defensive copy в IL.
- [ ] Измерил struct vs class в массиве.
- [ ] Знаю правила выбора struct для команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
