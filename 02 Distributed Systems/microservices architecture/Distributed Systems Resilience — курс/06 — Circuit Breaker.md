[[05 — Idempotency для безопасного retry|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Bulkhead Isolation и Load Shedding]]

# Урок 6 — Circuit Breaker

> [!summary] Коротко
> Circuit breaker — «предохранитель» перед зависимостью. Пока ошибок мало — пропускает вызовы (**Closed**). Когда доля ошибок превысила порог — **размыкается** (**Open**) и сразу отклоняет вызовы, не тратя ресурсы и не добивая зависимость. Через паузу пропускает пробный вызов (**Half-Open**): успех — замыкается, неудача — снова Open. Retry отвечает на вопрос «повторить ли этот вызов?», breaker — «стоит ли вообще звонить?».

## Цель

Понимать автомат состояний, параметры breaker'а в Polly v8 и как его настраивать по реальному трафику.

## Термины

- **Closed / Open / Half-Open** — нормальная работа / быстрый отказ / пробный режим.
- **Isolated** — Polly: вручную принудительно открыт (например, на время деплоя зависимости).
- **Failure ratio** — доля ошибок за окно.
- **Sampling duration** — длина окна наблюдения.
- **Minimum throughput** — минимум вызовов в окне, чтобы breaker вообще принимал решение.
- **Break duration** — сколько держать Open до пробы.
- **Fail fast** — мгновенный отказ без вызова зависимости.

## Теория

### Автомат состояний

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: failure ratio ≥ порог<br/>и вызовов ≥ minimum throughput
    Open --> HalfOpen: прошло break duration
    HalfOpen --> Closed: пробный вызов успешен
    HalfOpen --> Open: пробный вызов неуспешен
    Closed --> Isolated: Isolate() вручную
    Open --> Isolated: Isolate()
    Isolated --> Closed: Close()
```

### Что даёт breaker

1. **Защищает вызывающего**: fail fast вместо ожидания timeout → ресурсы не кончаются (каскад из [[01 — Модель отказов и Cascading Failures|урока 1]] не случается).
2. **Защищает зависимость**: прекращает поток запросов (и retry) — даёт ей подняться (лечит metastable failure).
3. **Даёт сигнал**: переход в Open — отличная метрика/алерт и триггер для [[09 — Graceful Degradation и Fallback|fallback]].

### Параметры Polly v8 (`CircuitBreakerStrategyOptions`)

| Параметр | По умолчанию | Смысл |
|---|---|---|
| `FailureRatio` | 0.1 | Порог доли ошибок (10%) |
| `SamplingDuration` | 30 с | Окно наблюдения |
| `MinimumThroughput` | 100 | Минимум вызовов в окне для решения |
| `BreakDuration` | 5 с | Время в Open |
| `BreakDurationGenerator` | — | Динамическая пауза (например, растущая при повторных размыканиях) |
| `ShouldHandle` | все исключения кроме OCE | Что считать ошибкой |
| `ManualControl` | — | `CircuitBreakerManualControl`: `IsolateAsync()` / `CloseAsync()` |
| `StateProvider` | — | `CircuitBreakerStateProvider.CircuitState` для health/метрик |

Когда открыт — бросает `BrokenCircuitException` (в Isolated — `IsolatedCircuitException`).

> Polly v7 имел «consecutive failures» breaker (N ошибок подряд) и advanced. В v8 оставлен только вариант с **долей ошибок за окно** — он устойчивее на большом трафике.

### Настройка по трафику

- `MinimumThroughput` должен быть **достижим** за `SamplingDuration`: при 2 rps и окне 30 с вызовов всего 60 — дефолт 100 никогда не сработает.
- Низкий трафик → большее окно или меньший minimum throughput; иначе breaker «разомкнётся» от 2 ошибок из 3.
- `SamplingDuration` ≥ 2 × attempt timeout (иначе медленные ошибки не попадут в окно; это же правило валидирует `Microsoft.Extensions.Http.Resilience`).

### Где ставить и гранулярность

- Один breaker на **зависимость** (или endpoint/authority), а не один на всё приложение и не на каждый запрос.
- При нескольких инстансах зависимости (без LB) — breaker на инстанс, иначе один больной под откроет breaker для всех.
- Breaker **локален для процесса**: 20 подов OrderApi — 20 независимых breaker'ов. Это нормально; распределённый breaker через Redis обычно не нужен и сам становится точкой отказа.

## Практика (C#)

```csharp
using Polly.CircuitBreaker;

var stateProvider = new CircuitBreakerStateProvider();
var manual = new CircuitBreakerManualControl();

var pipeline = new ResiliencePipelineBuilder<HttpResponseMessage>()
    .AddRetry(new() { MaxRetryAttempts = 2, BackoffType = DelayBackoffType.Exponential, UseJitter = true,
        ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>().HandleResult(r => (int)r.StatusCode >= 500) })
    .AddCircuitBreaker(new CircuitBreakerStrategyOptions<HttpResponseMessage>
    {
        FailureRatio = 0.5,
        SamplingDuration = TimeSpan.FromSeconds(10),
        MinimumThroughput = 20,
        BreakDuration = TimeSpan.FromSeconds(15),
        ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>()
            .Handle<TimeoutRejectedException>()
            .HandleResult(r => (int)r.StatusCode >= 500),
        StateProvider = stateProvider,
        ManualControl = manual,
        OnOpened = a => { Console.WriteLine($"OPEN for {a.BreakDuration}"); return default; },
        OnHalfOpened = _ => { Console.WriteLine("HALF-OPEN"); return default; },
        OnClosed = _ => { Console.WriteLine("CLOSED"); return default; },
    })
    .AddTimeout(TimeSpan.FromMilliseconds(700))
    .Build();

// health / диагностика
app.MapGet("/diag/payments-breaker", () => stateProvider.CircuitState.ToString());

// обработка открытого breaker'а
try { /* pipeline.ExecuteAsync(...) */ }
catch (BrokenCircuitException) { /* fallback, урок 9 */ }
```

Порядок: retry **снаружи** breaker'а — каждая попытка проходит через breaker, и когда он открыт, retry получает `BrokenCircuitException` мгновенно (её не надо ретраить — она не в `ShouldHandle` retry). Подробно — [[10 — Polly v8 — Resilience Pipeline|урок 10]].

## Грабли

> [!warning] Ошибки клиента считаются как отказы
> Если `ShouldHandle` breaker'а включает 400/404, баг в одном клиенте или поток невалидных запросов откроет breaker для всех.

> [!warning] Breaker на readiness
> Отдавать «not ready», когда breaker к зависимости открыт, — значит, LB уберёт **все** поды разом. Состояние breaker'а — в метрики и degraded health, не в readiness.

> [!warning] Один пробный вызов — тяжёлый
> Если пробный вызов в Half-Open — дорогая операция или зависимость поднимается медленно, используй `BreakDurationGenerator` с ростом паузы.

> [!warning] Новый pipeline на каждый запрос
> Breaker хранит состояние в экземпляре. `new ResiliencePipelineBuilder()...Build()` внутри обработчика = breaker без памяти. Pipeline создаётся один раз (singleton / DI, урок 11).

## 💡 Архитектор-угол

Состояние breaker'ов — это **карта здоровья зависимостей** глазами потребителя. Выведи её на дашборд (метрика `resilience.polly.strategy.events` с `event.name = OnCircuitOpened`) и в runbook: «breaker к X открыт → проверить X, включён fallback Y, пользователи видят Z». Ручной `Isolate()` — полезная операционная ручка для плановых работ у зависимости.

## Самопроверка

> [!question]- Чем circuit breaker отличается от retry?
> Retry решает судьбу одного вызова (повторить?), breaker — всего потока вызовов к зависимости (звонить ли вообще). Retry увеличивает нагрузку, breaker — снимает.

> [!question]- Почему breaker с дефолтами не срабатывает на сервисе с трафиком 1 rps?
> `MinimumThroughput = 100` за `SamplingDuration = 30 c` недостижим (30 вызовов). Нужно уменьшить порог или увеличить окно.

> [!question]- Что происходит в Half-Open?
> Пропускается пробный вызов; успех — Closed, ошибка — снова Open на break duration. Остальные вызовы во время пробы отклоняются.

> [!question]- Почему breaker должен быть локальным, а не распределённым?
> Распределённое состояние добавляет зависимость (Redis) и латентность на каждый вызов; локальные breaker'ы в каждом поде и так быстро сходятся к одному решению при реальном отказе.

## Задание

- [ ] Добавить breaker в OrderApi и вывести состояние в `/diag`.
- [ ] Сценарий: 60 с норма → 60 с `?fail=1` → норма. Записать момент перехода в Open, число запросов, дошедших до PaymentApi в Open, время возврата в Closed.
- [ ] Повторить без breaker'а и сравнить нагрузку на PaymentApi во время аварии.
