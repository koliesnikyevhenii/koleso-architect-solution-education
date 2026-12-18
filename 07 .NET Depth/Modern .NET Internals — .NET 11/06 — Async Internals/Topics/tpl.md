---
title: "TPL"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# TPL

> [!summary] Коротко
> **Task Parallel Library** (.NET 4.0): `Task`/`Task<T>` как универсальное «обещание результата», `TaskScheduler` как политика выполнения, `TaskFactory`, `TaskCompletionSource`, `Parallel.*` и PLINQ для data parallelism. TPL — фундамент, на котором стоит `async/await`. Главное различие: **task parallelism (CPU)** vs **promise-style task (I/O)** — один тип, два разных мира. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Состав TPL:
- **`Task` / `Task<T>`** — объект с состоянием (`Created → WaitingForActivation/WaitingToRun → Running → RanToCompletion | Faulted | Canceled`), результатом/исключением и списком продолжений.
- **Delegate tasks** (`Task.Run`, `TaskFactory.StartNew`) — несут делегат, исполняемый `TaskScheduler`.
- **Promise tasks** (`TaskCompletionSource<T>`, async-методы, I/O) — делегата нет, их завершает внешний код.
- **`TaskScheduler`** — абстракция «куда поставить делегат»: `ThreadPoolTaskScheduler` (default), `SynchronizationContextTaskScheduler` (`FromCurrentSynchronizationContext`), `ConcurrentExclusiveSchedulerPair`, свои.
- **`Parallel.For/ForEach/Invoke`, `Parallel.ForEachAsync` (.NET 6), PLINQ** — data parallelism поверх тех же задач.
- TPL Dataflow — отдельный пакет `System.Threading.Tasks.Dataflow`.

## 2. Зачем это нужно

- Правильный выбор API: `Task.Run` для CPU-работы вне request-потока UI; **не** для I/O; `Parallel.ForEachAsync` для ограниченного параллелизма I/O.
- Понимание, что «Task ≠ поток»: promise task не занимает поток вообще.
- Диагностика: `Task.Factory.StartNew(async () => ...)` возвращает `Task<Task>` — классический баг «не дождались».

## 3. Как работает под капотом

- `Task.Run(action)` = `StartNew(action, CancellationToken.None, TaskCreationOptions.DenyChildAttach, TaskScheduler.Default)` + авто-`Unwrap` для async-лямбд.
- `ThreadPoolTaskScheduler.QueueTask` → `ThreadPool.UnsafeQueueUserWorkItemInternal(task, preferLocal: …)`: задача, созданная на потоке пула, кладётся в **локальную очередь потока** (LIFO для владельца, work-stealing FIFO для остальных), иначе — в глобальную очередь. `TaskCreationOptions.PreferFairness` → глобальная очередь.
- `LongRunning` → **отдельный выделенный поток** (`Thread`), не пул. Нужен для блокирующих бесконечных циклов.
- `Task.Wait()`/`.Result` на незавершённой задаче: сначала попытка **inlining** (если задача ещё в очереди этого планировщика — выполнить её на текущем потоке), затем спин + `ManualResetEventSlim` в `m_contingentProperties`.
- `Parallel.For`: делит диапазон на части, «реплицирует» рабочую задачу на потоки пула, ограничение — `ParallelOptions.MaxDegreeOfParallelism`; вызывающий поток тоже участвует.

## 4. История и сравнение платформ

- **.NET 4.0 (2010):** TPL, `Parallel`, PLINQ, `CancellationToken`, `ConcurrentQueue`.
- **.NET 4.5:** `Task.Run`, `Task.FromResult`, `WhenAll/WhenAny`, `Task.Delay`, `async/await`.
- **.NET Core 2.x–3.0:** снижение размера `Task`, `AsyncStateMachineBox`, локальные очереди оптимизированы.
- **.NET 6:** managed portable ThreadPool (C# вместо native), `Parallel.ForEachAsync`, `Task.WaitAsync`.
- **.NET 9:** `Task.WhenEach`. **.NET 11:** API TPL не менялся принципиально; Runtime Async меняет только реализацию async-методов, `Task` остаётся границей.

## 5. Пример C# / IL

```csharp
// CPU-bound: правильно
int[] data = Enumerable.Range(0, 10_000_000).ToArray();
long sum = 0;
Parallel.For(0, data.Length, () => 0L,
    (i, _, local) => local + data[i],
    local => Interlocked.Add(ref sum, local));     // thread-local агрегат без contention

// I/O-bound: ограниченный параллелизм
await Parallel.ForEachAsync(urls, new ParallelOptions { MaxDegreeOfParallelism = 8 },
    async (url, ct) => await http.GetStringAsync(url, ct));

// Баг: Task<Task> — внешний таск завершится сразу
Task<Task> bad = Task.Factory.StartNew(async () => await Task.Delay(1000));
await bad;            // прошло мгновенно
await bad.Unwrap();   // ждёт 1 сек; или просто Task.Run(async () => ...)
```

Наблюдение: в `dotnet-counters monitor System.Runtime` во время `Parallel.For` растёт `ThreadPool Thread Count` до ~числа ядер и `ThreadPool Completed Work Item Count`.

## 6. Схема

```mermaid
flowchart TD
    A["Task.Run / StartNew"] --> B{"TaskScheduler"}
    B -->|Default| C["ThreadPool"]
    C --> D["Local queue (LIFO, owner thread)"]
    C --> E["Global queue (FIFO)"]
    D -.work stealing.-> F["Other workers"]
    B -->|LongRunning| G["Dedicated Thread"]
    B -->|FromCurrentSynchronizationContext| H["UI thread via Post"]
    I["TaskCompletionSource / async / IO"] --> J["Promise Task: no delegate, no thread"]
```

## 7. Частые ошибки

- `Task.Run` в ASP.NET Core «чтобы было асинхронно» — переносит работу на другой поток пула того же пула: +1 переключение, 0 выигрыша.
- `StartNew` без явного `TaskScheduler` → берётся `TaskScheduler.Current` (может оказаться UI-планировщик).
- `StartNew(async ...)` без `Unwrap`.
- `Parallel.ForEach` с async-лямбдой → `async void`, исключения роняют процесс; используй `ForEachAsync`.
- `LongRunning` для async-метода: поток выделяется только до первого `await`, дальше — бесполезен.
- Shared-состояние в `Parallel.For` без thread-local агрегата → contention / false sharing.

## 8. Применение в проектах

- **ASP.NET Core:** CPU-тяжёлая работа (генерация PDF, ресайз изображений) — в `BackgroundService`/очередь (`Channel<T>`), а не `Task.Run` внутри запроса.
- **Микросервисы:** fan-out к N сервисам → `WhenAll` с ограничением (`SemaphoreSlim` или `ForEachAsync`); иначе пик соединений и SNAT-exhaustion.
- **Umbraco:** массовая переиндексация/импорт контента — `Parallel.ForEachAsync` с малым DOP, т.к. ContentService и БД — общий ресурс; Examine-индексатор сам сериализует запись.

> [!tip] Архитектору
> Отдели CPU-bound и I/O-bound задачи на уровне дизайна: разные пулы/очереди, разные лимиты. Смешивание в одном ThreadPool — путь к starvation под нагрузкой.

## 9. Практическое задание

1. BenchmarkDotNet: сумма массива 10M — `for`, `Parallel.For` без thread-local, с thread-local, PLINQ `AsParallel().Sum()`. Добавь `[MemoryDiagnoser]` и `[ThreadingDiagnoser]`.
2. Воспроизведи `Task<Task>`-баг и проверь в отладчике статус внешнего/внутреннего таска.
3. `dotnet-counters monitor -n MyApp System.Runtime` во время `Parallel.For` и `ForEachAsync` с DOP=8: сравни thread count и queue length.

## 10. Senior/Lead вопросы

- Чем delegate task отличается от promise task с точки зрения ресурсов?
- Почему `Task.Run` использует `DenyChildAttach`, а `StartNew` — нет?
- Когда собственный `TaskScheduler` оправдан (и когда лучше `Channel<T>`)?

## 11. Официальные источники

- [Task Parallel Library (TPL)](https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/task-parallel-library-tpl)
- [Stephen Toub — Task.Run vs Task.Factory.StartNew](https://devblogs.microsoft.com/dotnet/task-run-vs-task-factory-startnew/)
- [Source: Task.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/Tasks/Task.cs)
- [Performance Improvements in .NET 6 — ThreadPool](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-6/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/task-internals|Task Internals]] · [[06 — Async Internals/Topics/continuewith|ContinueWith]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] · [[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]] · [[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]]
- Практика конвейеров: [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07 — Конвейеры и backpressure]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
