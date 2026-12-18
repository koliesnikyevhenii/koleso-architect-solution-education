---
title: "Threading and Concurrency"
status: not-started
difficulty: senior
estimated_hours: 20
week: 5
tags: [dotnet-internals, threading-and-concurrency]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 5. Threading and Concurrency

> [!summary] Фокус недели
> Построить одну связную модель: **кто выполняет код** (OS thread → ThreadPool → TaskScheduler/SyncContext), **как потоки договариваются** (Monitor/Lock, SemaphoreSlim, Interlocked, memory model) и **как это ломается в production** (starvation, deadlock, race, false sharing). Центр главы — **ThreadPool internals и starvation**: это самый частый «необъяснимый» инцидент .NET-сервисов.

> [!tip] Архитектору
> Конкуренция внутри процесса — это вопрос **ёмкости** (пул — общий ресурс, как connection pool) и **инвариантов** (где живёт состояние и кто его пишет). Большинство правильных архитектурных ответов — не «какой lock», а «как убрать общее изменяемое состояние»: immutable snapshot, single writer, очередь, БД с optimistic concurrency.

## Результат недели

К концу недели ты можешь без конспекта: нарисовать устройство ThreadPool (очереди, Hill Climbing, Gate thread, cooperative blocking); по трём метрикам отличить starvation от CPU saturation и deadlock; найти блокировку/deadlock в `dotnet-dump`; объяснить, что гарантирует .NET memory model; выбрать примитив синхронизации под задачу и обосновать это в ADR.

> [!warning] Уровень утверждений
> Параллелизм — несколько одновременно работающих потоков; concurrency — корректность взаимодействия. Начинай с инвариантов, затем выбирай примитив. Имена внутренних классов (`PortableThreadPool`, `WorkStealingQueue`, `AwareLock`) и константы (500 ms, 30 ms, 20 s) — implementation detail; в заметках они помечены и могут меняться между версиями.

## Учебные темы

- [ ] [[05 — Threading and Concurrency/Topics/os-threads-vs-managed-threads|OS Threads vs Managed Threads]]
- [ ] [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]]
- [ ] [[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]]
- [ ] [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]]
- [ ] [[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]]
- [ ] [[05 — Threading and Concurrency/Topics/monitor|Monitor]]
- [ ] [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]]
- [ ] [[05 — Threading and Concurrency/Topics/mutex|Mutex]]
- [ ] [[05 — Threading and Concurrency/Topics/semaphoreslim|SemaphoreSlim]]
- [ ] [[05 — Threading and Concurrency/Topics/interlocked|Interlocked]]
- [ ] [[05 — Threading and Concurrency/Topics/volatile|Volatile]]
- [ ] [[05 — Threading and Concurrency/Topics/memory-barriers|Memory Barriers]]
- [ ] [[05 — Threading and Concurrency/Topics/net-memory-model|.NET Memory Model]]
- [ ] [[05 — Threading and Concurrency/Topics/race-conditions|Race Conditions]]
- [ ] [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]]
- [ ] [[05 — Threading and Concurrency/Topics/false-sharing|False Sharing]]
- [ ] [[05 — Threading and Concurrency/Topics/executioncontext|ExecutionContext]]
- [ ] [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]
- [ ] [[05 — Threading and Concurrency/Topics/concurrent-collections|Concurrent Collections]]
- [ ] [[05 — Threading and Concurrency/Topics/system-threading-channels|System.Threading.Channels]]

Связанные заметки vault вне курса: [[Race condition]] (базовые примеры гонок) · [[Когда использовать конкаренси коллекции в апи]] (когда concurrent-коллекции в API вообще нужны).

## Модель подсистемы

```mermaid
flowchart TB
    subgraph Sources["Откуда приходит работа"]
        K["Kestrel / sockets (epoll, IOCP)"]
        TM["Timers"]
        AW["await continuations"]
        TR["Task.Run / QueueUserWorkItem"]
    end
    subgraph Routing["Куда отправить продолжение"]
        SC["SynchronizationContext<br/>(UI, Blazor; нет в ASP.NET Core)"]
        TS["TaskScheduler<br/>(Default = ThreadPool)"]
        EC["ExecutionContext<br/>(AsyncLocal flows with work)"]
    end
    subgraph Pool["ThreadPool (.NET 6+ managed)"]
        GQ[("Global queue FIFO")]
        LQ[("Local deques LIFO + work stealing")]
        W["Workers ≈ MinThreads = CPU"]
        HC["Hill Climbing + Gate thread (~500ms)<br/>+ cooperative blocking"]
    end
    subgraph Sync["Как потоки договариваются"]
        LK["Lock / Monitor (thin lock → SyncBlock)"]
        SS["SemaphoreSlim (async)"]
        IL["Interlocked / Volatile (memory model)"]
        CC["Concurrent collections / Channels"]
    end
    Sources --> Routing --> Pool
    W --> Sync
    W -->|"OS threads 1:1"| OS["OS scheduler / CPU cores / caches (MESI)"]
    Sync -.->|"misuse"| F["Starvation · Deadlock · Race · False sharing"]
```

## Порядок изучения

| # | Блок | Темы | Почему так |
|---|---|---|---|
| 1 | Кто выполняет код | OS vs managed threads → **ThreadPool Internals** → Work Stealing → **ThreadPool Starvation** → TaskScheduler | фундамент: пул — центр всего; starvation — сразу после механики, пока она свежая |
| 2 | Контексты | ExecutionContext → SynchronizationContext | связывает пул с async (глава 06) |
| 3 | Примитивы | Monitor → System.Threading.Lock → SemaphoreSlim → Mutex | от дешёвого внутрипроцессного к межпроцессному |
| 4 | Низкий уровень | Interlocked → Volatile → Memory Barriers → .NET Memory Model → False Sharing | от API к контракту и железу |
| 5 | Отказы и структуры | Race Conditions → Deadlocks → Concurrent Collections → Channels | применение всего выше в дизайне |

Рекомендуемый ритм при 10–12 ч/нед: блоки 1–2 (≈7 ч) + Lab 10 в первую неделю; блоки 3–5 (≈10 ч) + Lab 15 во вторую. Главу можно читать параллельно с [[06 — Async Internals/00 — Async Internals|06 — Async Internals]] — ExecutionContext/SyncContext там раскрыты со стороны `await`.

## Ключевые числа и значения по умолчанию

| Параметр | Значение | Примечание |
|---|---|---|
| `MinThreads` worker / IO | `Environment.ProcessorCount` | в контейнере учитывает CPU limit (округление вверх) |
| `MaxThreads` worker | 32767 (64-bit) | |
| Инъекция выше MinThreads | Gate thread ~каждые **500 ms** при отсутствии прогресса | implementation detail |
| Cooperative blocking | .NET 6+; настройки `System.Threading.ThreadPool.Blocking.*` | только для ожидания `Task` |
| Квант dispatch worker'а | ~30 ms | implementation detail |
| Простой потока до выхода | ~20 s | implementation detail |
| Default stack reserve | 1.5 MB Windows/macOS, 8 MB Linux | настраивается с **.NET 10** |
| Uncontended `lock` / `Interlocked` | единицы–десятки ns | contended — сотни ns–µs |
| `Mutex.WaitOne` | syscall, ~µs | |
| Cache line | 64 B (x64), 128 B (Apple M); runtime падит до 128 | |
| `UseWindowsThreadPool` | opt-in с .NET 8; default для Native AOT на Windows | |

Метрики (.NET 9+ meter `System.Runtime`): `dotnet.thread_pool.thread.count`, `dotnet.thread_pool.queue.length`, `dotnet.thread_pool.work_item.count`, `dotnet.monitor.lock_contentions`.

## Что должен знать архитектор vs deep-dive

| Must know (архитектор / lead) | Deep-dive (по желанию, для ревью инфраструктурного кода) |
|---|---|
| Пул — общий ресурс; как работает инъекция и почему блокировка = потеря ёмкости | Устройство `WorkStealingQueue`, `LowLevelLifoSemaphore`, причины Hill Climbing |
| Starvation: симптомы, метрики, runbook, профилактика | Точные константы и config-кнобы `Blocking.*` |
| Выбор примитива: `Lock` / `SemaphoreSlim` / Channel / `Interlocked` / immutable snapshot | Thin lock → SyncBlock, adaptive spin |
| Memory model на уровне «что безопасно без lock» | Барьеры x64/ARM64, Dekker, process-wide barrier |
| ExecutionContext как неявный канал данных и источник утечек | Реализация immutable `AsyncLocal` maps |
| Внутрипроцессная синхронизация ≠ распределённая (БД, distributed lock) | Unix-реализация named mutex |
| False sharing — когда throughput падает при росте ядер | `perf c2c`, padding-стратегии |

## Практика (11 — Practical Labs)

- [[11 — Practical Labs/10--threadpool-starvation|Lab 10 — ThreadPool Starvation]] — **обязательно**; используй три endpoint'а из [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] (`/good`, `/bad`, `/sleep`), нагрузку bombardier/k6, `dotnet-counters`, `dotnet-dump`.
- [[11 — Practical Labs/15--profile-asp-net-core-api|Lab 15 — Profile ASP.NET Core API]] — сними thread pool/lock-contention метрики и trace на реальном API.
- Мини-лабы внутри тем: false sharing benchmark, store-buffer litmus test, lock-ordering deadlock + `syncblk`, Channel `FullMode` под перегрузкой.

Фиксируй версии SDK/runtime, ОС, CPU/архитектуру, `--cpus` контейнера и команду запуска. Не превращай один замер в универсальное утверждение.

## Ошибки и анти-паттерны

- Sync-over-async (`.Result`, `.Wait()`, `GetAwaiter().GetResult()`) в request path.
- «Лечение» starvation `SetMinThreads` без устранения блокировок.
- `lock` на `this`/строке/`typeof`; I/O и колбэки под lock.
- `volatile` как замена атомарности; самописные lock-free структуры без stress-тестов на ARM64.
- In-memory lock/коллекция как защита инвариантов между репликами.
- Unbounded каналы/очереди между быстрым producer'ом и медленным consumer'ом.

## Применение

- **ASP.NET Core:** async all the way; дашборд `thread_pool.*` + p99; лимиты конкуренции (rate limiter / bulkhead); фоновая работа через Channel + `BackgroundService`; singleton-состояние — immutable snapshot или `ConcurrentDictionary`.
- **Микросервисы:** CPU limit → маленький MinThreads → высокая чувствительность к блокировкам; health probes, не зависящие от пула; распределённые инварианты — в БД (optimistic concurrency), идемпотентность, distributed locks (`[[Distributed Locks]]`).
- **Umbraco:** синхронные сервисы CMS (`IContentService`, Examine) на потоках пула; тяжёлые операции (импорт, ребилд индексов) — вне request path, с ограничением параллелизма; кастомные кэши — rebuild + атомарный swap; на load-balanced сайте side effects только на SchedulingPublisher ⚠️.

## Вопросы Senior/Lead

- Сервис: CPU 15%, p99 8 s, `queue.length` растёт. Диагноз, шаги, краткосрочное и долгосрочное решение?
- Почему `ConfigureAwait(false)` не лечит starvation, но лечит deadlock в WPF?
- Как гарантировать «ровно одна реплика выполняет job» и почему не `Mutex`?
- Где граница между «можно без lock» и «нужен lock» по .NET memory model?
- Как спроектировать приём 10k запросов/с с медленной обработкой без роста памяти?

## Источники

- [BOTR — Threading](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/threading.md)
- [dotnet/runtime — Memory-model.md](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- [Threading config settings](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/threading)
- [Debug ThreadPool starvation](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-threadpool-starvation)
- [Built-in metrics — System.Runtime](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime)
- [.NET 11 runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) (ExecutionContext skip, ConcurrentQueue fix, Unix named mutex fix, ARM64 LSE baseline)
- [ConfigureAwait FAQ](https://devblogs.microsoft.com/dotnet/configureawait-faq/) · [Introduction to Channels](https://devblogs.microsoft.com/dotnet/an-introduction-to-system-threading-channels/)
- [runtime](https://github.com/dotnet/runtime) · [learn](https://learn.microsoft.com/ru-ru/dotnet/) · [toub](https://devblogs.microsoft.com/dotnet/author/toub/)

## Связанные заметки

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Критерии завершения

- [ ] Объясняю устройство ThreadPool и starvation без заметки.
- [ ] Выполнил Lab 10 и сохранил условия эксперимента.
- [ ] Нашёл deadlock и блокирующие стеки в `dotnet-dump`.
- [ ] Сопоставил с .NET Framework и современным .NET.
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
