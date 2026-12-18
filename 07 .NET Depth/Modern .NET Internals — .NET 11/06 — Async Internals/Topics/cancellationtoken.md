---
title: "CancellationToken"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CancellationToken

> [!summary] Коротко
> Кооперативная отмена: `CancellationTokenSource` (CTS) владеет состоянием и списком callback'ов, `CancellationToken` — лёгкая struct-ссылка на CTS для потребителей. `Cancel()` **синхронно** выполняет зарегистрированные callback'и на потоке вызывающего. Отмена — сигнал, не прерывание: операция сама решает, где проверить токен и бросить `OperationCanceledException`. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

- `CancellationTokenSource`: `Cancel()`, `CancelAsync()` (.NET 8), `CancelAfter(TimeSpan)`, `TryReset()` (.NET 6), `CreateLinkedTokenSource(...)`, `Dispose()`.
- `CancellationToken` (struct): `IsCancellationRequested`, `ThrowIfCancellationRequested()`, `Register(...)`, `UnsafeRegister(...)` (.NET Core 3.0, без EC), `WaitHandle` (лениво, дорого), `CanBeCanceled`. `CancellationToken.None` / `default` — никогда не отменяется (`_source == null`).
- `CancellationTokenRegistration` — handle регистрации; `Dispose()`/`Unregister()` снимает callback (Dispose ждёт завершения уже выполняющегося callback'а).

## 2. Зачем это нужно

- Освобождать ресурсы при отключении клиента (`HttpContext.RequestAborted`), shutdown (`IHostApplicationLifetime.ApplicationStopping`, `stoppingToken` в `BackgroundService`), таймаутах.
- Строить **timeout budget** через цепочку вызовов (linked CTS + `CancelAfter`).
- Избегать утечек: незакрытые linked CTS и регистрации — частая причина роста памяти в долгоживущих сервисах.

## 3. Как работает под капотом

- CTS хранит `_state` (NotCanceled / Notifying / NotifyingComplete) и лениво создаваемый `Registrations` — набор `CallbackNode` в двусвязном списке с free-list для переиспользования узлов; добавление/удаление под коротким spin-lock'ом ⚠️ детали меняются между версиями.
- `Register(callback, state)`: если уже отменён — callback вызывается **сразу, синхронно**; иначе узел добавляется, захватывается EC (и `SynchronizationContext`, если `useSynchronizationContext: true`).
- `Cancel()`: CAS состояния → `ExecuteCallbackHandlers` выполняет callback'и **в обратном порядке регистрации** (LIFO), на текущем потоке. Исключения callback'ов собираются в `AggregateException` (или прерывают выполнение при `throwOnFirstException: true`).
- `CancelAsync()` (.NET 8): переносит выполнение callback'ов в ThreadPool — вызывающий не блокируется ими.
- `CancelAfter`: использует `TimerQueueTimer` (один таймер на CTS); `Dispose` CTS освобождает таймер.
- Linked CTS: регистрирует callback в каждом родительском токене → **пока linked CTS не disposed, родитель держит ссылку на него** → утечка, если родитель долгоживущий (например, `ApplicationStopping`).
- `Task.Delay(ms, ct)`, `SemaphoreSlim.WaitAsync(ct)`, `Socket.ReceiveAsync(..., ct)` — регистрируются в токене и завершают свои Task как Canceled.

## 4. История и сравнение платформ

- **.NET 4.0:** модель введена вместе с TPL (до этого — `Thread.Abort`, флаги, `CancelAsync` в EAP).
- **.NET Core:** `Thread.Abort` не поддерживается — кооперативная отмена единственный путь.
- **.NET Core 3.0:** `UnsafeRegister`. **.NET 6:** `TryReset`, `WaitAsync(ct)`, `Register(Action<object?, CancellationToken>)`. **.NET 8:** `CancelAsync`, `CancellationToken.UnsafeRegister` overloads, `TimeProvider` + `CancellationTokenSource(TimeSpan, TimeProvider)` для тестируемых таймаутов.
- **.NET 11:** API стабилен.

## 5. Пример C# / IL

```csharp
// Timeout budget: отмена клиента ИЛИ 2 секунды — что раньше
app.MapGet("/report", async (HttpContext ctx, IReportService svc) =>
{
    using var cts = CancellationTokenSource.CreateLinkedTokenSource(ctx.RequestAborted);
    cts.CancelAfter(TimeSpan.FromSeconds(2));
    try
    {
        return Results.Ok(await svc.BuildAsync(cts.Token));
    }
    catch (OperationCanceledException) when (!ctx.RequestAborted.IsCancellationRequested)
    {
        return Results.StatusCode(StatusCodes.Status504GatewayTimeout);   // наш таймаут, не клиент
    }
});

// CPU-цикл: проверка токена с разумной частотой
for (int i = 0; i < items.Length; i++)
{
    if ((i & 1023) == 0) ct.ThrowIfCancellationRequested();
    Process(items[i]);
}
```

Наблюдение: `using` на linked CTS обязателен; без него при 10k RPS в дампе растёт число `CallbackNode` у долгоживущего родителя.

## 6. Схема

```mermaid
flowchart TD
    P["RequestAborted (parent CTS)"] --> L["Linked CTS"]
    T["CancelAfter timer"] --> L
    L --> TK["CancellationToken (struct)"]
    TK --> A["HttpClient.SendAsync: Register"]
    TK --> B["DbCommand.ExecuteReaderAsync: Register"]
    TK --> C["loop: ThrowIfCancellationRequested"]
    L -->|"Cancel(): sync, LIFO callbacks"| A
    L --> B
    A --> X["Task Canceled -> OperationCanceledException"]
```

## 7. Частые ошибки

- Не делать `Dispose` linked CTS / CTS с `CancelAfter` → утечка регистраций и таймеров.
- Тяжёлая или блокирующая работа в `Register`-callback — выполнится на потоке, вызвавшем `Cancel` (часто — I/O-поток Kestrel при разрыве соединения).
- Вызов `Cancel()` под lock'ом, когда callback'и берут тот же lock → deadlock.
- Ловить `OperationCanceledException` и считать это ошибкой (логировать как Error, ретраить).
- Не передавать токен дальше по цепочке — отмена «застревает» на верхнем уровне.
- Проверять токен в узком цикле на каждой итерации — overhead; проверяй раз в N итераций.

## 8. Применение в проектах

- **ASP.NET Core:** пробрасывай `CancellationToken` в action-параметр (биндинг `RequestAborted`) → EF Core, HttpClient, Dapper. Для мутирующих операций решай осознанно: отмена после commit не должна ломать консистентность.
- **Микросервисы:** deadline propagation — gRPC передаёт deadline в заголовке; для HTTP — собственный заголовок + `CancelAfter(remaining)`. Polly/`Microsoft.Extensions.Http.Resilience` строят attempt/total timeouts на linked CTS.
- **Umbraco:** долгие операции backoffice (экспорт, переиндексация) в hosted service используют `stoppingToken`; `IContentService` не всегда принимает токен — проверяй его между батчами.

> [!tip] Архитектору
> Отмена — часть контракта каждого I/O API: методы без `CancellationToken` в сервисном слое — дефект дизайна. Таймауты строй как бюджет сверху вниз (linked CTS), а не независимые таймауты на каждом уровне.

## 9. Практическое задание

1. ASP.NET Core endpoint с `Task.Delay(30_000, ct)`; закрой вкладку браузера/`curl` с `--max-time 1` — проверь, что задача отменилась (лог).
2. Утечка: в цикле 1M раз `CreateLinkedTokenSource(longLivedToken)` без Dispose; `dotnet-counters monitor System.Runtime` (`gc-heap-size`) и `dotnet-dump` → `dumpheap -stat | findstr CallbackNode`.
3. Сравни время `Cancel()` vs `await CancelAsync()` при callback'е со `Thread.Sleep(500)`.

## 10. Senior/Lead вопросы

- Почему `Cancel()` выполняет callback'и синхронно и какие риски это создаёт?
- Как отличить отмену клиентом от собственного таймаута?
- Когда отменять мутирующую операцию нельзя?

## 11. Официальные источники

- [Cancellation in managed threads](https://learn.microsoft.com/en-us/dotnet/standard/threading/cancellation-in-managed-threads)
- [Source: CancellationTokenSource.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/CancellationTokenSource.cs)
- [Stephen Toub — Performance Improvements in .NET 8 (CancelAsync, TimeProvider)](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [ASP.NET Core — RequestAborted](https://learn.microsoft.com/en-us/dotnet/api/microsoft.aspnetcore.http.httpcontext.requestaborted)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[06 — Async Internals/Topics/iasyncenumerable-t|IAsyncEnumerable]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
