---
title: "Memory Diagnoser"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Diagnoser

> [!summary] Коротко
> `[MemoryDiagnoser]` в BenchmarkDotNet добавляет колонки `Allocated` (байт на операцию) и `Gen0/Gen1/Gen2` (сборок на 1000 операций). Здесь — **откуда runtime берёт эти числа**, почему они точны (в отличие от allocation sampling в профайлере), где их границы и как по ним вычислить «скрытые» аллокации: boxing, closures, `params`, async state machine. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Диагност BDN, который после основных итераций делает **отдельный прогон** с подсчётом:
- `GC.GetAllocatedBytesForCurrentThread()` (или `GC.GetTotalAllocatedBytes(precise: true)` для учёта других потоков ⚠️ — поведение зависит от версии BDN и настроек) до и после → делится на число операций;
- `GC.CollectionCount(0/1/2)` до/после → нормируется на 1000 операций.

Связанные диагносты: `[ThreadingDiagnoser]` (completed work items, lock contentions), `[ExceptionDiagnoser]` (исключений на операцию), `[NativeMemoryProfiler]` (Windows, ETW, native allocations/leaks).

## 2. Зачем это нужно

Аллокация в hot path — это не «байты», а будущая работа GC: каждые N MB аллокаций на поток → gen0 GC (stop-the-world). В ASP.NET Core на 20 000 RPS лишние 200 B/запрос = 4 MB/s = частые gen0. MemoryDiagnoser даёт **точное** число на операцию и позволяет поставить zero-allocation целью с регрессионным тестом.

## 3. Как работает под капотом

- **Allocation context:** у каждого потока свой bump-pointer буфер (allocation context, ~8 KB). Счётчик `alloc_bytes` в контексте + счётчик потока обновляются при каждом «доборе» контекста; `GetAllocatedBytesForCurrentThread` складывает уже потраченное + текущую позицию в контексте — **точно до байта**, без событий и семплинга.
- `GetTotalAllocatedBytes(precise: true)` проходит все потоки и аккуратно учитывает незаполненные хвосты контекстов (дороже, но учитывает аллокации из ThreadPool-потоков).
- Подсчёт GC: `CollectionCount` — счётчики GC; при малом числе операций колонка `Gen0` = «-» означает «меньше одной сборки на 1000 операций», а не «ноль аллокаций».
- **Что считается:** только managed heap (SOH/LOH/POH). Не считаются: `stackalloc`, `NativeMemory.Alloc`, пулы (аренда из `ArrayPool` после первого раза — 0 B), unmanaged буферы библиотек.
- **Размер объекта:** заголовок + MethodTable* (16 B на x64) + поля с выравниванием на 8; минимальный объект 24 B на x64. Пустой `object` = 24 B, `string` = 22 + 2×длина (округл. до 8) ⚠️ точная формула — в [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]].

## 4. История и сравнение платформ

- **.NET Framework:** точного per-thread API не было; BDN использовал `AppDomain.MonitoringTotalAllocatedMemorySize` (требует `AppDomain.MonitoringIsEnabled`) — менее точно ⚠️.
- **.NET Core 2.0+:** `GC.GetAllocatedBytesForCurrentThread()`; **.NET Core 3.0:** `GC.GetTotalAllocatedBytes(bool precise)`.
- **Tiered/PGO эффект:** Tier-0 код может аллоцировать то, что Tier-1 уберёт (escape analysis/stack allocation объектов — развивается в .NET 9–11 ⚠️ см. [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]]). Поэтому BDN меряет после прогрева.

## 5. Пример C# / IL

Найти скрытые аллокации:

```csharp
[MemoryDiagnoser]
public class HiddenAllocs
{
    private readonly int _threshold = 10;
    private readonly List<int> _items = Enumerable.Range(0, 100).ToList();

    [Benchmark] public int Closure() => _items.Count(x => x > _threshold);    // делегат на this на каждый вызов + boxed List<T>.Enumerator
    [Benchmark] public int StaticLambda() { var t = _threshold; var c = 0; foreach (var x in _items) if (x > t) c++; return c; }
    [Benchmark] public string Boxing() => string.Format("{0}-{1}", 42, 7);   // object[] + 2 boxing
    [Benchmark] public string Interp() => $"{42}-{7}";                       // DefaultInterpolatedStringHandler, без boxing
    [Benchmark] public Task<int> AsyncSync() => GetAsync();                  // завершён синхронно → кэш Task?
    private static async Task<int> GetAsync() { await Task.CompletedTask; return 1000; }
}
```

Ожидаемое наблюдение: `Closure` — новый `Func<int,bool>` (лямбда захватывает только `this`, поэтому display class не нужен, но делегат создаётся на каждый вызов) + boxed `List<int>.Enumerator` (LINQ идёт через `IEnumerable<T>`); если захватить локальную переменную — добавится `<>c__DisplayClass`; `StaticLambda` — 0 B; `Boxing` > `Interp` (тот же результат, меньше байт); `AsyncSync` — `Task<int>` для значения 1000 аллоцируется (кэшируются только маленькие значения/`bool` ⚠️ диапазон кэша сверить в [[06 — Async Internals/Topics/task-internals|Task Internals]]). Посмотри IL в SharpLab: `newobj … Func<int32,bool>::.ctor`, `box [System.Runtime]System.Int32`; ⚠️ в .NET 10–11 JIT умеет девиртуализировать/stack-allocate часть таких случаев — сверь цифры на обеих версиях.

## 6. Схема

```mermaid
flowchart LR
    W["Workload actual (без подсчёта)"] --> M["Отдельный memory-прогон"]
    M --> B["before: GetAllocatedBytes / CollectionCount"]
    B --> R["N операций"]
    R --> A["after"]
    A --> C["(after − before) / N → Allocated<br/>ΔGC / N × 1000 → Gen0/1/2"]
    TC["Thread allocation context<br/>(bump pointer ~8 KB)"] -. "точный счётчик" .-> B
```

## 7. Частые ошибки

- «`Allocated = 0` значит нет нагрузки на память» — пулы и native не считаются; `ArrayPool` первая аренда аллоцирует.
- Аллокации в других потоках (`Task.Run`, `Parallel`) — могут быть не учтены, если считается только текущий поток.
- Трактовать `Gen0 = -` как ноль аллокаций.
- Сравнивать `Allocated` между x86 и x64 (разный размер указателя).
- Забыть, что Tier-0 vs Tier-1 и PGO меняют аллокации (escape analysis, devirtualization → нет боксинга).

## 8. Применение в проектах

- **ASP.NET Core:** zero-alloc цели для middleware, парсинга заголовков, сериализации маленьких DTO; regression-тест «`Allocated` ≤ N B» в CI.
- **Микросервисы:** общий NuGet (логирование, маппинг) — MemoryDiagnoser-бенчмарки на каждый публичный hot-API.
- **Umbraco:** property value converters и расширения `IPublishedContent`, вызываемые на каждый рендер, — частый источник LINQ/closure-аллокаций.
- Практика zero-allocation кода — [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Метапрограммирование: Span изнутри]], [[Метапрограммирование и Zero-Allocation в .NET — курс/03 — Zero-allocation parsing|Zero-allocation parsing]].

> [!tip] Архитектору
> Байт/запрос × RPS = нагрузка на GC; это входит в capacity planning (число ядер, Server GC, memory limit). Для общих библиотек платформы фиксируй allocation-бюджеты как нефункциональные требования.

## 9. Практическое задание

1. Запусти `HiddenAllocs`; для каждой строки объясни **каждый** байт (объект, заголовок, выравнивание).
2. Открой методы в SharpLab (Release) — найди `newobj`/`box` в IL.
3. Перепиши `Closure`: (а) захват локальной переменной вместо поля — появится display class; (б) `static` лямбда с константой; (в) `foreach` по `List<int>` — сравни байты всех вариантов.
4. Добавь `[ThreadingDiagnoser]` к бенчмарку с `Task.Run` и проверь, видит ли MemoryDiagnoser аллокации другого потока в твоей версии BDN.
5. `--runtimes net8.0 net11.0`: изменились ли аллокации (escape analysis)?

## 10. Senior/Lead вопросы

- Почему MemoryDiagnoser точен, а allocation sampling в профайлере — нет?
- Что не попадает в `Allocated` и как это измерить?
- Как размер аллокаций на запрос влияет на частоту gen0 GC?
- Почему одна и та же строка кода может аллоцировать в .NET 8 и не аллоцировать в .NET 11?

## 11. Официальные источники

- [BenchmarkDotNet — MemoryDiagnoser](https://benchmarkdotnet.org/articles/configs/diagnosers.html)
- [GC.GetAllocatedBytesForCurrentThread](https://learn.microsoft.com/en-us/dotnet/api/system.gc.getallocatedbytesforcurrentthread) · [GC.GetTotalAllocatedBytes](https://learn.microsoft.com/en-us/dotnet/api/system.gc.gettotalallocatedbytes)
- [Adam Sitnik — The new MemoryDiagnoser](https://adamsitnik.com/the-new-Memory-Diagnoser/)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]]
- [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing and Unboxing]] · [[03 — Garbage Collector/Topics/generation-0-1-2|Generations]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование: урок 4]]
- [[11 — Practical Labs/03--boxing-cost]] · [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю источник чисел `Allocated` и `Gen0`.
- [ ] Разложил аллокации бенчмарка до байта.
- [ ] Знаю слепые зоны диагноста.
- [ ] Поставил allocation-бюджет в CI-бенчмарк.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
