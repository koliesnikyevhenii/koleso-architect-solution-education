---
title: "AsyncTaskMethodBuilder"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# AsyncTaskMethodBuilder

> [!summary] Коротко
> Builder — «мост» между сгенерированной state machine и возвращаемым типом. Он запускает машину (`Start`), регистрирует продолжения (`AwaitOnCompleted`/`AwaitUnsafeOnCompleted`), создаёт и завершает `Task` (`SetResult`/`SetException`) и отвечает за **flow `ExecutionContext`**. В .NET Core builder упаковывает state machine и Task в один объект `AsyncStateMachineBox`. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Семейство builder'ов (namespace `System.Runtime.CompilerServices`):

| Возвращаемый тип | Builder |
|---|---|
| `Task` / `Task<T>` | `AsyncTaskMethodBuilder` / `AsyncTaskMethodBuilder<T>` |
| `ValueTask` / `ValueTask<T>` | `AsyncValueTaskMethodBuilder(<T>)`; пулинг — `PoolingAsyncValueTaskMethodBuilder(<T>)` (.NET 6) |
| `void` | `AsyncVoidMethodBuilder` |
| `IAsyncEnumerable<T>` | `AsyncIteratorMethodBuilder` |
| custom task-like | тип из `[AsyncMethodBuilder(typeof(...))]` на типе (C# 7) или на методе (C# 10) |

Компилятор ищет builder **по паттерну** (статический `Create()`, `Start<TSM>(ref TSM)`, `SetStateMachine`, `SetResult`, `SetException`, `AwaitOnCompleted`, `AwaitUnsafeOnCompleted`, `Task`), не по интерфейсу.

## 2. Зачем это нужно

### Механика (базовый абзац)

Builder связывает async method с результатом (`Task`/`Task<T>`) и операциями state machine: `Start`, `AwaitOnCompleted` / `AwaitUnsafeOnCompleted`, `SetResult`, `SetException`, `Task`. Runtime оптимизирует типичный путь: builder не означает отдельный heap object на каждый async вызов. Completed synchronously methods часто используют cached/completed task paths; allocation зависит от await outcome и generic result.

Не использовать builder вручную без веской причины. Для custom task-like return type используется `[AsyncMethodBuilder]` с тщательно реализованной семантикой.

**Проверка:** сравни IL и allocation профайл для метода без await, await уже completed task и реального asynchronous completion. **Senior prompt:** где builder хранит Task и как исключение превращается в faulted task?

Практическая ценность: понимать, **откуда аллокации** в профиле, почему `async void` роняет процесс, почему `AsyncLocal`-изменения внутри метода не видны вызывающему, и когда оправдан собственный builder (например, pooling или task-like тип в библиотеке).

## 3. Как работает под капотом

- **`Create()`** — возвращает `default`; builder — struct внутри state machine, поле `m_task` пусто.
- **`Start(ref sm)`** → `AsyncMethodBuilderCore.Start`: запоминает текущие `ExecutionContext` и `SynchronizationContext` потока, вызывает `sm.MoveNext()` синхронно, затем в `finally` **восстанавливает** их, если метод их изменил. Поэтому `AsyncLocal.Value = x` внутри async-метода не «утекает» к вызывающему.
- **`AwaitUnsafeOnCompleted(ref awaiter, ref sm)`** (используется для `ICriticalNotifyCompletion`, т.е. почти всегда):
  1. `GetStateMachineBox(ref sm)`: при первом вызове создаёт `AsyncStateMachineBox<TSM>` (наследник `Task<TResult>`), копирует struct внутрь, **захватывает `ExecutionContext`** (`ExecutionContext.Capture()`; если он дефолтный — null) и записывает box в `m_task`.
  2. Если awaiter — известный тип (`TaskAwaiter`, `ConfiguredTaskAwaiter`, `ValueTaskAwaiter`…, через внутренний `IStateMachineBoxAwareAwaiter`) — box регистрируется напрямую в Task/`IValueTaskSource`, **без делегата**. Иначе — `awaiter.UnsafeOnCompleted(box.MoveNextAction)` (делегат кешируется в box).
- **`AwaitOnCompleted`** (только `INotifyCompletion`) — awaiter сам потёк бы контекст; builder страхуется, оборачивая. Чуть дороже.
- **`SetResult(value)`**: если `m_task` ещё null (метод завершился синхронно) — берёт кешированный Task (`default(T)` для ссылочных типов, `true/false`, малые `int` ⚠️) или `Task.FromResult`; иначе `box.TrySetResult` → запуск продолжений.
- **`SetException(ex)`**: `OperationCanceledException` → Task в состоянии **Canceled**, иное → **Faulted**. Для `AsyncVoidMethodBuilder` — исключение пробрасывается в `SynchronizationContext` или в ThreadPool → **crash процесса**.
- **`Task` getter** — лениво создаёт Task, если его ещё нет (поэтому stub читает `builder.Task` после `Start`).

## 4. История и сравнение платформ

- **.NET Framework 4.5:** `AsyncMethodBuilderCore` + `MoveNextRunner` + отдельный Task: 3–4 аллокации на suspension.
- **.NET Core 2.1:** `AsyncStateMachineBox` — одна аллокация; `IStateMachineBoxAwareAwaiter`.
- **.NET Core 3.0:** EC flow оптимизирован (не захватывается дефолтный контекст).
- **.NET 6:** `PoolingAsyncValueTaskMethodBuilder`, `[AsyncMethodBuilder]` на методе (C# 10).
- **.NET 11 Runtime Async (preview):** для методов с `runtime-async=on` builder не используется — Task на границе создаёт runtime-thunk.

## 5. Пример C# / IL

```csharp
// Stub, который генерирует компилятор (упрощённо)
[AsyncStateMachine(typeof(<GetAsync>d__0))]
static Task<int> GetAsync()
{
    <GetAsync>d__0 sm = default;
    sm.<>t__builder = AsyncTaskMethodBuilder<int>.Create();
    sm.<>1__state = -1;
    sm.<>t__builder.Start(ref sm);
    return sm.<>t__builder.Task;
}

// Опасность async void
async void Fire() => throw new InvalidOperationException();   // в консоли/ASP.NET Core = падение процесса

// Свой builder на конкретном методе (C# 10, .NET 6+)
[AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder<>))]
static async ValueTask<int> PooledAsync() { await Task.Yield(); return 1; }
```

Наблюдение: в `dotnet-trace` с `--profile gc-verbose` при реальной suspension виден тип `AsyncStateMachineBox<...>` размером «Task + поля state machine».

## 6. Схема

```mermaid
sequenceDiagram
    participant Stub
    participant B as Builder
    participant SM as StateMachine struct
    participant Box as AsyncStateMachineBox
    participant A as Awaiter
    Stub->>B: Start(ref sm)
    B->>SM: MoveNext (save/restore EC)
    SM->>B: AwaitUnsafeOnCompleted(ref awaiter, ref sm)
    B->>Box: create once, copy sm, capture EC
    B->>A: register box as continuation
    B-->>Stub: builder.Task = box
    A->>Box: complete -> MoveNext under captured EC
    Box->>B: SetResult / SetException
```

## 7. Частые ошибки

- `async void` вне обработчиков UI-событий — необработанное исключение роняет процесс, вызывающий не может дождаться.
- Пулинг-builder на методе, чей `ValueTask` кто-то ждёт дважды → гонки с переиспользованным box'ом.
- Ожидать, что `AsyncLocal`, изменённый внутри `await`-цепочки, будет виден вызывающему после возврата.
- Свой builder без поддержки `ExecutionContext` и исключений → тонкие баги; почти всегда достаточно стандартных.

## 8. Применение в проектах

- **ASP.NET Core:** `async void` в `IHostedService`/event handler = риск падения pod'а; используй `Task` + логирование.
- **Микросервисы:** в профиле аллокаций сгруппируй `AsyncStateMachineBox` по generic-аргументу — получишь карту «какие операции реально асинхронны».
- **Umbraco:** `INotificationAsyncHandler<T>.HandleAsync` возвращает `Task` — не превращай его в `async void` ради «fire-and-forget».

> [!tip] Архитектору
> Builder — точка расширения для библиотек (свой task-like тип, pooling). В прикладной архитектуре его менять почти никогда не нужно; важнее правило «никакого async void» в стандартах команды и analyzer (`VSTHRD100`/`AsyncFixer`).

## 9. Практическое задание

1. BenchmarkDotNet `[MemoryDiagnoser]`: метод (a) без await, (b) `await Task.CompletedTask`, (c) `await Task.Yield()`. Ожидание: (a),(b) — 0 B (для кешируемого результата), (c) — размер box'а.
2. Повтори (c) с `ValueTask<int>` и с `PoolingAsyncValueTaskMethodBuilder`.
3. SharpLab: найди вызовы `AwaitUnsafeOnCompleted` и `SetException` в `MoveNext`.

## 10. Senior/Lead вопросы

- Почему `OperationCanceledException` даёт Canceled, а не Faulted, и всегда ли?
- Зачем `Start` восстанавливает `ExecutionContext`?
- Чем `AwaitOnCompleted` отличается от `AwaitUnsafeOnCompleted` по стоимости и безопасности?

## 11. Официальные источники

- [AsyncTaskMethodBuilder<TResult>](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.asynctaskmethodbuilder-1)
- [Source: AsyncTaskMethodBuilderT.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Runtime/CompilerServices/AsyncTaskMethodBuilderT.cs)
- [C# spec — task types and builders](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/proposals/csharp-7.0/task-types)
- [Stephen Toub — How Async/Await Really Works](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
