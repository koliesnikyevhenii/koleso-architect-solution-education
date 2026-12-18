[[00 — Оглавление|Оглавление]] · Следующий: [[02 — RabbitMQ глубже]]

# Урок 1 — События vs команды vs запросы

> [!summary] Коротко
> Любое сообщение — это одно из трёх: **event** («это случилось», получателей 0..N, отправитель не ждёт), **command** («сделай это», получатель ровно один, отправитель ждёт результата хотя бы асинхронно), **query** («скажи мне», нужен ответ). Путаница между ними — главный источник «распределённого монолита». Поверх событий есть три **стиля EDA**: event notification, event-carried state transfer (ECST) и event sourcing — они по-разному платят связностью, объёмом данных и сложностью.

## Цель

Научиться по формулировке требования определять тип сообщения, выбирать стиль EDA и видеть, где «событие» на самом деле замаскированная команда или RPC.

## Термины

- **Event (domain event / integration event)** — неизменяемый факт в прошедшем времени: `OrderPlaced`, `TemperatureMeasured`. Domain event живёт внутри bounded context, integration event — публичный контракт между сервисами.
- **Command** — намерение, адресованное одному владельцу: `ReserveStock`, `SendInvoice`. Может быть отклонено.
- **Query** — запрос данных без побочных эффектов. Почти всегда лучше синхронный (HTTP/gRPC), чем через брокер.
- **Event notification** — тонкое событие «что-то изменилось, вот id».
- **ECST (Event-Carried State Transfer)** — толстое событие с состоянием, достаточным для потребителя.
- **Event sourcing** — состояние агрегата *хранится* как последовательность событий; текущее состояние = свёртка.
- **Choreography / orchestration** — координация через реакцию на события / через центральный координатор.
- **Temporal coupling** — обе стороны должны быть живы одновременно (типично для RPC).

## Теория

### Три типа сообщений

| | Event | Command | Query |
|---|---|---|---|
| Время | Прошедшее (`OrderPlaced`) | Повелительное (`PlaceOrder`) | Вопрос (`GetOrder`) |
| Получатели | 0..N, отправитель их не знает | Ровно 1 владелец | 1 |
| Может быть отклонено? | Нет — это факт | Да | — |
| Кто владеет схемой | Издатель | Получатель | Получатель |
| Типичный транспорт | pub/sub topic, лог | очередь (point-to-point) | HTTP/gRPC |
| Связность | Минимальная | Отправитель знает, *кто* сделает | Временная |

Ключевая асимметрия: **схему события определяет издатель, схему команды — получатель.** Если ваш «event» на самом деле назван под конкретного потребителя (`SendWelcomeEmailEvent`), это команда в костюме события: издатель знает, что должно произойти дальше, и при появлении второго потребителя контракт поплывёт.

### Стили EDA (по Мартину Фаулеру)

```mermaid
flowchart TB
    subgraph N[Event Notification]
      O1[Orders] -- "OrderPlaced {orderId}" --> B1((broker)) --> S1[Shipping]
      S1 -. "GET /orders/{id}" .-> O1
    end
    subgraph E[ECST]
      O2[Orders] -- "OrderPlaced {orderId, lines, address, total}" --> B2((broker)) --> S2[Shipping<br/>локальная копия]
    end
    subgraph ES[Event Sourcing]
      C3[Command] --> A3[Aggregate] --> L3[(Event store:<br/>OrderPlaced, LineAdded,<br/>OrderPaid…)]
      L3 --> P3[Projections]
    end
```

| Стиль | Плюсы | Минусы | Когда |
|---|---|---|---|
| Notification | Маленький контракт, легко эволюционировать | Callback-шторм, temporal coupling возвращается через «GET назад», гонка «событие пришло — данных ещё нет на реплике» | Мало потребителей, данные чувствительны (PII не хочется размазывать) |
| ECST | Потребитель автономен, работает при падении издателя | Большой контракт, дублирование данных, eventual consistency копий, PII в брокере | Много потребителей, нужна автономность, read-модели |
| Event sourcing | Полный аудит, temporal queries, replay проекций | Сложно: версии событий навсегда, snapshot'ы, GDPR-удаление, кривая обучения команды | Финансы, учёт, домены где история — это и есть продукт |

> Event sourcing — это **способ хранения внутри сервиса**, а не способ интеграции. Публиковать внутренние ES-события наружу как integration events — частая ошибка: вы цементируете внутреннюю модель как публичный контракт.

### Choreography vs orchestration

- **Choreography**: каждый сервис реагирует на события и публикует свои. Нет центра, но и нет места, где виден весь процесс. Хорошо для 2–4 шагов.
- **Orchestration**: координатор (сага-оркестратор, workflow engine) шлёт **команды** и слушает ответы. Процесс виден и тестируем, но координатор знает всех.
- Подробно — [[Saga Pattern]] и урок 10 (MassTransit state machines). Low-code вариант оркестратора — [[n8n и Workflow Orchestration — курс/04 — Event-Driven Architecture и триггеры|n8n, урок 04]].

### Integration event: что в нём должно быть

Минимальный «конверт»: `id` (для дедупликации), `type`, `source`, `time`, `subject` (ключ агрегата), `dataschema`/версия, `correlationId`/`traceparent`. Это почти дословно CloudEvents (урок 8).

## Практика

Разделение типов на уровне кода — через маркер-интерфейсы и именование, чтобы ревью ловило ошибки:

```csharp
namespace EventLab.Contracts;

/// Факт. Прошедшее время. Владелец схемы — издатель.
public interface IIntegrationEvent
{
    Guid EventId { get; }
    DateTimeOffset OccurredAt { get; }
}

/// Намерение. Повелительное наклонение. Владелец схемы — получатель.
public interface ICommand
{
    Guid CommandId { get; }
}

// ECST: несёт всё, что нужно Shipping и Analytics, без обратного вызова
public sealed record OrderPlacedV1(
    Guid EventId,
    DateTimeOffset OccurredAt,
    Guid OrderId,
    string CustomerId,
    IReadOnlyList<OrderLineV1> Lines,
    decimal Total,
    string Currency) : IIntegrationEvent;

public sealed record OrderLineV1(string Sku, int Quantity, decimal UnitPrice);

// Notification: только идентификатор
public sealed record TelemetryBatchStoredV1(
    Guid EventId, DateTimeOffset OccurredAt, string DeviceId, long BatchId) : IIntegrationEvent;

// Команда — одному владельцу (Payments)
public sealed record ChargePaymentV1(Guid CommandId, Guid OrderId, decimal Amount, string Currency) : ICommand;
```

Архитектурный тест (NetArchTest / ArchUnitNET), чтобы `IIntegrationEvent` не назывался в повелительном наклонении и не лежал в проекте потребителя:

```csharp
[Fact]
public void Events_are_named_in_past_tense()
{
    var events = typeof(IIntegrationEvent).Assembly.GetTypes()
        .Where(t => t.IsAssignableTo(typeof(IIntegrationEvent)) && !t.IsInterface);

    // грубая эвристика: OrderPlacedV1, DeviceRegisteredV1 …
    var bad = events.Where(t => !Regex.IsMatch(t.Name, @"(ed|Started|Sent|Lost|Taken)V\d+$"));
    Assert.Empty(bad);
}
```

Таблица-классификатор для требований EventLab:

| Требование | Тип | Стиль / транспорт |
|---|---|---|
| «Датчик измерил температуру» | Event | ECST (значение в событии), MQTT → RabbitMQ |
| «Заказ создан — аналитике и складу» | Event | ECST, Kafka `orders.v1` |
| «Списать деньги за заказ» | Command | Очередь Payments |
| «Показать статус заказа в UI» | Query | HTTP `GET /orders/{id}` |
| «Перегрев > 80°C — включить вентилятор» | Command (устройству) | MQTT topic `devices/{id}/cmd` |

## Грабли

> [!warning] Команда, переодетая в событие
> `UserRegisteredSendEmail`, `OrderPlacedForShipping` — имя выдаёт, что издатель знает потребителя. Последствие: каждый новый потребитель меняет контракт издателя.

> [!warning] Query через брокер
> Request/reply поверх очереди (`ReplyTo` + `CorrelationId`) возможен, но вы получаете RPC с худшей латентностью, таймаутами без deadline и сложной отладкой. Для запросов — HTTP/gRPC.

> [!warning] Notification + чтение с реплики
> Потребитель получил `OrderPlaced {id}` и сразу пошёл в read-replica — заказа там ещё нет. Либо ECST, либо читать с primary, либо retry с задержкой.

> [!warning] Event sourcing «для резюме»
> ES — дорогое решение на годы: события нельзя удалить или переименовать, нужен upcasting. Без явной бизнес-ценности истории — не надо.

## 💡 Архитектор-угол

Первый вопрос на ревью любой event-driven схемы: **«кто владеет этой схемой и сколько у неё потребителей через год?»** Ответ определяет, событие это или команда, толстое оно или тонкое, и где оно документируется (урок 9). Зафиксируй правило команды: integration events — только прошедшее время, версия в имени или в `type`, ECST по умолчанию, notification — осознанно (PII, большие payload'ы).

## Самопроверка

> [!question]- Чем event принципиально отличается от command, кроме имени?
> Владелец схемы (издатель vs получатель), число получателей (0..N vs 1), возможность отказа (факт нельзя отклонить, команду можно), и знание отправителя о последствиях (у события — нет).

> [!question]- Когда event notification лучше ECST?
> Когда данные чувствительны (PII не хочется копировать в N сервисов), payload большой, или потребителей мало и им всё равно нужны свежие данные из источника.

> [!question]- Почему внутренние ES-события не стоит публиковать наружу как есть?
> Это внутренняя модель агрегата: она меняется вместе с рефакторингом домена. Опубликовав её, вы делаете каждый рефакторинг breaking change для чужих команд. Наружу — отдельные integration events.

> [!question]- В чём проблема choreography на 8 шагах?
> Процесс нигде не описан целиком: понять «где застрял заказ» можно только по логам/трейсам всех сервисов; циклические зависимости и компенсации расползаются. Нужен оркестратор (сага, workflow).

> [!question]- Почему query через брокер — антипаттерн по умолчанию?
> Это RPC с temporal coupling, но без нормальных deadline/статус-кодов, с лишним хопом и сложной корреляцией ответов. Брокер нужен для развязки во времени — у query её нет.

## Задание

- [ ] Создать solution `EventLab` с проектом `EventLab.Contracts` и интерфейсами `IIntegrationEvent` / `ICommand`.
- [ ] Описать 6–8 сообщений EventLab (телеметрия, заказы, платежи, команды устройству) и классифицировать их таблицей как выше.
- [ ] Для `OrderPlacedV1` написать две версии — notification и ECST — и выписать, какой сервис в какой версии должен делать обратный вызов.
- [ ] Добавить архитектурный тест на именование событий.
