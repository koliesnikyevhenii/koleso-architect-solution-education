---
title: "Async Performance"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Async Performance

> [!summary] Коротко
> Async оптимизирует **масштабируемость** (потоки не простаивают на I/O), а не скорость отдельного вызова: каждый await стоит десятки наносекунд, а реальная suspension — аллокацию box'а, захват EC и переход через ThreadPool. Главные враги производительности async-сервиса — не «лишний await», а **sync-over-async (starvation)**, **неограниченный fan-out**, **аллокации на горячем пути** и **inline-продолжения с тяжёлой работой**. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Модель затрат (порядки величин, x64, .NET 8–11 ⚠️ измеряй на своём железе):

| Сценарий | CPU | Аллокации |
|---|---|---|
| Вызов async-метода, sync-завершение, кешируемый результат | ~единицы–десятки ns | 0 |
| То же, некешируемый `Task<T>` результат | +аллокация Task | ~70 B |
| `ValueTask<T>` sync-завершение | ~как обычный вызов | 0 |
| Реальная suspension (`Task.Yield`, I/O) | сотни ns – мкс (очередь пула, переключение) | box: Task + поля SM (~100–300 B) |
| `PoolingAsyncValueTaskMethodBuilder` после прогрева | чуть больше CPU | ~0 |
| Блокировка потока `.Result` | поток занят на всё время I/O | + wait-событие |

## 2. Зачем это нужно

- Capacity planning: в async-сервисе throughput ограничен CPU и **числом занятых** потоков; одна блокировка на запрос превращает async-сервис в thread-per-request.
- Объяснять p99: очередь ThreadPool (`threadpool-queue-length`) растёт → задержки у всех запросов, даже лёгких.
- Решать, где оправданы `ValueTask`, кеш Task'ов, `Channel<T>`, ограничение параллелизма.

## 3. Как работает под капотом

Ключевые механизмы, определяющие стоимость:
1. **Fast path** (`IsCompleted == true`) — нет box'а, нет EC capture, нет очереди. Всё, что увеличивает долю синхронных завершений (буферизация, кеш), удешевляет async.
2. **Box на suspension** — один объект на async-метод в цепочке (compiler-generated). Цепочка глубины 5 с suspension на дне = 5 box'ов. Runtime Async (.NET 11 preview) целится именно в это.
3. **ThreadPool** — продолжения ставятся в очередь; при блокировках hill climbing добавляет потоки медленно (порядка 1–2 в секунду сверх min ⚠️) → **starvation**: очередь растёт, latency — секунды.
4. **EC capture/restore** — дешёво в .NET Core, но AsyncLocal-ы с change-handler'ами и частые `set` добавляют стоимость.
5. **Contention** — `lock`/`SemaphoreSlim` вокруг await-кода; `SemaphoreSlim.WaitAsync` при contention аллоцирует.

Инструменты:
- `dotnet-counters monitor -n App System.Runtime Microsoft.AspNetCore.Hosting` — `threadpool-queue-length`, `threadpool-thread-count`, `alloc-rate`, `gc-heap-size`, `monitor-lock-contention-count`, `requests-per-second`. С .NET 9 — также метрики `dotnet.thread_pool.*` через `System.Runtime` meter ⚠️ имена.
- `dotnet-trace collect (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` / `gc-verbose`; PerfView «Thread Time (with StartStop Activities)».
- `dotnet-stack report -p <pid>` — снимок стеков всех потоков (видно, где они блокируются).
- BenchmarkDotNet `[MemoryDiagnoser]`, `[ThreadingDiagnoser]`.

## 4. История и сравнение платформ

- **.NET Framework:** 3–4 аллокации на suspension, native ThreadPool, `AspNetSynchronizationContext`.
- **.NET Core 2.1–3.0:** box = Task, `IValueTaskSource`, Kestrel на Pipelines.
- **.NET 6:** managed ThreadPool, **starvation-mitigation** (быстрее инжектирует потоки при блокировке в `Task.Wait`/`.Result` ⚠️ — эвристика, не решение), pooling builders.
- **.NET 8:** `ConfigureAwaitOptions`, `TimeProvider`, улучшения `Task.WhenAll`.
- **.NET 11:** Runtime Async (preview) — меньше промежуточных Task и box'ов в цепочках; см. [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|сравнение]].

## 5. Пример C# / IL

```csharp
// 1. Elide async для pass-through (без using/try): минус один box
public Task<User?> GetAsync(int id) => _repo.GetAsync(id);              // OK
// НЕ делай так, если есть using/try: Dispose выполнится раньше завершения
public Task<User?> GetBad(int id) { using var s = Open(); return s.GetAsync(id); }   // баг

// 2. Кеш Task для частых значений
private static readonly Task<bool> s_true = Task.FromResult(true), s_false = Task.FromResult(false);

// 3. Ограниченный fan-out вместо WhenAll на 10 000 элементов
await Parallel.ForEachAsync(ids, new ParallelOptions { MaxDegreeOfParallelism = 16 },
    async (id, ct) => await client.SyncAsync(id, ct));

// 4. Антипаттерн: sync-over-async — блокирует поток пула
var user = _repo.GetAsync(id).Result;   // под нагрузкой -> starvation
```

Наблюдение: под нагрузкой (bombardier `-c 200`) вариант 4 даёт рост `threadpool-queue-length` и p99 в секундах; async-вариант — стабильная очередь около 0.

## 6. Схема

```mermaid
flowchart TD
    R["Request"] --> A{"blocking call inside?"}
    A -->|"yes: .Result / Wait / sync IO"| B["thread busy for whole IO"]
    B --> C["ThreadPool queue grows"]
    C --> D["hill climbing adds threads slowly"]
    D --> E["latency p99 seconds: starvation"]
    A -->|"no: await"| F{"await completes sync?"}
    F -->|yes| G["fast path: ~ns, 0 alloc"]
    F -->|no| H["box + EC capture + queue continuation"]
    H --> I["thread returns to pool: scalable"]
```

## 7. Частые ошибки

- Sync-over-async в «одном маленьком месте» (конструктор, DI-фабрика, `IOptions` валидация, логгер-синк).
- `WhenAll` на тысячах задач к внешнему сервису → исчерпание соединений, 429, SNAT.
- Повышать `ThreadPool.SetMinThreads` вместо устранения блокировок (маскирует проблему; допустимо как временная мера).
- Elide async при наличии `using`/`try` → ранний Dispose, потерянные исключения в стеке.
- `Task.Run` внутри ASP.NET Core «для параллельности» одного запроса.
- Оптимизировать await'ы, не измерив: в типичном API время уходит в БД/сеть, а не в state machine.

## 8. Применение в проектах

- **ASP.NET Core:** SLO-дашборд: RPS, p50/p99, `threadpool-queue-length`, `alloc-rate`, GC pause. Правило ревью: никаких `.Result`/`.Wait()`/`GetAwaiter().GetResult()` в request path (анализаторы `VSTHRD002`, `CA2012` для ValueTask).
- **Микросервисы:** лимиты контейнера (CPU 1–2) → маленький пул; `DOTNET_GCHeapHardLimit`/server GC выбирай осознанно; bulkhead на fan-out (`SemaphoreSlim`, `Parallel.ForEachAsync`, Polly rate limiter).
- **Umbraco:** частые источники sync-over-async — кастомные `IContentFinder` и property value converters, вызывающие async API синхронно; выносить загрузку в кеш, прогреваемый в фоне.

> [!tip] Архитектору
> Async-производительность — это свойство **всей цепочки**: одна синхронная блокировка сводит на нет масштабируемость сервиса. Делай «no sync-over-async» архитектурным правилом с анализаторами в CI и метрикой `threadpool-queue-length` в алертах.

## 9. Практическое задание

1. Лаба [[11 — Practical Labs/10--threadpool-starvation]]: Minimal API с эндпоинтами `/async` и `/sync-over-async` (`Task.Delay(500).Wait()`); `bombardier -c 200 -d 30s`; снимай `dotnet-counters`; затем `dotnet-stack report` — найди потоки в `Wait`.
2. Лаба [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]: Task vs ValueTask vs pooling при разной доле sync-завершений.
3. Лаба [[11 — Practical Labs/15--profile-asp-net-core-api]]: найди топ-аллокации `AsyncStateMachineBox` в реальном API.

## 10. Senior/Lead вопросы

- Почему async может быть медленнее sync для одного запроса и всё равно правильным выбором?
- Как отличить starvation от медленной БД по метрикам?
- Когда допустимо поднять `SetMinThreads`?
- Какие правила code review/analyzers ты введёшь в команде?

## 11. Официальные источники

- [ASP.NET Core best practices — avoid blocking calls](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/best-practices)
- [Debug ThreadPool starvation](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-threadpool-starvation)
- [Well-known EventCounters / metrics in .NET](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/available-counters)
- [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]] · [[06 — Async Internals/Topics/i-o-completion|I/O Completion]]
- BenchmarkDotNet: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Мета 04]] · модель производительности: [[High-Performance Data Processing в .NET — курс/01 — Модель производительности обработки данных|HPDP 01]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
