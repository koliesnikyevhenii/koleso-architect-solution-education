[[11 — Microsoft.Extensions.Resilience|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Observability и OpenTelemetry для отказов]]

# Урок 12 — Chaos Engineering

> [!summary] Коротко
> Resilience-код срабатывает редко, поэтому часто не работает именно тогда, когда нужен. **Chaos engineering** — дисциплина контролируемых экспериментов: формулируем гипотезу об устойчивости («если Payment отдаёт 30% ошибок, checkout остаётся ≥ 99% успешным»), вносим отказ с ограниченным радиусом и проверяем гипотезу по метрикам. Это не «ломать прод ради интереса», а научный метод для нефункциональных требований.

## Цель

Уметь спланировать и провести chaos-эксперимент — от unit-уровня (Polly chaos-стратегии) до инфраструктуры (Azure Chaos Studio, AWS FIS) — и встроить его в процесс команды.

## Термины

- **Steady state** — измеримое «нормальное» поведение (успешность, p99, бизнес-метрика: заказов в минуту).
- **Hypothesis** — утверждение, что steady state сохранится при отказе X.
- **Fault injection** — внесение отказа: ошибка, задержка, обрыв сети, убийство пода, CPU stress.
- **Blast radius** — масштаб воздействия эксперимента (доля трафика, сервисов, пользователей).
- **Abort condition / stop button** — условие немедленной остановки эксперимента.
- **Game day** — плановое командное учение по сценарию аварии.
- **Simmy** — chaos-библиотека для Polly; с Polly **8.3** встроена в `Polly.Core`.

## Теория

### Цикл эксперимента

```mermaid
flowchart LR
    S[1. Steady state<br/>метрики нормы] --> H[2. Гипотеза] --> D[3. Дизайн:<br/>отказ, радиус,<br/>условия остановки] --> R[4. Запуск] --> O[5. Наблюдение<br/>метрики/трейсы] --> L[6. Выводы,<br/>action items] --> S
```

Принципы (principlesofchaos.org): гипотеза о steady state; реальные события (отказы, которые действительно случаются); эксперименты в продакшене — **в итоге**, но начинать с dev/stage; автоматизация и постоянный запуск; минимальный blast radius.

### Уровни внесения отказов

| Уровень | Инструмент | Что проверяет |
|---|---|---|
| Код / unit / integration | Polly chaos (`AddChaosFault`, `AddChaosLatency`, `AddChaosOutcome`, `AddChaosBehavior`) | Pipeline, fallback, обработку ошибок |
| HTTP-мок | WireMock.Net, MockServer, свой `DelegatingHandler` | Поведение клиента на 429/503/задержки |
| Сеть | Toxiproxy (latency, bandwidth, reset), `tc netem` | Таймауты, пулы соединений |
| Kubernetes | Chaos Mesh, LitmusChaos | Падение подов, сетевые разделы |
| Облако | **Azure Chaos Studio**, **AWS Fault Injection Service (FIS)** | Отказ AZ, VM, БД failover, throttling |
| Люди и процесс | Game days | Алерты, runbooks, on-call, коммуникация |

### Polly chaos-стратегии

| Стратегия | Что делает |
|---|---|
| `AddChaosFault` | Бросает исключение (вместо вызова) |
| `AddChaosOutcome<T>` | Возвращает подставной результат (например, 503) |
| `AddChaosLatency` | Добавляет задержку |
| `AddChaosBehavior` | Выполняет произвольное действие (например, «сбросить кэш») |

Общие параметры: `InjectionRate` (0..1), `Enabled`, а также `EnabledGenerator` / `InjectionRateGenerator` — включать хаос динамически (feature flag, заголовок, конкретный tenant). Chaos-стратегии ставят **в конец** pipeline — ближе всего к зависимости, чтобы их «видели» retry/breaker/timeout.

## Практика (C#)

Chaos, управляемый конфигурацией, поверх стандартного handler'а:

```csharp
builder.Services.Configure<ChaosOptions>(builder.Configuration.GetSection("Chaos"));

builder.Services.AddHttpClient<PaymentClient>(c => c.BaseAddress = new("https://payments.internal"))
    .AddStandardResilienceHandler()
    .Configure(builder.Configuration.GetSection("Resilience:Payments"));

// .Configure(...) возвращает не IHttpClientBuilder, поэтому второй handler — отдельным вызовом
// для того же typed-клиента (handler добавится в тот же конвейер, после стандартного)
builder.Services.AddHttpClient<PaymentClient>()
    .AddResilienceHandler("chaos", (b, ctx) =>
    {
        var opts = () => ctx.ServiceProvider.GetRequiredService<IOptionsMonitor<ChaosOptions>>().CurrentValue;
        b.AddChaosLatency(new ChaosLatencyStrategyOptions
            {
                EnabledGenerator      = _ => ValueTask.FromResult(opts().Enabled),
                InjectionRateGenerator = _ => ValueTask.FromResult(opts().LatencyRate),
                Latency = TimeSpan.FromSeconds(2)
            })
         .AddChaosOutcome(new ChaosOutcomeStrategyOptions<HttpResponseMessage>
            {
                EnabledGenerator      = _ => ValueTask.FromResult(opts().Enabled),
                InjectionRateGenerator = _ => ValueTask.FromResult(opts().ErrorRate),
                OutcomeGenerator = _ => ValueTask.FromResult<Outcome<HttpResponseMessage>?>(
                    Outcome.FromResult(new HttpResponseMessage(HttpStatusCode.ServiceUnavailable)))
            });
    });

public sealed class ChaosOptions { public bool Enabled { get; set; } public double LatencyRate { get; set; } public double ErrorRate { get; set; } }
```

> [!note] Порядок handler'ов
> Каждый `Add...Handler` на `IHttpClientBuilder` добавляет `DelegatingHandler`; добавленный позже — ближе к сети. Здесь chaos-handler оказывается **внутри** стандартного: стандартные retry/breaker видят внесённые отказы — то, что нужно.

Chaos только в dev/stage:

```csharp
if (!builder.Environment.IsProduction()) { /* регистрация chaos-handler'а */ }
```

### Шаблон эксперимента (в заметку / ADR)

| Поле | Пример |
|---|---|
| Гипотеза | При 30% 503 от PaymentApi успешность `POST /orders` ≥ 99%, p99 ≤ 1.5 с |
| Steady state | Успешность 99.9%, p99 600 мс, 120 заказов/мин |
| Отказ | `ChaosOutcome` 503, rate 0.3, 10 минут |
| Blast radius | Stage, 1 инстанс OrderApi, синтетическая нагрузка k6 |
| Стоп-условие | Успешность < 95% дольше 1 минуты |
| Наблюдение | Polly events, `http.server.request.duration`, бизнес-метрика |
| Результат | ✅ / ❌ + action items |

## Грабли

> [!warning] Хаос без наблюдаемости
> Если не видишь steady state в метриках — эксперимент ничего не доказывает. Сначала [[Observability]].

> [!warning] Chaos-код, случайно включённый в прод
> Управляй через конфиг + проверку окружения + алерт «chaos enabled». Значение по умолчанию — `Enabled = false`.

> [!warning] Только «счастливые» отказы
> Ошибки 503 — легко. Самое ценное — **медленность** (latency 2–30 с), частичные отказы, медленное восстановление БД, исчерпание пула. Именно они дают каскады из урока 1.

> [!warning] Эксперимент без владельца выводов
> Game day без action items в бэклоге — потерянный день.

## 💡 Архитектор-угол

Chaos-эксперименты — способ **доказать** NFR и SLO, а не декларировать их. Включи в Definition of Done для новых критичных интеграций: «есть chaos-тест на ошибки и на латентность зависимости в CI (Polly chaos), сценарий в квартальном game day». Для облака — регулярные эксперименты в Chaos Studio / FIS на отказ AZ и failover БД; результаты — в отчёт по надёжности для бизнеса.

## Самопроверка

> [!question]- С чего начинается chaos-эксперимент?
> С определения steady state через метрики и гипотезы о том, что оно сохранится при конкретном отказе.

> [!question]- Почему chaos-стратегии ставят в конец pipeline?
> Чтобы внесённый отказ выглядел как отказ зависимости и проходил через retry, breaker, timeout и fallback, которые мы проверяем.

> [!question]- Какие отказы стоит проверять в первую очередь?
> Латентность и частичные отказы зависимостей — они вызывают каскады; затем полные отказы, перезапуски, отказ зоны.

> [!question]- Чем game day отличается от автоматического chaos-теста?
> Game day проверяет людей и процесс (алерты, runbooks, коммуникацию), автоматический тест — техническое поведение системы регулярно.

## Задание

- [ ] Добавить конфигурируемый chaos-handler в OrderApi (только не-Production).
- [ ] Провести 3 эксперимента по шаблону: 30% ошибок, 10% задержек 2 с, 100% ошибок 2 мин. Заполнить таблицу результатов.
- [ ] Написать integration-тест (xUnit + `WebApplicationFactory`), который включает chaos и проверяет, что `/orders` отвечает 202 (fallback), а не 500.
- [ ] Почитать документацию Azure Chaos Studio или AWS FIS и выписать 3 эксперимента, применимых к рабочему проекту.
