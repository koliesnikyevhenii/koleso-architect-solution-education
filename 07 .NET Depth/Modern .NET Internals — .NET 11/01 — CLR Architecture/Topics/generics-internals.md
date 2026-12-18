---
title: "Generics Internals"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Generics Internals

> [!summary] Коротко
> Generics в .NET **реифицированы**: тип `List<int>` существует в runtime (свой MethodTable, `typeof(List<int>)`), в отличие от type erasure в Java. CoreCLR компилирует код generic'а по стратегии **«специализация для value types, общий код для reference types»**: `List<int>` и `List<long>` получают отдельный машинный код, а `List<string>`, `List<object>` — один общий код `List<__Canon>`, который в нужных местах делает **runtime lookup** через generic dictionary. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- **Open type** `List<T>` (metadata `TypeDef` с `GenericParam`) vs **closed/instantiated** `List<int>` (metadata `TypeSpec` с сигнатурой `GENERICINST`).
- **Canonical form**: для shared-кода все reference-аргументы заменяются на `System.__Canon`. `Dictionary<string, int>` → канонический `Dictionary<__Canon, int>`.
- **Generic dictionary** — таблица, привязанная к конкретной инстанциации (в MT для generic-типов, в `InstantiatedMethodDesc` для generic-методов), где лежат разрешённые по требованию handles: `typeof(T)`, MT для `new T[]`, MethodDesc для вызова `T.Method()`, статические поля `Foo<T>.s_cache` и т. д.
- **Generic context** — скрытый параметр shared-кода: `this` (для методов generic-класса — MT берётся из объекта), или явный `MethodDesc*`/`MethodTable*` аргумент (для generic-методов и статических методов generic-типов).

## 2. Зачем это нужно

- Понимать, почему **`where T : struct` + `TComparer : struct, IComparer<T>`** даёт код без виртуальных вызовов и boxing — JIT специализирует его.
- Понимать **цену** shared-кода: `typeof(T)`, `new T()`, `T[]`, статики `Cache<T>` в shared-коде — это поход в словарь (иногда — медленный helper при первом обращении).
- Понимать **рост памяти/JIT-времени**: каждая value-type инстанциация = отдельный JIT + свой MT. Генерация тысяч `Handler<SomeStruct_N>` раздувает loader heap и startup.
- NativeAOT: все инстанциации должны быть известны при компиляции — отсюда ограничения `MakeGenericType` и предупреждения AOT.

## 3. Как работает под капотом

1. **Загрузка инстанциации**: при первом использовании `List<int>` type loader создаёт MT для неё (с собственными статиками и словарём); EEClass и, для ссылочных аргументов, код — общие с каноническим типом.
2. **JIT**: при компиляции метода `List<T>.Add` для `T=int` JIT получает точный тип и генерирует специализированный код (`T` подставлен, `default(T)`, `sizeof(T)`, `EqualityComparer<T>.Default` — константы/интринсики, мёртвые ветки `if (typeof(T) == typeof(int))` удаляются). Для `T=__Canon` генерируется один общий код.
3. **Runtime lookup** в shared-коде: JIT вставляет последовательность «взять generic context → загрузить словарь → взять слот N → если null, вызвать helper `JIT_GenericHandle`, который разрешит и запишет слот». После заполнения слота lookup — 2–3 загрузки. Словари могут **расширяться** (dynamic dictionary expansion), если инстанциация потребовала больше слотов, чем было выделено ⚠️ деталь версии.
4. **Generic virtual methods** (`virtual void M<T>()`) не помещаются в vtable (бесконечное число инстанциаций) — диспетчеризация через runtime lookup с хеш-кешем; .NET 11 JIT умеет их девиртуализировать, если тип известен.
5. **Constraints**: `where T : class/struct/new()/unmanaged/IFoo`, с C# 13 — `allows ref struct`. `constrained.` префикс IL позволяет вызывать методы интерфейса на `T` без boxing.
6. **Static abstract members** (.NET 7): `T.Parse(...)` в generic math — в специализированном коде прямой вызов, в shared — lookup.

## 4. История и сравнение платформ

| | .NET (CoreCLR) | Java | C++ templates | Go |
|---|---|---|---|---|
| Модель | реифицированные, shared для ref + специализация для value | type erasure | полная мономорфизация при компиляции | GC-shape stenciling + словари |
| `typeof(T)` в runtime | да | нет | n/a | частично |
| Примитивы без boxing | да | нет (до Valhalla) | да | да |

- **.NET 2.0 (2005)**: generics в CLR — дизайн Don Syme и Andrew Kennedy (MSR).
- **.NET Core 2.x+**: агрессивная специализация `EqualityComparer<T>.Default`, `typeof(T) == typeof(X)` как JIT-константы.
- **.NET 7**: static abstract — generic math.
- **.NET 8**: `[UnsafeAccessor]`, улучшения shared generics lookups.
- **.NET 9**: `allows ref struct` — `Span<T>` можно передавать как generic-аргумент в соответствующие API.
- **.NET 11**: девиртуализация GVM; R2R-образы содержат специализированные `Comparer<T>.Default`/`EqualityComparer<T>.Default` (раньше R2R откатывался на JIT, до 20x быстрее для коллекций на старте).
- **NativeAOT**: ILC вычисляет граф инстанциаций; `MakeGenericType` с value-типом, неизвестным при компиляции, — ошибка/предупреждение IL3050.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

static class Box<T> { public static int Count; }

[MethodImpl(MethodImplOptions.NoInlining)]
static bool IsInt<T>() => typeof(T) == typeof(int);     // константа в специализированном коде

[MethodImpl(MethodImplOptions.NoInlining)]
static T[] Make<T>(int n) { Box<T>.Count++; return new T[n]; }   // в shared-коде: lookup MT массива + статик

Console.WriteLine(IsInt<int>());
Console.WriteLine(IsInt<string>());
Make<int>(1); Make<long>(1); Make<string>(1); Make<object>(1);
```

```
DOTNET_JitDisasm="IsInt Make" DOTNET_JitStdOutFile=asm.txt dotnet run -c Release
; IsInt[int]           → mov eax, 1 ; ret
; IsInt[System.__Canon] → сравнение handle из generic context с MT int
; Make[int], Make[long] → два разных тела
; Make[System.__Canon]  → одно тело для string и object, с вызовом CORINFO_HELP_RUNTIMEHANDLE_METHOD ⚠️ имя helper'а
```

Ожидаемое наблюдение: 3 тела `Make` (int, long, __Canon), а не 4; в канонической версии видна загрузка из словаря.

## 6. Схема

```mermaid
flowchart LR
    G["List&lt;T&gt; (IL, один раз)"] --> I1["List&lt;int&gt;<br/>MT + свой код"]
    G --> I2["List&lt;long&gt;<br/>MT + свой код"]
    G --> I3["List&lt;string&gt;<br/>свой MT"]
    G --> I4["List&lt;object&gt;<br/>свой MT"]
    I3 --> C["Общий код List&lt;__Canon&gt;"]
    I4 --> C
    C -->|generic context| D["Generic dictionary<br/>typeof(T), T[] MT, statics"]
```

## 7. Частые ошибки

- Думать, что `List<string>` и `List<object>` — один тип (код общий, типы разные; статики `Box<string>` и `Box<object>` разные).
- Использовать `object`/интерфейс там, где нужен `T` + `struct`-constraint — получаешь boxing.
- Массово генерировать value-type инстанциации через `MakeGenericType` — JIT и память растут, в AOT ломается.
- Переоценивать цену shared-lookup: после первого вызова это пара загрузок; профилируй, прежде чем «специализировать вручную».
- Ловушка static-полей в generic-типе: `Cache<T>.Instance` — по экземпляру на каждый `T`, это и фича (type-keyed cache), и утечка, если `T` создаётся динамически.

## 8. Применение в проектах

- **ASP.NET Core:** `ILogger<T>`, `IOptions<T>`, `IRepository<T>` — инстанциации по ссылочным типам, код общий, дешево. Generic static cache (`static class JsonCache<T>`) — быстрый type-keyed кеш без словаря.
- **Микросервисы:** `IRequestHandler<TRequest, TResponse>` (MediatR-подобные) — сотни инстанциаций; для NativeAOT нужны source generators вместо открытых generic-регистраций и `MakeGenericType`.
- **Umbraco:** `IPublishedContent.Value<T>()` — generic-метод с конвертацией; DI-регистрации `IUmbracoBuilder` используют открытые generics — оценивай совместимость с trimming, если когда-нибудь понадобится.

> [!tip] Архитектору
> Generics — это выбор между «одна реализация, общий код» и «специализация под value type». Для библиотек общего пользования и hot path закладывай `struct`-стратегии; для бизнес-кода — простые generic-интерфейсы, их цена несущественна. Для NativeAOT избегай runtime-конструирования generic-типов.

## 9. Практическое задание

1. Запусти пример из п. 5 с `DOTNET_JitDisasm`; подсчитай тела `Make`.
2. Benchmark: `List<int>.Contains` vs `List<object>` с boxed int vs свой `Find<T, TComparer>(…) where TComparer : struct, IEqualityComparer<T>`.
3. В дампе: `dumpmt` для `List<string>` и `List<object>` — разные MT, но один EEClass/canonical MT.
4. Опубликуй с `PublishAot=true` код с `typeof(List<>).MakeGenericType(someStructType)` — изучи предупреждение IL3050.

## 10. Senior/Lead вопросы

- Почему ссылочные инстанциации могут делить код, а value-type — нет?
- Что такое generic dictionary и когда он заполняется?
- Почему GVM нельзя положить в vtable?
- Чем generics .NET выгоднее type erasure Java для производительности?

## 11. Официальные источники

- [BOTR — Shared Generics Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/shared-generics.md)
- [Generics in .NET](https://learn.microsoft.com/en-us/dotnet/standard/generics/)
- [Design and Implementation of Generics for the .NET CLR (Kennedy & Syme)](https://www.microsoft.com/en-us/research/publication/design-and-implementation-of-generics-for-the-net-common-language-runtime/)
- [What's new in .NET 11 runtime — GVM devirtualization, R2R comparers](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]]
- [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]] · [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/06 — Reflection vs Compiled Delegates|Generic bridge — практический урок]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
