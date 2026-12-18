[[06 — Circuit Breaker|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Hedging]]

# Урок 7 — Bulkhead Isolation и Load Shedding

> [!summary] Коротко
> **Bulkhead** (переборка в трюме корабля) — изоляция ресурсов: каждая зависимость или класс нагрузки получает свой ограниченный «отсек» (лимит параллелизма, пул, очередь, инстансы). Пробоина в одном отсеке не топит корабль. **Load shedding** — сознательный быстрый отказ части запросов при перегрузке, чтобы остальные обслуживались нормально. Оба паттерна ограничивают **объём** работы, а не время.

## Цель

Уметь изолировать зависимости и tenants друг от друга и защищать сервис от перегрузки входящим трафиком.

## Термины

- **Bulkhead** — изоляция ресурсов по зависимостям/функциям/клиентам.
- **Concurrency limiter** — не больше N одновременных операций (+ очередь Q).
- **Rate limiter** — не больше N операций за интервал (fixed/sliding window, token bucket).
- **Load shedding** — отбрасывание запросов при перегрузке (429/503).
- **Backpressure** — сигнал источнику «помедленнее» (ограниченная очередь, 429 + `Retry-After`).
- **Admission control** — решение «принимать ли запрос» на входе.
- **Noisy neighbor** — один клиент/tenant съедает общий ресурс.
- **Cell-based architecture** — bulkhead на уровне инфраструктуры: независимые «ячейки» с поднабором клиентов.

## Теория

### Уровни bulkhead

```mermaid
flowchart TB
    subgraph Process[OrderApi процесс]
      direction LR
      L1[Limiter Payment<br/>≤ 20 параллельно] --> P[PaymentApi]
      L2[Limiter Catalog<br/>≤ 50] --> C[CatalogApi]
      L3[Limiter Reports<br/>≤ 5] --> R[ReportsApi]
    end
    subgraph Infra[Инфраструктура]
      direction LR
      D1[Отдельный deployment<br/>для админки/отчётов]
      D2[Отдельный пул БД / read replica<br/>для тяжёлых запросов]
      D3[Cells: tenants A–M / N–Z]
    end
```

| Уровень | Чем изолируем | Пример в .NET/облаке |
|---|---|---|
| Код | Concurrency limiter на зависимость | Polly `AddConcurrencyLimiter`, `SemaphoreSlim` |
| Соединения | Свой `HttpClient`/пул на зависимость | Именованные/typed клиенты, `MaxConnectionsPerServer` |
| Потоки работы | Отдельные очереди / consumers | Отдельная очередь для «тяжёлых» сообщений |
| Процесс | Разные deployments для разных нагрузок | Отдельный сервис для отчётов, админки |
| Данные | Read replica, отдельная БД | Тяжёлые отчёты не на primary |
| Клиенты | Rate limit на tenant, cells | ASP.NET Core rate limiting partitioned по tenant |

### Load shedding: лучше отказать быстро

Перегруженный сервис, принимающий всё, отвечает медленно **всем** (и всем по таймауту — то есть никому). Сервис, который отклоняет 20% лишних за 1 мс, нормально обслуживает 80%.

Приоритеты при сбросе: сначала фоновое и «приятное» (рекомендации, аналитика), в последнюю очередь — критичное (оплата, логин). Это пересекается с [[09 — Graceful Degradation и Fallback|graceful degradation]].

### Как выбрать лимиты

По Little's Law: `concurrency = rps × latency`. Нормальный режим 100 rps × 100 мс = 10 одновременных → лимит 20–30 даёт запас, но не даст зависшей зависимости занять 20 000 слотов. Очередь — маленькая или нулевая: длинная очередь = скрытая латентность.

## Практика (C#)

### Исходящий bulkhead (Polly)

```csharp
// dotnet add package Polly.RateLimiting
var paymentPipeline = new ResiliencePipelineBuilder()
    .AddConcurrencyLimiter(permitLimit: 20, queueLimit: 10)   // ≤ 20 параллельно, ≤ 10 ждут
    .AddTimeout(TimeSpan.FromMilliseconds(700))
    .Build();
// сверх лимита → RateLimiterRejectedException (быстрый отказ)
```

Для rate limit по времени — `AddRateLimiter(new SlidingWindowRateLimiter(...))` из `System.Threading.RateLimiting`.

### Входящий load shedding (ASP.NET Core, .NET 7+)

```csharp
using System.Threading.RateLimiting;

builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    o.OnRejected = (ctx, _) =>
    {
        ctx.HttpContext.Response.Headers.RetryAfter = "2";
        return ValueTask.CompletedTask;
    };

    // глобальный предохранитель процесса
    o.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(_ =>
        RateLimitPartition.GetConcurrencyLimiter("global",
            _ => new ConcurrencyLimiterOptions { PermitLimit = 500, QueueLimit = 0 }));

    // per-tenant — против noisy neighbor
    o.AddPolicy("per-tenant", ctx =>
        RateLimitPartition.GetTokenBucketLimiter(
            ctx.Request.Headers["X-Tenant-Id"].ToString(),
            _ => new TokenBucketRateLimiterOptions
            {
                TokenLimit = 100, TokensPerPeriod = 50,
                ReplenishmentPeriod = TimeSpan.FromSeconds(1), QueueLimit = 0
            }));
});

app.UseRateLimiter();
app.MapPost("/orders", CreateOrder).RequireRateLimiting("per-tenant");
app.MapGet("/reports/heavy", HeavyReport)
   .RequireRateLimiting("per-tenant");                 // + отдельный concurrency limit для тяжёлого
```

### Bulkhead в асинхронной обработке

```csharp
// ограниченный канал = backpressure вместо бесконечной очереди в памяти
var channel = Channel.CreateBounded<OrderMsg>(new BoundedChannelOptions(1_000)
{
    FullMode = BoundedChannelFullMode.Wait      // продюсер ждёт, память не растёт
});
```

## Грабли

> [!warning] Длинная очередь перед лимитом
> `queueLimit: 10_000` превращает bulkhead обратно в «ждём всё», только с лишним слоем. Очередь должна быть короче, чем то, что успеешь обработать в рамках timeout budget.

> [!warning] Один `HttpClient`-пул на всё
> Один клиент на все вызовы — общий набор лимитов, таймаутов и resilience-стратегий. Делай отдельный именованный/typed клиент на каждую зависимость: свой limiter, свой breaker, свои таймауты, а при необходимости — свой `MaxConnectionsPerServer`.

> [!warning] Rate limit по IP за прокси
> За LB все запросы с одного IP — лимит ударит по всем. Партиционируй по аутентифицированному клиенту/tenant, учитывай `X-Forwarded-For` осторожно.

> [!warning] Лимиты на под ≠ лимит на систему
> Limiter в процессе ограничивает **один** под; при автоскейлинге 2 → 20 подов нагрузка на зависимость вырастет в 10 раз. Глобальные лимиты — на gateway / API Management / mesh.

## 💡 Архитектор-угол

Bulkhead — это решение о **blast radius**. На ревью архитектуры спрашивай: «если tenant X пришлёт 100× трафика — кто пострадает?», «если отчёты начнут тормозить — пострадает ли checkout?». Сильнейшие ответы — инфраструктурные: отдельные deployments для критичного пути, cells для крупных клиентов, read replicas для отчётов. Код-уровень (limiter) — последняя линия.

## Самопроверка

> [!question]- Чем bulkhead отличается от circuit breaker?
> Bulkhead ограничивает количество одновременно используемых ресурсов всегда, даже когда зависимость здорова. Breaker реагирует на ошибки и отключает зависимость целиком.

> [!question]- Почему быстрый отказ 20% запросов лучше, чем медленное обслуживание всех?
> При перегрузке латентность растёт для всех, и запросы начинают падать по таймауту — фактически обслуживается ~0%. Ранний отказ сохраняет нормальную латентность для остальных 80%.

> [!question]- Как оценить лимит параллелизма на зависимость?
> Little's Law: rps × латентность в норме, плюс запас 2–3×. Например, 100 rps × 100 мс = 10 → лимит 20–30.

> [!question]- Что такое noisy neighbor и как с ним бороться?
> Один клиент потребляет общий ресурс и ухудшает сервис другим. Партиционированные лимиты по tenant, отдельные очереди, cells.

## Задание

- [ ] Добавить в OrderApi два исходящих клиента (Payment и «медленный» ReportsApi) с отдельными concurrency limiter'ами. Сломать Reports (`delayMs=30000`) и убедиться, что заказы проходят.
- [ ] Включить входящий `GlobalLimiter` и прогнать k6 со 2× пиковой нагрузкой: сравнить p99 и % успешных с лимитом и без.
- [ ] Для рабочего проекта: нарисовать, какие функции делят общий ресурс (БД, пул, под), и предложить одну переборку.
