[[12 — Polly v8 глубоко|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Тестирование и наблюдаемость]]

# Урок 13 — Microsoft.Extensions.Http.Resilience глубоко

> [!summary] Коротко
> В уроке 12 мы собирали Polly-pipeline руками: какие стратегии, в каком порядке, с какими опциями. Это мощно, но в реальном проекте десять HTTP-клиентов, и если каждый настроен «по-своему», через полгода никто не знает, у кого какой retry.
>
> Пакет `Microsoft.Extensions.Http.Resilience` — это **готовые типовые сборки Polly для `HttpClient`**. Он встраивает pipeline в `IHttpClientFactory` как обычный `DelegatingHandler` (урок 5) и даёт три входа:
> 1. **`AddStandardResilienceHandler`** — готовый набор из пяти стратегий с разумными значениями по умолчанию. Это вариант «по умолчанию для всех».
> 2. **`AddStandardHedgingHandler`** — набор с hedging вместо retry и отдельной защитой каждого адреса (урок 10).
> 3. **`AddResilienceHandler`** — свой pipeline, когда типовой не подходит (квота партнёра, fallback, нестандартный порядок).
>
> Настраивать можно кодом и через `appsettings` с перезагрузкой без деплоя, а `ConfigureHttpClientDefaults` позволяет повесить один handler на все клиенты сразу. Главное правило урока: **один resilience handler на клиента**. Два вложенных handler'а — это 4 × 4 повтора и два breaker'а, и поставщик отвечает на это стеной 429.

## Цель

После урока ты сможешь:

1. Перечислить по памяти пять стратегий standard handler'а снаружи внутрь и их значения по умолчанию, и объяснить, почему они стоят именно в таком порядке.
2. Настроить standard handler кодом и через `appsettings`, понимать, кто кого переопределяет.
3. Объяснить правила валидации опций и прочитать `OptionsValidationException`.
4. Решить, когда standard handler достаточно, а когда нужен свой pipeline или hedging handler.
5. Повесить handler на все клиенты через `ConfigureHttpClientDefaults` и правильно сделать исключение (`RemoveAllResilienceHandlers`).
6. Распознать известные проблемы совместимости (gRPC, Application Insights, Aspire ServiceDefaults) до того, как они случатся в проде.

## Где мы в курсе и зачем этот урок

Что уже есть к этому моменту:

- **Уроки 1–5** разобрали «трубу»: как устроен `HttpClient`, пул соединений, сокеты, DNS и `IHttpClientFactory`. Мы знаем, что resilience подключается к фабрике как `DelegatingHandler` в цепочке перед primary handler'ом.
- **Уроки 6–11** разобрали стратегии по отдельности на интеграции ShopApi → PartnerApi: таймауты (общий 8 с, попытка 2 с), повторы с backoff и jitter, `Idempotency-Key` для `POST /items`, breaker, hedging, клиентский rate limiter под квоту поставщика 100 запросов в секунду.
- **Урок 12** показал Polly v8 изнутри: pipeline, порядок «первая добавленная — самая внешняя», `ResilienceContext`, registry, телеметрию, reload.

Проблема, которая осталась: **всё это настроено вручную и по-разному**. В ShopApi к этому моменту три HTTP-клиента — `PartnerClient` (поставщик), `DeliveryClient` (курьерская служба) и `PaymentClient` (наш PaymentApi из курса Resilience). Каждый писал свой разработчик, у каждого свой набор стратегий, кое-где забыт attempt timeout, кое-где retry повторяет `POST`. Нужен стандарт: одна понятная сборка по умолчанию и явные, задокументированные отступления.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Standard handler на всех клиентах через `ConfigureHttpClientDefaults` | Тесты «реальной регистрации» — урок 14 |
| Секция `PartnerResilience` в `appsettings` с reload | Изменение параметров во время инцидента без деплоя — урок 16 |
| `DisableForUnsafeHttpMethods` по умолчанию | Тест «POST не ретраится» — урок 14 |
| Свой pipeline для квоты поставщика | Сравнение с тем, что дают Refit/Apizr — урок 15 |
| Правило «один handler на клиента» + `RemoveAllResilienceHandlers` | Chaos-handler как единственное осознанное исключение — урок 14 |
| Политика команды в ADR | Итоговый ADR практикума — урок 16 |

## Термины

- **Resilience handler** — `DelegatingHandler`, внутри которого работает Polly-pipeline. Для `HttpClient` он выглядит как ещё одно звено цепочки handler'ов из урока 5: запрос проходит через него, он решает, повторять ли, ждать ли, отказывать ли. В ShopApi у `PartnerClient` цепочка такая: logging handler → resilience handler → primary `SocketsHttpHandler`.
- **Standard resilience handler** — готовая сборка из пяти стратегий: rate limiter, общий таймаут, retry, circuit breaker, таймаут попытки. Добавляется одной строкой `AddStandardResilienceHandler()`. Сравни с типовым электрощитом в квартире: автоматы, УЗО и их номиналы подобраны за тебя; менять номиналы можно, но схема уже правильная.
- **`HttpStandardResilienceOptions`** — объект с настройками standard handler'а: свойства `RateLimiter`, `TotalRequestTimeout`, `Retry`, `CircuitBreaker`, `AttemptTimeout`. Именно его ты настраиваешь кодом или биндишь из `appsettings`.
- **Standard hedging handler** и **`HttpStandardHedgingResilienceOptions`** — сборка для hedging: общий таймаут, hedging и отдельный pipeline на каждый адрес (endpoint) со своими rate limiter, breaker и таймаутом попытки. Свойства: `TotalRequestTimeout`, `Hedging`, `Endpoint`.
- **`HttpRetryStrategyOptions`, `HttpCircuitBreakerStrategyOptions`, `HttpTimeoutStrategyOptions`, `HttpRateLimiterStrategyOptions`** — «HTTP-версии» опций Polly из урока 12. Отличаются тем, что уже знают, какие HTTP-ответы считать сбоем (`5xx`, `408`, `429`, исключения транспорта), и умеют читать `Retry-After`.
- **`HttpClientResiliencePredicates`** — встроенные предикаты «это временный сбой?». Ими пользуются HTTP-опции по умолчанию; их можно взять за основу своего `ShouldHandle`.
- **Named options** — механизм .NET, когда у одного типа опций несколько экземпляров с именами. У каждого HTTP-клиента свой экземпляр `HttpStandardResilienceOptions`, поэтому настройки `PartnerClient` не влияют на `DeliveryClient`.
- **Валидация опций** — проверка настроек при первом создании клиента. Нарушил правило (например, окно breaker'а меньше двух таймаутов попытки) — получишь `OptionsValidationException`, а не тихое неправильное поведение.
- **Dynamic reload** — опции перечитываются при изменении `appsettings` (или другого источника конфигурации) без перезапуска. Во время инцидента можно поднять `BreakDuration` или уменьшить число повторов, не выкатывая сборку.
- **`IHttpResiliencePipelineBuilder`** — то, что возвращает `AddResilienceHandler`. На нём есть `SelectPipelineByAuthority()` и `SelectPipelineBy(...)` — завести отдельный экземпляр pipeline (а значит, и отдельный breaker) на каждый адрес.
- **`ConfigureHttpClientDefaults`** — настройка, которая применяется ко **всем** клиентам из `IHttpClientFactory`. Через неё ставят standard handler «всем по умолчанию».
- **`RemoveAllResilienceHandlers`** — убирает у конкретного клиента resilience handler'ы, пришедшие из defaults, чтобы поставить другой.

## Теория

### 1. Проблема: три клиента — три разных resilience

Посмотрим на ShopApi после уроков 6–12. Три разработчика, три стиля:

```csharp
// PartnerClient — аккуратно, по урокам 6–11
.AddResilienceHandler("partner", b => b
    .AddTimeout(TimeSpan.FromSeconds(8))
    .AddRetry(new HttpRetryStrategyOptions { MaxRetryAttempts = 2, Delay = TimeSpan.FromMilliseconds(200), UseJitter = true })
    .AddCircuitBreaker(new HttpCircuitBreakerStrategyOptions { MinimumThroughput = 20 })
    .AddTimeout(TimeSpan.FromSeconds(2)));

// DeliveryClient — «скопировал из Stack Overflow», нет attempt timeout, retry повторяет POST
.AddResilienceHandler("delivery", b => b
    .AddRetry(new HttpRetryStrategyOptions { MaxRetryAttempts = 5 }));

// PaymentClient — ничего, «у нас же свой сервис, он не падает»
```

Последствия:

- `DeliveryClient` повторяет `POST /shipments` пять раз. Курьерская служба создаёт пять отправлений на один заказ.
- У `DeliveryClient` нет таймаута попытки: зависший запрос ждёт до `HttpClient.Timeout` (100 с по умолчанию), и пять повторов могут длиться минуты.
- `PaymentClient` без resilience: урок 1 курса Resilience в чистом виде — медленный PaymentApi съедает потоки ShopApi.
- На ревью никто не может быстро ответить, «что будет, если поставщик начнёт отвечать 503».

Нужен **стандарт по умолчанию**: такой, чтобы новый клиент получал правильную защиту автоматически, а отступление было видно и обосновано. Это и даёт пакет.

### 2. Standard handler: пять стратегий и почему именно в таком порядке

Стратегии standard handler'а, от внешней к внутренней (значения по умолчанию — по learn.microsoft.com, страница обновлена 2026-03-30):

1. **Rate limiter** — «охранник на входе». Ограничивает, сколько запросов этого клиента одновременно в полёте. По умолчанию 1 000 одновременных разрешений, очередь 0. Стоит снаружи всего, чтобы лишние запросы отсекались **до** того, как начнут тратить время и повторы.
2. **Total request timeout** — общий бюджет на логическую операцию **со всеми повторами**: 30 с. Он снаружи retry, иначе каждый повтор получал бы свежий бюджет и операция длилась бы бесконечно.
3. **Retry** — 3 повтора, экспоненциальная пауза с jitter, базовая пауза 2 с. Повторяет `5xx`, `408`, `429`, `HttpRequestException` и `TimeoutRejectedException` (сработавший attempt timeout).
4. **Circuit breaker** — размыкается, если доля сбоев ≥ 10% при минимум 100 вызовах в окне 30 с; разомкнут 5 с. Стоит **внутри** retry: каждый повтор считается отдельной попыткой, а когда цепь разомкнута, retry получает мгновенный отказ вместо долгого ожидания.
5. **Attempt timeout** — таймаут одной попытки: 10 с. Самый внутренний: обрывает зависшую попытку, чтобы retry мог попробовать ещё раз в пределах общего бюджета.

Представь матрёшку: самая большая кукла — охранник (rate limiter), внутри — общий бюджет, внутри — retry, который несколько раз открывает следующую куклу; в ней breaker, а в самой маленькой — таймаут одной попытки и сам HTTP-вызов. Каждая внешняя кукла «видит» результат всех внутренних.

```mermaid
flowchart LR
    R[Запрос PartnerClient] --> RL[1. Rate limiter<br/>1000 / очередь 0]
    RL --> TT[2. Total timeout<br/>30 с]
    TT --> RT[3. Retry<br/>3 × exp + jitter, 2 с]
    RT --> CB[4. Circuit breaker<br/>10% / 100 / 30 с / 5 с]
    CB --> AT[5. Attempt timeout<br/>10 с]
    AT --> P[Primary handler<br/>SocketsHttpHandler]
```

Сведём в таблицу — колонка «Defaults» нужна, чтобы помнить, **что именно** ты получаешь, если ничего не настраивал:

| # | Стратегия | Defaults | Зачем стоит здесь |
|---|---|---|---|
| 1 | **Rate limiter** | queue 0, permit 1 000 (concurrency) | Отсечь лишнее до любой работы |
| 2 | **Total request timeout** | 30 с | Бюджет на все повторы вместе |
| 3 | **Retry** | 3 попытки, Exponential, jitter, delay 2 с | Пережить временный сбой |
| 4 | **Circuit breaker** | failure ratio 10%, min throughput 100, sampling 30 с, break 5 с | Не стучаться в мёртвую зависимость, считать каждую попытку |
| 5 | **Attempt timeout** | 10 с | Оборвать зависшую попытку, оставив время на повтор |

Retry и breaker по умолчанию обрабатывают: `5xx`, `408`, `429`, `HttpRequestException`, `TimeoutRejectedException`.

**Подходят ли defaults для ShopApi → PartnerApi?** Нет, и это нормально. Defaults рассчитаны на «средний» сервис. У нашего поставщика p99 = 1,5 с, а бюджет фонового обновления и `POST` заказа — 8 с. Attempt timeout 10 с больше всего нашего бюджета; 30 с общего таймаута — тоже. Поэтому для `PartnerClient` используем каноническую конфигурацию курса: total 8 с, attempt 2 с, retry с базовой паузой 200 мс (3 попытки), breaker с окном 20 с и разрывом 15 с. Защита та же, номиналы — под наши цифры.

> [!warning] Retry по умолчанию — для **всех** методов
> Документация прямо предупреждает: повтор POST может продублировать данные. В ShopApi это ровно `POST /items` к поставщику: без `Idempotency-Key` (урок 8) повтор создаёт второй заказ. Отключение: `o.Retry.DisableForUnsafeHttpMethods()` (POST, PATCH, PUT, DELETE, CONNECT) или точечно `o.Retry.DisableFor(HttpMethod.Post, ...)`. Если у операции есть `Idempotency-Key` и поставщик его честно поддерживает, повтор можно вернуть — но это осознанное решение, а не значение по умолчанию.

### 3. Standard hedging handler: другая форма той же идеи

Hedging (урок 10) борется не с ошибками, а с медленным хвостом: если ответ не пришёл за `Delay`, отправить параллельный запрос (на тот же или на другой адрес) и взять первый ответ. Для этого standard hedging handler устроен иначе: защита (rate limiter, breaker, таймаут попытки) вынесена **внутрь, отдельно для каждого адреса**. Если у поставщика два адреса (основной и резервный дата-центр), сломанный основной разомкнёт свой breaker, а резервный продолжит работать.

| # | Стратегия | Defaults |
|---|---|---|
| 1 | Total request timeout | 30 с |
| 2 | Hedging | min attempts 1, max attempts 10, delay 2 с; по умолчанию — тот же URL ⚠️ (значения сверяй с таблицей в документации своей версии) |
| 3 | Rate limiter **per endpoint** | queue 0, permit 1 000 |
| 4 | Circuit breaker **per endpoint** | 10% / 100 / 30 с / 5 с |
| 5 | Attempt timeout **per endpoint** | 10 с |

Колонка «per endpoint» — главное отличие от standard handler'а: pipeline'ы для каждого адреса берутся из пула по authority (`host:port`). Маршрутизация между адресами — `ConfigureOrderedGroups` / `ConfigureWeightedGroups` (урок 10). Для ShopApi hedging имеет смысл на чтение цен (`GET`, идемпотентно, p99 в 5 раз больше p95), с `Delay = 300 мс ≈ p95` — но не на `POST /items`.

### 4. Валидация опций: защита от неправильных номиналов

Опции проверяются при старте — точнее, при первом создании клиента ⚠️. Два правила, о которые спотыкаются чаще всего:

- **attempt timeout ≤ total timeout** — иначе одна попытка «больше» всего бюджета, и retry никогда не сработает;
- **`CircuitBreaker.SamplingDuration ≥ 2 × AttemptTimeout`** — окно, в котором breaker считает сбои, должно вмещать хотя бы две попытки. Иначе медленные попытки «вылетают» из окна раньше, чем закончатся, и breaker не видит реальной картины.

Ошибка — `OptionsValidationException` при первом `GetRequiredService<PartnerClient>()`. На практике: поменял attempt timeout с 2 с на 12 с «на время инцидента» — и окно breaker'а 20 с стало нарушать правило. Поэтому при изменении одного значения всегда смотри на связанные. Для канонической конфигурации ShopApi: attempt 2 с ≤ total 8 с ✔; sampling 20 с ≥ 2 × 2 с = 4 с ✔.

### 5. Три способа настройки и кто кого переопределяет

```mermaid
flowchart LR
    A["Код: AddStandardResilienceHandler(o => ...)"] --> O[HttpStandardResilienceOptions<br/>named options per client]
    B["IConfiguration: .Configure(section)"] --> O
    C["Свой pipeline: AddResilienceHandler('name', b => ...)"] --> P[Polly pipeline]
    O --> P
    P --> H[ResilienceHandler<br/>DelegatingHandler]
```

- **Код** — для того, что не должно меняться без ревью: `DisableForUnsafeHttpMethods`, предикаты.
- **Конфигурация** (`appsettings`, Azure App Configuration) — для номиналов, которые захочется поменять во время инцидента: таймауты, число повторов, `BreakDuration`.
- **Свой pipeline** — когда сама схема не подходит.

Порядок применения — как у обычных options в .NET: вызовы `.Configure(...)` выполняются в порядке регистрации, последний побеждает. Поэтому типовой шаблон — «сначала конфиг, потом код поверх конфига»: так правило «POST не повторять» нельзя случайно отключить правкой JSON.

### 6. Когда свой pipeline

Standard handler покрывает большинство клиентов. Свой pipeline нужен, когда:

- **квота партнёра.** У PartnerApi лимит 100 запросов в секунду на ключ. Клиентский rate limiter должен стоять **внутри** retry, чтобы каждый повтор тоже занимал место в квоте (урок 11). В standard handler'е rate limiter снаружи и считает логические операции, а не попытки;
- **fallback** — вернуть цену из кэша, если поставщик недоступен (в standard handler'е fallback'а нет);
- **нестандартный порядок** — например, hedging + retry;
- **не-HTTP-предикаты** — когда сбой виден только в теле ответа (поставщик отвечает 200 с `{"error":"busy"}`).

И главное правило документации: **один resilience handler на клиента**. Не складывай standard + свой: получишь два вложенных pipeline'а (раздел «Грабли»).

### 7. Defaults для всех и исключения

`ConfigureHttpClientDefaults` применяет настройку ко всем клиентам фабрики. Это и есть «стандарт команды»: новый клиент автоматически получает standard handler, и забыть о resilience уже нельзя. Исключение делается явно: `RemoveAllResilienceHandlers()` у конкретного клиента и затем свой handler. Важно, что это **видно в коде**: ревьюер сразу понимает, что здесь осознанное отступление, и ищет комментарий «почему».

**Aspire.** Шаблон `ServiceDefaults` делает ровно это: `ConfigureHttpClientDefaults(http => { http.AddStandardResilienceHandler(); http.AddServiceDiscovery(); })`. Значит, в Aspire-проектах **у всех клиентов уже есть** standard handler. Если ты по привычке добавишь свой `AddResilienceHandler` к `PartnerClient`, получится два handler'а. Это самая частая причина «откуда у нас 16 повторов».

### 8. История одного инцидента: 4 × 4

Соберём всё на сценарии распродажи (пик ×4, 1 200 RPS к поставщику):

1. Команда подключила Aspire ServiceDefaults — у всех клиентов появился standard handler (3 повтора).
2. В `PartnerClient` остался старый `AddResilienceHandler("partner", ...)` из урока 12 (тоже 3 повтора).
3. Поставщик на минуту начал отвечать 503. Внутренний pipeline делает до 4 попыток; внешний на каждую свою попытку снова запускает внутренний: до 4 × 4 = 16 HTTP-вызовов на одну логическую операцию.
4. 1 200 операций в секунду × до 16 попыток — это десятки тысяч запросов в секунду при квоте 100. Поставщик отвечает стеной 429, наш ключ временно блокируют, и распродажа остаётся без живых цен.

Лечение — одна строка `RemoveAllResilienceHandlers()` перед своим handler'ом и тест, который проверяет число handler'ов у клиента (урок 14).

## Практика (C#)

### Шаг 1. Стандарт команды: defaults для всех клиентов

```csharp
builder.Services.ConfigureHttpClientDefaults(http => http
    .AddStandardResilienceHandler()
    .Configure(o => o.Retry.DisableForUnsafeHttpMethods()));
```

**Что заметить:**

- Теперь `DeliveryClient` и `PaymentClient` получили защиту автоматически, а `POST /shipments` больше не повторяется пять раз.
- `DisableForUnsafeHttpMethods` задан в коде, а не в конфиге: это правило безопасности данных, его не должны менять правкой JSON.

### Шаг 2. `PartnerClient`: код + конфиг

Номиналы — в `appsettings`, под именем клиента:

```json
// appsettings.json
"PartnerResilience": {
  "TotalRequestTimeout": { "Timeout": "00:00:08" },
  "AttemptTimeout":      { "Timeout": "00:00:02" },
  "Retry":   { "MaxRetryAttempts": 2, "Delay": "00:00:00.200", "BackoffType": "Exponential", "UseJitter": true },
  "CircuitBreaker": { "MinimumThroughput": 20, "SamplingDuration": "00:00:20", "BreakDuration": "00:00:15" }
}
```

```csharp
builder.Services.AddHttpClient<PartnerClient>(c =>
    {
        c.BaseAddress = new("https://partner.local/");
        c.Timeout = Timeout.InfiniteTimeSpan;
    })
    .AddStandardResilienceHandler()
    .Configure(builder.Configuration.GetSection("PartnerResilience"))
    .Configure(o => o.Retry.DisableForUnsafeHttpMethods());   // код поверх конфига
```

**Что заметить:**

- `MaxRetryAttempts = 2` — это **2 повтора**, то есть 3 попытки всего: 3 × 2 с + паузы ≈ 6,6 с укладываются в 8 с общего бюджета.
- `SamplingDuration = 20 с ≥ 2 × AttemptTimeout = 4 с` — правило валидации соблюдено с запасом. В первой версии урока здесь стояли `Delay = 300 мс` и окно 10 с — это тоже допустимый вариант; в курсе мы держим каноническую конфигурацию из урока 6.
- `c.Timeout = Timeout.InfiniteTimeSpan` — иначе `HttpClient.Timeout` может оборвать операцию раньше, чем retry успеет повторить (урок 6).
- Если в проекте уже есть `ConfigureHttpClientDefaults` из шага 1, этот `AddStandardResilienceHandler()` — **второй** handler. Правильно: либо не вызывать его снова, а только `.Configure(...)` через named options клиента ⚠️, либо начать с `RemoveAllResilienceHandlers()`. Подробнее — шаг 4.

> [!note] Пример в документации
> На странице learn.microsoft.com пример конфигурации биндит секцию `RetryOptions` в `HttpStandardResilienceOptions`, хотя в тексте говорится о `HttpRetryStrategyOptions` — пример внутренне непоследователен. Ориентируйся на то, **какой класс** ты биндишь: структура JSON должна повторять его свойства. Для `HttpStandardResilienceOptions` это `TotalRequestTimeout`, `Retry`, `CircuitBreaker`, `AttemptTimeout`, `RateLimiter` — как в примере выше.

### Шаг 3. Свой pipeline с reload — когда standard не подходит

Квота поставщика требует rate limiter внутри retry (урок 11), поэтому для `PartnerClient` в итоге берём свой pipeline. Номиналы retry — из конфига, с перезагрузкой:

```csharp
builder.Services.Configure<HttpRetryStrategyOptions>("partner-retry",
    builder.Configuration.GetSection("PartnerRetry"));

builder.Services.AddHttpClient<PartnerClient>()
    .AddResilienceHandler("partner", (pipeline, ctx) =>
    {
        ctx.EnableReloads<HttpRetryStrategyOptions>("partner-retry");
        var retry = ctx.GetOptions<HttpRetryStrategyOptions>("partner-retry");

        pipeline.AddTimeout(TimeSpan.FromSeconds(8))
                .AddRetry(retry)
                .AddCircuitBreaker(new HttpCircuitBreakerStrategyOptions { MinimumThroughput = 20 })
                .AddTimeout(TimeSpan.FromSeconds(2));
    })
    .SelectPipelineByAuthority();
```

**Что заметить:**

- Порядок `AddTimeout(8 с) → AddRetry → AddCircuitBreaker → AddTimeout(2 с)` — тот же, что у standard handler'а, только без внешнего rate limiter'а. Клиентский limiter под квоту из урока 11 добавляется между retry и breaker.
- `EnableReloads` — при изменении секции `PartnerRetry` pipeline пересобирается; запросы в полёте доработают со старыми опциями.
- `SelectPipelineByAuthority()` — отдельный экземпляр pipeline (и отдельный breaker) на каждый `host:port`. Если поставщик отдаёт два адреса, сломанный основной не разомкнёт цепь резервному.
- `HttpCircuitBreakerStrategyOptions` по умолчанию имеет окно 30 с — это ≥ 2 × 2 с, правило валидации соблюдено.

### Шаг 4. Defaults для всех + исключение

```csharp
builder.Services.ConfigureHttpClientDefaults(http => http.AddStandardResilienceHandler());

builder.Services.AddHttpClient<CatalogClient>()
    .RemoveAllResilienceHandlers()           // убрать то, что пришло из defaults
    .AddStandardHedgingHandler();

builder.Services.AddHttpClient<PartnerClient>()
    .RemoveAllResilienceHandlers()           // стандарт не подходит: квота поставщика
    .AddResilienceHandler("partner", (pipeline, ctx) => { /* шаг 3 */ });
```

**Что заметить:** `RemoveAllResilienceHandlers()` стоит **до** своего handler'а. Каждое такое место — отступление от стандарта, и рядом должен быть комментарий «почему» и ссылка на ADR.

### Шаг 5. Aspire

Шаблон `ServiceDefaults` делает `ConfigureHttpClientDefaults(http => { http.AddStandardResilienceHandler(); http.AddServiceDiscovery(); })`. Открой `Extensions.cs` в своём `ServiceDefaults`-проекте и найди эту строку **до** того, как добавлять клиентам свои handler'ы.

**Что заметить:** в Aspire-проекте шаг 1 уже сделан за тебя — но без `DisableForUnsafeHttpMethods`. Добавь его в `ServiceDefaults`, иначе все `POST` по умолчанию повторяются.

## Грабли

> [!warning] `HttpClient.Timeout` срезает retry
> **Симптом:** retry «не работает» — после первой медленной попытки операция падает с `TaskCanceledException`. **Почему:** default `HttpClient.Timeout` 100 с не мешает, но если кто-то поставил 10 с, а total timeout handler'а — 30 с, `HttpClient` оборвёт всё раньше, чем retry успеет повторить. **Что делать:** `Timeout.InfiniteTimeSpan` или значение ≥ total timeout (урок 6).

> [!warning] gRPC-клиенты
> **Симптом:** `InvalidOperationException` при старте. **Почему:** `AddStandardResilienceHandler` на `AddGrpcClient` с `Grpc.Net.ClientFactory` ≤ 2.63.0 несовместим. **Что делать:** обновить до 2.64.0+. И помнить, что у gRPC свой retry (service config) — не включай оба, иначе повторы перемножатся.

> [!warning] Application Insights ≤ 2.22.0
> **Симптом:** после добавления resilience пропала вся телеметрия зависимостей. **Почему:** если resilience зарегистрирован **до** `AddApplicationInsightsTelemetry`, старые версии App Insights теряют телеметрию. **Что делать:** обновить до 2.23.0+ или регистрировать App Insights первым.

> [!warning] Два resilience handler'а на клиенте
> **Симптом:** поставщик жалуется на лавину запросов, в логах десятки попыток на одну операцию. **Почему:** defaults + свой handler = вложенные pipeline'ы: 4 × 4 попытки, два breaker'а с разными окнами (раздел 8). **Что делать:** `RemoveAllResilienceHandlers()` перед своим handler'ом и тест на число handler'ов (урок 14).

> [!warning] Defaults как «и так сойдёт»
> **Симптом:** при сбое поставщика запрос висит 30+ секунд, хотя пользователь давно ушёл. **Почему:** значения по умолчанию (total 30 с, attempt 10 с) не знают о твоём бюджете 8 с. **Что делать:** стандартная **схема** — да, стандартные **номиналы** — только после сверки с бюджетом и p99 зависимости.

> [!warning] Номиналы resilience только в коде
> **Симптом:** во время инцидента нужно поднять `BreakDuration`, а для этого — сборка, ревью и деплой на 40 минут. **Почему:** все числа зашиты в `Program.cs`. **Что делать:** номиналы — в конфигурации с reload, правила безопасности (`DisableForUnsafeHttpMethods`, предикаты) — в коде.

## 💡 Архитектор-угол

Политика для команды: **standard handler по умолчанию через `ConfigureHttpClientDefaults`, с `DisableForUnsafeHttpMethods`**; отступление (свой pipeline, hedging, квоты) — только с комментарием «почему» и строкой в ADR. Конфиг resilience — в `appsettings` под именем клиента, чтобы при инциденте менять значения без деплоя (dynamic reload).

Это решение архитектора, а не разработчика по двум причинам. Во-первых, resilience — **свойство системы**, а не одного клиента: два несогласованных handler'а или один забытый `POST`-retry превращают локальную ошибку в инцидент с партнёром (наш ключ блокируют, распродажа без цен). Во-вторых, стандарт снижает стоимость ревью: вместо вопроса «правильно ли настроен этот клиент» ревьюер задаёт вопрос «почему здесь отступление от стандарта» — и ответ должен быть в ADR.

## Самопроверка

> [!question]- Перечисли стратегии standard handler снаружи внутрь с defaults.
> Rate limiter (1000 / очередь 0) → total timeout 30 с → retry 3, exponential, jitter, 2 с → circuit breaker 10% / 100 / 30 с / 5 с → attempt timeout 10 с.

> [!question]- Почему circuit breaker стоит внутри retry, а attempt timeout — внутри breaker'а?
> Breaker внутри retry видит каждую попытку отдельно и, когда разомкнут, сразу отказывает повтору вместо долгого ожидания. Attempt timeout самый внутренний, чтобы обрывать одну зависшую попытку и оставлять общему бюджету время на следующий повтор; сработавший таймаут попытки (`TimeoutRejectedException`) засчитывается breaker'ом как сбой.

> [!question]- Что делает `DisableForUnsafeHttpMethods` и почему его ставят в коде, а не в конфиге?
> Отключает retry для POST, PATCH, PUT, DELETE, CONNECT. Это правило защиты от дублей данных (второй заказ у поставщика), его нельзя случайно выключить правкой JSON, поэтому оно в коде поверх конфигурации.

> [!question]- Как поставить hedging на клиент, если defaults уже добавили standard handler?
> `RemoveAllResilienceHandlers()`, затем `AddStandardHedgingHandler()`. Иначе hedging-handler окажется внутри standard handler'а, и pipeline'ы будут вложены.

> [!question]- Какие два правила валидации опций нарушают чаще всего и что будет при нарушении?
> Attempt timeout ≤ total timeout и `SamplingDuration ≥ 2 × AttemptTimeout`. При нарушении — `OptionsValidationException` при первом создании клиента, а не тихое неправильное поведение.

> [!question]- Когда standard handler недостаточен и нужен свой pipeline? Приведи пример из ShopApi.
> Квота партнёра (limiter должен быть внутри retry — PartnerApi с лимитом 100 запросов в секунду), fallback (цена из кэша), нестандартный порядок стратегий, предикаты по телу ответа.

> [!question]- Почему в Aspire-проекте опасно просто добавить `AddResilienceHandler` к клиенту?
> `ServiceDefaults` уже повесил standard handler на все клиенты через `ConfigureHttpClientDefaults`. Свой handler станет вторым: повторы перемножатся (4 × 4), появятся два breaker'а. Нужно `RemoveAllResilienceHandlers()`.

> [!question]- Какие известные проблемы совместимости описаны в документации?
> `Grpc.Net.ClientFactory` ≤ 2.63.0 (нужна 2.64.0+) и Application Insights ≤ 2.22.0 при регистрации после resilience (теряется телеметрия).

## Задание

- [ ] **1.** Перевести ShopApi на standard handler с настройкой из `appsettings` и проверить reload при изменении файла.

> [!info] Как делать задание 1
> **Зачем.** Увидеть, что стандарт «из коробки» плюс номиналы в конфиге заменяет три самописных pipeline'а, и что номинал можно поменять без перезапуска.
>
> **Как это выглядит на реальных проектах.** В `Program.cs` — одна строка `ConfigureHttpClientDefaults`, в `appsettings.json` — секции `<ClientName>Resilience`, в `appsettings.Production.json` — переопределения под прод. Во время инцидента дежурный меняет значение в App Configuration, а не выкатывает сборку.
>
> **Как делать.**
> 1. В лаборатории `HttpLab` добавь `ConfigureHttpClientDefaults` с `AddStandardResilienceHandler()` и `DisableForUnsafeHttpMethods()` (шаг 1).
> 2. Для `PartnerClient` вынеси номиналы в секцию `PartnerResilience` (шаг 2).
> 3. Запусти нагрузку на `GET /products/{id}` с PartnerApi `?fail=0.3`. Посмотри в логах/метриках, сколько попыток делается.
> 4. Не останавливая приложение, поменяй `MaxRetryAttempts` с 2 на 0 и сохрани файл. Убедись, что повторы прекратились.
> 5. Запиши наблюдения в `lab/13-standard-handler.md`.
>
> **Шаблон** `lab/13-standard-handler.md`:
>
> ```markdown
> ## Клиенты и их resilience
> | Клиент | Handler | Отступление от стандарта | Почему |
> |---|---|---|---|
> | PartnerClient | standard + конфиг | номиналы 8 с / 2 с | бюджет поставщика |
> | ... | | | |
>
> ## Reload
> - До: MaxRetryAttempts=2, попыток на запрос: ...
> - После правки файла (без перезапуска): ...
> ```
>
> **Готово, когда:** у всех клиентов ровно один resilience handler; номиналы `PartnerClient` читаются из конфига; ты видел, как изменение файла меняет поведение без перезапуска; `POST /items` не повторяется.
>
> **Время:** 45 мин.

- [ ] **2.** Специально нарушить правило «sampling ≥ 2 × attempt» и посмотреть на ошибку валидации.

> [!info] Как делать задание 2
> **Зачем.** Ошибку валидации полезно один раз увидеть в спокойной обстановке, чтобы во время инцидента (когда «быстро поднимем attempt timeout») сразу понять, что произошло.
>
> **Как это выглядит на реальных проектах.** Изменения номиналов resilience проходят через тот же конфиг, что и в проде; integration-тест, создающий все клиенты, ловит невалидную комбинацию ещё в CI.
>
> **Как делать.**
> 1. В `PartnerResilience` поставь `AttemptTimeout = 00:00:12` при `SamplingDuration = 00:00:20`.
> 2. Запусти приложение и вызови любой эндпоинт, использующий `PartnerClient`.
> 3. Прочитай `OptionsValidationException`: какое правило нарушено, какое имя у named options клиента.
> 4. Нарушь второе правило: attempt timeout больше total timeout. Сравни сообщения.
> 5. Напиши тест, который просто резолвит все HTTP-клиенты из DI — он должен падать на невалидной конфигурации.
>
> **Начало теста:**
>
> ```csharp
> [Fact]
> public void All_http_clients_have_valid_resilience_options()
> {
>     var sp = BuildServicesFromAppSettings();   // та же регистрация, что в Program.cs
>     _ = sp.GetRequiredService<PartnerClient>();
>     _ = sp.GetRequiredService<DeliveryClient>();
>     // ...
> }
> ```
>
> **Готово, когда:** ты видел обе ошибки валидации и можешь объяснить их словами; тест резолвинга клиентов есть и краснеет на невалидном конфиге.
>
> **Время:** 30 мин.

- [ ] **3.** Посмотреть, что генерирует Aspire ServiceDefaults в шаблоне, и где там resilience.

> [!info] Как делать задание 3
> **Зачем.** Убедиться своими глазами, что в Aspire-проектах standard handler уже есть у всех клиентов, — главный источник «двойного handler'а».
>
> **Как это выглядит на реальных проектах.** `ServiceDefaults` — общий проект, который подключают все сервисы. Командные правила resilience (например, `DisableForUnsafeHttpMethods`) правильно добавлять именно туда.
>
> **Как делать.**
> 1. Создай пустой проект из шаблона Aspire (`dotnet new aspire-starter`) или открой `ServiceDefaults` в своей лаборатории.
> 2. Найди `ConfigureHttpClientDefaults` в `Extensions.cs`.
> 3. Добавь туда `DisableForUnsafeHttpMethods()`.
> 4. Добавь к одному клиенту свой `AddResilienceHandler` **без** `RemoveAllResilienceHandlers()` и с PartnerApi `?fail=1` посчитай число реальных попыток на одну операцию. Затем добавь `RemoveAllResilienceHandlers()` и посчитай снова.
>
> **Готово, когда:** ты нашёл строку с resilience в `ServiceDefaults`; видел на цифрах разницу между «два handler'а» и «один»; в `ServiceDefaults` добавлен запрет повторов небезопасных методов.
>
> **Время:** 30 мин.

- [ ] **4.** Записать политику resilience команды в ADR.

> [!info] Как делать задание 4
> **Зачем.** Стандарт работает, только если он записан: новый разработчик должен за минуту понять, что «по умолчанию — standard handler», а каждое отступление — с причиной.
>
> **Как это выглядит на реальных проектах.** Короткий ADR в `docs/architecture/adr/`, ссылка на него — в комментариях у каждого `RemoveAllResilienceHandlers()`. Этот ADR пригодится в итоговом практикуме (урок 16).
>
> **Шаблон** `docs/architecture/adr/000N-http-resilience-policy.md`:
>
> ```markdown
> # ADR-000N: Политика resilience для HTTP-клиентов
>
> **Статус:** принято · **Дата:** ...
>
> ## Контекст
> Три HTTP-клиента настроены по-разному; повтор POST создаёт дубли у партнёров; нет единых номиналов.
>
> ## Решение
> - По умолчанию: AddStandardResilienceHandler через ConfigureHttpClientDefaults + DisableForUnsafeHttpMethods.
> - Номиналы — в appsettings под именем клиента, с reload.
> - Отступления (свой pipeline, hedging) — только с RemoveAllResilienceHandlers и ссылкой на этот ADR.
>
> ## Отступления
> | Клиент | Что вместо стандарта | Причина |
> |---|---|---|
> | PartnerClient | свой pipeline с limiter внутри retry | квота 100 req/s |
>
> ## Последствия
> - Плюсы: ...
> - Минусы: ...
> ```
>
> **Готово, когда:** в ADR есть правило по умолчанию, список отступлений с причинами и правило «номиналы в конфиге, безопасность в коде»; каждое `RemoveAllResilienceHandlers()` в коде ссылается на ADR.
>
> **Время:** 30 мин.
