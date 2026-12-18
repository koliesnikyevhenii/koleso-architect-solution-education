[[12 — Chaos Engineering|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Практикум и итоговый тест]]

# Урок 13 — Observability и OpenTelemetry для отказов

> [!summary] Коротко
> Resilience-механизмы **прячут** сбои: retry «чинит» ошибку, breaker отвечает fallback'ом, пользователь видит 200, а PaymentApi тем временем горит. Без телеметрии ты не отличишь «система здорова» от «система держится на retry из последних сил». Урок — о том, какие **метрики, трейсы и логи** OpenTelemetry снимать, чтобы видеть cascading failures, retry storm, открытые breakers и деградации, и на что ставить алерты.

## Цель

- Подключить OpenTelemetry к OrderApi/PaymentApi: HTTP client/server метрики, meter `Polly`, трейсы с попытками retry, логи с `TraceId`.
- Построить дашборд «здоровье resilience» и 4–5 алертов, которые срабатывают **до** того, как пользователи заметят.
- Научиться по одному trace waterfall объяснить, где начался каскад.

## Термины

- **Signals** — metrics (агрегаты), traces (путь одного запроса), logs (события с контекстом).
- **RED** — Rate, Errors, Duration: базовые метрики любого endpoint и зависимости.
- **USE** — Utilization, Saturation, Errors: метрики ресурсов (пулы, очереди, соединения). Saturation — первый сигнал каскада.
- **Retry amplification factor** — сколько реальных вызовов зависимости приходится на один логический запрос. Норма ≈ 1.0–1.1; при шторме — 3+.
- **Masked failure** — отказ, который resilience скрыл от пользователя (retry успел, fallback сработал). Его нужно **считать**, а не игнорировать.
- **SLI / SLO / error budget** — показатель / цель / допустимый объём «плохого» за период.
- **Burn rate** — с какой скоростью тратится error budget; основа хороших алертов.
- **Tail sampling** — решение о сохранении trace **после** его завершения (сохранить все ошибочные и медленные).
- **Exemplar** — ссылка из точки метрики на конкретный trace.

## Теория

### Почему resilience без observability опасен

```mermaid
flowchart LR
    P[PaymentApi<br/>30% ошибок] --> R[Retry ×3]
    R --> U[Пользователь видит<br/>99.9% успеха]
    R --> L[Нагрузка на Payment ×1.6]
    L --> P2[Payment ещё хуже]
    P2 --> CB[Breaker открылся]
    CB --> FB[Fallback: deferred]
    FB --> U2[Пользователь всё ещё<br/>«видит успех»]
    U & U2 -.-> Q{Дашборд по<br/>http.server ошибкам<br/>зелёный}
```

Метрики «ответов пользователю» остаются зелёными, пока не кончится последний запас прочности. Поэтому нужны **метрики самой устойчивости**: сколько retry, сколько открытых breakers, сколько fallback, какая saturation.

### Что снимать: карта сигналов

| Вопрос | Сигнал | Источник в .NET ⚠️ |
|---|---|---|
| Как чувствует себя мой endpoint? | RED входящих | `http.server.request.duration` (ASP.NET Core, теги `http.route`, `http.response.status_code`, `error.type`) |
| Как чувствует себя зависимость **на каждой попытке**? | RED исходящих | `http.client.request.duration` (теги `server.address`, `http.response.status_code`, `error.type`) |
| Сколько retry / timeout / breaker / hedging / fallback? | Resilience events | meter **`Polly`**: `resilience.polly.strategy.events` (теги `event.name`, `event.severity`, `pipeline.name`, `strategy.name`) |
| Сколько стоит попытка / весь pipeline? | Длительность | `resilience.polly.strategy.attempt.duration` (теги `attempt.number`, `attempt.handled`), `resilience.polly.pipeline.duration` |
| Не забит ли пул соединений? | Saturation | `http.client.active_requests`, `http.client.open_connections`, `http.client.request.time_in_queue` |
| Не режет ли rate limiter / bulkhead? | Load shedding | `aspnetcore.rate_limiting.*` (входящие), события `OnRateLimiterRejected` в meter `Polly` (исходящие) |
| Не голодает ли процесс? | Runtime | `dotnet.thread_pool.queue.length`, `dotnet.gc.*`, `kestrel.queued_connections` |
| Сколько ответов отдано в урезанном виде? | Бизнес-метрика | Своя: `orders.degraded_responses` с тегом `reason` |

> [!warning] Имена метрик
> Имена выше написаны по семантическим конвенциям OTel и метрикам .NET 8+/Polly 8 **по памяти**, не сверены с learn.microsoft.com и pollydocs.org. В лабе сначала посмотри реальный список в Aspire Dashboard или `dotnet-counters list`, а потом строй запросы.

### Подключение (Minimal API, .NET 8+)

```csharp
builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("OrderApi"))
    .WithMetrics(m => m
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation()
        .AddRuntimeInstrumentation()
        .AddMeter("Polly")                 // resilience-события
        .AddMeter("OrderApi.Resilience"))  // свои метрики деградации
    .WithTracing(t => t
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation()
        .AddSource("OrderApi"))
    .UseOtlpExporter();                    // → Aspire Dashboard / OTel Collector

builder.Logging.AddOpenTelemetry(o =>
{
    o.IncludeFormattedMessage = true;
    o.IncludeScopes = true;               // TraceId/SpanId попадут в логи
});

// Обогащение Polly-телеметрии полезными тегами (Microsoft.Extensions.Resilience)
builder.Services.AddResilienceEnricher();
```

> [!tip] Локально — Aspire Dashboard
> `docker run --rm -p 18888:18888 -p 4317:18889 mcr.microsoft.com/dotnet/aspire-dashboard` — и все три сигнала в одном UI без Prometheus/Grafana. ⚠️ Порты и тег образа сверь с документацией Aspire.

### Свои метрики деградации

Polly видит, что сработал fallback, но **не знает бизнес-смысла**. Считай сам:

```csharp
public sealed class ResilienceMetrics
{
    private readonly Counter<long> _degraded;

    public ResilienceMetrics(IMeterFactory meters)
    {
        var meter = meters.Create("OrderApi.Resilience");
        _degraded = meter.CreateCounter<long>("orders.degraded_responses",
            description: "Ответы, отданные в урезанном режиме");
    }

    public void Degraded(string reason) =>
        _degraded.Add(1, new KeyValuePair<string, object?>("reason", reason));
}

// в fallback
pipeline.AddFallback(new FallbackStrategyOptions<OrderResult>
{
    FallbackAction = args =>
    {
        metrics.Degraded("payment_deferred");
        Activity.Current?.SetTag("order.degraded", "payment_deferred");
        return Outcome.FromResultAsValueTask(OrderResult.Deferred());
    }
});
```

Тег на `Activity` позволяет найти **конкретные** деградированные запросы в трейсах.

### Трейсы: как выглядит retry и каскад

В `IHttpClientFactory` resilience handler стоит **снаружи** обработчика, который создаёт HTTP client span, поэтому каждая попытка — отдельный дочерний span ⚠️ (проверь в лабе):

```text
POST /orders                         1 840 ms
├─ POST payment-api/payments (try 1)    502 ms  ❌ 503
├─ POST payment-api/payments (try 2)    498 ms  ❌ timeout
├─ POST payment-api/payments (try 3)    310 ms  ✅ 200
└─ GET  recs-api/recs                   300 ms  ⏱ timeout → fallback
```

Что читать в waterfall:
- **Много попыток к одной зависимости** → retry маскирует проблему; смотри amplification.
- **Попытки упираются ровно в attempt timeout** → зависимость медленная, а не падающая (лечить bulkhead/hedging, а не retry).
- **Длинный пробел до первого span'а** → очередь в пуле соединений или thread pool starvation (saturation).
- **Каскад**: медленный нижний span растягивает все родительские до их timeout'ов — видно «лесенку» одинаковых длительностей.

> [!tip] Propagation
> W3C `traceparent` HttpClient и ASP.NET Core передают сами. Для очередей (outbox, worker) контекст надо положить в headers сообщения и восстановить на consumer'е — см. [[Observability]] и [[Transactional Outbox]].

### Ключевые вычисляемые показатели

| Показатель | Формула (идея) | Тревожно, если |
|---|---|---|
| **Retry amplification** | вызовы зависимости (`http.client.request.duration` count) / логические вызовы (pipeline executions) | > 1.3 стабильно; > 2 — шторм |
| **Доля masked failures** | `OnRetry` + `OnFallback` / все pipeline executions | растёт при зелёном RED |
| **Breaker open** | `event.name = OnCircuitOpened` за 5 мин | > 0 для критичной зависимости |
| **Timeout ratio** | `OnTimeout` / попытки | рост = зависимость медленная |
| **Saturation** | `time_in_queue` p95, `thread_pool.queue.length` | рост **до** роста ошибок — ранний признак каскада |
| **Degraded ratio** | `orders.degraded_responses` / все ответы | выше SLO деградации |

### Алерты: на симптомы и на «запас прочности»

| Алерт | Тип | Почему |
|---|---|---|
| Burn rate SLO `/orders` (1 ч и 6 ч окна) | Page | Пользователи **уже** страдают |
| Retry amplification > 2 за 10 мин | Page | Retry storm начался — может добить зависимость |
| Breaker open > 5 мин для Payment | Page/Ticket | Работаем на fallback, копится отложенная работа |
| Degraded ratio > X% | Ticket | Пользователь получает урезанный продукт |
| Saturation (queue time p95) растёт 15 мин | Ticket | Ранний сигнал каскада |

> [!warning] Не алерти на каждый retry
> Единичные retry — норма, ради этого они и есть. Алерт — на **долю** и **тренд**, иначе шум и alert fatigue.

### Сэмплирование: не потерять трейсы сбоев

Head sampling 10% выкинет 90% ошибочных трейсов. Для resilience лучше **tail sampling** в OTel Collector: сохранить 100% трейсов с ошибкой, с тегом `order.degraded`, медленнее p99, и, скажем, 5% остальных.

```yaml
# otel-collector: processors (фрагмент, ⚠️ сверить синтаксис tail_sampling)
tail_sampling:
  decision_wait: 10s
  policies:
    - name: errors
      type: status_code
      status_code: { status_codes: [ERROR] }
    - name: slow
      type: latency
      latency: { threshold_ms: 1500 }
    - name: degraded
      type: string_attribute
      string_attribute: { key: order.degraded, values: [".*"], enabled_regex_matching: true }
    - name: baseline
      type: probabilistic
      probabilistic: { sampling_percentage: 5 }
```

### Логи

- Polly v8 сам логирует события стратегий через `ILogger` (при использовании через DI) ⚠️ — проверь уровни, чтобы retry не засыпали лог на Warning при шторме.
- В логах обязательны `TraceId` (через `IncludeScopes` / OTel logging) и бизнес-идентификаторы: `OrderId`, `IdempotencyKey`.
- Правило: **метрики — для обнаружения, трейсы — для локализации, логи — для деталей**.

## Практика (лаборатория курса)

1. Подключи OTel к OrderApi и PaymentApi по коду выше, подними Aspire Dashboard.
2. Нагрузка k6 (50 RPS) без сбоев → запиши baseline: amplification, p95, queue time.
3. `?fail=0.3` на PaymentApi → найди в метриках рост `OnRetry`, посчитай amplification, открой trace с тремя попытками.
4. `?delayMs=3000` → увидь `OnTimeout`, рост `time_in_queue`, «лесенку» в трейсе.
5. `?fail=1.0` на 2 минуты → `OnCircuitOpened`, `orders.degraded_responses{reason=payment_deferred}`; убедись, что RED `/orders` при этом зелёный — это и есть masked failure.
6. Повтори эксперименты из [[12 — Chaos Engineering]] и запиши для каждого: **какой сигнал сработал первым**.

## Грабли

> [!warning] Высокая кардинальность
> `OrderId`, `IdempotencyKey`, `user.id` в **тегах метрик** = взрыв числа time series и счёт за хранилище. Они — в трейсах и логах, не в метриках.

> [!warning] Видишь только ответы пользователю
> Дашборд только на `http.server.*` покажет проблему последним. Минимум — ещё `http.client.*` по зависимостям и meter `Polly`.

> [!warning] Один retry-слой посчитан дважды
> Если retry есть и в HttpClient, и в SDK, и в gateway, amplification перемножается, а каждый слой видит «нормальные» цифры. Сравнивай вызовы на **стороне зависимости** (её `http.server` count) с логическими запросами у вызывающего.

> [!warning] Телеметрия тоже зависимость
> Синхронный экспорт или недоступный collector не должны ронять сервис. OTLP exporter работает батчами в фоне — не меняй это на синхронную отправку и задай лимиты очереди.

## 💡 Архитектор-угол

- Включи в стандарт сервиса (`ServiceDefaults`, как в .NET Aspire): OTel с `AddMeter("Polly")`, одинаковые `pipeline.name` по всем сервисам, единый дашборд «Resilience health». Тогда новый сервис получает и resilience, и её наблюдаемость бесплатно.
- В NFR/ADR рядом с каждой resilience-стратегией пиши **как её видно**: «breaker на Payment → алерт `OnCircuitOpened` > 5 мин, runbook X». Стратегия без сигнала — непроверяемое обещание.
- Определи SLO не только на успешность, но и на **деградацию** (например, ≤ 1% deferred-ответов за 30 дней) — это честнее перед бизнесом.
- Chaos-эксперимент (урок 12) считается пройденным, только если нужный алерт сработал и привёл к нужному runbook.

## Самопроверка

> [!question]- Почему зелёный дашборд по входящим запросам не значит, что система здорова?
> Retry и fallback маскируют сбои зависимостей; запас прочности тратится незаметно. Нужны метрики исходящих попыток, resilience-события и saturation.

> [!question]- Как посчитать retry amplification?
> Реальные вызовы зависимости (по `http.client` или по `http.server` на её стороне) делённые на логические вызовы (исполнения pipeline / входящие запросы). Норма ≈ 1–1.1.

> [!question]- Какой сигнал обычно появляется раньше ошибок при каскаде?
> Saturation: время ожидания в пуле соединений, очередь thread pool, active requests — растут до того, как пошли timeout'ы и 5xx.

> [!question]- Почему нельзя класть `OrderId` в теги метрики?
> Высокая кардинальность — каждый заказ создаёт новый time series. Его место — атрибуты span'а и поля логов.

> [!question]- Зачем tail sampling для resilience?
> Чтобы гарантированно сохранить трейсы ошибок, медленных и деградированных запросов, которые head sampling выбросил бы случайно.

> [!question]- Какой meter подключить для событий Polly и какие события на дашборд?
> `Polly`; `OnRetry`, `OnTimeout`, `OnCircuitOpened`/`OnCircuitClosed`, `OnHedging`, `OnFallback`, `OnRateLimiterRejected`.

## Задание

- [ ] Подключить OTel (метрики, трейсы, логи) к обоим сервисам лаборатории; meter `Polly` и свой `OrderApi.Resilience`.
- [ ] Собрать дашборд «Resilience health»: RED входящих и исходящих, amplification, события Polly по `event.name`, saturation, degraded ratio.
- [ ] Описать 4 алерта из таблицы с порогами для своей лабы.
- [ ] Прогнать 3 chaos-эксперимента и заполнить таблицу «эксперимент → первый сработавший сигнал → сколько секунд до него».
- [ ] Сверить имена метрик, помеченные ⚠️, с реальными в Aspire Dashboard и исправить урок.
