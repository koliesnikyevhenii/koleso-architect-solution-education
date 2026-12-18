---
title: "CTS and CLS"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CTS and CLS

> [!summary] Коротко
> **CTS** (Common Type System, ECMA-335 Partition I) — общая модель типов, которую понимает runtime: value/reference types, классы, интерфейсы, делегаты, перечисления, массивы, указатели, generics, правила наследования, видимости и идентичности. **CLS** (Common Language Specification) — подмножество CTS, которое «гарантированно понимают все .NET-языки» (C#, F#, VB). CTS — контракт runtime, CLS — контракт публичного API библиотек. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

**CTS** определяет:
- Две категории типов: **value types** (наследуют `System.ValueType`/`System.Enum`, копируются по значению, могут жить inline в других объектах или на стеке) и **reference types** (объекты в GC heap, доступ через ссылку).
- Виды типов: class, interface, struct, enum, delegate (класс, наследующий `MulticastDelegate`), array (`T[]`, многомерные `T[,]`), pointer (`T*`), managed pointer (`ref T`, `&`), function pointer (`delegate*`).
- Члены: поля, методы, свойства и события (последние — лишь metadata, группирующая методы `get_`/`set_`/`add_`/`remove_`), вложенные типы.
- Видимость: `public`, `assembly` (internal), `family` (protected), `famandassem` (private protected), `famorassem` (protected internal), `private`.
- Правила: одиночное наследование реализации, множественное — интерфейсов; boxing value type'ов; generics с constraints; variance (`in`/`out`) только для интерфейсов и делегатов.

**CLS** — набор из ~48 правил, например: имена не должны различаться только регистром; не использовать беззнаковые типы (`uint`, `ulong`) в публичном API (VB исторически их не поддерживал); никаких указателей в публичных сигнатурах; массивы — с нижней границей 0.

## 2. Зачем это нужно

- CTS объясняет, **почему** в C# есть ограничения, которых нет в синтаксисе других языков: нельзя наследовать struct, у `enum` есть underlying type, `ref struct` не может реализовать интерфейс в боксируемом контексте и т. д.
- CLS важен при публикации библиотек для F#/VB/PowerShell и при генерации SDK.
- Понимание, что `string`, `int`, `object` — просто алиасы CTS-типов `System.String`, `System.Int32`, `System.Object`.
- Production-кейс: публичный NuGet-пакет команды, который неудобно использовать из F# или PowerShell, — нарушены CLS-правила.

## 3. Как работает под капотом

- CTS отражён в **metadata**: `TypeDef.Flags` (`Interface`, `Sealed`, `Abstract`, `SequentialLayout`/`ExplicitLayout`, `BeforeFieldInit`), базовый тип (`Extends`), `InterfaceImpl`. Type loader читает их и строит `MethodTable` (см. [[01 — CLR Architecture/Topics/methodtable|MethodTable]]).
- Встроенные примитивы кодируются в сигнатурах специальными `ELEMENT_TYPE_*` (`I4`, `STRING`, `OBJECT`, `VALUETYPE`, `CLASS`, `GENERICINST`, `BYREF`, `PTR`, `FNPTR`).
- Value type определяется наследованием от `System.ValueType`; runtime сам генерирует для него **boxed form** (MethodTable с заголовком объекта) — отдельного «boxed-типа» в metadata нет.
- Enum — value type с одним instance-полем `value__`.
- Delegate — класс, методы `Invoke`/`BeginInvoke`/`EndInvoke` помечены `runtime managed` — их тела предоставляет runtime (стабы).
- **CLS** проверяет только компилятор: `[assembly: CLSCompliant(true)]` заставляет Roslyn выдавать предупреждения CS3001–CS3027 для публичных членов. Runtime CLS не знает.

## 4. История и сравнение платформ

- CTS/CLS заложены в .NET 1.0 (2002) ради многоязычности (C#, VB.NET, J#, Managed C++).
- **.NET 2.0**: generics в CTS (в отличие от Java — с поддержкой на уровне runtime, без type erasure).
- **.NET Core 3.0 / C# 8**: default interface methods — расширение CTS (интерфейсы с реализацией).
- **.NET 7 / C# 11**: static abstract members in interfaces, `ref` fields (в `ref struct`).
- **.NET 9 / C# 13**: `allows ref struct` anti-constraint для generics.
- **.NET 10–11**: заметных изменений модели CTS не заявлено ⚠️; C# 14 extension members — языковая фича, компилируемая в обычные static-методы + metadata ⚠️.
- CLS сегодня практически «заморожен» и менее актуален: F# поддерживает `uint`, VB — тоже; но правило о регистре имён по-прежнему важно.

## 5. Пример C# / IL

```csharp
[assembly: CLSCompliant(true)]

public class Api
{
    public uint Count;                 // CS3003: тип не CLS-compliant
    public void Process(int value) { }
    public void process(int value) { } // CS3005: различие только регистром
    public unsafe void Raw(byte* p) { } // CS3001
}

public enum Color : byte { Red, Green } // IL: .class sealed ... extends System.Enum { .field public specialname rtspecialname uint8 value__ }
public delegate int Op(int a, int b);   // IL: extends System.MulticastDelegate, Invoke — runtime managed
```

Ожидаемое наблюдение: предупреждения CS3001/CS3003/CS3005 при сборке; в ILSpy (IL view) — поле `value__` у enum и пустые `runtime managed` методы у делегата.

## 6. Схема

```mermaid
flowchart TB
    CTS["CTS — все типы, которые понимает runtime"]
    CTS --> VT["Value types<br/>struct, enum, primitives"]
    CTS --> RT["Reference types<br/>class, interface, delegate, array, string"]
    CTS --> PT["Pointers<br/>T*, ref T, delegate*"]
    CLS["CLS — подмножество для публичного API"]
    CTS -.ограничение.-> CLS
    CLS --> L["C# · F# · VB · PowerShell"]
```

## 7. Частые ошибки

- Говорить «value types живут на стеке» — они живут там, где их контейнер: поле класса — в heap, элемент массива — в heap, локал — в регистре/стеке.
- Путать CLS-compliance с runtime-совместимостью: non-CLS сборка прекрасно грузится.
- Делать публичный API с перегрузками, различающимися только `ref`/`out` или регистром — плохо для других языков.
- Думать, что свойства/события — отдельные сущности runtime: это методы + metadata-обвязка.

## 8. Применение в проектах

- **ASP.NET Core:** DTO как `record class` vs `record struct` — решение CTS-уровня (копирование, boxing при передаче через `object`, nullability).
- **Микросервисы:** общие контрактные NuGet-пакеты — придерживайся CLS-friendly публичного API, если их используют из F#/PowerShell-скриптов DevOps.
- **Umbraco:** property value converters возвращают `object` → value types боксируются; Umbraco API в целом CLS-совместим, но собственные extension-пакеты стоит помечать `CLSCompliant` только если реально проверяешь.

> [!tip] Архитектору
> CTS определяет «стоимость» модели домена: выбор struct vs class, интерфейсы над value types (boxing), generics vs `object` — это решения о памяти и копировании, которые трудно поменять после публикации API.

## 9. Практическое задание

1. Собери пример из п. 5 и получи CLS-предупреждения.
2. Открой сборку в ILSpy (IL view) и найди `value__`, `runtime managed`, флаги `sealed`, `beforefieldinit`.
3. В SharpLab сравни IL для `record class Point(int X, int Y)` и `record struct Point(int X, int Y)`: какие методы сгенерированы, где `box`.
4. Ответь письменно: почему enum нельзя наследовать и почему у делегата нет тела `Invoke`.

## 10. Senior/Lead вопросы

- Чем generics в .NET отличаются от Java на уровне CTS?
- Что такое `beforefieldinit` и как он влияет на статические конструкторы?
- Когда CLS-compliance всё ещё имеет значение?
- Какие расширения CTS появились в .NET Core 3.0–.NET 9?

## 11. Официальные источники

- [Common Type System](https://learn.microsoft.com/en-us/dotnet/standard/base-types/common-type-system)
- [Language independence and CLS](https://learn.microsoft.com/en-us/dotnet/standard/language-independence)
- [ECMA-335, Partition I — Concepts and Architecture](https://ecma-international.org/publications-and-standards/standards/ecma-335/)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/type-system|Type System]]
- [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference Types]] · [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
