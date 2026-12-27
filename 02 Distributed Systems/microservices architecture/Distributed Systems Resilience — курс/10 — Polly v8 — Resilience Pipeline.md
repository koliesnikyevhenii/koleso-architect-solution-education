[[09 — Graceful Degradation и Fallback|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Microsoft.Extensions.Resilience]]

# Урок 10 — Polly v8: Resilience Pipeline

> [!summary] Коротко
> В уроках 2–9 мы добавляли защиты по одной: timeout, retry, breaker, лимитер, hedging, fallback. Каждая работает. Но вызов PaymentApi должен пройти через **все сразу** — и тут оказывается, что **порядок** защит важен не меньше, чем они сами. Одни и те же шесть стратегий в разном порядке дают разное поведение: таймаут начинает ограничивать всю операцию вместо одной попытки, breaker узнаёт об аварии втрое медленнее, fallback перестаёт ловить открытый breaker.
>
> В Polly v8 стратегии собираются в **`ResiliencePipeline`**: добавляешь их в builder по очереди, и **первая добавленная — самая внешняя**, она «оборачивает» все следующие. Pipeline создаётся один раз и переиспользуется: в нём живёт состояние breaker'а и лимитера.
>
> Этот урок — о том, как собрать pipeline правильно, как передавать в него данные, как не платить лишнего на горячем пути, как тестировать его без реального ожидания и как перейти со старого Polly v7.

## Цель

После урока ты сможешь:

1. Объяснить, почему порядок стратегий меняет поведение, и разобрать это на примере «breaker снаружи retry».
2. Собрать pipeline из стратегий уроков 2–9 в рекомендуемом порядке и обосновать место каждой.
3. Выбрать между generic и non-generic pipeline и понять, почему для HTTP нужен generic.
4. Выполнять pipeline четырьмя способами: просто, без аллокаций, с контекстом, без исключений.
5. Проверить состав и поведение pipeline unit-тестами с `Polly.Testing` и `FakeTimeProvider`.
6. Перевести код с Polly v7 (`Policy`, `PolicyWrap`) на v8.

## Где мы в курсе и зачем этот урок

К этому уроку у вызова OrderApi → PaymentApi набралось шесть защит, добавленных в разных уроках:

| Защита | Урок | От чего защищает в Shop |
|---|---|---|
| Timeout на попытку и общий | 2 | Провайдер висит 30 с, а SLO оформления заказа 3 с, на оплату — 2,5 с |
| Retry с backoff и jitter | 3–4 | Короткий сетевой сбой или 503 не должен срывать заказ |
| Idempotency key | 5 | Повтор не должен списать деньги дважды |
| Circuit breaker | 6 | PaymentApi лежит — не стучаться в него тысячу раз в секунду |
| Concurrency limiter (bulkhead) | 7 | Медленный PaymentApi не должен съесть все ресурсы OrderApi |
| Fallback (отложенная оплата) | 9 | Вместо ошибки — «заказ принят, подтверждение придёт на почту» |

В уроках каждая защита показывалась отдельно, маленьким pipeline. Теперь их нужно **соединить в одну цепочку**. Представим, как это обычно происходит. Разработчик берёт куски кода из разных уроков, складывает их в builder «в каком-то порядке», тесты зелёные, и всё уезжает в прод. В Чёрную пятницу PaymentApi начинает сбоить, и разбор инцидента показывает странное:

- breaker открылся через 30 секунд вместо 10;
- одна зависшая попытка съела весь бюджет заказа, retry так и не случился;
- при открытом breaker'е покупатели видели ошибку вместо обещанного «заказ принят».

Ни одна защита не сломана — они просто стоят **не в том порядке**. Этот урок объясняет, какой порядок правильный и почему.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| `PaymentPipeline` с правильным порядком | Тот же порядок внутри `AddStandardResilienceHandler()` — урок 11 |
| Понимание generic pipeline и `HandleResult` | Настройка HTTP-handler'ов — урок 11 |
| Тесты с `FakeTimeProvider` и `Polly.Testing` | Chaos-стратегии в том же pipeline — урок 12 |
| `OperationKey` в `ResilienceContext` | Метрики и трейсы Polly по операциям — урок 13 |
| Финальный pipeline для OrderApi | Итоговый проект и повтор Чёрной пятницы — урок 14 |

## Термины

- **`ResiliencePipeline` / `ResiliencePipeline<T>`** — цепочка стратегий, через которую выполняется вызов. Non-generic вариант работает с любым кодом, но видит только исключения. Generic `ResiliencePipeline<HttpResponseMessage>` видит ещё и **результат**: например, ответ 503, на который `HttpClient` не бросает исключение.
- **Strategy (стратегия)** — одна защита в pipeline: retry, circuit breaker, timeout, hedging, fallback, rate limiter, chaos.
- **Reactive strategies (реактивные)** — реагируют на исход вызова: смотрят на результат или исключение через `ShouldHandle` и решают, что делать. Retry (повторить?), breaker (засчитать как сбой?), hedging (запустить запасной?), fallback (подменить?).
- **Proactive strategies (проактивные)** — действуют заранее, не дожидаясь исхода: timeout обрывает вызов по времени, rate limiter не пускает лишние вызовы.
- **`Outcome<T>`** — «результат или исключение» в одной обёртке. Именно его видит `ShouldHandle`: `Outcome` с ответом 503 или `Outcome` с `HttpRequestException`.
- **`ResilienceContext`** — контекст одного выполнения: `CancellationToken`, словарь `Properties` для своих данных (как `userId` в уроке 9), `OperationKey` — имя операции для телеметрии (`"payments.create"`).
- **Builder** — `ResiliencePipelineBuilder`, в который стратегии добавляются методами `Add...`. Вызов `Build()` создаёт готовый pipeline.

## Теория

### 1. Аналогия: матрёшка

Pipeline устроен как матрёшка. Первая добавленная стратегия — самая большая кукла: внутри неё лежат все остальные. Вызов идёт **снаружи внутрь** (fallback → total timeout → retry → … → сама зависимость), а результат возвращается **изнутри наружу**.

Отсюда простое следствие: **каждая стратегия видит только то, что вылетает из стратегий внутри неё**.

- Если breaker лежит **внутри** retry, то каждая попытка проходит через breaker, и он считает каждую.
- Если breaker лежит **снаружи** retry, то retry со всеми своими попытками для него одна «операция». Breaker видит только итог: «после трёх попыток не получилось».

Вот почему порядок — не вопрос стиля.

### 2. Разбор на примере: breaker снаружи и внутри retry

PaymentApi полностью упал (`?fail=1`). Breaker настроен открываться, когда в окне 10 секунд не менее 20 вызовов и половина из них неуспешны. Retry делает до двух повторов.

**Breaker снаружи retry.** Каждый заказ: retry делает 3 попытки (первая + 2 повтора), все падают, и только потом наружу вылетает **одна** ошибка. Breaker засчитывает 1 сбой на 3 реальных вызова. Чтобы набрать 20 сбоев, нужно 60 реальных вызовов к упавшему PaymentApi. Breaker узнаёт об аварии **в три раза медленнее**, а PaymentApi всё это время получает тройную нагрузку.

**Breaker внутри retry.** Каждая попытка проходит через breaker, и он считает каждую. 20 сбоев — это 20 реальных вызовов. Breaker открывается в три раза быстрее, и дальше retry при каждой попытке сразу получает `BrokenCircuitException` без похода в сеть.

```mermaid
flowchart LR
    subgraph A["❌ Breaker снаружи"]
      CB1[Breaker] --> R1[Retry ×3] --> D1([PaymentApi])
    end
    subgraph B["✅ Breaker внутри"]
      R2[Retry ×3] --> CB2[Breaker] --> D2([PaymentApi])
    end
```

Такие же рассуждения применимы к каждой паре стратегий. Пройдём их по порядку.

### 3. Рекомендуемый порядок

```mermaid
flowchart LR
    Call([вызов]) --> FB[Fallback] --> TT[Total Timeout] --> R[Retry / Hedging] --> CB[Circuit Breaker] --> CL[Concurrency Limiter] --> AT[Attempt Timeout] --> Dep([зависимость])
```

Идём снаружи внутрь и для каждой стратегии отвечаем: «почему именно здесь».

**1. Fallback — самый внешний.** Это последний рубеж. Если ничего внутри не помогло — истёк общий таймаут, открыт breaker, лимитер отказал — fallback превращает это в честный урезанный ответ (урок 9). Если поставить fallback глубже, например внутрь retry, он будет срабатывать на **каждую** неудачную попытку, и retry никогда не повторит: ошибки до него просто не дойдут.

**2. Total timeout — внутри fallback.** Ограничивает **всю** операцию, включая повторы и паузы между ними. Это и есть бюджет из урока 2: SLO оформления заказа 3 секунды, gateway и собственная логика OrderApi съедают 0,5 с, на PaymentApi со всеми повторами остаётся 2,5 секунды. Внутри fallback, потому что при истечении общего таймаута покупатель должен получить «заказ принят», а не ошибку.

**3. Retry (или hedging).** Повторяет попытку **целиком** — сквозь breaker, лимитер и attempt timeout. Поэтому всё, что должно действовать на каждую попытку отдельно, стоит внутри retry.

**4. Circuit breaker — внутри retry.** Видит **каждую** попытку (раздел 2). Когда он открыт, retry сразу получает быстрый отказ, без сети.

**5. Concurrency limiter (bulkhead).** Ограничивает число одновременных попыток к PaymentApi (урок 7). Стоит на уровне попытки: занятый слот освобождается, как только попытка закончилась, а не после всех повторов.

**6. Attempt timeout — самый внутренний.** Ограничивает одну попытку. Его `TimeoutRejectedException` видят и breaker (засчитать как сбой), и retry (повторить). Если зависла одна попытка, она обрывается, и retry успевает сделать следующую в рамках общего бюджета.

Сведём в таблицу. Колонка «#» — позиция снаружи внутрь (1 — самая внешняя).

| # | Стратегия | Почему здесь |
|---|---|---|
| 1 | **Fallback** | Последний рубеж: ловит всё, что не спасли внутренние (в т.ч. `BrokenCircuitException`, total timeout) |
| 2 | **Total timeout** | Ограничивает всю операцию с повторами и паузами ([[02 — Timeout и Timeout Budget\|урок 2]]) |
| 3 | **Retry** (или **Hedging**) | Повторяет попытку целиком — сквозь breaker и attempt timeout |
| 4 | **Circuit breaker** | Видит **каждую** попытку; когда Open — retry получает быстрый отказ |
| 5 | **Rate/Concurrency limiter** | Bulkhead на уровне попытки ([[07 — Bulkhead Isolation и Load Shedding\|урок 7]]) |
| 6 | **Attempt timeout** | Ограничивает одну попытку; `TimeoutRejectedException` видят retry и breaker |

### 4. Типичные ошибки порядка

Те три симптома из разбора Чёрной пятницы — ровно три типичные ошибки:

- **Timeout снаружи retry, хотя назван «attempt».** На самом деле это общий таймаут. Одна зависшая попытка съедает весь бюджет, retry не успевает повторить. Симптом: «retry так и не случился».
- **Breaker снаружи retry.** Breaker видит одну «операцию» вместо трёх попыток и узнаёт об аварии втрое медленнее (раздел 2). Симптом: «breaker открылся через 30 секунд вместо 10».
- **Retry ретраит `BrokenCircuitException`.** Пока breaker открыт, retry делает паузы и повторы, которые заведомо получат тот же отказ. Время уходит впустую, бюджет кончается. Не включай `BrokenCircuitException` в `ShouldHandle` retry — его обрабатывает fallback.

И четвёртая, из того же разбора: **fallback не ловит `BrokenCircuitException`**, потому что в его `ShouldHandle` перечислены только сетевые ошибки. Симптом: «при открытом breaker'е покупатели видели ошибку вместо „заказ принят“».

### 5. Пакеты Polly v8

Polly разбит на несколько пакетов, чтобы не тянуть лишнее:

| Пакет | Что внутри |
|---|---|
| `Polly.Core` | Pipeline, все основные стратегии (retry, breaker, timeout, hedging, fallback, chaos) |
| `Polly` | `Polly.Core` + старый v7 API (`Policy`) для совместимости |
| `Polly.Extensions` | DI (`AddResiliencePipeline`), телеметрия (метрики/логи) |
| `Polly.RateLimiting` | `AddConcurrencyLimiter`, `AddRateLimiter` |
| `Polly.Testing` | `GetPipelineDescriptor()` — проверить состав pipeline в тестах |

Для OrderApi нужны `Polly.Core`, `Polly.RateLimiting` (лимитер), `Polly.Extensions` (DI и метрики, урок 11) и `Polly.Testing` в тестовом проекте. Пакет `Polly` нужен только тому, у кого остался код на v7.

### 6. Выполнение и контекст

Pipeline можно выполнить четырьмя способами — от простого к самому экономному:

```csharp
// 1) просто
await pipeline.ExecuteAsync(async ct => await DoAsync(ct), cancellationToken);

// 2) без аллокаций замыкания — state + static лямбда (горячий путь)
await pipeline.ExecuteAsync(
    static async (state, ct) => await state.http.GetAsync(state.url, ct),
    (http, url), cancellationToken);

// 3) с контекстом: свойства, OperationKey для телеметрии
var ctx = ResilienceContextPool.Shared.Get("payments.create", cancellationToken);
try { await pipeline.ExecuteAsync(static async c => await Pay(c.CancellationToken), ctx); }
finally { ResilienceContextPool.Shared.Return(ctx); }

// 4) без исключений: Outcome вместо throw (дешевле на горячем пути)
var ctx2 = ResilienceContextPool.Shared.Get("prices.get", cancellationToken);
try
{
    Outcome<HttpResponseMessage> outcome = await pipeline.ExecuteOutcomeAsync(
        static async (c, s) =>
        {
            try { return Outcome.FromResult(await s.GetAsync("/x", c.CancellationToken)); }
            catch (Exception ex) { return Outcome.FromException<HttpResponseMessage>(ex); }
        },
        ctx2, http);
    if (outcome.Exception is not null) { /* обработать без throw */ }
}
finally { ResilienceContextPool.Shared.Return(ctx2); }
```

**Что заметить:**

- **Способ 1** — для большинства кода. Лямбда захватывает внешние переменные, и на каждый вызов создаётся объект-замыкание. Обычно это незаметно.
- **Способ 2** — для горячего пути (тысячи вызовов в секунду). Лямбда `static` ничего не захватывает, а нужные данные передаются через `state` (здесь — кортеж `(http, url)`). Нет замыкания — нет аллокации.
- **Способ 3** — когда нужно передать данные в стратегии (как `userId` в fallback урока 9) или задать `OperationKey`. Ключ операции попадает в метрики и логи Polly: в уроке 13 по нему будет видно, что ретраится именно `payments.create`. Контекст обязательно возвращается в пул в `finally` и после этого не используется.
- **Способ 4** — когда исключения слишком дороги (горячий путь с частыми ожидаемыми отказами). Сбой приходит как `Outcome` с `Exception`, без `throw`/`catch` на каждом уровне. Обрати внимание: колбэк сам превращает исключение в `Outcome.FromException`, чтобы путь был полностью «без бросков». И для этого вызова берётся **новый** контекст: контекст из способа 3 уже возвращён в пул, и переиспользовать его нельзя.

### 7. v7 → v8: что изменилось

Если в проекте Polly v7 (`Policy.Handle<...>()`), переход выглядит так:

| v7 | v8 |
|---|---|
| `Policy.Handle<T>().WaitAndRetryAsync(...)` | `.AddRetry(new RetryStrategyOptions { ShouldHandle = ... })` |
| `CircuitBreakerAsync(n, d)` (consecutive) | `.AddCircuitBreaker(...)` — только по доле ошибок |
| `Policy.TimeoutAsync(t, Pessimistic)` | Только cooperative `.AddTimeout(t)` |
| `Policy.BulkheadAsync(n, q)` | `.AddConcurrencyLimiter(n, q)` (`Polly.RateLimiting`) |
| `PolicyWrap` | Порядок `Add...` в builder |
| `Context` (словарь) | `ResilienceContext.Properties` + типизированные `ResiliencePropertyKey<T>` |
| `PolicyRegistry` | `ResiliencePipelineRegistry<TKey>` / DI `AddResiliencePipeline` |
| Polly.Contrib.Simmy | Встроенный chaos (`AddChaos...`) — урок 12 |

Три изменения, которые меняют поведение, а не только синтаксис:

- **Breaker только по доле ошибок.** В v7 был «открыться после 5 ошибок подряд». В v8 — «открыться, если в окне N секунд не меньше M вызовов и доля сбоев выше X». При переносе числа надо пересчитать, а не скопировать (урок 6).
- **Только cooperative timeout.** Pessimistic timeout в v7 «бросал» вызов, даже если код не слушал `CancellationToken`, а сам вызов продолжал висеть в фоне. В v8 таймаут только отменяет токен — поэтому код внутри обязан передавать `CancellationToken` дальше, иначе таймаут не сработает.
- **`PolicyWrap` исчез.** Порядок теперь задаётся порядком `Add...`, и это легче читать: что выше в коде, то снаружи.

Чтобы мигрировать постепенно: `pipeline.AsAsyncPolicy()` (пакет `Polly`) отдаёт v8-pipeline туда, где старый код ещё ждёт v7 `IAsyncPolicy`.

## Практика (C#)

### Шаг 1. Полный pipeline для вызова PaymentApi

Соберём все защиты Shop в правильном порядке. Числа взяты из уроков 1, 2 и 7.

```csharp
public static class PaymentPipeline
{
    public static readonly ResiliencePropertyKey<PaymentRequest> Request = new("payment-request");

    public static ResiliencePipeline<HttpResponseMessage> Build(
        IDeferredPayments deferred, TimeProvider? time = null)
    {
        var transient = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>()
            .Handle<TimeoutRejectedException>()
            .HandleResult(r => (int)r.StatusCode is 408 or 429 or >= 500);

        return new ResiliencePipelineBuilder<HttpResponseMessage> { TimeProvider = time ?? TimeProvider.System }
            .AddFallback(new()
            {
                ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
                    .Handle<BrokenCircuitException>()
                    .Handle<TimeoutRejectedException>()
                    .Handle<RateLimiterRejectedException>()
                    .Handle<HttpRequestException>()
                    .HandleResult(r => (int)r.StatusCode >= 500),           // повторы кончились — откладываем
                FallbackAction = async args =>
                {
                    // Не «делаем вид»: реально ставим платёж в надёжную очередь (outbox), урок 9
                    var request = args.Context.Properties.GetValue(Request, null!);
                    await deferred.EnqueueAsync(request, args.Context.CancellationToken);
                    return Outcome.FromResult(new HttpResponseMessage(HttpStatusCode.Accepted)); // «принято, обработаем позже»
                }
            })
            .AddTimeout(TimeSpan.FromMilliseconds(2500))                    // total: бюджет оплаты из урока 2
            .AddRetry(new()
            {
                MaxRetryAttempts = 2, Delay = TimeSpan.FromMilliseconds(100),
                BackoffType = DelayBackoffType.Exponential, UseJitter = true,
                MaxDelay = TimeSpan.FromSeconds(1), ShouldHandle = transient
            })
            .AddCircuitBreaker(new()
            {
                FailureRatio = 0.5, SamplingDuration = TimeSpan.FromSeconds(10),
                MinimumThroughput = 20, BreakDuration = TimeSpan.FromSeconds(15),
                ShouldHandle = transient
            })
            .AddConcurrencyLimiter(permitLimit: 20, queueLimit: 10)          // на один под, урок 7
            .AddTimeout(TimeSpan.FromMilliseconds(700))                      // attempt: p99 400 мс × 1,75
            .Build();
    }
}
```

Вызов:

```csharp
var ctx = ResilienceContextPool.Shared.Get("payments.create", ct);
ctx.Properties.Set(PaymentPipeline.Request, request);
try
{
    using var response = await pipeline.ExecuteAsync(
        static async (c, s) =>
        {
            using var msg = new HttpRequestMessage(HttpMethod.Post, "/payments") { Content = JsonContent.Create(s) };
            msg.Headers.Add("Idempotency-Key", $"order-{s.OrderId}-pay");    // урок 5: один ключ на все попытки
            return await s.Http.SendAsync(msg, c.CancellationToken);
        }, ctx, request);
    return response.StatusCode == HttpStatusCode.Accepted ? PaymentStatus.Pending : PaymentStatus.Paid;
}
finally { ResilienceContextPool.Shared.Return(ctx); }
```

**Что заметить:**

- **Числа связаны между собой, а не взяты с потолка.**
  - Attempt timeout 700 мс — p99 PaymentApi (400 мс) × 1,75, как в уроке 2: нормальные медленные ответы проходят, зависшие обрываются.
  - Total 2 500 мс — бюджет оплаты из урока 2 (SLO 3 с минус 0,5 с на gateway и OrderApi). В него помещаются все три попытки: 700 + пауза ~100 + 700 + пауза ~200 + 700 = 2 400 мс. Общий таймаут — страховка, если паузы из-за jitter окажутся длиннее.
  - Лимитер 20 + очередь 10 — **на один под**, расчёт из урока 7: 200 RPS на под × 0,05 с = 10 одновременных, лимит с двукратным запасом. В Чёрную пятницу (1 000 RPS) OrderApi масштабируется до 5 подов, и на каждый приходится те же 200 RPS — лимит остаётся верным. Если же подов меньше (1 под × 1 000 RPS = 50 одновременных), лимит 20 начнёт отказывать здоровому трафику: число пересчитывают вместе с числом подов и проверяют нагрузочным тестом.
- **Fallback действительно откладывает платёж.** Ответ 202 без постановки платежа в очередь был бы «тихим обманом» из урока 9: покупатель думает, что заказ принят, а платёж нигде не записан. Здесь `FallbackAction` кладёт платёж в `IDeferredPayments` (outbox), а данные запроса получает через `ResilienceContext`.
- **Fallback ловит и «повторы кончились, а ответ всё ещё 5xx».** Если провайдер трижды вернул 503, retry сдаётся и отдаёт наружу последний ответ 503. Без `HandleResult` в fallback покупатель увидел бы ошибку.
- **Idempotency key в каждой попытке одинаковый.** Retry повторяет `POST`, и без ключа (урок 5) повтор мог бы списать деньги дважды. Отложенная попытка из очереди использует тот же ключ.
- **В `ShouldHandle` retry нет `BrokenCircuitException` и `RateLimiterRejectedException`** — их обрабатывает fallback (раздел 4, грабли ниже).
- **`HttpRequestMessage` создаётся внутри колбэка** — на каждую попытку новый. Одно и то же сообщение нельзя отправить дважды.

### Шаг 2. Проверка состава в тесте

```csharp
var d = PaymentPipeline.Build(new FakeDeferredPayments()).GetPipelineDescriptor();   // Polly.Testing
Assert.IsType<FallbackStrategyOptions<HttpResponseMessage>>(d.Strategies[0].Options);
Assert.IsType<TimeoutStrategyOptions>(d.Strategies[^1].Options);
```

**Что заметить:** этот тест не проверяет поведение, он проверяет **архитектуру**: fallback снаружи, attempt timeout внутри. Если кто-то через полгода «наведёт порядок» и переставит стратегии, тест покраснеет до прода. Это маленькая fitness function.

### Шаг 3. Поведение с `FakeTimeProvider`

Тесты пауз и таймаутов без реального ожидания: `FakeTimeProvider` (`Microsoft.Extensions.TimeProvider.Testing`) подставляется в `TimeProvider` builder'а, и время двигается руками. Тест идёт миллисекунды, хотя «внутри» проходят секунды пауз.

```csharp
[Fact]
public async Task Two_failures_then_success_returns_success()
{
    var time = new FakeTimeProvider();
    var pipeline = PaymentPipeline.Build(new FakeDeferredPayments(), time);
    var calls = 0;

    var task = pipeline.ExecuteAsync(_ => ValueTask.FromResult(
        ++calls < 3 ? new HttpResponseMessage(HttpStatusCode.ServiceUnavailable)
                    : new HttpResponseMessage(HttpStatusCode.OK))).AsTask();

    while (!task.IsCompleted) time.Advance(TimeSpan.FromMilliseconds(50));   // «проматываем» паузы retry

    Assert.Equal(HttpStatusCode.OK, (await task).StatusCode);
    Assert.Equal(3, calls);
}
```

**Что заметить:** без `FakeTimeProvider` тест ждал бы реальные паузы retry, а тест «breaker открыт 15 секунд» шёл бы 15 секунд. С ним весь набор тестов pipeline проходит за секунду и может гоняться на каждом PR. ⚠️ Цикл с `Advance` — простой учебный приём; сверь со своей версией Polly, как она планирует таймеры.

## Грабли

> [!warning] Pipeline на каждый вызов
> `PaymentPipeline.Build()` внутри обработчика запроса создаёт новый pipeline на каждый заказ. Состояние breaker'а и лимитера теряется: каждый новый breaker «не помнит» прошлых сбоев и никогда не открывается, каждый новый лимитер пуст. Строй один раз: static, singleton или регистрация в DI (урок 11).

> [!warning] Non-generic pipeline и HTTP-статусы
> Non-generic `ResiliencePipeline` видит только исключения. `HttpClient` на 503 **не бросает** исключение, а возвращает ответ. Значит, retry и breaker такой ответ просто не заметят: PaymentApi отвечает 503 на всё, а breaker стоит закрытый. Нужен `ResiliencePipeline<HttpResponseMessage>` с `HandleResult`, либо `EnsureSuccessStatusCode()` внутри колбэка.

> [!warning] Ответы, которые ретраятся, не освобождаются
> Неуспешный `HttpResponseMessage`, после которого делается retry, держит соединение из пула. Если его не освободить, под нагрузкой кончаются соединения. Нужно вызвать `Dispose()`. Стандартный HTTP-handler (урок 11) делает это сам; в ручном коде — в `OnRetry`: `args.Outcome.Result?.Dispose()`.

> [!warning] Ретрай исключения fallback-уровня
> `RateLimiterRejectedException` в `ShouldHandle` retry означает, что мы повторно стучимся в **собственный** лимит: он отказал, потому что OrderApi перегружен, а retry добавляет ещё попыток. То же с `BrokenCircuitException`: повторы при открытом breaker'е заведомо бесполезны. Эти исключения обрабатывает fallback или вызывающий код.

> [!warning] Числа из примеров без пересчёта
> Лимит, посчитанный для 5 подов, а в Чёрную пятницу автоскейлинг поднял только 2 — и лимитер отказывает покупателям ещё до аварии. Или таймауты «как в статье», не связанные с p99. Каждое число в pipeline считается из своих данных: p99 зависимости, бюджет запроса, закон Литтла для лимитов. Запиши расчёт рядом с кодом или в ADR.

## 💡 Архитектор-угол

Не давай каждой команде собирать pipeline с нуля: шансы, что все шесть команд расставят стратегии правильно, невелики, а разбор инцидентов покажет шесть разных ошибок порядка. Сделай **платформенные пресеты** (`AddPaymentGradeResilience()`, `AddReadOnlyResilience()`) в общем NuGet-пакете: с проверенными порядком и дефолтами, телеметрией и тестами на `GetPipelineDescriptor`. Командам остаётся настраивать числа, а не архитектуру.

Пресеты — это и способ передать решение команде и AI-агентам: правильный порядок зашит в код и защищён тестом, а не живёт в голове одного человека.

## Самопроверка

> [!question]- Какая стратегия выполняется первой — добавленная первой или последней?
> Добавленная первой — самая внешняя: она «оборачивает» все последующие, как большая матрёшка. Вызов идёт от неё внутрь, результат возвращается к ней последней.

> [!question]- Почему breaker внутри retry, а не снаружи?
> Тогда breaker учитывает каждую попытку отдельно и замечает аварию быстрее (втрое при трёх попытках), а retry при открытом breaker'е сразу получает быстрый отказ без похода в сеть. Снаружи breaker видел бы только итог всех повторов.

> [!question]- Почему fallback — самая внешняя стратегия?
> Он последний рубеж: должен поймать всё, что не спасли внутренние стратегии, включая истёкший общий таймаут и открытый breaker. Если поставить его внутрь retry, он будет «спасать» каждую попытку, и retry никогда не повторит.

> [!question]- Почему для HTTP нужен generic pipeline?
> `HttpClient` не бросает исключение на 5xx/429 — эти исходы видны только как результат `HttpResponseMessage`, а `HandleResult` есть только у generic-стратегий. Non-generic pipeline их просто не заметит.

> [!question]- Что изменилось с таймаутом в v8 по сравнению с v7?
> Pessimistic timeout удалён; остался только cooperative через `CancellationToken`. Поэтому код внутри pipeline обязан передавать токен дальше, иначе таймаут не прервёт вызов.

> [!question]- Как протестировать retry с паузами без реального ожидания?
> Подставить `FakeTimeProvider` в `TimeProvider` builder'а и продвигать время в тесте вручную. Тест идёт миллисекунды, хотя «внутри» проходят секунды пауз.

> [!question]- Почему fallback для оплаты должен не просто вернуть 202, а поставить платёж в очередь?
> Иначе 202 «принято» — обман: покупатель думает, что заказ в обработке, а платёж нигде не записан и никогда не пройдёт. Fallback для записи — это отложенная обработка (урок 9): надёжная очередь (outbox), тот же ключ идемпотентности, честный статус.

> [!question]- Как выбрать `permitLimit` для concurrency limiter?
> По закону Литтла для пикового трафика **на один под**: число одновременных вызовов = поток × время ответа, плюс запас 2×. В Shop 200 RPS на под × 0,05 с = 10 → лимит 20 (урок 7). Лимит работает на под: при изменении числа подов его пересчитывают, иначе он отказывает здоровому трафику или пропускает к зависимости слишком много.

## Задание

> [!info] Перед началом
> Задания продолжают лабораторию: OrderApi и PaymentApi со «сломом по заказу» (`?fail=`, `?delayMs=`, `?status=`). К этому уроку в OrderApi есть защиты из уроков 2–9, скорее всего — разбросанные по коду. Задача урока — собрать их в один pipeline.

- [ ] **1.** Вынести `PaymentPipeline` в OrderApi, заменить все ручные стратегии.

> [!info] Как делать задание 1
> **Зачем.** Увидеть все защиты в одном месте и в правильном порядке. Пока стратегии разбросаны по коду, никто не может сказать, как они взаимодействуют.
>
> **Как это выглядит на реальных проектах.** Один класс-фабрика pipeline на зависимость (`PaymentPipeline`, `RecsPipeline`), созданный один раз и зарегистрированный в DI. Числа — в конфигурации, рядом с ними — расчёт (p99, бюджет, закон Литтла).
>
> **Как делать.**
> 1. Найди в OrderApi все места, где вызывается PaymentApi, и все ручные retry, таймауты и breaker'ы.
> 2. Создай `PaymentPipeline` из шага 1 Практики. Реализуй `IDeferredPayments` пока как запись в таблицу `deferred_payments` (outbox из [[Transactional Outbox]]) или, для учебных целей, в лог.
> 3. Зарегистрируй pipeline как singleton и замени все вызовы на `pipeline.ExecuteAsync(...)` с контекстом.
> 4. Удали ручные стратегии.
> 5. Прогони `?fail=0.3`, `?delayMs=3000`, `?fail=1` и запиши поведение.
>
> **Готово, когда:** в OrderApi нет ручных retry-циклов и `Task.Delay` для повторов; pipeline создаётся один раз; при `?fail=1` через несколько секунд breaker открыт, а покупатель получает 202 и запись в отложенных платежах; при `?delayMs=3000` ответ приходит не позже ~2,5 с.
>
> **Время:** 1–1,5 ч.

- [ ] **2.** Unit-тесты: порядок стратегий (`Polly.Testing`), сценарий «2 ошибки → успех» и «breaker открыт → fallback 202» с `FakeTimeProvider`.

> [!info] Как делать задание 2
> **Зачем.** Порядок стратегий — архитектурное решение, а архитектурные решения без тестов «съезжают». Плюс поведение pipeline проверяется за миллисекунды, без реального PaymentApi.
>
> **Как это выглядит на реальных проектах.** Тесты pipeline лежат рядом с платформенным пресетом и гоняются на каждом PR. Тест на `GetPipelineDescriptor` ловит перестановку, тесты с `FakeTimeProvider` — изменение поведения.
>
> **Как делать.**
> 1. Тест состава — как шаг 2 Практики. Дополни: проверь, что вторая стратегия — timeout, третья — retry, четвёртая — breaker.
> 2. Тест «2 ошибки → успех» — как шаг 3 Практики.
> 3. Тест «breaker открыт → fallback 202»: подай 20+ ответов 503 (чтобы набрать `MinimumThroughput`), продвинь время, затем сделай вызов и проверь, что пришёл 202, колбэк не вызывался (breaker открыт), а `FakeDeferredPayments` получил запрос.
>
> **Начало третьего теста:**
>
> ```csharp
> [Fact]
> public async Task Open_breaker_falls_back_to_deferred_payment()
> {
>     var time = new FakeTimeProvider();
>     var deferred = new FakeDeferredPayments();
>     var pipeline = PaymentPipeline.Build(deferred, time);
>     // 1. «разогреть» breaker: 25 вызовов, все 503, продвигая время
>     // 2. вызов с контекстом, где лежит PaymentRequest
>     // 3. Assert: 202, колбэк не вызван, deferred.Items.Count == 1
> }
> ```
>
> **Готово, когда:** три теста зелёные и проходят меньше чем за секунду; если переставить breaker и retry местами, тест состава краснеет.
>
> **Время:** 1 ч.

- [ ] **3.** Специально поставить breaker снаружи retry и сравнить время до Open под `?fail=1`.

> [!info] Как делать задание 3
> **Зачем.** Увидеть разбор из раздела 2 своими глазами, в цифрах. После этого порядок стратегий запоминается навсегда.
>
> **Как это выглядит на реальных проектах.** Так разбирают инциденты: воспроизводят конфигурацию на стенде и меряют. Результат — короткая заметка с цифрами, которую прикладывают к ADR или к постмортему.
>
> **Как делать.**
> 1. Сделай вторую версию pipeline, где `AddCircuitBreaker` стоит перед `AddRetry`.
> 2. Включи логирование `OnOpened` у breaker'а и счётчик запросов в PaymentApi.
> 3. Подай нагрузку k6 (например, 50 RPS) и переключи PaymentApi в `?fail=1`.
> 4. Для обеих версий запиши: через сколько секунд открылся breaker; сколько запросов дошло до PaymentApi до открытия.
>
> **Шаблон записи:**
>
> ```markdown
> | Версия | Время до Open | Запросов к PaymentApi до Open | Вывод |
> |---|---|---|---|
> | Breaker внутри retry | ... с | ... | |
> | Breaker снаружи retry | ... с | ... | |
> ```
>
> **Готово, когда:** таблица заполнена реальными цифрами; разница близка к числу попыток retry (примерно в 3 раза); ты можешь объяснить её через матрёшку из раздела 1.
>
> **Время:** 45 мин.
