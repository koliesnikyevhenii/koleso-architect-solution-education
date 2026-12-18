---
title: "Type System"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Type System

> [!summary] Коротко
> Type system CoreCLR — это runtime-представление CTS: **type loader** лениво превращает metadata в структуры `MethodTable` (горячие данные: размер, vtable, интерфейсы), `EEClass` (холодные: поля, layout, metadata-ссылки), `MethodDesc` (методы) и `FieldDesc` (поля), а `TypeHandle` — универсальный указатель на тип. Здесь же решаются layout полей, загрузка статиков, проверки приведения (`castclass`/`isinst`) и уровни загрузки типов. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- **TypeHandle** — «имя типа в runtime»: обычно указатель на `MethodTable`; для особых типов (указатели, byref, function pointers) — на `TypeDesc` (раньше `TypeHandle` хранил тег в младшем бите ⚠️ деталь версии).
- **MethodTable** — один на каждый конкретный тип (включая каждую инстанциацию generic по value type), на него указывает каждый объект.
- **EEClass** — общая для всех инстанциаций, разделяющих код (например, `List<string>` и `List<object>`), содержит описания полей и metadata-токены.
- **`RuntimeTypeHandle` / `System.RuntimeType`** — managed-обёртки, через которые работает `typeof`, `GetType()` и reflection.
- **Class load levels**: `CLASS_LOAD_BEGIN` → … → `CLASS_LOAD_APPROXPARENTS` → `CLASS_LOAD_EXACTPARENTS` → `CLASS_DEPENDENCIES_LOADED` → `CLASS_LOADED`. Типы грузятся поэтапно, чтобы разрешать циклические зависимости (`class A : IComparable<A>`).

## 2. Зачем это нужно

- Понимать **стоимость первого обращения**: первая ссылка на тип = чтение metadata, построение MethodTable, разметка полей, возможно — загрузка сборки и запуск static ctor.
- Понимать, **как работают касты**: `is`/`as` = обход иерархии/таблицы интерфейсов + кеш `CastCache`.
- Объяснять `TypeLoadException`, `TypeInitializationException` (исключение в static ctor навсегда «ломает» тип в этом ALC).
- Production-симптом: медленные первые запросы после деплоя (cold path) и рост памяти «Loader heap» при генерации множества generic-инстанциаций.

## 3. Как работает под капотом

**Загрузка типа** (`ClassLoader::LoadTypeHandleForTypeKey` → `MethodTableBuilder`):
1. Загрузить родителя и интерфейсы (approximate, затем exact).
2. Разместить поля: instance-поля упорядочиваются по **авто-layout** (для классов CoreCLR группирует по размеру: сначала ссылки на объекты, потом 8/4/2/1-байтовые поля — чтобы GC быстро сканировал ссылки одним блоком), для `struct` по умолчанию `LayoutKind.Sequential`, но если в struct есть ссылки — runtime может переупорядочить ⚠️ (managed layout ≠ marshalled layout).
3. Построить vtable: унаследованные слоты родителя + новые виртуальные методы + переопределения на месте родительского слота (см. [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]]).
4. Построить interface map, вычислить `BaseSize`, флаги (`ContainsGCPointers`, `HasFinalizer`, `IsValueType`…), `GCDesc` (описание, где в объекте ссылки).
5. Аллоцировать всё в **loader heap** соответствующего `LoaderAllocator` (Default — живёт вечно, collectible ALC — выгружается).

**Статики**: хранятся вне объекта — для примитивов в «non-GC statics» блоке, для ссылок — в объектном массиве/GC-хипе (в .NET 8 статики переработаны: прямой доступ к адресу без helper-вызова после инициализации класса ⚠️). Static ctor (`.cctor`) запускается: с `beforefieldinit` — «в любой момент до первого доступа к статическому полю» (JIT может выполнить раньше и убрать проверки), без него — точно перед первым обращением к любому члену.

**Касты**: `castclass`/`isinst` вызывают helper'ы (`CastHelpers` в CoreLib, managed с .NET 5) — быстрые пути для точного совпадения MethodTable и для sealed-классов (JIT инлайнит сравнение указателя), затем обход родителей, затем interface map, затем глобальный `CastCache` (хеш-таблица пар (источник, цель) → результат) для variance и сложных случаев.

## 4. История и сравнение платформ

- .NET Framework и CoreCLR унаследовали одну архитектуру `MethodTable`/`EEClass`.
- **.NET 5**: cast helpers переписаны на C# (`CastHelpers.cs`), JIT лучше инлайнит проверки.
- **.NET 7**: static abstract interface members, generic math — новые сценарии разрешения типов.
- **.NET 8**: переработка статиков ⚠️; `[UnsafeAccessor]` — доступ к приватным членам без reflection.
- **.NET 9/10**: object stack allocation (escape analysis) для небольших объектов — тип известен, но объект может не попасть в heap ⚠️ ограничения версии в [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]].
- **.NET 11**: `Activator.CreateInstance<T>()` даёт JIT точный тип результата → девиртуализация последующих вызовов.
- **NativeAOT**: тот же дизайн, но MethodTables строятся **при компиляции** и лежат в бинаре; type loader в runtime есть только для generic-инстанциаций, не предсказанных компилятором (с ограничениями).

## 5. Пример C# / IL

```csharp
class Order { public byte Flag; public long Id; public string? Name; public int Qty; }

static class Config
{
    public static readonly int Limit = ReadLimit();        // beforefieldinit
    static int ReadLimit() { Console.WriteLine("cctor"); return 10; }
}

Console.WriteLine("start");
var o = new Order();
Console.WriteLine(o is IDisposable);  // isinst → CastHelpers
Console.WriteLine(Config.Limit);
```

В WinDbg/`dotnet-dump` с SOS:
```
> dumpheap -type Order -stat
> dumpobj <addr>       # поля и их Offset — Name (ссылка) окажется первым
> dumpmt -md <MT>      # BaseSize, ComponentSize, Slots in VTable, список MethodDesc
> dumpclass <EEClass>  # NumInstanceFields, NumStaticFields, ClassLoader
```

Ожидаемое наблюдение: offset поля `Name` = 8 (сразу после MethodTable-указателя), затем `Id` (16), `Qty` (24), `Flag` (28) — порядок не как в исходнике; `BaseSize = 40` на x64 (⚠️ сверь на своей машине). «cctor» может напечататься раньше «start» или позже — `beforefieldinit` не гарантирует момент.

## 6. Схема

```mermaid
flowchart LR
    MD["Metadata<br/>TypeDef + Fields + Methods"] --> TL["Type loader<br/>MethodTableBuilder"]
    TL --> MT["MethodTable (hot)<br/>BaseSize, flags, vtable, interface map"]
    TL --> EC["EEClass (cold)<br/>FieldDescs, layout, tokens"]
    TL --> MDs["MethodDescs"]
    MT --> EC
    MT --> MDs
    TL --> LH["Loader heap<br/>(LoaderAllocator per ALC)"]
    OBJ["Объект в GC heap"] -->|header + MT*| MT
    RT["System.RuntimeType<br/>typeof / GetType()"] --> MT
```

## 7. Частые ошибки

- Рассчитывать на порядок полей класса (для interop/`Unsafe` используй `[StructLayout(Sequential/Explicit)]` и `struct`).
- Тяжёлая логика или I/O в static ctor: исключение = `TypeInitializationException` до перезапуска процесса.
- Полагаться на порядок выполнения static ctor с `beforefieldinit`.
- Измерять «стоимость каста» без учёта, что для sealed-типа это одно сравнение указателя.
- Путать `Type` из разных ALC — одинаковое имя ≠ один тип.

## 8. Применение в проектах

- **ASP.NET Core:** cold start = массовая загрузка типов (контроллеры, DI-граф, сериализаторы). ReadyToRun снижает JIT, но не type loading; source generators уменьшают reflection-работу.
- **Микросервисы:** `sealed` по умолчанию для внутренних классов — дешевле касты и девиртуализация (CA1852 analyzer).
- **Umbraco:** ModelsBuilder генерирует сотни типов моделей; первая отрисовка страницы каждого document type платит за их загрузку. Static ctor в composers — частый источник `TypeInitializationException` при старте.

> [!tip] Архитектору
> «Запечатывай по умолчанию, держи static ctor тривиальным, не завязывайся на layout классов» — три правила type system, которые стоит закрепить в coding guidelines и analyzers.

## 9. Практическое задание

1. Запусти пример, сними дамп `dotnet-dump collect -p <pid>` (добавь `Console.ReadLine()`), выполни команды SOS из п. 5.
2. Проверь offsets полей `Order` и `BaseSize`, сравни с `Unsafe.SizeOf` для аналогичного struct.
3. Убери `beforefieldinit` (добавь явный пустой `static Config() {}`) и сравни порядок вывода и JIT-asm (`DOTNET_JitDisasm=Main`): появится вызов helper'а инициализации класса.
4. Сделай [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02 — Object Header and MethodTable]].

## 10. Senior/Lead вопросы

- Чем MethodTable отличается от EEClass и зачем их разделили?
- Почему CoreCLR переупорядочивает поля классов?
- Что гарантирует и не гарантирует `beforefieldinit`?
- Как работает `CastCache` и когда каст становится дорогим (variance, интерфейсы generic)?

## 11. Официальные источники

- [BOTR — Type System Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-system.md)
- [BOTR — Type Loader Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-loader.md)
- [Static constructors (C# guide)](https://learn.microsoft.com/en-us/dotnet/csharp/programming-guide/classes-and-structs/static-constructors)
- [SOS debugging extension](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/sos-debugging-extension)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]] · [[01 — CLR Architecture/Topics/cts-and-cls|CTS and CLS]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
