[[11 — Rate Limiting|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Microsoft.Extensions.Http.Resilience глубоко]]

# Урок 12 — Polly v8 глубоко

> [!summary] Коротко
> Все предыдущие уроки мы пользовались Polly «через HTTP»: `AddResilienceHandler`, `AddStandardResilienceHandler`. Но Polly — не HTTP-библиотека. Это общий механизм устойчивости для **любого** вызова: базы данных, Blob Storage, SDK поставщика, очереди. В этом уроке разбираем, как он устроен внутри.
>
> Polly v8 (пакет `Polly.Core`, версия 8.x) строится вокруг **resilience pipeline** — неизменяемой цепочки стратегий. Её собирает `ResiliencePipelineBuilder`, а выполняется она с **`ResilienceContext`** почти без аллокаций памяти.
>
> Стратегии бывают двух видов:
> - **reactive** — реагируют на исход вызова: Retry, Circuit Breaker, Fallback, Hedging;
> - **proactive** — действуют заранее, не дожидаясь результата: Timeout, Rate Limiter.
>
> Порядок стратегий важен: **первая добавленная — самая внешняя**. Pipeline регистрируют в DI по имени (`AddResiliencePipeline`) и получают через `ResiliencePipelineProvider<TKey>`. На этом же фундаменте стоит `Microsoft.Extensions.Http.Resilience` из урока 13.

## Цель

После урока ты сможешь:

1. Объяснить модель Polly v8: pipeline, builder, стратегии, контекст, outcome.
2. Собрать pipeline для не-HTTP зависимости (SQL, Blob) и выбрать между generic и non-generic pipeline.
3. Расставить стратегии в правильном порядке и объяснить почему.
4. Понять, почему timeout Polly иногда «не срабатывает», и не допускать этой ошибки.
5. Использовать `ResilienceContext` и свойства без лишних аллокаций.
6. Регистрировать pipeline в DI с перезагрузкой опций и подключать телеметрию Polly.
7. Составить план миграции кода с Polly v7 на v8.

## Где мы в курсе и зачем этот урок

Что уже есть к этому уроку:

- **Уроки 6–11** — отдельные стратегии на примере ShopApi → PartnerApi: таймауты (total 8 с, attempt 2 с), retry с jitter и `Retry-After`, идемпотентный POST заказа, circuit breaker, hedging, лимитер квоты поставщика.
- Всё это мы подключали через `IHttpClientFactory`, то есть только для HTTP.

И вот проблема. Откроем ShopApi глазами архитектора и найдём три разных стиля устойчивости:

- клиент PartnerApi — Polly v8 через `AddResilienceHandler` (уроки 6–11);
- запросы к своей базе заказов — самописный цикл `for (int i = 0; i < 3; i++) { try { ... } catch (SqlException) { await Task.Delay(500); } }` без jitter, без таймаута и без метрик;
- загрузка картинок товаров в Blob Storage — старый Polly v7 (`Policy.Handle<>().WaitAndRetryAsync`), который тянет устаревший пакет.

Три стиля — три набора ошибок и ноль общей телеметрии. Когда в распродажу «что-то тормозит», невозможно быстро понять, какая зависимость шумит. Этот урок даёт один язык для всех зависимостей.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Модель pipeline: порядок «первая добавленная — внешняя» | Урок 13: состав standard handler и свой pipeline для HTTP |
| Именованные pipeline'ы `partner`, `sql`, `blob` в DI | Урок 14: тесты стратегий и дашборд по `pipeline.name` |
| Meter `Polly` в OpenTelemetry | Урок 14: метрики retry/breaker/timeout в Aspire Dashboard |
| Chaos-стратегии `AddChaos*` | Урок 14: внесение отказов в тестах |
| План миграции v7 → v8 | Урок 16: итоговый практикум, раздел «технический долг» |

## Термины

- **`ResiliencePipeline` / `ResiliencePipeline<T>`** — сам pipeline. Non-generic (`ResiliencePipeline`) работает с любым результатом, но видит только **исключения**. Generic (`ResiliencePipeline<HttpResponseMessage>`) видит и **результат**, например код ответа `503`, и может на него реагировать. Для HTTP почти всегда нужен generic: `503` — не исключение, а нормальный ответ.
- **`ResiliencePipelineBuilder`** — сборщик. Вызываешь `.AddRetry(...)`, `.AddTimeout(...)`, затем `.Build()` и получаешь неизменяемый pipeline.
- **Стратегия (strategy)** — один «слой» поведения: повтор, таймаут, предохранитель. Reactive-стратегии смотрят на исход, proactive — действуют до него.
- **`ResilienceContext`** — контекст одного выполнения: `CancellationToken`, `OperationKey` (имя операции для метрик), `Properties` (свои данные, типизированные через `ResiliencePropertyKey<T>`). Берётся из пула `ResilienceContextPool.Shared`, чтобы не создавать объект на каждый вызов.
- **`Outcome<T>`** — результат вызова: либо значение, либо исключение. Стратегии получают его в `ShouldHandle` и решают, реагировать ли.
- **`PredicateBuilder<T>`** — удобный способ описать `ShouldHandle`: `.Handle<HttpRequestException>().HandleResult(r => ...)`.
- **`ResiliencePipelineRegistry<TKey>` / `ResiliencePipelineProvider<TKey>`** — хранилище pipeline'ов и способ получить pipeline по ключу. В DI ты чаще всего видишь только provider.
- **Telemetry** — Polly пишет метрики в meter `Polly`, трассы в `ActivitySource` и логи через `ILoggerFactory`.
- **Chaos strategies** — `AddChaosFault`, `AddChaosLatency`, `AddChaosOutcome`, `AddChaosBehavior`: стратегии, которые **специально** вносят отказы (бывшая библиотека Simmy). Подробно — урок 14.

## Теория

### 1. Аналогия: конвейер проверок на входе в аэропорт

Представь путь пассажира в аэропорту. Он проходит слои по порядку: сначала общий контроль времени («посадка закрывается через 40 минут»), потом проверку документов, потом досмотр. Каждый слой может пропустить человека дальше, вернуть его на повтор («снимите ремень и пройдите ещё раз») или развернуть.

Pipeline Polly устроен так же:

- вызов проходит стратегии **снаружи внутрь**, как пассажир слои контроля;
- самая внутренняя — сама операция (HTTP-запрос, SQL-запрос);
- результат возвращается **изнутри наружу**, и каждая стратегия на обратном пути решает: принять, повторить, подменить.

Главное следствие аналогии: **важен порядок слоёв**. Если общий контроль времени стоит внутри досмотра, он отсчитывает время только одного прохода через рамку, а не всего пути до самолёта. В Polly это ровно разница между total timeout и attempt timeout.

### 2. Стратегии и их виды

Прежде чем смотреть таблицу, разберём, почему стратегии делят на два вида.

**Reactive-стратегии** ждут, чем закончится вызов, и реагируют. Retry видит ошибку и повторяет. Circuit breaker считает ошибки и размыкается. Fallback видит отказ и подставляет запасной результат. Hedging видит, что ответа долго нет, и запускает параллельную попытку.

**Proactive-стратегии** действуют, не дожидаясь результата. Timeout отменяет вызов по часам. Rate limiter вообще не пускает вызов, если нет разрешения.

Отсюда и ограничение: Fallback и Hedging должны **вернуть результат** (подставить ответ или выбрать лучший из нескольких), поэтому им нужен generic builder, где тип результата известен.

| Стратегия | Тип | Builder | Исключение / эффект |
|---|---|---|---|
| `AddRetry` | reactive | оба | повторяет |
| `AddCircuitBreaker` | reactive | оба | `BrokenCircuitException` |
| `AddFallback` | reactive | **только generic** | подставляет результат |
| `AddHedging` | reactive | **только generic** | параллельные попытки |
| `AddTimeout` | proactive | оба | `TimeoutRejectedException` |
| `AddRateLimiter` / `AddConcurrencyLimiter` | proactive | оба | `RateLimiterRejectedException` |

Колонка «Builder» отвечает на вопрос, можно ли добавить стратегию в non-generic pipeline. Колонка «Исключение / эффект» — что ты увидишь снаружи, когда стратегия сработала: эти исключения потом ловят внешние стратегии или твой код.

**Значения по умолчанию** (pollydocs.org), которые важно знать, чтобы не удивляться:

- Retry — 3 попытки, пауза 2 с, **Constant** (одинаковая), **без jitter**;
- Circuit breaker — `FailureRatio` 0.1, `MinimumThroughput` 100, `SamplingDuration` 30 с, `BreakDuration` 5 с;
- Timeout — **30 с**;
- `ShouldHandle` по умолчанию — **любое исключение, кроме `OperationCanceledException`**.

Последний пункт — источник самой частой ошибки (см. Грабли): по умолчанию retry повторит и `ArgumentNullException`, и `JsonException`, которые повтор никогда не исправит.

### 3. Порядок: первая добавленная — самая внешняя

```mermaid
flowchart LR
    Call[вызов] --> FB[Fallback] --> TT[Total Timeout] --> RT[Retry] --> CB[Circuit Breaker] --> AT[Attempt Timeout] --> Op[операция]
```

Рекомендованный порядок «снаружи внутрь»: Fallback → Total timeout → Retry/Hedging → Circuit breaker → Attempt timeout → (Rate limiter по задаче, урок 11) → Chaos (самая внутренняя).

Почему именно так — разберём каждое место на ShopApi → PartnerApi:

- **Fallback снаружи всех.** Он последний рубеж: если всё остальное не помогло (кончились повторы, разомкнут breaker, истёк общий таймаут), подставляем цену из кэша. Окажись fallback внутри retry — он «спас» бы первую же неудачную попытку, и retry никогда бы не повторял.
- **Total timeout снаружи retry.** Он ограничивает весь путь со всеми повторами: 8 секунд на всё (урок 6). Будь он внутри retry, получился бы ещё один attempt timeout.
- **Retry снаружи breaker.** Когда breaker разомкнут, он мгновенно бросает `BrokenCircuitException`, и retry может решить не повторять (или повторить позже). Подробно — урок 9 и [[Distributed Systems Resilience — курс/10 — Polly v8 — Resilience Pipeline|урок 10 курса Resilience]].
- **Breaker снаружи attempt timeout.** Тогда таймаут каждой попытки (2 с) — это сигнал «зависимость больна», и breaker его считает.
- **Rate limiter для квоты внутри retry** — каждая попытка тратит токен (урок 11).
- **Chaos самая внутренняя** — отказ вносится «как будто его сделала зависимость», и все внешние стратегии на него реагируют по-настоящему.

### 4. Как работает отмена — почему timeout иногда «не срабатывает»

Важное свойство .NET: **нельзя насильно остановить чужой код**. Timeout-стратегия Polly не умеет прервать метод на середине. Она умеет одно — **отменить токен** (`CancellationToken`) в контексте. Остановится ли вызов, решает сам вызов: передал ли он токен дальше, в `SendAsync`, в `ExecuteReaderAsync`.

Пример ошибки:

```csharp
// ❌ timeout Polly не сработает: внутрь передан внешний токен, а не токен из pipeline
await pipeline.ExecuteAsync(async _ => await http.GetAsync(url, outerCt));
```

Polly отменил свой токен через 2 секунды, но `GetAsync` слушает `outerCt` и ждёт дальше. Правило: в `ExecuteAsync(static async (ct) => ..., token)` всегда используй **переданный** `ct`, а не внешний. Внешний токен передаётся вторым аргументом `ExecuteAsync`, и Polly сам свяжет его со своим.

### 5. Контекст и свойства

Иногда стратегиям нужны данные о вызове: имя операции для метрик, tenant для логов, флаг «это фоновый запрос». Для этого есть `ResilienceContext`.

```csharp
private static readonly ResiliencePropertyKey<string> TenantKey = new("tenant");

var ctx = ResilienceContextPool.Shared.Get("GetItem", ct);  // OperationKey = "GetItem"
ctx.Properties.Set(TenantKey, "acme");
try
{
    var result = await pipeline.ExecuteAsync(
        static async (c, state) => await state.Client.GetAsync($"items/{state.Id}", c.CancellationToken),
        ctx, (Client: http, Id: 42));
}
finally { ResilienceContextPool.Shared.Return(ctx); }
```

**Что здесь происходит и зачем так сложно:**

- **`ResilienceContextPool.Shared.Get`** берёт контекст из пула вместо `new`. В горячем пути (тысячи вызовов в секунду) это экономит аллокации и работу сборщика мусора.
- **`OperationKey = "GetItem"`** появится в метриках тегом `operation.key`: можно увидеть, какая операция ретраится.
- **`ResiliencePropertyKey<string>`** — типизированный ключ свойства: компилятор не даст положить туда `int`.
- **`static`-лямбда + `state`.** Обычная лямбда, которая использует внешние переменные (`http`, `id`), создаёт объект-замыкание на каждый вызов. `static` запрещает захват, а данные передаются явно через `state`: без замыкания и аллокаций.
- **`c.CancellationToken`** — тот самый токен из раздела 4, который отменит timeout.
- **`finally { Return(ctx) }`** — контекст обязательно вернуть в пул. После возврата его нельзя использовать: он достанется другому вызову.

Для большинства кода достаточно простого `pipeline.ExecuteAsync(async ct => ..., cancellationToken)`. Пул и `static`-лямбды нужны в горячих путях, где каждая аллокация на счету.

### 6. DI, registry и перезагрузка опций

Pipeline — объект с состоянием: у circuit breaker есть счётчики ошибок, у лимитера — токены. Поэтому pipeline создают **один раз** и переиспользуют. В DI это делается через `AddResiliencePipeline` (пакет `Polly.Extensions`):

```csharp
builder.Services.AddResiliencePipeline<string, HttpResponseMessage>("partner", (pb, ctx) =>
{
    pb.AddRetry(new RetryStrategyOptions<HttpResponseMessage>
      {
          ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
              .Handle<HttpRequestException>()
              .Handle<TimeoutRejectedException>()           // attempt timeout — тоже повод повторить
              .HandleResult(r => r.StatusCode is HttpStatusCode.RequestTimeout     // 408
                                             or HttpStatusCode.TooManyRequests      // 429
                                             or HttpStatusCode.BadGateway           // 502
                                             or HttpStatusCode.ServiceUnavailable   // 503
                                             or HttpStatusCode.GatewayTimeout),     // 504
          BackoffType = DelayBackoffType.Exponential, UseJitter = true,
          MaxRetryAttempts = 3, Delay = TimeSpan.FromMilliseconds(200),
      })
      .AddTimeout(TimeSpan.FromSeconds(2));
});

// использование
public sealed class Sync(ResiliencePipelineProvider<string> provider)
{
    private readonly ResiliencePipeline<HttpResponseMessage> _p = provider.GetPipeline<HttpResponseMessage>("partner");
}
```

**Что заметить:**

- **Явный список кодов** вместо исходного `(int)r.StatusCode >= 500`. `500 Internal Server Error` часто означает баг на стороне поставщика, и повтор его не исправит, а `501`, `505` повторять бессмысленно. Тот же список использует [[Distributed Systems Resilience — курс/03 — Retry и Retry Storm|урок 3 курса Resilience]].
- **`TimeoutRejectedException` в `ShouldHandle`.** Attempt timeout стоит внутри retry и бросает именно это исключение. Если его не обработать, первая же медленная попытка завершит весь вызов без повторов.
- **Цифры совпадают с каноническим клиентом курса:** 3 попытки, 200 мс с экспонентой и jitter, attempt 2 с.

**Перезагрузка опций без рестарта (dynamic reload).** Опции можно брать из `appsettings` и обновлять на лету: изменил файл — pipeline пересобрался. Исходный урок показывал это одной строкой с пометкой ⚠️; вот полный рабочий вариант:

```csharp
builder.Services.Configure<RetryStrategyOptions<HttpResponseMessage>>(
    "partner-retry", builder.Configuration.GetSection("Resilience:Partner:Retry"));

builder.Services.AddResiliencePipeline<string, HttpResponseMessage>("partner", (pb, context) =>
{
    context.EnableReloads<RetryStrategyOptions<HttpResponseMessage>>("partner-retry"); // ⚠️ сверь сигнатуру с версией
    var retry = context.GetOptions<RetryStrategyOptions<HttpResponseMessage>>("partner-retry");
    retry.ShouldHandle = PartnerTransient.ShouldHandle;   // предикат из конфигурации не читается — задаём кодом
    pb.AddRetry(retry).AddTimeout(TimeSpan.FromSeconds(2));
});
```

**Что заметить:** при перезагрузке pipeline собирается заново, и состояние стратегий (счётчики breaker, токены лимитера, созданного внутри лямбды) начинается с нуля. Поэтому лимитер квоты держат singleton'ом (урок 11).

### 7. Телеметрия

Без метрик устойчивость невидима: retry, который тихо спасает 30% запросов, выглядит как «всё хорошо». Polly пишет:

- **Meter `Polly`:** `resilience.polly.strategy.events` (события стратегий: retry, opened, timeout…), `resilience.polly.strategy.attempt.duration`, `resilience.polly.pipeline.duration` ⚠️ имена сверить с версией.
- **Теги:** `pipeline.name`, `pipeline.instance`, `strategy.name`, `event.name`, `operation.key`.
- **Логи:** категория `Polly`; события retry и timeout — уровень Warning.
- **Подключение в OpenTelemetry:** `.WithMetrics(m => m.AddMeter("Polly"))`.

С тегом `pipeline.name` один график показывает, какая зависимость шумит: `partner`, `sql` или `blob`. Для ShopApi из начала урока это ответ на «что-то тормозит в распродажу».

### 8. Миграция с v7

В старом коде ShopApi (загрузка в Blob) — Polly v7. Как это соотносится с v8:

| v7 | v8 |
|---|---|
| `Policy.Handle<>().WaitAndRetryAsync(...)` | `new ResiliencePipelineBuilder().AddRetry(...)` |
| `Policy.WrapAsync(a, b)` | порядок вызовов `Add*` |
| `Context` (словарь) | `ResilienceContext` + `ResiliencePropertyKey<T>` |
| `PolicyRegistry` | `ResiliencePipelineRegistry<TKey>` |
| `Microsoft.Extensions.Http.Polly` (`AddPolicyHandler`, `AddTransientHttpErrorPolicy`) | `Microsoft.Extensions.Http.Resilience` (`AddResilienceHandler`) |
| `Polly.Contrib.WaitAndRetry` | встроенный `UseJitter` |
| Simmy | `AddChaos*` в Polly.Core |

Как читать таблицу: левая колонка — то, что ищешь в старом коде поиском по solution, правая — чем это заменить. Самая коварная строка — `Policy.WrapAsync(a, b)`: в v7 порядок задавали аргументы `WrapAsync`, в v8 — порядок `Add*`. При механической миграции легко перевернуть порядок и, например, поставить общий таймаут внутрь retry.

`Microsoft.Extensions.Http.Polly` (v7-интеграция) считается устаревшим путём — новые проекты на M.E.Http.Resilience.

## Практика (C#)

### Шаг 1. Pipeline для SQL вместо самописного цикла

```csharp
builder.Services.AddResiliencePipeline("sql", pb => pb
    .AddRetry(new RetryStrategyOptions
    {
        ShouldHandle = new PredicateBuilder().Handle<SqlException>(e => e.Number is 1205 or -2 or 40613 or 40501),
        MaxRetryAttempts = 3, BackoffType = DelayBackoffType.Exponential, UseJitter = true,
        Delay = TimeSpan.FromMilliseconds(100),
    })
    .AddTimeout(TimeSpan.FromSeconds(5)));
```

Использование в репозитории заказов (Dapper):

```csharp
public sealed class OrdersReadRepository(ResiliencePipelineProvider<string> provider, SqlConnectionFactory db)
{
    private readonly ResiliencePipeline _sql = provider.GetPipeline("sql");

    public ValueTask<OrderDto?> GetAsync(Guid id, CancellationToken ct) =>
        _sql.ExecuteAsync(async token =>
        {
            await using var conn = await db.OpenAsync(token);
            return await conn.QuerySingleOrDefaultAsync<OrderDto>(
                new CommandDefinition("select * from orders where id = @id", new { id }, cancellationToken: token));
        }, ct);
}
```

**Что заметить:**

- **Non-generic pipeline.** SQL-ошибки приходят исключениями (`SqlException`, `Microsoft.Data.SqlClient`), результат смотреть не нужно.
- **Коды ошибок:** `1205` — жертва deadlock, `-2` — таймаут клиента, `40613` и `40501` — временная недоступность или перегрузка Azure SQL. Ошибки вроде нарушения уникального ключа (`2627`) повторять нельзя — их в списке нет.
- **Токен.** В `CommandDefinition` передаётся `token` из делегата, а не внешний `ct` (раздел 4 теории). Иначе таймаут 5 секунд не прервёт запрос.
- **Повторять безопасно только чтение** или идемпотентную запись. Для `INSERT` заказа повтор после таймаута может создать дубль — та же проблема, что с HTTP POST в уроке 8.

### Шаг 2. Fallback на HTTP

```csharp
pb.AddFallback(new FallbackStrategyOptions<HttpResponseMessage>
{
    ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
        .Handle<BrokenCircuitException>()
        .Handle<TimeoutRejectedException>()
        .Handle<HttpRequestException>()
        .HandleResult(r => (int)r.StatusCode >= 500),
    FallbackAction = static args =>
    {
        var response = new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = JsonContent.Create(Array.Empty<ItemDto>()),
        };
        response.Headers.Add("X-Fallback", "true");   // вызывающий код и метрики видят, что это подмена
        return Outcome.FromResultAsValueTask(response);
    },
    OnFallback = static args =>
    {
        ShopMetrics.PartnerFallbacks.Add(1);           // подмена должна быть видна на дашборде
        return default;
    },
});
```

**Что заметить:**

- **Fallback добавляется первым** — он самый внешний (раздел 3 теории).
- **`ShouldHandle` расширен.** В исходной версии fallback ловил только `BrokenCircuitException` и `TimeoutRejectedException`. Но когда retry исчерпал попытки на `503`, наружу выходит не исключение, а **ответ** `503`, и исходный fallback его пропускал. Теперь обработаны и исключения сети, и 5xx-ответы.
- **Подмена помечена.** Пустой список с кодом `200` — это «тихий обман»: вызывающий код думает, что товаров у поставщика просто нет. Заголовок `X-Fallback` и метрика позволяют отличить подмену от настоящего ответа. В Shop разумнее подставлять не пустой список, а цены из 30-секундного кэша.

### Шаг 3. Чтение метрик в Aspire Dashboard

```csharp
builder.Services.AddOpenTelemetry()
    .WithMetrics(m => m.AddMeter("Polly").AddMeter("Shop.ShopApi"))
    .WithTracing(t => t.AddSource("Polly"));   // ⚠️ имя ActivitySource сверь с версией
```

**Что заметить:** после этого в Aspire Dashboard появятся метрики `resilience.polly.*` с тегом `pipeline.name`. Включи `?fail=0.3` у PartnerApi — график событий `partner` вырастет, а `sql` останется ровным. Именно так и отвечают на вопрос «что шумит».

## Грабли

> [!warning] Retry по умолчанию ретраит всё
> **Симптом:** при баге в сериализации запросы выполняются в 4 раза дольше и падают всё равно. **Почему:** `ShouldHandle` по умолчанию — любое исключение, кроме отмены: `ArgumentNullException`, `JsonException`, `BrokenCircuitException` тоже. **Что делать:** всегда задавай предикат явно — список временных исключений и кодов ответа.

> [!warning] Захват внешнего токена
> **Симптом:** timeout 2 с настроен, а вызов висит 30 секунд. **Почему:** `pipeline.ExecuteAsync(async _ => await http.GetAsync(url, outerCt))` — делегат слушает внешний токен, а Polly отменяет свой. **Что делать:** используй токен из делегата, внешний передавай вторым аргументом `ExecuteAsync`.

> [!warning] Новый pipeline на каждый вызов
> **Симптом:** circuit breaker никогда не размыкается, лимитер не ограничивает. **Почему:** `new ResiliencePipelineBuilder()...Build()` в методе — потерянное состояние breaker'а и лимитера при каждом вызове. **Что делать:** pipeline — singleton через registry/DI.

> [!warning] Attempt timeout без обработки в retry
> **Симптом:** при медленном поставщике retry не повторяет, первая медленная попытка сразу даёт ошибку. **Почему:** attempt timeout бросает `TimeoutRejectedException`, а в `ShouldHandle` retry его нет. **Что делать:** добавь `.Handle<TimeoutRejectedException>()` в предикат retry.

> [!warning] Перевёрнутый порядок при миграции с v7
> **Симптом:** после миграции общий таймаут перестал ограничивать вызов с повторами. **Почему:** в v7 порядок задавали аргументы `Policy.WrapAsync(outer, inner)`, в v8 — порядок `Add*`; при механическом переносе его легко перевернуть. **Что делать:** после миграции нарисуй pipeline «снаружи внутрь» и сверь с рекомендованным порядком; добавь тест на общий таймаут (урок 14).

> [!warning] Fallback маскирует аварию
> **Симптом:** поставщик лежит час, а дашборд зелёный. **Почему:** fallback подменяет отказ успешным `200`, и метрики ошибок молчат. **Что делать:** помечай подмену (заголовок, свойство, метрика `fallbacks`) и заводи на неё алерт.

## 💡 Архитектор-угол

Polly — **общий язык устойчивости** для всех зависимостей сервиса, не только HTTP. Заведи один `ResiliencePipelineRegistry` с именами `sql`, `blob`, `partner`, единую телеметрию по meter `Polly` и дашборд «события стратегий по `pipeline.name`». Это сразу показывает, какая зависимость шумит.

Для архитектора это ещё и вопрос стандартов команды. Если устойчивость в каждом месте пишут по-своему (самописный цикл здесь, Polly v7 там), ревью превращается в поиск ошибок в десяти вариантах одного и того же. Один реестр pipeline'ов с понятными именами — это и код, и документация: открыл регистрацию в DI и увидел, как сервис ведёт себя при отказе каждой зависимости. Миграция с v7 и с `Microsoft.Extensions.Http.Polly` — нормальная строка в плане технического долга: она убирает устаревший пакет и выравнивает телеметрию.

## Самопроверка

> [!question]- Какие стратегии доступны только в generic builder и почему?
> Fallback и Hedging. Обе должны вернуть результат: fallback подставляет запасной, hedging выбирает лучший из нескольких. Для этого нужен известный тип результата.

> [!question]- Какая стратегия самая внешняя: первая или последняя добавленная?
> Первая. Вызов проходит стратегии в порядке добавления снаружи внутрь, результат возвращается изнутри наружу.

> [!question]- Почему timeout Polly может «не сработать»?
> Делегат не использует `CancellationToken` из контекста. Polly не прерывает код, а только отменяет свой токен; если операция слушает внешний токен, она продолжит ждать.

> [!question]- Что заменяет `Microsoft.Extensions.Http.Polly` в v8?
> `Microsoft.Extensions.Http.Resilience` (`AddResilienceHandler`, `AddStandardResilienceHandler`).

> [!question]- Когда нужен generic pipeline, а когда хватит non-generic?
> Generic — когда надо реагировать на результат, а не только на исключения: для HTTP это коды `429`, `503`, а также fallback и hedging. Non-generic — когда сбои приходят только исключениями, как у SQL (`SqlException`).

> [!question]- Почему fallback ставят самым внешним?
> Он последний рубеж: срабатывает, когда не помогли повторы, breaker и общий таймаут. Окажись он внутри retry, он подменил бы результат первой неудачной попытки, и retry никогда бы не повторял.

> [!question]- Зачем `ResilienceContextPool` и `static`-лямбды?
> Чтобы не создавать объекты на каждый вызов: контекст берётся из пула, а `static`-лямбда не создаёт замыкание, данные передаются через `state`. Это важно в горячих путях с тысячами вызовов в секунду.

> [!question]- Что теряется при перезагрузке опций pipeline и как с этим жить?
> Pipeline собирается заново, и состояние стратегий начинается с нуля: счётчики breaker, токены лимитера, созданного внутри лямбды. Поэтому объекты с важным состоянием (лимитер квоты) держат singleton'ом в DI и только подключают в pipeline.

## Задание

- [ ] **1.** Собрать в DI три pipeline'а: `partner` (HTTP), `sql`, `blob`; вывести их метрики в Aspire Dashboard.

> [!info] Как делать задание 1
> **Зачем.** Увидеть, что один механизм покрывает все зависимости, и получить дашборд, который отвечает на вопрос «что шумит».
>
> **Как это выглядит на реальных проектах.** В `Program.cs` (или в методе расширения `AddShopResilience()`) лежит одна регистрация всех pipeline'ов с понятными именами. Имена совпадают с тегом `pipeline.name` на дашборде.
>
> **Как делать.**
> 1. Зарегистрируй `partner` (generic, шаг из раздела 6 теории), `sql` (шаг 1 Практики) и `blob` (non-generic: retry на `RequestFailedException` со статусами 408/429/500/503 и таймаут).
> 2. Переведи на них клиент PartnerApi, репозиторий заказов и загрузку картинок.
> 3. Подключи meter `Polly` в OpenTelemetry (шаг 3 Практики).
> 4. Дай нагрузку с `?fail=0.3` у PartnerApi и останови локальную базу на 10 секунд.
> 5. Найди в Aspire Dashboard события по каждому `pipeline.name`.
>
> **Начало для `blob`:**
>
> ```csharp
> builder.Services.AddResiliencePipeline("blob", pb => pb
>     .AddRetry(new RetryStrategyOptions
>     {
>         ShouldHandle = new PredicateBuilder().Handle<RequestFailedException>(e => e.Status is 408 or 429 or 500 or 503),
>         // MaxRetryAttempts, BackoffType, UseJitter, Delay — заполни сам
>     })
>     .AddTimeout(/* сколько разумно для загрузки картинки? */));
> ```
>
> **Готово, когда:** все три зависимости вызываются через именованные pipeline'ы; самописных циклов retry в коде не осталось; на дашборде видны события отдельно для `partner`, `sql` и `blob`.
>
> **Время:** 60–75 мин.

- [ ] **2.** Написать вызов через `ResilienceContextPool` + `static`-лямбду и сравнить аллокации в BenchmarkDotNet с обычной лямбдой.

> [!info] Как делать задание 2
> **Зачем.** Проверить цифрами, а не на веру, что пул контекстов и `static`-лямбды экономят память, и понять, где это стоит усилий.
>
> **Как это выглядит на реальных проектах.** Оптимизации аллокаций делают только в горячих путях, и только с бенчмарком «до/после» в PR. Для редких вызовов читаемость важнее.
>
> **Как делать.**
> 1. Создай проект BenchmarkDotNet с `[MemoryDiagnoser]`.
> 2. Pipeline: retry + timeout, операция — `ValueTask.FromResult(42)` (без сети, чтобы мерить только Polly).
> 3. Вариант A: `pipeline.ExecuteAsync(async ct => await Work(id, ct), ct)` с захватом переменной `id`.
> 4. Вариант B: контекст из пула + `static`-лямбда + `state`.
> 5. Сравни колонку `Allocated`.
>
> **Готово, когда:** есть таблица BenchmarkDotNet с обоими вариантами; ты можешь объяснить, откуда разница в аллокациях (замыкание, контекст); в `lab/12-polly-alloc.md` записан вывод, где в ShopApi эта оптимизация оправдана, а где нет.
>
> **Время:** 45 мин.

- [ ] **3.** Найти в рабочем проекте Polly v7 (`AddPolicyHandler`) и набросать план миграции.

> [!info] Как делать задание 3
> **Зачем.** Миграция с v7 — реальная задача почти в любом .NET-проекте старше пары лет, и у неё есть подводные камни (порядок, контекст, предикаты).
>
> **Как это выглядит на реальных проектах.** План миграции — короткий документ или тикет-эпик: где используется v7, на что заменить, в каком порядке, какие тесты подтверждают поведение. Мигрируют по одной зависимости, а не всё сразу.
>
> **Как делать.**
> 1. Поиск по solution: `Policy.`, `AddPolicyHandler`, `AddTransientHttpErrorPolicy`, `PolicyRegistry`, `Polly.Contrib`.
> 2. Для каждого места выпиши текущее поведение: что ретраится, сколько раз, в каком порядке обёрнуто.
> 3. Сопоставь с таблицей миграции из раздела 8 теории.
> 4. Для каждого места запиши, каким тестом подтвердишь, что поведение не изменилось (урок 14).
>
> **Шаблон** `lab/12-polly-migration.md` (без названий клиентов и проектов, если репозиторий публичный):
>
> ```markdown
> | Место (файл) | v7 сейчас | Порядок (снаружи → внутрь) | v8 замена | Тест поведения | Риск |
> |---|---|---|---|---|---|
> | PartnerClient | AddTransientHttpErrorPolicy(WaitAndRetry 3) | retry → timeout | AddResilienceHandler: retry → attempt timeout | ... | порядок WrapAsync |
> ```
>
> **Готово, когда:** найдены все места v7; для каждого записан порядок стратегий и замена; отмечены места, где при миграции легко перевернуть порядок.
>
> **Время:** 45–60 мин.

- [ ] **4.** Проверить на ShopApi два «тихих» бага Polly: внешний токен и attempt timeout без обработки.

> [!info] Как делать задание 4
> **Зачем.** Эти две ошибки не видны на ревью и не ломают тесты на «счастливом пути». Лучше один раз увидеть их последствия в лаборатории.
>
> **Как это выглядит на реальных проектах.** Такие вещи закрывают тестами поведения pipeline (урок 14) и пунктом чек-листа ревью: «токен из делегата», «`TimeoutRejectedException` в `ShouldHandle` retry».
>
> **Как делать.**
> 1. Вызови PartnerApi с `?delayMs=5000` через pipeline с attempt timeout 2 с, но передай в `GetAsync` внешний токен. Замерь время — вызов будет ждать 5 секунд.
> 2. Исправь на токен из делегата — вызов оборвётся через 2 секунды.
> 3. Убери `.Handle<TimeoutRejectedException>()` из `ShouldHandle` retry и снова вызови с `?delayMs=5000`. Посмотри в логах: повторов нет.
> 4. Верни обработку — увидишь 3 повтора (4 попытки по 2 с плюс паузы, около 8–9 секунд). Добавь снаружи total timeout 8 с из урока 6 — отказ будет ровно через 8 секунд.
>
> **Готово, когда:** в `lab/12-polly-bugs.md` записаны замеры «до/после» для обоих багов и вывод одной фразой для чек-листа ревью.
>
> **Время:** 30 мин.
