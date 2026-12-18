---
title: "ref struct"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ref struct

> [!summary] Коротко
> `ref struct` (byref-like type) — value type, который **гарантированно никогда не попадает в GC heap**: его нельзя боксить, хранить в поле класса, в массиве, захватывать в лямбду или держать через `await`/`yield`. Это цена за право содержать **byref-поля** (`ref T`), которые GC не умеет отслеживать из heap. Ограничения проверяет компилятор C#, а runtime дублирует проверку при загрузке типов (`IsByRefLikeAttribute`). Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> `ref struct` — способ сделать **zero-allocation API, корректный по построению**: builder/reader/enumerator, который физически нельзя «утечь» за пределы вызова. Используйте для парсеров, writer'ов, scoped-контекстов (например, `ValueStringBuilder`-подобные типы). Цена — неудобство для потребителей: нельзя в DI, в `async`, в LINQ.

## 1. Что это такое

```csharp
public ref struct LineReader
{
    private ReadOnlySpan<char> _rest;        // разрешено: поле byref-like типа
    public LineReader(ReadOnlySpan<char> text) => _rest = text;
    public bool TryRead(out ReadOnlySpan<char> line) { /* ... */ line = default; return false; }
}
```

Примеры в BCL: `Span<T>`, `ReadOnlySpan<T>`, `Utf8JsonReader` (а `Utf8JsonWriter` — обычный класс), `DefaultInterpolatedStringHandler`, `SpanSplitEnumerator<T>` (`MemoryExtensions.Split`, .NET 9), `TypedReference`, `ArgIterator`, `RuntimeArgumentHandle`.

## 2. Зачем это нужно

- Обернуть `Span<T>` в собственный тип (struct-reader над буфером) — обычный struct не может содержать span-поле.
- Гарантировать, что временный объект (handler, builder с арендованным буфером) не будет сохранён и использован после освобождения.
- Хранить `ref T` поле (C# 11): «ссылка на переменную вызывающего», например `ref struct Ref<T> { public ref T Value; }`.

## 3. Как работает под капотом

**Метаданные.** Компилятор помечает тип `[System.Runtime.CompilerServices.IsByRefLike]` и (для старых компиляторов) `[Obsolete("Types with embedded references are not supported in this version of your compiler.", error: true)]` — чтобы C# 7.1- не мог использовать тип неправильно.

**Runtime.** Type loader CoreCLR проверяет: тип с byref-like полем сам обязан быть byref-like; класс с полем byref-like типа → `TypeLoadException`; `box`/`newarr` byref-like типа → `InvalidProgramException` ⚠️ точный тип исключения зависит от пути (verifier/JIT). JIT знает, что такие локалы содержат interior pointers, и репортит их GC как byrefs.

**Почему именно так.** GC сканирует stack frames с точным знанием, где лежат byrefs, и может найти объект-владелец interior pointer'а. Для heap-объектов GCDesc описывает только обычные ссылки (указывают на начало объекта). Разрешить byref в heap значило бы усложнить mark каждого объекта — дизайн CLR выбрал запрет.

**Escape analysis компилятора (ref safety).** Каждое выражение имеет *safe-context*: `caller-context` (можно вернуть из метода), `function-member` (нельзя вернуть), `declaration-block`. Span из `stackalloc` имеет контекст метода → его нельзя вернуть или присвоить в `ref struct`-параметр с более широким контекстом. Подробно — [[02 — Memory Management/Topics/ref-in-out-scoped|ref, in, out, scoped]].

**`allows ref struct` (C# 13 / .NET 9).** *Anti-constraint* на параметр-тип: `where T : allows ref struct` разрешает подставить `Span<int>` как `T`. Runtime поддерживает это через флаг `GenericParameterAttributes.AllowByRefLike`; внутри такого generic нельзя боксить `T` и т.п. В .NET 9 BCL добавила anti-constraint к `Func<>`/`Action<>` и ряду generic-интерфейсов и хелперов ⚠️ точный список проверь в API diff .NET 9. С C# 13 `ref struct` может **реализовывать интерфейсы**, но не конвертироваться в интерфейс (это boxing) — вызов только через generic с `allows ref struct`.

**C# 13 в async/итераторах.** Локалы `ref struct` разрешены в `async`-методах и итераторах, если их время жизни не пересекает `await`/`yield return`.

## 4. История и сравнение платформ

- **.NET Framework**: byref-like были только встроенные (`TypedReference`, `ArgIterator`) — пользовательских нет.
- **C# 7.2 / .NET Core 2.1** — `ref struct` для пользователей вместе со Span.
- **C# 8** — `ref struct` может иметь `Dispose()` для `using` (pattern-based, без интерфейса).
- **C# 11 / .NET 7** — `ref` fields, `scoped`, `[UnscopedRef]`.
- **C# 13 / .NET 9** — интерфейсы, `allows ref struct`, локалы в async/iterator.
- **.NET 11** — изменений в модели ref struct в официальных what's-new нет; C# 15 memory-safety preview касается `unsafe`, а не ref safety ⚠️.
- Rust: аналог — любой тип с lifetime-параметром (`struct Reader<'a> { buf: &'a [u8] }`), только правила общие и выразительнее.

## 5. Пример C# / IL

```csharp
public ref struct ValueListBuilder<T>(Span<T> initial)   // упрощённый аналог внутреннего BCL-типа
{
    private Span<T> _span = initial;
    private T[]? _rented;
    private int _pos;

    public void Append(T item)
    {
        if (_pos == _span.Length) Grow();
        _span[_pos++] = item;
    }
    public ReadOnlySpan<T> AsSpan() => _span[.._pos];

    private void Grow()
    {
        var next = System.Buffers.ArrayPool<T>.Shared.Rent(Math.Max(_span.Length * 2, 16));
        _span.CopyTo(next);
        if (_rented is not null) System.Buffers.ArrayPool<T>.Shared.Return(_rented);
        _span = _rented = next;
    }
    public void Dispose() { if (_rented is not null) System.Buffers.ArrayPool<T>.Shared.Return(_rented); }
}

// Использование: стек → при росте пул → возврат в Dispose
using var b = new ValueListBuilder<int>(stackalloc int[16]);
for (int i = 0; i < 100; i++) b.Append(i);

// Ошибки компиляции:
// object o = b;                       // CS0029: boxing запрещён
// class Holder { ValueListBuilder<int> f; } // CS8345
// Func<int> f = () => b.AsSpan()[0];  // CS8175: захват в лямбду
```

В IL тип выглядит как `.class sealed sequential ansi beforefieldinit ValueListBuilder`1 extends System.ValueType` + `.custom instance void IsByRefLikeAttribute::.ctor()` + `ObsoleteAttribute`. Для generic с anti-constraint: `.param type T` с флагом `allowbyreflike` ⚠️ синтаксис ILDasm.

## 6. Схема

```mermaid
flowchart TB
    RS["ref struct (IsByRefLike)"]
    RS -->|"разрешено"| L["локал / параметр / поле другого ref struct / generic T allows ref struct"]
    RS -.->|"запрещено"| B["box / object / интерфейс-переменная"]
    RS -.->|"запрещено"| F["поле class / обычного struct"]
    RS -.->|"запрещено"| A["элемент массива"]
    RS -.->|"запрещено"| C["лямбда-захват, через await/yield"]
    L --> GC["GC сканирует только stack frames → byref внутри безопасен"]
```

## 7. Частые ошибки

- Делать `ref struct` «для скорости» без span/ref-полей — теряете совместимость (DI, async, коллекции) без выигрыша; обычный `readonly struct` достаточен.
- Забыть `Dispose` у builder'а с арендованным буфером: компилятор не заставит `using` ⚠️ (анализаторы — да, частично).
- Копировать `ref struct` с изменяемым состоянием (`var copy = builder;`) — две копии указывают на один арендованный массив → двойной `Return` в пул → **порча данных между запросами**.
- Пытаться вызвать метод интерфейса через приведение к интерфейсу — boxing запрещён; нужен generic `where T : IFoo, allows ref struct`.

## 8. Применение в проектах

- **ASP.NET Core:** `Utf8JsonReader` в кастомных `JsonConverter<T>` — ref struct, передаётся `ref`; нельзя сохранить reader для «ленивого» парсинга. Кастомные форматтеры заголовков/логов — на `DefaultInterpolatedStringHandler`/собственном builder.
- **Микросервисы:** zero-alloc парсинг протоколов (MQTT/бинарные сообщения от устройств, ESP32-телеметрия) через `ref struct Reader` поверх `ReadOnlySpan<byte>`.
- **Umbraco:** в обычном CMS-коде почти не нужен; полезен в кастомных импортёрах и генераторах URL/slug, работающих на hot path рендеринга.

## 9. Практическое задание

1. Реализуй `ValueListBuilder<T>` выше, сравни BenchmarkDotNet с `List<T>` для 8/64/1024 элементов (Allocated, Mean).
2. ILSpy/ildasm: найди `IsByRefLikeAttribute` и `ObsoleteAttribute` на своём типе.
3. Попробуй собрать класс с полем ref struct через `System.Reflection.Emit` (`TypeBuilder.DefineField`) и загрузить тип → получи `TypeLoadException` (runtime-проверка, не только компилятор).
4. Напиши generic `static int Count<T>(T reader) where T : IReader, allows ref struct` и вызови с ref struct, реализующим интерфейс (C# 13+).

## 10. Senior/Lead вопросы

- Почему ограничения ref struct — следствие устройства GC, а не прихоть языка?
- Что проверяет компилятор, а что — runtime?
- Чем `allows ref struct` отличается от обычного constraint?
- Почему копирование ref struct-builder'а с арендованным буфером опасно?

## 11. Официальные источники

- [ref structure types — C# reference](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/builtin-types/ref-struct)
- [C# 13 — ref struct interfaces, allows ref struct](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-13)
- [Low-level struct improvements (C# 11 spec)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/proposals/csharp-11.0/low-level-struct-improvements)
- [IsByRefLikeAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.isbyreflikeattribute)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/ref-in-out-scoped|ref/in/out/scoped]] · [[02 — Memory Management/Topics/stackalloc|stackalloc]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Мета-курс, урок 1 (allows ref struct на практике)]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю ограничения ref struct через GC и byrefs.
- [ ] Реализовал ref struct-builder с пулом и корректным Dispose.
- [ ] Знаю эволюцию C# 7.2 → 11 → 13.
- [ ] Показал runtime-проверку (TypeLoadException).
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
