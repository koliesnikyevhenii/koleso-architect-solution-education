---
title: "Span<T>"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Span<T>

> [!summary] Коротко
> `Span<T>` — `ref struct` из двух полей: **`ref T _reference` + `int _length`**. Это *типобезопасное окно* в непрерывную память любого происхождения (managed массив, строка, `stackalloc`, native-указатель), которое живёт только на стеке. Механика держится на трёх опорах runtime: **managed pointers (byrefs)**, которые GC умеет отслеживать даже внутри объектов; **ref fields** (C# 11/.NET 7); и JIT-интринсиках (bounds-check elimination, векторизация). Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!note] Разделение с курсом «Метапрограммирование»
> Практика (API, слайсинг, парсинг без аллокаций, правила компилятора) — в [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Мета-курс, урок 1 — Span и ReadOnlySpan изнутри]] и [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP, урок 2]]. Здесь — **как это устроено в runtime и JIT**.

> [!tip] Архитектору
> `Span` — инструмент **внутренних** слоёв (парсеры, сериализаторы, протоколы, middleware). На границах API, которые переживают `await` или хранятся в полях, нужен `Memory<T>`/`ReadOnlySequence<T>`. В code review: публичный синхронный API, принимающий `string`/`byte[]` — кандидат на перегрузку с `ReadOnlySpan<T>`.

## 1. Что это такое

```csharp
public readonly ref struct Span<T>
{
    internal readonly ref T _reference; // managed pointer (byref), C# 11 ref field
    private readonly int _length;
}
```

16 байт на x64. Контракт: доступ `[i]` с проверкой границ, `Slice` без копирования, нельзя положить в heap (ни в поле класса, ни в boxed-форму, ни в лямбду/`async`-локал через `await`, ни в массив). `ReadOnlySpan<T>` — то же с запретом записи.

## 2. Зачем это нужно

Единый API над разными источниками памяти без копий и аллокаций: `string.Substring` → `AsSpan().Slice`, `byte[]` + offset + count → `Span<byte>`, указатель + длина → `new Span<byte>(ptr, len)`. Вся BCL с .NET Core 2.1 переписана на span-ядро (`int.Parse(ReadOnlySpan<char>)`, `Utf8Formatter`, `Stream.Read(Span<byte>)`).

## 3. Как работает под капотом

**Byref (managed pointer, `T&`).** В IL — тип `!!T&`; в машинном коде — обычный указатель. Особенность: он может указывать **внутрь** объекта (interior pointer), на стек или на native-память. GC обязан:
1. знать, где в frame лежат byrefs (JIT пишет их в GC info как «interior»),
2. при mark найти объект-владелец по внутреннему адресу (через *brick table* и проход по объектам в brick'е — дороже, чем обычная ссылка),
3. при compact — сдвинуть byref вместе с объектом.
Поэтому byref **нельзя хранить в heap**: GC не умеет искать interior pointers из heap-объектов. Отсюда правило `ref struct`.

**Ref fields.** До .NET 7 `Span<T>` использовал внутренний intrinsic `ByReference<T>`; с C# 11 ref field — штатная возможность языка, и любой `ref struct` может хранить `ref T`.

**Индексатор.** `this[int index]`: `if ((uint)index >= (uint)_length) ThrowHelper...; return ref Unsafe.Add(ref _reference, index);` — одно беззнаковое сравнение (ловит и отрицательный индекс). JIT удаляет проверку в `for (i = 0; i < span.Length; i++)`; .NET 11 добавил удаление после guard'а `!span.IsEmpty && span[0] == x` и для паттерна `i + cns < len`.

**Источники и их цена:**
- из массива `T[]` (reference T) — **проверка ковариантности**: `new Span<object>(stringArray)` бросает `ArrayTypeMismatchException`, иначе запись `object` в `string[]` сломала бы type safety;
- `ReadOnlySpan<byte> data = new byte[] { 1, 2, 3 };` (и `"abc"u8`) — компилятор отдаёт указатель на **данные в PE-образе (RVA static)**, аллокации нет;
- `stackalloc` → span без `unsafe` (C# 7.2+);
- collection expression `Span<int> s = [1, 2, 3];` (C# 12) — `[InlineArray]`-буфер на стеке;
- C# 14 — *first-class span*: неявные конверсии `T[]` → `Span<T>`/`ReadOnlySpan<T>`, `string` → `ReadOnlySpan<char>` учитываются в overload resolution и extension-методах.

**Векторизация.** `MemoryExtensions.IndexOf/SequenceEqual/Contains` для примитивов идут в `SpanHelpers` с `Vector128/256/512` — поэтому `span.IndexOf((byte)'\n')` в разы быстрее ручного цикла. .NET 11 сворачивает `SequenceEqual` двух констант в `true/false` на этапе JIT.

## 4. История и сравнение платформ

- **.NET Core 2.1 / C# 7.2** — «fast span» (byref + length) с поддержкой GC/JIT. **.NET Framework / netstandard2.0** — «portable span» из NuGet `System.Memory`: `object _pinnable + IntPtr _byteOffset + int _length` — работает, но медленнее (вычисление адреса на каждом доступе, нет BCE) ⚠️.
- **.NET 7/C# 11** — ref fields, `scoped`. **C# 13/.NET 9** — `allows ref struct` в generics, ref struct может реализовывать интерфейсы, `ref`/`Span` локалы в `async`/итераторах (если не переживают `await`/`yield`), `params ReadOnlySpan<T>`.
- **C# 14/.NET 10** — first-class span conversions. **.NET 11** — дополнительные BCE и constant folding для span.
- Аналоги: `std::span` (C++20) — без защиты lifetime; Rust `&[T]` — lifetime проверяет borrow checker, это самый близкий родственник.

## 5. Пример C# / IL

```csharp
static int CountLines(ReadOnlySpan<byte> utf8)
{
    int count = 0;
    while (true)
    {
        int i = utf8.IndexOf((byte)'\n');   // векторизованный поиск
        if (i < 0) break;
        count++;
        utf8 = utf8.Slice(i + 1);           // новый (ref, length), без копии данных
    }
    return count;
}

ReadOnlySpan<byte> header = "HTTP/1.1"u8;    // данные в PE-образе, 0 аллокаций
Span<int> local = [1, 2, 3];                // C# 12: InlineArray на стеке
object[] objs = new string[2];
// Span<object> bad = objs;                 // ArrayTypeMismatchException в runtime
```

JIT asm индексатора в цикле (x64, Tier1) — проверка границ исчезает, остаётся `mov eax, dword ptr [rdi+rcx*4]`. Для `Slice` видно `cmp`/`ja` на диапазон + `lea` нового указателя. Смотри `DOTNET_JitDisasm=CountLines`.

## 6. Схема

```mermaid
flowchart LR
    subgraph SP["Span<byte> (stack, 16 B)"]
        R["ref byte _reference"]
        L["int _length"]
    end
    R -- "interior pointer" --> ARR["byte[] в heap: header | MT | Length | data..."]
    R -. "или" .-> STK["stackalloc буфер"]
    R -. "или" .-> NAT["native memory (NativeMemory.Alloc)"]
    R -. "или" .-> RVA["RVA static в PE ('u8' литерал)"]
    GC["GC mark/compact"] -- "brick table: найти владельца, сдвинуть byref" --> R
```

## 7. Частые ошибки

- Хранить данные `Span` «на потом»: попытка — ошибка компиляции; обход через `Unsafe`/указатели — use-after-free или висячий byref после compact (если без pinning).
- Возвращать span на `stackalloc` — компилятор запрещает (escape rules), но через `Unsafe.AsRef`/`MemoryMarshal.CreateSpan` можно обойти — это UB.
- `span.ToArray()` в цикле «для удобства» — сводит выгоду к нулю.
- Ожидать, что `ReadOnlySpan<T>` гарантирует неизменность данных: другой код может писать в тот же массив через `Span`/массив.
- Span над `string` + `MemoryMarshal.AsMemory`/`Unsafe` для записи — нарушение иммутабельности строк (интернирование!).

## 8. Применение в проектах

- **ASP.NET Core:** Kestrel парсит HTTP/1.1 заголовки на `ReadOnlySpan<byte>` из `PipeReader` буферов; `StringValues`, роутинг (`RoutePattern` матчинг по `ReadOnlySpan<char>`). Свои middleware: парсинг заголовков/токенов через `AsSpan()` + `TryParse(ReadOnlySpan<char>)`.
- **Микросервисы:** `Utf8JsonReader` (ref struct) — разбор больших сообщений RabbitMQ/Kafka без DOM; `Base64.DecodeFromUtf8`, `Guid.TryParse(span)` на hot path.
- **Umbraco:** кастомные URL providers/content finders разбирают путь `AsSpan().Split('/')` (`MemoryExtensions.Split` — .NET 9) без массивов строк.

## 9. Практическое задание

1. BenchmarkDotNet: подсчёт строк в 10 МБ UTF-8 — `string.Split('\n').Length` vs `CountLines(span)` vs ручной цикл по `byte[]`. `[MemoryDiagnoser]` + `[DisassemblyDiagnoser]`.
2. `DOTNET_JitDisasm="CountLines" DOTNET_JitDiffableDasm=1` — найти векторный вызов `IndexOf` и отсутствие bounds check.
3. SharpLab: `ReadOnlySpan<byte> x = new byte[] {1,2,3};` → IL `ldsflda <PrivateImplementationDetails>...` (нет `newarr`).
4. Проверь ковариантность: `Span<object>` из `string[]` — исключение.
5. Сверь с заданием [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Мета-курса]] и [[11 — Practical Labs/04--array-span-arraypool|Lab 04]].

## 10. Senior/Lead вопросы

- Почему byref нельзя хранить в heap — что именно не умеет GC?
- Чем fast span отличается от portable span и почему netstandard2.0-библиотека медленнее на .NET 11?
- Как появился `ref T _reference` без внутреннего `ByReference<T>`?
- Когда `ReadOnlySpan<byte>` из литерала не аллоцирует и когда аллоцирует (не-`byte` типы, старые компиляторы)?

## 11. Официальные источники

- [Memory- and span-related types](https://learn.microsoft.com/en-us/dotnet/standard/memory-and-spans/)
- [Span<T> — design doc (dotnet/runtime)](https://github.com/dotnet/runtime/blob/main/docs/design/features/span.md) ⚠️ путь может отличаться
- [Stephen Toub — All About Span (MSDN Magazine 2018)](https://learn.microsoft.com/en-us/archive/msdn-magazine/2018/january/csharp-all-about-span-exploring-a-new-net-mainstay)
- [C# 14 — First-class Span types](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-14)
- [What's new in .NET 11 runtime — JIT](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime#jit-improvements)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/ref-struct|ref struct]] · [[02 — Memory Management/Topics/memory-t|Memory<T>]] · [[02 — Memory Management/Topics/stackalloc|stackalloc]] · [[02 — Memory Management/Topics/ref-in-out-scoped|ref/scoped]]
- [[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую структуру Span и объясняю роль byref для GC.
- [ ] Показал в asm отсутствие bounds check и векторизацию.
- [ ] Знаю версии: 2.1 → 7 (ref fields) → 9 (allows ref struct) → 10 (first-class) → 11 (BCE).
- [ ] Отличаю fast и portable span.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
