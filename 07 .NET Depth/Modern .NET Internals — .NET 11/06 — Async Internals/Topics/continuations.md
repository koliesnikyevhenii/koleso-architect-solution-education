---
title: "Continuations"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Continuations

> [!summary] Коротко
> Продолжение — «что выполнить, когда операция завершится». В .NET это объект в `Task.m_continuationObject`: `IAsyncStateMachineBox` (await в async-методе), `Action`, `TaskContinuation` (ContinueWith, SyncContext/TaskScheduler-await) или `ITaskCompletionAction` (WhenAll/WhenAny). Главный вопрос продолжения — **где и когда** оно выполнится: **inline** на завершающем потоке или **поставлено в очередь** (ThreadPool, SynchronizationContext, TaskScheduler). Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Типы продолжений в CoreCLR (⚠️ внутренние имена):

| Объект в `m_continuationObject` | Кто регистрирует | Где выполняется |
|---|---|---|
| `IAsyncStateMachineBox` | `await` без захваченного контекста | inline на завершающем потоке (если разрешено), иначе ThreadPool |
| `SynchronizationContextAwaitTaskContinuation` | `await` при не-null `SynchronizationContext.Current` | `SyncContext.Post` (если не тот же контекст) |
| `TaskSchedulerAwaitTaskContinuation` | `await` внутри задачи с нестандартным `TaskScheduler` | `TaskScheduler` |
| `ContinueWithTaskContinuation` | `ContinueWith` | по `TaskContinuationOptions` + scheduler |
| `ITaskCompletionAction` | `WhenAll`, `WhenAny`, `Wait` (completion event) | inline, без пользовательского кода |

## 2. Зачем это нужно

- Объяснять «загадочные» эффекты: продолжение выполнилось **внутри** `tcs.SetResult()` и заблокировало производителя; deadlock на UI; неожиданный stack dive.
- Выбирать `TaskCreationOptions.RunContinuationsAsynchronously` для TCS и `SemaphoreSlim`-подобных примитивов.
- Понимать стоимость: inline = быстро и без переключения, но чужой код на твоём потоке.

## 3. Как работает под капотом

Когда Task завершается (`TrySetResult` и т.п.) → `FinishContinuations` → `RunContinuations(object continuationObject)`:
1. Если у Task флаг `RunContinuationsAsynchronously` — **все** продолжения ставятся в очередь (ThreadPool/контекст), никогда inline.
2. Иначе для `IAsyncStateMachineBox`: `AwaitTaskContinuation.RunOrScheduleAction(box, allowInlining)` — inline, если текущий поток может (не внутри другого `SynchronizationContext`/scheduler'а) и **хватает стека** (`RuntimeHelpers.TryEnsureSufficientExecutionStack`). Если стек глубок — продолжение уходит в ThreadPool (защита от stack overflow в длинных цепочках sync-завершений).
3. Для `SynchronizationContextAwaitTaskContinuation` — если текущий контекст совпадает и inlining разрешён — inline, иначе `Post`.
4. Продолжения выполняются **под `ExecutionContext`**, захваченным при регистрации (box хранит EC; при null — дефолтный).

На I/O: завершение сокета/файла приходит на поток пула (IOCP/epoll), и он же inline выполняет продолжение await'а → твой код продолжает работать на этом потоке. Это и есть «нет отдельного потока для ожидания».

Runtime Async (.NET 11, preview): продолжения async-методов — runtime-managed continuation-объекты, создаваемые только при suspension и (по Learn) переиспользуемые между точками await; на границе с `Task` поведение планирования то же.

## 4. История и сравнение платформ

- **.NET 4.0:** только `ContinueWith`.
- **.NET 4.5:** `await`-продолжения, захват `SynchronizationContext`; **.NET 4.6** — `TaskCreationOptions.RunContinuationsAsynchronously`.
- **.NET Core 2.1/3.0:** box как продолжение (без `Action`), меньше аллокаций.
- **.NET 8:** `ConfigureAwaitOptions.ForceYielding` — явное «всегда асинхронно».
- **.NET Framework ASP.NET:** `AspNetSynchronizationContext` — продолжения сериализованы по запросу; в ASP.NET Core контекста нет → продолжения на ThreadPool.

## 5. Пример C# / IL

```csharp
// Демонстрация inline-продолжения внутри SetResult
var tcs = new TaskCompletionSource<int>();               // без RunContinuationsAsynchronously
var consumer = Task.Run(async () =>
{
    await tcs.Task;
    Console.WriteLine($"consumer on {Environment.CurrentManagedThreadId}");
    Thread.Sleep(2000);                                    // «тяжёлое» продолжение
});

await Task.Delay(100);
Console.WriteLine($"producer on {Environment.CurrentManagedThreadId}");
var sw = Stopwatch.StartNew();
tcs.SetResult(1);                                          // продолжение выполнится ЗДЕСЬ
Console.WriteLine($"SetResult took {sw.ElapsedMilliseconds} ms");   // ~2000 ms

// Исправление:
var safe = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
```

Наблюдение: Id потоков producer и consumer совпадают; `SetResult` занимает ~2 c. С `RunContinuationsAsynchronously` — ~0 мс.

## 6. Схема

```mermaid
flowchart TD
    C["Task completes: TrySetResult"] --> F["FinishContinuations"]
    F --> Q{"RunContinuationsAsynchronously?"}
    Q -->|yes| TP["queue to ThreadPool / context"]
    Q -->|no| K{"continuation kind"}
    K -->|"state machine box"| S{"stack OK and no foreign context?"}
    S -->|yes| IN["inline MoveNext on completing thread"]
    S -->|no| TP
    K -->|"SyncContext await"| P["SynchronizationContext.Post"]
    K -->|"ContinueWith"| O["by options + TaskScheduler"]
```

## 7. Частые ошибки

- TCS без `RunContinuationsAsynchronously` в библиотечном коде → потребители выполняются под твоими locks (deadlock) или на твоём I/O-потоке.
- Вызывать `SetResult` под `lock` → продолжение потребителя выполнится под этим lock'ом.
- Полагаться на «продолжение будет на другом потоке» — не гарантировано ни в ту, ни в другую сторону.
- Длинная цепочка sync-завершающихся await'ов в рекурсии — runtime защищается переходом в пул, но это скачок latency.

## 8. Применение в проектах

- **ASP.NET Core:** продолжения идут inline на I/O-потоках пула — тяжёлая CPU-работа после `await ReadAsync` занимает этот поток; это нормально, пока нет блокировок.
- **Микросервисы:** request/response поверх очереди (RabbitMQ RPC, correlation id) — TCS обязательно с `RunContinuationsAsynchronously`, иначе consumer-поток клиента выполняет бизнес-логику.
- **Umbraco:** собственные кеш-примитивы «single-flight» (одна загрузка на ключ, остальные ждут TCS) — тот же флаг.

> [!tip] Архитектору
> Политика продолжений — часть контракта компонента. Для любых примитивов синхронизации и in-process RPC фиксируй: «продолжения потребителей никогда не выполняются на потоке производителя».

## 9. Практическое задание

1. Запусти пример выше; затем с `RunContinuationsAsynchronously`. Запиши Id потоков и время `SetResult`.
2. Сними `dotnet-trace collect --providers System.Threading.Tasks.TplEventSource:0x3:5` (⚠️ ключевые слова проверь в документации TplEventSource) и посмотри события `TaskWaitContinuationStarted`.
3. Найди в своём проекте все `new TaskCompletionSource` (`grep -rn "new TaskCompletionSource"`) и проверь флаг.

## 10. Senior/Lead вопросы

- Когда inline-продолжение полезно и когда опасно?
- Почему runtime проверяет глубину стека перед inline-выполнением?
- Чем `ForceYielding` отличается от `Task.Yield()`?

## 11. Официальные источники

- [Stephen Toub — How Async/Await Really Works (continuations)](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)
- [Source: TaskContinuation.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/Tasks/TaskContinuation.cs)
- [TaskCreationOptions.RunContinuationsAsynchronously](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.taskcreationoptions)
- [Runtime async — C#](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/continuewith|ContinueWith]] · [[06 — Async Internals/Topics/configureawait|ConfigureAwait]] · [[06 — Async Internals/Topics/task-internals|Task Internals]]
- [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
