[[10 — Hedging|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Polly v8 глубоко]]

# Урок 11 — Rate Limiting

> [!summary] Коротко
> Rate limiting работает с двух сторон. **Клиентский** — чтобы не превысить чужую квоту (партнёр даёт 100 req/min) и не перегрузить зависимость: Polly `AddRateLimiter` / `AddConcurrencyLimiter` поверх `System.Threading.RateLimiting`. **Серверный** — чтобы защитить себя: `Microsoft.AspNetCore.RateLimiting` отдаёт `429` с `Retry-After`. Алгоритмы общие: fixed window, sliding window, token bucket, concurrency.

## Цель

Выбрать алгоритм под задачу, ограничить исходящие вызовы под квоту партнёра и правильно отвечать `429` на своём API.

## Термины

- **`System.Threading.RateLimiting`** — базовая библиотека (.NET 7+): `RateLimiter`, `RateLimitLease`, `PartitionedRateLimiter`.
- **Fixed window** — N запросов за окно; всплеск на границе окон.
- **Sliding window** — окно разбито на сегменты; ровнее.
- **Token bucket** — ведро на N токенов, пополняется со скоростью R; допускает короткие всплески.
- **Concurrency limiter** — не больше N **одновременных** запросов (bulkhead).
- **`QueueLimit` / `QueueProcessingOrder`** — сколько ждать в очереди и в каком порядке.
- **`RateLimiterRejectedException`** — исключение Polly при отказе (с `RetryAfter`, если лимитер его знает).
- **Partition** — отдельный лимит на ключ (пользователь, tenant, API key).

## Теория

### Алгоритмы

| Алгоритм | Хорош для | Минус |
|---|---|---|
| Concurrency | защита от медленной зависимости (bulkhead) | не ограничивает частоту |
| Fixed window | простые квоты «100/мин» | 2× всплеск на стыке окон |
| Sliding window | квоты партнёров с жёстким контролем | больше памяти/CPU |
| Token bucket | ровный поток с допустимыми всплесками | сложнее объяснить бизнесу |

```mermaid
flowchart LR
    subgraph Client[ShopApi — клиентская сторона]
      Q[запросы] --> RL{{Rate limiter<br/>token bucket 90/min}}
      RL -->|lease| HC[HttpClient → Partner]
      RL -->|rejected| FB[очередь / fallback / 503 своим клиентам]
    end
    subgraph Server[ShopApi — серверная сторона]
      IN[входящие] --> SRL{{AspNetCore RateLimiter<br/>per API key}}
      SRL -->|ok| EP[endpoint]
      SRL -->|reject| R429[429 + Retry-After]
    end
```

### Клиентская сторона

- Квота партнёра 100/мин → лимитер на **90/мин** (запас).
- **Важно:** лимитер **в процессе**. 4 инстанса ShopApi × 90/мин = 360/мин → бан. Варианты: делить квоту на число инстансов, распределённый лимитер (Redis — например, `RedisRateLimiting` ⚠️ сторонний пакет), или выделенный сервис-интегратор.
- В standard handler rate limiter — **самый внешний**, concurrency 1000, queue 0. Это не квота, а предохранитель.

### Серверная сторона

`AddRateLimiter` + `UseRateLimiter` (.NET 7+), политики на endpoint'ах, `RejectionStatusCode = 429`, `OnRejected` выставляет `Retry-After`. Партиционирование по API key / user / IP.

## Практика (C#)

Клиент: квота партнёра через свой pipeline.

```csharp
builder.Services.AddHttpClient<PartnerClient>(c => c.BaseAddress = new("https://partner.local/"))
    .AddResilienceHandler("partner-quota", pipeline =>
    {
        pipeline.AddTimeout(TimeSpan.FromSeconds(20));      // total
        pipeline.AddRetry(new HttpRetryStrategyOptions { MaxRetryAttempts = 2, UseJitter = true });
        // лимитер ВНУТРИ retry: каждый повтор тоже расходует квоту партнёра
        // ⚠️ один экземпляр лимитера на процесс: фабрика может пересобрать pipeline — держи лимитер в singleton
        pipeline.AddRateLimiter(new TokenBucketRateLimiter(new TokenBucketRateLimiterOptions
        {
            TokenLimit = 10,                              // допустимый всплеск
            TokensPerPeriod = 15,
            ReplenishmentPeriod = TimeSpan.FromSeconds(10), // 90/мин
            QueueLimit = 50,
            QueueProcessingOrder = QueueProcessingOrder.OldestFirst,
            AutoReplenishment = true,
        }));
        pipeline.AddTimeout(TimeSpan.FromSeconds(5));       // attempt
    });

// обработка отказа
catch (RateLimiterRejectedException ex)
{
    return Results.Problem(statusCode: 503,
        detail: $"Partner quota exhausted, retry after {ex.RetryAfter?.TotalSeconds ?? 5}s");
}
```

Bulkhead проще: `pipeline.AddConcurrencyLimiter(permitLimit: 20, queueLimit: 10);`

Сервер: защита своего API.

```csharp
builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    o.AddPolicy("per-api-key", ctx =>
        RateLimitPartition.GetSlidingWindowLimiter(
            partitionKey: ctx.Request.Headers["X-Api-Key"].ToString() is { Length: > 0 } k ? k : ctx.Connection.RemoteIpAddress?.ToString() ?? "anon",
            factory: _ => new SlidingWindowRateLimiterOptions
            {
                PermitLimit = 100, Window = TimeSpan.FromMinutes(1), SegmentsPerWindow = 6, QueueLimit = 0,
            }));
    o.OnRejected = (ctx, _) =>
    {
        if (ctx.Lease.TryGetMetadata(MetadataName.RetryAfter, out var ra))
            ctx.HttpContext.Response.Headers.RetryAfter = ((int)ra.TotalSeconds).ToString();
        return ValueTask.CompletedTask;
    };
});

app.UseRateLimiter();
app.MapGet("/products/{id}", GetProduct).RequireRateLimiting("per-api-key");
```

## Грабли

> [!warning] Лимит на инстанс ≠ лимит на сервис
> Горизонтальное масштабирование умножает исходящую частоту. Квоту партнёра контролирует либо распределённый лимитер, либо делёж квоты, либо один интеграционный воркер.

> [!warning] Порядок: лимитер снаружи retry
> Если лимитер внутри retry, каждый повтор тоже тратит токен — это правильно для квоты партнёра (повтор — тоже запрос!). Если снаружи — повторы обходят квоту. Для **квоты** ставь лимитер **внутри** retry (рядом с attempt); для **bulkhead своих ресурсов** — снаружи. Standard handler ставит его снаружи — это предохранитель, а не квота.

> [!warning] Серверный лимитер за reverse proxy
> `RemoteIpAddress` = IP прокси → у всех один лимит. Нужен `UseForwardedHeaders` с доверенными прокси, а лучше — партиция по API key / user.

## 💡 Lead-угол

Квоты партнёров — это **ресурс, который делят сервисы**. В архитектуре записывай: у какой интеграции какая квота, кто её «владелец» (какой сервис), как она поделена между инстансами и что происходит при исчерпании (очередь? отказ? деградация?). Без этого 429 от партнёра превращается в ночной инцидент.

## Самопроверка

> [!question]- Чем token bucket отличается от fixed window?
> Token bucket пополняется равномерно и допускает всплески до размера ведра; fixed window даёт N за окно с риском двойного всплеска на стыке окон.

> [!question]- Почему клиентский лимитер «90/мин» может не спасти от бана?
> Он локальный для процесса: N инстансов × 90/мин превышают квоту.

> [!question]- Какой лимитер в standard handler и зачем?
> Concurrency 1000, queue 0, самый внешний — предохранитель от перегрузки, а не квота.

> [!question]- Что сервер должен вернуть при превышении лимита?
> `429 Too Many Requests` с `Retry-After`.

## Задание

- [ ] Ограничить ShopApi → PartnerApi токен-бакетом 90/мин; дать нагрузку и проверить, что PartnerApi видит ≤ 90/мин.
- [ ] Включить серверный лимитер в PartnerApi с `Retry-After`; убедиться, что клиент из урока 7 его уважает.
- [ ] Запустить 2 инстанса ShopApi и показать превышение квоты; описать решение.
