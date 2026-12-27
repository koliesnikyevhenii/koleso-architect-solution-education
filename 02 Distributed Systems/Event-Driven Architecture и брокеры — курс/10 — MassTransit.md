[[09 — AsyncAPI|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — DLQ, poison messages и replay]]

# Урок 10 — MassTransit

> [!summary] Коротко
> В уроках 2–7 мы руками писали всё, что нужно для работы с брокером: объявляли exchange и очереди, подтверждали сообщения после сохранения в базу, делали outbox и relay, повторы, очередь ошибок, дедупликацию. В Shop это теперь три сервиса, и в каждом своя версия этого кода.
>
> **MassTransit** — .NET-фреймворк, который делает всё это конфигурацией поверх брокера (RabbitMQ, Azure Service Bus, Amazon SQS/SNS, Kafka/Event Hubs через Riders, in-memory, SQL-транспорт):
> - **consumers** — классы-обработчики, каждый со своим DI-scope на сообщение;
> - **топология** — exchanges и очереди создаются из типов сообщений;
> - **retry, redelivery, error-очереди** — политиками;
> - **саги как state machines** с хранением состояния в базе;
> - **transactional outbox и inbox** на EF Core.
>
> Урок о том, **что именно** делает фреймворк (чтобы он не был магией) и **как решить**, брать ли его. Решение стало экономическим: **MassTransit v9 — коммерческий**, v8 остаётся open source (Apache 2.0) с обслуживанием, по заявлению авторов, как минимум до конца 2026 года (проверено 2026-12-18) — то есть горизонт поддержки v8 заканчивается прямо сейчас.

## Цель

После урока ты сможешь:

1. Сопоставить каждую ручную конструкцию из уроков 2–7 с тем, что делает MassTransit.
2. Собрать consumer с политиками повторов, bus outbox для API и inbox для потребителя.
3. Написать сагу заказа как state machine: корреляция, таймаут оплаты, поздние ответы, хранение состояния.
4. Подключить Kafka через Rider рядом с RabbitMQ.
5. Посчитать усиление повторов (retry amplification), когда повторяют и фреймворк, и брокер, и HTTP-клиент.
6. Аргументированно выбрать: MassTransit v9 (лицензия), v8, альтернатива (Wolverine, NServiceBus, Rebus, Brighter) или «сырой» клиент, — и записать выбор в ADR.

## Где мы в курсе и зачем этот урок

Что уже есть в Shop:

- **Урок 2.** E-mail-воркер на `RabbitMQ.Client`: свои exchange и очереди, `prefetch`, ручной `BasicAck` после обработки.
- **Урок 3.** Orders.Relay читает outbox и публикует в Kafka `orders.v1`. Analytics.Worker — consumer group.
- **Урок 6.** Outbox у издателя и inbox (таблица обработанных `ce_id`) у потребителя — at-least-once без двойных эффектов.
- **Урок 7.** Порядок по `orderId`.
- **Урок 9.** Контракты всех каналов в AsyncAPI.

И вот проблема. Ручной код работает, но его стало много и он разный:

- в Orders.Api свой outbox с фоновым relay;
- в Notifications — свой цикл повторов и своя «очередь ошибок» в виде таблицы;
- в Payments — третий вариант, написанный при выделении сервиса ([[DDD и модульный монолит — курс/12 — Выделение сервиса из монолита|урок 12 курса DDD]]);
- трассировка OpenTelemetry прокинута только в одном из трёх.

Новая команда Loyalty спрашивает: «какой из трёх вариантов копировать?». Ответ «никакой, мы возьмём фреймворк» звучит разумно — но фреймворк стоит денег (v9) или несёт риск (v8), а ещё он прячет механику, которую команда должна понимать. Этот урок даёт материал для честного решения.

| Результат урока | Где используется |
|---|---|
| Ветка `masstransit` EventLab: Orders.Relay + Analytics на MassTransit | Урок 15: сравнение двух веток в практикуме |
| Политики retry / redelivery / `_error`-очереди | Урок 11: куда попадают poison messages и как их перепроигрывать |
| `OrderStateMachine` с таймаутом и обработкой поздней оплаты | Урок 15: Чёрная пятница с падающим Payments |
| Kafka Rider для `orders.v1` | Урок 13: трассировка через два транспорта |
| Расчёт усиления повторов | Урок 11 (DLQ) и урок 13 (метрики повторов) |
| Вывод «фреймворк или ручной код» с лицензией | Урок 14: ADR выбора брокера и стека |

## Термины

- **Фреймворк messaging** — библиотека, которая берёт на себя всю «трубопроводную» работу вокруг брокера: подключение, топологию, подтверждения, повторы, ошибки, outbox, телеметрию. Твой код — только обработчики. Сравни с ASP.NET Core: ты пишешь контроллер, а не парсер HTTP.
- **Consumer** — класс `IConsumer<T>`, обработчик одного типа сообщения. На каждое сообщение создаётся свой экземпляр и свой DI-scope (как на HTTP-запрос): свой `DbContext`, своя транзакция. В Shop: `OrderSubmittedAnalyticsConsumer` пересчитывает дневную выручку.
- **Receive endpoint** — очередь плюс набор consumer'ов, которые из неё читают. `ConfigureEndpoints` создаёт их по соглашениям об именах: consumer `OrderSubmittedAnalyticsConsumer` → очередь `order-submitted-analytics`.
- **Publish и Send** — два способа отправить сообщение, повторяющие урок 1. **Publish** — событие: уходит на exchange своего типа, его получат все подписанные endpoint'ы (0..N). **Send** — команда: уходит в конкретную очередь, получатель ровно один.
- **Message retry** — немедленные повторы **в памяти** consumer'а: сообщение не возвращается в брокер. Хорошо для коротких сбоев (deadlock в базе).
- **Delayed redelivery** — сообщение **возвращается в брокер** с задержкой (через минуту, через пять). Consumer свободен, повтор переживает рестарт сервиса. Хорошо для сбоев на минуты (зависимость перезапускается).
- **`_error` и `_skipped` очереди** — `order-submitted-analytics_error` получает сообщения, у которых исчерпаны все повторы; `_skipped` — сообщения, которые пришли в очередь, но ни один consumer их не принимает. Подробно — урок 11.
- **Saga state machine** — `MassTransitStateMachine<TState>`: долгоживущий процесс с состояниями, событиями и переходами. Экземпляр саги находится по идентификатору корреляции (в Shop — `OrderId`) и хранится в базе между событиями. Это та же оркестрация заказа, что в [[DDD и модульный монолит — курс/12 — Выделение сервиса из монолита|уроке 12 курса DDD]], только на брокере.
- **Bus outbox** — outbox для сообщений, отправленных **вне** consumer'а (например, из HTTP-эндпоинта): `Publish` записывает сообщение в таблицу `OutboxMessage` в той же транзакции, что и данные, а фоновый delivery service отправляет его. Это outbox урока 6, сделанный за тебя.
- **Consumer outbox (inbox)** — то же самое на стороне получателя: таблица `InboxState` запоминает обработанные `MessageId` (дедупликация), а исходящие сообщения consumer'а уходят только после коммита.
- **Rider** — подключение Kafka или Event Hubs **рядом** с основным транспортом. Основной транспорт (RabbitMQ) — для команд и событий «внутри», Rider — для чтения/записи логов Kafka.
- **Retry amplification (усиление повторов)** — сколько реальных вызовов зависимости получается на одно сообщение, когда повторяют несколько слоёв. Знакомо по [[Distributed Systems Resilience — курс/03 — Retry и Retry Storm|уроку 3 курса Resilience]].

## Теория

### 1. Что мы на самом деле писали руками

Прежде чем смотреть на фреймворк, вспомним, сколько «невидимой» работы в одном потребителе из уроков 2–7. Возьмём Analytics, который получает `OrderSubmitted`:

1. Объявить exchange и очередь, связать их (урок 2).
2. Настроить `prefetch`, чтобы воркер не захлебнулся (урок 2).
3. Создать DI-scope и `DbContext` на сообщение.
4. Десериализовать, проверить тип по `ce_type` (урок 8).
5. Проверить inbox: обрабатывали ли этот `ce_id` (урок 6).
6. Выполнить логику и сохранить — в одной транзакции с записью в inbox.
7. Отправить `BasicAck` только после коммита.
8. При исключении — повторить несколько раз, потом переложить в очередь ошибок с причиной.
9. Прокинуть `traceparent` в Activity (урок 13).

Бизнес-логика — только шаг 6. Остальные восемь шагов одинаковы во всех сервисах, и в Shop их написали трижды по-разному. Именно это фреймворк и забирает.

### 2. Аналогия: служба доставки вместо своего курьера

Пока у тебя один магазин, ты возишь посылки сам: знаешь каждую улицу, сам решаешь, что делать, если клиента нет дома. Когда магазинов три, у каждого появляется свой курьер со своими правилами: один оставляет посылку у двери, другой везёт обратно, третий звонит пять раз. Клиенты путаются, а новый магазин не знает, чьи правила брать.

Подключить службу доставки — значит получить одинаковые правила для всех: повторная доставка через день, хранение на складе невостребованных, трекинг. Ты больше не думаешь про маршруты — только упаковываешь посылку. Цена: служба берёт деньги, у неё свои правила, и если завтра она поднимет тарифы — переехать будет непросто.

MassTransit — такая служба доставки для сообщений. Правила (повторы, error-очередь, outbox, трассировка) одинаковые во всех сервисах. Цена — лицензия и зависимость.

### 3. Что делает фреймворк за тебя

Вот путь `OrderSubmitted` в ветке `masstransit`:

```mermaid
flowchart LR
    subgraph App[Orders.Api]
      H[Endpoint] -->|IPublishEndpoint.Publish| BO[(Bus outbox<br/>EF Core)]
    end
    BO -->|delivery service| X{{exchange<br/>EventLab.Contracts:OrderSubmittedV1}}
    X --> Q1[queue: order-state]
    X --> Q2[queue: order-submitted-analytics]
    Q1 --> SM[OrderStateMachine<br/>saga repo: Postgres]
    Q2 --> C[OrderSubmittedAnalyticsConsumer<br/>inbox dedup]
    C -. исключение .-> R[retry → redelivery] -. исчерпано .-> E[order-submitted-analytics_error]
```

Прочитаем по шагам:

1. Эндпоинт оформления заказа вызывает `Publish`. Сообщение **не** уходит в брокер, а записывается в таблицу bus outbox в той же транзакции, что и заказ. Падение процесса после коммита ничего не теряет — это урок 6.
2. Delivery service (фоновый сервис фреймворка) читает outbox и публикует в exchange, названный по типу сообщения.
3. Exchange раскладывает копии по очередям всех, кто подписан: сага заказа и Analytics. Orders не знает, сколько подписчиков, — это Publish.
4. Consumer Analytics получает сообщение, inbox отбрасывает дубликат, если `MessageId` уже был.
5. Если consumer бросил исключение — сначала быстрые повторы в памяти, потом возврат в брокер с задержкой, и только потом `_error`-очередь.

Теперь таблица соответствия ручной реализации и фреймворка — она и есть ответ на вопрос «что я получаю»:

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

Левая колонка — то, что мы писали и поддерживаем сами. Правая — одна строка конфигурации. Важно: правая колонка делает **то же самое**, что левая. Поэтому уроки 2–7 не прошли зря: без них ты не поймёшь, почему `UseBusOutbox` обязателен и что значит сообщение в `_error`.

### 4. Retry и redelivery: два уровня повторов

Почему повторов два вида? Представь два сбоя в Analytics:

- **Deadlock в Postgres** — длится миллисекунды. Повторить через 200 мс прямо в памяти — и всё прошло. Возвращать сообщение в брокер ради этого — лишняя работа.
- **База Analytics перезапускается** — 3 минуты. Повторы в памяти бессмысленны: 3 попытки за секунду упадут все, а consumer всё это время занят одним сообщением. Лучше вернуть сообщение в брокер «на потом» — через минуту, через пять — и освободить consumer для других.

Поэтому в MassTransit два слоя: `UseMessageRetry` (быстро, в памяти) **внутри** `UseDelayedRedelivery` (медленно, через брокер). Каждая попытка redelivery заново проходит все быстрые retry.

Цена этой гибкости — **усиление**. Посчитаем для Shop: `UseMessageRetry(5)` × `UseDelayedRedelivery(3)` × Polly-retry на HTTP-вызов внутри consumer'а (4 попытки) = 6 × 4 × 4 ≈ **до 96 вызовов** зависимости на одно сообщение (точное число зависит от того, как считать первую попытку — в любом случае десятки). В Чёрную пятницу, когда на `orders.v1` ~1 500 событий в секунду, а зависимость прилегла, это превращается в шторм, который добивает её окончательно. Правило: повторяет **один** слой надолго (redelivery), остальные — коротко или никак.

### 5. Саги: оркестрация на брокере

В [[DDD и модульный монолит — курс/12 — Выделение сервиса из монолита|уроке 12 курса DDD]] процесс заказа вёл набор обработчиков в Orders, а потом — явная сага `OrderFulfillment`. MassTransit даёт для этого готовую форму: **state machine**.

Как это работает. Сага — долгоживущий процесс, коррелированный по id (`OrderId`). Каждое пришедшее событие:

1. находит экземпляр саги по `OrderId` в репозитории (таблица в Postgres);
2. применяет переход: «в состоянии AwaitingPayment пришло PaymentCaptured → перейти в Paid»;
3. сохраняет новое состояние.

Если два события одного заказа пришли одновременно, их разводит конкурентность репозитория: optimistic (версия строки, второй получает конфликт и повторяется) или pessimistic (блокировка строки).

Аналогия — папка заказа в офисе. Каждый документ (событие) кладут в нужную папку (по номеру заказа), сотрудник смотрит, на каком этапе папка, и решает, что дальше: отправить запрос в бухгалтерию, поставить напоминание «если через 15 минут оплаты нет — отменить». Папка лежит в шкафу (базе) между документами.

Сравнение с другими подходами к долгим процессам — в [[Saga Pattern]] и [[Durable Execution]]:

| | MassTransit saga | Durable execution (Temporal, Durable Functions) |
|---|---|---|
| Модель | События → переходы автомата | Код-workflow, состояние = история выполнения |
| Таймауты | Schedule (через delayed messages / Quartz / Hangfire) | `Timer` / `Sleep` в коде |
| Видимость | Таблица состояний | UI с историей каждого шага |
| Когда | Реакция на события 3–10 шагов, уже есть брокер | Сложные ветвления, длительные процессы с человеком |

Колонка «Когда» — главная. Заказ Shop (резерв → оплата → подтверждение, таймаут 15 минут, поздняя оплата → возврат) — типичная сага на 3–10 шагов при уже существующем брокере. Процесс «возврат товара с проверкой на складе и решением менеджера в течение недели» — уже кандидат на durable execution.

### 6. Лицензия и выбор (2026-12)

До 2025 года выбор был простым: MassTransit бесплатен, все его знают. Теперь это экономическое решение:

| Вариант | Лицензия | Заметки |
|---|---|---|
| MassTransit v9 | Коммерческая | Поддержка, новые фичи; стоимость — на сайте ⚠️ |
| MassTransit v8 | Apache 2.0 | Работает; обслуживание «как минимум до конца 2026» — на горизонте проекта это **риск** |
| Wolverine (JasperFx) | MIT ⚠️ | Messaging + mediator, outbox/inbox, сильная интеграция с Marten/EF Core |
| NServiceBus | Коммерческая | Зрелый, sagas, ServiceControl/ServicePulse для эксплуатации |
| Rebus / Brighter | Open source ⚠️ | Легче, меньше «магии» |
| Сырой клиент + свой outbox | — | Полный контроль, больше кода (уроки 2–7) |

Как читать таблицу для Shop. Проект проживёт годы, значит, v8 с поддержкой «до конца 2026» — это код без патчей безопасности уже через несколько дней после этого урока. Остаются три честных пути: заплатить за v9 (посчитать на число сервисов), перейти на альтернативу (Wolverine — ближе всего по возможностям) или вернуться к своему тонкому слою из уроков 2–7, но **одному** на все сервисы. Любой из трёх нормален, если записан в ADR с цифрами.

## Практика

Переведём Orders и Analytics на MassTransit в отдельной ветке `masstransit`, чтобы потом сравнить с ручной.

### Шаг 1. Регистрация: outbox, consumer, сага, транспорт

MassTransit 8.x; в v9 API в основном совместим ⚠️.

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

    // Планировщик для Schedule в саге (таймаут оплаты). Без него Schedule не работает.
    x.AddDelayedMessageScheduler();             // ⚠️ для RabbitMQ нужен плагин delayed message exchange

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
        cfg.UseDelayedMessageScheduler();
        cfg.UseDelayedRedelivery(r => r.Intervals(TimeSpan.FromMinutes(1), TimeSpan.FromMinutes(5)));
        cfg.UseMessageRetry(r => r.Exponential(3, TimeSpan.FromMilliseconds(200),
                                               TimeSpan.FromSeconds(5), TimeSpan.FromMilliseconds(200)));
        cfg.ConfigureEndpoints(ctx);
    });
});
```

> Для delayed redelivery и планировщика в RabbitMQ нужен плагин delayed message exchange или транспортная поддержка ⚠️ — проверь в документации версии. В compose EventLab добавь плагин в образ RabbitMQ.

**Что заметить:**

- **`UseBusOutbox()`** — самая важная строка для API. Без неё `Publish` в эндпоинте уходит в брокер сразу, и мы возвращаемся к dual write из урока 6.
- **`DuplicateDetectionWindow = 7 дней`** — сколько помнить обработанные `MessageId`. Должно быть больше, чем максимальная задержка redelivery и время возможного replay (урок 11).
- **`AddDelayedMessageScheduler` / `UseDelayedMessageScheduler`** — в исходной версии урока их не было, и `Schedule` в саге просто не сработал бы. Таймауты саги — это отложенные сообщения, и кто-то должен их доставлять.
- **Порядок повторов:** `UseDelayedRedelivery` объявлен снаружи, `UseMessageRetry` — внутри. Значит: 3 быстрых повтора, потом возврат в брокер через минуту, снова 3 быстрых, потом через 5 минут, снова 3 — и в `_error`. Посчитай это для задания 4.
- **Analytics здесь не регистрируется.** В EventLab Analytics.Worker — отдельный сервис со своей базой, и его consumer регистрируется в **его** `Program.cs` (шаг 2).
- Логин `guest/guest` — только для локальной лабы; в проде — из секретов.

### Шаг 2. Consumer и его настройки: Analytics.Worker

```csharp
// Program.cs Analytics.Worker
builder.Services.AddDbContext<AnalyticsDb>(o => o.UseNpgsql(cs));
builder.Services.AddMassTransit(x =>
{
    x.SetKebabCaseEndpointNameFormatter();
    x.AddEntityFrameworkOutbox<AnalyticsDb>(o => { o.UsePostgres(); o.DuplicateDetectionWindow = TimeSpan.FromDays(7); });
    x.AddConsumer<OrderSubmittedAnalyticsConsumer, OrderSubmittedAnalyticsConsumerDefinition>();
    x.UsingRabbitMq((ctx, cfg) => { cfg.Host("localhost"); cfg.ConfigureEndpoints(ctx); });
});
```

```csharp
public sealed class OrderSubmittedAnalyticsConsumer(AnalyticsDb db) : IConsumer<OrderSubmittedV1>
{
    public async Task Consume(ConsumeContext<OrderSubmittedV1> ctx)
    {
        var e = ctx.Message;
        // UpsertDailyRevenue — свой метод-расширение (INSERT ... ON CONFLICT DO UPDATE),
        // в EF Core «Upsert» из коробки нет.
        await db.UpsertDailyRevenueAsync(e.SubmittedAt.Date, e.Currency, e.Total, ctx.CancellationToken);
        await db.SaveChangesAsync(ctx.CancellationToken);
    }
}

public sealed class OrderSubmittedAnalyticsConsumerDefinition : ConsumerDefinition<OrderSubmittedAnalyticsConsumer>
{
    protected override void ConfigureConsumer(IReceiveEndpointConfigurator ep,
        IConsumerConfigurator<OrderSubmittedAnalyticsConsumer> c, IRegistrationContext ctx)
    {
        ep.PrefetchCount = 32;
        ep.UseMessageRetry(r => r.Ignore<ValidationException>().Interval(3, 500));
        ep.UseEntityFrameworkOutbox<AnalyticsDb>(ctx);   // inbox для этого endpoint
    }
}
```

**Что заметить:**

- **Бизнес-логика — две строки.** Всё остальное из списка в разделе 1 Теории (scope, ack, inbox, повторы, трассировка) делает фреймворк.
- **`ValidationException` не повторяется.** Битые данные не станут правильными со второй попытки — такое сообщение сразу идёт в `_error` (урок 11). Это различие transient / permanent из курса Resilience.
- **`PrefetchCount = 32`** — тот же регулятор, что в уроке 2: сколько сообщений consumer берёт «в руки» заранее. Для лёгкой операции записи в базу 32 разумно; для e-mail-воркера урок 2 мерил 1 / 10 / 50 / 500 и остановился на 10.
- **`UseEntityFrameworkOutbox<AnalyticsDb>(ctx)`** работает, только если выше зарегистрирован `AddEntityFrameworkOutbox<AnalyticsDb>`. Это и есть inbox: `MessageId` запоминается в той же транзакции, что и выручка, — повторная доставка не удвоит цифры.
- **Upsert.** В исходной версии урока стоял `db.DailyRevenue.Upsert(...)` — такого метода в EF Core нет. Пиши явный `INSERT ... ON CONFLICT (date, currency) DO UPDATE SET total = total + @total` через `ExecuteSqlAsync`. Обрати внимание: прибавление (`total + @total`) **не** идемпотентно само по себе — безопасным его делает inbox.

### Шаг 3. Сага заказа

```csharp
public sealed class OrderState : SagaStateMachineInstance
{
    public Guid CorrelationId { get; set; }        // = OrderId
    public string CurrentState { get; set; } = default!;
    public decimal Total { get; set; }
    public string Currency { get; set; } = default!;
    public Guid? PaymentTimeoutTokenId { get; set; }
    public uint RowVersion { get; set; }           // optimistic concurrency (в Postgres — xmin)
}

public sealed class OrderStateMachine : MassTransitStateMachine<OrderState>
{
    public State AwaitingPayment { get; private set; } = default!;
    public State Paid { get; private set; } = default!;
    public State Cancelled { get; private set; } = default!;

    public Event<OrderSubmittedV1> Submitted { get; private set; } = default!;
    public Event<PaymentCapturedV1> PaymentCaptured { get; private set; } = default!;
    public Schedule<OrderState, PaymentTimeout> PaymentTimeoutSchedule { get; private set; } = default!;

    public OrderStateMachine()
    {
        InstanceState(x => x.CurrentState);
        Event(() => Submitted, e => e.CorrelateById(m => m.Message.OrderId));
        Event(() => PaymentCaptured, e =>
        {
            e.CorrelateById(m => m.Message.OrderId);
            e.OnMissingInstance(m => m.Discard());   // экземпляра нет (уже удалён) — не падать
        });
        Schedule(() => PaymentTimeoutSchedule, s => s.PaymentTimeoutTokenId,
                 s => { s.Delay = TimeSpan.FromMinutes(15); s.Received = r => r.CorrelateById(m => m.Message.OrderId); });

        Initially(
            When(Submitted)
                .Then(c => { c.Saga.Total = c.Message.Total; c.Saga.Currency = c.Message.Currency; })
                .Send(new Uri("queue:request-payment"),
                      c => new RequestPaymentV1(c.Message.OrderId, c.Message.Total, c.Message.Currency))
                .Schedule(PaymentTimeoutSchedule, c => new PaymentTimeout(c.Saga.CorrelationId))
                .TransitionTo(AwaitingPayment));

        During(AwaitingPayment,
            When(PaymentCaptured).Unschedule(PaymentTimeoutSchedule).TransitionTo(Paid),
            When(PaymentTimeoutSchedule.Received)
                .Publish(c => new OrderCancelledV1(Guid.NewGuid(), DateTimeOffset.UtcNow, c.Saga.CorrelationId, "PaymentTimeout"))
                .TransitionTo(Cancelled));

        // Поздний ответ: оплата пришла после отмены по таймауту — вернуть деньги.
        During(Cancelled,
            When(PaymentCaptured)
                .Send(new Uri("queue:refund-payment"),
                      c => new RefundPaymentV1(c.Message.OrderId, c.Message.PaymentId, c.Saga.Total, c.Saga.Currency))
                .Finalize());

        SetCompletedWhenFinalized();
    }
}
```

Маппинг состояния для EF Core (конкурентность через `xmin` в Postgres):

```csharp
public sealed class OrderStateMap : SagaClassMap<OrderState>
{
    protected override void Configure(EntityTypeBuilder<OrderState> e, ModelBuilder model)
    {
        e.Property(x => x.CurrentState).HasMaxLength(64);
        e.Property(x => x.RowVersion).IsRowVersion();   // Npgsql: uint + IsRowVersion → xmin ⚠️
    }
}
// В OrdersDb: наследник SagaDbContext или model.ApplyConfiguration(new OrderStateMap()) ⚠️ — сверь с версией
```

**Что заметить:**

- **Это та же оркестрация, что в курсе DDD.** Названия команд — из контракта Payments: `RequestPayment`, `RefundPayment`; событие — `PaymentCaptured`. Сага шлёт **команды** (Send в конкретную очередь) и слушает **события** — как Orders в уроке 7 курса DDD.
- **Корреляция по `OrderId`.** Каждое событие находит «папку» своего заказа. Поэтому `OrderId` должен быть в каждом сообщении, которое касается заказа.
- **Таймаут — это отложенное сообщение.** `Schedule` отправляет `PaymentTimeout` «через 15 минут»; `Unschedule` отменяет его, если оплата пришла раньше. Без планировщика из шага 1 таймаут не придёт никогда.
- **Поздний ответ.** В исходной версии урока сага не знала, что делать, если `PaymentCaptured` пришёл **после** отмены по таймауту: деньги списаны, заказ отменён. Блок `During(Cancelled, …)` возвращает деньги и закрывает сагу. Это та же ситуация, что в уроке 12 курса DDD.
- **`SetCompletedWhenFinalized` + `Finalize`.** В исходной версии `SetCompletedWhenFinalized` стоял, но ни один переход не вызывал `Finalize`, и экземпляры жили вечно. Теперь сага удаляется после возврата денег. Экземпляры в `Paid` остаются для следующих шагов (доставка), а отменённые без поздней оплаты стоит удалять отдельной задачей очистки или вторым таймаутом.
- **`OnMissingInstance(Discard)`** — если `PaymentCaptured` пришёл, а экземпляра уже нет, сообщение просто отбрасывается, а не уходит в `_error`. Решай осознанно: для денег, возможно, лучше `Fault` и разбор человеком.
- **Сага — только координатор.** Никаких HTTP-вызовов и расчётов внутри: списание денег делает Payments по команде.

### Шаг 4. Kafka Rider рядом с RabbitMQ

`orders.v1` остаётся в Kafka (урок 3), а команды и сага — в RabbitMQ. Rider позволяет одному сервису работать с обоими:

```csharp
x.AddRider(r =>
{
    r.AddConsumer<OrderSubmittedKafkaConsumer>();
    r.UsingKafka((ctx, k) =>
    {
        k.Host("localhost:9092");
        k.TopicEndpoint<string, OrderSubmittedV1>("orders.v1", "analytics-mt", e =>
        {
            e.AutoOffsetReset = AutoOffsetReset.Earliest;
            e.ConfigureConsumer<OrderSubmittedKafkaConsumer>(ctx);
            // Orders.Relay пишет «голый» JSON + заголовки CloudEvents, а не конверт MassTransit:
            // e.SetValueDeserializer(...) — свой десериализатор ⚠️ сверь с документацией Riders
        });
    });
});
```

**Что заметить:**

- **Consumer group `analytics-mt`** — отдельная от ручной `analytics`, чтобы две ветки EventLab не делили партиции и не крали друг у друга сообщения.
- **Формат сообщений.** По умолчанию MassTransit ждёт свой конверт. Ручной Orders.Relay публикует CloudEvents binary (урок 8) — без своего десериализатора Rider сообщение не поймёт. Это частая причина «всё подключено, а сообщения не приходят».
- **Порядок и партиции работают как в уроке 3–7:** один экземпляр consumer'а на партицию, порядок внутри ключа `orderId`. Rider не отменяет правил Kafka.

## Грабли

> [!warning] Retry внутри + retry брокера + retry Polly
> **Симптом:** зависимость прилегла на минуту, а потом не может подняться — её добивает лавина вызовов. **Почему:** `UseMessageRetry(5)` × `UseDelayedRedelivery(3)` × Polly-retry на HTTP внутри consumer'а — до 60–100 вызовов зависимости на одно сообщение, а в Чёрную пятницу сообщений полторы тысячи в секунду. **Что делать:** считать amplification (см. [[Distributed Systems Resilience — курс/03 — Retry и Retry Storm|урок 3 курса Resilience]]); надолго повторяет один слой (redelivery), остальные — коротко.

> [!warning] Publish в API без bus outbox
> **Симптом:** заказ сохранён, а сага и Analytics о нём не знают — после рестарта Orders.Api. **Почему:** `IPublishEndpoint.Publish` после `SaveChanges` без `UseBusOutbox` — тот же dual write из урока 6: процесс может упасть между коммитом и публикацией. **Что делать:** `AddEntityFrameworkOutbox` + `UseBusOutbox` во всех сервисах, которые публикуют вне consumer'ов.

> [!warning] Сага с бизнес-логикой
> **Симптом:** state machine делает HTTP-вызовы к провайдеру, считает скидки, а под нагрузкой — конфликты конкурентности и долгие блокировки строки состояния. **Почему:** сага держит экземпляр, пока выполняется переход; медленный переход = долгая блокировка. **Что делать:** сага — только координатор: команды наружу, события внутрь. Расчёты и HTTP — в consumer'ах.

> [!warning] Schedule без планировщика
> **Симптом:** заказы висят в `AwaitingPayment` вечно, таймаут оплаты не срабатывает. **Почему:** `Schedule` отправляет отложенное сообщение, а без `AddDelayedMessageScheduler` (или Quartz/Hangfire) его некому доставить. **Что делать:** зарегистрировать планировщик и проверить таймаут тестом.

> [!warning] Поздний ответ не обработан
> **Симптом:** покупателю списали деньги за отменённый заказ. **Почему:** оплата пришла через 16 минут, сага уже в `Cancelled` и событие не обрабатывает. **Что делать:** для каждого состояния решить, что делать с каждым поздним событием (`During(Cancelled, When(PaymentCaptured) → RefundPayment)`).

> [!warning] Лицензия обнаружена на проде
> **Симптом:** юристы клиента спрашивают про коммерческую зависимость. **Почему:** Dependabot обновил пакет до 9.x, и никто не заметил смену лицензии. **Что делать:** зафиксировать major-версию (`[8.*, 9.0)`), настроить игнор мажорных обновлений, записать решение в ADR.

## 💡 Архитектор-угол

Фреймворк messaging — это **стандарт команды**: одинаковые retry, error-очереди, outbox, телеметрия во всех сервисах. Это ценнее экономии строк: в Shop главная боль была не в количестве кода, а в том, что три сервиса вели себя по-разному при одном и том же сбое.

Но после смены лицензии решение стало экономическим. Посчитай три варианта на горизонте проекта:

- стоимость v9 на число сервисов/команд;
- стоимость поддержки своего тонкого слоя (outbox + consumer host + retry) — один раз хорошо, на все сервисы;
- стоимость миграции на Wolverine или другую альтернативу.

Для агентства с короткими проектами под клиента важен ещё один вопрос: **кто платит за лицензию после передачи проекта** и знает ли клиент, что берёт на себя эту зависимость. Это должно быть в ADR (урок 14), а не всплыть на аудите.

## Самопроверка

> [!question]- Чем Publish отличается от Send в MassTransit?
> Publish — событие на exchange своего типа, получат все подписанные endpoint'ы (0..N); издатель не знает подписчиков. Send — команда в конкретный адрес очереди, ровно один получатель-владелец. В саге заказа: `RequestPayment` — Send, `OrderCancelled` — Publish.

> [!question]- Что делает `UseBusOutbox`?
> Перехватывает Publish/Send вне consumer'а (например, в API), сохраняет сообщения в outbox-таблицу в той же транзакции DbContext; фоновый delivery service отправляет их в брокер. Это outbox урока 6 без ручного relay.

> [!question]- Чем message retry отличается от delayed redelivery?
> Retry — немедленные повторы в памяти, сообщение не возвращается в брокер, consumer занят. Redelivery — сообщение возвращается в брокер с задержкой, освобождая consumer и переживая рестарт. Первое — для сбоев на миллисекунды, второе — на минуты.

> [!question]- Посчитай: `UseMessageRetry(3)` внутри `UseDelayedRedelivery` с двумя интервалами, а внутри consumer'а Polly с 2 повторами. Сколько вызовов зависимости в худшем случае?
> Каждая доставка: 1 + 3 = 4 попытки consumer'а; доставок 1 + 2 = 3; на каждую попытку consumer'а Polly делает 1 + 2 = 3 вызова. Итого 4 × 3 × 3 = 36 вызовов на одно сообщение. Отсюда правило: надолго повторяет один слой.

> [!question]- Почему в саге заказа обязателен планировщик и что будет без него?
> `Schedule` — это отложенное сообщение `PaymentTimeout`. Без `AddDelayedMessageScheduler` (или Quartz/Hangfire) его никто не доставит, таймаут не сработает, и неоплаченные заказы будут висеть в `AwaitingPayment` вечно.

> [!question]- Что должна делать сага, если `PaymentCaptured` пришёл после отмены заказа по таймауту?
> Деньги уже списаны, заказ отменён — нужно вернуть деньги: в состоянии `Cancelled` на `PaymentCaptured` отправить команду `RefundPayment` и завершить сагу. Без этой ветки покупатель платит за отменённый заказ.

> [!question]- Когда сага MassTransit хуже durable execution?
> Много ветвлений, ожидание человека, длинные (дни/недели) процессы с богатой историей и необходимостью визуализации — там проще код-workflow (Temporal, Durable Functions).

> [!question]- Какой риск у MassTransit v8 в новом проекте на 2027 год?
> Официальное обслуживание v8 заявлено как минимум до конца 2026; дальше — без гарантий патчей безопасности. Нужен план: лицензия v9, альтернатива (Wolverine, NServiceBus, Rebus/Brighter) или один свой тонкий слой, — и решение в ADR.

## Задание

- [ ] **1.** Ветка `masstransit` EventLab: переписать Orders.Relay + Analytics на MassTransit (RabbitMQ), outbox/inbox на Postgres.

> [!info] Как делать задание 1
> **Зачем.** Почувствовать, какую часть кода уроков 2–7 забирает фреймворк, и где он ведёт себя иначе. Отдельная ветка нужна, чтобы в задании 4 честно сравнить.
>
> **Как это выглядит на реальных проектах.** Миграцию на фреймворк делают сервис за сервисом, начиная с потребителя (меньше риска), с метрикой «сообщений в `_error`» до и после. Контракты сообщений не меняются — меняется только транспортный слой.
>
> **Как делать.**
> 1. Создай ветку `masstransit`, добавь пакеты `MassTransit`, `MassTransit.RabbitMQ`, `MassTransit.EntityFrameworkCore` (зафиксируй major-версию).
> 2. Orders.Api: `AddEntityFrameworkOutbox<OrdersDb>` + `UseBusOutbox`, миграция для таблиц outbox. Эндпоинт вызывает `IPublishEndpoint.Publish(new OrderSubmittedV1(...))` до `SaveChangesAsync`.
> 3. Analytics.Worker: consumer и definition из шага 2, inbox, upsert выручки через `ExecuteSqlAsync`.
> 4. Проверь три сценария: обычный поток; падение Orders.Api сразу после коммита (сообщение всё равно доставлено); повторная доставка одного сообщения (выручка не удвоилась).
> 5. Посмотри в RabbitMQ Management, какие exchange и очереди создал фреймворк. Сравни с топологией урока 2 и с AsyncAPI урока 9.
>
> **Готово, когда:** все три сценария проходят; в коде Analytics нет ручных `BasicAck`, циклов повторов и таблицы «обработанных»; топология в RabbitMQ совпадает с описанием в AsyncAPI (или AsyncAPI обновлён).
>
> **Время:** 1,5–2 ч.

- [ ] **2.** Реализовать `OrderStateMachine` с таймаутом оплаты; сымитировать Payments, который отвечает в 50% случаев.

> [!info] Как делать задание 2
> **Зачем.** Увидеть оркестрацию заказа на брокере целиком, включая таймауты и поздние ответы, — то, что в ручном коде делать тяжелее всего.
>
> **Как это выглядит на реальных проектах.** Сага живёт в сервисе-владельце процесса (Orders). Её тестируют `ITestHarness` MassTransit: отправляют события и проверяют состояние и отправленные команды без брокера.
>
> **Как делать.**
> 1. Возьми сагу из шага 3 и маппинг состояния, добавь миграцию.
> 2. Включи плагин delayed message exchange в RabbitMQ лабы и зарегистрируй планировщик.
> 3. Напиши `FakePaymentsConsumer` для `RequestPaymentV1`: в 50% случаев публикует `PaymentCapturedV1`, в 50% — молчит. Добавь режим «отвечает через 16 минут» (для теста таймаут сократи до 30 секунд через конфиг).
> 4. Проверь три исхода: оплата пришла вовремя → `Paid`; не пришла → `Cancelled` и `OrderCancelled`; пришла после отмены → `RefundPayment` и сага удалена.
> 5. Напиши тест на `ITestHarness` хотя бы для таймаута.
>
> **Начало теста:**
>
> ```csharp
> await using var provider = new ServiceCollection()
>     .AddMassTransitTestHarness(x =>
>     {
>         x.AddSagaStateMachine<OrderStateMachine, OrderState>().InMemoryRepository();
>         x.AddDelayedMessageScheduler();
>     })
>     .BuildServiceProvider(true);
> var harness = provider.GetRequiredService<ITestHarness>();
> await harness.Start();
> // Publish OrderSubmittedV1 → проверить Sent<RequestPaymentV1> → дождаться таймаута → состояние Cancelled
> ```
>
> **Готово, когда:** три исхода воспроизводятся в лабе; поздняя оплата приводит к `RefundPayment`; нет экземпляров саги, зависших в `AwaitingPayment` дольше таймаута; тест таймаута зелёный.
>
> **Время:** 1,5 ч.

- [ ] **3.** Подключить Kafka Rider для `orders.v1` рядом с RabbitMQ.

> [!info] Как делать задание 3
> **Зачем.** В реальном Shop живут оба брокера: RabbitMQ для команд и саги, Kafka для журнала событий. Нужно уметь читать оба из одного сервиса и видеть, где у Rider свои ограничения.
>
> **Как это выглядит на реальных проектах.** Rider подключают в сервисах-потребителях журнала (аналитика, поиск, read models). Отдельная consumer group, отдельные метрики лага (урок 13).
>
> **Как делать.**
> 1. Добавь пакет `MassTransit.Kafka`, конфигурацию из шага 4.
> 2. Реши вопрос формата: либо свой десериализатор CloudEvents binary, либо отдельный топик, куда Relay пишет конверт MassTransit. Запиши, что выбрал и почему.
> 3. Запусти, убедись, что consumer group `analytics-mt` получает сообщения и не мешает ручной `analytics` (`kafka-consumer-groups --describe`).
> 4. Проверь порядок: события одного заказа обрабатываются по порядку.
>
> **Готово, когда:** сообщения из `orders.v1` приходят в Rider-consumer; две consumer group работают независимо; вопрос формата решён и записан в `lab/10-masstransit.md`.
>
> **Время:** 1 ч.

- [ ] **4.** Сравнить объём кода и поведение при падениях с «ручной» веткой; записать вывод для ADR урока 14 (включая лицензию).

> [!info] Как делать задание 4
> **Зачем.** Решение «фреймворк или свой код» должно опираться на цифры и наблюдения, а не на привычку. Этот вывод — прямой вход в ADR урока 14.
>
> **Как это выглядит на реальных проектах.** Короткий spike-отчёт на 1–2 страницы: что сравнивали, цифры, риски, рекомендация. Его прикладывают к ADR.
>
> **Как делать.**
> 1. Посчитай строки инфраструктурного кода (без бизнес-логики) в обеих ветках: outbox, relay, consumer host, retry, DLQ.
> 2. Прогони одинаковые сценарии отказов в обеих: падение после коммита, падение базы потребителя на 3 минуты, битое сообщение. Запиши, что произошло.
> 3. Посчитай усиление повторов для своей конфигурации (retry × redelivery × Polly).
> 4. Посчитай стоимость лицензии v9 для Shop (число сервисов) по актуальному прайсу ⚠️ и сравни с оценкой поддержки своего слоя.
> 5. Сформулируй рекомендацию и триггер пересмотра.
>
> **Шаблон** `lab/10-masstransit.md`:
>
> ```markdown
> # Spike: MassTransit vs ручной слой
>
> | Критерий | Ручная ветка | MassTransit |
> |---|---|---|
> | Строк инфраструктурного кода | ... | ... |
> | Падение после коммита | ... | ... |
> | База потребителя недоступна 3 мин | ... | ... |
> | Битое сообщение | ... | ... |
> | Вызовов зависимости на сообщение (худший случай) | ... | ... |
> | Лицензия / стоимость на горизонте 3 лет | — | v8: ..., v9: ... |
>
> ## Рекомендация
> ...
> ## Когда пересмотреть
> ...
> ```
>
> **Готово, когда:** таблица заполнена измерениями, а не предположениями; усиление повторов посчитано; лицензия и дата проверки указаны; рекомендация объяснена через требования Shop и содержит триггер пересмотра.
>
> **Время:** 1 ч.
