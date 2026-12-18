---
title: "Stack vs Heap"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Stack vs Heap

> [!summary] Коротко
> «Value types живут на стеке» — миф. Место хранения определяется **временем жизни переменной**, а не видом типа: локал, который не переживает frame, JIT кладёт в регистр или stack frame; всё, что может пережить frame (поле объекта, захваченная переменная, boxed value), — в GC heap. С .NET 9–10 JIT через escape analysis сам переносит часть `new` с heap на стек. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Важно не «где лежит», а **сколько объектов создаёт запрос и сколько из них доживает до Gen1/Gen2**. Решения о DTO-как-struct, пулах и `Span` принимаются по allocation rate (`dotnet-counters`), а не по интуиции «стек быстрее».

## 1. Что это такое

- **Thread stack** — непрерывная область виртуальной памяти, которую ОС резервирует для каждого потока. Каждый вызов метода получает *stack frame*: return address, сохранённые регистры, spill-слоты локалов, outgoing args, иногда `stackalloc`-буфер. Освобождение — просто сдвиг `rsp` в эпилоге: O(1), без GC.
- **GC heap** — управляемая куча (SOH Gen0/1/2, LOH, POH, с .NET 7 — на основе *regions*). Объект живёт, пока достижим из roots; освобождение — работа GC.
- **Native heap** — `malloc`/`HeapAlloc`/`NativeMemory.Alloc`; GC о ней не знает (см. [[02 — Memory Management/Topics/native-memory|Native Memory]]).

Контракт C# (ECMA-335 + спецификация языка) **не говорит**, где хранится локал. Он гарантирует только время жизни и семантику копирования. Всё остальное — решение JIT.

## 2. Зачем это нужно

- Понимать, **откуда allocation rate**: замыкания, `async`-state machine, boxing, `params object[]`, LINQ-итераторы — это «скрытые» heap-аллокации, хотя в коде нет `new`.
- Объяснять `StackOverflowException`: процесс падает **без возможности catch** — глубокая рекурсия в JSON/Expression-визиторе убивает весь pod.
- Читать `dotnet-counters` (`gc-heap-size`, `alloc-rate`, `gen-0-gc-count`) и связывать их с кодом.

## 3. Как работает под капотом

**Стек.** Размер — зарезервированный диапазон (commit по мере роста через guard page). Main thread на Windows берёт размер из PE-заголовка (обычно 1 MB); потоки, созданные runtime, на Windows — 1 MB, на Linux — 1.5 MB ⚠️ (зависит от версии/дистрибутива, переопределяется `DOTNET_DefaultStackSize`, hex). `new Thread(fn, maxStackSize)` задаёт явно. Frame-layout выбирает JIT: локалы сначала пытается **enregister**, struct — разложить на поля (*physical promotion*, .NET 8+), только остатки идут в слоты стека.

**Heap-аллокация (fast path).** У каждого потока есть *allocation context* — окно `[alloc_ptr, alloc_limit)` внутри Gen0 региона (≈8 KB allocation quantum ⚠️ зависит от GC-конфигурации). `new Foo()` → JIT-helper `CORINFO_HELP_NEWSFAST`: bump pointer + запись MethodTable*. Если окно кончилось — slow path в GC (`GCHeap::Alloc`), может запустить Gen0 GC. Сама аллокация дешёвая (единицы нс); дорого — **последующая сборка, promotion и write barriers**.

**Когда value type оказывается в heap:**
1. поле класса (хранится inline внутри объекта);
2. элемент массива;
3. boxing;
4. захват в лямбду (поле display class), локал `async`-метода или итератора, переживающий `await`/`yield` (поле state machine, которая боксится при первом реальном suspend).

**Escape analysis (JIT object stack allocation).** Если объект не «убегает» (не сохраняется в поле/статик, не передаётся в не-инлайненный метод, не возвращается), JIT размещает его в frame и может затем разложить на скаляры:
- .NET 9 — stack allocation для **boxes** (и простых объектов ⚠️ — уточни по Toub .NET 9);
- .NET 10 — маленькие массивы фиксированного размера (value и reference элементов), делегаты (но не closure-объект), объекты, на которые ссылаются поля локальных struct; conditional escape analysis для enumerator'ов массивов;
- .NET 11 — отдельных пунктов про stack allocation в runtime what's-new нет; эффект растёт косвенно через devirtualization и inlining ⚠️.

## 4. История и сравнение платформ

- **.NET Framework 4.x**: JIT64/RyuJIT без escape analysis — каждый `new` = heap. Сегментная куча, никаких regions.
- **.NET Core 2.1**: `Span<T>` и `stackalloc` в safe-коде дают ручной способ держать буфер на стеке.
- **.NET 7**: GC regions вместо segments (влияет на heap, не на стек).
- **.NET 9–10**: JIT сам переносит аллокации на стек (см. выше). Это **оптимизация**, а не контракт: изменение кода (например, логирование объекта) делает его escaping — и аллокация вернётся.
- **Java HotSpot** давно делает scalar replacement через escape analysis; Go решает «stack или heap» на этапе компиляции (`go build -gcflags=-m`). .NET догоняет этот подход.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

public static class Demo
{
    // .NET 10+: массив не убегает → stack allocation, Allocated = 0 B
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int SumLocal()
    {
        int[] numbers = { 1, 2, 3 };
        int sum = 0;
        foreach (var n in numbers) sum += n;
        return sum;
    }

    // Массив убегает через статик → всегда heap
    static int[]? _leak;
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int SumEscaping()
    {
        int[] numbers = { 1, 2, 3 };
        _leak = numbers;
        return numbers[0] + numbers[1] + numbers[2];
    }

    // Value type локал, но захвачен лямбдой → поле display class в heap
    public static Func<int> Captured()
    {
        int counter = 0;              // не на стеке!
        return () => ++counter;
    }
}
```

IL одинаков для обоих `Sum*`: `newarr [System.Runtime]System.Int32` + `RuntimeHelpers.InitializeArray`. Разница появляется **только в машинном коде**: в `SumEscaping` будет `call CORINFO_HELP_NEWARR_1_VC`, в `SumLocal` (.NET 10+, x64, Tier1/FullOpts) — запись MethodTable и длины в `[rsp+...]` без helper'а. Для `Captured` IL содержит `newobj <>c__DisplayClass0_0::.ctor` — heap всегда.

## 6. Схема

```mermaid
flowchart TB
    subgraph T["Thread stack (per thread)"]
        F1["Frame SumLocal: locals, int[3] (stack-allocated .NET 10+)"]
        F2["Frame caller: ref to Order"]
    end
    subgraph H["GC heap"]
        AC["Allocation context (bump ptr, Gen0 region)"]
        O["Order object: header | MT* | fields (incl. inline structs)"]
        DC["DisplayClass: captured int counter"]
    end
    F2 -- "reference (root)" --> O
    AC -. "new → CORINFO_HELP_NEWSFAST" .-> O
    F1 -. "escape analysis: no escape" .-> F1
```

## 7. Частые ошибки

- «struct = стек» → struct в `List<T>`, в поле класса или в `async`-методе живёт в heap.
- Делать DTO большой `struct` «чтобы не было GC»: получаете копирование по 64–200 байт на каждый вызов и defensive copies. См. [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference]].
- Рассчитывать на escape analysis как на гарантию: Tier0-код (первые ~30 вызовов) его не делает, debug-сборка тоже.
- Рекурсия без лимита глубины по входным данным (JSON, дерево категорий Umbraco) → `StackOverflowException` убивает процесс. Используйте явный стек (`Stack<T>`) или `RuntimeHelpers.EnsureSufficientExecutionStack()` / `TryEnsureSufficientExecutionStack()`.
- Большой `stackalloc` на основе пользовательского ввода — то же самое (см. [[02 — Memory Management/Topics/stackalloc|stackalloc]]).

## 8. Применение в проектах

- **ASP.NET Core:** типичный запрос аллоцирует десятки КБ: `HttpContext` фичи пулятся Kestrel, но ваши DTO, LINQ, `string.Format`, closures в middleware — нет. Цель — снизить allocations/request на hot endpoints, а не «всё на стек».
- **Микросервисы:** в контейнере с лимитом 512 MB высокий allocation rate → частые Gen0 GC → рост p99. Server GC + много потоков = много стеков (по 1–1.5 MB reserve, commit меньше).
- **Umbraco:** рекурсивный обход дерева контента (`Descendants()`) и рекурсивные Razor partial'ы — места, где стек реально заканчивается; кеш `IPublishedContent` держит объекты в Gen2 надолго.

## 9. Практическое задание

1. Создай консольный проект `net11.0`, вставь `Demo` выше.
2. `DOTNET_JitDisasm="SumLocal SumEscaping" DOTNET_TieredCompilation=0 dotnet run -c Release` — найди `CORINFO_HELP_NEWARR_1_VC` в одном методе и его отсутствие в другом.
3. BenchmarkDotNet с `[MemoryDiagnoser]` и `--runtimes net8.0 net10.0 net11.0`: колонка **Allocated** для `SumLocal` должна стать `0 B` начиная с .NET 10 (на .NET 8 — `56 B` ⚠️ точный размер зависит от архитектуры).
4. В SharpLab (Release, «C#» вывод) посмотри, во что превращается `Captured()`.
5. Запиши: SDK, CPU, ОС, Tier, результат.

## 10. Senior/Lead вопросы

- Почему C# не гарантирует размещение struct на стеке и почему это хорошо для JIT?
- Чем `StackOverflowException` отличается от `OutOfMemoryException` с точки зрения восстановления?
- Какие три вида кода создают heap-аллокации без явного `new`?
- Как доказать в production, что оптимизация «убрала аллокации»?

## 11. Официальные источники

- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [What's new in .NET 10 runtime — Stack allocation](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#stack-allocation)
- [Object stack allocation design doc](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/object-stack-allocation.md)
- [Eric Lippert — The Stack Is An Implementation Detail](https://learn.microsoft.com/en-us/archive/blogs/ericlippert/the-stack-is-an-implementation-detail-part-one)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]] · [[03 — Garbage Collector/Topics/generational-gc|Generational GC]]
- [[02 — Memory Management/Topics/stackalloc|stackalloc]] · [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю, почему место хранения зависит от lifetime, а не от вида типа.
- [ ] Показал в JIT disasm разницу escaping / non-escaping массива.
- [ ] Знаю, какие версии .NET добавили object stack allocation и для чего.
- [ ] Могу назвать источники скрытых heap-аллокаций в ASP.NET Core коде.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
