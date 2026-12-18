---
title: "ContinueWith"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ContinueWith

> [!summary] Коротко
> `ContinueWith` — низкоуровневый API TPL для регистрации продолжения: создаёт **новый `Task`**, хранит `StandardTaskContinuation` в антецеденте и запускает делегат через `TaskScheduler` (по умолчанию — `TaskScheduler.Current`!). `await` решает ту же задачу иначе: продолжение = `MoveNext`, без нового Task на каждое ожидание и с другой политикой контекста. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

`Task.ContinueWith(Action<Task>, CancellationToken, TaskContinuationOptions, TaskScheduler)`:
- возвращает **continuation task**, который завершится после выполнения делегата;
- делегат получает антецедент (проверяй `IsFaulted`, `Exception` — это `AggregateException`);
- `TaskContinuationOptions`: `OnlyOnRanToCompletion`, `OnlyOnFaulted`, `NotOnCanceled`, `ExecuteSynchronously`, `RunContinuationsAsynchronously`, `LazyCancellation`, `DenyChildAttach`, `HideScheduler`.

Если условие (`OnlyOn…`) не выполнено — continuation task становится **Canceled**, а не «пропускается».

## 2. Зачем это нужно

- Читать код эпохи .NET 4.0 и библиотек, которые избегают state machine (иногда в hot path инфраструктуры).
- Писать комбинаторы без async-оверхеда (например, `task.ContinueWith(static (t, s) => …, state, …)` с нулём замыканий).
- Знать ловушки: в коде ревью `ContinueWith` почти всегда сигнал проверить scheduler и обработку ошибок.

## 3. Как работает под капотом

1. `ContinueWith` создаёт `ContinuationTaskFromTask` (Task с делегатом) и обёртку `ContinueWithTaskContinuation` (внутренний тип ⚠️ имя зависит от версии).
2. `antecedent.AddTaskContinuation(...)`: lock-free CAS в поле `m_continuationObject`. Первое продолжение кладётся напрямую; второе превращает поле в `List<object?>`. Если антецедент **уже завершён**, продолжение запускается сразу.
3. При завершении `Task.FinishContinuations` читает поле, ставит sentinel «completed» и для каждого продолжения: если `ExecuteSynchronously` — выполняет inline на завершающем потоке (с проверкой глубины стека `RuntimeHelpers.TryEnsureSufficientExecutionStack`), иначе — `TaskScheduler.QueueTask`.
4. `TaskScheduler.Current` внутри задачи = планировщик этой задачи; поэтому `ContinueWith` без явного scheduler внутри UI-задачи выполнится на UI-потоке.

Сравнение с `await`: async-метод регистрирует сам `IAsyncStateMachineBox` как продолжение (без доп. Task и делегата), а контекст определяется `SynchronizationContext.Current`/`TaskScheduler.Current` на момент await и `ConfigureAwait`.

## 4. История и сравнение платформ

- **.NET 4.0:** основной способ композиции задач.
- **.NET 4.5:** `RunContinuationsAsynchronously` (для `TaskCreationOptions` — с 4.6), `LazyCancellation`, `DenyChildAttach`; рекомендация — `await`.
- **.NET Core:** продолжения хранятся компактнее; async-методы обходят `ContinueWith` полностью.
- **.NET 11:** API без изменений; в Runtime Async продолжения async-методов управляются runtime, `ContinueWith` остаётся TPL-механизмом.

## 5. Пример C# / IL

```csharp
Task<int> t = GetAsync();

// Плохо: TaskScheduler.Current, Result бросит AggregateException, ошибки теряются
t.ContinueWith(x => Console.WriteLine(x.Result));

// Корректно и без аллокации замыкания
t.ContinueWith(static (x, state) =>
{
    var log = (ILogger)state!;
    if (x.IsFaulted) log.LogError(x.Exception!.InnerException, "failed");
    else log.LogInformation("value {V}", x.Result);
}, logger, CancellationToken.None,
   TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);

// Эквивалент через await — читаемее, исключение не обёрнуто
try { log.LogInformation("value {V}", await t); }
catch (Exception ex) { log.LogError(ex, "failed"); }
```

Наблюдение в SharpLab: `ContinueWith` → один вызов + аллокации continuation task и (без `static`) замыкания; await-версия → state machine с `TaskAwaiter`.

## 6. Схема

```mermaid
flowchart LR
    A["Antecedent Task"] -->|"m_continuationObject"| B["ContinueWith continuation"]
    B --> C{"options"}
    C -->|"ExecuteSynchronously"| D["inline on completing thread"]
    C -->|"default"| E["TaskScheduler.QueueTask"]
    E --> F["Current or Default scheduler"]
    D --> G["Continuation Task completes"]
    F --> G
```

## 7. Частые ошибки

- Не указан `TaskScheduler.Default` → продолжение на UI-потоке или в кастомном планировщике.
- `OnlyOnRanToCompletion` и ожидание результата continuation → получаешь Canceled при ошибке антецедента, исходное исключение «теряется».
- `ContinueWith` с async-лямбдой → `Task<Task>`, нужен `Unwrap()`.
- `ExecuteSynchronously` с тяжёлым делегатом → блокирует поток, завершивший антецедент (часто I/O-поток или поток, вызвавший `TrySetResult`).
- Необработанное исключение в продолжении → `UnobservedTaskException` (в .NET 4.5+ процесс не падает, но ошибка тихо теряется).

## 8. Применение в проектах

- **ASP.NET Core:** в бизнес-коде — `await`. `ContinueWith` допустим в инфраструктуре (fire-and-forget логирование ошибки фоновой задачи) с явным `TaskScheduler.Default`.
- **Микросервисы:** «fire-and-forget + ContinueWith(OnlyOnFaulted, log)» — антипаттерн для бизнес-операций: при рестарте пода работа теряется; используй outbox/очередь.
- **Umbraco:** в notification handlers избегай непрослеживаемых продолжений — `IBackgroundTaskQueue`/hosted service дают lifetime и логирование.

> [!tip] Архитектору
> В code review правило простое: `ContinueWith` без явного `TaskScheduler` и без обработки `IsFaulted` — дефект.

## 9. Практическое задание

1. WinForms/WPF: внутри `Task.Factory.StartNew(..., TaskScheduler.FromCurrentSynchronizationContext())` вызови `Task.Delay(100).ContinueWith(_ => Thread.CurrentThread.ManagedThreadId)` — продолжение окажется на UI-потоке. Повтори с `TaskScheduler.Default`.
2. BenchmarkDotNet + `[MemoryDiagnoser]`: `ContinueWith` с замыканием vs `static` + state vs `await` на уже завершённом и незавершённом таске.
3. Проверь, что continuation с `OnlyOnFaulted` у успешного таска имеет статус `Canceled`.

## 10. Senior/Lead вопросы

- Почему дефолт `TaskScheduler.Current` считается ошибкой дизайна API?
- Где ExecuteSynchronously реально опасен?
- Почему `await` дешевле цепочки `ContinueWith` для длинного async-пути?

## 11. Официальные источники

- [Chaining tasks using continuation tasks](https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/chaining-tasks-by-using-continuation-tasks)
- [TaskContinuationOptions](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.taskcontinuationoptions)
- [Stephen Toub — ConfigureAwait FAQ (про TaskScheduler.Current)](https://devblogs.microsoft.com/dotnet/configureawait-faq/)
- [Source: Task.cs — AddTaskContinuation / FinishContinuations](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/Tasks/Task.cs)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/continuations|Continuations]] · [[06 — Async Internals/Topics/task-internals|Task Internals]] · [[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
