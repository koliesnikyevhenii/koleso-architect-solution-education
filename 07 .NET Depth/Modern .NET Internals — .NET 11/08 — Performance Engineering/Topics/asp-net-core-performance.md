---
title: "ASP.NET Core Performance"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ASP.NET Core Performance

> [!summary] Коротко
> Производительность ASP.NET Core определяется не «скоростью фреймворка» (он один из самых быстрых по TechEmpower), а тем, как ваш код взаимодействует с его конвейером: Kestrel → middleware → routing → endpoint → сериализация → I/O, и с ресурсами runtime — ThreadPool, GC, пулами соединений. Эта заметка — **runbook «симптом → причина → инструмент → фикс»** для API и Umbraco-сайтов. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Путь запроса:
1. **Kestrel transport** (sockets; на Linux — epoll, на Windows — IOCP) принимает соединение, читает байты в `System.IO.Pipelines` (`PipeReader`) из пулового `MemoryPool<byte>` (slab-блоки, 4 KB ⚠️).
2. **HTTP/1.1, /2, /3 парсер** (на span-ах, без аллокаций строк для известных заголовков) → `HttpContext` (переиспользуется через пул контекстов на соединение).
3. **Middleware pipeline** — цепочка `RequestDelegate`, собранная один раз при старте.
4. **Routing** (DFA-матчинг endpoint-ов) → **endpoint** (Minimal API / MVC controller / Razor / gRPC).
5. **Сериализация** (`System.Text.Json`) прямо в `PipeWriter` ответа.
6. Всё асинхронно на ThreadPool: поток не принадлежит запросу, `await` I/O освобождает поток.

## 2. Зачем это нужно

Типичные проблемы production не в Kestrel, а в:
- **sync-over-async** (`.Result`, `.Wait()`, синхронный I/O) → ThreadPool starvation: CPU низкий, latency растёт ступенькой;
- **аллокациях** (большие `string`/`byte[]`, буферизация тела, LINQ) → GC-паузы и хвосты p99;
- **N+1 и chatty I/O** к БД/сервисам, отсутствие кэша;
- **исчерпании пулов** (DB connections, `HttpClient` без factory → socket exhaustion, SNAT);
- **логировании** и сериализации на горячем пути.

## 3. Как работает под капотом

- **Kestrel + Pipelines:** данные читаются в пуловые буферы; парсер работает по `ReadOnlySequence<byte>` — поэтому сам приём почти не аллоцирует. Ваш код, который делает `ReadToEndAsync()` в `string`, ломает это свойство.
- **ThreadPool:** запросы — work items в глобальной/локальных очередях. Блокировка потока → пул добавляет потоки через hill-climbing и starvation-детектор постепенно, а не мгновенно ([[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]]). Отсюда «ступенька» latency при всплеске.
- **Синхронный I/O запрещён по умолчанию** (`AllowSynchronousIO = false` с ASP.NET Core 3.0) — `InvalidOperationException` вместо тихой блокировки.
- **GC:** ASP.NET Core по умолчанию Server GC (куча на ядро); с .NET 9 включён **DATAS** — число куч адаптируется к нагрузке, что важно для контейнеров с малыми лимитами ([[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation GC]]).
- **Minimal APIs:** `RequestDelegateFactory` строит делегат биндинга при старте; **Request Delegate Generator** (source generator, .NET 8) делает это на этапе компиляции — нужно для Native AOT и ускоряет старт.
- **JSON:** `JsonSerializerContext` (source-gen) убирает reflection-метаданные при старте и для AOT; сериализация потоково пишет в `PipeWriter`.
- **Response/Output caching, HybridCache (.NET 9, stampede protection), Rate limiting (.NET 7), Response compression** — встроенные middleware с измеримой ценой.

## 4. История и сравнение платформ

- **ASP.NET (System.Web, .NET Framework):** IIS integrated pipeline, `HttpContext.Current`, синхронный I/O по умолчанию, `SynchronizationContext` (deadlock-и `.Result`), thread-per-request модель.
- **ASP.NET Core 1–2:** Kestrel на libuv → managed sockets transport (2.1); **3.0:** Pipelines везде, sync I/O off, endpoint routing, System.Text.Json; нет `SynchronizationContext`.
- **.NET 6:** Minimal APIs; **.NET 7:** rate limiting, output caching; **.NET 8:** Native AOT для API, RDG, встроенные метрики, `IExceptionHandler`; **.NET 9:** HybridCache, `MapStaticAssets`, DATAS по умолчанию; **.NET 10–11:** ⚠️ сверить «What's new in ASP.NET Core» (validation в Minimal API, OpenAPI 3.1, и т.д.) — точный список не проверен.

## 5. Пример C# / IL

Антипаттерны и исправления в одном эндпоинте:

```csharp
// ❌ До
app.MapPost("/import", (HttpRequest req, AppDb db) =>
{
    var body = new StreamReader(req.Body).ReadToEndAsync().Result;          // sync-over-async + LOH string
    var items = JsonSerializer.Deserialize<List<Item>>(body)!;              // reflection, второй буфер
    foreach (var i in items) { db.Items.Add(i); db.SaveChanges(); }         // N round-trips
    return Results.Ok(items.Count);
});

// ✅ После
app.MapPost("/import", async (HttpRequest req, AppDb db, CancellationToken ct) =>
{
    var count = 0;
    await foreach (var item in JsonSerializer.DeserializeAsyncEnumerable(
                       req.Body, AppJson.Default.Item, ct))                   // потоково, source-gen
    {
        db.Items.Add(item!);
        if (++count % 1000 == 0) await db.SaveChangesAsync(ct);              // батчи
    }
    await db.SaveChangesAsync(ct);
    return Results.Ok(count);
});

[JsonSerializable(typeof(Item))]
internal partial class AppJson : JsonSerializerContext;
```

Ожидаемое наблюдение (bombardier/k6 с телом 5 MB): «до» — рост `dotnet.thread_pool.queue.length`, LOH-аллокации, gen2 GC; «после» — стабильная очередь, аллокации на запрос падают на порядок, RPS растёт. Числа — только из своего замера.

## 6. Схема

```mermaid
flowchart LR
    N["Socket (epoll/IOCP)"] --> K["Kestrel: Pipelines + MemoryPool"]
    K --> P["HTTP/1.1·2·3 parser → HttpContext (pooled)"]
    P --> M["Middleware: exception → HSTS → static → routing → auth → rate limit → output cache"]
    M --> E["Endpoint: Minimal API / MVC / Razor"]
    E --> IO["await DB / HttpClient / cache"]
    E --> J["System.Text.Json → PipeWriter"]
    IO -. "блокировка = starvation" .-> TP["ThreadPool"]
    J -. "аллокации = GC паузы" .-> GC["GC (Server + DATAS)"]
```

## 7. Частые ошибки

- `.Result`/`.Wait()`/`Task.Run` вокруг синхронного кода «для асинхронности».
- `new HttpClient()` на запрос → socket exhaustion; нет `PooledConnectionLifetime` → устаревший DNS.
- Буферизация больших тел/ответов в `string`/`MemoryStream` → LOH.
- `IMemoryCache` без лимита размера; кэш-стемпиды (решает HybridCache).
- Синхронное логирование в файл/консоль под нагрузкой; `LogDebug($"...")`.
- EF Core: tracking там, где он не нужен (`AsNoTracking`), N+1, нет `DbContext` pooling, нет compiled queries для горячих запросов.
- Middleware порядок: дорогие middleware (auth, logging тела) до static files/health checks.
- Health check, который ходит в БД каждые 5 s с каждого pod-а.

## 8. Применение в проектах

- **ASP.NET Core API:** baseline под нагрузкой (k6/bombardier/NBomber) + `dotnet-counters` + OTel; бюджеты latency per endpoint; `[MemoryDiagnoser]`-бенчмарки на сериализацию и маппинг. Подробный чеклист — [[dotnet-performance-tips-1m-users]].
- **Микросервисы:** Native AOT + RDG для быстрого старта и малой памяти (serverless, scale-to-zero); `IHttpClientFactory` + resilience handler; gRPC для внутренних chatty-вызовов; CPU limits и CFS throttling.
- **Umbraco (ASP.NET Core под капотом):** output caching / CDN для публичных страниц, HybridCache content cache (Umbraco 15+), избегать обхода дерева в Razor (`Descendants()` на root), Examine вместо LINQ по контенту, вынос тяжёлых notification handlers в фон, отдельный профиль back-office vs frontend трафика.

> [!tip] Архитектору
> Решения с наибольшим эффектом — архитектурные: кэширование на краю (CDN/output cache), потоковая обработка вместо буферизации, async end-to-end, правильные пулы соединений, AOT там, где важен старт. Микрооптимизации middleware почти никогда не попадают в топ профиля.

## 9. Практическое задание

1. Реализуй оба варианта `/import` за разными маршрутами; сгенерируй JSON 5 MB / 50 000 элементов.
2. Нагрузка `k6`/`bombardier -c 50 -d 60s -m POST -f items.json`; параллельно `dotnet-counters monitor --counters System.Runtime,Microsoft.AspNetCore.Hosting,Microsoft.AspNetCore.Server.Kestrel`.
3. Сними `dotnet-trace` для обоих вариантов, сравни аллокации (`gc-verbose`) и стеки ожидания.
4. Повтори лабораторную [[11 — Practical Labs/15--profile-asp-net-core-api]] и [[11 — Practical Labs/10--threadpool-starvation]].
5. Опубликуй вариант «после» с `PublishAot=true` и сравни startup time и working set с JIT-версией ([[11 — Practical Labs/14--native-aot-vs-jit]]).

## 10. Senior/Lead вопросы

- Почему latency при starvation растёт «ступенькой», а не плавно?
- Где в конвейере ASP.NET Core нет аллокаций и как ваш код это ломает?
- Когда Native AOT для API оправдан, а когда нет?
- Как выбрать между output cache, HybridCache и CDN для Umbraco-сайта?

## 11. Официальные источники

- [ASP.NET Core performance best practices](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/best-practices)
- [Kestrel](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/servers/kestrel) · [HybridCache](https://learn.microsoft.com/en-us/aspnet/core/performance/caching/hybrid)
- [Native AOT for ASP.NET Core](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/native-aot)
- [Performance Improvements in .NET (Toub)](https://devblogs.microsoft.com/dotnet/author/toub/) · [TechEmpower](https://www.techempower.com/benchmarks/)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]] · [[08 — Performance Engineering/Topics/opentelemetry|OpenTelemetry]]
- [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[06 — Async Internals/Topics/async-performance|Async Performance]] · [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]]
- [[dotnet-performance-tips-1m-users]] · [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP: Потоковый I/O и Pipelines]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую путь запроса через Kestrel/Pipelines/ThreadPool.
- [ ] Нашёл и исправил sync-over-async и буферизацию с цифрами до/после.
- [ ] Знаю встроенные метрики ASP.NET Core и что они показывают.
- [ ] Сформулировал performance-бюджеты для своего сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
