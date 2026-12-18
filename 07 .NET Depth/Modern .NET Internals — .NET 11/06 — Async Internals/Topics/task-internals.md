---
title: "Task Internals"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Task Internals

> [!summary] Коротко
> `Task` — reference-объект с компактным состоянием: `m_stateFlags` (статус + опции, меняются через `Interlocked`), `m_continuationObject` (null / одно продолжение / список / sentinel «завершён»), `m_action` + `m_stateObject` (для delegate tasks), `m_taskScheduler` и лениво создаваемый `ContingentProperties` (исключения, cancellation, wait-событие, parent). Самое дорогое — не сам Task, а то, что к нему цепляется при ожидании. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Контракт `Task`: однократно завершаемый объект (одно из `RanToCompletion`, `Faulted`, `Canceled`), который можно ждать многократно и конкурентно, и к которому можно добавить продолжения до или после завершения. Публичные гарантии: статус монотонен, результат неизменен после завершения, `Exception` — `AggregateException`, продолжения выполняются ровно один раз.

Implementation detail (CoreCLR, `Task.cs`): точные поля, их порядок, размер объекта, кеши `Task.FromResult`.

## 2. Зачем это нужно

- Понимать цену: `await` уже завершённого `Task` почти бесплатен; незавершённого — аллокация box'а state machine; `.Wait()` — возможная аллокация `ManualResetEventSlim` + блокировка потока.
- Объяснять «почему этот метод аллоцирует 72 байта на вызов» в профиле.
- Правильно кешировать: `Task.CompletedTask`, статические `Task<bool>`, свои кеши популярных результатов.

## 3. Как работает под капотом

Поля (CoreCLR, .NET 8–11, ⚠️ имена внутренние):

| Поле | Назначение |
|---|---|
| `m_taskId` | лениво присваиваемый Id (`Task.Id` — не бесплатен при первом обращении) |
| `m_stateFlags` | битовая маска: `TASK_STATE_STARTED`, `RAN_TO_COMPLETION`, `FAULTED`, `CANCELED`, `WAITINGFORACTIVATION`, опции создания |
| `m_action`, `m_stateObject` | делегат и state для delegate task |
| `m_taskScheduler` | планировщик для delegate task |
| `m_continuationObject` | `null` → одно продолжение (`Action`, `ITaskCompletionAction`, `TaskContinuation`, `IAsyncStateMachineBox`) → `List<object?>` → `s_taskCompletionSentinel` |
| `m_contingentProperties` | lazy: `ExecutionContext` (для delegate tasks), `TaskExceptionHolder`, `CancellationTokenRegistration`, `ManualResetEventSlim m_completionEvent`, parent / child count |
| `m_result` (`Task<T>`) | результат |

Ключевые алгоритмы:
- **Завершение** (`TrySetResult` и т.д.): CAS на `m_stateFlags` гарантирует единственного победителя → запись результата → `FinishContinuations`: `Interlocked.Exchange` продолжения на sentinel и запуск.
- **Добавление продолжения**: CAS в `m_continuationObject`; если увидели sentinel — задача уже завершена, продолжение исполняется сразу.
- **Wait**: `SpinThenBlockingWait` — короткий spin, затем `ManualResetEventSlim` в contingent properties.
- **Unobserved exceptions**: `TaskExceptionHolder` имеет финализатор; если исключение не было прочитано, при GC поднимается `TaskScheduler.UnobservedTaskException` (с .NET 4.5 процесс не падает по умолчанию).
- **Кеши**: `Task.CompletedTask`; `Task.FromResult(true/false)`; для `AsyncTaskMethodBuilder<T>` кешируются `default(T)` для ссылочных типов и небольшой диапазон `int` (⚠️ сейчас −1..8). `Task.FromResult` сам по себе для произвольных значений аллоцирует.

Размер объекта `Task<int>` на x64 — порядка 64–80 байт (⚠️ зависит от версии; проверь `dotnet-dump` → `dumpheap -stat`).

## 4. История и сравнение платформ

- **.NET Framework 4.x:** больше полей прямо в Task; async-метод = Task + boxed state machine + `MoveNextRunner` + делегат.
- **.NET Core 2.1:** `AsyncStateMachineBox<TStateMachine> : Task<TResult>` — один объект на async-вызов.
- **.NET Core 3.0+:** async-box хранится напрямую в `m_continuationObject` (без делегата).
- **.NET 6–9:** точечные улучшения (`WaitAsync`, `WhenAll` для span/`IEnumerable` без лишних копий, `WhenEach` в .NET 9).
- **.NET 11 Runtime Async:** граница остаётся `Task`, но промежуточные Task между runtime-async методами могут не создаваться (см. [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async]]).

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

static Task<int> Cached(int x) => Task.FromResult(x);            // аллокация, кроме особых кешей

static readonly Task<bool> s_true = Task.FromResult(true);         // свой кеш

static async Task<int> Fast(int x) => x;                          // sync completion: Task из кеша builder'а для -1..8 ⚠️

var t1 = Fast(5); var t2 = Fast(5);
Console.WriteLine(ReferenceEquals(t1, t2));   // ожидаемо True (кеш), для Fast(500) — False

// Видно поля через отладчик/рефлексию (только для обучения)
var f = typeof(Task).GetField("m_stateFlags", BindingFlags.NonPublic | BindingFlags.Instance);
Console.WriteLine(Convert.ToString((int)f!.GetValue(t1)!, 2));
```

Наблюдение: `ReferenceEquals` для малых int → `True` на .NET 11 (⚠️ implementation detail). Сними `dotnet-counters` → `gc-heap-alloc-rate`, вызвав `Fast(500)` в цикле.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> Created: new Task(...)
    [*] --> WaitingForActivation: promise / async
    Created --> WaitingToRun: Start()
    WaitingToRun --> Running: scheduler executes
    Running --> RanToCompletion
    Running --> Faulted
    Running --> Canceled
    WaitingForActivation --> RanToCompletion: TrySetResult
    WaitingForActivation --> Faulted: TrySetException
    WaitingForActivation --> Canceled: TrySetCanceled
    RanToCompletion --> [*]: FinishContinuations
    Faulted --> [*]
    Canceled --> [*]
```

## 7. Частые ошибки

- `.Result`/`.Wait()` на незавершённой задаче в request-пути → блокировка потока пула + аллокация wait-события → starvation.
- `Task.Id` в логах горячего пути — первая генерация Id стоит `Interlocked`.
- Полагаться на кеш `Task.FromResult` для конкретных значений — это деталь реализации.
- Создавать `new Task(...)` и забыть `Start()` — вечно `Created`; используй `Task.Run`.
- `Faulted` vs `Canceled`: `OperationCanceledException` внутри async-метода → `Canceled`, но в delegate task — только если токен совпадает с переданным в `Task.Run`.

## 8. Применение в проектах

- **ASP.NET Core:** middleware и фильтры часто завершаются синхронно — возвращай `Task.CompletedTask`, не `async` без await; кешируй частые результаты (`Task<bool>`).
- **Микросервисы:** heap-дамп под нагрузкой: миллионы `AsyncStateMachineBox` → «висящие» операции (нет таймаутов) — смотри `dumpasync`.
- **Umbraco:** кастомные `IContentFinder`/`INotificationAsyncHandler` выполняются на каждый запрос/событие — избегай лишних Task-аллокаций в синхронных ветках.

> [!tip] Архитектору
> `Task` — правильная граница API (универсальная, кешируемая, многократно ожидаемая). Отступать к `ValueTask` стоит только с доказанным hot path и аллокационным профилем.

## 9. Практическое задание

1. `dotnet-dump collect -p <pid>` во время нагрузки, затем `dotnet-dump analyze`: `dumpheap -stat -type Task`, `dumpasync -completed false` — найди незавершённые цепочки.
2. BenchmarkDotNet `[MemoryDiagnoser]`: `Task.FromResult(i)` для i = 5 и 500, `async` метод без await, `ValueTask`.
3. Подпишись на `TaskScheduler.UnobservedTaskException`, создай faulted Task без наблюдения, вызови `GC.Collect(); GC.WaitForPendingFinalizers();` — увидишь событие.

## 10. Senior/Lead вопросы

- Почему `m_continuationObject` — `object`, а не `List<Action>`?
- Чем отличается ожидание `Task` двумя потребителями от `ValueTask`?
- Что произойдёт с непрочитанным исключением и когда?

## 11. Официальные источники

- [Source: Task.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/Tasks/Task.cs)
- [Stephen Toub — How Async/Await Really Works](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)
- [Task-based Asynchronous Pattern](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/task-based-asynchronous-pattern-tap)
- [dotnet-dump / SOS dumpasync](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/continuations|Continuations]]
- Лаба: [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
