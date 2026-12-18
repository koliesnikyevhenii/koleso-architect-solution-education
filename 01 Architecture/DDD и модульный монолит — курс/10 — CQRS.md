[[09 — Vertical slices vs layered|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Event Sourcing — когда не надо]]

# Урок 10 — CQRS

> [!summary] Коротко
> CQRS (Command Query Responsibility Segregation) — использовать **разные модели для записи и чтения**. Это спектр, а не бинарный выбор: (1) разные классы/пути кода в одной БД — почти всегда полезно и дёшево; (2) отдельные **read models** (денормализованные таблицы/документы), обновляемые событиями, — когда чтение собирает данные из нескольких модулей или сильно отличается по форме; (3) отдельное хранилище для чтения (Elasticsearch, Redis, реплика) — когда этого требуют нагрузка или поиск. Каждый шаг вправо добавляет eventual consistency и операционную стоимость. CQRS **не требует** Event Sourcing.

## Цель

Уметь выбирать уровень CQRS под задачу, строить read model из integration events в модульном монолите и объяснять клиенту цену eventual consistency.

## Термины

- **Write model** — агрегаты и инварианты; оптимизирован для корректных изменений.
- **Read model / projection** — данные в форме, удобной экрану/API; оптимизирован для чтения.
- **Projector / projection handler** — обработчик событий, обновляющий read model.
- **Staleness / lag** — насколько read model отстаёт от write model.
- **Rebuild** — пересборка read model с нуля (из событий или из write-таблиц).
- **Read-your-writes** — пользователь видит собственное изменение сразу после него.

## Теория

### Спектр

```mermaid
flowchart LR
    L0[Уровень 0<br/>Один класс на всё<br/>агрегат для чтения] --> L1[Уровень 1<br/>Разные пути кода<br/>одна БД, AsNoTracking/Dapper]
    L1 --> L2[Уровень 2<br/>Read model таблицы<br/>из событий, та же БД]
    L2 --> L3[Уровень 3<br/>Отдельное хранилище<br/>ES / Redis / реплика]
    L3 --> L4[Уровень 4<br/>+ Event Sourcing<br/>урок 11]
```

| Уровень | Когда | Консистентность | Цена |
|---|---|---|---|
| 1 | По умолчанию в любом модуле | Сильная | ~0 |
| 2 | Экран собирает данные нескольких модулей; тяжёлые агрегации | Eventual (мс–с) | Projector, rebuild, мониторинг лага |
| 3 | Полнотекстовый поиск, фасеты, огромный read-трафик | Eventual (с) | Ещё одна система, синхронизация, переиндексация |
| 4 | Аудит/темпоральные запросы как требование | Eventual | Высокая (урок 11) |

### Задача Shop, где нужен уровень 2

Экран «Мои заказы» показывает: статус заказа (Orders), статус резерва (Inventory), статус оплаты (Payments), отправлено ли письмо (Notifications). Варианты:

| Вариант | Проблема |
|---|---|
| JOIN по схемам | Запрещено границами модулей |
| 4 синхронных вызова фасадов на каждый запрос списка | N+1, temporal coupling, после выделения — каскад отказов |
| **Read model `order_summaries`** в модуле Orders, наполняется событиями `StockReserved`, `PaymentCaptured`, `NotificationSent` | Eventual consistency — и это приемлемо для этого экрана |

Это ровно стадия 5 [[pet project How to learn microservices|пет-проекта]] — но в монолите ты строишь её без брокера и с тем же outbox.

### Когда CQRS не нужен

- CRUD-модуль: форма = таблица = экран.
- Нет кросс-модульных экранов, чтение простое.
- Бизнес не может принять задержку (баланс счёта при списании) — читай из write model.
- Команда не готова мониторить лаг и делать rebuild.

### Read-your-writes

Пользователь оформил заказ → редирект на список → заказа нет (projector не успел). Решения: (1) после команды вернуть данные и показать оптимистично на клиенте; (2) для «своего» объекта читать write model, список — из read model; (3) вернуть версию/позицию и ждать, пока projection догонит (дорого). Обычно хватает (1) + (2).

## Практика

Read model в схеме Orders:

```csharp
internal sealed class OrderSummary
{
    public Guid OrderId { get; set; }
    public Guid CustomerId { get; set; }
    public string OrderStatus { get; set; } = "";
    public string StockStatus { get; set; } = "Pending";     // Pending / Reserved / Failed / Released
    public string PaymentStatus { get; set; } = "Pending";   // Pending / Captured / Failed / Refunded
    public decimal Total { get; set; }
    public string Currency { get; set; } = "";
    public DateTimeOffset UpdatedAt { get; set; }
    public long LastEventPosition { get; set; }               // для защиты от устаревших событий
}
```

Projector — обычные integration-обработчики с inbox (урок 8):

```csharp
internal sealed class OrderSummaryProjector(OrdersDbContext db, InboxGuard inbox) :
    IIntegrationEventHandler<StockReserved>,
    IIntegrationEventHandler<StockReservationFailed>,
    IIntegrationEventHandler<PaymentCaptured>
{
    public Task HandleAsync(StockReserved e, CancellationToken ct) =>
        Update(e.OrderId, s => s.StockStatus = "Reserved", ct);

    public Task HandleAsync(StockReservationFailed e, CancellationToken ct) =>
        Update(e.OrderId, s => s.StockStatus = "Failed", ct);

    public Task HandleAsync(PaymentCaptured e, CancellationToken ct) =>
        Update(e.OrderId, s => s.PaymentStatus = "Captured", ct);

    private async Task Update(Guid orderId, Action<OrderSummary> apply, CancellationToken ct)
    {
        var summary = await db.OrderSummaries.SingleOrDefaultAsync(s => s.OrderId == orderId, ct);
        if (summary is null) return;  // ⚠️ событие пришло раньше создания — в проде: ретрай позже, а не тихий return
        apply(summary);
        summary.UpdatedAt = DateTimeOffset.UtcNow;
        await db.SaveChangesAsync(ct);
    }
}
```

Создание строки summary — in-tx domain handler на `OrderSubmittedDomainEvent` в том же модуле (сильная консистентность внутри модуля, урок 8):

```csharp
internal sealed class CreateSummaryOnSubmit(OrdersDbContext db) : IDomainEventHandler<OrderSubmittedDomainEvent>
{
    public Task HandleAsync(OrderSubmittedDomainEvent e, CancellationToken ct)
    {
        db.OrderSummaries.Add(new OrderSummary
        {
            OrderId = e.OrderId.Value, CustomerId = e.CustomerId, OrderStatus = "Submitted",
            Total = e.Total.Amount, Currency = e.Total.Currency, UpdatedAt = e.OccurredAt,
        });
        return Task.CompletedTask;   // SaveChanges сделает внешний вызов
    }
}
```

Чтение — тривиальный SQL без JOIN через модули:

```csharp
group.MapGet("/my", async (Guid customerId, NpgsqlDataSource ds, CancellationToken ct) =>
{
    await using var conn = await ds.OpenConnectionAsync(ct);
    var rows = await conn.QueryAsync<OrderSummaryView>(
        """
        SELECT order_id, order_status, stock_status, payment_status, total, currency, updated_at
        FROM orders.order_summaries WHERE customer_id = @customerId
        ORDER BY updated_at DESC LIMIT 50
        """, new { customerId });
    return TypedResults.Ok(rows);
});
```

Rebuild: read model должна уметь пересобираться. В уровне 2 без Event Sourcing это значит «собрать заново из текущего состояния через фасады модулей» (одноразовая джоба) или «переиграть integration events из архива outbox» — значит, обработанные outbox-сообщения стоит хранить дольше, чем кажется.

## Грабли

> [!warning] CQRS на весь проект «для архитектуры»
> Отдельные хранилища и projectors для CRUD-модулей — сложность без пользы. CQRS — решение для конкретного экрана/модуля.

> [!warning] Нет мониторинга лага
> Projector тихо упал — экраны показывают вчерашний статус, и никто не знает. Метрика «возраст последнего обработанного события» + алерт.

> [!warning] Команда читает read model для решения
> «Проверим в `order_summaries`, оплачен ли заказ, прежде чем отгрузить» — решение по устаревшим данным. Решения — только по write model владельца.

> [!warning] Out-of-order события
> `PaymentCaptured` пришёл раньше `StockReserved` — projector должен быть коммутативным (каждое событие обновляет своё поле) или проверять версию/позицию.

> [!warning] Кэш как скрытый CQRS
> Redis-кэш ответов — это тоже read model с лагом и инвалидацией. Те же вопросы: кто инвалидирует, сколько допустимо staleness. См. [[Caching Patterns — архитектура и согласованность]].

## 💡 Архитектор-угол

CQRS — инструмент для **несимметричных требований**: запись требует корректности, чтение — скорости и удобной формы. Решение принимается **на уровне экрана/сценария** с бизнесом: «этот список может отставать на 2 секунды — да/нет?». Фиксируй это как нефункциональное требование (freshness SLO) и мониторь. Для агентских проектов на Umbraco ты уже делаешь CQRS уровня 3, не называя его так: Examine/Elasticsearch-индекс, наполняемый notification handlers, — это read model (см. [[Elasticsearch — обучающий гайд]]).

## Самопроверка

> [!question]- Требует ли CQRS Event Sourcing?
> Нет. Read models можно строить из integration events, из outbox, из CDC или даже из запросов к write model. ES — отдельное, более дорогое решение.

> [!question]- Когда нужен уровень 2 (read model из событий)?
> Когда экран собирает данные нескольких модулей/контекстов или требует тяжёлой денормализации, и бизнес принимает небольшую задержку.

> [!question]- Почему нельзя принимать решения по read model?
> Она может быть устаревшей; инварианты проверяются только по write model владельца данных.

> [!question]- Как решить проблему read-your-writes?
> Вернуть результат команды и показать его на клиенте; для собственного объекта читать write model; при необходимости — ждать позиции projection.

> [!question]- Что нужно, чтобы read model можно было пересобрать?
> Источник истины для переигрывания: архив событий/outbox, event store или способ собрать состояние из write models; плюс идемпотентный projector.

## Задание

- [ ] Добавь `order_summaries` в Orders и projector для событий Inventory и Payments.
- [ ] Endpoint `GET /orders/my` читает только read model.
- [ ] Метрика лага: `now − max(updated_at)` по последним событиям или возраст последнего обработанного outbox-сообщения; выведи в Aspire Dashboard.
- [ ] Напиши джобу rebuild (`dotnet run -- rebuild-summaries`) и проверь, что результат совпадает с «живой» read model.
