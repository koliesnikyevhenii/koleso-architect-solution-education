---
title: "ExecutionContext"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ExecutionContext

> [!summary] Коротко
> `ExecutionContext` — **ambient-состояние логического потока выполнения**, которое runtime переносит через асинхронные границы: `Task.Run`, `ThreadPool.QueueUserWorkItem`, `Timer`, `await`. В .NET Core в нём фактически живут только значения **`AsyncLocal<T>`** (immutable map) и флаг подавления. Это механизм, на котором стоят `Activity.Current` (трейсинг), `IHttpContextAccessor`, logging scopes, culture. Как он течёт через `await` — в [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]]; здесь — сам объект и его цена.

> [!tip] Архитектору
> EC — неявный канал данных между частями системы. Он удобен (корреляция, tenant, user), но: (1) удерживает объекты в памяти, если «утекает» в долгоживущие таймеры/фоновые циклы, (2) превращает зависимости в скрытые. Правило: ambient — только для cross-cutting (trace id, culture), бизнес-данные — явными параметрами.

## 1. Что это такое

- `ExecutionContext.Capture()` → снимок текущего контекста (ссылка); `ExecutionContext.Run(ec, callback, state)` → выполнить callback «внутри» контекста, затем восстановить прежний.
- `ExecutionContext.SuppressFlow()` → `AsyncFlowControl` (using) — следующие Task.Run/QueueUserWorkItem/Timer **не** захватят контекст. `RestoreFlow`, `IsFlowSuppressed`.
- `ThreadPool.UnsafeQueueUserWorkItem`, `Task`-аналоги с `Unsafe…`, `UnsafeRegister` у `CancellationToken` — **не** захватывают EC (быстрее, но без ambient-данных).
- В .NET Framework EC содержал ещё `SecurityContext`, `LogicalCallContext`, `HostExecutionContext`, `SynchronizationContext` — в Core их нет (SyncContext течёт отдельно и не через EC).

## 2. Зачем это нужно

- Понимать, почему `AsyncLocal` «видит» значение после `await` и в `Task.Run`, но **изменения в дочерней задаче не видны родителю** (copy-on-write).
- Объяснить утечки памяти: `Timer`, созданный в запросе, держит EC запроса → `HttpContext`/scoped-сервисы через AsyncLocal живут, пока жив таймер.
- Оценивать стоимость: capture/restore на каждом await и work item.

## 3. Как работает под капотом

- Класс `ExecutionContext` в Core: поля `m_localValues` (`IAsyncLocalValueMap`), `m_localChangeNotifications` (AsyncLocal с callback'ами), `m_isFlowSuppressed`. `ExecutionContext.Default` — пустой синглтон.
- **Immutable map:** при `asyncLocal.Value = x` создаётся **новый** `ExecutionContext` с новой картой; текущий поток переключается на него (`Thread.CurrentThread._executionContext`). Специализированные реализации карты для 1, 2, 3, 4 элементов, затем массив (≤16), затем `Dictionary` ⚠️ (пороги смотри в `AsyncLocal.cs`) — оптимизация под типичные 1–3 AsyncLocal.
- **Capture** = чтение ссылки потока (дёшево, без копирования). Если поток в Default и flow не подавлен — `null`/Default и restore почти бесплатен.
- **Restore:** после выполнения work item runtime возвращает потоку пула Default-контекст, чтобы значения одного запроса не «прилипли» к следующему.
- **Где захватывается:** `Task` (в конструкторе/при планировании), continuations `await` (`AsyncMethodBuilder` хранит EC в state machine box), `ThreadPool.QueueUserWorkItem`, `Timer`, `CancellationToken.Register`, `Thread.Start` (с .NET Core 1.0 ⚠️), `SocketAsyncEventArgs`.
- **.NET 11:** continuations `Task`/`ValueTask` и Runtime Async **пропускают capture/restore**, если восстанавливать нечего (контекст Default) — меньше накладных расходов в high-throughput коде (официальный what's new .NET 11).

## 4. История и сравнение платформ

| Версия | Изменение |
|---|---|
| .NET Framework 2.0+ | EC с Security/LogicalCallContext; `CallContext.LogicalSetData` для ambient данных; дорогой capture |
| .NET Framework 4.6 | `AsyncLocal<T>` |
| .NET Core 1.0 | EC упрощён до AsyncLocal-карты; `CallContext` удалён (позже частично возвращён только `AsyncLocal`-обёрткой ⚠️) |
| .NET Core 2.x–3.0 | immutable specialized maps, оптимизация Default |
| **.NET 11** | skip capture/restore при пустом контексте для Task/ValueTask continuations и runtime async |

Аналоги: Java `ThreadLocal` + `InheritableThreadLocal` (и `ScopedValue` в Java 21+ для virtual threads), Kotlin `CoroutineContext`, Go `context.Context` (явный параметр — противоположный дизайн).

## 5. Пример C# / IL

```csharp
var tenant = new AsyncLocal<string?>(args =>
    Console.WriteLine($"  [change] {args.PreviousValue} → {args.CurrentValue} (ctxChanged={args.ThreadContextChanged})"));

tenant.Value = "acme";
await Task.Run(() =>
{
    Console.WriteLine($"child sees {tenant.Value}");   // acme — EC захвачен Task.Run
    tenant.Value = "child-only";                       // copy-on-write: родитель не увидит
});
Console.WriteLine($"parent sees {tenant.Value}");      // acme

using (ExecutionContext.SuppressFlow())
{
    _ = Task.Run(() => Console.WriteLine($"suppressed sees {tenant.Value ?? "null"}")); // null
}

// Утечка: Timer в запросе держит EC (и всё, что в AsyncLocal) до Dispose
var big = new AsyncLocal<byte[]> { Value = new byte[50_000_000] };
var timer = new Timer(_ => { }, null, 1000, 1000);     // захватил EC с big
big.Value = null!;                                     // текущий EC новый, но timer держит старый
// Исправление: создавать долгоживущие таймеры/фоновые циклы под SuppressFlow
```

Ожидаемое наблюдение: callback `[change]` срабатывает и при явном присваивании, и при смене контекста потоком (`ThreadContextChanged=true`) — это видно на границах await/Task. `dotnet-gcdump` покажет 50 MB массив, удерживаемый через `TimerQueueTimer → ExecutionContext`.

## 6. Схема

```mermaid
flowchart LR
    P["Parent flow<br/>EC#1 {tenant=acme}"] -->|"Task.Run: Capture (ref copy)"| C["Child work item<br/>runs in EC#1"]
    C -->|"tenant = child-only"| C2["EC#2 {tenant=child-only}<br/>only child sees"]
    P -->|"await: capture → restore on resume"| P2["continuation in EC#1"]
    S["SuppressFlow"] -->|"no capture"| D["work item in Default EC"]
    T["Timer created in request"] -->|"holds EC → AsyncLocal values"| LEAK["memory retained"]
```

## 7. Частые ошибки

- Ожидать, что изменение `AsyncLocal` в вызываемом async-методе будет видно вызывающему после `await` — нет (изменения внутри async-метода откатываются при выходе).
- Класть в `AsyncLocal` изменяемый объект и мутировать его из параллельных задач — объект **общий** (копируется ссылка), это гонка.
- Запускать фоновые циклы из запроса без `SuppressFlow` → `IHttpContextAccessor.HttpContext` в фоне указывает на завершённый запрос (ObjectDisposedException или чужие данные).
- Массово использовать `AsyncLocal` для «удобства» — каждый `Value =` аллоцирует новый EC.
- `[ThreadStatic]` вместо `AsyncLocal` в async-коде.

## 8. Применение в проектах

- **ASP.NET Core:** `IHttpContextAccessor` (AsyncLocal-holder), `Activity.Current` (OTel trace context), `ILogger.BeginScope` (AsyncLocal-скоупы), `CultureInfo.CurrentCulture` (течёт с EC). Фоновые задачи из запроса — через очередь (`Channel` + `BackgroundService`), а не `Task.Run` с захваченным контекстом.
- **Микросервисы:** корреляция (trace id, tenant) — ambient через Activity/Baggage, при межсервисном вызове — явно в заголовках (W3C traceparent/baggage).
- **Umbraco:** `IUmbracoContextAccessor`/`IScopeProvider` используют ambient-контекст (AsyncLocal/HttpContext) ⚠️ — работа со scope в фоне требует создавать собственный `UmbracoContext`/scope (`IUmbracoContextFactory.EnsureUmbracoContext()`), а не полагаться на унаследованный.

## 9. Практическое задание

1. Запусти пример; добавь `await Task.Yield()` в разные места и наблюдай `ThreadContextChanged`.
2. Воспроизведи утечку через Timer: `dotnet-gcdump collect -p <PID>` → открой в VS/PerfView, найди путь удержания массива.
3. BenchmarkDotNet: `await Task.Yield()` в цикле с пустым EC vs с 1 и 5 AsyncLocal-значениями; сравни .NET 10 и .NET 11 (`--runtimes net10.0 net11.0`) — проверь эффект «skip capture/restore» из .NET 11.
4. В ASP.NET Core: из endpoint запусти `Task.Run` с задержкой 5 s, который читает `IHttpContextAccessor.HttpContext` — запиши, что увидишь; затем исправь через `SuppressFlow`/очередь.

## 10. Senior/Lead вопросы

- Почему EC immutable и что это даёт?
- Чем `ExecutionContext` отличается от `SynchronizationContext`?
- Как EC может стать причиной утечки памяти?
- Что изменилось в .NET 11 и для каких приложений это заметно?

## 11. Официальные источники

- [ExecutionContext class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.executioncontext)
- [ExecutionContext vs SynchronizationContext — Stephen Toub](https://devblogs.microsoft.com/dotnet/executioncontext-vs-synchronizationcontext/)
- [.NET 11 runtime — Async continuations without ExecutionContext](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [source.dot.net — ExecutionContext.cs / AsyncLocal.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/ExecutionContext.cs)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[06 — Async Internals/Topics/asynclocal-t|AsyncLocal<T>]]
- [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить capture/run/restore и copy-on-write.
- [ ] Воспроизвёл утечку через Timer.
- [ ] Записал различия Framework / Core / .NET 11.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
