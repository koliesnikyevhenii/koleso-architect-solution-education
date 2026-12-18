---
title: "Memory Profiling"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Profiling

> [!summary] Коротко
> Memory profiling отвечает на два разных вопроса, которые часто путают: **(1) кто аллоцирует** (allocation rate → GC-давление → CPU и паузы) и **(2) кто удерживает** (retained → рост кучи, утечки, OOM). Для первого — allocation sampling (`gc-verbose`, MemoryDiagnoser, VS Allocation), для второго — снимки кучи (gcdump, heap dump) и пути к корням. Плюс третий мир — native-память. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Карта памяти процесса .NET:

| Слой | Как увидеть |
|---|---|
| GC heap: gen0/1/2, LOH (≥ 85 000 B), POH | `dotnet.gc.last_collection.heap.size{gen}`, gcdump, `eeheap -gc` |
| Фрагментация (free-объекты) | `dotnet.gc.last_collection.heap.fragmentation.size`, `dumpheap -stat` → `Free` |
| Committed, но не используемый GC | `dotnet.gc.last_collection.memory.committed_size` |
| Native: runtime (JIT, loader heaps), стеки потоков, native libs, `NativeMemory`, unmanaged буферы | working set − GC committed; `eeheap -loader`, OS-инструменты |

**Allocation profiling** — где и сколько создаётся; **retention profiling** — что живо и почему.

## 2. Зачем это нужно

- Высокий allocation rate → частые gen0 GC → CPU и tail latency (каждая GC — stop-the-world для gen0/1).
- Объекты, пережившие gen0 «случайно» (mid-life crisis) → дорогие gen1/gen2 GC.
- Утечка → рост gen2/LOH → OOM или OOMKilled в контейнере.
- LOH-аллокации больших массивов → gen2 GC + фрагментация.

## 3. Как работает под капотом

- **Allocation sampling:** GC выделяет память кусками **allocation context** (~8 KB на поток) bump-pointer-ом; при исчерпании контекста идёт slow path. Событие `GCAllocationTick` срабатывает примерно каждые **~100 KB** аллокаций на поток и несёт тип и стек последнего объекта — статистическая выборка, не каждый объект. Профиль `gc-verbose` = GC + `GCSampledObjectAllocation`. В .NET 10 появился keyword `allocationsampling` (0x80000000000) ⚠️ — сверить, что именно он даёт (randomized sampling вместо фиксированного 100 KB).
- **Precise counting:** `GC.GetAllocatedBytesForCurrentThread()` / `GC.GetTotalAllocatedBytes(precise: true)` — основа `[MemoryDiagnoser]` в BenchmarkDotNet.
- **Retention:** снимок графа (gcdump/heap dump) → алгоритм **dominator tree** (PerfView, VS, dotMemory) считает retained size: сколько освободится, если убрать ссылку.
- **Containers:** GC видит cgroup limit; `GCHeapHardLimit` по умолчанию 75 % лимита; Server GC + DATAS (.NET 9+ по умолчанию) адаптирует число куч к нагрузке ([[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]]).

## 4. История и сравнение платформ

- **.NET Framework:** CLR Profiler, PerfView, ANTS/dotMemory; perfmon `# Bytes in all Heaps`.
- **.NET Core 3.0+:** EventPipe-аллокации, `dotnet-gcdump`, `GC.GetGCMemoryInfo()`.
- **.NET 5:** POH (pinned object heap); **.NET 7:** GC regions вместо segments (меньше фрагментации, другой вывод SOS).
- **.NET 8:** `GC.RefreshMemoryLimit()`, DATAS (opt-in); **.NET 9:** DATAS по умолчанию для Server GC; runtime-метрики Meter `System.Runtime`.
- **.NET 10–11:** ⚠️ детали allocation sampling и новых GC-настроек — сверить в [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11|GC Improvements 6–11]].

## 5. Пример C# / IL

Аллокационный антипаттерн в hot path и исправление:

```csharp
// До: string.Split + LINQ + boxing → ~N аллокаций на строку
static int SumCsvBad(string line) =>
    line.Split(',').Select(int.Parse).Where(x => x > 0).Sum();

// После: span-парсинг, 0 аллокаций
static int SumCsvGood(ReadOnlySpan<char> line)
{
    int sum = 0;
    foreach (var range in line.Split(','))           // .NET 9+: MemoryExtensions.Split → SpanSplitEnumerator
    {
        var v = int.Parse(line[range]);
        if (v > 0) sum += v;
    }
    return sum;
}
```

```bash
dotnet-trace collect -p <PID> --profile gc-verbose --duration 00:00:00:30
# PerfView: "GC Heap Alloc Ignore Free (Coarse Sampling)" → By Name → тип → стеки
dotnet-counters monitor -p <PID> --counters System.Runtime[dotnet.gc.heap.total_allocated,dotnet.gc.collections]
```

Ожидаемое наблюдение: rate `total_allocated` падает кратно, gen0 collections/sec — пропорционально. Точное «байт на вызов» мерь BenchmarkDotNet + MemoryDiagnoser (см. [[08 — Performance Engineering/Topics/memory-diagnoser|Memory Diagnoser]]); практика span-парсинга — [[Метапрограммирование и Zero-Allocation в .NET — курс/03 — Zero-allocation parsing|Zero-allocation parsing]].

## 6. Схема

```mermaid
flowchart TD
    Q{"Симптом памяти"} -->|"много GC, CPU в GC"| A["Allocation profiling<br/>gc-verbose / VS Allocation / MemoryDiagnoser"]
    Q -->|"heap растёт"| R["Retention profiling<br/>gcdump ×2 diff → dominators → gcroot"]
    Q -->|"RSS растёт, heap нет"| N["Native<br/>eeheap, threads, NativeMemory, OS tools"]
    Q -->|"heap стабилен, committed растёт"| F["Фрагментация / LOH / POH<br/>fragmentation.size, dumpheap Free"]
    A --> X["Уменьшить аллокации: pool, Span, кэш, struct"]
    R --> Y["Разорвать ссылку: отписка, лимит кэша, lifetime DI"]
```

## 7. Частые ошибки

- Лечить утечку уменьшением аллокаций (и наоборот) — это разные проблемы.
- Сравнивать working set с GC heap и паниковать.
- Ставить `ArrayPool` везде: аренда без `Return` = утечка, `Return` дважды = порча данных.
- `GC.Collect()` в коде «для экономии памяти».
- Игнорировать LOH: `new byte[100_000]` в каждом запросе → gen2 GC.
- Профилировать в Debug или на тестовых данных в 100 раз меньше prod.

## 8. Применение в проектах

- **ASP.NET Core:** большие JSON → `MemoryStream`/`string` на LOH; решение — streaming (`System.Text.Json` с `PipeReader`, `IAsyncEnumerable`), `RecyclableMemoryStream`, ограничение размера тела. Кэши: `IMemoryCache` с `SizeLimit`, HybridCache (.NET 9).
- **Микросервисы:** memory limit + `GCHeapHardLimitPercent`/`GCConserveMemory` подбираются по замеру, а не «по ощущениям»; Workstation vs Server GC для маленьких pod-ов.
- **Umbraco:** published cache и Examine индексы держат значимую часть кучи; рост LOH на media/upload; Block List сериализация. Пулы и Pipelines для обработки данных — [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP: Память без аллокаций]].

> [!tip] Архитектору
> Решение «кэшировать в процессе или выносить в Redis», «Server или Workstation GC», «какой memory limit у pod» — это memory-profiling решения. Требуй цифры: retained size кэша, allocation rate на RPS, % time in GC.

## 9. Практическое задание

1. Эндпоинт с `SumCsvBad` под нагрузкой: `dotnet-counters` — запиши allocation rate и gen0/sec.
2. `dotnet-trace --profile gc-verbose` → найди топ-3 аллоцируемых типа и их стеки в PerfView.
3. Замени на `SumCsvGood`, повтори; рассчитай байт/запрос = Δtotal_allocated / Δrequests.
4. Retention: пример утечки из [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] → diff → dominators.
5. Запусти в Docker с `--memory=256m`, посмотри `GC.GetGCMemoryInfo().TotalAvailableMemoryBytes` и heap hard limit.

## 10. Senior/Lead вопросы

- Как отличить allocation-проблему от retention-проблемы по метрикам?
- Почему allocation sampling статистический и чем это опасно для выводов?
- Что такое retained size и dominator tree?
- RSS 2 GB, GC heap 400 MB — где остальное и как это доказать?

## 11. Официальные источники

- [Debug a memory leak](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-memory-leak) · [Debug high CPU usage](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-highcpu)
- [GC configuration](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Maoni Stephens — GC blog / mem-doc](https://github.com/Maoni0/mem-doc)
- [Runtime events: GC](https://learn.microsoft.com/en-us/dotnet/fundamentals/diagnostics/runtime-garbage-collection-events)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/memory-diagnoser|Memory Diagnoser]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]]
- [[03 — Garbage Collector/Topics/large-object-heap|LOH]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]] · [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]]
- [[11 — Practical Labs/06--diagnose-memory-leak]] · [[11 — Practical Labs/05--gc-generations]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Разделяю allocation / retention / native / fragmentation по метрикам.
- [ ] Нашёл и убрал аллокации в hot path с цифрами до/после.
- [ ] Нашёл утечку по dominator tree.
- [ ] Обосновал memory limit и режим GC для своего сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
