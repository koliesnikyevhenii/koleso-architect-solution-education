[[08 — Domain events и outbox|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — CQRS]]

# Урок 9 — Vertical slices vs layered

> [!summary] Коротко
> Уроки 6–8 отвечали на вопрос «**где граница** между частями системы»: модули, контракты, события. Этот урок — про другой вопрос: **как разложить код внутри одного модуля**, чтобы одну фичу было легко найти и поменять.
>
> Есть два подхода:
> 1. **Слои** (layered, Clean Architecture) — код группируется по технической роли: все контроллеры в одной папке, все сервисы в другой, все репозитории в третьей. Одна фича «Оформить заказ» размазана по 5–7 местам.
> 2. **Вертикальные срезы** (vertical slices, подход Джимми Богарда) — код группируется по фиче: всё для «Оформить заказ» лежит в папке `Features/SubmitOrder/`.
>
> Это не война «кто прав». В Shop мы берём гибрид: **модули режутся по контекстам** (урок 6), **внутри модуля — по фичам-срезам**, а **агрегаты** из урока 5 лежат рядом в папке `Domain/` и используются теми срезами, где есть бизнес-правила. Фичам без правил (показать заказ, поправить справочник) доменная модель не нужна: срез может работать прямо с `DbContext`.

## Цель

После урока ты сможешь:

1. Объяснить, чем слоистая организация отличается от вертикальных срезов, на примере одной фичи.
2. Разложить модуль Orders на `Domain / Infrastructure / Features` и написать срез-команду и срез-запрос.
3. Для каждой фичи решить, «сколько архитектуры» ей нужно: агрегат, прямой запрос или простой скрипт.
4. Понять, когда слоистая Clean Architecture всё-таки оправдана — и почему только внутри модуля.
5. Закрепить правило «срезы не зовут друг друга» тестом архитектуры.

## Где мы в курсе и зачем этот урок

Что уже есть в Shop:

- **Урок 5** дал агрегаты `Order` и `StockItem`: правила живут в них.
- **Урок 6** сделал модули отдельными сборками со своими `DbContext` и схемами.
- **Урок 7** дал контракты и обработчики: `SubmitOrderHandler`, `ReserveStockHandler`, папку `Orders/Features/Fulfillment` с реакциями на `StockReserved`, `PaymentCaptured`.
- **Урок 8** сделал доставку надёжной: `Enqueue` и `Send` теперь пишут сообщение в outbox-таблицу модуля в той же транзакции, что и бизнес-данные, а фоновый dispatcher доставляет его подписчикам. Метод `FlushAsync` из наивной шины исчез.

Заметь: в уроке 7 мы уже назвали папку `Features/Fulfillment` и положили туда обработчики одного процесса. Это и был первый вертикальный срез, просто без объяснения. Теперь модуль растёт: появятся эндпоинты, валидация, запросы для экранов, отмена заказа, список заказов. Если не договориться, как это раскладывать, через месяц в модуле будет либо папка `Services/` с классом `OrderService` на 2000 строк, либо десяток слоёв ради одного `SELECT`.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Структура `Domain / Infrastructure / Features` | Во всех следующих уроках новые фичи добавляются как новые папки-срезы |
| Срезы-запросы (`GetOrder`, `ListOrders`) с прямым чтением | Урок 10 (CQRS): это «уровень 1», и список заказов переедет на read model |
| Тонкий handler команды: загрузить → метод агрегата → сохранить | Урок 11: тот же handler будет работать поверх Event Sourcing без изменений в эндпоинте |
| Integration-тест на `SubmitOrder` с реальным PostgreSQL | Урок 12: тот же тест проверит, что после выделения Payments заказ всё ещё оформляется |
| Тест архитектуры «срезы не зовут друг друга» | Практикум урока 14 |

## Термины

- **Слоистая архитектура** (layered architecture) — код делится на слои по технической роли, и зависимости идут в одну сторону: UI → Application → Domain, а Infrastructure реализует интерфейсы, объявленные внутри. В Shop это выглядело бы как папки `Controllers/`, `Application/Services/`, `Domain/`, `Infrastructure/Repositories/`.
- **Clean / Onion / Hexagonal** — разновидности слоистой архитектуры, где домен в центре и ни от чего не зависит, а база, HTTP и внешние сервисы — «адаптеры», подключённые к «портам» (интерфейсам). Пример из урока 4: `IPaymentGateway` — порт, `StripePaymentGateway` и `FakePaymentGateway` — адаптеры.
- **Вертикальный срез** (vertical slice) — всё, что нужно одному use case, в одном месте: эндпоинт, модель запроса, валидация, handler, маппинг, тесты. «Вертикальный» — потому что он пронизывает все «слои» сверху вниз, от HTTP до базы, но только для одной фичи. Пример: папка `Features/SubmitOrder/`.
- **Feature folder** — просто папка на фичу. Срез — это feature folder плюс договорённость, что всё нужное фиче лежит внутри.
- **Use case** — одно действие пользователя или системы, у которого есть смысл для бизнеса: «оформить заказ», «отменить заказ», «посмотреть заказ». Один use case = один срез.
- **Связанность** (coupling) — насколько части системы зависят **друг от друга**. **Сцепленность** (cohesion) — насколько то, что лежит **вместе**, действительно относится к одному делу. Хорошо: высокая сцепленность внутри фичи (всё про оформление — в одной папке) и низкая связанность между фичами (поменял отмену — оформление не задело).
- **Transaction script** — процедура, которая выполняет use case напрямую с данными, без доменной модели: прочитал строку, поменял поле, сохранил. Звучит как антипаттерн, но для фич без бизнес-правил это самый честный и короткий код.
- **Lasagna architecture** — «лазанья»: столько слоёв, что ради простого `SELECT` надо пройти контроллер → сервис → интерфейс сервиса → репозиторий → интерфейс репозитория → маппер → DTO.
- **Rule of three** — выносить общий код только тогда, когда он повторился в третий раз. До этого небольшое дублирование дешевле неправильной абстракции.

## Теория

### 1. Одна фича, две раскладки

Возьмём фичу, которую мы уже писали в уроке 7: **«Оформить заказ»**. Покупатель отправляет корзину, Orders создаёт заказ, проверяет правила, сохраняет и просит склад отложить товар.

**Как это выглядит в слоистой раскладке.** Типичный .NET-проект «по шаблону Clean Architecture»:

```text
Shop.Modules.Orders/
├─ Api/Controllers/OrdersController.cs              ← метод Submit
├─ Application/
│  ├─ Interfaces/IOrderService.cs                   ← метод SubmitAsync
│  ├─ Services/OrderService.cs                      ← реализация SubmitAsync (+ Cancel, Get, List...)
│  ├─ Dtos/SubmitOrderDto.cs
│  ├─ Validators/SubmitOrderDtoValidator.cs
│  └─ Mappings/OrderMappingProfile.cs
├─ Domain/Order.cs
└─ Infrastructure/
   ├─ Repositories/IOrderRepository.cs
   └─ Repositories/OrderRepository.cs
```

Чтобы прочитать, как оформляется заказ, надо открыть **8 файлов в 6 папках**. А теперь бизнес просит: «добавьте к заказу комментарий покупателя». Ты трогаешь `SubmitOrderDto`, валидатор, маппинг, `OrderService`, `Order`, возможно репозиторий. Плюс класс `OrderService` содержит методы всех фич заказа сразу, и твой PR конфликтует с PR коллеги, который чинит отмену.

**Как это выглядит в вертикальных срезах:**

```text
Shop.Modules.Orders/
├─ Domain/Order.cs
├─ Infrastructure/OrdersDbContext.cs
└─ Features/
   ├─ SubmitOrder/SubmitOrder.cs        ← запрос, валидация, эндпоинт, handler
   ├─ CancelOrder/CancelOrder.cs
   └─ GetOrder/GetOrder.cs
```

Комментарий покупателя — это изменения в `Features/SubmitOrder/` и, если это правило заказа, в `Domain/Order.cs`. Отмена живёт в другой папке, конфликтов нет. Новый человек в команде (или AI-агент) находит фичу по названию папки.

### 2. Почему слои вообще появились

Слои придумали не зря. Их сильные стороны:

- **Понятно, «где что»**: все контроллеры тут, все репозитории там. Новичок знает, куда класть новый класс.
- **Домен изолирован**: в слое `Domain` нет EF Core и HTTP, его легко тестировать. Это правило мы уже проверяем тестом архитектуры с урока 6.
- **Легко подменить инфраструктуру**: интерфейс репозитория в центре, реализация — снаружи.

Проблема не в слоях как идее, а в **слоях по умолчанию для всего**. Для «оформить заказ» с правилами агрегата это оправдано. Для «показать заказ» получается лазанья: контроллер вызывает сервис, сервис — репозиторий, репозиторий грузит **весь агрегат** со строками, маппер превращает его в DTO. А нужно было одно: `SELECT` нужных колонок.

### 3. Сравнение — теперь таблица

Когда обе раскладки на одном примере перед глазами, можно сравнить. Колонка «Критерий» — что мы оцениваем; две другие — как каждый подход с этим справляется.

| Критерий | Layered / Clean | Vertical slices |
|---|---|---|
| Единица изменения | Фича размазана по 4–6 проектам или папкам | Фича в одной папке |
| Абстракции | Repository, Service, DTO на каждый слой — по умолчанию | Только там, где нужны |
| Сложные бизнес-правила | Хорошо: есть слой Domain | Нужна общая доменная модель модуля, иначе правила дублируются по срезам |
| CRUD-фичи | Много церемоний | Минимум кода |
| Онбординг | Понятно «где что лежит по типу» | Понятно «где лежит фича» |
| Главный риск | Лазанья: 7 слоёв ради `SELECT` | Дублирование логики между срезами |
| Для AI-агентов | Агенту надо трогать много мест | Контекст фичи компактный — агенту проще |

Посмотри на строку «Сложные бизнес-правила». Это главный риск «чистых» срезов: если в каждом handler'е своя проверка «нельзя добавить строку в отправленный заказ», через полгода в одном из пяти мест её забудут. Поэтому мы не выбрасываем агрегаты из урока 5, а делаем гибрид.

### 4. Гибрид для модуля Shop

```mermaid
flowchart TB
    subgraph Orders[Shop.Modules.Orders]
      subgraph F[Features]
        S1[SubmitOrder/<br/>Endpoint, Request, Handler, Validator]
        S2[CancelOrder/]
        S3[GetOrder/<br/>Query → прямой SQL/EF projection]
        S4[ListOrders/]
        S5[Fulfillment/<br/>реакции на StockReserved, PaymentCaptured]
      end
      D[Domain/<br/>Order, OrderLine, OrderId, события]
      INF[Infrastructure/<br/>OrdersDbContext, Outbox, Configurations]
      S1 & S2 & S5 --> D
      S1 & S2 & S3 & S4 & S5 --> INF
      S3 -. "без домена" .-> INF
    end
```

Как читать схему: срезы-команды (`SubmitOrder`, `CancelOrder`, `Fulfillment`) идут через домен, потому что меняют заказ и должны соблюдать его правила. Срезы-запросы (`GetOrder`, `ListOrders`) идут прямо в базу: они ничего не меняют, правила им не нужны. Все срезы используют общую инфраструктуру модуля (`OrdersDbContext`, outbox).

Четыре правила гибрида:

1. **Команды с бизнес-правилами** → handler загружает агрегат, вызывает его метод, сохраняет. Логика — в агрегате, handler тонкий. Пример: `SubmitOrder`, `CancelOrder`.
2. **Запросы** → handler читает напрямую: `AsNoTracking()` + `Select` в DTO, или Dapper. Агрегаты для чтения не грузим — подробно в уроке 10. Пример: `GetOrder`.
3. **Простые фичи без правил** → transaction script прямо в handler'е. Пример в Inventory: «задать порог дозаказа для товара» — просто поменять число, никаких инвариантов. Это честно.
4. **Общий код между срезами** выносится, когда он **реально** общий, в третий раз (rule of three), а не «на будущее» ([[YAGNI]]).

### 5. Как решить, сколько архитектуры нужно фиче

Для каждой новой фичи задай два вопроса:

- **Она меняет данные?** Нет → это запрос, читай напрямую (правило 2).
- **Есть ли правило, которое может нарушиться?** Да → через агрегат (правило 1). Нет → transaction script (правило 3).

Пройдём по фичам Shop:

| Фича | Меняет данные? | Есть правило? | Как делаем |
|---|---|---|---|
| Оформить заказ | Да | Да: непустой, только из `Draft` | Агрегат `Order` |
| Отменить заказ | Да | Да: подтверждённый не отменяется | Агрегат `Order` |
| Показать заказ | Нет | — | Прямая проекция в DTO |
| Список заказов покупателя | Нет | — | Прямая проекция (в уроке 10 — read model) |
| Поправить остаток на складе после инвентаризации | Да | Да: `Available` не может стать отрицательным | Агрегат `StockItem` |
| Задать порог дозаказа | Да | Нет | Transaction script |

Обрати внимание на «поправить остаток». Кажется, что это простой CRUD: «записать новое число». Но если на складе 10 штук, 8 из них зарезервированы, а кладовщик вводит 5, то `Available` станет −3. Правило есть — значит, через агрегат. Это частая ошибка: фича выглядит как CRUD, а внутри прячется инвариант.

### 6. Когда слоистая Clean Architecture оправдана

- Модуль — **core** с богатой моделью и множеством внешних адаптеров: несколько платёжных провайдеров, ERP, склад-партнёр. Порты и адаптеры здесь реально нужны.
- Команда большая и к ней привыкла; однородность важнее локального удобства.
- Требование «домен без зависимостей» — оно, кстати, есть и в гибриде и проверяется тестом из урока 6.

Важное различие: **Clean Architecture — на уровне модуля, а не всего решения**. Проекты `Shop.Domain`, `Shop.Application`, `Shop.Infrastructure` на всё приложение означают, что код снова сгруппирован по слоям поперёк модулей: один `Application` знает про заказы, склад и оплату сразу. Это слоистый монолит, а не модульный, и вся работа уроков 6–8 обнуляется.

## Практика

### Шаг 1. Структура модуля

```text
Shop.Modules.Orders/
├─ Domain/                    Order.cs, OrderLine.cs, OrderStatus.cs, Events/
├─ Infrastructure/            OrdersDbContext.cs, Configurations/, Outbox/
└─ Features/
   ├─ SubmitOrder/
   │  ├─ SubmitOrder.cs       // request + endpoint + handler + validator в одном файле — нормально
   │  └─ SubmitOrderTests.cs  // (или в тестовом проекте, с тем же именем папки)
   ├─ CancelOrder/CancelOrder.cs
   ├─ GetOrder/GetOrder.cs
   └─ Fulfillment/            // обработчики из урока 7: RequestPaymentWhenStockReserved и др.
```

**Что заметить:**

- Несколько классов в одном файле `SubmitOrder.cs` — это нормально, если они нужны только этой фиче. Открыл один файл — увидел фичу целиком. Когда файл перерастёт ~200 строк, разбей его на файлы **внутри той же папки**.
- `Domain/` и `Infrastructure/` — общие для всех срезов модуля. Срезы не общаются друг с другом напрямую, только через эти общие части.
- Папка `Fulfillment` — тоже срез, просто его запускает не HTTP, а сообщения из шины.

### Шаг 2. Срез-команда с доменом

В уроке 7 `SubmitOrderHandler` брал уже существующий заказ-черновик по `OrderId`. Для публичного API удобнее другой вариант: покупатель присылает содержимое корзины целиком, а срез создаёт черновик, добавляет строки и сразу оформляет заказ — в одной транзакции. Модель та же, `Order` из урока 5: `Create` → `AddLine` → `Submit`.

Handler вызывается из эндпоинта Minimal API напрямую, без медиатора:

```csharp
namespace Shop.Modules.Orders.Features.SubmitOrder;

// 1. Модель запроса — то, что приходит по HTTP
public sealed record SubmitOrderRequest(Guid CustomerId, string Currency, IReadOnlyList<SubmitOrderRequest.Line> Lines)
{
    public sealed record Line(Guid ProductId, int Quantity);
}

// 2. Валидация ввода — форма запроса, не бизнес-правила
internal sealed class SubmitOrderValidator : AbstractValidator<SubmitOrderRequest>
{
    public SubmitOrderValidator()
    {
        RuleFor(x => x.Lines).NotEmpty();
        RuleForEach(x => x.Lines).ChildRules(l => l.RuleFor(x => x.Quantity).GreaterThan(0));
        RuleFor(x => x.Currency).Length(3);
    }
}

// 3. Эндпоинт — HTTP-обёртка: валидация, вызов handler'а, перевод результата в HTTP-ответ
internal static class SubmitOrderEndpoint
{
    public static async Task<IResult> Handle(
        SubmitOrderRequest req, IValidator<SubmitOrderRequest> validator,
        SubmitOrderHandler handler, CancellationToken ct)
    {
        var validation = await validator.ValidateAsync(req, ct);
        if (!validation.IsValid) return TypedResults.ValidationProblem(validation.ToDictionary());

        var result = await handler.HandleAsync(req, ct);
        return result.IsSuccess
            ? TypedResults.Accepted($"/orders/{result.Value}", new { id = result.Value })
            : TypedResults.Problem(result.Error, statusCode: 409);
    }
}

// 4. Handler — use case: загрузить/создать агрегат → вызвать методы → сохранить
internal sealed class SubmitOrderHandler(
    OrdersDbContext db, IPricingModule pricing, IIntegrationEventPublisher bus, TimeProvider clock)
{
    public async Task<Result<Guid>> HandleAsync(SubmitOrderRequest req, CancellationToken ct)
    {
        var prices = await pricing.GetPricesAsync(req.Lines.Select(l => l.ProductId).ToArray(), req.Currency, ct);
        var order = Order.Create(req.CustomerId, req.Currency);
        foreach (var line in req.Lines)
        {
            if (!prices.TryGetValue(line.ProductId, out var price))
                return Result<Guid>.Failure($"Unknown product {line.ProductId}");
            order.AddLine(new ProductId(line.ProductId), new Quantity(line.Quantity), new Money(price, req.Currency));
        }
        order.Submit(clock.GetUtcNow());          // бизнес-правила — в агрегате
        db.Orders.Add(order);

        // С outbox (урок 8) Send/Enqueue пишут сообщение в outbox_messages,
        // поэтому вызываем их ДО SaveChanges — тогда всё попадает в одну транзакцию.
        bus.Send(new ReserveStock(order.Id.Value,
            order.Lines.Select(l => new ReservationLine(l.ProductId.Value, l.Quantity.Value)).ToList()));
        // OrderSubmitted явно не публикуем: его сделает маппер урока 8
        // из OrderSubmittedDomainEvent, который поднял order.Submit().

        await db.SaveChangesAsync(ct);            // заказ + outbox — атомарно
        return Result<Guid>.Success(order.Id.Value);
    }
}
```

Регистрация среза — в точке входа модуля из урока 6:

```csharp
services.AddScoped<SubmitOrderHandler>();
services.AddScoped<IValidator<SubmitOrderRequest>, SubmitOrderValidator>();
// ...
group.MapPost("/", SubmitOrderEndpoint.Handle);
```

`Result<T>` — маленький собственный тип в Shared.Kernel (или пакет вроде `Ardalis.Result` / `ErrorOr`). Минимальная версия:

```csharp
public readonly record struct Result<T>(bool IsSuccess, T? Value, string? Error)
{
    public static Result<T> Success(T value) => new(true, value, null);
    public static Result<T> Failure(string error) => new(false, default, error);
}
```

> ⚠️ `IPricingModule` — пример ещё одного модуля (Catalog/Pricing), он появлялся в Event Storming. Если в твоей лаборатории его нет — бери цены из запроса (только для учебного проекта!) или добавь метод с ценой в `IInventoryModule`.

**Что заметить:**

- **Четыре роли — четыре маленьких класса в одном файле.** Модель запроса, валидатор, эндпоинт, handler. В слоистой раскладке это были бы четыре разные папки.
- **Валидация ввода и бизнес-правила — разные вещи** (это было и в Граблях урока 5). Валидатор проверяет форму: «строки не пустые, количество > 0, валюта из трёх букв» — это можно проверить, не зная ничего о заказах. «Нельзя оформить уже оформленный заказ» — правило агрегата, и проверяет его `Order.Submit`.
- **Handler тонкий.** В нём нет `if (order.Status != ...)`. Если появляется соблазн написать такую проверку в handler'е — её место в агрегате.
- **Ожидаемый отказ — это `Result`, а не исключение.** «Неизвестный товар» — нормальная ситуация, эндпоинт превращает её в `409`. А `DomainException` из агрегата — нарушение правила; её удобно ловить одним endpoint-фильтром и тоже превращать в `409`/`422`.
- **`Accepted` (202), а не `Created` (201).** Заказ сохранён, но резерв и оплата ещё впереди и пройдут асинхронно через outbox. Ответ честно говорит: «принято в работу».
- **Порядок `Send` → `SaveChanges`.** В уроке 7 с наивной шиной мы сначала сохраняли, потом доставляли. С outbox сообщение — это строка в таблице, и её нужно записать в той же транзакции, что и заказ. Если в твоём уроке 8 integration events создаются маппером из domain events в interceptor'е, явные `Send`/`Enqueue` здесь не нужны — главное, чтобы был один способ на весь модуль.

### Шаг 3. Срез-запрос без домена

```csharp
namespace Shop.Modules.Orders.Features.GetOrder;

public sealed record OrderView(Guid Id, string Status, decimal Total, string Currency, IReadOnlyList<OrderLineView> Lines);
public sealed record OrderLineView(Guid ProductId, int Quantity, decimal UnitPrice);

internal static class GetOrderEndpoint
{
    public static async Task<Results<Ok<OrderView>, NotFound>> Handle(Guid id, OrdersDbContext db, CancellationToken ct)
    {
        var view = await db.Orders.AsNoTracking()
            .Where(o => o.Id == new OrderId(id))
            .Select(o => new OrderView(o.Id.Value, o.Status.ToString(), o.Total.Amount, o.Total.Currency,
                o.Lines.Select(l => new OrderLineView(l.ProductId.Value, l.Quantity.Value, l.UnitPrice.Amount)).ToList()))
            .SingleOrDefaultAsync(ct);
        return view is null ? TypedResults.NotFound() : TypedResults.Ok(view);
    }
}
```

> ⚠️ Проекция через value converters (`o.Id.Value`, `l.Quantity.Value`, `o.Status.ToString()`) в `Select` транслируется в SQL не во всех версиях EF Core одинаково — проверь сгенерированный SQL (`ToQueryString()`). При проблемах читай через Dapper или отдельный read model (урок 10).

**Что заметить:**

- **Нет handler'а, сервиса и репозитория** — эндпоинт сам делает запрос. Для запроса в 5 строк отдельный класс ничего не добавляет. Если запрос вырастет (фильтры, пагинация, права), вынеси его в `GetOrderHandler` в той же папке.
- **`AsNoTracking()`**: мы только читаем, EF Core не нужно следить за изменениями — быстрее и меньше памяти.
- **`Select` в DTO, а не загрузка агрегата.** В базу уходит запрос только за нужными колонками. Агрегат с его правилами для чтения не нужен — это первый, бесплатный шаг к CQRS из урока 10.
- **`OrderView` — не контракт модуля.** Это модель HTTP-ответа этого эндпоинта. Другим модулям Orders отдаёт `OrderSummary` через `IOrdersModule` (урок 7). Это разные потребители, и у них разные модели.

### Шаг 4. Transaction script для фичи без правил

Пример из Inventory — «задать порог дозаказа»:

```csharp
namespace Shop.Modules.Inventory.Features.SetReorderThreshold;

public sealed record SetReorderThresholdRequest(int Threshold);

internal static class SetReorderThresholdEndpoint
{
    public static async Task<IResult> Handle(Guid productId, SetReorderThresholdRequest req,
        InventoryDbContext db, CancellationToken ct)
    {
        if (req.Threshold < 0) return TypedResults.ValidationProblem(
            new Dictionary<string, string[]> { ["threshold"] = ["Must be >= 0"] });

        var updated = await db.ReorderSettings
            .Where(s => s.ProductId == productId)
            .ExecuteUpdateAsync(s => s.SetProperty(x => x.Threshold, req.Threshold), ct);

        return updated == 0 ? TypedResults.NotFound() : TypedResults.NoContent();
    }
}
```

**Что заметить:**

- `ReorderSettings` — простая таблица настроек, не агрегат: никаких правил, кроме «не отрицательное», а это валидация ввода.
- `ExecuteUpdateAsync` пишет одно поле одним `UPDATE`, без загрузки сущности. Для такой фичи это правильный объём кода.
- Сравни с «поправить остаток» из раздела 5: там то же «записать число», но есть инвариант, поэтому — через `StockItem`.

## Грабли

> [!warning] Логика в handler'е вместо агрегата
> Срезы провоцируют «transaction script везде»: в каждом handler'е свои `if` про статус заказа. Через полгода одна из пяти копий правила устареет. Признак: в handler'е команды есть проверки состояния агрегата. Для фич с правилами handler тонкий: загрузить → вызвать метод агрегата → сохранить.

> [!warning] Срез вызывает срез
> `SubmitOrderHandler` вызывает `GetCustomerHandler` из соседней папки. Появилась скрытая связанность: поменял `GetCustomer` для его экрана — сломал оформление заказа. Общее — в домен или в небольшой общий сервис модуля, а не в чужой срез.

> [!warning] Медиатор ради медиатора
> `ISender.Send(new GetOrderQuery(id))` из эндпоинта, который единственный вызывает этот handler, — лишний уровень косвенности: в IDE «Go to definition» ведёт в никуда. Сквозные вещи (логирование, валидация, транзакция) решаются endpoint-фильтрами Minimal API. Медиатор оправдан, если нужен общий pipeline для сообщений из разных источников — но это уже шина из урока 7.

> [!warning] Clean Architecture на всё решение
> `Shop.Domain`, `Shop.Application`, `Shop.Infrastructure` поверх всех модулей — модулей больше нет, есть слои. Слои — только внутри модуля, если они там нужны.

> [!warning] «Это просто CRUD»
> Фича выглядит как «записать число в поле», а внутри прячется инвариант (пример с остатком на складе в разделе 5). Перед тем как писать transaction script, спроси: может ли эта запись нарушить какое-то правило?

> [!warning] Преждевременная общая папка
> После двух похожих срезов появляется `Features/Common/OrderHelpers.cs`, и туда начинает стекаться всё подряд. Подожди третьего повторения (rule of three) и выноси только то, что действительно одно и то же по смыслу, а не просто похоже по коду.

## 💡 Архитектор-угол

Организация кода внутри модуля — **локальное решение команды**, а не архитектурное ограничение всей системы. Архитектор жёстко фиксирует границы модулей и правила зависимостей (уроки 6–7), а внутри даёт свободу с ориентирами: «core-модули — домен + срезы, supporting — срезы и transaction script». Это снижает «архитектурную бюрократию», которой команды часто боятся, и позволяет каждому модулю иметь ровно столько архитектуры, сколько ему нужно.

Довод в AI-эпоху: вертикальный срез — идеальная единица задачи для агента. Одна папка, один эндпоинт, один тест; агенту не нужно держать в контексте весь проект, а ревьюеру проще проверить PR, который трогает одно место. Тест архитектуры «срезы не зовут друг друга» превращает это из пожелания в проверяемое правило.

## Самопроверка

> [!question]- Конфликтуют ли модульный монолит и vertical slices?
> Нет: модули режут систему по контекстам (где граница), срезы организуют код внутри модуля по use case (как удобно менять фичу).

> [!question]- Бизнес просит добавить комментарий покупателя к заказу. Сколько мест поменяется в слоистой раскладке и сколько в срезах?
> В слоистой — DTO, валидатор, маппинг, сервис, агрегат, возможно репозиторий: 5–6 файлов в разных папках. В срезах — папка `Features/SubmitOrder/` и, если это часть модели заказа, `Domain/Order.cs`.

> [!question]- Когда срез может обойтись без доменной модели?
> Для запросов (ничего не меняют) и для фич, которые меняют данные, но не могут нарушить ни одного бизнес-правила, — transaction script или прямая проекция.

> [!question]- «Поправить остаток на складе» — это CRUD? Почему?
> Нет. Новое значение может сделать `Available` отрицательным, если часть товара зарезервирована. Есть инвариант — значит, через метод агрегата `StockItem`.

> [!question]- Чем валидатор в срезе отличается от проверки в агрегате?
> Валидатор проверяет форму ввода, не зная состояния (пустые строки, количество > 0, длина валюты). Агрегат проверяет бизнес-правила, зависящие от состояния (нельзя оформить не-черновик).

> [!question]- Что такое lasagna architecture и как её избежать?
> Много слоёв и абстракций (repository, service, DTO на каждый слой) ради простых операций. Избегать: абстракции только там, где есть реальная причина — правила, несколько реализаций, тестируемость.

> [!question]- Почему Clean Architecture «на всё решение» ломает модульность?
> Код группируется по техническим слоям поперёк контекстов: один `Application`-проект знает все модули, границ из урока 6 больше нет.

> [!question]- Чем вертикальные срезы помогают при работе с AI-агентами?
> Контекст задачи компактен (одна папка), изменения локальны, проще ревью и тесты; меньше риск, что агент заденет чужие фичи.

## Задание

> [!info] Перед началом
> Продолжаем лабораторию Shop после урока 8: модули с контрактами, outbox и обработчиками из урока 7. Если папки в модуле пока разложены как попало — это и есть материал для задания 1.

- [ ] **1.** Переложи модуль Orders в структуру `Domain / Infrastructure / Features`; реализуй `SubmitOrder`, `CancelOrder`, `GetOrder`, `ListOrders` как срезы.

> [!info] Как делать задание 1
> **Зачем.** Увидеть на своём коде, что фича в одной папке читается и меняется быстрее, и научиться выбирать «сколько архитектуры» для каждой фичи.
>
> **Как это выглядит на реальных проектах.** В корне модуля три папки. В `Features/` по папке на use case, внутри — один файл с запросом, валидатором, эндпоинтом и handler'ом. Точка входа модуля (`AddOrdersModule`, `MapOrdersEndpoints`) регистрирует срезы, и по ней видно список всех фич модуля.
>
> **Как делать.**
> 1. Перенеси агрегат и его типы в `Domain/`, `DbContext`, конфигурации и outbox — в `Infrastructure/`, обработчики из урока 7 — в `Features/Fulfillment/`.
> 2. Для каждой из четырёх фич пройди по вопросам из раздела 5 (меняет ли данные? есть ли правило?) и запиши ответ комментарием в начале файла.
> 3. `SubmitOrder` — по шагу 2 Практики. `CancelOrder` — тонкий handler: загрузить → `order.Cancel(...)` → `Enqueue(new OrderCancelled(...))` → сохранить.
> 4. `GetOrder` — по шагу 3. `ListOrders` — проекция с фильтром по `customerId` и пагинацией.
> 5. Удали всё, что осталось от сервисов «на все фичи сразу».
>
> **Начало для `CancelOrder`:**
>
> ```csharp
> namespace Shop.Modules.Orders.Features.CancelOrder;
> // Меняет данные: да. Правило: да (подтверждённый заказ не отменяется) → через агрегат.
>
> public sealed record CancelOrderRequest(string Reason);
>
> internal sealed class CancelOrderHandler(OrdersDbContext db, IIntegrationEventPublisher bus, TimeProvider clock)
> {
>     public async Task<Result<Guid>> HandleAsync(Guid orderId, CancelOrderRequest req, CancellationToken ct)
>     {
>         // 1. загрузить заказ; нет — Failure("not found")
>         // 2. order.Cancel(req.Reason, clock.GetUtcNow())
>         // 3. bus.Enqueue(new OrderCancelled(...)) — до SaveChanges, outbox
>         // 4. сохранить
>     }
> }
> ```
>
> **Готово, когда:** в модуле нет классов `*Service` с методами нескольких фич; каждая фича — своя папка; в handler'ах команд нет проверок статуса заказа (они в агрегате); запросы используют `AsNoTracking` + `Select` и не грузят агрегат; все тесты из уроков 5–8 зелёные.
>
> **Время:** 1–1,5 ч.

- [ ] **2.** Inventory: `AdjustStock` (команда с агрегатом) и `SetReorderThreshold` (transaction script).

> [!info] Как делать задание 2
> **Зачем.** Почувствовать разницу между фичей с правилом и фичей без правил, которые внешне выглядят одинаково: «записать число».
>
> **Как это выглядит на реальных проектах.** Обе фичи — соседние папки в `Inventory/Features/`. Одна длиннее и идёт через домен, другая — пять строк с `ExecuteUpdateAsync`. Разная длина кода — это нормально и честно отражает разную сложность.
>
> **Как делать.**
> 1. Добавь в `StockItem` метод `Adjust(int newOnHand, string reason, DateTimeOffset now)`: если `newOnHand` меньше суммы активных резервов — `DomainException`; иначе поменять `OnHand` и поднять событие `StockAdjusted`.
> 2. Срез `AdjustStock`: загрузить `StockItem` → `Adjust` → сохранить. Отказ агрегата превратить в `409`.
> 3. Таблица `reorder_settings (product_id, threshold)` и срез `SetReorderThreshold` по шагу 4 Практики.
> 4. Добавь `ReserveStockHandler` из урока 7 в `Features/ReserveStock/`, если он ещё лежит в другом месте.
>
> **Готово, когда:** unit-тест доказывает, что `Adjust` ниже суммы резервов бросает исключение и не меняет `OnHand`; `SetReorderThreshold` не использует `StockItem`; в комментарии в начале каждого файла записано, почему выбран такой подход.
>
> **Время:** 45–60 мин.

- [ ] **3.** Integration-тест на `SubmitOrder` через `WebApplicationFactory` + Testcontainers PostgreSQL.

> [!info] Как делать задание 3
> **Зачем.** Unit-тесты урока 5 проверяют агрегат без базы. Но срез — это ещё HTTP, валидация, DI, маппинг EF Core и outbox. Один тест «через всю вертикаль» ловит ошибки, которые по отдельности не видны: забыли зарегистрировать handler, маппинг не сохраняет строки, сообщение не попало в outbox.
>
> **Как это выглядит на реальных проектах.** Отдельный проект `tests/Shop.IntegrationTests`. Общая фикстура поднимает настоящий PostgreSQL в Docker (Testcontainers) один раз на все тесты, приложение стартует в памяти через `WebApplicationFactory<Program>`, тест ходит в него обычным `HttpClient`. Такие тесты медленнее unit-тестов (секунды), поэтому их немного — по одному на ключевой сценарий.
>
> **Как делать.**
> 1. Пакеты: `Microsoft.AspNetCore.Mvc.Testing`, `Testcontainers.PostgreSql`. В `Program.cs` хоста добавь `public partial class Program;`, чтобы тест видел тип.
> 2. Фикстура: стартует контейнер, подменяет строку подключения `shopdb`, применяет миграции всех модулей.
> 3. Тест: `POST /orders` с корзиной → ожидаем `202` и `id`; затем `GET /orders/{id}` → статус `Submitted`, строки на месте; и проверка, что в `orders.outbox_messages` появились `ReserveStock` и `OrderSubmitted`.
> 4. Второй тест: пустая корзина → `400` с ошибкой валидации.
>
> **Начало фикстуры:**
>
> ```csharp
> public sealed class ShopFactory : WebApplicationFactory<Program>, IAsyncLifetime
> {
>     private readonly PostgreSqlContainer _pg = new PostgreSqlBuilder().WithImage("postgres:17").Build();
>
>     protected override void ConfigureWebHost(IWebHostBuilder builder) =>
>         builder.UseSetting("ConnectionStrings:shopdb", _pg.GetConnectionString());
>
>     public async Task InitializeAsync()
>     {
>         await _pg.StartAsync();
>         // применить миграции: для каждого DbContext модуля — Database.MigrateAsync()
>     }
>
>     public new async Task DisposeAsync() => await _pg.DisposeAsync();
> }
> ```
>
> ⚠️ Сигнатуры `IAsyncLifetime` отличаются в xUnit v2 и v3 (`Task` vs `ValueTask`) — сверь со своей версией.
>
> **Готово, когда:** оба теста зелёные на чистой машине с Docker; тест проверяет и HTTP-ответ, и состояние базы, и outbox; фоновый dispatcher в тестах либо отключён, либо тест учитывает, что сообщение может быть уже обработано.
>
> **Время:** 1–1,5 ч.

- [ ] **4.** Тест архитектуры: типы в `Features.X` не ссылаются на типы в `Features.Y`.

> [!info] Как делать задание 4
> **Зачем.** Правило «срезы не зовут друг друга» легко нарушить случайно: IDE сама предложит `using` на соседний срез. Тест делает нарушение красным билдом, а не замечанием на ревью — и для людей, и для AI-агентов.
>
> **Как это выглядит на реальных проектах.** Правило лежит рядом с правилами урока 6 в `Shop.ArchitectureTests`. Исключение одно: срезы могут использовать `Domain/` и `Infrastructure/` своего модуля. В ArchUnitNET для этого есть «slices» — группировка типов по части namespace.
>
> **Как делать.**
> 1. В `Shop.ArchitectureTests` добавь тест на модуль Orders (потом — на Inventory).
> 2. Сгруппируй типы по namespace `Shop.Modules.Orders.Features.(*)` и проверь, что срезы не зависят друг от друга.
> 3. Намеренно нарушь: в `CancelOrder` используй тип из `GetOrder` — тест должен покраснеть. Откати.
>
> **Начало** (⚠️ сверь API slices со своей версией ArchUnitNET):
>
> ```csharp
> [Fact]
> public void Orders_feature_slices_do_not_depend_on_each_other() =>
>     SliceRuleDefinition.Slices()
>         .Matching("Shop.Modules.Orders.Features.(*)")
>         .Should().NotDependOnEachOther()
>         .Check(Arch);
> ```
>
> **Готово, когда:** тест зелёный на текущем коде; красный при намеренном нарушении, и сообщение об ошибке говорит, какой срез на какой ссылается; тест запускается вместе с остальными тестами архитектуры в CI.
>
> **Время:** 30 мин.
