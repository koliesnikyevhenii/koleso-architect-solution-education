[[04 — Bounded contexts и context mapping|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Модульный монолит в .NET]]

# Урок 5 — Tactical patterns: aggregates, entities, value objects

> [!summary] Коротко
> Это урок о том, **где в коде живут бизнес-правила**. Правила вида «нельзя оформить пустой заказ» должны проверяться в одном месте, которое невозможно обойти. Это место — **агрегат**: группа объектов, которая меняется как одно целое, в одной транзакции, и сама следит за своими правилами (**инвариантами**). Снаружи с агрегатом говорят только через его главный объект — **корень** (aggregate root). Внутри агрегата бывают **entities** (объекты со своей идентичностью: заказ, строка заказа) и **value objects** (просто значения: деньги, количество, адрес; в C# это `record`). Главные правила Вона Вернона: **маленькие агрегаты**, **ссылки на другие агрегаты — только по ID**, **одна транзакция меняет один агрегат**, **между агрегатами — согласованность «чуть позже»** (eventual consistency). В EF Core value objects сохраняются через owned types, complex types и value converters.

## Цель

После урока ты сможешь:

1. Отличить entity от value object и объяснить, почему `Money` — это значение, а `Order` — нет.
2. Найти в бизнесе инварианты и по ним решить, что входит в один агрегат, а что — нет.
3. Объяснить, почему агрегаты должны быть маленькими и почему между ними нельзя ставить навигационные свойства.
4. Написать агрегат и value objects на C# так, чтобы правила нельзя было обойти.
5. Сохранить их в базу через EF Core, не превращая доменную модель в набор DTO с публичными сеттерами.
6. Проверить все правила unit-тестами без базы.

## Где мы в курсе и зачем этот урок

Уроки 1–4 были **стратегией**: мы нашли subdomains, провели Event Storming и нарисовали context map. Теперь мы **заходим внутрь одного контекста** и решаем, как устроена его модель в коде. Это первая «тактика» и первый серьёзный код в Shop.

Откуда берётся материал для урока:

- **Design Level Event Storming (урок 3).** Большие жёлтые стикеры («Order», «StockItem») — это кандидаты в агрегаты. Команды, которые они принимают (`Submit Order`, `Reserve Stock`), станут методами агрегатов. События (`Order Submitted`) — доменными событиями.
- **Hot spots и правила с доски.** «Нельзя оплатить отменённый заказ», «резерв истекает через 15 минут» — это инварианты.
- **Context map (урок 4).** Order и StockItem в разных контекстах, поэтому они точно разные агрегаты, а связь между ними — через события.
- **Shared Kernel (задание 3 урока 4).** Туда кладём `Money`, `AggregateRoot`, `IDomainEvent`.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Агрегаты `Order`, `StockItem` | Модули Orders и Inventory — урок 6 |
| `Raise(new OrderSubmittedDomainEvent(...))` | Доменные события и outbox — урок 8 |
| Правило «один агрегат на транзакцию» | Сага резерв → оплата — урок 8, выделение сервиса — урок 12 |
| Методы-команды агрегата | Обработчики use case в vertical slices — урок 9 |
| Агрегаты только для записи | Чтение через отдельные модели — урок 10 (CQRS) |

## Термины

- **Entity (сущность)** — объект, у которого есть **идентичность**, живущая дольше его данных. Заказ №123 остаётся тем же заказом, даже если поменяли адрес и добавили строки. Два заказа с одинаковым содержимым — всё равно два разных заказа. Сравниваются по ID.
- **Value object (объект-значение)** — объект, который **полностью определяется своими данными**. Две купюры по 10 евро для тебя одинаковы, неважно, какая из них. `Money(10, "EUR") == Money(10, "EUR")`. Value object не меняют, а **заменяют целиком** на новый. Сравниваются по значениям.
- **Invariant (инвариант)** — бизнес-правило, которое должно быть **истинным всегда**, после любой операции: «сумма заказа = сумма строк», «нельзя добавить строку в отправленный заказ», «на складе нельзя зарезервировать больше, чем есть».
- **Aggregate (агрегат)** — группа связанных объектов (entities и value objects), которая **меняется как одно целое** и охраняет свои инварианты. Пример: заказ вместе со своими строками.
- **Aggregate root (корень агрегата)** — главная entity агрегата и **единственная дверь** в него. Все изменения идут через методы корня: строку заказа добавляют через `order.AddLine(...)`, а не напрямую в список.
- **Consistency boundary (граница согласованности)** — граница, внутри которой все правила гарантированно соблюдены в момент сохранения. Для агрегата она совпадает с одной транзакцией базы.
- **Eventual consistency (согласованность «в итоге»)** — данные в разных агрегатах могут быть несогласованы **короткое время**, но станут согласованы, когда обработаются события. «Заказ оформлен, резерв появится через секунду».
- **Domain event (доменное событие)** — факт, который агрегат «объявляет» после изменения: `OrderSubmittedDomainEvent`. Подробно — урок 8.
- **Strongly-typed ID (типизированный ID)** — `OrderId` вместо голого `Guid`, чтобы компилятор не дал перепутать ID заказа и ID товара.
- **Repository (репозиторий)** — «коллекция агрегатов»: загрузить корень по ID, сохранить. Существует **только для корней**: репозитория строк заказа не бывает.
- **Optimistic concurrency (оптимистичная блокировка)** — у агрегата есть номер версии. Если два пользователя одновременно поменяли один заказ, второй при сохранении получит конфликт, а не тихо затрёт изменения первого.
- **Anemic domain model (анемичная модель)** — классы с одними свойствами `{ get; set; }`, а все правила — в сервисах. Антипаттерн, от которого этот урок уводит.

## Теория

### Проблема: правила размазаны по сервисам

Так выглядит типичный «Clean Architecture»-код, в котором есть папка `Domain`, но нет модели:

```csharp
// Domain/Order.cs — просто мешок данных
public class Order
{
    public Guid Id { get; set; }
    public string Status { get; set; }
    public decimal Total { get; set; }
    public List<OrderLine> Lines { get; set; } = new();
}

// Application/OrderService.cs — правила здесь
public async Task AddLine(Guid orderId, Guid productId, int qty, decimal price)
{
    var order = await _db.Orders.Include(o => o.Lines).SingleAsync(o => o.Id == orderId);
    if (order.Status != "Draft") throw new Exception("...");
    order.Lines.Add(new OrderLine { ProductId = productId, Quantity = qty, Price = price });
    order.Total = order.Lines.Sum(l => l.Quantity * l.Price);
    await _db.SaveChangesAsync();
}
```

Пока сервис один, всё работает. Потом появляются:

- импорт заказов из CSV, который делает `order.Lines.Add(...)` и **забывает пересчитать `Total`**;
- админка, где можно поменять `Status` на что угодно, хоть `"Shipped"` без оплаты;
- фоновая задача, которая добавляет подарок в уже отправленный заказ, потому что не знала о проверке статуса.

Каждый новый вход в систему должен **помнить все правила**. Рано или поздно кто-то забудет. Суть урока в ответе: **пусть правила проверяет сам объект, и пусть его нельзя изменить в обход этих правил.**

### Entity или value object

Простой тест: **«если у двух объектов одинаковые данные — это одно и то же?»**

| Объект | Одинаковые данные = одно и то же? | Значит |
|---|---|---|
| Заказ | Нет: два заказа на одинаковые товары — разные заказы | Entity |
| Строка заказа | Нет, внутри заказа у неё своя жизнь (количество меняется) | Entity (внутри агрегата) |
| Деньги `10 EUR` | Да | Value object |
| Количество `3 шт.` | Да | Value object |
| Адрес доставки | Да: если адрес изменился, это просто другой адрес | Value object |
| Покупатель | Нет: у тёзок с одинаковым адресом — разные аккаунты | Entity (в другом контексте) |

Зачем вообще value objects, если можно хранить `decimal` и `string`:

- **Правила живут в значении.** `Quantity` не может быть ≤ 0 — проверка в конструкторе, и создать неправильное количество невозможно. С `int` эту проверку надо повторять везде.
- **Нельзя сложить несовместимое.** `Money.Add` не даст сложить евро с долларами. Два `decimal` сложатся молча.
- **Нельзя перепутать.** Метод `Reserve(Guid orderId, Guid productId)` легко вызвать с аргументами в неправильном порядке, и компилятор промолчит. `Reserve(OrderId, ProductId)` не скомпилируется.
- **Код говорит на языке бизнеса.** `Money Total` вместо `decimal Total` + `string Currency` рядом.

Эту проблему называют **primitive obsession** — «одержимость примитивами»: всё хранится в `string`, `int`, `Guid`, а смысл держится в голове разработчика.

### Инварианты: откуда они берутся

Инвариант — правило, нарушение которого **бизнес считает ошибкой**, а не просто неудобством. Где их искать:

- **Event Storming.** Каждый раз, когда на доске агрегат может отказать команде («заказ уже отправлен — нельзя»), рядом прячется инвариант.
- **Вопрос эксперту: «а что должно быть невозможно?».** «Не может быть оплаченного заказа без резерва», «не может быть отрицательного остатка».
- **Баги из прода.** Почти каждый баг «данные в странном состоянии» — нарушенный инвариант, который никто не охранял.

Примеры для Shop:

- в черновике заказа можно менять строки, после оформления — нельзя;
- сумма заказа всегда равна сумме строк;
- пустой заказ нельзя оформить;
- подтверждённый заказ нельзя отменить без возврата денег;
- на складе: доступно = на полке − активные резервы, и это число не может быть меньше нуля.

### Агрегат: что это и как с ним работать

Аналогия: **бланк заказа в бумажном магазине**. У бланка есть шапка (номер, клиент, статус) и строки. Никто не вписывает строку на отдельном листке и не кладёт его в папку «строки». Чтобы добавить строку, берут бланк целиком, проверяют, что он ещё не отправлен, вписывают строку и пересчитывают итог. Бланк — это агрегат, шапка — его корень, строки — его внутренние entities.

Правила работы с агрегатом:

1. **Снаружи видно только корень.** Методы `order.AddLine(...)`, `order.Submit(...)` — единственный способ изменить заказ. Список строк наружу отдаётся только для чтения.
2. **Корень проверяет все правила** при каждом изменении, до того как изменение произойдёт.
3. **Загружается и сохраняется целиком.** Репозиторий отдаёт `Order` со всеми строками, а не строки по отдельности.
4. **Одна транзакция — один агрегат.** В одном `SaveChanges` меняется только один агрегат.

### Как найти границу агрегата

Задай про каждое правило вопрос: **«должно ли оно быть истинным в момент сохранения, или допустимо, что оно станет истинным через несколько секунд?»**

- Если **в момент сохранения** — все данные, нужные для проверки, должны быть **в одном агрегате**. Иначе ты не проверишь правило в одной транзакции.
- Если **«через секунды» допустимо** — данные могут жить в разных агрегатах, а согласованность наступит через события.

| Правило | Мгновенно? | Вывод |
|---|---|---|
| Сумма заказа = сумма строк | Да | Строки внутри агрегата `Order` |
| Нельзя менять строки после Submit | Да | Внутри `Order` |
| Нельзя заказать больше, чем есть на складе | Нет — проверяется резервом, асинхронно | `StockItem` — другой агрегат, другой контекст |
| Клиент не может иметь > 5 неоплаченных заказов | Обычно допустимо «почти» | Не тащим все заказы клиента в один агрегат; проверка в use case + компенсация |

Третья строка — самая важная для понимания. Кажется, что «нельзя заказать больше, чем есть» — мгновенное правило. Но если положить остатки склада в агрегат `Order`, каждый заказ будет блокировать склад, и два покупателя не смогут оформить заказы одновременно. Бизнес на вопрос «можно ли принять заказ и через секунду сказать, что товара нет?» обычно отвечает «да, так и делаем». Значит, правило проверяется **на складе**, в агрегате `StockItem`, при резерве. Заказ узнаёт результат через событие `StockReserved` или `StockReservationFailed`.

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

### Четыре правила Вернона

Вон Вернон в книге «Implementing Domain-Driven Design» сформулировал правила проектирования агрегатов. Каждое из них — защита от конкретной проблемы.

1. **Моделируй настоящие инварианты в границах согласованности.** В агрегат входит только то, что нужно для его правил. Не «всё, что связано с заказом», а «всё, без чего нельзя проверить правила заказа».
2. **Делай агрегаты маленькими.** Подробно ниже.
3. **Ссылайся на другие агрегаты по ID.** В `OrderLine` хранится `ProductId`, а не объект `Product`. Иначе EF Core загрузит товар вместе с заказом, а разработчик сможет поменять товар через заказ — два агрегата в одной транзакции.
4. **Между агрегатами — eventual consistency.** Если изменение одного агрегата должно повлечь изменение другого, первый публикует событие, а второй меняется в **своей** транзакции, отдельно.

### Почему маленькие агрегаты

- **Агрегат загружается целиком.** Если в `Customer` лежат все его заказы, то загрузка покупателя ради смены email тянет тысячи строк.
- **Агрегат — единица блокировки.** Два человека одновременно меняют разные части большого агрегата и получают конфликт версий, хотя по смыслу друг другу не мешали.
- **Большой агрегат смешивает правила разных людей и процессов.** Значит, он меняется по разным причинам и ломается чаще.

Пример конфликта. Допустим, агрегат `Customer` содержит заказы. Покупатель оформляет заказ, и одновременно менеджер поддержки меняет ему телефон. Оба загрузили `Customer` версии 7. Первый сохранил — версия 8. Второй сохраняет и получает конфликт: «кто-то изменил покупателя». Хотя заказ и телефон никак не связаны. Если `Order` и `Customer` — отдельные агрегаты, конфликта нет.

Правило: в агрегате **корень + то, что нужно для его инвариантов**. Всё остальное — другие агрегаты, связь по ID, согласованность через domain events (урок 8).

### Eventual consistency между агрегатами: как это выглядит во времени

```mermaid
sequenceDiagram
    participant C as Покупатель
    participant O as Order (Orders)
    participant S as StockItem (Inventory)
    C->>O: Submit()
    Note over O: транзакция 1: Status = Submitted,<br/>событие OrderSubmitted
    O-->>S: OrderSubmitted (через outbox, урок 8)
    Note over S: транзакция 2: Reserve(),<br/>событие StockReserved
    S-->>O: StockReserved
    Note over O: транзакция 3: заказ знает,<br/>что резерв есть
```

Между транзакциями 1 и 2 проходит от миллисекунд до секунд. В это время заказ оформлен, а резерва ещё нет. Это **нормальное состояние**, а не баг, если бизнес о нём знает и согласился. Поэтому окно несогласованности обсуждают с бизнесом и записывают в требования (см. «Архитектор-угол»).

### Оптимистичная блокировка

Без неё два одновременных изменения одного заказа приводят к «потерянному обновлению»: второе сохранение затирает первое, и никто об этом не узнаёт.

С ней у агрегата есть `Version`. EF Core при сохранении пишет `UPDATE ... WHERE id = @id AND version = @старая_версия`. Если строка не обновилась, значит, кто-то успел раньше, и EF Core бросает `DbUpdateConcurrencyException`. Приложение может перечитать агрегат и повторить команду или сказать пользователю «заказ изменился, обновите страницу».

«Оптимистичная» — потому что мы надеемся, что конфликтов мало, и ничего заранее не блокируем, а только проверяем при записи.

### Repository: только для корней

Репозиторий отдаёт и сохраняет **агрегат целиком**:

```csharp
internal interface IOrderRepository
{
    Task<Order?> GetAsync(OrderId id, CancellationToken ct);
    void Add(Order order);
}
```

Репозитория `OrderLine` нет и быть не должно: если можно загрузить и сохранить строку отдельно, корень уже не охраняет правила. В EF Core роль репозитория часто играет сам `DbContext` с `DbSet<Order>` — это нормально, если `DbSet<OrderLine>` в нём нет.

### Value objects в .NET и EF Core

| Вариант | Когда | EF Core |
|---|---|---|
| `record` / `readonly record struct` с одним значением (`OrderId`, `Quantity`) | Обёртки примитивов | `HasConversion` |
| `record` с несколькими полями (`Money`, `Address`) | Составные значения | Owned type (`OwnsOne`) или complex type (`ComplexProperty`, EF Core 8+) |
| Коллекция VO | Теги, строки адреса | `OwnsMany` или JSON-колонка (`ToJson()`) |

Как это читать:

- **`HasConversion`** — EF Core хранит `OrderId` как обычный `uuid`, а при чтении оборачивает обратно в `OrderId`. В таблице это одна колонка.
- **Owned type (`OwnsOne`)** — `Money` сохраняется в колонки таблицы владельца: `total_amount`, `total_currency`. Своей таблицы нет. Внутри EF Core owned type исторически считается «сущностью с теневым ключом», отсюда некоторые странности (например, особое поведение с `null`).
- **Complex type (`ComplexProperty`, EF Core 8+)** — ближе к смыслу value object: ключа нет вообще, значение просто копируется в колонки владельца.

⚠️ Возможности complex types расширялись в EF Core 9/10 (коллекции, JSON, optional) — сверяй с «What's new» для своей версии.

## Практика

### Value objects и ID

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

Что заметить:

- **`record` даёт сравнение по значениям бесплатно.** `new Money(10, "EUR") == new Money(10, "EUR")` вернёт `true`. Это и есть поведение value object.
- **`Add` и `Multiply` не меняют объект, а возвращают новый** (`this with { ... }`). Value object неизменяем.
- **`Guid.CreateVersion7()`** создаёт GUID, который растёт со временем. Индексы в базе от этого фрагментируются меньше, чем от случайных GUID.
- **`Quantity` проверяет себя в конструкторе.** Неправильное количество просто нельзя создать. Одна оговорка: `default(Quantity)` у struct обходит конструктор и даёт `Value = 0`. Поэтому не используй `default` для value objects и не оставляй их неинициализированными.
- `Money` и `DomainException` по заданию переедут в Shared Kernel, а `OrderId` и `Quantity` остаются в модуле Orders: они нужны только ему.

### Агрегат с инвариантами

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

Как здесь охраняется каждый инвариант:

| Инвариант | Чем охраняется в коде |
|---|---|
| Изменить заказ можно только через корень | `_lines` приватный, наружу `IReadOnlyList`; у свойств `private set`; конструктор `OrderLine` и `Increase` — `internal` |
| Строки меняются только в черновике | `EnsureStatus(OrderStatus.Draft)` в начале `AddLine` |
| Сумма = сумма строк | `RecalculateTotal()` вызывается после каждого изменения строк; снаружи `Total` не поставить |
| Пустой заказ не оформить | Проверка `_lines.Count == 0` в `Submit` |
| Подтверждённый заказ не отменить | Проверка в `Cancel` |
| Одна валюта в заказе | `Money.Add` бросает исключение при разных валютах |

Ещё детали:

- **Методы названы командами с доски** (`Submit`, `Cancel`), а не `SetStatus`. Это ubiquitous language в коде.
- **`Create` — фабричный метод**, а не публичный конструктор. Новый заказ всегда создаётся в правильном начальном состоянии.
- **Время передаётся параметром** (`DateTimeOffset now`), а не берётся из `DateTime.UtcNow` внутри. Так тесты могут подставить любое время.
- **`Raise(...)`** только запоминает событие. Отправит его инфраструктура после сохранения (урок 8).
- **`private Order() { }`** нужен только EF Core, чтобы создавать объект при чтении из базы.

### Базовый класс (часть Shared Kernel — урок 4)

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

Здесь только общая механика: ID, версия для оптимистичной блокировки и список событий. Никакой бизнес-логики — поэтому ему можно в Shared Kernel.

### Маппинг в EF Core (модуль Orders, схема `orders`)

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

Как это читать:

- **Вся настройка базы — здесь, в `Infrastructure`.** В классе `Order` нет ни одного атрибута EF (`[Key]`, `[Column]`). Модель не знает, как её хранят.
- **`OwnsMany(o => o.Lines)`** говорит EF: строки принадлежат заказу, отдельно не живут, загружаются и удаляются вместе с ним. Это и есть граница агрегата в терминах EF Core.
- **`l.Property<int>("id")` — теневой ключ.** Таблице `order_lines` нужен первичный ключ, а в классе `OrderLine` ID не нужен. EF хранит его «в тени», модель о нём не знает.
- **`UsePropertyAccessMode(PropertyAccessMode.Field)`** — EF пишет в приватное поле `_lines` напрямую, минуя `IReadOnlyList`.
- **`Ignore(o => o.DomainEvents)`** — события не хранятся в таблице заказа (их сохранит outbox в уроке 8).
- **`HasConversion<string>()` для статуса** — в базе хранится `"Submitted"`, а не `1`. Так данные читаемы, и перестановка значений enum ничего не сломает.

> ⚠️ Инкремент `Version` в примере не показан: обычно это делает `SaveChangesInterceptor`, увеличивающий версию у изменённых корней; в PostgreSQL можно использовать системную колонку `xmin` (Npgsql: `UseXminAsConcurrencyToken` устарел в пользу `.IsRowVersion()` на `uint xmin` ⚠️ сверяй с документацией Npgsql EF provider).

### Тест инварианта — без БД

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

Это главная награда за всю работу урока: **бизнес-правила проверяются за миллисекунды, без базы, без HTTP, без моков**. Имя теста — это правило на языке бизнеса. Список таких тестов читается как спецификация заказа.

> [!note] Библиотека проверок
> `.Should()` — синтаксис FluentAssertions. С версии 8 она платная для коммерческого использования (для учёбы можно). Бесплатные альтернативы с тем же синтаксисом — форк **AwesomeAssertions** или **Shouldly** (`.ShouldThrow<DomainException>()`). Можно и обычный `Assert.Throws` из xUnit.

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

> [!warning] Путать валидацию ввода и инварианты
> «Email в форме обязателен» — это валидация запроса, ей место на входе (FluentValidation, атрибуты). «Оформленный заказ нельзя менять» — инвариант, ему место в агрегате. Первое зависит от экрана, второе — от бизнеса и не меняется, откуда бы ни пришла команда.

## 💡 Архитектор-угол

Размер агрегата — архитектурное решение, а не стиль кода: он определяет **конкуренцию за запись, производительность и границы транзакций**, а значит и то, где система будет eventually consistent.

На ревью дизайна спрашивай: «какой инвариант требует, чтобы это было в одном агрегате?». Если ответа нет, разделяй.

Согласуй с бизнесом допустимое окно несогласованности («резерв может появиться через 2 секунды после оформления»). Это требование, которое должно быть в спеке, а не сюрприз для QA, увидевшего заказ без резерва.

## Самопроверка

> [!question]- Чем entity отличается от value object? Приведи по два примера из Shop.
> Entity имеет идентичность и сравнивается по ID: Order, OrderLine, StockItem. Value object определяется данными, неизменяем и сравнивается по значениям: Money, Quantity, Address.

> [!question]- Что такое инвариант и почему его проверка должна жить в агрегате, а не в сервисе?
> Правило, которое должно быть истинным всегда. В агрегате его нельзя обойти: любой вход в систему (API, импорт, джоба) идёт через методы корня. В сервисе правило приходится повторять в каждом новом входе.

> [!question]- Как решить, должны ли две сущности быть в одном агрегате?
> Если есть инвариант, который должен быть истинным в момент коммита и затрагивает обе, — да. Если допустима eventual consistency — разные агрегаты, связь по ID и события.

> [!question]- Почему ссылки между агрегатами — только по ID?
> Чтобы не загружать и не менять чужие агрегаты в одной транзакции, не создавать скрытых зависимостей и сохранить возможность разнести их по контекстам/базам.

> [!question]- Что случится без оптимистичной блокировки, если два человека одновременно изменят один заказ?
> Потерянное обновление: второе сохранение затрёт первое без ошибки. С версией второй получит конфликт и сможет перечитать данные.

> [!question]- Чем owned type отличается от complex type в EF Core?
> Owned type концептуально сущность с теневым ключом (может быть отдельной таблицей, OwnsMany); complex type (EF 8+) — значение без ключа, ближе к семантике VO, хранится в колонках владельца/JSON.

> [!question]- Зачем `Cancel()` сделан идемпотентным?
> Отмена может прийти повторно (retry, at-least-once доставка события). Повтор не должен бросать ошибку или порождать второе событие.

> [!question]- Где проверять «на складе достаточно товара»?
> Не в агрегате Order: это инвариант Inventory (`StockItem.Reserve`). Order узнаёт результат через событие `StockReserved` / `StockReservationFailed`.

## Задание

> [!info] Подготовка: каркас решения
> Полный каркас модульного монолита (Host, Aspire, Contracts) соберём в уроке 6. Для этого урока нужны только доменные библиотеки и тесты, сразу в структуре урока 6, чтобы потом ничего не переносить. Из корня `shop-modular-monolith/`:
>
> ```text
> dotnet new sln -n Shop
> dotnet new classlib -n Shop.Shared.Kernel      -o src/Shared/Shop.Shared.Kernel
> dotnet new classlib -n Shop.Modules.Orders     -o src/Modules/Orders/Shop.Modules.Orders
> dotnet new classlib -n Shop.Modules.Inventory  -o src/Modules/Inventory/Shop.Modules.Inventory
> dotnet new xunit    -n Shop.Modules.Orders.Tests    -o tests/Shop.Modules.Orders.Tests
> dotnet new xunit    -n Shop.Modules.Inventory.Tests -o tests/Shop.Modules.Inventory.Tests
> dotnet sln add (все проекты)
> ```
>
> Ссылки: модули → `Shop.Shared.Kernel`; тесты → свой модуль. **Orders и Inventory друг на друга не ссылаются.** Классы агрегатов можно делать `public`, а в уроке 6 закрыть их через `internal` + `InternalsVisibleTo` для тестов.
>
> Если в уроке 4 ты положил `Money` и `PaymentId` в модуль Payments, перенеси `Money` в Shared Kernel.

- [ ] **1.** В Shop создай `Shop.Shared.Kernel` (`AggregateRoot<T>`, `IDomainEvent`, `DomainException`, `Money`).

> [!info] Как делать задание 1
> **Зачем.** Это общий фундамент для всех модулей. Он должен быть маленьким и без бизнес-логики, по правилам из ADR-0001 (урок 4).
>
> **Как это выглядит на реальных проектах.** Отдельный маленький проект `BuildingBlocks` / `SharedKernel`, который почти никогда не меняется. Каждое добавление в него обсуждают на ревью отдельно.
>
> **Что положить.** `AggregateRoot<TId>` и `Money` — из Практики. `IDomainEvent` — пустой маркерный интерфейс или интерфейс с одним свойством `DateTimeOffset OccurredAt`. `DomainException` — наследник `Exception` для нарушенных бизнес-правил: так его можно отличить от технических ошибок и, например, вернуть клиенту 422, а не 500.
>
> **Готово, когда:** проект собирается; в нём 4 типа и ничего с названиями модулей (никаких `Order*`, `Stock*`); у `Money` нет публичных сеттеров.
>
> **Время:** 15–20 мин.

- [ ] **2.** Реализуй агрегаты `Order` (Orders) и `StockItem` с `Reserve / Release / Expire` (Inventory). Инвариант Inventory: `Available = OnHand − Σ активных резервов ≥ 0`.

> [!info] Как делать задание 2
> **Зачем.** `Order` ты пишешь по образцу, `StockItem` — сам, с нуля. Это и есть проверка, что ты понял, как охранять инварианты.
>
> **Как это выглядит на реальных проектах.** Папка `Domain/` в модуле: агрегат, его внутренние entities, value objects и доменные события рядом. Методы названы командами бизнеса. На ревью смотрят три вещи: можно ли изменить состояние в обход методов, все ли правила с доски есть в коде, нет ли ссылок на другие агрегаты объектом.
>
> **`Order`.** Возьми код из Практики. Добавь недостающие доменные события (`OrderSubmittedDomainEvent`, `OrderCancelledDomainEvent`) как `record`, реализующие `IDomainEvent`.
>
> **`StockItem` — спроектируй сам по шагам:**
> 1. Выпиши правила склада на бумаге: что значит резерв, когда он активен, что делает «снять резерв», что делает «истёк». Вспомни hot spot «резерв истёк до оплаты» из урока 3.
> 2. Реши, что entity, а что value object. Подсказка: у резерва есть «своя жизнь» (активен → снят / истёк), и его ищут по `OrderId`.
> 3. Напиши методы-команды. Каждая проверяет правила **до** изменения и объявляет событие после.
> 4. Сделай `Release` и `Expire` идемпотентными: повторный вызов для уже снятого резерва ничего не ломает.
>
> **Начало** (дальше — сам):
>
> ```csharp
> public sealed class StockItem : AggregateRoot<ProductId>
> {
>     private readonly List<Reservation> _reservations = [];
>     public int OnHand { get; private set; }
>     public int Available => OnHand - /* сумма активных резервов */ 0;
>
>     public void Reserve(OrderId orderId, Quantity qty, DateTimeOffset now, TimeSpan holdFor)
>     {
>         // 1. правила: хватает ли Available? нет ли уже резерва на этот заказ?
>         // 2. изменение
>         // 3. Raise(new StockReserved...(...))
>     }
>
>     // Release(...), Expire(...)
> }
> ```
>
> `OrderId` и `ProductId` в Inventory — не те же типы, что в Orders: модули друг на друга не ссылаются. Объяви свои `OrderId` и `ProductId` в Inventory (или временно используй `Guid`) — в уроке 7 разберём, как контексты обмениваются ID.
>
> **Готово, когда:** у обоих агрегатов нет публичных сеттеров и изменяемых коллекций наружу; `Available` ни при каком порядке вызовов не становится отрицательным; каждый метод-команда объявляет событие; `Order` не ссылается на `StockItem` и наоборот.
>
> **Время:** 1–1,5 ч.

- [ ] **3.** Unit-тесты на все инварианты без БД (минимум 8).

> [!info] Как делать задание 3
> **Зачем.** Тесты доказывают, что правила действительно охраняются, и служат спецификацией: по их именам можно понять, как работает заказ, не читая код.
>
> **Как это выглядит на реальных проектах.** Отдельный тест-проект на модуль. Один тест — одно правило. Имя теста — предложение на языке бизнеса. Тест строится по схеме Arrange → Act → Assert. Такие тесты запускаются на каждом PR, потому что идут за секунды.
>
> **Шаблон имени:** `<что>_<при каком условии>_<что происходит>` или просто фраза-правило: `Submitted_order_rejects_new_lines`.
>
> **Как делать.** Сначала выпиши в комментарий список правил обоих агрегатов. Для каждого правила — минимум один тест на «нельзя» и, где имеет смысл, один на «можно». Обязательно проверь и **события**: после успешной команды есть ровно одно нужное событие, после отказа — ни одного нового.
>
> **Начало списка** (продолжи сам):
>
> ```text
> Order:
> - Submitted_order_rejects_new_lines          ← есть в Практике
> - Empty_order_cannot_be_submitted
> - ...
> StockItem:
> - Cannot_reserve_more_than_available
> - ...
> ```
>
> **Готово, когда:** минимум 8 тестов, все зелёные, ни один не использует базу или моки; у каждого правила из задания 2 есть тест; если закомментировать любую проверку в агрегате, падает хотя бы один тест (проверь это руками на 2–3 правилах).
>
> **Время:** 45–60 мин.

- [ ] **4.** Маппинг EF Core для обоих агрегатов; убедись, что `Order` не имеет навигации к `StockItem`.

> [!info] Как делать задание 4
> **Зачем.** Показать, что богатую модель можно сохранить в базу, не открывая сеттеры и не вешая атрибуты EF на доменные классы.
>
> **Как это выглядит на реальных проектах.** У каждого модуля свой `DbContext` и своя схема в базе (`orders`, `inventory`). Конфигурации лежат в `Infrastructure/Persistence/` как `IEntityTypeConfiguration<T>`. В уроке 6 эти контексты подключатся к PostgreSQL через Aspire.
>
> **Как делать.**
> 1. В каждый модуль добавь пакеты `Microsoft.EntityFrameworkCore` и `Npgsql.EntityFrameworkCore.PostgreSQL`.
> 2. Создай `OrdersDbContext` с `HasDefaultSchema("orders")` и `DbSet<Order>` (без `DbSet<OrderLine>`). То же для Inventory.
> 3. `OrderConfiguration` возьми из Практики, `StockItemConfiguration` напиши сам: резервы — через `OwnsMany`.
> 4. Проверь модель **без базы**: построить модель EF Core можно без подключения. Тест создаёт контекст с `UseNpgsql("Host=fake")` и смотрит `context.Model`:
>
> ```csharp
> var order = context.Model.FindEntityType(typeof(Order))!;
> order.GetNavigations().Should().NotContain(n => n.TargetEntityType.ClrType.Name == "StockItem");
> ```
>
> Вывод `context.Model.ToDebugString()` в консоль теста покажет всю модель: таблицы, колонки, ключи. Сверь, что `Money` лёг в колонки `total_amount` / `total_currency`.
>
> **Готово, когда:** оба контекста строят модель без ошибок; в доменных классах нет атрибутов и `using Microsoft.EntityFrameworkCore`; тест на отсутствие навигации зелёный; в модели Inventory нет ни одного типа из Orders.
>
> **Время:** 45–60 мин.
