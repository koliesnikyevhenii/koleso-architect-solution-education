---
title: "Awaiter Pattern"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Awaiter Pattern

> [!summary] Коротко
> `await x` компилируется **по паттерну**, а не по интерфейсу: у `x` должен быть `GetAwaiter()` (экземплярный или extension), у awaiter'а — `bool IsCompleted`, `GetResult()` и реализация `INotifyCompletion` (лучше `ICriticalNotifyCompletion`). Поэтому awaitable может быть struct, `Task`, `ValueTask`, `YieldAwaitable`, `ConfiguredTaskAwaitable` или твой тип. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

```csharp
public interface INotifyCompletion        { void OnCompleted(Action continuation); }
public interface ICriticalNotifyCompletion : INotifyCompletion
                                          { void UnsafeOnCompleted(Action continuation); }
```

- `OnCompleted` — обязан **сам** протечь `ExecutionContext` в продолжение.
- `UnsafeOnCompleted` — не течёт EC (это делает builder, один раз за метод, дешевле). Builder предпочитает его, если awaiter реализует `ICriticalNotifyCompletion`.
- `GetResult()` — возвращает значение или бросает исключение операции; может быть `void`.

## 2. Зачем это нужно

### Механика (базовый абзац)

Для `await x` compiler ищет `GetAwaiter()`, проверяет `IsCompleted`, при необходимости регистрирует continuation через `OnCompleted` или `UnsafeOnCompleted`, затем извлекает результат `GetResult()`. Awaiter может быть struct и не обязан создавать Task. `GetResult()` — точка, в которой возвращается value или повторно выбрасывается exception.

```csharp
var awaiter = operation.GetAwaiter();
if (awaiter.IsCompleted) Consume(awaiter.GetResult());
else awaiter.OnCompleted(() => Consume(awaiter.GetResult()));
```

Это схема pattern, не рекомендуемая ручная замена `await`: exception, lifetime и context semantics нужно обеспечить отдельно. Исследуй `TaskAwaiter` и `ValueTaskAwaiter` в source.dot.net. **Senior prompt:** почему `IsCompleted` fast path важен для latency и allocation?

Практически паттерн нужен, чтобы: понимать, что именно делает `ConfigureAwait` (возвращает другой awaitable), `Task.Yield()` (awaiter с `IsCompleted == false` всегда), почему `await` на `ValueTask` не аллоцирует, и как сделать awaitable для своих примитивов (например, `await semaphore` или переключение на нужный scheduler).

## 3. Как работает под капотом

- `IsCompleted == true` → **fast path**: никакой регистрации, никакого box'а, `GetResult()` сразу. Это источник нулевых аллокаций для sync-завершений.
- `IsCompleted == false` → builder вызывает `AwaitUnsafeOnCompleted(ref awaiter, ref sm)`.
  - Для `TaskAwaiter`, `ConfiguredTaskAwaitable.ConfiguredTaskAwaiter`, `ValueTaskAwaiter`, `ConfiguredValueTaskAwaiter` runtime знает внутреннее устройство (`IStateMachineBoxAwareAwaiter`, internal) и кладёт box прямо в Task/source — **без делегата `Action`**.
  - Для чужих awaiter'ов — `awaiter.UnsafeOnCompleted(box.MoveNextAction)`; делегат кешируется в box'е и создаётся один раз на метод.
- `TaskAwaiter.UnsafeOnCompleted` решает, где запускать продолжение: захватывает `SynchronizationContext.Current` (если не дефолтный) или `TaskScheduler.Current` (если не Default), иначе — inline/ThreadPool.
- `TaskAwaiter.GetResult()` → `ValidateEnd`: если Faulted — бросает **первое** исключение из `AggregateException` через `ExceptionDispatchInfo` (сохраняя stack trace); если Canceled — `TaskCanceledException`.

## 4. История и сравнение платформ

- **C# 5:** паттерн + `INotifyCompletion`/`ICriticalNotifyCompletion`.
- **C# 7:** extension `GetAwaiter` активно используется для awaitable-обёрток (`await TimeSpan`, `await process`) — работает, потому что поиск по паттерну.
- **.NET Core 2.1:** `IStateMachineBoxAwareAwaiter` — awaiter'ы BCL без делегатов.
- **.NET 8:** `ConfigureAwaitOptions` → `ConfiguredTaskAwaitable` с флагами `SuppressThrowing`, `ForceYielding`.
- **.NET 11 Runtime Async:** для `Task`/`ValueTask` JIT обрабатывает await напрямую; **custom awaiter'ы** поддерживаются через helper'ы `AsyncHelpers.AwaitAwaiter<TAwaiter>` / `UnsafeAwaitAwaiter<TAwaiter>` (runtime-async spec), т.е. паттерн остаётся контрактом языка.

## 5. Пример C# / IL

```csharp
// Awaitable для переключения на ThreadPool — аналог Task.Yield без SyncContext
public readonly struct ThreadPoolSwitch
{
    public Awaiter GetAwaiter() => default;
    public readonly struct Awaiter : ICriticalNotifyCompletion
    {
        public bool IsCompleted => false;                       // всегда suspension
        public void GetResult() { }
        public void OnCompleted(Action c) => ThreadPool.QueueUserWorkItem(static s => ((Action)s!)(), c);
        public void UnsafeOnCompleted(Action c) => ThreadPool.UnsafeQueueUserWorkItem(static s => ((Action)s!)(), c);
    }
}

await new ThreadPoolSwitch();   // дальше код идёт на потоке пула
```

Наблюдение в SharpLab: `MoveNext` вызывает `AwaitUnsafeOnCompleted<ThreadPoolSwitch.Awaiter, ...>` — builder использует `UnsafeOnCompleted`, так как struct реализует `ICriticalNotifyCompletion`.

## 6. Схема

```mermaid
flowchart TD
    A["await expr"] --> B["expr.GetAwaiter()"]
    B --> C{"IsCompleted?"}
    C -->|true| D["GetResult(): value or throw"]
    C -->|false| E{"known BCL awaiter?"}
    E -->|"Task / ValueTask"| F["box stored directly, no Action"]
    E -->|"custom ICriticalNotifyCompletion"| G["UnsafeOnCompleted(box.MoveNextAction)"]
    E -->|"only INotifyCompletion"| H["OnCompleted: awaiter flows EC"]
    F --> I["completion -> MoveNext -> GetResult"]
    G --> I
    H --> I
```

## 7. Частые ошибки

- Свой awaiter, который вызывает продолжение **дважды** или **синхронно внутри `OnCompleted`** при `IsCompleted == false` → рекурсия и повреждение state machine.
- `GetResult()` без проверки завершения → блокировка или неверный результат.
- Реализовать только `INotifyCompletion` и забыть про `ExecutionContext` → потеря `AsyncLocal`, `Activity.Current`, culture.
- Считать, что `await` всегда переключает поток — при `IsCompleted == true` продолжение идёт на том же стеке.

## 8. Применение в проектах

- **ASP.NET Core:** знание fast path объясняет, почему cached-ответы почти не аллоцируют, а `Task.Yield()` в middleware добавляет переключение и box.
- **Микросервисы:** custom awaitable встречается в клиентах очередей/RPC (await на ответе по correlation id) — проверяй EC-flow (трассировка OpenTelemetry через `Activity.Current`).
- **Umbraco:** не нужно писать свои awaiter'ы; при работе с legacy-пакетами проверяй, что они не используют `.GetAwaiter().GetResult()` как «синхронный await» в request path.

> [!tip] Архитектору
> `.GetAwaiter().GetResult()` — это всё ещё sync-over-async (блокировка потока), просто без `AggregateException`. В стандартах команды приравнивай его к `.Result`.

## 9. Практическое задание

1. Реализуй `ThreadPoolSwitch` и выведи `Thread.CurrentThread.ManagedThreadId` до/после.
2. Добавь `AsyncLocal<int>` = 42 перед await; проверь значение после — с `OnCompleted`-only awaiter (без flow) и с `ICriticalNotifyCompletion`.
3. BenchmarkDotNet `[MemoryDiagnoser]`: `await Task.CompletedTask` vs `await Task.Yield()` vs `await new ThreadPoolSwitch()`.

## 10. Senior/Lead вопросы

- Почему компилятор использует паттерн, а не интерфейс `IAwaitable`?
- Кто отвечает за flow `ExecutionContext` в `OnCompleted` и в `UnsafeOnCompleted`?
- Как `ConfigureAwait(false)` реализован через awaiter pattern?

## 11. Официальные источники

- [C# spec — awaitable expressions](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/language-specification/expressions#12982-awaitable-expressions)
- [Source: TaskAwaiter.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Runtime/CompilerServices/TaskAwaiter.cs)
- [Stephen Toub — await anything](https://devblogs.microsoft.com/dotnet/await-anything/)
- [Runtime async spec (dotnet/runtime docs/design/specs)](https://github.com/dotnet/runtime/blob/main/docs/design/specs/runtime-async.md)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/configureawait|ConfigureAwait]] · [[06 — Async Internals/Topics/continuations|Continuations]] · [[06 — Async Internals/Topics/movenext|MoveNext]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
