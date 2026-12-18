---
title: "Async Stack Traces"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Async Stack Traces

> [!summary] Коротко
> В async-коде есть **два разных стека**: *физический* (что сейчас на потоке — после suspension там только `ThreadPool` → `MoveNext`) и *логический* (цепочка «кто кого ждёт», хранящаяся в продолжениях Task'ов). **Exception stack traces** с .NET Core 2.1 собираются из сегментов и чистятся от фреймов state machine; **live stack traces** (`new StackTrace()`, профайлер) в compiler-generated модели содержат служебные фреймы — Runtime Async в .NET 11 убирает их. Логическую цепочку ожиданий восстанавливают `dumpasync` и окно Parallel Stacks/Tasks. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

- **Exception stack trace** — строится при throw и дополняется при каждом rethrow через `ExceptionDispatchInfo.Throw()` (`GetResult` awaiter'а): сегменты разделяются строкой `--- End of stack trace from previous location ---`.
- **Live stack trace** — `Environment.StackTrace`, `new StackTrace()`, CPU-сэмплы профайлера: только фреймы текущего потока.
- **Async logical stack** — граф продолжений: Task A ждёт Task B (в `m_continuationObject` B лежит box A). Виден в отладчике (Visual Studio Parallel Stacks → Tasks, «async call stack») и в SOS `dumpasync`.

## 2. Зачем это нужно

- Читать production-логи: понимать, где граница await в трейсе и почему «вызывающих» фреймов может не быть.
- Расследовать зависания: «что ждёт этот запрос?» — ответ даёт не стек потока (поток свободен!), а `dumpasync`.
- Выбирать инструменты: распределённая причинность (между сервисами) — это уже `Activity`/OpenTelemetry, не стек.

## 3. Как работает под капотом

- `ExceptionDispatchInfo.Capture(ex)` сохраняет текущий trace; `Throw()` добавляет новый сегмент к сохранённому вместо перезаписи. `TaskAwaiter.GetResult` делает это для faulted Task.
- Форматирование (`StackTrace.ToString`) в .NET Core 2.1+: фреймы `MoveNext` переименовываются в исходный метод (`at Svc.GetAsync()` вместо `at Svc.<GetAsync>d__3.MoveNext()`), фреймы builder'а и awaiter'ов, помеченные `[StackTraceHidden]` (публичный с .NET 6), скрываются.
- Live trace (compiler-generated): `MoveNext` + `AsyncMethodBuilderCore.Start` в синхронной части; после suspension — `ThreadPoolWorkQueue.Dispatch` → `AsyncStateMachineBox.MoveNext` → твой `MoveNext`; вызывающих нет, т.к. они уже вернулись.
- Runtime Async (.NET 11 preview): synthetic-фреймы отсутствуют, live-стек показывает логические вызовы (пример на Learn).
- `dumpasync` (SOS): обходит кучу, находит `AsyncStateMachineBox`/Task'и и строит цепочки по `m_continuationObject`; `-stacks`, `-completed`, `-coalesce` ⚠️ опции проверь `help dumpasync`.

## 4. История и сравнение платформ

- **.NET Framework:** стектрейсы с `<M>d__N.MoveNext()`, `TaskAwaiter.ThrowForNonSuccess`, `HandleNonSuccessAndDebuggerNotification` — шумно; популярен пакет **Ben.Demystifier**.
- **.NET Core 2.1:** очистка exception traces в runtime (большая часть Demystifier стала не нужна).
- **.NET Core 3.0+:** SOS `dumpasync` в dotnet-dump.
- **.NET 6:** `[StackTraceHidden]` публичный.
- **.NET 11:** Runtime Async — чистые live stacks, улучшенные breakpoints/stepping (preview).

## 5. Пример C# / IL

```csharp
static async Task A() => await B();
static async Task B() { await Task.Yield(); await C(); }
static async Task C() { await Task.Delay(1); throw new InvalidOperationException("boom"); }

try { await A(); }
catch (Exception ex) { Console.WriteLine(ex); }
```

Ожидаемый вывод (.NET 8–11, compiler-generated, упрощённо):

```
System.InvalidOperationException: boom
   at Program.C() in Program.cs:line 3
   at Program.B() in Program.cs:line 2
   at Program.A() in Program.cs:line 1
   at Program.<Main>$(String[] args) in Program.cs:line 5
```

⚠️ В зависимости от версии могут появляться строки `--- End of stack trace from previous location ---` между сегментами. Для зависаний: `dotnet-dump collect -p <pid>` → `dotnet-dump analyze <file>` → `dumpasync` — увидишь цепочку `A ← B ← C ← Task.Delay`.

## 6. Схема

```mermaid
flowchart LR
    subgraph Physical["Physical stack after resume"]
        P1["ThreadPool Dispatch"] --> P2["Box.MoveNext"] --> P3["C.MoveNext"]
    end
    subgraph Logical["Logical async chain (heap)"]
        L1["Task C"] -->|"continuation"| L2["box B"]
        L2 -->|"continuation"| L3["box A"]
        L3 -->|"continuation"| L4["Main"]
    end
    P3 -. "throw: EDI segments" .-> E["Exception trace C, B, A, Main"]
    L1 -. "dumpasync / Parallel Stacks" .-> D["who awaits whom"]
```

## 7. Частые ошибки

- `throw ex;` вместо `throw;` или `ExceptionDispatchInfo.Capture(ex).Throw()` → потеря исходного trace.
- Искать вызывающего в `new StackTrace()` после await — его там нет (compiler-generated модель).
- Fire-and-forget без логирования: исключение уходит в `UnobservedTaskException` без контекста.
- Логировать `ex.Message` без `ex.ToString()` — теряется весь trace и inner exceptions.
- Для `AggregateException` из `.Wait()`/`WhenAll().Wait()` смотреть только верхний уровень; `await WhenAll` бросает **первое** исключение — остальные в `task.Exception.InnerExceptions`.

## 8. Применение в проектах

- **ASP.NET Core:** логирование через `ILogger.LogError(ex, ...)` (Serilog/OTel) сохраняет полный trace; для зависших запросов — `dotnet-dump` + `dumpasync` на поде (`kubectl exec` + `dotnet-dump collect` или diagnostics sidecar).
- **Микросервисы:** причинность между сервисами — trace id/span id (W3C TraceContext) в логах; стектрейс — только внутри процесса.
- **Umbraco:** логи Umbraco (Serilog, `umbraco/Logs`) содержат очищенные async-trace; для «зависшей публикации» снимай dump и смотри `dumpasync` по `ContentService`.

> [!tip] Архитектору
> Включи в runbook команды: `dotnet-dump collect`, `dumpasync`, `dotnet-stack report`. Для «висящих» async-операций стек потока бесполезен — нужна куча.

## 9. Практическое задание

1. Запусти пример; сравни вывод на .NET 11 с выводом на .NET Framework 4.8 (если доступен).
2. Добавь `Console.WriteLine(new StackTrace())` в `C` после `await Task.Delay(1)` — в compiler-generated режиме увидишь фреймы ThreadPool; включи `<Features>runtime-async=on</Features>` и сравни.
3. Сделай «зависший» запрос (`await new TaskCompletionSource().Task`), сними dump, найди цепочку через `dumpasync`.
4. В Visual Studio 2026/2022: Debug → Windows → Parallel Stacks → Tasks view для того же сценария.

## 10. Senior/Lead вопросы

- Почему поток после suspension «не знает» вызывающего и где эта информация хранится?
- Как `ExceptionDispatchInfo` сохраняет trace через границы await?
- Что даёт Runtime Async для live stacks и чего он не меняет для exception traces?

## 11. Официальные источники

- [Runtime async — cleaner live stack traces](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [dotnet-dump и SOS dumpasync](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)
- [ExceptionDispatchInfo](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.exceptionservices.exceptiondispatchinfo)
- [Performance Improvements in .NET Core 2.1 — stack traces](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-core-2-1/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]] · [[06 — Async Internals/Topics/movenext|MoveNext]] · [[06 — Async Internals/Topics/task-internals|Task Internals]]
- Лаба: [[11 — Practical Labs/06--diagnose-memory-leak]] (dotnet-dump навыки)
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
