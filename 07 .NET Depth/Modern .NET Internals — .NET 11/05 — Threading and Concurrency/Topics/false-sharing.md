---
title: "False Sharing"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# False Sharing

> [!summary] Коротко
> **False sharing** — разные потоки пишут в **разные** переменные, которые лежат в **одной cache line** (обычно 64 байта; на Apple M-series и некоторых ARM — 128). Протокол когерентности (MESI) гоняет линию между ядрами, и «независимые» счётчики работают в разы медленнее. Лечится **padding'ом/разнесением** данных. BCL делает это сама (`ConcurrentQueue`, пул).

> [!tip] Архитектору
> Это проблема «горячих» per-core структур: счётчики метрик, sharded кэши, ring buffer'ы, массивы статусов воркеров. В бизнес-коде встречается редко; важна, когда пишешь/выбираешь инфраструктурный компонент и throughput **падает** при добавлении ядер.

## 1. Что это такое

- CPU кэширует память линиями. Запись в линию требует её эксклюзивного владения (**M/E** в MESI); у остальных ядер копия инвалидируется.
- **True sharing:** потоки действительно делят переменную (lock, общий счётчик) — ping-pong ожидаем.
- **False sharing:** переменные логически независимы, но физически соседи → тот же ping-pong.
- Размер линии: x64 — 64 байта, но **adjacent-line prefetcher** Intel тянет пары линий (128 байт) → поэтому runtime падит до 128 ⚠️. Apple M1+ — 128 байт.

## 2. Зачем это нужно

Симптомы: масштабирование «8 потоков медленнее 2», высокий CPU при низком полезном throughput, в `perf` — высокий `HITM` (Linux `perf c2c`). Без знания механизма ищут lock contention, которого нет.

## 3. Как работает под капотом

- Массив `long[] counters = new long[N]`: элементы по 8 байт → 8 счётчиков в одной 64-байтной линии. Поток i пишет `counters[i]` → все потоки бьются за одну-две линии.
- Объекты в .NET: аллокатор кладёт соседние аллокации рядом (bump pointer в alloc context потока), поэтому два маленьких объекта, созданные подряд одним потоком, часто в одной линии; после compacting GC соседство может измениться.
- **Как BCL защищается:**
  - `Internal.PaddingHelpers.CACHE_LINE_SIZE` (128 на x64/ARM64 ⚠️ значение проверь в source) и структуры `PaddedHeadAndTail` в `ConcurrentQueueSegment` — head и tail в разных линиях, т.к. производитель пишет tail, потребитель — head.
  - Thread pool: счётчики/состояния (`ThreadCounts`, `_separated` поля) разнесены padding'ом ⚠️.
- **Padding в C#:** `[StructLayout(LayoutKind.Explicit, Size = 128)]` с полем на `FieldOffset(0)`, или поля-заглушки; либо **разные объекты** + per-thread state (`[ThreadStatic]`) + агрегация.
- Для GC: padding увеличивает память (128 байт на счётчик), это trade-off.

## 4. История и сравнение платформ

- **.NET Framework 4.0:** padding уже был в `ConcurrentQueue`/`SpinLock` ⚠️.
- **.NET Core 2.0:** переписанный `ConcurrentQueue` (Toub) с `PaddedHeadAndTail`.
- **.NET 5+:** `Thread.GetCurrentProcessorId()` (кэшируемый) — удобен для per-core шардинга.
- **Java 8:** `@Contended` (JVM-аннотация для padding, `LongAdder` использует её); **C++17:** `std::hardware_destructive_interference_size`. В .NET такой публичной константы нет ⚠️.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

BenchmarkRunner.Run<FalseSharingBench>();

[StructLayout(LayoutKind.Explicit, Size = 128)]
public struct Padded { [FieldOffset(0)] public long Value; }

public class FalseSharingBench
{
    private const int Iter = 10_000_000;
    private readonly int _threads = Math.Min(Environment.ProcessorCount, 8);
    private long[] _packed = default!;
    private Padded[] _padded = default!;

    [IterationSetup] public void Setup() { _packed = new long[_threads]; _padded = new Padded[_threads]; }

    [Benchmark(Baseline = true)]
    public void Packed() => Parallel.For(0, _threads, new() { MaxDegreeOfParallelism = _threads }, t =>
    {
        ref long c = ref _packed[t];
        for (int i = 0; i < Iter; i++) Volatile.Write(ref c, c + 1);   // volatile: не дать JIT держать в регистре
    });

    [Benchmark]
    public void PaddedCells() => Parallel.For(0, _threads, new() { MaxDegreeOfParallelism = _threads }, t =>
    {
        ref long c = ref _padded[t].Value;
        for (int i = 0; i < Iter; i++) Volatile.Write(ref c, c + 1);
    });

    [Benchmark]
    public void LocalThenPublish() => Parallel.For(0, _threads, new() { MaxDegreeOfParallelism = _threads }, t =>
    {
        long local = 0;
        for (int i = 0; i < Iter; i++) local++;
        _packed[t] = local;                                               // одна запись в конце
    });
}
```

Ожидаемое наблюдение: `PaddedCells` в 2–10× быстрее `Packed` на многоядерной машине (цифра зависит от CPU, NUMA, числа потоков); `LocalThenPublish` — быстрее всех (лучшее решение — не делить вообще). На 1 потоке разницы нет.

## 6. Схема

```mermaid
flowchart TB
    subgraph Line["One 64-byte cache line"]
        C0["counter[0] (Core 0)"]
        C1["counter[1] (Core 1)"]
        C2["counter[2] (Core 2)"]
    end
    Core0["Core 0 write"] -->|"needs M state → invalidate others"| Line
    Core1["Core 1 write"] -->|"invalidate Core 0 copy"| Line
    Fix["Padding 128B / per-thread local + aggregate"] -.-> Line
```

## 7. Частые ошибки

- «Оптимизировать» без бенчмарка: padding раздувает память и может ухудшить locality для читателей.
- Делать бенчмарк, в котором JIT держит счётчик в регистре (без volatile/side effect) — false sharing не проявится.
- Падить только 64 байта на Intel/Apple — adjacent-line prefetch / 128-байтные линии.
- Забыть, что `struct` в массиве — это inline-данные (соседи!), а `class` — отдельные объекты (но тоже могут оказаться рядом).
- Путать с true sharing: общий `Interlocked`-счётчик не вылечить padding'ом — только шардингом.

## 8. Применение в проектах

- **ASP.NET Core:** самописные метрики per-request (`Interlocked.Increment` на массиве счётчиков по endpoint) — используй `System.Diagnostics.Metrics` (SDK агрегирует эффективно) или шардинг по `GetCurrentProcessorId`.
- **Микросервисы / high-throughput обработка:** ring buffer'ы, per-worker статистика в batch-процессорах, parallel-агрегации (`Parallel.For` с `localInit/localFinally` — встроенный паттерн «local then publish»). См. [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07 — конвейеры и параллелизм]].
- **Umbraco:** практически не встречается; актуально лишь в кастомных high-RPS кэшах/счётчиках просмотров.

## 9. Практическое задание

1. Запусти бенчмарк (`dotnet run -c Release`) на своей машине; запиши результаты для 2, 4, 8 потоков.
2. Измени `Size` на 64 и сравни (adjacent-line prefetch эффект на Intel).
3. Linux: `perf c2c record -- dotnet bench.dll` и `perf c2c report` — найди HITM на линии массива ⚠️ (нужен perf с поддержкой c2c и права).
4. Найди в `ConcurrentQueueSegment.cs` `PaddedHeadAndTail` и объясни, почему head и tail разнесены.

## 10. Senior/Lead вопросы

- Чем false sharing отличается от true sharing и lock contention? Как отличить метриками?
- Почему runtime падит до 128 байт на x64?
- Когда лучше шардинг, а когда «не делить вообще» (local + aggregate)?
- Какая цена padding'а?

## 11. Официальные источники

- [source.dot.net — ConcurrentQueueSegment (PaddedHeadAndTail)](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Collections/Concurrent/ConcurrentQueueSegment.cs)
- Intel® 64 and IA-32 Optimization Reference Manual — *false sharing*, adjacent cache line prefetch
- Toub — *Performance Improvements in .NET Core 2.0* (ConcurrentQueue redesign)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/interlocked|Interlocked]] · [[05 — Threading and Concurrency/Topics/concurrent-collections|Concurrent Collections]]
- [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]] · [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл false sharing бенчмарком.
- [ ] Могу объяснить MESI на пальцах.
- [ ] Записал зависимость от CPU.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
