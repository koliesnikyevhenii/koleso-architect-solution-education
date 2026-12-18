---
title: "MethodTable"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# MethodTable

> [!summary] Коротко
> `MethodTable` (MT) — центральная runtime-структура типа в CoreCLR: на неё указывает **первое слово каждого объекта**, по ней GC узнаёт размер и расположение ссылок, JIT/VM — vtable для виртуальных вызовов, cast helpers — иерархию и интерфейсы. Это implementation detail CoreCLR/NativeAOT (в NativeAOT аналог тоже называется `MethodTable`, ранее `EEType`), а не гарантия CLI. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

Упрощённое содержимое MT (x64, .NET 8–11; точный набор полей меняется):

| Поле | Смысл |
|---|---|
| `m_dwFlags` (low: `ComponentSize`) | размер элемента для массивов/строк, флаги: `HasComponentSize`, `ContainsGCPointers`, `HasFinalizer`, `IsInterface`, `Category_ValueType`, `HasTypeEquivalence`… |
| `m_BaseSize` | базовый размер экземпляра в байтах, **включая** header и MT-указатель (min 24 на x64) |
| `m_wFlags2`, `m_wToken` | доп. флаги, RID TypeDef-токена |
| `m_wNumVirtuals`, `m_wNumInterfaces` | число виртуальных слотов и интерфейсов |
| `m_pParentMethodTable` | родитель (для иерархии и кастов) |
| `m_pModule` | модуль, где объявлен тип |
| `m_pWriteableData` | изменяемые данные (флаги загрузки, cached `RuntimeType`) |
| `m_pEEClass` / `m_pCanonMT` | ссылка на EEClass или на канонический MT (union) |
| `m_pPerInstInfo` | для generics — словарь инстанциации |
| `m_pInterfaceMap` | массив реализованных интерфейсов |
| **vtable** (chunks) | указатели на код виртуальных и не-виртуальных методов типа (через indirection chunks) |
| `GCDesc` | **перед** MT в памяти (отрицательные смещения): серии «смещение + количество ссылок» для GC |

## 2. Зачем это нужно

- Объясняет **накладные расходы объекта**: каждые 8 байт MT-указателя + 8 байт header.
- Объясняет **виртуальный вызов** (MT → vtable slot → код), **касты** (сравнение MT-указателей), **`GetType()`** (MT → cached `RuntimeType`), **`GC`** (MT → `GCDesc`, `BaseSize`, `ComponentSize`).
- Нужен для чтения дампов: `!dumpmt`, `!dumpheap -stat` группирует объекты именно по MT.
- Production-кейс: в `dumpheap -stat` 2 млн объектов с одним MT `System.String` — прямой путь к утечке/кешу.

## 3. Как работает под капотом

- **Создание**: `MethodTableBuilder` при загрузке типа (см. [[01 — CLR Architecture/Topics/type-system|Type System]]). MT аллоцируется в loader heap `LoaderAllocator`'а и живёт, пока жив ALC.
- **Аллокация объекта**: `newobj` → JIT вызывает allocation helper (`JIT_New` или быстрый `JIT_TrialAllocSFastMP_InlineGetThread` ⚠️ имена helper'ов меняются), который берёт `BaseSize` из MT, сдвигает указатель в thread allocation context, записывает MT-указатель по адресу объекта. Header обнулён.
- **Массивы и строки**: размер = `BaseSize + length * ComponentSize`. У `string` `ComponentSize = 2`.
- **Value types**: у struct тоже есть MT (используется для boxed-формы, для generic-словарей и reflection), но **неупакованный** struct MT-указателя в себе не содержит.
- **Generic-инстанциации**: каждая инстанциация (`List<int>`, `List<long>`, `List<string>`) имеет свой MT; ссылочные инстанциации делят **канонический** код и EEClass (`List<__Canon>`), но MT у каждой свой — объект `List<string>` честно отвечает `GetType() == typeof(List<string>)`.
- **Vtable layout**: слоты родителя идут первыми в том же порядке → переопределение = тот же номер слота. Поэтому виртуальный вызов — это `mov rax,[obj]; mov rax,[rax+chunkOffset]; call [rax+slotOffset]` — две-три загрузки и косвенный вызов.
- **Указатели на код в vtable** сначала ведут на **precode/stub**; после JIT-компиляции (или tier-up) слот бэкпатчится на новый код (см. [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]]).

## 4. История и сравнение платформ

- .NET Framework: та же идея; vtable был плоским, в CoreCLR разбит на chunks для совместного использования между generic-инстанциациями ⚠️.
- **.NET Core 2.x+**: «relative pointers» в некоторых структурах для R2R ⚠️.
- **.NET 9–10**: `MethodTable` частично доступен managed-коду CoreLib (`RuntimeHelpers.GetMethodTable`, структура `MethodTable` в C# для cast helpers и `GetHashCode` — ⚠️ internal API, не использовать в приложениях).
- **NativeAOT**: `MethodTable` генерируется компилятором (ILC) как статические данные в бинаре — нет loader heap и построения в runtime.
- **Mono**: аналог — `MonoVTable` + `MonoClass`, другая раскладка.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

object a = new Base();
object b = new Derived();
object s = "hello";
int[] arr = new int[10];

Console.WriteLine(typeof(Base).TypeHandle.Value.ToString("X"));  // адрес MethodTable
Console.WriteLine(Type.GetTypeHandle(b).Value.ToString("X"));
unsafe
{
    // Первое слово объекта == MT* (деталь CoreCLR x64, только для обучения!)
    nint mt = **(nint**)Unsafe.AsPointer(ref b);
    Console.WriteLine(mt.ToString("X"));
}
Console.ReadLine(); // для dotnet-dump

class Base { public virtual void M() { } public long X; }
class Derived : Base { public override void M() { } public object? Ref; }
```

```
> dumpmt -md <MT Derived>
EEClass:        ...
BaseSize:       0x20            # 32 = header 8 + MT 8 + long 8 + ref 8
ComponentSize:  0x0
Number of IFaces in IFaceMap: 0
Slots in VTable: 5              # 4 от System.Object + M
--------------------------------------
MethodDesc Table
   Entry       MethodDesc    JIT Name
   ...          ...         TIER0 Derived.M()
```

Ожидаемое наблюдение: значение `TypeHandle.Value` совпадает с первым словом объекта и с MT в `dumpobj`. ⚠️ Точные числа слотов/размеров — для x64 .NET 11.

## 6. Схема

```mermaid
flowchart LR
    subgraph Obj["Объект в GC heap"]
      H["-8: Object header<br/>(sync block idx / hash / thin lock)"]
      P["0: MethodTable*"]
      F["+8: поля"]
    end
    P --> MT
    subgraph MT["MethodTable (loader heap)"]
      G["GCDesc (отриц. смещения)"]
      B["BaseSize, flags, ComponentSize"]
      PA["Parent MT*"]
      IM["Interface map"]
      VT["VTable chunks → код/precode"]
      EC["EEClass* / Canon MT*"]
    end
    VT --> CODE["JIT-код / stub"]
```

## 7. Частые ошибки

- Считать, что struct «содержит» MT — только boxed-форма.
- Писать production-код, читающий MT через `Unsafe` — layout меняется между версиями и в NativeAOT.
- Думать, что `List<string>` и `List<object>` — один MT (код общий, MT разные).
- Путать `MethodTable` и `Type`: `Type` (`RuntimeType`) — managed-объект, созданный по требованию и закешированный в writeable data MT.

## 8. Применение в проектах

- **ASP.NET Core:** анализ памяти (`dotnet-gcdump`, `dumpheap -stat`) всегда группирует по MT — умение читать эту таблицу = умение найти, какие DTO/строки/буферы съели heap.
- **Микросервисы:** большое количество мелких объектов = 16 байт overhead на каждый; для высоконагруженных потоков событий структуры данных с массивами struct'ов экономят память и время GC.
- **Umbraco:** `IPublishedContent`-граф и кеш NuCache/HybridCache ⚠️ (в зависимости от версии) — миллионы мелких объектов в больших сайтах; `dumpheap -stat` покажет, какие типы доминируют.

> [!tip] Архитектору
> MT-указатель + header = 16 байт на объект на x64. Для моделей с миллионами экземпляров (кеши, in-memory индексы) это закладывается в sizing и обосновывает выбор struct/массивов/пулов.

## 9. Практическое задание

1. Запусти пример, `dotnet-dump collect -p <pid>`, `dotnet-dump analyze <file>`.
2. `dumpheap -type Derived` → `dumpobj <addr>` → `dumpmt -md <MT>`; сравни MT с выводом программы.
3. `dumpmt` для `System.String` и `System.Int32[]` — найди `ComponentSize` (2 и 4).
4. Вызови `b.M()` 50+ раз с паузой и снова `dumpmt -md` — увидишь смену уровня (`TIER0` → `TIER1`) у MethodDesc.
5. Сделай [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02]].

## 10. Senior/Lead вопросы

- Что GC берёт из MethodTable при mark и compact?
- Почему у `List<string>` свой MT, если код общий с `List<object>`?
- Как виртуальный вызов использует MT и почему override не меняет номер слота?
- Чем MT в NativeAOT отличается от CoreCLR по происхождению?

## 11. Официальные источники

- [BOTR — Type System Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-system.md)
- [BOTR — Method Descriptor (vtable/precode context)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/method-descriptor.md)
- [runtime/src/coreclr/vm/methodtable.h](https://github.com/dotnet/runtime/blob/main/src/coreclr/vm/methodtable.h)
- [SOS: dumpmt, dumpobj, dumpheap](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/sos-debugging-extension)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/object-header|Object Header]] · [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
