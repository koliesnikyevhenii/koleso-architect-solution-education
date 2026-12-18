---
title: "TaskScheduler"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# TaskScheduler

> [!summary] Коротко
> `TaskScheduler` — абстракция «где выполнить делегатный `Task`». По умолчанию это `ThreadPoolTaskScheduler` (= [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool]]). Главная ловушка — **`TaskScheduler.Current`**, который неявно используют `Task.Factory.StartNew` и `ContinueWith`. Для async-кода важнее [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]], но await тоже учитывает нестандартный `TaskScheduler.Current`.

> [!tip] Архитектору
> Свой scheduler — редкий, но мощный инструмент: ограничение конкуренции для подсистемы, эксклюзивный «актор» без locks (`ConcurrentExclusiveSchedulerPair`), детерминированные тесты. В сервисном коде обычно лучше Channels/`SemaphoreSlim` — их проще наблюдать.

## 1. Что это такое

Абстрактный класс с тремя ключевыми методами:
- `QueueTask(Task)` — принять задачу на выполнение;
- `TryExecuteTaskInline(Task, bool taskWasPreviouslyQueued)` — можно ли выполнить синхронно на текущем потоке (при `Wait`, при синхронной continuation);
- `GetScheduledTasks()` — для отладчика.
Плюс `TryExecuteTask(Task)` (protected) — запускает задачу, `MaximumConcurrencyLevel`.

Встроенные: `TaskScheduler.Default` (пул), `TaskScheduler.FromCurrentSynchronizationContext()` (обёртка над SyncContext для UI), `ConcurrentExclusiveSchedulerPair` (reader/writer-подобная пара планировщиков).

Касается только **делегатных** задач (`Task.Run`, `StartNew`, `ContinueWith`). Promise-задачи (`async` методы, `TaskCompletionSource`) не «выполняются» на scheduler — их continuations выбирают контекст при `await`.

## 2. Зачем это нужно

- Понять баг «`StartNew` внутри continuation выполнился на UI-потоке/эксклюзивном scheduler».
- Строить ограниченную по параллелизму обработку без явных locks.
- Понимать `LongRunning` (выделенный поток) и inlining (почему `Wait` иногда выполняет задачу «у себя»).

## 3. Как работает под капотом

1. `Task.Run(f)` = `Task.Factory.StartNew(f, CancellationToken.None, TaskCreationOptions.DenyChildAttach, TaskScheduler.Default)` — всегда пул.
2. `Task.Factory.StartNew(f)` без scheduler = `TaskScheduler.Current`: если код уже внутри задачи, запущенной на кастомном scheduler, новая задача пойдёт **туда же**.
3. `ThreadPoolTaskScheduler.QueueTask`:
   - `LongRunning` → **новый выделенный поток** (`new Thread`, background), пул не трогается;
   - иначе `ThreadPool.UnsafeQueueUserWorkItemInternal(task, preferLocal: !PreferFairness)` → локальная или глобальная очередь ([[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]]).
4. `Task.Wait()` → `InternalWait` → сначала пробует **inlining**: `scheduler.TryExecuteTaskInline` — пул разрешает, если задача не начата (и может вынуть её из локальной очереди). Иначе — spin, затем блокировка на событии.
5. `await task` с `ConfigureAwait(true)`: awaiter захватывает `SynchronizationContext.Current`, а если его нет — **`TaskScheduler.Current`, если он не Default**; продолжение ставится туда.
6. `ConcurrentExclusiveSchedulerPair`: два scheduler'а — `ConcurrentScheduler` (до N параллельно) и `ExclusiveScheduler` (одна задача, никто из concurrent не работает). Внутри — свои очереди и «processing» задачи на нижележащем scheduler. Для async-методов эксклюзивность держится только между await-ами (каждый кусок — отдельная задача).
7. `TaskScheduler.UnobservedTaskException` — событие для исключений из задач, которые никто не наблюдал (после финализации Task). С .NET 4.5 процесс не падает.

## 4. История и сравнение платформ

- **.NET Framework 4.0:** TPL, `TaskScheduler`, `StartNew`, `ContinueWith`, падение процесса на unobserved exceptions.
- **4.5:** `Task.Run`, async/await, unobserved не роняет процесс, `ConcurrentExclusiveSchedulerPair`.
- **.NET Core:** те же API; `TaskScheduler.Default` реализован поверх managed пула (.NET 6+).
- **.NET 11:** Runtime Async меняет устройство async-методов, но не публичный контракт `TaskScheduler` ⚠️ (поведение await при нестандартном `TaskScheduler.Current` проверь на `runtime-async=on`).
- Аналоги: Java `Executor`, Kotlin `CoroutineDispatcher`, Rx `IScheduler`.

## 5. Пример C# / IL

```csharp
// Ловушка TaskScheduler.Current + полезный ConcurrentExclusiveSchedulerPair
var pair = new ConcurrentExclusiveSchedulerPair(TaskScheduler.Default, maxConcurrencyLevel: 4);
var factory = new TaskFactory(pair.ExclusiveScheduler);

int counter = 0; // защищён эксклюзивным scheduler'ом — без lock
var work = Enumerable.Range(0, 1000).Select(_ => factory.StartNew(() =>
{
    counter++;
    // ❌ StartNew без scheduler → TaskScheduler.Current = ExclusiveScheduler!
    Task.Factory.StartNew(() => Console.WriteLine($"inner on {TaskScheduler.Current.Id}"));
    // ✅ Task.Run → всегда TaskScheduler.Default
})).ToArray();

await Task.WhenAll(work);
Console.WriteLine($"counter = {counter}"); // 1000

// Ограничитель параллелизма для CPU-задач подсистемы
var limited = new TaskFactory(pair.ConcurrentScheduler);
await Task.WhenAll(Enumerable.Range(0, 20).Select(i => limited.StartNew(() => Thread.SpinWait(1_000_000))));
```

Ожидаемое наблюдение: `inner on` печатает id эксклюзивного scheduler — внутренняя задача сериализована вместе с внешними (неожиданная потеря параллелизма; при `Wait` внутри — возможный deadlock). `counter` ровно 1000 без lock.

## 6. Схема

```mermaid
flowchart TB
    R["Task.Run"] --> D["TaskScheduler.Default"]
    SN["Task.Factory.StartNew / ContinueWith"] --> CUR{"TaskScheduler.Current"}
    CUR -->|"вне задачи"| D
    CUR -->|"внутри задачи на кастомном"| CS["Custom / Exclusive scheduler"]
    D -->|LongRunning| DT["Dedicated Thread"]
    D -->|"default"| LQ["Local queue (PreferFairness=false)"]
    D -->|PreferFairness| GQ["Global queue"]
    W["task.Wait()"] -->|TryExecuteTaskInline| INL["выполнить на текущем потоке"]
```

## 7. Частые ошибки

- `Task.Factory.StartNew(async () => ...)` — возвращает `Task<Task>`; без `Unwrap()` ждёшь только до первого await. Используй `Task.Run` (он разворачивает).
- `StartNew`/`ContinueWith` без явного `TaskScheduler` в библиотеке → зависимость от `Current` вызывающего.
- `LongRunning` для async-метода: выделенный поток живёт только до первого `await`, дальше продолжения идут в пул — бессмысленная трата потока.
- Свой scheduler без учёта inlining → reentrancy и обход ограничения параллелизма.
- Ожидать, что `ExclusiveScheduler` защищает async-метод целиком: между await'ами другие задачи могут вклиниться.

## 8. Применение в проектах

- **ASP.NET Core:** `TaskScheduler.Current` = Default, SyncContext нет — проблемы проявляются в библиотеках, вызываемых и из UI/тестов. Правило: в своём коде только `Task.Run` и `await`; `StartNew` — только с явным scheduler и опциями.
- **Микросервисы:** долгоживущий consumer → `BackgroundService` с async-циклом; если библиотека синхронная — выделенный поток (`LongRunning` для **синхронного** делегата) и `Channel` для передачи работы.
- **Umbraco:** legacy-код из Framework часто содержит `Task.Factory.StartNew(...).Wait()` — заменить на async или на явный выделенный поток; это кандидат на starvation ([[05 — Threading and Concurrency/Topics/threadpool-starvation|Starvation]]).

## 9. Практическое задание

1. Запусти пример, подтверди «inner on» с эксклюзивным scheduler. Замени на `Task.Run` и сравни.
2. Напиши `LimitedConcurrencyTaskScheduler` (≈60 строк, пример есть в docs `TaskScheduler` class) и сравни его с `ConcurrentExclusiveSchedulerPair(maxConcurrencyLevel: 2)` по throughput через BenchmarkDotNet.
3. В отладчике VS открой окно *Tasks* / *Parallel Stacks*, остановись внутри эксклюзивной задачи и посмотри очереди scheduler'а.
4. Проверь: `LongRunning` + `async` лямбда — сколько времени живёт выделенный поток (логируй `Thread.CurrentThread.IsThreadPoolThread` до и после `await`).

## 10. Senior/Lead вопросы

- Чем `Task.Run` отличается от `Task.Factory.StartNew` по 3 параметрам?
- Когда await использует `TaskScheduler.Current`, а когда `SynchronizationContext`?
- Что такое task inlining и почему он может нарушить ограничение параллелизма?
- Когда `ConcurrentExclusiveSchedulerPair` лучше `lock`/`SemaphoreSlim`?

## 11. Официальные источники

- [TaskScheduler class (docs + пример LimitedConcurrencyLevelTaskScheduler)](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.taskscheduler)
- [Task schedulers — parallel programming](https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/task-schedulers)
- Stephen Toub — *Task.Run vs Task.Factory.StartNew* (devblogs, 2011); *ConfigureAwait FAQ* (2019)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[06 — Async Internals/Topics/tpl|TPL]] · [[06 — Async Internals/Topics/continuewith|ContinueWith]] · [[06 — Async Internals/Topics/task-internals|Task Internals]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Воспроизвёл ловушку `TaskScheduler.Current`.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
