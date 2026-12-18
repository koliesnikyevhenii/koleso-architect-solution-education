---
title: "GC Architecture"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# GC Architecture

> [!summary] Коротко
> GC в CoreCLR — отдельный компонент (`gc.cpp`) за интерфейсами `IGCHeap` / `IGCToCLR`. Аллокация — bump pointer в per-thread allocation context; сборка — «остановить мир → пометить живое от корней → спланировать → сжать или вымести → возобновить». Физически куча с .NET 7 состоит из **regions**, логически — из SOH (gen0/1/2), LOH, POH и NonGC heap. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

**Контракт** (то, что гарантирует платформа): объект, недостижимый из корней, когда-нибудь будет освобождён; достижимый — не будет освобождён и сохранит идентичность, даже если GC переместит его в памяти. Больше ничего: ни момент сборки, ни порядок, ни запуск финализатора до выхода процесса не гарантированы.

**Реализация** (implementation detail CoreCLR 11):
- **Аллокатор**: у каждого потока есть `alloc_context` с парой `alloc_ptr` / `alloc_limit`. `new` в быстром пути = сдвинуть указатель и записать MethodTable. Когда окно (allocation quantum, порядка нескольких КБ ⚠️) исчерпано — slow path в GC за новым окном.
- **Сборщик**: tracing, generational, mostly-compacting, с background-режимом для gen2.
- **Логические кучи**: SOH (Small Object Heap, поколения 0/1/2), LOH (≥ 85 000 байт), POH (pinned, .NET 5+), вместе LOH+POH = **UOH** (user old heap). Плюс **NonGC/frozen heap** (.NET 8+) для объектов, которые никогда не умирают: строковые литералы, `RuntimeType`, часть `static readonly`.
- **Физическая организация**: до .NET 6 — сегменты (ephemeral segment + gen2 segments); с .NET 7 на 64-bit Windows/Linux — **regions**: SOH-регион 4 МБ, UOH-регион в 8 раз больше (32 МБ). Регионы выделяются из заранее зарезервированного диапазона (`GCRegionRange`, по умолчанию 256 ГБ virtual reserve — не commit).
- **Вспомогательные структуры**: card table + card bundles (межпоколенческие ссылки), brick table (быстрый поиск объектов внутри региона), mark array (для background GC), free lists для gen2/UOH.

## 2. Зачем это нужно

Почти все «загадочные» production-симптомы .NET-сервиса объясняются этой моделью:
- p99 latency скачет → pause от blocking gen2 или suspension, которая ждёт поток в tight loop без safe point;
- RSS пода растёт, а `gc-heap-size` стабилен → проблема в native memory, не в GC;
- pod убит OOMKilled при «свободной» куче → hard limit 75% и всё, что живёт вне GC heap;
- CPU 100% «в GC» → высокий allocation rate или Server GC с десятками heap в маленьком контейнере.

## 3. Как работает под капотом

Цепочка: `new T()` (C#) → IL `newobj` → JIT вызывает allocation helper (`CORINFO_HELP_NEWSFAST`, `..._NEWARR_1_VC` и т.п.) → быстрый путь в allocation context → при исчерпании `gc_heap::allocate_more_space` → если исчерпан **allocation budget** поколения 0 — `GarbageCollect`.

Цикл сборки:
1. **Trigger**: исчерпан бюджет gen0 (основная причина), бюджет LOH, `GC.Collect`, low-memory notification/ приближение к hard limit, `AddMemoryPressure`.
2. **Suspend (SuspendEE)**: managed-потоки должны дойти до safe point. Поток в preemptive mode (в native/syscall) не мешает; в cooperative mode его ждут — через GC poll, return address hijacking или fully interruptible code. Время suspension видно в событиях `GCSuspendEEBegin/End`.
3. **Mark**: обход от корней (стеки по GC info от JIT, регистры, GC handles, statics, finalization queue) + card table для ссылок «старое → молодое». Бит mark хранится в младшем бите указателя на MethodTable.
4. **Plan**: группировка живых объектов в **plugs**, расчёт: выгоднее сжимать (compact) или вымести (sweep).
5. **Relocate + Compact** или **Sweep**: при compact обновляются все ссылки и плаги копируются `memmove`; при sweep промежутки становятся free-объектами в free list.
6. **Resume (RestartEE)**, затем финализатор-поток получает f-reachable объекты.

**Write barrier**: каждая запись ссылки в поле объекта (`obj.Field = other`) компилируется JIT в вызов `CORINFO_HELP_ASSIGN_REF` / `CORINFO_HELP_CHECKED_ASSIGN_REF`, который помечает «карту», если записывается ссылка на эфемерный объект. Это цена generational GC, оплачиваемая на каждой записи; JIT устраняет барьер, если доказал, что пишет в стек (struct local) или `null`.

## 4. История и сравнение платформ

| Платформа | Модель |
|---|---|
| .NET Framework 1.0–4.x | тот же «дедушка» `gc.cpp`, сегменты; concurrent GC → background GC в 4.0 (workstation) / 4.5 (server) |
| .NET Core 2.0+ | standalone GC (`DOTNET_GCName`, загрузка `clrgc.dll`/`libclrgc.so`) ⚠️ |
| .NET 5 | POH, per-object-heap hard limits |
| .NET 7 | regions по умолчанию на 64-bit; сегментный GC доступен как `clrgc.dll` ⚠️ |
| .NET 8 | NonGC heap, DATAS opt-in, `GC.RefreshMemoryLimit` |
| .NET 9 | DATAS включён по умолчанию для Server GC; `System.GC.Path` |
| .NET 10–11 | тюнинг DATAS, write barriers (arm64 в 10; анализ heap-destination в 11), vxsort на Arm64 (11) |

**Mono** (Blazor WASM, часть mobile) использует другой GC — SGen с консервативным сканированием стека; выводы CoreCLR туда не переносить. **Native AOT** использует тот же GC, что и CoreCLR.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime;

Console.WriteLine($"Server={GCSettings.IsServerGC}, Latency={GCSettings.LatencyMode}");
foreach (var (k, v) in GC.GetConfigurationVariables())   // .NET 7+
    Console.WriteLine($"{k} = {v}");

long before = GC.GetAllocatedBytesForCurrentThread();
var o = new object();                                     // 24 байта на x64: header + MT + min payload
Console.WriteLine(GC.GetAllocatedBytesForCurrentThread() - before);

var info = GC.GetGCMemoryInfo();
Console.WriteLine($"Heap={info.HeapSizeBytes:N0} Committed={info.TotalCommittedBytes:N0} " +
                  $"Limit={info.TotalAvailableMemoryBytes:N0} Frag={info.FragmentedBytes:N0}");
```

IL для `new object()` — просто `newobj instance void [System.Runtime]System.Object::.ctor()`. Посмотри x64-asm через `DOTNET_JitDisasm="<Main>$"`: увидишь `call CORINFO_HELP_NEWSFAST` (для объекта без финализатора). Для класса с финализатором helper другой (`CORINFO_HELP_NEWFAST`, медленный путь регистрации в finalization queue) ⚠️ имена helper'ов зависят от версии.

## 6. Схема

```mermaid
flowchart TB
    subgraph Thread["Managed thread"]
        A["new T()"] --> B["alloc_context<br/>bump pointer"]
    end
    B -- "окно исчерпано" --> C["GC allocator<br/>allocate_more_space"]
    C -- "gen0 budget исчерпан" --> D["GarbageCollect"]
    D --> E["SuspendEE<br/>safe points"]
    E --> F["Mark от корней + card table"]
    F --> G["Plan: plugs/gaps"]
    G --> H{"compact?"}
    H -- да --> I["Relocate + Compact"]
    H -- нет --> J["Sweep → free list"]
    I --> K["RestartEE"]
    J --> K
    K --> L["Finalizer thread<br/>f-reachable queue"]
    subgraph Heap["GC heap (regions)"]
        S0["gen0"] --- S1["gen1"] --- S2["gen2"]
        U1["LOH"] --- U2["POH"]
        NG["NonGC heap"]
    end
```

## 7. Частые ошибки

- Считать, что GC «запускается по таймеру» или «когда мало памяти». Главный триггер — **бюджет аллокаций gen0**, т.е. GC частота ∝ allocation rate.
- Путать `GC heap size`, `committed` и RSS процесса. RSS включает JIT-код, стеки потоков, native-библиотеки, `NativeMemory`, mmap-файлы.
- Вызывать `GC.Collect()` «для освобождения памяти» в request path — это blocking full GC.
- Ожидать, что объект умрёт сразу после `= null` — он умрёт при следующей сборке **его** поколения.
- Переносить знания о Mono/Unity GC на CoreCLR.

## 8. Применение в проектах

- **ASP.NET Core**: мониторить метрики `dotnet.gc.collections`, `dotnet.gc.pause.time`, `dotnet.gc.heap.total_allocated`, `dotnet.gc.last_collection.heap.size` (встроенный meter `System.Runtime`, .NET 9+) рядом с RPS и p99 — корреляция pause ↔ p99 первый шаг любой perf-дискуссии.
- **Микросервисы/k8s**: архитектура GC определяет sizing — сколько памяти «съест» runtime при limit X (см. [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation]] и [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]]).
- **Umbraco**: published content cache и Examine/Lucene держат большой долгоживущий граф в gen2 — каждая full GC обходит его; оценивай размер gen2 после прогрева и частоту gen2.

> [!tip] Архитектору
> Решение «какой GC-режим и какие лимиты» — часть deployment-архитектуры наравне с выбором CPU/memory requests. Фиксируй его в ADR сервиса, а не в env-переменной «на всякий случай».

## 9. Практическое задание

1. Запусти пример выше как console (Workstation по умолчанию) и с `DOTNET_gcServer=1`. Сравни `GC.GetConfigurationVariables()` (ключи `ServerGC`, `HeapCount`, `GCRegionRange`, `GCRegionSize`, `GCHeapHardLimit`).
2. `docker run --memory=512m` с тем же образом — посмотри, как изменились `TotalAvailableMemoryBytes` и `GCHeapHardLimit` (ожидание: ~384 МБ = 75%).
3. `dotnet-counters monitor -n <app> System.Runtime` на нагрузочном цикле аллокаций — найди allocation rate и число gen0/1/2.
4. `dotnet-trace collect -n <app> --profile gc-verbose`, открыть в PerfView → GCStats: длительность suspension vs длительность GC.

Запиши: SDK/runtime, OS, CPU, режим GC, лимит контейнера.

## 10. Senior/Lead вопросы

- Почему частота GC пропорциональна allocation rate, а не размеру кучи? Что это значит для оптимизации?
- Чем suspension time отличается от GC time и как поток в tight loop без вызовов увеличивает pause?
- Что физически поменялось при переходе segments → regions и зачем?
- Где граница между «GC heap» и «память процесса» в контейнере?

## 11. Официальные источники

- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [Fundamentals of garbage collection](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [GC config settings](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Maoni Stephens — mem-doc](https://github.com/Maoni0/mem-doc)
- [Pro .NET Memory Management](https://prodotnetmemory.com/)

## 12. Связанные заметки

- [[03 — Garbage Collector/00 — Garbage Collector]]
- [[02 — Memory Management/Topics/object-memory-layout|Object memory layout]] · [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]]
- [[03 — Garbage Collector/Topics/mark-sweep-compact|Mark, Sweep, Compact]] · [[03 — Garbage Collector/Topics/gc-roots|GC Roots]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую цикл allocation → trigger → suspend → mark → plan → compact/sweep → resume без заметки.
- [ ] Объясняю, что такое allocation context и write barrier, и где они видны в asm.
- [ ] Получил `GC.GetConfigurationVariables()` в двух режимах и в контейнере.
- [ ] Отличаю heap size / committed / RSS.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
