[[08 — Hedging|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Polly v8 — Resilience Pipeline]]

# Урок 9 — Graceful Degradation и Fallback

> [!summary] Коротко
> Timeout, retry и breaker решают, **когда** сдаться. Graceful degradation решает, **что делать после**: вместо ошибки 500 — урезанный, но полезный ответ (кэш, значение по умолчанию, скрытый блок, отложенная обработка). Это в первую очередь **продуктовое** решение: какие функции критичны, а без каких пользователь проживёт.

## Цель

Уметь классифицировать функции по критичности и проектировать режимы деградации для каждой зависимости.

## Термины

- **Fallback** — альтернативный результат при отказе основного пути.
- **Graceful degradation** — работа с урезанной функциональностью.
- **Stale data / serve stale** — отдать устаревшие данные из кэша.
- **Static fallback** — значение по умолчанию / заглушка.
- **Deferred processing** — принять запрос сейчас, выполнить позже (очередь).
- **Feature flag / kill switch** — ручное или автоматическое отключение функции.
- **Brownout** — плановое временное отключение необязательных функций при нагрузке.
- **Critical path** — функции, без которых бизнес не работает (оплата, логин).

## Теория

### Лестница деградации

| Уровень | Что делаем | Пример |
|---|---|---|
| 0 | Полная функциональность | Персональные рекомендации |
| 1 | **Stale cache** | Рекомендации 10-минутной давности |
| 2 | **Обобщённые данные** | Топ-10 популярного вместо персонального |
| 3 | **Скрыть блок** | Страница без рекомендаций |
| 4 | **Deferred** | «Заказ принят, подтверждение придёт на почту» (платёж — через очередь) |
| 5 | **Read-only режим** | Каталог работает, оформление заказа временно недоступно |
| 6 | Честная ошибка | Понятное сообщение + `Retry-After` |

### Карта критичности

```mermaid
flowchart LR
    subgraph Critical[Критичный путь — защищаем]
      Login --> Cart --> Checkout --> Payment
    end
    subgraph Optional[Можно деградировать]
      Recs[Рекомендации]
      Reviews[Отзывы]
      Loyalty[Баллы лояльности]
      Analytics[Аналитика]
    end
    Checkout -. fallback: начислить позже .-> Loyalty
    Cart -. fallback: скрыть .-> Recs
```

### Правила хорошего fallback

1. **Fallback проще основного пути** и не зависит от того же, что упало (fallback из той же БД бессмысленен).
2. **Явно помечай деградацию**: заголовок/поле `degraded: true`, метрика, лог. Иначе деградация станет невидимой нормой.
3. **Тестируй fallback** — он срабатывает редко и поэтому часто сломан ([[12 — Chaos Engineering|урок 12]]).
4. **Бизнес-согласование**: можно ли показать цену 10-минутной давности? Начислить баллы позже? Это решает продукт, не разработчик.
5. Не превращай fallback в **тихий обман**: для денег и остатков «stale» может быть недопустим.

### Инструменты в .NET

- Polly v8: `AddFallback(FallbackStrategyOptions<T>)` — generic pipeline; ловит ошибку/результат по `ShouldHandle` и возвращает `FallbackAction`.
- Кэш: `HybridCache` (.NET 9+) / `IDistributedCache` / `IMemoryCache` с «last known good».
- Feature flags: `Microsoft.FeatureManagement`, Azure App Configuration, AWS AppConfig — kill switch для тяжёлых функций.
- Deferred: outbox + очередь ([[Transactional Outbox]]).

## Практика (C#)

Fallback на «последнее известное хорошее значение»:

```csharp
using Polly.Fallback;

var lastKnownGood = new ConcurrentDictionary<string, Recommendations>();

var recsPipeline = new ResiliencePipelineBuilder<Recommendations>()
    .AddFallback(new FallbackStrategyOptions<Recommendations>
    {
        ShouldHandle = new PredicateBuilder<Recommendations>()
            .Handle<HttpRequestException>()
            .Handle<TimeoutRejectedException>()
            .Handle<BrokenCircuitException>()
            .Handle<RateLimiterRejectedException>(),
        FallbackAction = args =>
        {
            var userId = args.Context.Properties.GetValue(Keys.UserId, "anon");
            var value = lastKnownGood.TryGetValue(userId, out var cached)
                ? cached with { Degraded = true }
                : Recommendations.Popular with { Degraded = true };   // уровень 2
            return Outcome.FromResultAsValueTask(value);
        },
        OnFallback = _ => { Metrics.Degraded.Add(1, new("feature", "recs")); return default; }
    })
    .AddCircuitBreaker(new CircuitBreakerStrategyOptions<Recommendations>())
    .AddTimeout(TimeSpan.FromMilliseconds(300))      // рекомендации не стоят дольше 300 мс
    .Build();

static class Keys { public static readonly ResiliencePropertyKey<string> UserId = new("user-id"); }
```

Передача данных в стратегию через `ResilienceContext`:

```csharp
var context = ResilienceContextPool.Shared.Get(ct);
context.Properties.Set(Keys.UserId, userId);
try
{
    var recs = await recsPipeline.ExecuteAsync(async ctx =>
    {
        var r = await recsClient.GetAsync(userId, ctx.CancellationToken);
        lastKnownGood[userId] = r;
        return r;
    }, context);
}
finally { ResilienceContextPool.Shared.Return(context); }
```

Kill switch:

```csharp
if (!await featureManager.IsEnabledAsync("Recommendations"))
    return Recommendations.Empty with { Degraded = true };   // уровень 3, без вызова вообще
```

## Грабли

> [!warning] Fallback, который зовёт тот же ресурс
> «Если основной запрос к БД упал — возьмём из той же БД упрощённым запросом» — упадёт так же.

> [!warning] Невидимая деградация
> Fallback без метрики годами маскирует, что зависимость не работает 30% времени.

> [!warning] Fallback для write-операций
> «Не удалось списать — считаем, что оплачено» — недопустимо. Для записи fallback = отложенная обработка с честным статусом «в обработке», а не подмена результата.

> [!warning] Ловля всего подряд
> `ShouldHandle` на все исключения в fallback скрывает баги (`NullReferenceException` превращается в «популярные товары»).

## 💡 Архитектор-угол

Проведи с продуктом **degradation workshop**: таблица «функция × зависимость × режим деградации × что видит пользователь × кто согласовал». Это превращает resilience из технической детали в бизнес-требование и попадает в NFR / SLO документы. Отдельная строка — что делать при недоступности **вашего собственного** сервиса у клиентов (статус-страница, коммуникация).

## Самопроверка

> [!question]- Чем fallback отличается от graceful degradation?
> Fallback — механизм (альтернативный результат при ошибке). Graceful degradation — свойство системы/продукта: осознанная работа в урезанном режиме, частью которой являются fallback, kill switch, deferred processing.

> [!question]- Почему fallback надо отдельно тестировать?
> Он срабатывает редко, код-путь «холодный» и легко ломается незаметно; выясняется это ровно во время аварии.

> [!question]- Какой fallback уместен для оплаты?
> Не подмена результата, а deferred processing: принять заказ, поставить платёж в очередь, честно показать статус «обрабатывается»; или read-only/понятная ошибка.

> [!question]- Зачем помечать ответ как degraded?
> Чтобы клиенты/UI могли показать это пользователю и чтобы мониторинг видел долю деградированных ответов.

## Задание

- [ ] Добавить в OrderApi `GET /home` с блоком рекомендаций из «медленного» RecsApi и fallback по лестнице (кэш → популярное → скрыть).
- [ ] Метрика `degraded_responses_total` с тегом функции; вывести в Aspire Dashboard.
- [ ] Для рабочего проекта: заполнить таблицу из «Архитектор-угла» для 5 ключевых функций.
