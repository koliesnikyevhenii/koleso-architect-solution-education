---
title: "SemaphoreSlim"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# SemaphoreSlim

> [!summary] Коротко
> `SemaphoreSlim` — лёгкий **внутрипроцессный** семафор со счётчиком и **`WaitAsync`**. Без thread affinity → это стандартный «async lock» (`new SemaphoreSlim(1, 1)`) и throttler («не больше N параллельных вызовов»). Внутри: `Monitor` над своим объектом, spin для синхронных ожидающих и **связный список `TaskNode`** для асинхронных. Не reentrant.

> [!tip] Архитектору
> SemaphoreSlim — это **bulkhead** в миниатюре: ограничение конкуренции к зависимости (БД, partner API, синхронный SDK). Для политик «N в секунду», очередей и отказа при переполнении лучше `System.Threading.RateLimiting` (.NET 7+) или Polly/`Microsoft.Extensions.Http.Resilience` — у них есть метрики и rejection.

## 1. Что это такое

- `new SemaphoreSlim(initialCount, maxCount)`, `Wait(timeout, ct)`, **`WaitAsync(timeout, ct)`** (возвращает `Task`/`Task<bool>`), `Release(n)`, `CurrentCount`, `AvailableWaitHandle` (лениво создаёт kernel event — избегай).
- Не связан с ОС-объектом (в отличие от `Semaphore`), не именованный, не межпроцессный.
- Нет владельца: `Release` может вызвать любой поток — поэтому работает через `await`.
- **Не reentrant**: повторный `WaitAsync` в той же логической операции при count=1 → self-deadlock.

## 2. Зачем это нужно

- Взаимоисключение в async-коде (refresh токена, lazy async init, запись в общий файл).
- Throttling: «не больше 10 одновременных запросов к partner API», «не больше 4 параллельных конвертаций PDF».
- Понимание внутренностей объясняет: почему `Wait()` в async-пути — источник [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]], почему `CurrentCount` нельзя использовать для логики, почему per-key семафоры текут.

## 3. Как работает под капотом

Поля (по `SemaphoreSlim.cs`): `volatile int m_currentCount`, `m_maxCount`, `int m_waitCount`, `int m_countOfWaitersPulsedToWake`, `StrongBox<bool> m_lockObjAndDisposed` (используется как **Monitor-объект**), `TaskNode? m_asyncHead, m_asyncTail`.

**Wait (sync):**
1. Fast path: `m_currentCount > 0` → под lock декремент (на самом деле сначала короткий spin через `SpinWait`, пока count == 0).
2. Иначе `m_waitCount++` и `Monitor.Wait(m_lockObj, timeout)` в цикле до count > 0. Поток **блокирован** — пул об этом не знает ⚠️ (cooperative blocking срабатывает только на ожидание Task).

**WaitAsync:**
1. Под lock: если `m_currentCount > 0` и нет асинхронных ожидающих → декремент, вернуть **кэшированный завершённый `Task<bool>(true)`** — без аллокаций.
2. Иначе создаётся `TaskNode : Task<bool>` и добавляется в **хвост** связного списка; при таймауте/отмене — отдельная ветка (`WaitUntilCountOrTimeoutAsync` с `Task.WhenAny`/таймером, аллокации).

**Release(n):**
1. Под lock: `m_currentCount += n` (проверка `maxCount` → `SemaphoreFullException`).
2. Будит синхронных ожидающих (`Monitor.Pulse` по числу) и, если остался count, отдаёт его **асинхронным** из **головы** списка — FIFO среди async-ожидающих. Завершение `TaskNode` идёт с `RunContinuationsAsynchronously`, чтобы продолжение не выполнялось внутри lock/`Release` ⚠️ (проверь в source).
3. Синхронные ожидающие имеют приоритет перед async ⚠️; строгой справедливости между ними нет.

## 4. История и сравнение платформ

- **.NET Framework 4.0:** `SemaphoreSlim` (только sync); **4.5:** `WaitAsync`.
- **.NET Core:** оптимизации аллокаций (кэшированные Task, без `AvailableWaitHandle`).
- **.NET 6:** `Parallel.ForEachAsync` (`MaxDegreeOfParallelism`) — часто заменяет ручной `SemaphoreSlim`-throttling.
- **.NET 7:** `System.Threading.RateLimiting` (`ConcurrencyLimiter`, `TokenBucketRateLimiter`, …) + ASP.NET Core rate limiting middleware.
- **.NET 11:** изменений API нет ⚠️.
- Аналоги: Java `Semaphore`, `kotlinx.coroutines.sync.Semaphore`/`Mutex`.

## 5. Пример C# / IL

```csharp
// 1) Async mutual exclusion: единственный refresh токена
sealed class TokenProvider(HttpClient http)
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private string? _token; private DateTimeOffset _exp;

    public async ValueTask<string> GetAsync(CancellationToken ct)
    {
        if (_token is { } t && _exp > DateTimeOffset.UtcNow) return t;   // fast path без lock
        await _gate.WaitAsync(ct);
        try
        {
            if (_token is { } t2 && _exp > DateTimeOffset.UtcNow) return t2; // double-check
            var (tok, ttl) = await FetchAsync(ct);
            _exp = DateTimeOffset.UtcNow + ttl;
            _token = tok;                     // reference write = publish (см. Memory Model)
            return tok;
        }
        finally { _gate.Release(); }
    }
    private Task<(string, TimeSpan)> FetchAsync(CancellationToken ct) => throw new NotImplementedException();
}

// 2) Throttling: не больше 8 одновременных вызовов
var throttle = new SemaphoreSlim(8);
var tasks = urls.Select(async url =>
{
    await throttle.WaitAsync();
    try { return await http.GetStringAsync(url); }
    finally { throttle.Release(); }
});
// Альтернатива .NET 6+: await Parallel.ForEachAsync(urls, new ParallelOptions { MaxDegreeOfParallelism = 8 }, ...)
```

Ожидаемое наблюдение: при 1000 url одновременно в полёте ≤ 8 запросов; `WaitAsync` без конкуренции не аллоцирует (проверь `[MemoryDiagnoser]`).

## 6. Схема

```mermaid
flowchart TB
    WA["WaitAsync()"] --> C{"count > 0 и нет async waiters?"}
    C -->|yes| FAST["count-- → cached completed Task(true)"]
    C -->|no| NODE["new TaskNode → append tail"]
    W["Wait() sync"] --> SP["SpinWait"] --> MW["Monitor.Wait (thread blocked)"]
    R["Release()"] --> L["lock m_lockObj: count += n"]
    L --> P["Pulse sync waiters"]
    L --> H["complete async head (FIFO)"]
```

## 7. Частые ошибки

- `Release()` не в `finally`, или `Release` при неудачном `Wait(timeout)` (возвращает `false`!) → счётчик «утекает вверх»; без `maxCount` исключения не будет.
- `_gate.Wait()` в async-коде → блокировка потока пула.
- Reentrancy: метод под семафором вызывает другой метод, который тоже `WaitAsync` на том же семафоре → вечное ожидание.
- Per-key locks через `ConcurrentDictionary<string, SemaphoreSlim>` без удаления → утечка памяти; удаление без ref-count → гонка (два разных семафора на один ключ). Используй готовые библиотеки (`AsyncKeyedLock` ⚠️) или striping по hash.
- Опираться на `CurrentCount` для принятия решений — значение устаревает сразу.
- Использовать как distributed throttle между репликами — каждый под считает сам; глобальный лимит = N × replicas.

## 8. Применение в проектах

- **ASP.NET Core:** async-инициализация singleton (кэш токена, warm-up), сериализация записи в файл; ограничение параллельных тяжёлых операций (генерация PDF/изображений) — вместе с 429 при переполнении (лучше `ConcurrencyLimiter` с очередью и отказом).
- **Микросервисы:** bulkhead к зависимостям. Помни: лимит per pod; согласуй с connection pool БД (`Max Pool Size`) и лимитами partner API.
- **Umbraco:** throttling внешних интеграций в notification handlers, единичный refresh кэша навигации, ограничение параллелизма в кастомных импортёрах контента (Umbraco services не любят массовую параллельную запись — scope/SQL locks).

## 9. Практическое задание

1. BenchmarkDotNet + `[MemoryDiagnoser]`: `WaitAsync/Release` без конкуренции, с конкуренцией 4 задач; сравни с `lock` (sync) — [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet]].
2. Воспроизведи self-deadlock reentrancy и найди его через `dotnet-dump` → `dumpasync` (асинхронные стеки висящих задач).
3. Сравни throttling `SemaphoreSlim(8)` vs `Parallel.ForEachAsync(MaxDegreeOfParallelism=8)` vs `ConcurrencyLimiter(permitLimit:8, queueLimit:100)` по коду, метрикам и поведению при переполнении.
4. Открой `SemaphoreSlim.cs` на source.dot.net и найди, где создаётся `TaskNode` и как Release выбирает между sync и async waiters.

## 10. Senior/Lead вопросы

- Почему `SemaphoreSlim(1,1)` работает через await, а `lock` — нет?
- Чем семафор отличается от rate limiter? Когда нужен каждый?
- Как сделать per-key async lock без утечек?
- Где в архитектуре ставить bulkhead и как его наблюдать?

## 11. Официальные источники

- [SemaphoreSlim class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.semaphoreslim)
- [Semaphore and SemaphoreSlim](https://learn.microsoft.com/en-us/dotnet/standard/threading/semaphore-and-semaphoreslim)
- [Rate limiting in .NET (System.Threading.RateLimiting)](https://devblogs.microsoft.com/dotnet/announcing-rate-limiting-for-dotnet/)
- [source.dot.net — SemaphoreSlim.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/SemaphoreSlim.cs)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/mutex|Mutex]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]] · [[05 — Threading and Concurrency/Topics/system-threading-channels|Channels]]
- [[Race condition]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил отсутствие аллокаций на fast path.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
