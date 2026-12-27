[[10 — Polly v8 — Resilience Pipeline|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Chaos Engineering]]

# Урок 11 — Microsoft.Extensions.Resilience и Http.Resilience

> [!summary] Коротко
> В уроке 10 мы своими руками собрали pipeline для вызова PaymentApi: fallback, общий timeout, retry, breaker, limiter, timeout попытки. Это хорошо для понимания, но в реальном Shop таких вызовов десятки: Orders ходит в Payments, Inventory, Recommendations, Payments — к провайдеру оплаты, Notifications — к почтовому сервису. Если каждый разработчик собирает pipeline сам, через месяц у каждого клиента свои настройки, а у половины их нет вовсе.
>
> Microsoft не стала писать свою библиотеку устойчивости. Она построила **над Polly v8** удобную обвязку для мира `Microsoft.Extensions.*`:
> - pipelines регистрируются в **DI** и берутся по имени;
> - настройки читаются из **`appsettings.json`** и меняются без перезапуска;
> - метрики и логи Polly обогащаются полезными тегами.
>
> Главное — пакет **`Microsoft.Extensions.Http.Resilience`**: одна строка `AddStandardResilienceHandler()` даёт `HttpClient` готовый pipeline из пяти стратегий с разумными значениями по умолчанию. Для HTTP в .NET 8+ это рекомендуемый путь; старый пакет `Microsoft.Extensions.Http.Polly` устарел.
>
> Значения по умолчанию рассчитаны на «типичный» сервис, а не на твой. Поэтому урок учит не только подключать стандартный handler, но и **ужимать** его под бюджет времени из урока 2.

## Цель

После урока ты сможешь:

1. Объяснить, что делает `AddStandardResilienceHandler()` и в каком порядке стоят его пять стратегий.
2. Настроить стандартный handler под бюджет времени своей цепочки — в коде и через `appsettings.json` с перезагрузкой на лету.
3. Отключить повтор небезопасных методов (`POST`) там, где нет idempotency key.
4. Собрать свой pipeline для `HttpClient` и для не-HTTP зависимостей (Redis, SQL, SDK) и получать его из DI.
5. Понять, когда нужен стандартный **hedging** handler вместо обычного.
6. Подключить метрики Polly к OpenTelemetry и найти на дашборде повторы и открытия breaker'а.
7. Задать «базовую линию» устойчивости для всех клиентов всех сервисов одной строкой — и понимать, где её переопределять.

## Где мы в курсе и зачем этот урок

Вспомним, что уже есть.

- **Урок 1.** Чёрная пятница: провайдер оплаты стал отвечать по 30 секунд, PaymentApi повис, а за ним OrderApi — потому что `HttpClient` по умолчанию ждёт 100 секунд, и запросы копились тысячами.
- **Уроки 2–9.** Мы разобрали каждую защиту по отдельности: timeout и бюджет (SLO 3 с на оформление заказа, 2,5 с на оплату), retry с backoff и jitter, idempotency key, circuit breaker, bulkhead, hedging, fallback «оплата отложена — 202».
- **Урок 10.** Собрали всё это в один `ResiliencePipeline` в правильном порядке и научились тестировать порядок.

Осталась проблема **масштаба и единообразия**. В уроке 10 pipeline создавался вручную в статическом классе `PaymentPipeline`. Теперь представь разбор после Чёрной пятницы по всем сервисам Shop:

- в OrderApi клиент к PaymentApi защищён (урок 10), а клиент к Recommendations — нет: `HttpClient.Timeout` = 100 с;
- в InventoryApi кто-то написал ручной цикл `for (var i = 0; i < 5; i++)` без пауз — retry storm в миниатюре;
- в PaymentApi клиент к провайдеру использует старый `AddTransientHttpErrorPolicy` из Polly v7;
- метрики устойчивости есть только у одного клиента, и то с самодельными именами.

Нужно: один стандартный способ подключения, единые настройки по умолчанию для всех, конфигурация без пересборки и общая телеметрия. Это и даёт `Microsoft.Extensions.Resilience`.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Клиент OrderApi → PaymentApi на стандартном handler'е с настройками из `appsettings.json` | Урок 12: поверх него добавим chaos-handler; урок 14: итоговая лаборатория |
| `PaymentClient` с fallback «оплата отложена» вне handler'а | Урок 12: integration-тест «при хаосе `/orders` отвечает 202»; урок 13: метрика `orders.degraded_responses` |
| `DisableForUnsafeHttpMethods()` | Урок 14: защита от двойного списания в итоговом сценарии |
| Не-HTTP pipeline (Redis) через DI | Урок 14: устойчивость корзины |
| Meter `Polly` в OpenTelemetry | Урок 12: наблюдение за экспериментами; урок 13: дашборд и алерты |
| Базовая линия `ConfigureHttpClientDefaults` | Урок 14: ADR о стандартах устойчивости для всех сервисов |

## Термины

Каждый термин — с примером из Shop.

- **`Microsoft.Extensions.Resilience`** — пакет, который встраивает Polly в DI и телеметрию .NET. Например, позволяет зарегистрировать pipeline для Redis корзины под именем `"redis"` и получить его в любом классе через конструктор. Добавляет «обогатитель» метрик `AddResilienceEnricher()`.
- **`Microsoft.Extensions.Http.Resilience`** — пакет устойчивости для `IHttpClientFactory`: вешает pipeline на `HttpClient` как обработчик запросов. Именно через него клиент OrderApi → PaymentApi получает retry, breaker и таймауты.
- **`IHttpClientFactory`** — фабрика `HttpClient`, которую ты регистрируешь через `AddHttpClient<PaymentClient>()`. Она управляет пулом соединений и позволяет навешивать на клиента цепочку обработчиков (`DelegatingHandler`). Resilience-handler — один из таких обработчиков.
- **Standard resilience handler** — готовый pipeline из пяти стратегий: rate limiter → общий timeout → retry → circuit breaker → timeout попытки. Подключается одной строкой `AddStandardResilienceHandler()`.
- **Standard hedging handler** — готовый pipeline для **hedging** (урок 8): если ответ задерживается, параллельно отправляется запасной запрос, возможно на другой endpoint. Внутри у каждого endpoint свои breaker, timeout и limiter. В Shop — кандидат для чтения каталога из двух регионов.
- **Custom resilience handler** — свой pipeline на клиенте: `AddResilienceHandler("name", builder => ...)`. Например, для Recommendations: только короткий timeout и breaker, без retry — рекомендации не стоят повторов.
- **`ResiliencePipelineProvider<TKey>`** — «справочник» pipelines в DI: по ключу (`"redis"`) выдаёт готовый pipeline. Pipeline создаётся один раз и переиспользуется — в нём живёт состояние breaker'а.
- **Hot reload опций** — изменение настроек в `appsettings.json` (или в Azure App Configuration) подхватывается без перезапуска сервиса. На Чёрной пятнице это значит: можно ужать таймаут к PaymentApi за минуту, не выкатывая релиз.
- **Enricher (обогатитель телеметрии)** — добавляет к метрикам Polly теги вроде типа ошибки и имени зависимости, чтобы на дашборде было видно не просто «был retry», а «retry к PaymentApi из-за 503».
- **Базовая линия (baseline)** — минимальная защита, которая включена у **всех** клиентов по умолчанию, пока кто-то сознательно не настроил иначе. В .NET это `ConfigureHttpClientDefaults(...)`.

## Теория

### 1. Проблема: каждый пишет устойчивость по-своему

Вот как выглядел код клиентов в Shop до этого урока — три сервиса, три стиля:

```csharp
// OrderApi → Recommendations: защиты нет, HttpClient.Timeout по умолчанию 100 с
builder.Services.AddHttpClient<RecommendationsClient>();

// InventoryApi → склад поставщика: ручной цикл без пауз
for (var i = 0; i < 5; i++)
{
    try { return await http.GetFromJsonAsync<Stock>(url, ct); }
    catch (HttpRequestException) { /* и сразу снова */ }
}

// PaymentApi → провайдер оплаты: Polly v7, устаревший пакет
builder.Services.AddHttpClient<ProviderClient>()
    .AddTransientHttpErrorPolicy(p => p.WaitAndRetryAsync(3, i => TimeSpan.FromSeconds(i)));
```

Каждый вариант по отдельности «работает». Вместе это значит:

- **нет минимального уровня:** один забытый клиент (Recommendations) способен повторить каскад из урока 1;
- **нет общего языка:** чтобы понять, как ведёт себя Shop при отказе, надо прочитать код каждого клиента;
- **нет общих метрик:** ручной цикл ничего не публикует, и retry storm в InventoryApi никто не увидит;
- **нет быстрой реакции:** чтобы поменять число повторов, нужен релиз.

### 2. Аналогия: типовой электрощит

Когда строят дом, электрик не изобретает автомат для каждой розетки. Он ставит **типовой щит**: вводной автомат на весь дом, автомат на каждую линию, УЗО. Значения у автоматов стандартные (16 А на розетки), но для линии духовки ставят 25 А — сознательно.

`AddStandardResilienceHandler()` — это типовой щит для каждого `HttpClient`:

- **rate limiter** — вводной автомат: не больше N одновременных запросов через клиента;
- **total timeout** — общий предохранитель на всю операцию с повторами;
- **retry** — автоматическое повторное включение после короткого скачка;
- **circuit breaker** — если линия «коротит» раз за разом, её отключают на время;
- **attempt timeout** — предохранитель на одну попытку.

Стандартные значения подходят «типичной квартире». Для «духовки» — критичного PaymentApi с жёстким бюджетом — ты их меняешь. А `ConfigureHttpClientDefaults` — это правило «в каждом доме района ставится типовой щит»: базовая линия для всех клиентов всех сервисов.

### 3. Что внутри `AddStandardResilienceHandler()`

```mermaid
flowchart LR
    Req([HttpRequestMessage]) --> RL["1. Rate limiter<br/>concurrency 1000, queue 0"] --> TT["2. Total timeout<br/>30 c"] --> R["3. Retry<br/>3 раза, exponential + jitter,<br/>base 2 c"] --> CB["4. Circuit breaker<br/>10% ошибок, ≥100 вызовов,<br/>окно 30 c, пауза 5 c"] --> AT["5. Attempt timeout<br/>10 c"] --> H([SocketsHttpHandler])
```

Читай слева направо, снаружи внутрь — как в уроке 10. Запрос проходит пять «колец», последнее — ближе всего к сети.

Разберём, почему порядок именно такой, на запросе OrderApi → PaymentApi:

1. **Rate limiter снаружи.** Если уже 1000 запросов к PaymentApi «в полёте», новый сразу получает отказ, не занимая ни таймаутов, ни повторов. Это bulkhead из урока 7: одна зависимость не съест все ресурсы OrderApi.
2. **Total timeout** охватывает всё внутри — все попытки и паузы между ними. Это бюджет из урока 2: «на оплату не больше X, как бы ни шли повторы».
3. **Retry** повторяет попытку целиком — сквозь breaker и attempt timeout.
4. **Circuit breaker** стоит **внутри** retry, поэтому видит **каждую** попытку. Если PaymentApi лежит, breaker откроется после серии попыток, и следующие повторы получат мгновенный отказ, а не будут ждать.
5. **Attempt timeout** ограничивает одну попытку. Если попытка зависла, она обрывается, а retry и breaker видят это как `TimeoutRejectedException`.

Что ещё важно знать о стандартном handler'е:

- **Какие ошибки он считает временными.** Retry и breaker по умолчанию реагируют на `HttpRequestException` (сеть), `TimeoutRejectedException` (сработал таймаут попытки) и коды **408, 429, 5xx**. А 400, 401, 404 — нет: повтор не исправит неверный запрос (урок 3).
- **`Retry-After`.** Если PaymentApi ответил 429 или 503 с заголовком `Retry-After: 2`, retry подождёт именно 2 секунды, а не свою паузу (`ShouldRetryAfterHeader`, по умолчанию включено). Сервер сам говорит, когда приходить, — это вежливо и снижает риск retry storm.
- **Проверка настроек при старте.** Handler проверяет, что настройки не противоречат друг другу: окно breaker'а (`SamplingDuration`) должно быть **не меньше двух таймаутов попытки**, а общий timeout — больше таймаута попытки. Если нарушишь, сервис упадёт при запуске с понятной ошибкой. Это защита от конфигурации, которая «выглядит нормально», но не может работать: breaker с окном короче одной попытки никогда не наберёт статистику.
- **Повтор того же запроса.** `HttpClient` запрещает отправлять один `HttpRequestMessage` дважды, но это ограничение не мешает handler'у: повтор происходит внутри цепочки обработчиков. ⚠️ Осторожно с телом-потоком (`StreamContent`) — второй раз его может быть нечего читать; для повторяемых запросов используй буферизованный контент (JSON, `StringContent`). Hedging handler, который шлёт запросы параллельно, клонирует сообщение.

> [!note] Дефолты — для типичного сервиса, не для твоего
> 30 с общего таймаута и 10 с на попытку — очень много для внутреннего API с p99 = 400 мс. На Чёрной пятнице это означает: при зависшем провайдере каждый запрос к PaymentApi держит ресурсы OrderApi до 30 секунд — почти как те 100 секунд из урока 1. Почти всегда значения нужно ужать по [[02 — Timeout и Timeout Budget|timeout budget]].

### 4. Ужимаем стандартный handler под бюджет Shop

Возьмём расчёт из урока 2 — тот же, что лёг в pipeline урока 10. Покупателю обещано (SLO): оформление заказа — не дольше **3 секунд**. Этот бюджет делится по цепочке:

- **Gateway** отвечает пользователю не позже **2,8 с** (0,2 с — запас на сеть и собственную работу);
- **OrderApi** со своей логикой съедает ещё немного, и на вызов PaymentApi **со всеми повторами** остаётся **2,5 с** — это и есть общий timeout (`TotalRequestTimeout`) клиента к PaymentApi.

Внутри этих 2,5 с:

- **Таймаут попытки 700 мс.** PaymentApi в норме отвечает за 50 мс (p50) и 400 мс (p99). 700 мс — запас над p99: здоровые запросы не обрываются, а зависшие обрываются быстро.
- **Повторов 2, паузы 100 и 200 мс** — экспоненциальный рост с jitter (урок 4). Худший случай: 3 попытки × 700 мс + 100 + 200 мс = **2,4 с ≤ 2,5 с**. Последняя попытка успевает закончиться до того, как OrderApi сдастся. Четвёртая уже не поместилась бы — поэтому повторов именно два.
- **Breaker:** порог 50% ошибок, окно 10 с (≥ 2 × 700 мс — проверка при старте пройдёт), минимум 20 вызовов, пауза в открытом состоянии 15 с. На 200 RPS 20 вызовов набираются за доли секунды, а 50% — это уже явная авария, а не случайные сбои. 15 с паузы дают зависимости отдышаться, прежде чем breaker пустит пробный запрос.
- **Limiter 20 одновременных запросов + очередь 10 — на один под** (урок 7). По закону Литтла (урок 1): 200 RPS на под × 0,05 с ≈ 10 запросов в полёте в норме. 20 — двойной запас, очередь 10 сглаживает короткие всплески. В Чёрную пятницу (1 000 RPS) OrderApi масштабируется до 5 подов, и на каждый приходятся те же ~200 RPS — лимит остаётся верным. Если подов меньше, лимит пересчитывают.

Эти цифры и будут в Практике. Обрати внимание: стандартный handler по умолчанию даёт 30 с / 10 с / 3 повтора с базой 2 с — в 10 раз больше нашего бюджета.

### 5. `POST` и повторы: почему по умолчанию опасно

Стандартный handler по умолчанию повторяет **любые** методы, включая `POST`. Для `GET /catalog` это безопасно. А для `POST /payments`?

Представь: OrderApi отправил «спиши 100 €», PaymentApi списал деньги у провайдера, но ответ потерялся по дороге (таймаут попытки на 701-й миллисекунде). Retry отправляет запрос снова — и PaymentApi списывает ещё 100 €. Покупатель видит две оплаты.

Есть два правильных выхода:

1. **Сделать операцию идемпотентной** — передавать `Idempotency-Key` (урок 5), и тогда PaymentApi на повтор с тем же ключом вернёт результат первой попытки, не списывая снова. Тогда повтор `POST` безопасен. **Так в Shop и сделано:** с урока 5 клиент к PaymentApi отправляет ключ `order-{id}-pay`, один на все попытки, поэтому для него повторы `POST` оставляем включёнными.
2. **Если ключа нет — запретить повтор небезопасных методов.** В Shop это, например, клиент к почтовому провайдеру в Notifications: его `POST /send` ключа не принимает, и повтор отправит письмо дважды.

```csharp
o.Retry.DisableForUnsafeHttpMethods();   // не ретраить POST, PATCH, PUT, DELETE, CONNECT
// или точечно: o.Retry.DisableFor(HttpMethod.Post, HttpMethod.Patch);
```

Строгость `PUT` и `DELETE` тут осторожная: по спецификации HTTP они идемпотентны, но на практике многие API реализуют их не идемпотентно, поэтому метод выключает и их.

### 6. Где теперь живёт fallback

В уроке 10 первым кольцом pipeline был **fallback**: если breaker открыт или истёк общий таймаут, клиент возвращал `202 Accepted` — «заказ принят, оплату проведём позже». В стандартном handler'е **fallback'а нет**: handler отвечает за транспорт, а не за бизнес-решение «что показать покупателю».

И это правильно. «Отложить оплату» — решение продукта (урок 9), а не HTTP-клиента. Поэтому fallback переезжает на уровень выше — в типизированный клиент `PaymentClient`, который возвращает не `HttpResponseMessage`, а результат на языке Shop: «оплачено», «отклонено», «отложено». Код — в шаге 3 Практики.

### 7. Стандартный hedging handler

`AddStandardHedgingHandler()` — для **чтений**, где важна хвостовая задержка (p99) и есть несколько копий сервиса — например, каталог Shop развёрнут в двух регионах.

Как он устроен:

- **снаружи — hedging** (урок 8): если основной запрос не ответил за N мс, отправляется запасной;
- **внутри — отдельные** breaker, timeout и rate limiter **на каждый endpoint** (`SelectPipelineByAuthority()`). Если регион А лёг, его breaker откроется, а регион Б продолжит работать со своим, закрытым;
- **маршрутизация:** `ConfigureOrderedGroups` — сначала основной регион, потом резервный; `ConfigureWeightedGroups` — распределение по весам (A/B, канареечный трафик).

Hedging — только для **идемпотентных** операций: запасной запрос — это осознанный дубль. Для `POST /payments` hedging недопустим.

### 8. Свои pipelines в DI — не только для HTTP

Устойчивость нужна не только `HttpClient`. Корзина Shop хранится в Redis, PaymentApi пишет в Postgres, Notifications зовёт SDK почтового провайдера. Для них — `AddResiliencePipeline("key", ...)` (пакет `Polly.Extensions`, его подтягивает `Microsoft.Extensions.Resilience`).

Зачем DI, если можно собрать pipeline в статическом классе, как в уроке 10?

- **Один экземпляр на приложение.** Состояние breaker'а должно быть общим: если каждый запрос создаёт свой pipeline, breaker никогда не откроется.
- **Телеметрия из коробки.** Pipeline, зарегистрированный в DI, автоматически получает имя и публикует метрики в meter `Polly`.
- **Конфигурация и перезагрузка.** Опции можно связать с `appsettings.json`.

### 9. Телеметрия: что публикует Polly

Устойчивость прячет сбои (урок 13 разберёт это подробно): retry «починил» ошибку, и пользователь видит 200. Чтобы знать, что происходит, Polly публикует метрики через meter **`Polly`** ⚠️ (имена сверяй с документацией своей версии):

- `resilience.polly.strategy.events` — счётчик событий: повтор, открытие breaker'а, срабатывание таймаута, hedging, fallback;
- `resilience.polly.strategy.attempt.duration` — длительность каждой попытки;
- `resilience.polly.pipeline.duration` — длительность всей операции через pipeline.

Теги: `pipeline.name`, `pipeline.instance`, `strategy.name`, `event.name`, `operation.key`. `AddResilienceEnricher()` добавляет `error.type` и `request.name` / `request.dependency.name`. Плюс каждое событие пишется в лог через `ILogger`.

На практике это значит: на дашборде можно построить график «повторы к PaymentApi по причинам» и увидеть начало retry storm до того, как он положит PaymentApi.

### 10. Сводная таблица: что выбрать

Теперь, когда каждый инструмент объяснён, их можно сравнить. Колонка «Когда» — ситуация в Shop, колонка «Чего нет» — о чём придётся позаботиться самому.

| Инструмент | Когда | Пример в Shop | Чего нет |
|---|---|---|---|
| `AddStandardResilienceHandler()` | Любой HTTP-клиент по умолчанию | OrderApi → PaymentApi, InventoryApi | Fallback, idempotency — это уровень выше |
| `AddStandardHedgingHandler()` | Идемпотентные чтения, важен p99, есть несколько endpoint | Чтение каталога из двух регионов | Нельзя для записи |
| `AddResilienceHandler(...)` | Нужен особый набор стратегий для HTTP | Recommendations: короткий timeout + breaker, без retry | Значения по умолчанию — всё задаёшь сам |
| `AddResiliencePipeline(...)` | Не-HTTP зависимости | Redis корзины, Postgres, SDK почты | Интеграции с `HttpClient` |
| `ConfigureHttpClientDefaults(...)` | Базовая линия для всех клиентов | Все сервисы Shop через общий `ServiceDefaults` | Учёта специфики конкретной зависимости |

## Практика (C#)

Переводим клиентов Shop на стандартные механизмы. Порядок: стандартный handler с настройками → те же настройки из конфигурации → fallback в `PaymentClient` → свой pipeline для Recommendations → Redis через DI → метрики.

### Шаг 1. HTTP: стандартный handler + настройка

```csharp
// dotnet add package Microsoft.Extensions.Http.Resilience
builder.Services.AddHttpClient<PaymentClient>(c =>
    {
        c.BaseAddress = new("https://payments.internal");
        c.Timeout = Timeout.InfiniteTimeSpan;            // таймаутами управляет pipeline
    })
    .AddStandardResilienceHandler(o =>
    {
        o.TotalRequestTimeout.Timeout = TimeSpan.FromMilliseconds(2500);   // SLO 3 с → gateway 2,8 с → оплата 2,5 с
        o.AttemptTimeout.Timeout      = TimeSpan.FromMilliseconds(700);    // запас над p99 = 400 мс
        o.Retry.MaxRetryAttempts      = 2;
        o.Retry.Delay                 = TimeSpan.FromMilliseconds(100);    // exponential + jitter: ~100, ~200 мс
        o.CircuitBreaker.SamplingDuration  = TimeSpan.FromSeconds(10);     // ≥ 2 × attempt timeout
        o.CircuitBreaker.MinimumThroughput = 20;
        o.CircuitBreaker.FailureRatio      = 0.5;
        o.CircuitBreaker.BreakDuration     = TimeSpan.FromSeconds(15);
        o.RateLimiter.DefaultRateLimiterOptions.PermitLimit = 20;          // на под; Литтл: ~10 в полёте × 2
        o.RateLimiter.DefaultRateLimiterOptions.QueueLimit  = 10;
        // POST повторяем: PaymentClient шлёт Idempotency-Key order-{id}-pay (урок 5)
    });
```

**Что заметить:**

- **`c.Timeout = Timeout.InfiniteTimeSpan`.** У `HttpClient` есть свой таймаут — 100 с по умолчанию, и он действует **поверх** всего pipeline. Если оставить его, получится два несогласованных таймаута. Отключаем его и отдаём управление временем pipeline'у.
- **Каждое число объяснено** в разделе 4 теории. Если в ревью кода видишь `AttemptTimeout = 10 с` без комментария — спроси, откуда цифра.
- **`DisableForUnsafeHttpMethods()` здесь нет — сознательно.** `PaymentClient` отправляет `Idempotency-Key` (шаг 3), поэтому повтор `POST` не спишет деньги дважды. Для клиентов без ключа (почтовый провайдер) строку ставят обязательно — см. задание 2.
- **Числа совпадают с pipeline урока 10.** Мы не меняем поведение, а переносим его на стандартный механизм — поэтому сравнить «до» и «после» легко.

### Шаг 2. Те же значения — из конфигурации, с перезагрузкой

```csharp
.AddStandardResilienceHandler()
.Configure(builder.Configuration.GetSection("Resilience:Payments"));
```

```json
{ "Resilience": { "Payments": {
    "TotalRequestTimeout": { "Timeout": "00:00:02.500" },
    "AttemptTimeout":      { "Timeout": "00:00:00.700" },
    "Retry":          { "MaxRetryAttempts": 2, "Delay": "00:00:00.100" },
    "CircuitBreaker": { "FailureRatio": 0.5, "MinimumThroughput": 20, "SamplingDuration": "00:00:10", "BreakDuration": "00:00:15" },
    "RateLimiter":    { "DefaultRateLimiterOptions": { "PermitLimit": 20, "QueueLimit": 10 } }
} } }
```

**Что заметить:**

- Имена в JSON повторяют свойства опций (`TotalRequestTimeout.Timeout`, `Retry.MaxRetryAttempts`), поэтому их легко сверить с кодом шага 1.
- **Перезагрузка на лету.** Поменял `MaxRetryAttempts` в файле (или в Azure App Configuration) — новые запросы пойдут с новым значением, без перезапуска. На Чёрной пятнице это реальный рычаг: «провайдер тормозит — снижаем повторы до 1, чтобы не добивать его», за минуту и без релиза.
- **Проверка при старте** (раздел 3) работает и для конфигурации: если кто-то в `appsettings.Production.json` поставит `SamplingDuration` меньше двух таймаутов попытки, сервис не стартует. Лучше упасть при деплое, чем молча работать с неработающим breaker'ом.

### Шаг 3. Fallback «оплата отложена» — в `PaymentClient`

```csharp
public enum PaymentStatus { Captured, Declined, Deferred }

public sealed class PaymentClient(HttpClient http, IDeferredPayments deferred, ILogger<PaymentClient> log)
{
    public async Task<PaymentStatus> ChargeAsync(ChargeRequest request, CancellationToken ct)
    {
        try
        {
            using var msg = new HttpRequestMessage(HttpMethod.Post, "/payments") { Content = JsonContent.Create(request) };
            msg.Headers.Add("Idempotency-Key", $"order-{request.OrderId}-pay");   // урок 5: один ключ на все попытки
            using var response = await http.SendAsync(msg, ct);
            if (response.IsSuccessStatusCode) return PaymentStatus.Captured;
            if ((int)response.StatusCode is >= 400 and < 500) return PaymentStatus.Declined;
            return await DeferAsync("status " + (int)response.StatusCode);   // 5xx после всех повторов
        }
        catch (BrokenCircuitException) { return await DeferAsync("circuit open"); }
        catch (TimeoutRejectedException) { return await DeferAsync("timeout"); }
        catch (RateLimiterRejectedException) { return await DeferAsync("rate limited"); }
        catch (HttpRequestException ex) { return await DeferAsync(ex.Message); }

        async Task<PaymentStatus> DeferAsync(string reason)
        {
            // Не «делаем вид»: реально ставим платёж в надёжную очередь (outbox), как в уроке 10.
            // Отложенная попытка уйдёт с тем же ключом order-{id}-pay.
            await deferred.EnqueueAsync(request, CancellationToken.None);
            log.LogWarning("Payment for order {OrderId} deferred: {Reason}", request.OrderId, reason);
            return PaymentStatus.Deferred;   // эндпоинт ответит 202
        }
    }
}
```

**Что заметить:**

- **Handler отвечает за транспорт, клиент — за смысл.** Стандартный handler повторил, оборвал, открыл breaker. А что это значит для Shop — решает `PaymentClient`: «отложить оплату» вместо 500 для покупателя. Логика та же, что у fallback в pipeline урока 10, просто живёт на уровень выше.
- **Отложить — значит записать.** 202 без постановки платежа в `IDeferredPayments` (outbox) был бы «тихим обманом» из урока 9. `CancellationToken.None` — потому что запись в очередь должна случиться, даже если покупатель уже закрыл вкладку.
- **Ключ создаётся один раз на сообщение.** Повторы handler'а отправляют то же сообщение с тем же заголовком — PaymentApi узнает повтор и не спишет деньги второй раз.
- **Исключения Polly долетают до клиента.** Когда breaker открыт, handler бросает `BrokenCircuitException`; когда истёк общий timeout — `TimeoutRejectedException`; когда limiter отказал — `RateLimiterRejectedException`. Мы ловим именно их, а не всё подряд: `OperationCanceledException` от отменённого покупателем запроса должен пролететь дальше.
- **4xx — не повод откладывать.** Отказ банка (400/402) — это бизнес-ответ «отклонено», повтор позже его не изменит.
- **Отложенная оплата должна быть видна.** Здесь пока лог, в уроке 13 добавим счётчик `orders.degraded_responses{reason=payment_deferred}`. Fallback без метрики годами маскирует, что зависимость не работает (урок 9).

### Шаг 4. HTTP: свой pipeline для Recommendations

```csharp
builder.Services.AddHttpClient("recs")
    .AddResilienceHandler("recs-pipeline", (pipeline, ctx) =>
    {
        pipeline
            .AddTimeout(TimeSpan.FromMilliseconds(300))
            .AddCircuitBreaker(new HttpCircuitBreakerStrategyOptions { MinimumThroughput = 10 });
        // ctx.ServiceProvider — доступ к DI, ctx.EnableReloads<TOptions>() — hot reload опций
    });
```

**Что заметить:**

- **Почему не стандартный handler.** Рекомендации «с этим покупают» — украшение страницы. Повторять их бессмысленно: пока идёт второй запрос, покупатель уже увидел страницу без блока (fallback «пустой список» из урока 9). Поэтому только короткий timeout 300 мс и breaker, чтобы не стучаться в лежащий сервис.
- **Один клиент — один handler.** Если на этом клиенте уже висит стандартный handler из базовой линии, нужно убрать его (см. грабли), иначе получатся вложенные pipelines.

### Шаг 5. Не-HTTP pipeline через DI — Redis корзины

```csharp
builder.Services.AddResiliencePipeline("redis", b => b
    .AddRetry(new() { MaxRetryAttempts = 2, Delay = TimeSpan.FromMilliseconds(50), UseJitter = true,
                      ShouldHandle = new PredicateBuilder().Handle<RedisConnectionException>() })
    .AddTimeout(TimeSpan.FromMilliseconds(200)));

builder.Services.AddResilienceEnricher();

// использование
public sealed class CartCache(ResiliencePipelineProvider<string> provider, IConnectionMultiplexer redis)
{
    private readonly ResiliencePipeline _p = provider.GetPipeline("redis");
    public ValueTask<RedisValue> Get(string key, CancellationToken ct) =>
        _p.ExecuteAsync(async _ => await redis.GetDatabase().StringGetAsync(key), ct);
}
```

**Что заметить:**

- **Порядок: retry снаружи, timeout внутри.** Значит, 200 мс — таймаут **одной попытки**, а не всей операции (урок 10). Худший случай — три попытки по 200 мс плюс паузы. Если корзине нужен общий бюджет, добавь ещё один `AddTimeout` первым.
- **Повторяем только `RedisConnectionException`.** Ошибку «нет такого ключа» или неверного типа данных повтор не исправит.
- **`provider.GetPipeline("redis")`** возвращает один и тот же экземпляр на всё приложение, сколько бы `CartCache` ни создавалось. Общий экземпляр важен для breaker'а и limiter'а, если ты их добавишь.

### Шаг 6. Метрики в OpenTelemetry

```csharp
builder.Services.AddOpenTelemetry()
    .WithMetrics(m => m.AddMeter("Polly")
                       .AddHttpClientInstrumentation()
                       .AddOtlpExporter());
```

Дашборд: `resilience.polly.strategy.events` по `event.name` (`OnRetry`, `OnCircuitOpened`, `OnTimeout`, `OnHedging`, `OnFallback`) и `pipeline.name`.

**Что заметить:**

- `AddMeter("Polly")` подписывает OpenTelemetry на метрики **всех** pipelines — и HTTP-handler'ов, и `"redis"`. Отдельной настройки на каждый клиент не нужно.
- В Aspire Dashboard ты увидишь эти метрики сразу. В уроке 13 из них соберём дашборд «здоровье устойчивости» и алерты.

## Грабли

> [!warning] Два resilience handler'а на клиенте
> **Симптом:** при сбое PaymentApi в логах по 9 попыток на один запрос вместо 3. **Почему:** `AddStandardResilienceHandler()` + `AddResilienceHandler(...)` на том же клиенте — это вложенные pipelines: внешний retry трижды запускает внутренний, который трижды повторяет сам. Retry storm, собранный своими руками. **Что делать:** один клиент — один handler. Если стандартный handler навешан глобально через `ConfigureHttpClientDefaults`, а для конкретного клиента нужен свой — в .NET 9+ есть `RemoveAllResilienceHandlers()`.

> [!warning] `HttpClient.Timeout` по умолчанию 100 с
> **Симптом:** ты поставил общий timeout 2,5 с, а запросы иногда висят до 100 с, или наоборот — обрываются раньше, чем закончились повторы, с невнятным `TaskCanceledException`. **Почему:** `HttpClient.Timeout` работает **поверх** pipeline. Если он меньше общего timeout — сработает раньше и непредсказуемо; если больше — он просто бесполезен. **Что делать:** `c.Timeout = Timeout.InfiniteTimeSpan` и все таймауты — только в pipeline.

> [!warning] Старый `Microsoft.Extensions.Http.Polly`
> **Симптом:** в коде `AddTransientHttpErrorPolicy` / `AddPolicyHandler`. **Почему плохо:** это Polly v7, пакет устарел: нет стандартных handler'ов, нет общей телеметрии v8, новые возможности туда не приходят. **Что делать:** мигрировать на `Microsoft.Extensions.Http.Resilience`; обычно это замена нескольких строк регистрации.

> [!warning] Retry на POST по умолчанию
> **Симптом:** покупатель жалуется на двойное списание после сбоя сети. **Почему:** стандартный handler повторяет все методы, а ответ на первый `POST` потерялся, хотя деньги уже списаны. **Что делать:** без idempotency key — `DisableForUnsafeHttpMethods()`; лучше — добавить ключ (урок 5), как `order-{id}-pay` у `PaymentClient`, и сделать повтор безопасным.

> [!warning] Дефолты в продакшене «как есть»
> **Симптом:** при зависшем провайдере OrderApi держит запросы по 30 с, пулы потоков и соединений растут — каскад из урока 1, только медленнее. **Почему:** 30 с общего таймаута и 10 с на попытку рассчитаны на «средний» сервис, а не на твой бюджет 2 с. **Что делать:** для критичных зависимостей всегда считай значения от бюджета (раздел 4) и записывай расчёт рядом с конфигурацией.

> [!warning] Fallback внутри HTTP-handler'а
> **Симптом:** клиент к PaymentApi «никогда не падает», всегда 202 — и полгода никто не замечает, что половина оплат откладывается. **Почему:** бизнес-решение спрятано в транспорт, у него нет метрики и владельца. **Что делать:** fallback — в типизированном клиенте или в use case (шаг 3), с явной метрикой деградации.

## 💡 Архитектор-угол

Для организации путь выглядит так: `ConfigureHttpClientDefaults(b => b.AddStandardResilienceHandler())` как **базовая линия** для всех клиентов во всех сервисах (через общий `ServiceDefaults`-проект, как в .NET Aspire) + явные переопределения для критичных зависимостей + единый дашборд по meter `Polly`. Это дешёвый способ поднять минимальный уровень устойчивости всего портфеля сервисов.

В Shop это означает: ни один новый клиент не может «забыть» про таймаут — защита включена по умолчанию. А для PaymentApi, где бюджет жёсткий, команда сознательно переопределяет значения, и расчёт лежит в ADR. На ревью архитектор задаёт два вопроса: «этот клиент на базовой линии или переопределён? если переопределён — где расчёт?». Это превращает устойчивость из личного стиля разработчика в стандарт компании.

Второй рычаг — **конфигурация как средство управления аварией**. Если значения устойчивости читаются из конфигурации с перезагрузкой, у дежурного появляется инструмент: снизить повторы, ужать таймаут, временно поднять порог breaker'а — без релиза. Такие «ручки» стоит описать в runbook заранее, а не искать в разгар инцидента.

## Самопроверка

> [!question]- Назови 5 стратегий стандартного handler'а по порядку и объясни, почему breaker стоит внутри retry.
> Rate limiter → total request timeout → retry → circuit breaker → attempt timeout. Breaker внутри retry видит **каждую** попытку: он быстрее набирает статистику и открывается, а когда открыт, следующие повторы получают мгновенный отказ вместо ожидания.

> [!question]- Почему нужно `c.Timeout = Timeout.InfiniteTimeSpan`?
> `HttpClient.Timeout` (100 с) действует поверх всего pipeline и конфликтует с total/attempt timeout стандартного handler'а: либо обрывает запрос раньше и непредсказуемо, либо бесполезен.

> [!question]- Как посчитать общий timeout и timeout попытки для клиента OrderApi → PaymentApi?
> От бюджета: SLO оформления заказа 3 с → gateway 2,8 с → на оплату со всеми повторами 2,5 с (общий timeout). Timeout попытки — с запасом над p99 зависимости (400 мс) → 700 мс. Помещаются 3 попытки: 3 × 700 + 100 + 200 = 2,4 с. Проверка: окно breaker'а ≥ 2 × 700 мс, общий timeout > timeout попытки.

> [!question]- Чем опасен повтор `POST /payments` и какие есть два решения?
> Если ответ потерялся после списания, повтор спишет деньги второй раз. Решения: idempotency key (повтор с тем же ключом возвращает первый результат) или `DisableForUnsafeHttpMethods()`, пока ключа нет.

> [!question]- Почему в стандартном handler'е нет fallback и где он должен быть в Shop?
> Handler отвечает за транспорт, а «отложить оплату» — бизнес-решение продукта. Fallback живёт в типизированном `PaymentClient` или use case: ловит `BrokenCircuitException`, `TimeoutRejectedException`, `RateLimiterRejectedException` и возвращает «отложено» с метрикой деградации.

> [!question]- Как получить pipeline для Redis из DI и почему не создавать его в каждом запросе?
> `AddResiliencePipeline("redis", ...)` при регистрации и `ResiliencePipelineProvider<string>.GetPipeline("redis")` при использовании. Pipeline должен быть один на приложение: в нём живёт состояние breaker'а и limiter'а, и он публикует телеметрию под своим именем.

> [!question]- Когда `AddStandardHedgingHandler` вместо стандартного?
> Для латентно-критичных идемпотентных чтений, когда есть несколько endpoints/регионов: нужен срез p99 и per-endpoint изоляция (у каждого endpoint свой breaker). Для записи — никогда.

> [!question]- Какой meter слушать в OpenTelemetry и что на нём смотреть?
> `Polly`. Главный график — `resilience.polly.strategy.events` по `event.name` (`OnRetry`, `OnCircuitOpened`, `OnTimeout`) и `pipeline.name`: он показывает повторы и открытия breaker'а, которые пользователь не видит.

## Задание

> [!info] Перед началом
> Задания продолжают лабораторию курса: OrderApi вызывает PaymentApi, у PaymentApi есть «слом по заказу» `?fail=`, `?delayMs=`, `?status=`. Если ты делал урок 10, у тебя есть ручной `PaymentPipeline` — в этом уроке клиент переходит на стандартный handler, а fallback переезжает в `PaymentClient`.

- [ ] **1.** Переписать OrderApi → PaymentApi на `AddStandardResilienceHandler()` с параметрами из `appsettings.json`; изменить значение на лету и проверить reload.

> [!info] Как делать задание 1
> **Зачем.** Убедиться своими глазами, что стандартный handler делает то же, что твой ручной pipeline, и что настройки можно менять без перезапуска — это рычаг для дежурного во время аварии.
>
> **Как это выглядит на реальных проектах.** Настройки устойчивости лежат в секции `Resilience:<Зависимость>` конфигурации, значения для продакшена — в Azure App Configuration или Key Vault-ссылках, а рядом с секцией (в README или ADR) — расчёт от бюджета. Ручные pipelines для HTTP в новом коде не пишут.
>
> **Как делать.**
> 1. Добавь пакет `Microsoft.Extensions.Http.Resilience`, удали ручной `PaymentPipeline` из регистрации клиента.
> 2. Зарегистрируй `PaymentClient` как в шаге 1 Практики, затем вынеси значения в `appsettings.json` (шаг 2).
> 3. Запусти нагрузку k6 на 50 RPS с `?fail=0.3` и посмотри в логах: сколько попыток на запрос.
> 4. Не останавливая сервис, поменяй `MaxRetryAttempts` с 2 на 0 в `appsettings.json`. Убедись, что повторы прекратились.
> 5. Намеренно поставь `SamplingDuration` = `00:00:01` и перезапусти — увидь ошибку проверки при старте. Верни значение.
>
> **Шаблон записи** `docs/resilience-settings.md`:
>
> ```markdown
> ## OrderApi → PaymentApi
> SLO checkout: 3 с. Gateway: 2,8 с. Оплата со всеми повторами: 2,5 с.
> | Параметр | Значение | Почему |
> |---|---|---|
> | TotalRequestTimeout | 2,5 с | ... |
> | AttemptTimeout | 700 мс | p99 PaymentApi = ... |
> | ... | ... | ... |
> ```
>
> **Готово, когда:** клиент работает на стандартном handler'е, значения читаются из конфигурации; изменение `MaxRetryAttempts` на лету видно в логах; ты видел ошибку проверки при неверном `SamplingDuration`; у каждого параметра в `docs/resilience-settings.md` есть обоснование.
>
> **Время:** 45–60 мин.

- [ ] **2.** Включить `DisableForUnsafeHttpMethods()` и убедиться, что `POST` без ключа не повторяется. Перенести fallback «оплата отложена» в `PaymentClient` (с ключом `order-{id}-pay`).

> [!info] Как делать задание 2
> **Зачем.** Повтор `POST` без idempotency key — прямой путь к двойному списанию. А fallback, спрятанный в транспорт, маскирует аварию. Оба вопроса надо решить явно.
>
> **Как это выглядит на реальных проектах.** В ревью клиента к платёжному или любому «пишущему» API проверяют: есть ли idempotency key; если нет — выключены ли повторы небезопасных методов. Бизнес-fallback живёт в коде на языке домена (`PaymentStatus.Deferred`), а не в настройках HTTP.
>
> **Как делать.**
> 1. Заведи второй, учебный клиент к PaymentApi **без** `Idempotency-Key` (имитация клиента почтового провайдера) и добавь ему `o.Retry.DisableForUnsafeHttpMethods()`.
> 2. В PaymentApi добавь счётчик входящих `POST /payments` (лог или метрика).
> 3. Отправь через учебный клиент один `POST` с `?status=503` и посчитай, сколько раз PaymentApi его получил. Должен быть 1. Через основной `PaymentClient` (с ключом) — 3 попытки, но списание одно.
> 4. Сравни с `GET`-запросом к PaymentApi (например, статус оплаты) при `?status=503` — там повторы должны быть.
> 5. Реализуй `PaymentClient` из шага 3 Практики, эндпоинт `POST /orders` отвечает 202, если статус `Deferred`.
> 6. Запусти `?fail=1` на 2 минуты — после открытия breaker'а `/orders` должен мгновенно отвечать 202, а в `IDeferredPayments` появляться записи.
>
> **Начало для эндпоинта:**
>
> ```csharp
> app.MapPost("/orders", async (CreateOrder cmd, PaymentClient payments, CancellationToken ct) =>
> {
>     var status = await payments.ChargeAsync(new(cmd.OrderId, cmd.Amount, cmd.Currency), ct);
>     return status switch
>     {
>         PaymentStatus.Captured => Results.Created($"/orders/{cmd.OrderId}", null),
>         PaymentStatus.Declined => Results.Problem("Payment declined", statusCode: 402),
>         // PaymentStatus.Deferred => ... 202 + постановка оплаты в очередь
>     };
> });
> ```
>
> **Готово, когда:** учебный клиент без ключа при 503 отправляет ровно один `POST`; `GET` при этом повторяется; основной клиент повторяет `POST` с одним и тем же ключом; при открытом breaker'е `/orders` отвечает 202 за миллисекунды; отказ банка (4xx) даёт 402, а не 202.
>
> **Время:** 45 мин.

- [ ] **3.** Подключить meter `Polly` к Aspire Dashboard и найти события `OnRetry` / `OnCircuitOpened` во время эксперимента `?fail=0.6`.

> [!info] Как делать задание 3
> **Зачем.** Устойчивость скрывает сбои от пользователя, но не должна скрывать их от тебя. Нужно увидеть, как выглядит авария «изнутри» в метриках, до того как это понадобится ночью.
>
> **Как это выглядит на реальных проектах.** Метрики `Polly` идут в тот же бэкенд, что и остальная телеметрия (Azure Monitor, Grafana). На дашборде сервиса есть панель «события устойчивости по зависимостям» рядом с RED-метриками.
>
> **Как делать.**
> 1. Подключи OpenTelemetry как в шаге 6, добавь `AddResilienceEnricher()`. Подними Aspire Dashboard.
> 2. Запусти k6 на 50 RPS без сбоев на 2 минуты — запомни фон: событий `OnRetry` почти нет.
> 3. Включи `?fail=0.6` на 3 минуты. Найди в метриках рост `OnRetry`, затем `OnCircuitOpened`.
> 4. Отметь время: когда начался сбой, когда появился первый `OnRetry`, когда открылся breaker. Посчитай, сколько секунд прошло.
> 5. Выключи сбой и найди переход breaker'а обратно (`OnCircuitHalfOpened` → `OnCircuitClosed` ⚠️ сверь имена событий).
>
> **Шаблон наблюдения:**
>
> ```markdown
> | Момент | Время | Сигнал в метриках |
> |---|---|---|
> | Включён ?fail=0.6 | 12:00:00 | — |
> | Первый OnRetry | ... | resilience.polly.strategy.events{event.name=OnRetry} |
> | Breaker открыт | ... | ...{event.name=OnCircuitOpened} |
> | Сбой выключен | ... | — |
> | Breaker закрыт | ... | ... |
> ```
>
> **Готово, когда:** на дашборде видны события `OnRetry` и `OnCircuitOpened` с тегом `pipeline.name` клиента PaymentApi; таблица наблюдения заполнена; ты можешь объяснить, почему breaker открылся именно через столько секунд (окно, минимум вызовов, порог).
>
> **Время:** 30–45 мин.

- [ ] **4.** Проверить рабочий проект: где ещё используется `Microsoft.Extensions.Http.Polly` или ручные retry-циклы.

> [!info] Как делать задание 4
> **Зачем.** Перенести урок из лаборатории в реальность. В любом проекте старше пары лет найдутся устаревшие политики, ручные циклы и клиенты с таймаутом 100 с — каждый из них потенциальный каскад из урока 1.
>
> **Как это выглядит на реальных проектах.** Архитектор делает короткий аудит и превращает его в задачи бэклога с приоритетом по критичности зависимости. Итог закрепляют базовой линией `ConfigureHttpClientDefaults` в общем проекте, чтобы новые клиенты были защищены по умолчанию.
>
> **Как делать.**
> 1. Найди поиском по решению: `Microsoft.Extensions.Http.Polly`, `AddTransientHttpErrorPolicy`, `AddPolicyHandler`, `WaitAndRetry`, а также циклы `for`/`while` с `catch` вокруг HTTP- или SQL-вызовов.
> 2. Найди все `AddHttpClient` без resilience-handler'а и все `new HttpClient()`.
> 3. Для каждой находки запиши: зависимость, критичность для бизнеса, что есть сейчас, что предлагаешь.
> 4. Предложи базовую линию: где в проекте был бы общий `ConfigureHttpClientDefaults`.
>
> **Шаблон аудита:**
>
> ```markdown
> | Сервис → зависимость | Критичность | Сейчас | Предложение |
> |---|---|---|---|
> | Site → CRM | Высокая | Polly v7, 3 retry, без таймаута попытки | Стандартный handler, бюджет ... |
> | Site → поиск | Средняя | нет защиты, Timeout 100 с | Базовая линия |
> ```
>
> **Готово, когда:** найдены все устаревшие политики и ручные циклы; у каждой находки есть критичность и предложение; есть предложение базовой линии. Это задание делается на рабочем проекте — в публичные материалы не выкладывай названия систем и клиентов.
>
> **Время:** 30–60 мин.
