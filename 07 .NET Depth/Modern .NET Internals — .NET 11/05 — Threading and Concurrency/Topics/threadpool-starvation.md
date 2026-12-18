---
title: "ThreadPool Starvation"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ThreadPool Starvation

> [!summary] Коротко
> **Starvation** — в очереди пула есть работа, но все потоки пула заняты (обычно **заблокированы**, а не считают), а новые добавляются медленнее, чем приходит работа. Симптом: latency растёт ступенькой до секунд, CPU низкий, `queue.length` растёт, `thread.count` медленно ползёт вверх. Главная причина в ASP.NET Core — **sync-over-async** и синхронный I/O. Механика инъекции — в [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]].

> [!tip] Архитектору
> Это самый частый «необъяснимый» production-инцидент .NET-сервисов: под нагрузкой всё замирает, через минуту «само проходит». Архитектурные защиты: запрет sync-over-async (analyzers + review), изоляция синхронных зависимостей (bulkhead), лимиты конкуренции на входе, алерт на `queue.length`, и **readiness/liveness пробы, которые не убивают под из-за starvation** (иначе каскад рестартов).

## 1. Что это такое

Пул держит около `MinThreads` (= CPU) потоков «бесплатно». Если они **ждут** (`.Result`, `Wait()`, `Thread.Sleep`, sync DB/HTTP/file, долгий `lock`), work items в очереди не исполняются. Среди этих items — **продолжения тех самых Task**, которых ждут заблокированные потоки. Получается самоусиливающаяся петля: чем больше блокировок, тем меньше потоков завершают ожидание. Выйти позволяет только инъекция новых потоков (Gate thread ~каждые 500 ms + cooperative blocking), поэтому система «оттаивает» медленно. При бесконечном потоке запросов можно не выйти никогда — до таймаутов и рестарта.

Это **не deadlock** (прогресс возможен) и **не CPU saturation** (CPU низкий).

## 2. Зачем это нужно

Понимание даёт правильный диагноз вместо «добавим подов». Типичные production-симптомы:
- p99 latency от 50 ms внезапно до 5–30 s, при этом CPU 10–20%;
- `TaskCanceledException`/`HttpClient` timeout на **исходящих** вызовах, хотя downstream быстрый (продолжение просто не получило поток);
- health check таймаутит → k8s рестартует под → нагрузка уходит на соседей → те тоже голодают (каскад);
- после рестарта всё хорошо до следующего пика.

## 3. Как работает под капотом

```mermaid
sequenceDiagram
    participant Q as Global queue
    participant W as Workers (N = MinThreads)
    participant IO as Socket / HttpClient
    participant G as Gate thread (~500ms)
    Q->>W: request A..N
    W->>IO: SendAsync(...).Result  (blocks)
    IO-->>Q: completion → continuation item
    Note over W: all N workers blocked waiting for continuations
    Q->>Q: requests + continuations pile up
    G->>G: no progress since last check
    G->>W: +1 thread (Reason=Starvation)
    W->>Q: new thread takes next item (often a NEW request → blocks too)
```

Ключевые детали:
1. Новый поток берёт item из **глобальной** очереди FIFO: часто это **новый запрос**, а не продолжение, которое разблокировало бы старый — поэтому даже инъекция помогает плохо.
2. **Cooperative blocking** (.NET 6+): блокировка на `Task` из потока пула ускоряет инъекцию (до `ProcessorCount × ThreadsToAddWithoutDelay_ProcCountFactor` без задержки, далее с нарастающим `DelayStepMs` до `MaxDelayMs`). Это сильно смягчило sync-over-async, но **не** помогает при `Thread.Sleep`, синхронном I/O, `Monitor`, `SemaphoreSlim.Wait` ⚠️ (последнее проверь в source — `SemaphoreSlim.Wait` не уведомляет пул о блокировке).
3. При нехватке памяти пул намеренно замедляет инъекцию (`Blocking.IgnoreMemoryUsage`).
4. В контейнере с `--cpus=1` MinThreads = 1: достаточно одного блокирующего запроса, чтобы следующий ждал Gate thread.

**Источники блокировок (чек-лист для review):**
- `.Result`, `.Wait()`, `GetAwaiter().GetResult()`, `Task.WaitAll`, `.Result` внутри `lock`;
- sync API поверх async: `HttpClient.Send` (sync), `Stream.Read` у сетевых потоков, sync EF Core (`ToList()`, `SaveChanges()`) — блокируют поток на всё время round-trip;
- `Thread.Sleep`, sync retry с `Thread.Sleep` в Polly-подобном самописном коде;
- долгие `lock`/`Monitor` с I/O внутри; конкуренция за один lock;
- `Parallel.For/ForEach` внутри запроса (захватывает потоки пула и ждёт их);
- синхронные логгеры/sinks (файл, сеть) без буфера;
- конструкторы DI-сервисов, делающие I/O синхронно (`IOptions` с запросом в БД);
- `IHostedService.StartAsync`, который блокирует.

## 4. История и сравнение платформ

- **.NET Framework / ASP.NET:** была ещё и `SynchronizationContext` → классический deadlock вместо starvation ([[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]); `machine.config` `minWorkerThreads` — популярный «костыль».
- **.NET Core 2.x–3.x:** нативный пул, только Gate-инъекция; starvation под нагрузкой — классический инцидент; Kestrel с 3.0 запретил синхронный I/O по умолчанию (`AllowSynchronousIO = false`) ровно из-за этого.
- **.NET 6:** managed пул + cooperative blocking — sync-over-async стал «мягче», но не безопасен.
- **.NET 8/9:** метрики `dotnet.thread_pool.*` (.NET 9 meter), `UseWindowsThreadPool` (другая модель инъекции).
- **.NET 11:** алгоритм не менялся по release notes ⚠️; Runtime Async не устраняет starvation — блокировка остаётся блокировкой.

## 5. Пример C# / IL

```csharp
// Program.cs (net11.0, dotnet new web)
var app = WebApplication.CreateBuilder(args).Build();
var http = new HttpClient { BaseAddress = new("http://localhost:5000") };

app.MapGet("/slow", async () => { await Task.Delay(100); return "ok"; });

// ❌ sync-over-async: поток пула ждёт продолжение, которому тоже нужен поток пула
app.MapGet("/bad", () => http.GetStringAsync("/slow").Result);

// ❌ блокировка без cooperative-blocking-сигнала
app.MapGet("/sleep", () => { Thread.Sleep(100); return "ok"; });

// ✅ async all the way
app.MapGet("/good", async () => await http.GetStringAsync("/slow"));

app.Run("http://localhost:5000");
```

```powershell
# Нагрузка (bombardier или k6), 200 соединений, 30 с
bombardier -c 200 -d 30s http://localhost:5000/good
bombardier -c 200 -d 30s http://localhost:5000/bad
```

Ожидаемое наблюдение: `/good` — ~100 ms latency, мало потоков. `/bad` — latency растёт до секунд, `thread.count` поднимается до сотен, CPU низкий; после окончания нагрузки потоки через ~20 s простоя уходят. `/sleep` при том же числе соединений ведёт себя хуже `/bad` (нет cooperative blocking).

## 6. Схема

```mermaid
flowchart LR
    R["Входящие запросы"] --> Q[("queue.length ↑")]
    Q --> W["Workers заняты"]
    W -->|"блокировка .Result / sync I/O"| B["Ждут продолжение"]
    B -->|"продолжение тоже в очереди"| Q
    G["Gate thread +1 поток / ~0.5s"] --> W
    W -.->|"latency ↑, CPU ↓"| H["Health check timeout → restart → каскад"]
```

## 7. Частые ошибки

- **Лечить `SetMinThreads(500)`** и закрыть тикет. Это турникет: помогает пережить инцидент, но скрывает причину, увеличивает память и переключения. Если используешь — ADR + метрика + тикет на устранение блокировок.
- Искать CPU-hot path в профайлере: при starvation CPU-профиль пустой. Нужен **wall-clock / stacks of all threads**.
- Масштабировать горизонтально без анализа — каждый под голодает одинаково.
- Оборачивать sync-код в `Task.Run(...)` и тут же `.Result` — две занятые единицы вместо одной.
- Liveness probe, зависящая от пула: под живой, но проба не успевает → рестарт. Лучше лёгкая liveness и честная readiness.
- Думать, что `ConfigureAwait(false)` лечит starvation: он лечит deadlock с SyncContext, а не нехватку потоков.

## 8. Применение в проектах

- **Диагностика (runbook):**
  1. `dotnet-counters monitor -p <PID> --counters System.Runtime` — `dotnet.thread_pool.queue.length` > 0 устойчиво, `thread.count` растёт, CPU низкий → starvation.
  2. `dotnet-stack report -p <PID>` или `dotnet-dump collect` → `analyze` → `clrstack -all` / `pstacks` ⚠️ (команда `parallelstacks` есть в новых версиях SOS) — найди сотни одинаковых стеков с `Task.Wait`/`GetResult`/`Monitor.Enter`/`Socket.Receive`. `threadpool` в SOS покажет очередь.
  3. `dotnet-trace collect -p <PID> (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` ⚠️(имя профиля зависит от версии tool) + Threading keyword → `Reason=Starvation` в событиях Adjustment.
  4. В APM (Application Insights / OTel) — метрики `dotnet.thread_pool.*` из meter `System.Runtime` (.NET 9+).
- **Профилактика:** analyzers (`Microsoft.VisualStudio.Threading.Analyzers` VSTHRD002/103, CA2012 и др. ⚠️ коды проверь), правило review «никаких `.Result` в request path», `AllowSynchronousIO=false` оставить; bulkhead для синхронных SDK (`SemaphoreSlim` + выделенные потоки или Channel + N выделенных consumer-потоков); rate limiting/concurrency limiter на входе (`Microsoft.AspNetCore.RateLimiting`).
- **Микросервисы:** алерт на `queue.length` и на отношение «latency высокая / CPU низкий»; пробы раздельно.
- **Umbraco:** частые источники — синхронные вызовы внешних API в `INotificationHandler` (сохранение контента), синхронный `IContentService` в контроллере, view components/partials, которые делают `.Result` на HttpClient, Examine rebuild в request path, `Task.Run(...).Wait()` в legacy-коде, перенесённом с Framework.

## 9. Практическое задание

1. Выполни [[11 — Practical Labs/10--threadpool-starvation|Lab 10 — ThreadPool Starvation]], используя код выше (три endpoint'а).
2. Для каждого endpoint запиши: p50/p99 (bombardier), пик `thread.count`, `queue.length`, CPU. Повтори в Docker `--cpus=1`.
3. Во время `/bad` сними `dotnet-dump collect -p <PID>`; в `analyze` найди стек с `TaskAwaiter.GetResult` и посчитай такие потоки.
4. Включи `<ThreadPoolMinThreads>200</ThreadPoolMinThreads>` и покажи, что симптом смягчается, но память/потоки растут; запиши вывод в формате мини-ADR «почему не это решение».
5. Перепиши `/bad` правильно и подтверди метриками.

## 10. Senior/Lead вопросы

- Почему при starvation CPU низкий, а latency высокая? Чем это отличается от CPU saturation и от deadlock?
- Почему инъекция потоков даже при cooperative blocking может не спасти под постоянной нагрузкой?
- Как бы ты построил защиту на уровне платформы (analyzers, метрики, лимиты, пробы)?
- Когда `SetMinThreads` — легитимное решение?
- Как изолировать неизбежно синхронную библиотеку?

## 11. Официальные источники

- [Debug ThreadPool starvation (learn.microsoft.com tutorial)](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-threadpool-starvation)
- [Threading config — Blocking.* settings (.NET 6+)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/threading)
- [ASP.NET Core best practices — avoid blocking calls](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/best-practices)
- David Fowler — *AspNetCoreDiagnosticScenarios* (AsyncGuidance.md) на GitHub
- [Built-in metrics — System.Runtime](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]] · [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]
- [[06 — Async Internals/Topics/configureawait|ConfigureAwait]]
- [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]]
- [[11 — Practical Labs/10--threadpool-starvation|Lab 10]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл starvation и вылечил его без `SetMinThreads`.
- [ ] Могу по трём метрикам отличить starvation от CPU saturation и deadlock.
- [ ] Нашёл блокирующие стеки в dump.
- [ ] Составил чек-лист code review для своей команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
