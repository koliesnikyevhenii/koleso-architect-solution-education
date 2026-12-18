# Пет-проект: микросервисы на .NET Aspire + MassTransit

Цель — отработать паттерны по нарастающей, добавляя по одному на стадию. Не пытайся собрать всё сразу: каждая стадия должна работать и быть закоммичена отдельно, чтобы потом видеть разницу.

**Домен.** Берём классический `Order processing` — он лучше всего показывает саги и компенсации (откатить платёж, вернуть товар на склад). Если хочешь ближе к своей теме, тот же скелет легко переименовать в контентный пайплайн: `ArticleSubmitted → Moderation → Enrichment → Published → Notified`. Семантика компенсаций та же.

**Сервисы:**

- `Orders.Api` — приём и состояние заказов, оркестратор саги
- `Inventory.Api` — резерв/освобождение товара
- `Payments.Api` — списание/возврат
- `Notifications.Api` — отправка уведомлений (тут будут внешние вызовы → resilience)
- `Gateway` — YARP, единая точка входа
- `AppHost` — Aspire-оркестрация
- `Shared.Contracts` — общие сообщения (события/команды), никакой бизнес-логики

---

## Стадия 0 — Скелет на Aspire + намеренно синхронный вызов

**Что учишь:** структуру Aspire, service discovery, gateway, и _почему синхронные вызовы между сервисами — плохо_ (увидишь сам на стадии 1).

`AppHost/Program.cs`:

```csharp
var builder = DistributedApplication.CreateBuilder(args);

var orders = builder.AddProject<Projects.Orders_Api>("orders");
var inventory = builder.AddProject<Projects.Inventory_Api>("inventory");

builder.AddProject<Projects.Gateway>("gateway")
    .WithReference(orders)
    .WithReference(inventory);

builder.Build().Run();
```

`Gateway` — YARP через `appsettings.json` + `builder.Services.AddReverseProxy()`.

На этой стадии `Orders.Api` при создании заказа **синхронно** дёргает `Inventory.Api` по HTTP. Запусти, положи Inventory (просто выключи проект) и посмотри, как падает создание заказа. Это и есть проблема, которую решаем дальше.

---

## Стадия 1 — Асинхронная коммуникация через MassTransit + RabbitMQ

**Что учишь:** event-driven, развязку сервисов, разницу команда/событие.

Добавь брокер в AppHost:

```csharp
var rabbitmq = builder.AddRabbitMQ("messaging");

var orders = builder.AddProject<Projects.Orders_Api>("orders")
    .WithReference(rabbitmq);
var inventory = builder.AddProject<Projects.Inventory_Api>("inventory")
    .WithReference(rabbitmq);
```

В `Shared.Contracts` — события (факты в прошедшем времени) и команды (повеление):

```csharp
public record OrderSubmitted(Guid OrderId, Guid ProductId, int Quantity, decimal Amount);
public record ReserveStock(Guid OrderId, Guid ProductId, int Quantity); // команда
public record StockReserved(Guid OrderId);
public record StockReservationFailed(Guid OrderId, string Reason);
```

Регистрация в каждом сервисе:

```csharp
builder.Services.AddMassTransit(x =>
{
    x.AddConsumer<ReserveStockConsumer>();
    x.UsingRabbitMq((ctx, cfg) =>
    {
        cfg.Host(builder.Configuration.GetConnectionString("messaging"));
        cfg.ConfigureEndpoints(ctx);
    });
});
```

Теперь `Orders.Api` публикует `OrderSubmitted` и не знает про Inventory вообще. Положи Inventory снова — заказ создастся, сообщения просто полежат в очереди и обработаются, когда сервис поднимется. Вот ради этого всё и затевалось.

> Правило: команды (`ReserveStock`) шлёшь конкретному получателю через `Send`, события (`OrderSubmitted`) — `Publish`, их слушает кто хочет.

---

## Стадия 2 — Своя БД у каждого сервиса (database-per-service)

**Что учишь:** главную и самую болезненную границу. Общая база = распределённый монолит.

```csharp
var pg = builder.AddPostgres("postgres");
var ordersDb = pg.AddDatabase("ordersdb");
var inventoryDb = pg.AddDatabase("inventorydb");
```

Каждый сервис — свой `DbContext`, свои миграции EF Core, никаких внешних ключей между базами. Если Orders нужны данные Inventory — он держит свою локальную копию (денормализацию), обновляемую через события. Это переучивает после монолита, но это и есть суть.

---

## Стадия 3 — Transactional Outbox

**Что учишь:** надёжную публикацию. Проблема: записать в БД и опубликовать событие атомарно нельзя — между ними сервис может упасть, и состояние разъедется.

MassTransit умеет outbox из коробки:

```csharp
x.AddEntityFrameworkOutbox<OrdersDbContext>(o =>
{
    o.UsePostgres();
    o.UseBusOutbox();      // Publish/Send пишутся в таблицу в той же транзакции
});
```

Теперь событие сохраняется в outbox-таблицу в одной транзакции с бизнес-данными, а фоновый процесс доставляет его в брокер. **Атомарность есть — а вот «дублей нет» неверно.** Outbox даёт гарантию **at-least-once**: событие точно не потеряется, но может прийти **больше одного раза**.

> [!warning] Почему outbox порождает дубли
> Delivery-процесс отправил сообщение в RabbitMQ и упал **до** того, как пометил строку outbox как отправленную → после рестарта он отправит её снова. Плюс сам брокер at-least-once: consumer обработал сообщение, а ack не дошёл → redelivery. Outbox решает проблему **потери**, но не проблему **повтора**. Поэтому каждая принимающая сторона обязана быть идемпотентной — см. [[At-Least-Once Delivery]], [[Idempotency]], [[Transactional Outbox]].

**Принимающая сторона — Inbox (дедупликация consumer'а).** В MassTransit тот же EF-outbox, подключённый на receive endpoint, работает и как inbox: `MessageId` входящего сообщения записывается в таблицу `InboxState` в той же транзакции, что и изменения consumer'а, повтор с тем же `MessageId` пропускается.

```csharp
x.AddEntityFrameworkOutbox<InventoryDbContext>(o =>
{
    o.UsePostgres();
    o.UseBusOutbox();
    o.DuplicateDetectionWindow = TimeSpan.FromMinutes(30); // сколько помнить обработанные MessageId
});

// inbox + outbox на всех consumer-эндпоинтах этого сервиса
x.AddConfigureEndpointsCallback((ctx, name, cfg) =>
{
    cfg.UseEntityFrameworkOutbox<InventoryDbContext>(ctx);
});
```

Inbox ловит только повтор **того же сообщения** (тот же `MessageId`). Если продюсер опубликовал логически одинаковое событие дважды с разными id, нужна ещё и **бизнес-идемпотентность**: уникальный ключ (`OrderId` в таблице резервов), upsert, проверка состояния («уже зарезервировано → ничего не делать»). Заложи это сразу — это отдельный навык.

> [!tip] Проверь на практике
> Сымитируй дубль: опубликуй одно и то же `ReserveStock` дважды (или убей процесс Inventory в середине обработки) и убедись, что резерв создаётся один раз.

> [!warning] ⚠️ Лицензия MassTransit
> MassTransit с v9 перешёл на коммерческую лицензию для продакшна (v8 остаётся open source, Apache 2.0). Для пет-проекта это не мешает, но для рабочих проектов — проверь текущие условия на masstransit.io (⚠️ условия записаны по памяти) перед выбором; альтернативы — Wolverine, Rebus, NServiceBus, «голый» RabbitMQ.Client.

---

## Стадия 4 — Saga (state machine) с компенсациями

**Что учишь:** распределённую транзакцию без 2PC. Это кульминация.

Процесс заказа: зарезервировать товар → списать оплату → подтвердить. Если оплата не прошла — _компенсация_: вернуть товар на склад. Оркестрацию ведёт сага в `Orders.Api`.

```csharp
public class OrderState : SagaStateMachineInstance
{
    public Guid CorrelationId { get; set; }
    public string CurrentState { get; set; } = null!;
    public Guid ProductId { get; set; }
    public int Quantity { get; set; }
    public decimal Amount { get; set; }
}

public class OrderStateMachine : MassTransitStateMachine<OrderState>
{
    public State AwaitingStock { get; private set; } = null!;
    public State AwaitingPayment { get; private set; } = null!;

    public Event<OrderSubmitted> Submitted { get; private set; } = null!;
    public Event<StockReserved> StockReserved { get; private set; } = null!;
    public Event<PaymentFailed> PaymentFailed { get; private set; } = null!;

    public OrderStateMachine()
    {
        InstanceState(x => x.CurrentState);

        Initially(
            When(Submitted)
                .Then(c => { c.Saga.ProductId = c.Message.ProductId; /* ... */ })
                .Send(new Uri("queue:inventory"),
                      c => new ReserveStock(c.Saga.CorrelationId, c.Saga.ProductId, c.Saga.Quantity))
                .TransitionTo(AwaitingStock));

        During(AwaitingStock,
            When(StockReserved)
                .Send(new Uri("queue:payments"),
                      c => new ChargePayment(c.Saga.CorrelationId, c.Saga.Amount))
                .TransitionTo(AwaitingPayment));

        During(AwaitingPayment,
            When(PaymentFailed)
                // компенсация: вернуть товар
                .Send(new Uri("queue:inventory"),
                      c => new ReleaseStock(c.Saga.CorrelationId, c.Saga.ProductId, c.Saga.Quantity))
                .Finalize());
    }
}
```

Регистрация саги с персистентностью (важно — состояние саги тоже в БД):

```csharp
x.AddSagaStateMachine<OrderStateMachine, OrderState>()
    .EntityFrameworkRepository(r =>
    {
        r.ExistingDbContext<OrdersDbContext>();
        r.UsePostgres();
    });
```

Тут до тебя дойдёт eventual consistency на практике: между «оплата упала» и «товар вернулся» проходит время, и в этот момент система в промежуточном состоянии. Это нормально, к этому проектируешь UI и отчётность.

---

## Стадия 5 — Resilience + CQRS read-model

**Resilience.** `Notifications.Api` ходит во внешний API (почта/SMS) — оборачивай в Polly: retry с экспоненциальной задержкой + circuit breaker + timeout. В .NET 8+ есть `Microsoft.Extensions.Http.Resilience` поверх Polly:

```csharp
builder.Services.AddHttpClient("email")
    .AddStandardResilienceHandler();
```

**CQRS / read model.** Запрос «покажи заказ со статусом склада и оплаты» затрагивает три сервиса. Не делай синхронную агрегацию на лету — построй денормализованный read-model в `Orders.Api`, который наполняется из событий (`StockReserved`, `PaymentCharged`). Это тот же подход, что денормализация полей в Examine-индексе через notification handlers — здесь источник не контент, а доменные события. Прямая параллель с тем, что ты уже делал.

---

## Стадия 6 — Контейнеры и (опционально) Kubernetes

**Что учишь:** деплой. Aspire умеет генерировать артефакты развёртывания из той же модели AppHost.

> [!warning] ⚠️ Проверь актуальный CLI перед стадией
> Раньше здесь были `azd init` и `dotnet run --project AppHost -- --publisher manifest` — это **устаревший** путь (JSON-манифест для azd). В современных версиях Aspire (9.4+ / 13.x) есть отдельный **Aspire CLI** (`aspire` — dotnet tool) с командами `aspire publish` (сгенерировать артефакты: docker-compose, Helm/k8s-манифесты, Bicep) и `aspire deploy` (сгенерировать и сразу развернуть). Набор publishers и статус `deploy` (preview/GA) меняются от релиза к релизу — сверься с aspire.dev / learn.microsoft.com/dotnet/aspire перед тем, как делать стадию. Факты записаны 2026-12-18 по памяти, не проверены.

Окружение развёртывания описывается прямо в AppHost:

```csharp
// AppHost/Program.cs — пакет Aspire.Hosting.Docker
var compose = builder.AddDockerComposeEnvironment("compose");

// Kubernetes — пакет Aspire.Hosting.Kubernetes
// var k8s = builder.AddKubernetesEnvironment("k8s");

var orders = builder.AddProject<Projects.Orders_Api>("orders")
    .WithReference(rabbitmq)
    .WithExternalHttpEndpoints();
```

```bash
# Установить Aspire CLI (⚠️ проверь команду установки в доках)
dotnet tool install -g Aspire.Cli

# Docker Compose: сгенерировать docker-compose.yaml + .env в папку
aspire publish -o ./artifacts

# Сгенерировать и развернуть (Docker Compose локально / Azure Container Apps / k8s — зависит от окружения в AppHost)
aspire deploy
```

Сначала docker-compose локально. K8s бери только если хочешь именно его пощупать — для пет-проекта это уже про инфраструктуру, не про паттерны.

---

## Стадия 7 — ADR + C4 диаграммы

**Что учишь:** главный навык архитектора — не написать код, а **объяснить и зафиксировать решения**, чтобы через полгода (или новый человек в команде) понял, *почему* система устроена так.

**ADR (Architecture Decision Records).** Папка `docs/adr/` в репозитории, один файл на решение, формат Michael Nygard (или MADR):

```markdown
# ADR-003: Transactional Outbox через MassTransit EF Outbox

- Статус: Accepted (2026-12-18)
- Контекст: запись в БД и публикация события не атомарны; при падении между ними состояние разъезжается.
- Варианты: (1) publish после SaveChanges, (2) свой outbox + BackgroundService, (3) MassTransit EF Outbox, (4) CDC (Debezium).
- Решение: (3) — outbox + inbox из коробки, меньше своего кода.
- Последствия: + нет потерь событий; − at-least-once → все consumer'ы идемпотентны (inbox + бизнес-ключи);
  − зависимость от MassTransit (лицензия v9); − задержка доставки = интервал опроса outbox.
```

Минимальный набор ADR для этого проекта (по одному на стадию):

- [ ] ADR-001 — Асинхронное взаимодействие через брокер вместо синхронного HTTP (стадия 0 → 1)
- [ ] ADR-002 — Database-per-service, денормализация вместо межсервисных join'ов
- [ ] ADR-003 — Transactional Outbox + Inbox (at-least-once + идемпотентность)
- [ ] ADR-004 — Оркестрируемая сага в `Orders.Api` вместо хореографии
- [ ] ADR-005 — Resilience-политики для внешних вызовов + CQRS read-model
- [ ] ADR-006 — Способ деплоя (Compose vs k8s) и почему

**C4-диаграммы** — 3 уровня из 4 достаточно (Code-уровень не рисуют):

1. **System Context** — система целиком, пользователи, внешние системы (почта/SMS, платёжный провайдер).
2. **Container** — `Gateway`, `Orders.Api`, `Inventory.Api`, `Payments.Api`, `Notifications.Api`, RabbitMQ, базы данных; подписи на стрелках: протокол + sync/async.
3. **Component** — только для `Orders.Api`: API-слой, сага (state machine), outbox, read-model.
4. **Dynamic** (дополнительно) — sequence «заказ с неуспешной оплатой и компенсацией».

```mermaid
C4Container
    title Container diagram — Order processing
    Person(user, "Покупатель")
    System_Ext(sms, "Email/SMS провайдер")
    Container(gw, "Gateway", "YARP", "Единая точка входа")
    Container(orders, "Orders.Api", ".NET, MassTransit", "Заказы, сага, read-model")
    Container(inv, "Inventory.Api", ".NET", "Резервы товара")
    Container(pay, "Payments.Api", ".NET", "Списание/возврат")
    Container(notif, "Notifications.Api", ".NET + Polly", "Уведомления")
    ContainerQueue(mq, "RabbitMQ", "AMQP", "События и команды")
    ContainerDb(odb, "ordersdb", "PostgreSQL", "Заказы, saga state, outbox/inbox")
    ContainerDb(idb, "inventorydb", "PostgreSQL", "Склад, outbox/inbox")
    Rel(user, gw, "HTTPS")
    Rel(gw, orders, "HTTP")
    Rel(orders, odb, "EF Core")
    Rel(inv, idb, "EF Core")
    Rel(orders, mq, "Publish/Send (async)")
    Rel(mq, inv, "ReserveStock / ReleaseStock")
    Rel(mq, pay, "ChargePayment")
    Rel(mq, notif, "OrderCompleted")
    Rel(notif, sms, "HTTPS, retry + CB")
```

Инструменты: Mermaid `C4Container` прямо в Obsidian/README, **Structurizr DSL** (diagrams-as-code, один model → много views), draw.io с C4-шаблонами. Держи диаграммы **в репозитории рядом с кодом** и обновляй в том же PR, что меняет архитектуру.

> [!success] Стадия 7 готова, когда
> - [ ] в `docs/adr/` 5–6 ADR, у каждого есть «Варианты» и «Последствия» (включая минусы)
> - [ ] есть Context + Container диаграммы, и по Container можно объяснить путь заказа за 2 минуты
> - [ ] в README — ссылки на ADR и диаграммы; новый человек понимает проект без созвона

---

## Observability — включи с самого начала

Aspire даёт OpenTelemetry и дашборд из коробки. С первой же стадии добавь в каждый сервис `ServiceDefaults` (Aspire-шаблон сам кладёт) — получишь распределённый трейсинг через все сервисы и брокер. Открой dashboard и посмотри, как один заказ проходит сквозь саму сагу: без этого дебаг микросервисов невозможен, и это надо прочувствовать до того, как станет больно.

---

## Порядок по неделям (ориентир)

|Неделя|Стадия|Главный навык|
|---|---|---|
|1|0–1|Aspire, async через MassTransit|
|2|2–3|database-per-service, Outbox, идемпотентность|
|3|4|Saga + компенсации, eventual consistency|
|4|5–6|Resilience, CQRS read-model, деплой|
|5|7|ADR + C4: зафиксировать архитектуру и решения|

## Чек-лист «я реально понял»

- Объясняю, почему `Publish` события ≠ `Send` команды
- Понимаю, зачем Outbox, если есть транзакции БД
- Могу сделать consumer идемпотентным и знаю зачем
- Спроектирую компенсацию для шага саги, а не только happy path
- Понимаю, где eventual consistency, и проектирую UI/отчёты под него
- Найду источник проблемы по distributed trace, а не по логам по очереди
- Объясню, почему outbox даёт at-least-once, а не exactly-once, и чем inbox отличается от бизнес-идемпотентности
- Могу защитить каждое решение проекта через ADR (варианты + минусы) и нарисовать C4 Context/Container по памяти

## Что НЕ делать в пет-проекте

- Не лезь в Kubernetes раньше времени — это инфраструктура, а не паттерны
- Не дели на сервисы по слоям (отдельный «сервис БД») — дели по бизнес-способностям
- Не делай синхронные HTTP-цепочки между сервисами ради «простоты» — это и есть ловушка распределённого монолита

> [!tip] Связанные курсы программы
> Домен и границы сервисов — [[DDD и модульный монолит — курс/00 — Оглавление|DDD и модульный монолит]]; ADR и C4 для этапа 7 — [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]]; брокеры и outbox/inbox — [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA]]; данные и CDC — [[Архитектура данных — курс/00 — Оглавление|Архитектура данных]] (лаба DataLab строится на этом домене).
