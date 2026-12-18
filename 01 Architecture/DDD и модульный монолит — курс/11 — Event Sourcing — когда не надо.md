[[10 — CQRS|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Выделение сервиса из монолита]]

# Урок 11 — Event Sourcing: когда не надо

> [!summary] Коротко
> Event Sourcing (ES) — хранить не текущее состояние агрегата, а **поток событий**, и получать состояние свёрткой (`fold`) событий. Плюсы реальные: полный аудит, темпоральные запросы («каким был заказ во вторник»), переигрывание проекций, естественный источник integration events. Но цена высокая: **версионирование событий навсегда**, проекции для любого чтения, eventual consistency, сложность GDPR-удаления, непривычность для команды. Правило архитектора: ES — для **отдельных агрегатов в core**, где история *и есть* бизнес-ценность (бухгалтерия, медицинские назначения, торги), а не для всей системы. В .NET основные варианты — **Marten** (PostgreSQL) и **KurrentDB** (бывший EventStoreDB).

## Цель

Понимать механику ES, уметь реализовать ES-агрегат на Marten, знать проблемы версионирования и уметь аргументированно отказаться от ES.

## Термины

- **Event stream** — упорядоченные события одного агрегата (`order-<id>`).
- **Event store** — хранилище потоков с append-only записью и optimistic concurrency по версии потока.
- **Apply / fold** — применение событий к состоянию для восстановления агрегата.
- **Snapshot** — сохранённое состояние на версии N, чтобы не сворачивать 10 000 событий.
- **Projection** — read model, строящаяся из событий: inline (в той же транзакции), async (фоновой daemon), live (на лету).
- **Upcasting** — преобразование старой версии события в новую при чтении.
- **Crypto-shredding** — шифрование персональных данных ключом на субъекта; удаление ключа = «удаление» данных.

## Теория

### State-based vs Event-sourced

| | State-based (EF Core) | Event-sourced |
|---|---|---|
| Хранится | Текущее состояние | Все факты |
| Аудит | Отдельно (temporal tables, audit log) | Встроен |
| «Как было в момент T» | Сложно | Естественно |
| Чтение | Запрос к таблице | Проекции (CQRS обязателен) |
| Изменение схемы | Миграция таблиц | Версионирование событий, миграции проекций |
| Удаление данных (GDPR) | `DELETE` | Crypto-shredding / переписывание потоков |
| Ошибка в логике | Исправить данные `UPDATE` | Компенсирующее событие; данные неизменны |
| Порог входа команды | Низкий | Высокий |

### Как это работает

```mermaid
sequenceDiagram
    participant H as Handler
    participant ES as Event store
    participant A as Aggregate
    participant P as Projection
    H->>ES: FetchStream(order-42)
    ES-->>H: [Submitted v1, StockReserved v2]
    H->>A: fold(events) → state
    H->>A: Confirm() → [OrderConfirmed]
    H->>ES: Append(order-42, expectedVersion=2, [OrderConfirmed])
    ES-->>P: OrderConfirmed → update order_summary
    Note over H,ES: конфликт, если кто-то уже записал v3
```

### Когда ES оправдан

- Регуляторный или бизнес-аудит «кто, что, когда и почему» — **основное требование**, а не «было бы неплохо».
- Нужны темпоральные запросы и «переиграть историю с новыми правилами» (расчёт бонусов задним числом).
- Доменные эксперты сами думают событиями (бухгалтерия: проводки, а не «баланс»).
- Высокая конкуренция на запись, где append эффективнее update.

### Когда — не надо (чаще всего)

- CRUD, контент, справочники.
- Аудит нужен, но достаточно audit-таблицы / SQL Server temporal tables / outbox-архива.
- Команда без опыта, срок жёсткий, нет времени на версионирование.
- Много персональных данных и строгий GDPR без плана crypto-shredding.
- «Хотим CQRS» — CQRS не требует ES (урок 10).

### Версионирование событий — главный долг

События неизменны и живут вечно. Стратегии:

| Стратегия | Как |
|---|---|
| **Weak schema** | Добавлять только опциональные поля; десериализатор терпит отсутствие |
| **Upcasting** | При чтении `OrderSubmittedV1` превращается в `OrderSubmittedV2` (Marten поддерживает upcasters ⚠️ API сверяй с docs) |
| **New event type** | `OrderSubmittedV2` с новой семантикой; агрегат умеет применять оба |
| **Copy-transform stream** | Переписать поток в новый (крайний случай, ломает «неизменность») |

Никогда не переименовывай CLR-тип события без маппинга имени: Marten/KurrentDB хранят имя типа.

### Marten vs KurrentDB

| | Marten (JasperFx) | KurrentDB (бывш. EventStoreDB) |
|---|---|---|
| Хранилище | PostgreSQL (то же, что у Shop) | Отдельная БД |
| Плюсы | Нет новой инфраструктуры; документы + события; inline-проекции в транзакции | Специализирован: подписки, projections на сервере, масштаб потоков |
| .NET-пакет | `Marten` (8.x/9.x на 2026-12) | `KurrentDB.Client` (переименован с `EventStore.Client.Grpc`) |
| Для Shop | ✅ естественный выбор | Если ES — центр системы и нужна отдельная платформа |

## Практика

Агрегат с ES — пусть это будет **Payments** (история попыток оплаты и возвратов — реальная бизнес-ценность), а Orders остаётся state-based. Это и есть «ES точечно».

События и агрегат (Marten восстанавливает агрегат по конвенции `Apply` / `Create` ⚠️ имена методов-конвенций сверяй с docs Marten твоей версии):

```csharp
namespace Shop.Modules.Payments.Domain;

public sealed record PaymentRequested(Guid PaymentId, Guid OrderId, decimal Amount, string Currency);
public sealed record PaymentAuthorized(Guid PaymentId, string ProviderRef);
public sealed record PaymentCaptured(Guid PaymentId, decimal Amount);
public sealed record PaymentFailed(Guid PaymentId, string Reason);
public sealed record PaymentRefunded(Guid PaymentId, decimal Amount, string Reason);

public sealed class Payment
{
    public Guid Id { get; private set; }
    public Guid OrderId { get; private set; }
    public decimal Amount { get; private set; }
    public decimal Refunded { get; private set; }
    public PaymentState State { get; private set; }

    public static Payment Create(PaymentRequested e) =>
        new() { Id = e.PaymentId, OrderId = e.OrderId, Amount = e.Amount, State = PaymentState.Requested };

    public void Apply(PaymentAuthorized _) => State = PaymentState.Authorized;
    public void Apply(PaymentCaptured _) => State = PaymentState.Captured;
    public void Apply(PaymentFailed _) => State = PaymentState.Failed;
    public void Apply(PaymentRefunded e) { Refunded += e.Amount; if (Refunded == Amount) State = PaymentState.Refunded; }

    // решения — чистые функции: состояние + команда → события
    public IEnumerable<object> Refund(decimal amount, string reason)
    {
        if (State is not (PaymentState.Captured or PaymentState.Refunded))
            throw new DomainException("Only captured payments can be refunded");
        if (Refunded + amount > Amount)
            throw new DomainException("Refund exceeds captured amount");
        yield return new PaymentRefunded(Id, amount, reason);
    }
}

public enum PaymentState { Requested, Authorized, Captured, Failed, Refunded }
```

Регистрация Marten в модуле Payments (своя схема):

```csharp
services.AddMarten(opts =>
{
    opts.Connection(config.GetConnectionString("shopdb")!);
    opts.DatabaseSchemaName = "payments";
    opts.Events.StreamIdentity = StreamIdentity.AsGuid;
    opts.Projections.Snapshot<Payment>(SnapshotLifecycle.Inline);   // ⚠️ API Marten 7+; сверяй для 8/9
    opts.Projections.Add<PaymentHistoryProjection>(ProjectionLifecycle.Async);
})
.UseLightweightSessions()
.AddAsyncDaemon(DaemonMode.Solo);   // ⚠️ в кластере — HotCold
```

Handler команды с optimistic concurrency:

```csharp
internal sealed class RefundPaymentHandler(IDocumentSession session)
{
    public async Task HandleAsync(Guid paymentId, decimal amount, string reason, CancellationToken ct)
    {
        var stream = await session.Events.FetchForWriting<Payment>(paymentId, ct);   // ⚠️ Marten 7+
        if (stream.Aggregate is null) throw new NotFoundException(paymentId);

        foreach (var e in stream.Aggregate.Refund(amount, reason))
            stream.AppendOne(e);

        await session.SaveChangesAsync(ct);    // конфликт версии → ConcurrencyException
    }
}
```

Проекция для чтения:

```csharp
public sealed record PaymentHistory(Guid Id, Guid OrderId, List<string> Timeline);

// ⚠️ в Marten 8 базовый класс стал SingleStreamProjection<TDoc, TId> — проверь сигнатуру
internal sealed class PaymentHistoryProjection : SingleStreamProjection<PaymentHistory, Guid>
{
    public PaymentHistory Create(PaymentRequested e) => new(e.PaymentId, e.OrderId, [$"Requested {e.Amount} {e.Currency}"]);
    public void Apply(PaymentAuthorized e, PaymentHistory h) => h.Timeline.Add($"Authorized ({e.ProviderRef})");
    public void Apply(PaymentCaptured e, PaymentHistory h) => h.Timeline.Add($"Captured {e.Amount}");
    public void Apply(PaymentRefunded e, PaymentHistory h) => h.Timeline.Add($"Refunded {e.Amount}: {e.Reason}");
}
```

Integration events для других модулей (`PaymentCaptured` в `Payments.Contracts`) — **отдельные типы**, не сами ES-события: внутренние события можно версионировать по своим правилам, контракт — по своим. Публикация — через outbox (Marten + Wolverine дают это из коробки; в Shop — твой dispatcher, читающий из async-проекции/подписки ⚠️).

## Грабли

> [!warning] ES-события = integration events
> Публиковать внутренние события потока наружу как контракт — значит, любой рефакторинг модели ломает подписчиков. Транслируй.

> [!warning] Огромные потоки
> Поток «склад-1» с миллионом событий — неверная граница агрегата. Потоки должны быть короткими (жизненный цикл одного заказа/платежа). Snapshot — лекарство от симптома, а не от болезни.

> [!warning] Персональные данные в событиях
> Email и адрес в неизменяемом событии — проблема GDPR «права на удаление». Храни PII отдельно (ссылкой) или шифруй ключом на субъекта.

> [!warning] Проекции как источник решений
> Async-проекция отстаёт. Решения — только по агрегату, восстановленному из потока.

> [!warning] «Будем делать ES, потом разберёмся»
> Самое дорогое решение для отката: данные уже в форме событий. Требуй явного обоснования в ADR.

## 💡 Архитектор-угол

ES — классический пример решения, которое **сложно откатить и легко продать** («у нас будет полная история!»). Твоя роль — задать вопросы: какое бизнес-требование не решается audit-таблицей? кто будет поддерживать версионирование через 3 года? как удалить данные пользователя? Если ответы убедительны — применяй точечно, к одному-двум агрегатам core, на той же PostgreSQL через Marten, чтобы не добавлять инфраструктуру. Фраза для ADR: «Event Sourcing применяется только в контексте Payments; остальные модули state-based; переход других модулей требует отдельного ADR».

## Самопроверка

> [!question]- Назови три признака, что ES оправдан.
> Аудит/история — основное бизнес-требование; нужны темпоральные запросы или переигрывание с новыми правилами; эксперты мыслят событиями (проводки, торги).

> [!question]- Почему ES-события не стоит публиковать как integration events?
> Это внутренняя модель с собственным версионированием; наружу — стабильный контракт. Иначе любые изменения модели ломают подписчиков.

> [!question]- Какие стратегии версионирования событий есть?
> Weak schema (опциональные поля), upcasting при чтении, новый тип события, copy-transform потока (крайний случай).

> [!question]- Как совместить ES и GDPR?
> Не хранить PII в событиях (ссылки на отдельное хранилище) или crypto-shredding — шифровать ключом субъекта и удалять ключ.

> [!question]- Почему Marten — естественный выбор для Shop?
> Использует ту же PostgreSQL, нет новой инфраструктуры, есть inline-проекции в той же транзакции и документное хранилище.

## Задание

- [ ] Переведи модуль Payments на Marten с ES (агрегат `Payment`, события выше), Orders и Inventory остаются на EF Core.
- [ ] Проекция `PaymentHistory` + endpoint `GET /payments/{id}/history`.
- [ ] Версионирование: добавь в `PaymentRequested` поле `Method` (опциональное) и проверь, что старые события читаются.
- [ ] Напиши в `docs/adr/0002-event-sourcing-scope.md` где ES применён, где нет и почему — с альтернативой (audit table) и её ценой.
