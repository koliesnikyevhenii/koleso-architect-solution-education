[[04 — Bounded contexts и context mapping|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Модульный монолит в .NET]]

# Урок 5 — Tactical patterns: aggregates, entities, value objects

> [!summary] Коротко
> **Aggregate** — кластер объектов, который изменяется как единое целое в одной транзакции и охраняет свои **инварианты**. Снаружи доступен только корень (aggregate root). **Entity** — объект с идентичностью и жизненным циклом. **Value object** — неизменяемое значение без идентичности (`Money`, `Quantity`, `Address`), в C# — `record`. Главные правила Вона Вернона: **маленькие агрегаты**, **ссылки на другие агрегаты — по ID**, **одна транзакция — один агрегат**, **между агрегатами — eventual consistency**. В EF Core value objects ложатся на owned types / complex types и value converters.

## Цель

Уметь находить инварианты и по ним проводить границы агрегатов, писать агрегаты и value objects на C#, маппить их в EF Core без протекания инфраструктуры в модель.

## Термины

- **Invariant** — правило, которое должно быть истинно **всегда** после любой операции: «сумма заказа = сумма строк», «нельзя добавить строку в отправленный заказ».
- **Aggregate root** — единственная точка входа в агрегат; через него идут все изменения.
- **Consistency boundary** — граница, внутри которой гарантирована транзакционная согласованность.
- **Entity** — равенство по ID; **Value object** — равенство по значениям.
- **Strongly-typed ID** — `OrderId` вместо `Guid`, чтобы не перепутать.
- **Repository** — коллекция агрегатов: загрузить корень по ID, сохранить. Только для корней.
- **Optimistic concurrency** — версия/токен на агрегате, конфликт при параллельном изменении.

## Теория

### Как найти границу агрегата

Задай про каждое правило вопрос: **«должно ли оно быть истинным в момент коммита, или допустимо, что оно станет истинным через секунды?»**

| Правило | Мгновенно? | Вывод |
|---|---|---|
| Сумма заказа = сумма строк | Да | Строки внутри агрегата `Order` |
| Нельзя менять строки после Submit | Да | Внутри `Order` |
| Нельзя заказать больше, чем есть на складе | Нет — проверяется резервом, асинхронно | `StockItem` — другой агрегат, другой контекст |
| Клиент не может иметь > 5 неоплаченных заказов | Обычно допустимо «почти» | Не тащим все заказы клиента в один агрегат; проверка в use case + компенсация |

```mermaid
flowchart TB
    subgraph OrderAgg[Aggregate: Order]
      O[Order — root<br/>OrderId, Status, Total]
      L1[OrderLine]
      L2[OrderLine]
      O --> L1 & L2
      M[Money — VO]
      L1 -.-> M
    end
    subgraph StockAgg[Aggregate: StockItem — Inventory]
      S[StockItem — root]
      R[Reservation]
      S --> R
    end
    O -. "ProductId (по ID, не ссылкой)" .-> S
```

### Почему маленькие агрегаты

- Агрегат загружается целиком → большой агрегат = медленные запросы.
- Агрегат — единица блокировки → большой = частые конфликты concurrency.
- Большой агрегат почти всегда смешивает инварианты разных людей/процессов.

Правило: в агрегате **корень + то, что нужно для его инвариантов**. Всё остальное — другие агрегаты, связь по ID, согласованность через domain events (урок 8).

### Value objects в .NET

| Вариант | Когда | EF Core |
|---|---|---|
| `record` / `readonly record struct` с одним значением (`OrderId`, `Quantity`) | Обёртки примитивов | `HasConversion` |
| `record` с несколькими полями (`Money`, `Address`) | Составные значения | Owned type (`OwnsOne`) или complex type (`ComplexProperty`, EF Core 8+) |
| Коллекция VO | Теги, строки адреса | `OwnsMany` или JSON-колонка (`ToJson()`) |

Complex types (EF Core 8+) ближе к семантике VO: нет скрытого ключа, значение копируется; owned types исторически были «сущностями с ключом-тенью» ⚠️ возможности complex types расширялись в EF Core 9/10 (коллекции, JSON, optional) — сверяй с «What's new» для своей версии.

## Практика

Value objects и ID:

```csharp
namespace Shop.Modules.Orders.Domain;

public readonly record struct OrderId(Guid Value)
{
    public static OrderId New() => new(Guid.CreateVersion7()); // .NET 9+: сортируемые GUID
}

public readonly record struct ProductId(Guid Value);

public sealed record Money(decimal Amount, string Currency)
{
    public static Money Zero(string currency) => new(0m, currency);

    public Money Add(Money other)
    {
        if (other.Currency != Currency)
            throw new DomainException($"Currency mismatch: {Currency} vs {other.Currency}");
        return this with { Amount = Amount + other.Amount };
    }

    public Money Multiply(int factor) => this with { Amount = Amount * factor };
}

public readonly record struct Quantity
{
    public int Value { get; }
    public Quantity(int value)
    {
        if (value <= 0) throw new DomainException("Quantity must be positive");
        Value = value;
    }
}
```

Агрегат с инвариантами:

```csharp
public enum OrderStatus { Draft, Submitted, Confirmed, Cancelled }

public sealed class Order : AggregateRoot<OrderId>
{
    private readonly List<OrderLine> _lines = [];

    private Order() { } // для EF Core

    public Guid CustomerId { get; private set; }
    public OrderStatus Status { get; private set; }
    public Money Total { get; private set; } = Money.Zero("EUR");
    public IReadOnlyList<OrderLine> Lines => _lines;

    public static Order Create(Guid customerId, string currency) => new()
    {
        Id = OrderId.New(), CustomerId = customerId,
        Status = OrderStatus.Draft, Total = Money.Zero(currency),
    };

    public void AddLine(ProductId productId, Quantity qty, Money unitPrice)
    {
        EnsureStatus(OrderStatus.Draft);
        var existing = _lines.SingleOrDefault(l => l.ProductId == productId);
        if (existing is not null) existing.Increase(qty);
        else _lines.Add(new OrderLine(productId, qty, unitPrice));
        RecalculateTotal();
    }

    public void Submit(DateTimeOffset now)
    {
        EnsureStatus(OrderStatus.Draft);
        if (_lines.Count == 0) throw new DomainException("Cannot submit an empty order");
        Status = OrderStatus.Submitted;
        Raise(new OrderSubmittedDomainEvent(Id, CustomerId, Total, now));
    }

    public void Cancel(string reason, DateTimeOffset now)
    {
        if (Status is OrderStatus.Cancelled) return;          // идемпотентно
        if (Status is OrderStatus.Confirmed) throw new DomainException("Confirmed order cannot be cancelled");
        Status = OrderStatus.Cancelled;
        Raise(new OrderCancelledDomainEvent(Id, reason, now));
    }

    private void RecalculateTotal() =>
        Total = _lines.Aggregate(Money.Zero(Total.Currency), (sum, l) => sum.Add(l.LineTotal));

    private void EnsureStatus(OrderStatus expected)
    {
        if (Status != expected) throw new DomainException($"Order is {Status}, expected {expected}");
    }
}

public sealed class OrderLine
{
    private OrderLine() { }
    internal OrderLine(ProductId productId, Quantity qty, Money unitPrice)
        => (ProductId, Quantity, UnitPrice) = (productId, qty, unitPrice);

    public ProductId ProductId { get; private set; }
    public Quantity Quantity { get; private set; }
    public Money UnitPrice { get; private set; } = null!;
    public Money LineTotal => UnitPrice.Multiply(Quantity.Value);

    internal void Increase(Quantity by) => Quantity = new Quantity(Quantity.Value + by.Value);
}
```

Базовый класс (часть Shared Kernel — урок 4):

```csharp
public abstract class AggregateRoot<TId>
{
    private readonly List<IDomainEvent> _events = [];
    public TId Id { get; protected init; } = default!;
    public int Version { get; private set; }               // concurrency token
    public IReadOnlyList<IDomainEvent> DomainEvents => _events;
    protected void Raise(IDomainEvent e) => _events.Add(e);
    public void ClearDomainEvents() => _events.Clear();
}
```

Маппинг в EF Core (модуль Orders, схема `orders`):

```csharp
internal sealed class OrderConfiguration : IEntityTypeConfiguration<Order>
{
    public void Configure(EntityTypeBuilder<Order> b)
    {
        b.ToTable("orders");
        b.HasKey(o => o.Id);
        b.Property(o => o.Id).HasConversion(id => id.Value, v => new OrderId(v));
        b.Property(o => o.Status).HasConversion<string>().HasMaxLength(32);
        b.Property(o => o.Version).IsConcurrencyToken();

        b.OwnsOne(o => o.Total, m =>
        {
            m.Property(x => x.Amount).HasColumnName("total_amount").HasPrecision(18, 2);
            m.Property(x => x.Currency).HasColumnName("total_currency").HasMaxLength(3);
        });

        b.OwnsMany(o => o.Lines, l =>
        {
            l.ToTable("order_lines");
            l.WithOwner().HasForeignKey("order_id");
            l.Property<int>("id");                       // shadow key
            l.HasKey("id");
            l.Property(x => x.ProductId).HasConversion(p => p.Value, v => new ProductId(v));
            l.Property(x => x.Quantity).HasConversion(q => q.Value, v => new Quantity(v));
            l.OwnsOne(x => x.UnitPrice);
        });

        b.Navigation(o => o.Lines).UsePropertyAccessMode(PropertyAccessMode.Field);
        b.Ignore(o => o.DomainEvents);
    }
}
```

> ⚠️ Инкремент `Version` в примере не показан: обычно это делает `SaveChangesInterceptor`, увеличивающий версию у изменённых корней; в PostgreSQL можно использовать системную колонку `xmin` (Npgsql: `UseXminAsConcurrencyToken` устарел в пользу `.IsRowVersion()` на `uint xmin` ⚠️ сверяй с документацией Npgsql EF provider).

Тест инварианта — без БД:

```csharp
[Fact]
public void Submitted_order_rejects_new_lines()
{
    var order = Order.Create(Guid.NewGuid(), "EUR");
    order.AddLine(new ProductId(Guid.NewGuid()), new Quantity(1), new Money(10, "EUR"));
    order.Submit(DateTimeOffset.UtcNow);

    var act = () => order.AddLine(new ProductId(Guid.NewGuid()), new Quantity(1), new Money(5, "EUR"));

    act.Should().Throw<DomainException>();
    order.DomainEvents.Should().ContainSingle(e => e is OrderSubmittedDomainEvent);
}
```

## Грабли

> [!warning] Публичные сеттеры и `List<T>` наружу
> `order.Lines.Add(...)` в обход корня — и инвариант суммы сломан. Коллекции — `IReadOnlyList`, изменения — методами корня.

> [!warning] Навигационные свойства между агрегатами
> `Order.Customer.Orders...` — EF Core радостно загрузит пол-базы и позволит изменить два агрегата в одной транзакции. Между агрегатами — только ID.

> [!warning] Валидация «где-то в сервисе»
> Если `Submit()` не проверяет пустой заказ, а проверяет контроллер — завтра появится второй вызов (джоба, импорт), и правило обойдут.

> [!warning] Изменение двух агрегатов в одной транзакции
> «Так быстрее»: `order.Submit(); stockItem.Reserve(...); SaveChanges()`. Это сцепляет контексты и делает невозможным выделение в сервисы. Только через событие.

> [!warning] Value object с идентичностью
> Если у `Address` появился ID и его редактируют по месту — это уже entity. Не путай: VO заменяют целиком (`order.ChangeAddress(newAddress)`).

## 💡 Архитектор-угол

Размер агрегата — архитектурное решение, а не стиль кода: он определяет **контеншн, производительность и границы транзакций**, а значит и то, где система будет eventually consistent. На ревью дизайна спрашивай: «какой инвариант требует, чтобы это было в одном агрегате?» — если ответа нет, разделяй. И согласуй с бизнесом допустимое окно несогласованности («резерв может появиться через 2 секунды после оформления»): это требование, которое должно быть в спеке, а не сюрприз.

## Самопроверка

> [!question]- Как решить, должны ли две сущности быть в одном агрегате?
> Если есть инвариант, который должен быть истинным в момент коммита и затрагивает обе, — да. Если допустима eventual consistency — разные агрегаты, связь по ID и события.

> [!question]- Почему ссылки между агрегатами — только по ID?
> Чтобы не загружать и не менять чужие агрегаты в одной транзакции, не создавать скрытых зависимостей и сохранить возможность разнести их по контекстам/базам.

> [!question]- Чем owned type отличается от complex type в EF Core?
> Owned type концептуально сущность с теневым ключом (может быть отдельной таблицей, OwnsMany); complex type (EF 8+) — значение без ключа, ближе к семантике VO, хранится в колонках владельца/JSON.

> [!question]- Зачем `Cancel()` сделан идемпотентным?
> Отмена может прийти повторно (retry, at-least-once доставка события). Повтор не должен бросать ошибку или порождать второе событие.

> [!question]- Где проверять «на складе достаточно товара»?
> Не в агрегате Order: это инвариант Inventory (`StockItem.Reserve`). Order узнаёт результат через событие `StockReserved` / `StockReservationFailed`.

## Задание

- [ ] В Shop создай `Shop.Shared.Kernel` (`AggregateRoot<T>`, `IDomainEvent`, `DomainException`, `Money`).
- [ ] Реализуй агрегаты `Order` (Orders) и `StockItem` с `Reserve / Release / Expire` (Inventory). Инвариант Inventory: `Available = OnHand − Σ активных резервов ≥ 0`.
- [ ] Unit-тесты на все инварианты без БД (минимум 8).
- [ ] Маппинг EF Core для обоих агрегатов; убедись, что `Order` не имеет навигации к `StockItem`.
