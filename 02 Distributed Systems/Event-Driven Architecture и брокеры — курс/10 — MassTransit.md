[[09 — AsyncAPI|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — DLQ, poison messages и replay]]

# Урок 10 — MassTransit

> [!summary] Коротко
> MassTransit — .NET-фреймворк поверх брокеров (RabbitMQ, Azure Service Bus, Amazon SQS/SNS, Kafka/Event Hubs через Riders, in-memory, SQL-транспорт): **consumers** с DI-scope на сообщение, **топология** (exchanges/queues создаются из типов), **retry / redelivery / error queues**, **sagas как state machines** с персистентностью и **transactional outbox/inbox** на EF Core. Всё, что мы руками строили в уроках 2–7, здесь — конфигурация. Важно для ADR: **MassTransit v9 — коммерческий**, v8 остаётся open source (Apache 2.0) с обслуживанием, по заявлению авторов, как минимум до конца 2026 (проверено 2026-12-18).

## Цель

Понимать, что именно делает MassTransit (чтобы не считать его магией), уметь собрать consumer + saga + outbox, и аргументированно решить: MassTransit v9 (лицензия), v8, альтернатива (Wolverine, NServiceBus, Rebus, Brighter) или «сырой» клиент.

## Термины

- **Consumer** — класс `IConsumer<T>`; один экземпляр и DI-scope на сообщение.
- **Receive endpoint** — очередь + набор consumer'ов; `ConfigureEndpoints` создаёт их по соглашениям.
- **Publish vs Send** — событие на fan-out exchange типа / команда в конкретную очередь.
- **Message retry / delayed redelivery** — немедленные повторы в памяти / повтор через брокер с задержкой.
- **`_error` / `_skipped` queues** — куда уходят упавшие / никем не обработанные сообщения.
- **Saga state machine** — `MassTransitStateMachine<TState>`: состояния, события, переходы, корреляция.
- **Bus outbox / consumer outbox (inbox)** — EF Core-таблицы `OutboxMessage`, `OutboxState`, `InboxState`.
- **Rider** — подключение Kafka / Event Hubs рядом с основным транспортом.

## Теория

### Что делает фреймворк за вас

```mermaid
flowchart LR
    subgraph App[Orders.Api]
      H[Endpoint] -->|IPublishEndpoint.Publish| BO[(Bus outbox<br/>EF Core)]
    end
    BO -->|delivery service| X{{exchange<br/>EventLab.Contracts:OrderPlacedV1}}
    X --> Q1[queue: order-state]
    X --> Q2[queue: analytics-order-placed]
    Q1 --> SM[OrderStateMachine<br/>saga repo: Postgres]
    Q2 --> C[OrderPlacedConsumer<br/>inbox dedup]
    C -. исключение .-> R[retry → redelivery] -. исчерпано .-> E[analytics-order-placed_error]
```

| Ручная реализация (уроки 2–7) | MassTransit |
|---|---|
| Декларация exchange/queue/binding | Из типов сообщений и consumer'ов |
| `BasicAck` после `SaveChanges` | Ack после успешного `Consume` |
| DI-scope per message | Встроено |
| Retry, DLQ | `UseMessageRetry`, `UseDelayedRedelivery`, `_error`-очередь |
| Outbox + relay | `AddEntityFrameworkOutbox` + `UseBusOutbox` |
| Inbox | Тот же outbox на стороне consumer'а (`InboxState`) |
| OTel | `ActivitySource` «MassTransit» из коробки |
| Сага | State machine + repository (EF Core, Redis, Mongo…) |

### Sagas: оркестрация на брокере

State machine — долгоживущий процесс, коррелированный по id (`OrderId`). Каждое событие загружает экземпляр из репозитория, применяет переход, сохраняет. Конкурентный доступ — optimistic/pessimistic concurrency репозитория. Сравнение подходов к долгим процессам — в [[Saga Pattern]] и [[Durable Execution]]:

| | MassTransit saga | Durable execution (Temporal, Durable Functions) |
|---|---|---|
| Модель | События → переходы автомата | Код-workflow, состояние = история выполнения |
| Таймауты | Schedule (через delayed messages / Quartz / Hangfire) | `Timer` / `Sleep` в коде |
| Видимость | Таблица состояний | UI с историей каждого шага |
| Когда | Реакция на события 3–10 шагов, уже есть брокер | Сложные ветвления, длительные процессы с человеком |

### Лицензия и выбор (2026-12)

| Вариант | Лицензия | Заметки |
|---|---|---|
| MassTransit v9 | Коммерческая | Поддержка, новые фичи; стоимость — на сайте ⚠️ |
| MassTransit v8 | Apache 2.0 | Работает; обслуживание «как минимум до конца 2026» — на горизонте проекта это **риск** |
| Wolverine (JasperFx) | MIT ⚠️ | Messaging + mediator, outbox/inbox, сильная интеграция с Marten/EF Core |
| NServiceBus | Коммерческая | Зрелый, sagas, ServiceControl/ServicePulse для эксплуатации |
| Rebus / Brighter | Open source ⚠️ | Легче, меньше «магии» |
| Сырой клиент + свой outbox | — | Полный контроль, больше кода (уроки 2–7) |

## Практика

Регистрация (MassTransit 8.x; в v9 API в основном совместим ⚠️):

```csharp
builder.Services.AddDbContext<OrdersDb>(o => o.UseNpgsql(cs));

builder.Services.AddMassTransit(x =>
{
    x.SetKebabCaseEndpointNameFormatter();

    x.AddEntityFrameworkOutbox<OrdersDb>(o =>
    {
        o.UsePostgres();
        o.UseBusOutbox();                       // Publish из API → в outbox, а не в брокер
        o.QueryDelay = TimeSpan.FromSeconds(1);
        o.DuplicateDetectionWindow = TimeSpan.FromDays(7);   // inbox
    });

    x.AddConsumer<OrderPlacedAnalyticsConsumer, OrderPlacedAnalyticsConsumerDefinition>();

    x.AddSagaStateMachine<OrderStateMachine, OrderState>()
        .EntityFrameworkRepository(r =>
        {
            r.ExistingDbContext<OrdersDb>();
            r.UsePostgres();
            r.ConcurrencyMode = ConcurrencyMode.Optimistic;
        });

    x.UsingRabbitMq((ctx, cfg) =>
    {
        cfg.Host("localhost", "/", h => { h.Username("guest"); h.Password("guest"); });
        cfg.UseDelayedRedelivery(r => r.Intervals(TimeSpan.FromMinutes(1), TimeSpan.FromMinutes(5)));
        cfg.UseMessageRetry(r => r.Exponential(3, TimeSpan.FromMilliseconds(200),
                                               TimeSpan.FromSeconds(5), TimeSpan.FromMilliseconds(200)));
        cfg.ConfigureEndpoints(ctx);
    });
});
```

> Для delayed redelivery в RabbitMQ нужен плагин delayed message exchange или транспортная поддержка ⚠️ — проверь в документации версии.

Consumer + definition:

```csharp
public sealed class OrderPlacedAnalyticsConsumer(AnalyticsDb db) : IConsumer<OrderPlacedV1>
{
    public async Task Consume(ConsumeContext<OrderPlacedV1> ctx)
    {
        var e = ctx.Message;
        db.DailyRevenue.Upsert(e.OccurredAt.Date, e.Currency, e.Total);
        await db.SaveChangesAsync(ctx.CancellationToken);
    }
}

public sealed class OrderPlacedAnalyticsConsumerDefinition : ConsumerDefinition<OrderPlacedAnalyticsConsumer>
{
    protected override void ConfigureConsumer(IReceiveEndpointConfigurator ep,
        IConsumerConfigurator<OrderPlacedAnalyticsConsumer> c, IRegistrationContext ctx)
    {
        ep.PrefetchCount = 32;
        ep.UseMessageRetry(r => r.Ignore<ValidationException>().Interval(3, 500));
        ep.UseEntityFrameworkOutbox<AnalyticsDb>(ctx);   // inbox для этого endpoint
    }
}
```

State machine заказа:

```csharp
public sealed class OrderState : SagaStateMachineInstance
{
    public Guid CorrelationId { get; set; }        // = OrderId
    public string CurrentState { get; set; } = default!;
    public decimal Total { get; set; }
    public Guid? PaymentTimeoutTokenId { get; set; }
    public uint RowVersion { get; set; }
}

public sealed class OrderStateMachine : MassTransitStateMachine<OrderState>
{
    public State AwaitingPayment { get; private set; } = default!;
    public State Paid { get; private set; } = default!;
    public State Cancelled { get; private set; } = default!;

    public Event<OrderPlacedV1> Placed { get; private set; } = default!;
    public Event<PaymentCapturedV1> PaymentCaptured { get; private set; } = default!;
    public Schedule<OrderState, PaymentTimeout> PaymentTimeoutSchedule { get; private set; } = default!;

    public OrderStateMachine()
    {
        InstanceState(x => x.CurrentState);
        Event(() => Placed, e => e.CorrelateById(m => m.Message.OrderId));
        Event(() => PaymentCaptured, e => e.CorrelateById(m => m.Message.OrderId));
        Schedule(() => PaymentTimeoutSchedule, s => s.PaymentTimeoutTokenId,
                 s => { s.Delay = TimeSpan.FromMinutes(15); s.Received = r => r.CorrelateById(m => m.Message.OrderId); });

        Initially(
            When(Placed)
                .Then(c => c.Saga.Total = c.Message.Total)
                .Send(new Uri("queue:charge-payment"),
                      c => new ChargePaymentV1(Guid.NewGuid(), c.Message.OrderId, c.Message.Total, c.Message.Currency))
                .Schedule(PaymentTimeoutSchedule, c => new PaymentTimeout(c.Saga.CorrelationId))
                .TransitionTo(AwaitingPayment));

        During(AwaitingPayment,
            When(PaymentCaptured).Unschedule(PaymentTimeoutSchedule).TransitionTo(Paid),
            When(PaymentTimeoutSchedule.Received)
                .Publish(c => new OrderCancelledV1(Guid.NewGuid(), DateTimeOffset.UtcNow, c.Saga.CorrelationId, "PaymentTimeout"))
                .TransitionTo(Cancelled));

        SetCompletedWhenFinalized();
    }
}
```

## Грабли

> [!warning] Retry внутри + retry брокера + retry Polly
> `UseMessageRetry(5)` × `UseDelayedRedelivery(3)` × Polly-retry на HTTP внутри consumer'а = до 60+ вызовов зависимости на одно сообщение. Считайте amplification (см. [[Distributed Systems Resilience — курс/00 — Оглавление|Resilience — курс]], урок 3).

> [!warning] Publish в API без bus outbox
> `IPublishEndpoint.Publish` после `SaveChanges` без `UseBusOutbox` — тот же dual write из урока 6.

> [!warning] Сага с бизнес-логикой
> State machine — координатор. Расчёты, HTTP-вызовы и тяжёлая логика — в consumer'ах/сервисах; иначе сага превращается в нетестируемый монолит с блокировками строки состояния.

> [!warning] Лицензия обнаружена на проде
> Обновили пакет до 9.x по Dependabot — получили коммерческую зависимость без договора. Зафиксировать major-версию и решение в ADR.

## 💡 Архитектор-угол

Фреймворк messaging — это **стандарт команды**: одинаковые retry, error-queues, outbox, телеметрия во всех сервисах. Это ценнее экономии строк. Но после смены лицензии решение стало экономическим: посчитай стоимость v9 на число сервисов/команд против стоимости поддержки своего тонкого слоя (outbox + consumer host + retry) или миграции на Wolverine. Для агентства с короткими проектами под клиента важно ещё и *кто платит за лицензию после передачи проекта*.

## Самопроверка

> [!question]- Чем Publish отличается от Send в MassTransit?
> Publish — событие на exchange типа, получат все подписанные endpoint'ы (0..N). Send — команда в конкретный адрес очереди (ровно один получатель-владелец).

> [!question]- Что делает `UseBusOutbox`?
> Перехватывает Publish/Send вне consumer'а (например, в API), сохраняет сообщения в outbox-таблицу в той же транзакции DbContext; фоновый delivery service отправляет их в брокер.

> [!question]- Чем message retry отличается от delayed redelivery?
> Retry — немедленные повторы в памяти, сообщение не возвращается в брокер. Redelivery — сообщение возвращается в брокер с задержкой, освобождая consumer и переживая рестарт.

> [!question]- Когда сага MassTransit хуже durable execution?
> Много ветвлений, ожидание человека, длинные (дни/недели) процессы с богатой историей и необходимостью визуализации — там проще код-workflow (Temporal, Durable Functions).

> [!question]- Какой риск у MassTransit v8 в новом проекте на 2027 год?
> Официальное обслуживание v8 заявлено как минимум до конца 2026; дальше — без гарантий патчей безопасности. Нужен план: лицензия v9, альтернатива или поддержка форка.

## Задание

- [ ] Ветка `masstransit` EventLab: переписать Orders.Relay + Analytics на MassTransit (RabbitMQ), outbox/inbox на Postgres.
- [ ] Реализовать `OrderStateMachine` с таймаутом оплаты; сымитировать Payments, который отвечает в 50% случаев.
- [ ] Подключить Kafka Rider для `orders.v1` рядом с RabbitMQ.
- [ ] Сравнить объём кода и поведение при падениях с «ручной» веткой; записать вывод для ADR урока 14 (включая лицензию).
