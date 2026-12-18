---
title: "Boxing and Unboxing"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Boxing and Unboxing

> [!summary] Коротко
> **Boxing** — превращение значения value type в объект GC heap: аллокация `header + MethodTable* + копия полей`. **Unboxing** — проверка типа и получение указателя на данные внутри box (плюс копия при чтении). Цена — аллокация, копия и GC-давление; опасность — потерянные изменения (мутируется копия). В .NET 9+ JIT может разместить box на стеке, а в C# 15 появился новый источник boxing — `union`. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Boxing — главный «невидимый» источник аллокаций в логировании, метриках, `object`-API и словарях с `object`-значениями. На уровне дизайна библиотек: generic API (`T`, `where T : struct, IFoo`) вместо `object`, source-generated logging, `IEquatable<T>` на всех struct-ключах.

## 1. Что это такое

```csharp
int i = 42;
object o = i;        // box:   новый объект System.Int32 в heap, внутри копия 42
int j = (int)o;      // unbox: проверка «o — boxed Int32?», затем копия значения
```

Контракт ECMA-335: `box T` создаёт объект, тип которого — boxed-форма `T`; `unbox T` возвращает *managed pointer* (`T&`) на данные внутри объекта; `unbox.any T` = `unbox` + `ldobj` (или `castclass` для reference T). Unboxing в «не тот» тип → `InvalidCastException` (нельзя распаковать boxed `int` в `long`).

## 2. Зачем это нужно

- Объяснить аллокации в профиле, когда в коде нет `new`: `string.Format("{0}", id)`, `params object[]`, `ArrayList`, `Hashtable`, `IComparable` без generic, `Enum.ToString()`, LINQ над `IEnumerable` (non-generic), `ILogger.LogInformation("{Id}", id)` без source-gen.
- Понять баги: изменение struct через интерфейс меняет **копию в box**, а не исходную переменную.
- Решить, нужен ли struct вообще: если значение почти всегда используется как `object`/интерфейс — это класс в маскировке, только дороже.

## 3. Как работает под капотом

**Box.** JIT для `box` вызывает helper (`CORINFO_HELP_BOX` / `CORINFO_HELP_NEWSFAST` + копия) — та же bump-pointer аллокация в Gen0 с MethodTable boxed-типа; размер = 16 байт (header+MT на x64) + размер struct, выровненный до 8, минимум 24 байта. `box int` = 24 байта. Если struct содержит ссылки — копия идёт через GC-aware копирование (с write barriers/`CORINFO_HELP_ASSIGN_STRUCT` ⚠️ helper зависит от версии).

**Unbox.** Сравнение `o->MethodTable == MT(T)` (для enum допускается underlying-тип и наоборот), затем указатель `o + 8`. Сам `unbox` не аллоцирует — дешёвый.

**`Nullable<T>`** боксится особо: `HasValue == false` → `null`, иначе боксится **T**, а не `Nullable<T>`. Распаковать можно и в `T`, и в `T?`.

**Как JIT избегает boxing:**
- **`constrained.` prefix**: в generic-коде `t.ToString()`/`t.Equals()` на `T : struct` вызывается напрямую, без box (для специализированного value-type инстанса).
- **Intrinsics**: `Enum.HasFlag` (с .NET Core 2.1), `typeof(T) == typeof(int)`, `box` + `isinst`/`unbox` паттерны сворачиваются.
- **Escape analysis** (.NET 9+): box, который не убегает из метода, размещается на стеке и может быть разложен на скаляры (*object stack allocation for boxes*). Работает только в оптимизированном коде (Tier1/FullOpts) и только если box не передан в не-инлайненный вызов.
- **Компилятор C#**: с C# 10 интерполированные строки идут через `DefaultInterpolatedStringHandler.AppendFormatted<T>(T)` — без boxing (раньше — `string.Format(object)`).

## 4. История и сравнение платформ

- **.NET 1.x**: коллекции на `object` → boxing везде. **.NET 2.0 generics** убрали главный источник.
- **.NET Core 2.1**: `Enum.HasFlag` без аллокаций; **C# 10/.NET 6**: interpolated string handlers; **.NET 6**: `LoggerMessage` source generator (без boxing и без `object[]`).
- **.NET 9**: stack allocation для non-escaping boxes. **.NET 10**: escape analysis учитывает поля локальных struct и делегаты.
- **.NET 11 / C# 15**: `union Pet(Cat, Dog, Bird)` компилируется в struct с полем `object?` — **value-type case всегда боксится**; кастомный union может реализовать *non-boxing access pattern* (`HasValue` + `TryGetValue(out T)`). В .NET 11 libraries — generic source-generated logging «primarily to avoid boxing».
- **Java**: autoboxing `int → Integer` с кешем −128..127; .NET кеша boxed-значений нет (каждый box — новый объект).

## 5. Пример C# / IL

```csharp
interface ICounter { void Inc(); int Value { get; } }
struct Counter : ICounter { int _n; public void Inc() => _n++; public int Value => _n; }

static void Lost()
{
    var c = new Counter();
    ICounter boxed = c;        // box: копия
    boxed.Inc();
    Console.WriteLine(c.Value);     // 0 — изменили копию в box
    Console.WriteLine(boxed.Value); // 1
}

static void IncGeneric<T>(ref T x) where T : ICounter => x.Inc(); // constrained call, без box

static int SumBoxed(int a, int b)
{
    object oa = a, ob = b;              // .NET 9+: boxes могут уйти на стек
    return (int)oa + (int)ob;
}
```

IL фрагменты:

```text
// ICounter boxed = c;
ldloc.0
box        Counter
stloc.1
// IncGeneric<T>: x.Inc()
ldarg.0
constrained. !!T
callvirt   instance void ICounter::Inc()
```

В `DOTNET_JitDisasm="SumBoxed"` на .NET 8 видны два вызова allocation helper; на .NET 9+ (FullOpts) их нет — метод сводится к `lea eax, [rdi+rsi]` (x64 SysV) ⚠️ точный вид зависит от версии/ОС.

## 6. Схема

```mermaid
sequenceDiagram
    participant C as Код
    participant J as JIT helper
    participant H as Gen0 (alloc context)
    C->>J: box Counter (value в регистрах/стеке)
    J->>H: bump ptr, 24+ байт
    H-->>J: объект: header | MT(Counter) | _n
    J-->>C: object ref
    C->>C: unbox: obj.MT == MT(Counter)?
    alt совпало
        C->>C: ptr = obj+8 → копия значения
    else нет
        C->>C: throw InvalidCastException
    end
```

## 7. Частые ошибки

- Struct-ключ без `IEquatable<T>`/`GetHashCode` → `ValueType.Equals`/`GetHashCode` (рефлексия и boxing на старых путях; GetHashCode может брать только первое поле).
- `List<object>`/`Dictionary<string, object>` для «гибких» данных — каждый `int`/`DateTime`/`Guid` boxed.
- Логирование: `_logger.LogDebug("Id {Id}", id)` боксит `id` и создаёт `object[]` **даже если Debug выключен**. Используйте `[LoggerMessage]` или `IsEnabled`.
- `foreach` по struct-коллекции через интерфейс (`IEnumerable<T>`) — boxing struct-enumerator'а (.NET 10 частично лечит для массивов через de-abstraction).
- `Equals(object)` на struct в generic-коде без `IEquatable<T>`.
- C# 15 `union IntOrString(int, string)` в hot path — аллокация на каждое присваивание `int`.

## 8. Применение в проектах

- **ASP.NET Core:** `HttpContext.Items` (`IDictionary<object, object?>`) боксит value-типы — храните классы или typed features (`HttpContext.Features.Set<T>`). Route values — `RouteValueDictionary` с `object?` значениями: парсинг int-параметров через model binding дешевле, чем ручной `(int)RouteValues["id"]`.
- **Микросервисы:** метрики `System.Diagnostics.Metrics` — используйте `KeyValuePair<string, object?>` теги через `TagList` (struct, inline до 8 тегов) и избегайте `params`; OpenTelemetry-теги с `int` значениями боксятся.
- **Umbraco:** `IPublishedContent.Value<T>()` и property value converters возвращают `object` внутри — boxing на каждый `Value<int>("count")` в Razor-цикле; кешируйте в strongly-typed модели (ModelsBuilder).

## 9. Практическое задание

1. Выполни [[11 — Practical Labs/03--boxing-cost|Lab 03 — Boxing Cost]].
2. BenchmarkDotNet `[MemoryDiagnoser]`, `--runtimes net8.0 net11.0`: `SumBoxed`, `string.Format("{0}", i)` vs `$"{i}"`, `ILogger` vs `[LoggerMessage]` (с выключенным уровнем). Запиши Allocated.
3. `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x1:5` (GC keyword, verbose → `AllocationTick`) на тестовом API, открой в PerfView/VS → Allocations по типу: найди `System.Int32`/`System.Guid`/`System.DateTime` — это boxes.
4. Объяви `union IntOrString(int, string)` и посмотри в SharpLab/ILSpy сгенерированный struct и `box` в конструкторе.

## 10. Senior/Lead вопросы

- Что делает `constrained.` и почему без него generic-вызов на struct боксил бы?
- Почему boxed `Nullable<int>` с `HasValue=false` — `null`?
- Почему stack-allocated box — оптимизация, на которую нельзя рассчитывать в контракте?
- Как спроектировать union-тип в C# 15 без boxing?

## 11. Официальные источники

- [Boxing and Unboxing — C# programming guide](https://learn.microsoft.com/en-us/dotnet/csharp/programming-guide/types/boxing-and-unboxing)
- [What's new in .NET 9 runtime — Object stack allocation for boxes](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime#object-stack-allocation-for-boxes)
- [Union types — C# reference (non-boxing access pattern)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/builtin-types/union)
- [Compile-time logging source generation](https://learn.microsoft.com/en-us/dotnet/core/extensions/logger-message-generator)
- [ECMA-335 — box / unbox / unbox.any](https://www.ecma-international.org/publications-and-standards/standards/ecma-335/)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference]] · [[02 — Memory Management/Topics/object-memory-layout|Object Layout]]
- [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]] · [[08 — Performance Engineering/Topics/memory-diagnoser|MemoryDiagnoser]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю box/unbox на уровне IL и JIT helpers.
- [ ] Нашёл boxing в реальном профиле (AllocationTick) и устранил.
- [ ] Знаю, какие версии .NET убрали типичные источники boxing.
- [ ] Понимаю boxing в C# 15 unions.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
