---
title: "ExecutionContext Flow"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ExecutionContext Flow

> [!summary] Коротко
> `ExecutionContext` (EC) — неизменяемый «пакет окружения» логического потока (в .NET Core — по сути только AsyncLocal-значения). Его **захватывают** в момент постановки асинхронной работы (await, `Task.Run`, `QueueUserWorkItem`, `Timer`, `CancellationToken.Register`) и **восстанавливают** на потоке, где работа выполняется. В отличие от `SynchronizationContext`, EC определяет **что видно**, а не **где выполняется**. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

API: `ExecutionContext.Capture()`, `ExecutionContext.Run(ec, callback, state)`, `ExecutionContext.Restore(ec)` (.NET 5+), `SuppressFlow()`/`RestoreFlow()`/`IsFlowSuppressed()`.

Правило «safe vs unsafe» API:
- **Safe** (течёт EC): `Task.Run`, `ThreadPool.QueueUserWorkItem`, `Timer`, `CancellationToken.Register`, `INotifyCompletion.OnCompleted`.
- **Unsafe** (не течёт): `ThreadPool.UnsafeQueueUserWorkItem`, `CancellationToken.UnsafeRegister` (.NET Core 3.0), `ICriticalNotifyCompletion.UnsafeOnCompleted` (EC течёт builder), `new Thread` — **течёт** (поток наследует EC создателя, ⚠️ проверь на своей версии; `Thread.UnsafeStart` в .NET 6 — нет).

## 2. Зачем это нужно

- Объяснить, почему `Activity.Current`, logging scopes, `CultureInfo.CurrentCulture` «магически» доходят до продолжений.
- Объяснить утечки: таймер/долгоживущий объект, захвативший EC запроса, удерживает все AsyncLocal-значения запроса (включая крупные объекты) → memory leak.
- Понимать стоимость в hot path: capture — копия ссылки; restore — запись в поток + уведомления AsyncLocal с handler'ами.

## 3. Как работает под капотом

- `Thread._executionContext` — ссылка на текущий EC; `null` = дефолтный (`ExecutionContext.Default`) — пустой, его не нужно захватывать/восстанавливать (оптимизация с .NET Core 3.0).
- `Capture()`: если flow подавлен — `null`; иначе текущая ссылка. **Никакого копирования** — EC immutable.
- `ExecutionContext.Run`/`RunInternal`: сохраняет текущий EC потока, ставит захваченный, вызывает callback, в `finally` возвращает предыдущий и, если у AsyncLocal есть change-handler'ы, вызывает `OnValuesChanged`.
- Async: `AsyncStateMachineBox` хранит `Context` (EC, захваченный при первом `AwaitUnsafeOnCompleted`; обновляется при каждом следующем await ⚠️ — box перезахватывает текущий EC перед регистрацией) и в `MoveNext` вызывает `ExecutionContext.RunInternal` (или быстрый путь при null).
- ThreadPool после каждого work item сбрасывает EC потока в дефолтный — рабочие потоки не «загрязнены».
- `SuppressFlow()` возвращает `AsyncFlowControl` (struct, `IDisposable`); `Undo` должен вызываться на том же потоке.

## 4. История и сравнение платформ

- **.NET Framework:** EC = `SecurityContext` + `LogicalCallContext` + `SynchronizationContext`(частично) + `HostExecutionContext`; захват дорогой (копирование), `CallContext.LogicalSetData`.
- **.NET Core 1.0+:** Code Access Security удалён, EC = только AsyncLocal-карта.
- **.NET Core 3.0:** `UnsafeRegister`, `IThreadPoolWorkItem` + `UnsafeQueueUserWorkItem(IThreadPoolWorkItem)` без EC и без делегата.
- **.NET 5:** `ExecutionContext.Restore`. **.NET 6:** `Thread.UnsafeStart`.
- **.NET 11 Runtime Async (preview):** runtime может опускать capture/restore, если продолжение не зависит от изменений EC (Learn) — наблюдаемая семантика та же.

## 5. Пример C# / IL

```csharp
static readonly AsyncLocal<int> Req = new();

// Утечка: таймер, созданный в запросе, захватывает EC запроса навсегда
Req.Value = 42;
var leaky = new Timer(_ => Console.WriteLine(Req.Value), null, 0, 1000);  // печатает 42 всегда

// Без захвата
Timer clean;
using (ExecutionContext.SuppressFlow())
    clean = new Timer(_ => Console.WriteLine(Req.Value), null, 0, 1000);   // печатает 0

// Явный запуск под захваченным контекстом
var ec = ExecutionContext.Capture()!;
ThreadPool.UnsafeQueueUserWorkItem(_ => ExecutionContext.Run(ec, s => Console.WriteLine(Req.Value), null), null);
```

Наблюдение: в heap-дампе у `TimerQueueTimer` есть поле `_executionContext` — через него удерживаются AsyncLocal-значения запроса (`gcroot` покажет цепочку).

## 6. Схема

```mermaid
sequenceDiagram
    participant T1 as Thread A (EC1)
    participant Box as StateMachineBox
    participant IO as IO completion
    participant T2 as Thread B (default EC)
    T1->>Box: await: Capture() -> EC1 ref
    T1-->>T1: returns, restores caller EC
    IO->>T2: completion
    T2->>Box: MoveNext
    Box->>T2: ExecutionContext.RunInternal(EC1)
    T2-->>T2: user code sees AsyncLocal from EC1
    Box->>T2: finally: restore default EC
```

## 7. Частые ошибки

- Путать EC и `SynchronizationContext`: `ConfigureAwait(false)` не отключает EC.
- Создавать долгоживущие таймеры/подписки/`CancellationToken.Register` из request-контекста → удержание данных запроса.
- `SuppressFlow` без `using`/`Undo` или с `await` внутри блока → `InvalidOperationException` при Undo на другом потоке.
- Полагаться на EC для `HttpContext` в фоне — ASP.NET Core очищает holder.

## 8. Применение в проектах

- **ASP.NET Core:** `IHostedService`, стартующий из `Program.cs`, наследует EC стартапа (обычно пустой) — нормально; singleton, создающий таймер при первом запросе, наследует EC запроса — **проблема**. Создавай таймеры с `SuppressFlow` или `PeriodicTimer` в hosted service.
- **Микросервисы:** trace-контекст OpenTelemetry (`Activity.Current`) течёт через EC; consumer-циклы брокеров должны создавать новый `Activity` на сообщение, а не наследовать стартовый.
- **Umbraco:** фоновые задачи (`RecurringHostedServiceBase`) — не наследуют контекст запроса; не переносить туда `IUmbracoContext` — создавай через `IUmbracoContextFactory.EnsureUmbracoContext()`.

> [!tip] Архитектору
> Любой долгоживущий объект, создаваемый «лениво» в request path, — кандидат на утечку через EC. В стандартах: долгоживущие таймеры/подписки создаются в hosted services или под `SuppressFlow`.

## 9. Практическое задание

1. Воспроизведи утечку таймера: AsyncLocal с `byte[100_000_000]` в request-подобном коде; `dotnet-dump analyze` → `dumpheap -stat`, `gcroot` от массива до `TimerQueueTimer._executionContext`.
2. BenchmarkDotNet: `ThreadPool.QueueUserWorkItem` vs `UnsafeQueueUserWorkItem` при 0 и 10 AsyncLocal-значениях.
3. Проверь `Thread.Start` vs `Thread.UnsafeStart` на наследование AsyncLocal на .NET 11.

## 10. Senior/Lead вопросы

- Почему EC в .NET Core стал практически бесплатным для захвата?
- Как связаны `ICriticalNotifyCompletion` и flow EC?
- Какие источники удержания памяти через EC ты проверишь в дампе?

## 11. Официальные источники

- [ExecutionContext](https://learn.microsoft.com/en-us/dotnet/api/system.threading.executioncontext)
- [Stephen Toub — ExecutionContext vs SynchronizationContext](https://devblogs.microsoft.com/dotnet/executioncontext-vs-synchronizationcontext/)
- [Source: ExecutionContext.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/ExecutionContext.cs)
- [Runtime async — ExecutionContext optimizations](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/asynclocal-t|AsyncLocal<T>]] · [[05 — Threading and Concurrency/Topics/executioncontext|ExecutionContext (Threading)]] · [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
