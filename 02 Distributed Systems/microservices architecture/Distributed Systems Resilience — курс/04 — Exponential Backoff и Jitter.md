[[03 — Retry и Retry Storm|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Idempotency для безопасного retry]]

# Урок 4 — Exponential Backoff и Jitter

> [!summary] Коротко
> **Backoff** — паузы между повторами растут (100 мс, 200, 400…), давая зависимости время восстановиться. **Jitter** — паузы случайно размазываются, чтобы тысячи клиентов, упавших одновременно, не вернулись тоже одновременно («thundering herd»). Экспонента без jitter синхронизирует клиентов в волны — jitter обязателен.

## Цель

Понимать формулы backoff/jitter, их влияние на нагрузку и время восстановления и уметь задать их в Polly.

## Термины

- **Constant backoff** — одинаковая пауза.
- **Linear backoff** — пауза растёт на шаг: d, 2d, 3d.
- **Exponential backoff** — `base × 2^attempt`.
- **Cap (max delay)** — верхний предел паузы.
- **Jitter** — случайная составляющая паузы.
- **Full / Equal / Decorrelated jitter** — три классических варианта (статья AWS Architecture Blog *Exponential Backoff And Jitter*, Marc Brooker).
- **Thundering herd** — синхронная волна запросов от множества клиентов.

## Теория

### Зачем экспонента

Если зависимость упала на 1 мс — хватит быстрой паузы. Если на 10 с — частые повторы только мешают. Экспонента адаптируется: первые повторы быстрые, дальше — всё реже.

| Попытка | Constant 200 мс | Exponential 200 мс × 2ⁿ |
|---|---|---|
| 1 | 200 | 200 |
| 2 | 200 | 400 |
| 3 | 200 | 800 |
| 4 | 200 | 1600 |
| 5 | 200 | 3200 (или cap) |

### Зачем jitter

```mermaid
xychart-beta
    title "Запросы к сервису после сбоя (иллюстрация)"
    x-axis "секунды" [0, 1, 2, 3, 4, 5, 6, 7, 8]
    y-axis "rps" 0 --> 1000
    line "без jitter (волны)" [1000, 0, 950, 0, 0, 900, 0, 0, 0]
    line "с jitter (ровно)" [1000, 400, 350, 300, 280, 250, 220, 200, 200]
```

Без jitter все клиенты, получившие ошибку в момент T, вернутся в T+200, T+600, T+1400… — пиками. С jitter нагрузка размазывается по времени, сервис успевает обработать её.

### Формулы (AWS)

| Вариант | Пауза |
|---|---|
| Exponential (без jitter) | `min(cap, base × 2^n)` |
| **Full jitter** | `random(0, min(cap, base × 2^n))` |
| Equal jitter | `t = min(cap, base × 2^n); t/2 + random(0, t/2)` |
| **Decorrelated jitter** | `min(cap, random(base, prev × 3))` |

Вывод из статьи: full и decorrelated jitter дают меньше всего суммарной работы и быстрее всего завершают конкурирующих клиентов. Equal jitter — чуть хуже, зато гарантирует минимальную паузу.

### Как это в Polly v8

- `BackoffType = Constant | Linear | Exponential`.
- `UseJitter = true`:
  - для **Exponential** используется алгоритм *decorrelated jitter backoff V2* (тот, что раньше жил в `Polly.Contrib.WaitAndRetry`) — плавный, без «провалов» к нулю;
  - для Constant/Linear — случайный разброс вокруг значения (±25%).
- `MaxDelay` — cap. Без него 10-я попытка с base 2 с ≈ 17 минут.
- `DelayGenerator` — полностью свой алгоритм (например, `Retry-After`).

## Практика (C#)

```csharp
var retry = new RetryStrategyOptions
{
    MaxRetryAttempts = 4,
    Delay = TimeSpan.FromMilliseconds(100),     // медианная первая пауза
    BackoffType = DelayBackoffType.Exponential,
    UseJitter = true,
    MaxDelay = TimeSpan.FromSeconds(2),         // cap
};
```

Посмотреть фактические паузы — свой генератор full jitter для сравнения:

```csharp
static TimeSpan FullJitter(int attempt, TimeSpan @base, TimeSpan cap)
{
    var exp = Math.Min(cap.TotalMilliseconds, @base.TotalMilliseconds * Math.Pow(2, attempt));
    return TimeSpan.FromMilliseconds(Random.Shared.NextDouble() * exp);
}

var custom = new RetryStrategyOptions
{
    MaxRetryAttempts = 4,
    DelayGenerator = a => ValueTask.FromResult<TimeSpan?>(
        FullJitter(a.AttemptNumber, TimeSpan.FromMilliseconds(100), TimeSpan.FromSeconds(2))),
};
```

Мини-симуляция: 1000 «клиентов» с одним моментом сбоя, гистограмма моментов повтора по 100-мс корзинам — для constant, exponential, exponential+jitter. Вывести в консоль `*`-гистограммой и увидеть волны.

## Грабли

> [!warning] Backoff vs timeout budget
> 4 попытки с base 1 с без cap = 1 + 2 + 4 + 8 = 15 с пауз. Синхронный пользовательский запрос столько не живёт — проверь сумму по формуле из [[02 — Timeout и Timeout Budget|урока 2]].

> [!warning] Длинные паузы держат ресурсы
> Пока Polly ждёт `Task.Delay`, запрос висит, а с ним — контекст, память, слот concurrency limiter'а. Долгие повторы уноси в асинхронный процесс (очередь, [[Durable Execution]]).

> [!warning] Jitter не заменяет retry budget
> Jitter размазывает нагрузку во времени, но не уменьшает её объём. От перегрузки защищают бюджет и circuit breaker.

## 💡 Архитектор-угол

Правило для стандартов: **«Exponential + jitter + cap» — единственный разрешённый backoff для retry на общих ресурсах**. Constant допустим только для локальных, неконкурентных случаев (например, ожидание блокировки файла). Для клиентских SDK, которые вы отдаёте партнёрам, это особенно важно: тысячи чужих клиентов без jitter — ваш будущий инцидент.

## Самопроверка

> [!question]- Почему экспоненциального backoff без jitter недостаточно?
> Клиенты, упавшие одновременно, повторяют синхронно — волнами в одни и те же моменты. Jitter рассинхронизирует их.

> [!question]- Что делает `MaxDelay` и почему он нужен?
> Ограничивает паузу сверху. Без него экспонента быстро даёт минуты ожидания, выходящие за любой разумный бюджет.

> [!question]- Какой алгоритм jitter Polly v8 использует для Exponential?
> Decorrelated jitter backoff V2 — сглаженный вариант decorrelated jitter, медиана паузы ≈ заданной `Delay × 2ⁿ`.

> [!question]- Посчитай суммарную паузу без jitter: base 200 мс, Exponential, 3 retry.
> 200 + 400 + 800 = 1400 мс.

## Задание

- [ ] Написать симуляцию thundering herd (1000 клиентов) и сравнить три стратегии гистограммой.
- [ ] Логировать `OnRetry` с `RetryDelay` в лаборатории и убедиться, что паузы случайные и не выходят за cap.
- [ ] Пересчитать timeout budget из урока 2 с выбранными параметрами backoff.
