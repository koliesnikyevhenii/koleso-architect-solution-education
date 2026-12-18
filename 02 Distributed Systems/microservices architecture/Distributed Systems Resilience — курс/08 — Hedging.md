[[07 — Bulkhead Isolation и Load Shedding|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Graceful Degradation и Fallback]]

# Урок 8 — Hedging

> [!summary] Коротко
> Retry борется с **ошибками**, hedging — с **хвостовой латентностью**. Если ответ не пришёл за «обычное» время (например, p95), отправляем **параллельный** запасной запрос (часто — на другой инстанс/регион) и берём первый успешный ответ; остальные отменяем. Цена — немного дополнительной нагрузки; выигрыш — резкое падение p99. Требует идемпотентности.

## Цель

Понимать, когда hedging оправдан, как выбрать задержку и число hedged-попыток, и как это настраивается в Polly v8 / `Microsoft.Extensions.Http.Resilience`.

## Термины

- **Tail latency** — p99/p99.9: редкие, но очень медленные ответы.
- **Tail at scale** — при fan-out на N сервисов вероятность «поймать хвост» растёт (Dean & Barroso, *The Tail at Scale*, 2013).
- **Hedged request** — запасной запрос, отправленный, пока первый ещё выполняется.
- **Hedging delay** — сколько ждать перед отправкой hedge.
- **Parallel mode** — hedge сразу (delay = 0).
- **Fallback mode** — hedge только после ошибки первой попытки (по сути — retry на другой endpoint).

## Теория

### Почему хвост важен

Если один бэкенд отвечает медленнее 1 с в 1% случаев, а страница делает fan-out на 100 бэкендов, то медленной будет `1 − 0.99¹⁰⁰ ≈ 63%` страниц. Хвост отдельного сервиса становится **медианой** для пользователя.

### Как работает

```mermaid
sequenceDiagram
    participant C as OrderApi
    participant A as Payment инстанс A
    participant B as Payment инстанс B
    C->>A: попытка 1
    Note over C: ждём hedging delay (≈ p95 = 150 мс)
    C->>B: hedge (попытка 2)
    B-->>C: ответ за 40 мс ✅
    C--xA: отмена попытки 1
    Note over C: итог ≈ 190 мс вместо 2 с хвоста A
```

### Сравнение с retry

| | Retry | Hedging |
|---|---|---|
| Триггер | Ошибка / timeout попытки | Время (delay) или ошибка |
| Параллельность | Последовательно | Параллельно |
| Лечит | Transient-ошибки | Медленные ответы (p99) |
| Доп. нагрузка | Только при ошибках | Всегда, на доле запросов ≥ delay |
| Требования | Идемпотентность | Идемпотентность **при параллельном выполнении** + отмена |

### Как выбрать параметры

- **Delay ≈ p95** зависимости: hedge уходит лишь для ~5% запросов → доп. нагрузка ~5%, а p99 падает в разы. Delay = 0 удваивает нагрузку — только для очень дешёвых и критичных чтений.
- **MaxHedgedAttempts** — 1–2. Больше — почти нет выигрыша, растёт нагрузка.
- Hedge на **другой** инстанс/зону/регион — иначе он упрётся в ту же медленную причину.
- Hedging **не** включай, когда зависимость перегружена: доп. нагрузка усугубит. Нужны breaker и бюджет.

### Hedging в Polly v8

- Только для **generic** pipeline (`ResiliencePipelineBuilder<T>`), стратегия `AddHedging(HedgingStrategyOptions<T>)`.
- `Delay` (по умолчанию 2 с), `MaxHedgedAttempts` (по умолчанию 1), `ShouldHandle`, `ActionGenerator` (как выполнить hedge — например, на другой URL), `DelayGenerator`.
- `Delay = TimeSpan.Zero` → parallel mode; `Delay = Timeout.InfiniteTimeSpan` → fallback mode.
- Проигравшие попытки отменяются через `CancellationToken`.

## Практика (C#)

```csharp
using Polly.Hedging;

var hedged = new ResiliencePipelineBuilder<HttpResponseMessage>()
    .AddHedging(new HedgingStrategyOptions<HttpResponseMessage>
    {
        MaxHedgedAttempts = 1,
        Delay = TimeSpan.FromMilliseconds(150),             // ≈ p95
        ShouldHandle = new PredicateBuilder<HttpResponseMessage>()
            .Handle<HttpRequestException>()
            .HandleResult(r => (int)r.StatusCode >= 500),
        OnHedging = a => { Console.WriteLine($"hedge #{a.AttemptNumber}"); return default; }
    })
    .AddTimeout(TimeSpan.FromMilliseconds(700))             // на каждую попытку
    .Build();

var res = await hedged.ExecuteAsync(
    async ct => await http.GetAsync("/prices/42", ct), ctx.RequestAborted);
```

Hedge на другой регион — `ActionGenerator`:

```csharp
ActionGenerator = args =>
{
    var backupUrl = "https://payments-westeu.internal/prices/42";
    return async () => Outcome.FromResult(
        await backupHttp.GetAsync(backupUrl, args.ActionContext.CancellationToken));
}
```

Для `HttpClient` проще готовое: `AddStandardHedgingHandler()` из `Microsoft.Extensions.Http.Resilience` — hedging + per-endpoint breaker/timeout + маршрутизация по группам endpoints ([[11 — Microsoft.Extensions.Resilience|урок 11]]).

## Грабли

> [!warning] Hedging POST без идемпотентности
> Два параллельных `POST /payments` — два списания. Только idempotent-операции или ключ с корректной обработкой «в процессе» ([[05 — Idempotency для безопасного retry|урок 5]]).

> [!warning] Hedge в тот же медленный узел
> Если LB отправит hedge на тот же перегруженный инстанс или причина — общая БД, выигрыша нет, только нагрузка.

> [!warning] Delay = 0 «для скорости»
> Удвоение трафика на зависимость. Во время деградации это retry storm под другим именем.

> [!warning] Отмена не доходит
> Если сервер не реагирует на отмену (не смотрит `RequestAborted`), проигравшая попытка всё равно выполняется до конца — нагрузка выше расчётной.

## 💡 Архитектор-угол

Hedging — инструмент для **латентно-критичных чтений с fan-out** (поиск, цены, рекомендации, агрегация данных для страницы) и для мульти-региональных read-endpoints. Для записи и для систем, где цена запроса высока (LLM-вызовы, платёжные шлюзы с fee за вызов), hedging обычно не оправдан. В ADR фиксируй: целевой p99, выбранный delay, ожидаемый % доп. нагрузки.

## Самопроверка

> [!question]- От чего защищает hedging и от чего — retry?
> Hedging — от медленных ответов (tail latency); retry — от ошибок.

> [!question]- Почему delay ≈ p95, а не 0?
> Hedge уходит только для ~5% самых медленных запросов: нагрузка +5%, а хвост срезан. Delay 0 удваивает нагрузку.

> [!question]- 1% вызовов медленные; страница вызывает 50 бэкендов. Доля медленных страниц?
> 1 − 0.99⁵⁰ ≈ 39%.

> [!question]- Что такое fallback mode в hedging Polly?
> `Delay = Timeout.InfiniteTimeSpan`: hedge отправляется только при ошибке предыдущей попытки, как retry, но через `ActionGenerator` можно пойти на другой endpoint.

## Задание

- [ ] Поднять два инстанса PaymentApi: один с `delayMs` случайным (5% запросов — 2 с), другой нормальный.
- [ ] `GET /prices` из OrderApi: снять p50/p99 без hedging и с hedging (delay = p95). Посчитать доп. нагрузку.
- [ ] Попробовать delay = 0 и сравнить нагрузку.
