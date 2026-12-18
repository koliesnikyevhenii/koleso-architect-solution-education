---
title: "ThreadPool Internals"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ThreadPool Internals

> [!summary] Коротко
> ThreadPool в .NET 6+ — **managed «portable thread pool»** (C# в `System.Private.CoreLib`): глобальная lock-free очередь + **локальные work-stealing очереди** на каждый worker, **LIFO-семафор** для пробуждения потоков, алгоритм **Hill Climbing** для выбора числа потоков и **Gate thread**, который раз в ~500 ms проверяет starvation. Почти всё в ASP.NET Core (Kestrel, continuations после `await`, таймеры) исполняется здесь. Глава: [[05 — Threading and Concurrency/00 — Threading and Concurrency]].

> [!tip] Архитектору
> Пул — общий ресурс процесса, как connection pool БД. Каждое решение «заблокировать поток», «запустить `Parallel.For` в запросе», «поднять MinThreads» — это решение о **ёмкости всего сервиса**. Знание инъекции потоков объясняет, почему сервис «замерзает» на десятки секунд после пика и почему k8s-проба убивает здоровый под.

## 1. Что это такое

Контракт: `ThreadPool.QueueUserWorkItem`/`UnsafeQueueUserWorkItem`, `Task.Run`, `TaskScheduler.Default`, таймеры (`System.Threading.Timer`), I/O completions — всё сводится к **work item**, который выполнит какой-то background-поток пула. Гарантий порядка нет, гарантии «сразу» нет. Числом потоков управляет runtime между `MinThreads` (по умолчанию = `Environment.ProcessorCount`) и `MaxThreads` (по умолчанию 32767 на 64-bit).

Всё остальное — implementation detail: имена классов (`PortableThreadPool`, `ThreadPoolWorkQueue`, `HillClimbing`, `GateThread`) и константы ниже могут меняться между версиями.

## 2. Зачем это нужно

- Амортизировать цену создания потока (см. [[05 — Threading and Concurrency/Topics/os-threads-vs-managed-threads|OS vs managed threads]]).
- Держать число **активных** потоков около числа ядер: больше потоков на CPU-bound работе = больше context switches и cache misses, а не больше throughput.
- Автоматически компенсировать **блокирующую** работу инъекцией потоков — ценой задержки (это и есть корень [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]]).

## 3. Как работает под капотом

**Очереди** (`ThreadPoolWorkQueue`):
1. **Global queue** — `ConcurrentQueue<object>` (сегментированный lock-free ring buffer). Сюда идут items, поставленные *не* с пула (Kestrel I/O, таймеры, `QueueUserWorkItem(..., preferLocal:false)` — по умолчанию). В новых версиях есть отдельная high-priority очередь ⚠️ (детали версии проверь в source.dot.net).
2. **Local queues** — у каждого worker свой `WorkStealingQueue` (deque на массиве). Task, созданный на потоке пула (`Task.Run` внутри work item, continuation после `await`), кладётся **в локальную очередь** этого потока: owner работает с хвостом **LIFO** без lock, воры забирают с головы **FIFO** — см. [[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]].
3. `TaskCreationOptions.PreferFairness` заставляет класть Task в глобальную очередь.

**Цикл worker'а** (`ThreadPoolWorkQueue.Dispatch`):
1. Взять из своей локальной очереди (LIFO) → из global (FIFO) → попытаться **украсть** у других (обход начинается со случайного индекса).
2. Выполнять items пачкой, но не дольше **кванта ~30 ms** (`DispatchQuantumMs`), затем вернуться в пул — это даёт Hill Climbing шанс уменьшить число потоков и сохраняет справедливость.
3. Если работы нет — поток спинит немного и засыпает на **`LowLevelLifoSemaphore`**. LIFO: будится последний уснувший поток (у него «тёплый» кэш), лишние потоки дольше спят и через **~20 s** простоя завершаются.
4. Механизм **thread request**: при постановке item пул будит не больше одного дополнительного потока за раз (`_hasOutstandingThreadRequest`), чтобы не устроить «thundering herd».

**Сколько потоков** (`PortableThreadPool`):
- **Hill Climbing** — онлайн-оптимизация: периодически немного меняет целевое число потоков (`numThreadsGoal`, с синусоидальным «зондированием»), измеряет **throughput** (completed items/s) и двигается туда, где он выше. Решения видны как ETW/EventPipe событие `ThreadPoolWorkerThreadAdjustment/Adjustment` с `Reason`: `Warmup`, `Initializing`, `RandomMove`, `ClimbingMove`, `ChangePoint`, `Stabilizing`, `Starvation`, `ThreadTimedOut`, `CooperativeBlocking`.
- **Ниже MinThreads** новые потоки создаются **сразу**, по требованию.
- **Выше MinThreads** — только через Hill Climbing или **Gate thread**: отдельный поток просыпается каждые **~500 ms** и, если в очереди есть работа, а за интервал не завершился ни один item, поднимает goal (`Starvation`). Отсюда классическая кривая «+1–2 потока в секунду».
- **Cooperative blocking (.NET 6+)**: когда поток пула блокируется в `Task.Wait`/`.Result`/`GetAwaiter().GetResult()`, пул узнаёт об этом и добавляет потоки быстрее: до `ProcessorCount × ThreadsToAddWithoutDelay_ProcCountFactor` сверх MinThreads — без задержки, дальше с нарастающей задержкой `DelayStepMs` до `MaxDelayMs`; при нехватке физической памяти — медленнее (`Blocking.IgnoreMemoryUsage`, .NET 7). Работает **только** для ожидания Task, не для `Thread.Sleep`, sync I/O или `Monitor`.

**I/O:**
- **Windows:** completions от IOCP. В .NET 7 обработка IOCP переехала в managed portable pool ⚠️; с **.NET 8** можно делегировать всё Windows thread pool (`UseWindowsThreadPool`; для Native AOT на Windows это **default**). При нём `SetMinThreads/SetMaxThreads` не действуют.
- **Linux/macOS:** сокеты обслуживает `SocketAsyncEngine` (epoll/kqueue, свои потоки), который ставит продолжения в пул как work items.

**Контейнеры:** `Environment.ProcessorCount` учитывает CPU quota cgroup (округляя вверх), поэтому `--cpus=1` = MinThreads 1 — пул очень чувствителен к блокировкам. Override: `DOTNET_PROCESSOR_COUNT`.

## 4. История и сравнение платформ

| Версия | Что важно |
|---|---|
| .NET Framework 2.0–4.x | нативный пул в CLR; Hill Climbing появился в **4.0**; gate-инъекция ~2 потока/с |
| .NET Core 1–3.1 | всё ещё нативный (C++) worker pool; `IThreadPoolWorkItem`, `UnsafeQueueUserWorkItem(..., preferLocal)`, `ThreadPool.ThreadCount/PendingWorkItemCount/CompletedWorkItemCount` — **3.0** |
| **.NET 6** | managed portable thread pool по умолчанию на всех ОС; cooperative blocking injection; `Blocking.*` config |
| .NET 7 | IOCP на Windows в managed пуле ⚠️; `Blocking.IgnoreMemoryUsage` |
| **.NET 8** | `UseWindowsThreadPool` opt-in; Native AOT на Windows — Windows pool по умолчанию |
| .NET 9 | новые метрики `System.Runtime` meter: `dotnet.thread_pool.thread.count`, `.queue.length`, `.work_item.count` |
| .NET 10 | `DOTNET_ThreadPool_ForceMinWorkerThreads/ForceMaxWorkerThreads` env (hex) |
| **.NET 11** | принципиальных изменений алгоритма пула в release notes нет; косвенно: continuations пропускают capture/restore пустого `ExecutionContext`, библиотеки собраны с Runtime Async ⚠️ проверь Toub «Performance Improvements in .NET 11», раздел Threading |

Java `ForkJoinPool` устроен похоже (work-stealing deques), Go — M:N планировщик с локальными run queues на P.

## 5. Пример C# / IL

```csharp
// Наблюдаем локальную очередь (LIFO) vs глобальную (FIFO) и инъекцию потоков.
ThreadPool.GetMinThreads(out int minW, out int minIo);
Console.WriteLine($"CPU={Environment.ProcessorCount} MinWorker={minW} MinIO={minIo}");

await Task.Run(() =>
{
    // Мы на потоке пула → Task.Run кладёт в ЛОКАЛЬНУЮ очередь этого потока.
    for (int i = 0; i < 5; i++)
    {
        int n = i;
        Task.Run(() => Console.WriteLine($"local {n} on {Environment.CurrentManagedThreadId}"));
    }
    // preferLocal:false → глобальная очередь
    for (int i = 0; i < 5; i++)
    {
        int n = i;
        ThreadPool.UnsafeQueueUserWorkItem(_ => Console.WriteLine($"global {n}"), null, preferLocal: false);
    }
    Thread.Sleep(200); // держим текущий поток: локальные items украдут другие воркеры
});

// Инъекция: заблокируем 4×CPU потоков и посмотрим, как растёт ThreadCount
var sw = System.Diagnostics.Stopwatch.StartNew();
for (int i = 0; i < Environment.ProcessorCount * 4; i++)
    ThreadPool.QueueUserWorkItem(_ => Thread.Sleep(10_000));
for (int s = 0; s < 10; s++)
{
    Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms threads={ThreadPool.ThreadCount} " +
                      $"pending={ThreadPool.PendingWorkItemCount}");
    await Task.Delay(500);
}
```

Ожидаемое наблюдение: до MinThreads потоки появляются мгновенно, дальше `ThreadCount` растёт ступеньками примерно раз в 0.5–1 s (`Thread.Sleep` не включает cooperative blocking). Если заменить `Thread.Sleep` на `Task.Delay(10_000).Wait()` — рост заметно быстрее (cooperative blocking). Порядок вывода `local` часто обратный (LIFO), когда их выполняет владелец.

## 6. Схема

```mermaid
flowchart TB
    subgraph Producers
        K["Kestrel / sockets / timers"] -->|enqueue| GQ[("Global queue<br/>ConcurrentQueue FIFO")]
        W1run["code on worker #1<br/>Task.Run / await continuation"] -->|push tail| LQ1[("Local deque W1<br/>LIFO owner")]
    end
    subgraph Workers
        W1["Worker #1"] -->|1. pop tail| LQ1
        W1 -->|2. dequeue| GQ
        W2["Worker #2"] -->|3. steal head| LQ1
        W2 --> LQ2[("Local deque W2")]
    end
    SEM["LowLevelLifoSemaphore<br/>(sleeping workers)"] -.wake.-> W2
    HC["Hill Climbing<br/>throughput → goal"] --> CTRL["numThreadsGoal"]
    GT["Gate thread every ~500ms<br/>starvation check"] --> CTRL
    CB["Cooperative blocking<br/>Task.Wait on pool thread"] --> CTRL
    CTRL -->|create / release| SEM
```

## 7. Частые ошибки

- «Пул сам добавит потоков, если надо» — добавит, но **медленно** выше MinThreads (сотни ms на поток).
- Поднимать `SetMinThreads(1000, …)` как «оптимизацию»: скрывает блокировки, увеличивает память и context switching; уместно лишь как временная мера с метриками.
- Использовать пул для бесконечных циклов (`while(true)` в `Task.Run`) — поток навсегда выбывает из ёмкости. Для этого `TaskCreationOptions.LongRunning` или выделенный поток.
- Ставить `UseWindowsThreadPool` и удивляться, что `SetMinThreads` «не работает».
- Мерить пул в Debug/под отладчиком или на ноутбуке с 16 ядрами, а прод — 2 vCPU в k8s.

## 8. Применение в проектах

- **ASP.NET Core:** каждый запрос — цепочка work items; блокировка в middleware/фильтре съедает поток пула. Дашборд: `dotnet.thread_pool.queue.length`, `thread.count`, `work_item.count` + p99 latency. Рост queue length при низком CPU = блокировки.
- **Микросервисы:** при CPU limit 1–2 MinThreads = 1–2. Решения: убрать блокировки; если есть неизбежная синхронная библиотека — вынести её на выделенные потоки/ограничить `SemaphoreSlim`; осознанно задать `ThreadPoolMinThreads` в csproj и задокументировать в ADR.
- **Umbraco:** синхронные API (`IContentService`, Examine/Lucene, `IScopeProvider` с SQL locks) вызываются на потоках пула; массовые операции в notification handlers или background jobs при высоком трафике конкурируют с запросами фронта — планируй их отдельно (hosted service с ограничением параллелизма, off-peak).

## 9. Практическое задание

1. Запусти пример в `dotnet run -c Release` на .NET 11; затем в Docker `--cpus=1` и `--cpus=4`. Запиши кривую `threads` по времени.
2. Сними `dotnet-counters monitor -p <PID> --counters System.Runtime` и найди `dotnet.thread_pool.*`.
3. Сними trace решений Hill Climbing:
   `dotnet-trace collect -p <PID> --providers Microsoft-Windows-DotNETRuntime:0x10000:4` (keyword `ThreadingKeyword` = 0x10000 ⚠️ проверь в docs) и открой в PerfView → события `ThreadPoolWorkerThreadAdjustment/Adjustment`, колонка `Reason`.
4. Повтори с `<UseWindowsThreadPool>true</UseWindowsThreadPool>` на Windows и с `<ThreadPoolMinThreads>64</ThreadPoolMinThreads>` — сравни.
5. Пройди [[11 — Practical Labs/10--threadpool-starvation|Lab 10 — ThreadPool Starvation]].

## 10. Senior/Lead вопросы

- Почему локальная очередь LIFO, а глобальная FIFO? Какие trade-offs это даёт (locality vs fairness)?
- Что делает Gate thread и почему без него starvation был бы deadlock?
- Почему cooperative blocking помогает при `.Result`, но не при `Thread.Sleep` или синхронном чтении файла?
- Когда разумно трогать MinThreads и как доказать это метриками?
- Как CPU limit в Kubernetes меняет поведение пула?

## 11. Официальные источники

- [Threading config settings (MinThreads, UseWindowsThreadPool, Blocking.*)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/threading)
- [The managed thread pool](https://learn.microsoft.com/en-us/dotnet/standard/threading/the-managed-thread-pool)
- [source.dot.net: PortableThreadPool](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/PortableThreadPool.cs), [ThreadPoolWorkQueue](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/ThreadPoolWorkQueue.cs)
- [Built-in metrics — System.Runtime](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime)
- Toub — *Performance Improvements in .NET 6* (раздел Threading: managed thread pool)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]] · [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]]
- [[06 — Async Internals/Topics/i-o-completion|I/O Completion]]
- [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу нарисовать схему очередей и регуляторов по памяти.
- [ ] Видел события `ThreadPoolWorkerThreadAdjustment` с причинами `Starvation`/`CooperativeBlocking` в своём trace.
- [ ] Записал различия .NET Framework → .NET 6 → .NET 8 без неподтверждённых обобщений.
- [ ] Могу объяснить влияние CPU limit контейнера на пул.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
