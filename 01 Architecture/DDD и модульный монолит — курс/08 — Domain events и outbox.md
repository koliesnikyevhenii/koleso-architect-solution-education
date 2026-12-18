[[07 — Контракты модулей и интеграция|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Vertical slices vs layered]]

# Урок 8 — Domain events и outbox

> [!summary] Коротко
> **Domain event** — факт внутри модели, который агрегат «поднимает» при изменении (`OrderSubmittedDomainEvent`). Его обрабатывают внутри модуля — обычно **в той же транзакции** (обновить другой агрегат того же модуля, read model). Для других модулей domain event **транслируется в integration event**, который пишется в **outbox-таблицу модуля** в той же транзакции и доставляется подписчикам фоновым процессом. Получатели защищаются **inbox**-таблицей (идемпотентность), потому что доставка — at-least-once. Даже внутри одного процесса это нужно: иначе падение между `SaveChanges` и вызовом подписчика теряет событие.

## Цель

Реализовать в Shop цепочку `агрегат → domain event → (in-tx handlers) → integration event → outbox → dispatcher → inbox → handler` и понимать, где какие гарантии.

## Термины

- **Domain event dispatch** — вызов обработчиков domain events (до или после коммита).
- **Outbox** — таблица исходящих сообщений в схеме модуля, пишется атомарно с бизнес-данными. Подробно — [[Transactional Outbox]].
- **Inbox** — таблица обработанных сообщений у получателя: `(MessageId, Handler)` уникальный ключ. См. [[Idempotency]].
- **At-least-once** — сообщение доставится, возможно больше одного раза. См. [[At-Least-Once Delivery]].
- **Dispatcher / relay** — фоновый процесс, читающий outbox и доставляющий сообщения.
- **SaveChangesInterceptor** — хук EF Core, в котором удобно собирать события.

## Теория

### Почему наивный вариант ломается

```csharp
await db.SaveChangesAsync(ct);                 // заказ сохранён
await bus.Publish(new OrderSubmitted(...));    // 💥 процесс упал здесь — Inventory не узнает
```

И наоборот: опубликовать до коммита — подписчик увидит событие о заказе, которого нет (транзакция откатилась). В монолите кажется, что «это всё в одном процессе, что может пойти не так» — деплой посреди запроса, OOM, таймаут БД после публикации.

### Полная цепочка

```mermaid
sequenceDiagram
    participant H as SubmitOrder handler
    participant A as Order aggregate
    participant I as Interceptor
    participant DB as Postgres (schema orders)
    participant D as Outbox dispatcher (BackgroundService)
    participant R as Inventory handler
    participant IN as inbox (schema inventory)
    H->>A: order.Submit()
    A-->>A: Raise(OrderSubmittedDomainEvent)
    H->>I: SaveChangesAsync
    I->>I: domain handlers (in-tx)
    I->>DB: INSERT orders + INSERT outbox_messages (одна транзакция)
    D->>DB: SELECT ... FOR UPDATE SKIP LOCKED
    D->>R: ReserveStock (command, MessageId)
    R->>IN: INSERT inbox(MessageId, handler) — уникальный ключ
    R->>R: бизнес-логика + SaveChanges (одна транзакция с inbox)
    D->>DB: UPDATE outbox SET processed_at
```

### Domain vs integration event — где граница

| | Domain event | Integration event |
|---|---|---|
| Видимость | Внутри модуля, `internal` | Публичный, в `*.Contracts` |
| Содержимое | Может содержать VO/ID-типы модели | Примитивы, стабильная схема |
| Обработка | Синхронно в транзакции (обычно) | Асинхронно через outbox |
| Изменение | Свободно (рефакторинг) | Версионирование |
| Пример | `OrderSubmittedDomainEvent(OrderId, Money)` | `OrderSubmitted(Guid OrderId, decimal Total, string Currency)` |

Не каждый domain event становится integration event — только то, что нужно другим. Трансляция — явный маппер в модуле.

### Варианты dispatch domain events

1. **До коммита, в той же транзакции** (в interceptor `SavingChangesAsync`) — побочные эффекты атомарны. Но обработчики должны работать только с данными своего модуля.
2. **После коммита** — eventual consistency даже внутри модуля; нужен outbox, иначе потеря.

Для Shop: domain handlers — до коммита; кросс-модульное — только integration events через outbox.

## Практика

Interceptor: собирает domain events, вызывает внутренние обработчики, транслирует в outbox.

```csharp
internal sealed class DomainEventsInterceptor(IServiceProvider sp) : SaveChangesInterceptor
{
    public override async ValueTask<InterceptionResult<int>> SavingChangesAsync(
        DbContextEventData data, InterceptionResult<int> result, CancellationToken ct = default)
    {
        var db = data.Context!;
        // цикл: обработчики могут поднять новые события
        while (true)
        {
            var roots = db.ChangeTracker.Entries<IHasDomainEvents>()
                .Select(e => e.Entity).Where(e => e.DomainEvents.Count > 0).ToList();
            if (roots.Count == 0) break;

            var events = roots.SelectMany(r => r.DomainEvents).ToList();
            roots.ForEach(r => r.ClearDomainEvents());

            foreach (var e in events)
            {
                await DispatchDomainEventAsync(e, ct);                 // in-tx handlers
                foreach (var integration in sp.GetRequiredService<IIntegrationEventMapper>().Map(e))
                    db.Set<OutboxMessage>().Add(OutboxMessage.From(integration));
            }
        }
        return await base.SavingChangesAsync(data, result, ct);
    }

    private async Task DispatchDomainEventAsync(IDomainEvent e, CancellationToken ct)
    {
        var handlerType = typeof(IDomainEventHandler<>).MakeGenericType(e.GetType());
        foreach (dynamic handler in sp.GetServices(handlerType))
            await handler.HandleAsync((dynamic)e, ct);
    }
}
```

Outbox-сообщение:

```csharp
internal sealed class OutboxMessage
{
    public Guid Id { get; init; }                 // = MessageId для inbox получателя
    public string Type { get; init; } = null!;    // "Shop.Orders.OrderSubmitted.v1"
    public string Payload { get; init; } = null!; // jsonb
    public DateTimeOffset OccurredAt { get; init; }
    public DateTimeOffset? ProcessedAt { get; set; }
    public int Attempts { get; set; }
    public string? LastError { get; set; }

    public static OutboxMessage From(IIntegrationEvent e) => new()
    {
        Id = Guid.CreateVersion7(),
        Type = IntegrationEventTypes.NameOf(e.GetType()),   // стабильное имя, НЕ AssemblyQualifiedName
        Payload = JsonSerializer.Serialize(e, e.GetType(), JsonOptions.Contracts),
        OccurredAt = DateTimeOffset.UtcNow,
    };
}
```

Dispatcher — по одному на модуль (у каждого своя схема):

```csharp
internal sealed class OrdersOutboxDispatcher(IServiceScopeFactory scopes, ILogger<OrdersOutboxDispatcher> log)
    : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        while (await timer.WaitForNextTickAsync(stop))
        {
            await using var scope = scopes.CreateAsyncScope();
            var db = scope.ServiceProvider.GetRequiredService<OrdersDbContext>();
            var bus = scope.ServiceProvider.GetRequiredService<IInProcessDispatcher>();

            await using var tx = await db.Database.BeginTransactionAsync(stop);
            var batch = await db.OutboxMessages
                .FromSql($"""
                    SELECT * FROM orders.outbox_messages
                    WHERE processed_at IS NULL AND attempts < 10
                    ORDER BY occurred_at
                    LIMIT 50
                    FOR UPDATE SKIP LOCKED
                    """)
                .ToListAsync(stop);

            foreach (var msg in batch)
            {
                try
                {
                    await bus.DispatchAsync(msg.Id, msg.Type, msg.Payload, stop);
                    msg.ProcessedAt = DateTimeOffset.UtcNow;
                }
                catch (Exception ex)
                {
                    msg.Attempts++;
                    msg.LastError = ex.Message;
                    log.LogWarning(ex, "Outbox message {Id} failed (attempt {N})", msg.Id, msg.Attempts);
                }
            }
            await db.SaveChangesAsync(stop);
            await tx.CommitAsync(stop);
        }
    }
}
```

> ⚠️ Упрощение: если обработчик подписчика упал, остальные подписчики того же сообщения уже отработали — при повторе они получат его снова. Именно поэтому inbox у **каждого** обработчика обязателен. В продакшене чаще берут готовый outbox (MassTransit EF outbox, Wolverine durable inbox/outbox) — но один раз написать самому полезно.

Inbox у получателя (Inventory):

```csharp
internal sealed class InboxGuard(InventoryDbContext db)
{
    public async Task<bool> TryBeginAsync(Guid messageId, string handler, CancellationToken ct)
    {
        // уникальный индекс (message_id, handler); вставка в той же транзакции, что и бизнес-изменение
        var inserted = await db.Database.ExecuteSqlAsync($"""
            INSERT INTO inventory.inbox_messages (message_id, handler, processed_at)
            VALUES ({messageId}, {handler}, now())
            ON CONFLICT DO NOTHING
            """, ct);
        return inserted == 1;
    }
}
```

## Грабли

> [!warning] Тип сообщения = имя CLR-типа
> `AssemblyQualifiedName` в outbox ломается при переименовании namespace или выделении модуля в сервис. Храни стабильное логическое имя с версией: `Shop.Orders.OrderSubmitted.v1`.

> [!warning] Обработчик domain event трогает чужой модуль
> In-tx handler в Orders, который через фасад изменяет Inventory, — снова транзакция через границу. Кросс-модульное — только integration event.

> [!warning] Порядок сообщений
> Dispatcher с несколькими инстансами и `SKIP LOCKED` не гарантирует порядок. Если порядок важен (по агрегату) — партиционируй по aggregate ID или делай обработчики терпимыми к перестановке (проверка состояния/версии).

> [!warning] Outbox растёт бесконечно
> Нужна очистка обработанных (`processed_at < now() - 7 days`) и алерт на «застрявшие» (`attempts >= 10`). Это операционная часть, её забывают.

> [!warning] «У нас монолит, outbox не нужен»
> Нужен ровно тогда, когда кросс-модульная реакция асинхронна. Альтернатива — синхронные обработчики в той же транзакции, но это сцепляет модули и ломает выделение.

## 💡 Архитектор-угол

Outbox + inbox — это **контракт надёжности** между модулями: «событие не теряется, дубликат не вредит». Зафиксируй его в архитектурных принципах проекта и в definition of done для любого нового обработчика (есть inbox? идемпотентен?). Хорошая новость: если модули уже работают через outbox, выделение сервиса (урок 12) меняет только dispatcher — вместо in-process он публикует в RabbitMQ/Service Bus/SQS. Это и есть смысл «спроектировать монолит как будто сеть уже есть».

## Самопроверка

> [!question]- Зачем outbox, если всё в одном процессе и одной БД?
> Доставка подписчикам происходит после коммита; процесс может упасть между коммитом и доставкой. Outbox делает намерение отправить частью транзакции.

> [!question]- Чем inbox отличается от проверки состояния агрегата?
> Inbox — универсальная защита от повторной обработки одного сообщения конкретным обработчиком. Проверка состояния («уже Submitted?») — доменная идемпотентность. Хорошо иметь обе.

> [!question]- Где вызывать domain event handlers — до или после коммита?
> Внутри модуля обычно до коммита в той же транзакции (атомарность). Кросс-модульные реакции — после, через outbox.

> [!question]- Почему тип сообщения в outbox — логическое имя, а не CLR-тип?
> CLR-имя меняется при рефакторинге и выделении сервиса; логическое имя с версией — часть контракта.

> [!question]- Что даёт `FOR UPDATE SKIP LOCKED`?
> Несколько инстансов dispatcher'а берут разные строки без блокировки друг друга — горизонтальное масштабирование без двойной доставки одной пачки.

## Задание

- [ ] Замени наивный publisher из урока 7 на outbox: `outbox_messages` в каждой схеме, interceptor, dispatcher на модуль.
- [ ] Добавь inbox в Inventory и Orders; все integration-обработчики используют `InboxGuard`.
- [ ] Эксперимент: поставь `Environment.FailFast` в dispatcher после доставки, но до `ProcessedAt` — перезапусти и убедись, что дубликат отброшен inbox'ом.
- [ ] Метрики: размер outbox и возраст самого старого сообщения (OpenTelemetry `ObservableGauge`) — видно в Aspire Dashboard. См. [[Observability]].
