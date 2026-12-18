---
title: "Object Memory Layout"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Object Memory Layout

> [!summary] Коротко
> Каждый объект в GC heap на x64 — это `[object header 8 B][MethodTable* 8 B][поля, выровненные]`, минимум **24 байта**; ссылка указывает на MethodTable*, header лежит по отрицательному смещению. Для классов порядок полей выбирает runtime (*auto layout*: сначала ссылки, затем по убыванию размера); для struct без ссылок по умолчанию — *sequential*. Массивы и строки имеют своё поле длины. Часть темы [[02 — Memory Management/00 — Memory Management]]; header и MethodTable подробно — в [[01 — CLR Architecture/Topics/object-header|Object Header]] и [[01 — CLR Architecture/Topics/methodtable|MethodTable]].

> [!tip] Архитектору
> Layout определяет **реальный размер кешей и коллекций**: 1 млн объектов с двумя полями `int` — это 24 МБ объектов + 8 МБ ссылок, а не 8 МБ данных. Для in-memory кешей (Umbraco, справочники, rate limiters) считайте overhead 16 байт/объект + ссылки + padding, прежде чем выбирать «объект на запись» против колоночного/struct-массива.

## 1. Что это такое

Layout — это ответ runtime на три вопроса: (1) сколько байт занимает экземпляр, (2) по каким смещениям лежат поля, (3) где GC найдёт ссылки (GCDesc в MethodTable). Публичный контракт задаёт только `StructLayoutAttribute` (Sequential/Explicit/Auto) для **unmanaged представления и struct**; для классов layout — деталь реализации CoreCLR.

## 2. Зачем это нужно

- Оценка памяти кеша/коллекции до нагрузочного теста.
- Interop: struct должен совпадать с C-структурой байт в байт.
- False sharing: два горячих счётчика в одном объекте на одной 64-байтной cache line.
- Чтение дампов (`dotnet-dump`, `!dumpobj`, `!dumpheap -stat`) — без знания layout цифры непонятны.

## 3. Как работает под капотом

**Объект (x64):**

| Смещение относительно ссылки | Содержимое |
|---|---|
| −8 | Object header (ObjHeader): sync block index **или** thin lock (owner thread id + recursion) **или** кешированный hash code + служебные биты GC (mark/pinned) |
| 0 | `MethodTable*` — тип, размер экземпляра, GCDesc, vtable |
| +8 | Поля экземпляра (базовый класс первым) |

Минимальный размер — 24 байта (x64) / 12 байт (x86): даже `new object()` резервирует место под одно поле — GC использует его для free-list при sweep.

**Auto layout для классов.** CoreCLR (`MethodTableBuilder::PlaceInstanceFields`) группирует поля: сначала все ссылки (чтобы GCDesc описывал один непрерывный диапазон), затем value-поля по убыванию размера (8 → 4 → 2 → 1), минимизируя padding. Поля базового класса — перед полями наследника; **между уровнями иерархии может оставаться padding** ⚠️ (правила упаковки менялись между версиями).

**Struct.** По умолчанию `LayoutKind.Sequential`: поля в порядке объявления с выравниванием на натуральный размер, размер кратен максимальному выравниванию поля. Если struct содержит ссылки, managed layout фактически становится auto (Sequential соблюдается только для marshalling) ⚠️. `Unsafe.SizeOf<T>()` — managed размер; `Marshal.SizeOf<T>()` — размер после marshalling (могут отличаться: `bool` = 1 vs 4, `char` = 2 vs 1).

**Массивы:** `header | MT* | Length (int32) + padding 4 | элементы`. Для `T[]` reference-элементов — указатели; многомерные (`int[,]`) дополнительно хранят bounds и lower bounds. `new int[0]` = 24 байта, `new int[3]` = 16 + 8 + 12 → 40 байт ⚠️ (кратно 8).

**String:** `header | MT* | int _stringLength | char _firstChar ... | '\0'` — строка неизменяема и хранит терминатор для interop; размер = 20 + 2·Length, округлено до 8 (минимум 24 ⚠️ для пустой — `string.Empty` синглтон).

**Новые инструменты layout:**
- `[InlineArray(N)]` (.NET 8, C# 12) — struct из N подряд идущих элементов, основа для fixed-size буферов без `unsafe`.
- `[ExtendedLayout(ExtendedLayoutKind.CStruct | CUnion)]` (**.NET 11**, `System.Runtime.InteropServices`) — явное «C-совместимое» правило раскладки для struct; в C# 15 memory-safety preview поля таких типов можно пометить `safe` ⚠️ API помечено prerelease в docs.

## 4. История и сравнение платформ

- **.NET Framework**: та же модель header + MT; auto layout для классов; правила упаковки struct с `Auto` и generic-struct были хуже.
- **.NET Core 3.0+/5**: исправления layout generic-struct, `Unsafe.SizeOf` в BCL. **.NET 8**: `[InlineArray]`. **.NET 11**: `ExtendedLayoutAttribute`.
- **Java HotSpot**: header 12 байт (compressed class pointers) или 16; с JDK 24 compact headers (JEP 450) — 8 байт. .NET держит 16 байт на x64 без сжатия ссылок — нет аналога `-XX:+UseCompressedOops`.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;

class Mixed { public byte A; public long B; public object? C; public int D; } // объявлено «плохо»
// Ожидаемый auto layout x64 (⚠️ проверь ObjectLayoutInspector на своей версии): C(8) | B(8) | D(4) | A(1) | pad(3) → поля 24 B, объект 40 B

struct S1 { public byte A; public long B; public byte C; }       // Sequential: 1+7pad+8+1+7pad = 24
[StructLayout(LayoutKind.Auto)] struct S2 { public byte A; public long B; public byte C; } // 16
struct S3 { public long B; public byte A; public byte C; }       // ручная сортировка: 16

[StructLayout(LayoutKind.Explicit)]
struct IntFloat { [FieldOffset(0)] public int I; [FieldOffset(0)] public float F; } // C-union

[InlineArray(8)] struct Buffer8 { private int _e0; }             // 32 байта подряд

Console.WriteLine($"{Unsafe.SizeOf<S1>()} {Unsafe.SizeOf<S2>()} {Unsafe.SizeOf<S3>()}"); // 24 16 16
Console.WriteLine(Marshal.SizeOf<S1>());                                                // 24
// Смещения полей класса — через ObjectLayoutInspector:
// TypeLayout.PrintLayout<Mixed>();
```

IL не содержит смещений для классов (`.field public uint8 A` без `.pack`/offset) — их вычисляет runtime при загрузке типа. Для `Explicit` IL хранит `.field [0] public int32 I`.

## 6. Схема

```mermaid
flowchart LR
    REF["ref (в стеке/поле)"] --> MT
    subgraph OBJ["Объект Mixed в Gen0 (40 B)"]
        HDR["-8: ObjHeader (sync/hash/thin lock)"]
        MT["0: MethodTable*"]
        F1["+8: C object?"]
        F2["+16: B long"]
        F3["+24: D int | A byte | pad"]
    end
    MT --> MTD["MethodTable: BaseSize=40, GCDesc(+8..+16), vtable"]
    F1 --> OTHER["другой объект"]
```

## 7. Частые ошибки

- Считать размер объекта как сумму полей: забыты 16 байт header+MT, padding, ссылки на вложенные объекты.
- Ожидать, что порядок полей класса = порядок объявления (сериализаторы, `unsafe`-хаки на `Unsafe.As`).
- `Marshal.SizeOf` вместо `Unsafe.SizeOf` для расчёта managed буферов (и наоборот для interop).
- `[StructLayout(Sequential)]` struct со ссылками отдавать в native — не blittable, marshaller делает копию.
- Hot-счётчики разных потоков в одном объекте → false sharing; лечится padding до 64/128 байт (`[StructLayout(Explicit, Size = 128)]`) или отдельными объектами. См. [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]].

## 8. Применение в проектах

- **ASP.NET Core:** `IMemoryCache` с миллионом маленьких записей — overhead `CacheEntry` (десятки байт полей + header) часто больше самих данных; `MemoryCacheOptions.SizeLimit` считает *ваши* единицы, а не байты.
- **Микросервисы:** sizing контейнера: `dotnet-gcdump` → размер по типам показывает, что 60 % heap — `string` и `Dictionary`-entries; решение — интернирование, `FrozenDictionary`, struct-массивы.
- **Umbraco:** NuCache/кеш published content держит граф объектов на каждый узел и свойство; при 100k+ узлов это сотни МБ — layout объясняет, почему.

## 9. Практическое задание

1. Выполни [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02 — Object Header and MethodTable]].
2. Подключи NuGet `ObjectLayoutInspector`, напечатай layout `Mixed`, `S1`, `S2`, `string`, `List<int>`.
3. `dotnet-dump collect -p <pid>` → `dotnet-dump analyze` → `dumpheap -type Mixed` → `dumpobj <addr>`: сверить смещения полей и `Size`; `dumpmt -md <MT>` — BaseSize.
4. `GC.GetAllocatedBytesForCurrentThread()` до/после `new Mixed()` × 1 000 000 → убедиться в 40 B/объект.
5. Сравни `Unsafe.SizeOf` и `Marshal.SizeOf` для struct с `bool` и `char`.

## 10. Senior/Lead вопросы

- Почему ссылка указывает на MethodTable*, а не на header?
- Зачем минимальный размер объекта 24 байта?
- Почему runtime группирует ссылочные поля вместе (GCDesc)?
- Когда нужен `ExtendedLayout(CStruct)` вместо `Sequential`?

## 11. Официальные источники

- [BOTR — Type Loader / MethodTable](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-loader.md)
- [StructLayoutAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.structlayoutattribute)
- [ExtendedLayoutKind (.NET 11)](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.extendedlayoutkind)
- [InlineArrayAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.inlinearrayattribute)
- Konrad Kokosa, *Pro .NET Memory Management*, гл. 4 «.NET Type Internals».

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]] · [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference]]
- [[01 — CLR Architecture/Topics/object-header|Object Header]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую layout объекта, массива и строки по памяти.
- [ ] Проверил смещения в дампе и ObjectLayoutInspector.
- [ ] Считаю реальный объём кеша из N объектов.
- [ ] Знаю инструменты layout (.NET 8 InlineArray, .NET 11 ExtendedLayout).
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
