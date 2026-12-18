---
title: "Garbage Collector"
status: not-started
difficulty: senior
estimated_hours: 17
week: 3
tags: [dotnet-internals, garbage-collector]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 3. Garbage Collector

> [!summary] Фокус недели
> Построить рабочую модель GC CoreCLR: **как аллоцируется память → что запускает сборку → как GC находит живое → почему бывают паузы и рост памяти**, и перевести её в архитектурные решения: режим GC и лимиты в Kubernetes, дизайн lifetimes данных, диагностируемость утечек. ~17 ч тем + 3 ч лабораторных (05, 06, 07).

## Результат недели

К концу недели ты без конспекта:
- рисуешь цикл allocation → trigger → suspend → mark → plan → compact/sweep → resume;
- объясняешь, сколько heap'ов и какой hard limit получит сервис в поде с заданными CPU/memory limits, и что меняет DATAS;
- по метрикам классифицируешь «память растёт» (managed leak / финализация / фрагментация / native) и находишь корень в дампе;
- пишешь мини-ADR «GC-конфигурация сервиса».

> [!warning] Уровень утверждений
> GC освобождает только недостижимую managed memory. Он не закрывает файлы/сокеты детерминированно и не исправляет удержание объектов через корни. Всё, что ниже про бюджеты, регионы, барьеры, — **implementation detail CoreCLR 11**; контракт — только «недостижимое когда-нибудь будет собрано».

## Ментальная модель подсистемы

```mermaid
flowchart TB
    subgraph App["Приложение"]
        NEW["new T()"] --> AC["per-thread allocation context<br/>(bump pointer)"]
        WB["obj.f = x → write barrier"] --> CARD["card table"]
    end
    AC -- "budget gen0/LOH исчерпан" --> TRIG["GC trigger"]
    LIM["Container limits<br/>CPU quota → heap count<br/>memory → HardLimit 75%"] --> MODE
    MODE["Режим: Workstation / Server / Server+DATAS"] --> TRIG
    TRIG --> SUS["SuspendEE (safe points)"]
    SUS --> MARK["Mark от корней:<br/>стеки (GC info), statics, handles,<br/>finalization queue, cards"]
    MARK --> PLAN["Plan: plugs/gaps"]
    PLAN --> CS{"compact или sweep?"}
    CS --> RES["RestartEE"]
    RES --> FIN["Finalizer thread"]
    subgraph Heap["Куча (regions, .NET 7+)"]
        G0["gen0"] --> G1["gen1"] --> G2["gen2"]
        LOH["LOH ≥ 85 000 B"]
        POH["POH (pinned)"]
        NGC["NonGC heap (.NET 8+)"]
    end
    BGC["Background GC: concurrent mark/sweep gen2"] -.-> G2
```

Три вопроса, к которым сводится любая GC-проблема:
1. **Сколько аллоцируем?** (allocation rate → частота gen0; LOH → частота gen2)
2. **Сколько живёт?** (live data size, mid-life crisis → стоимость mark и gen2)
3. **Сколько памяти разрешено?** (контейнерные лимиты, режим GC, DATAS → когда GC становится агрессивным)

## Порядок изучения

| # | Тема | Ч | Зачем в этом месте |
|---:|---|---:|---|
| 1 | [[03 — Garbage Collector/Topics/gc-architecture\|GC Architecture]] | 1.0 | общая карта, allocation context, suspension |
| 2 | [[03 — Garbage Collector/Topics/generational-gc\|Generational GC]] | 0.75 | гипотеза поколений, write barrier, card table |
| 3 | [[03 — Garbage Collector/Topics/generation-0-1-2\|Generation 0, 1, 2]] | 0.75 | бюджеты, promotion, эскалация |
| 4 | [[03 — Garbage Collector/Topics/small-object-heap\|Small Object Heap]] | 0.75 | быстрый путь аллокации, байты на запрос |
| 5 | [[03 — Garbage Collector/Topics/large-object-heap\|Large Object Heap]] | 0.75 | LOH → gen2-шторм |
| 6 | [[03 — Garbage Collector/Topics/pinned-object-heap\|Pinned Object Heap]] | 0.5 | pinning и POH |
| 7 | [[03 — Garbage Collector/Topics/gc-roots\|GC Roots]] | 1.0 | что держит объекты живыми |
| 8 | [[03 — Garbage Collector/Topics/mark-sweep-compact\|Mark, Sweep, Compact]] | 1.25 | фазы и их стоимость |
| 9 | [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc\|Server GC vs Workstation GC]] | 1.5 | **режимы и контейнеры (k8s)** |
| 10 | [[03 — Garbage Collector/Topics/background-gc\|Background GC]] | 0.75 | короткие паузы gen2, latency modes |
| 11 | [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes\|Dynamic Adaptation to Application Sizes]] | 1.5 | **DATAS — дефолт .NET 9+** |
| 12 | [[03 — Garbage Collector/Topics/finalization\|Finalization]] | 1.0 | цена финализаторов |
| 13 | [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable\|IDisposable and IAsyncDisposable]] | 1.0 | ресурсы ≠ память, DI ownership |
| 14 | [[03 — Garbage Collector/Topics/weak-references\|Weak References]] | 0.75 | weak/dependent handles |
| 15 | [[03 — Garbage Collector/Topics/memory-fragmentation\|Memory Fragmentation]] | 1.0 | heap ≫ live |
| 16 | [[03 — Garbage Collector/Topics/memory-leaks\|Memory Leaks]] | 1.5 | диагностика в production |
| 17 | [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11\|GC improvements in .NET 6–11]] | 1.0 | что меняет апгрейд |

Чеклист (для Dashboard):

- [ ] [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]]
- [ ] [[03 — Garbage Collector/Topics/generational-gc|Generational GC]]
- [ ] [[03 — Garbage Collector/Topics/generation-0-1-2|Generation 0, 1, 2]]
- [ ] [[03 — Garbage Collector/Topics/small-object-heap|Small Object Heap]]
- [ ] [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]]
- [ ] [[03 — Garbage Collector/Topics/pinned-object-heap|Pinned Object Heap]]
- [ ] [[03 — Garbage Collector/Topics/gc-roots|GC Roots]]
- [ ] [[03 — Garbage Collector/Topics/mark-sweep-compact|Mark, Sweep, Compact]]
- [ ] [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server GC vs Workstation GC]]
- [ ] [[03 — Garbage Collector/Topics/background-gc|Background GC]]
- [ ] [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|Dynamic Adaptation to Application Sizes]]
- [ ] [[03 — Garbage Collector/Topics/finalization|Finalization]]
- [ ] [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable and IAsyncDisposable]]
- [ ] [[03 — Garbage Collector/Topics/weak-references|Weak References]]
- [ ] [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]]
- [ ] [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]]
- [ ] [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11|GC improvements in .NET 6–11]]

Если времени мало (минимум архитектора, ~7 ч): 1 → 3 → 5 → 7 → 9 → 11 → 16.

## Ключевые числа и дефолты (.NET 11, 64-bit)

| Параметр | Значение | Настройка |
|---|---|---|
| Порог LOH | 85 000 байт | `System.GC.LOHThreshold` |
| Минимальный объект | 24 байта (x64) | — |
| Размер региона SOH / UOH | 4 МБ / 32 МБ | `GCRegionSize` (env с .NET 7, runtimeconfig с .NET 10) |
| Резерв VA под регионы | 256 ГБ (или 2× RAM, если RAM > 256 ГБ); 5× hard limit, если он задан | `GCRegionRange` |
| Hard limit в контейнере | max(20 МБ, **75%** memory limit) | `GCHeapHardLimit`, `GCHeapHardLimitPercent` |
| High memory load | 90% (до 97% на машинах ≥ 80 ГБ) | `GCHighMemPercent` |
| Режим по умолчанию | console — Workstation; Web SDK — Server | `ServerGarbageCollection` |
| Background GC | включён | `ConcurrentGarbageCollection` |
| DATAS | вкл. для Server GC с .NET 9; выключается явным `GCHeapCount` | `GarbageCollectionAdaptationMode` / `DOTNET_GCDynamicAdaptationMode` |
| DATAS target TCP | 2% | `GCDTargetTCP` (.NET 9+) |
| DATAS conserve memory | 5 (если не задан) | `GCConserveMemory` (0–9) |
| Heap count Server GC | = CPU процесса (cgroup quota, округление вверх; **не** requests); максимум 1024 | `GCHeapCount`, `DOTNET_PROCESSOR_COUNT` |

Env-переменные GC читаются в **hex** (`DOTNET_GCHeapCount=10` = 16 heap'ов), runtimeconfig — в decimal.

## GC в контейнерах — минимум для архитектора

```mermaid
flowchart LR
    L["Pod spec"] --> CPU["limits.cpu"]
    L --> MEM["limits.memory"]
    CPU -- "нет limit → все ядра ноды" --> PC["Environment.ProcessorCount"]
    PC --> HC["Server GC heaps<br/>(DATAS: 1..PC)"]
    MEM --> HL["GC HardLimit = 75%"]
    MEM --> NAT["25%: стеки, JIT-код,<br/>native libs, NativeMemory"]
    HL --> OOM1["OutOfMemoryException<br/>внутри процесса"]
    NAT --> OOM2["OOMKilled ядром"]
```

1. Всегда задавай **CPU limit** (или `DOTNET_PROCESSOR_COUNT`) — иначе Server GC видит ядра ноды.
2. **Memory limit** = пиковый heap / 0.75 + native-запас; для сервисов с большим native (ONNX, image processing, gRPC native) понижай `GCHeapHardLimitPercent`.
3. На .NET 9+ оставляй **DATAS** включённым по умолчанию; выключай осознанно (startup-критичные, выделенные VM, gen2-тяжёлые batch).
4. Маленькие поды (≤ 1 CPU) фактически работают как Workstation; для воркеров ≤ 256 МБ — Workstation явно + `GCConserveMemory`.
5. Удаляй устаревшие `GCHeapCount`/`gcConcurrent=0` при апгрейде — первый тихо выключает DATAS.
6. `GC.RefreshMemoryLimit()` (.NET 8+) — при in-place resize пода.
7. Подробно: [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation]], [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]].

## Что архитектор должен знать vs deep-dive

| Архитектору обязательно | Deep-dive (для perf-инженера / интервью уровня runtime) |
|---|---|
| Частота GC ∝ allocation rate; паузы ∝ живым данным | Устройство allocation helpers, allocation quantum |
| Поколения, LOH → gen2, mid-life crisis | Card table/card bundles, варианты write barrier |
| Режимы GC, DATAS, лимиты контейнера, hard limit 75% | Формула BCD, TCP, `GCDGen0Growth*` knobs |
| BGC не сжимает; фрагментация от pinning/LOH | Brick table, mark list, vxsort, plug tree |
| Корни и типовые утечки; как снять дамп в k8s | GC info JIT, fully/partially interruptible code |
| `IDisposable` ownership в DI, финализаторы = антипаттерн | f-reachable queue, short/long weak порядок |
| Что меняет апгрейд .NET 8 → 10 → 11 | PR-уровень изменений .NET 11 |

## Практика

Лабораторные главы из [[11 — Practical Labs/00 — Practical Labs]]:
- [[11 — Practical Labs/05--gc-generations|05 — GC Generations]] — после тем 1–6;
- [[11 — Practical Labs/06--diagnose-memory-leak|06 — Diagnose Memory Leak]] — после тем 7 и 16;
- [[11 — Practical Labs/07--server-vs-workstation-gc|07 — Server vs Workstation GC]] — после тем 9 и 11 (обязательно в Docker с `--cpus`/`--memory`);
- [[11 — Practical Labs/15--profile-asp-net-core-api|15 — Profile ASP.NET Core API]] — в конце курса, GC-часть по метрикам этой главы.

Фиксируй SDK/runtime, ОС, CPU, режим GC, лимиты контейнера и команду запуска. Не превращай один замер в универсальное утверждение.

Инструменты недели: `dotnet-counters` (`System.Runtime`), `dotnet-trace --profile gc-verbose` / `gc-collect` + PerfView GCStats, `dotnet-gcdump`, `dotnet-dump` (`dumpheap -stat`, `gcroot`, `finalizequeue`, `gchandles`, `eeheap -gc`), BenchmarkDotNet `[MemoryDiagnoser]`, `GC.GetGCMemoryInfo()`, `GC.GetConfigurationVariables()`.

Пересечения с другими курсами (здесь — механика, там — практика):
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Zero-Allocation — BenchmarkDotNet]], [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Memory и владение буферами]];
- [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP — пулы и строки]], [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP — потоковый I/O]].

## Ошибки и анти-паттерны

- `GC.Collect()` в production-коде «для освобождения памяти».
- Переносить GC-настройки из старых runbook'ов без проверки (особенно `GCHeapCount`).
- Под без CPU limit с Server GC; memory limit впритык к heap.
- Кеши на `WeakReference`; static-коллекции без вытеснения; события без отписки.
- Пользовательские финализаторы вместо `SafeHandle`; пропущенный `Dispose`.
- Сериализация больших ответов в `string` (LOH) вместо стриминга.
- Выводы о памяти из Debug-сборки.

## Применение

- **ASP.NET Core:** метрики `dotnet.gc.*` рядом с RPS/p99; бюджет аллокаций на запрос для критичных API; стриминг вместо буферизации; DI-ownership.
- **Микросервисы:** CPU/memory limits + режим GC + DATAS как часть Helm-шаблона и ADR; runbook снятия дампа в k8s; `dotnet-monitor` с триггерами.
- **Umbraco:** content cache и Examine = большой gen2; оценивай heap после прогрева и после массовой публикации; `ICoreScope`/`EnsureUmbracoContext` — всегда `using`; апгрейд на .NET 10 LTS приносит DATAS — планируй нагрузочный тест.

## Вопросы Senior/Lead

- Сервис в поде (`limits: cpu 2, memory 1Gi`) на 64-ядерной ноде: сколько heap'ов, какой hard limit, что будет при утечке 900 МБ native-памяти?
- После апгрейда .NET 8 → 10 gen0 GC стало в 5 раз больше, а память упала на 40%. Это регрессия? Что проверить?
- p99 вырос с 40 до 300 мс, CPU в норме. Как за час доказать или опровергнуть вклад GC?
- Как спроектировать кеш на 3 ГБ так, чтобы он не делал full GC дорогими?
- Почему объект с финализатором переживает лишнюю сборку и как это видно в дампе?

## Источники

- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [Fundamentals of garbage collection](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [GC config settings](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [DATAS](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/datas) · [Preparing for the .NET 10 GC — Maoni Stephens](https://devblogs.microsoft.com/dotnet/preparing-for-dotnet-10-gc/)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Debug a memory leak](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-memory-leak)
- [Maoni Stephens — mem-doc](https://github.com/Maoni0/mem-doc) · [Pro .NET Memory Management](https://prodotnetmemory.com/)
- [runtime](https://github.com/dotnet/runtime) · [learn](https://learn.microsoft.com/ru-ru/dotnet/)

## Связанные заметки

- [[00 — Dashboard]]
- [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]] · [[02 — Memory Management/Topics/object-memory-layout|Object memory layout]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторные 05, 06, 07 и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET (5 → 11).
- [ ] Написал мини-ADR «GC-конфигурация» для одного своего сервиса (режим, DATAS, CPU/memory limits, HardLimitPercent).
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
