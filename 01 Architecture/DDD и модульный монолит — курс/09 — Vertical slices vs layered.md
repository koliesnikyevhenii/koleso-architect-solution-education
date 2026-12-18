[[08 — Domain events и outbox|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — CQRS]]

# Урок 9 — Vertical slices vs layered

> [!summary] Коротко
> Модуль отвечает на вопрос «**где граница** между частями системы», а организация кода внутри модуля — «**как удобно менять** одну фичу». Layered / Clean Architecture группирует по техническим слоям (`Controllers`, `Application`, `Domain`, `Infrastructure`), Vertical Slice Architecture (Jimmy Bogard) — по use case (`Features/SubmitOrder/*`). Это не взаимоисключающие подходы: в Shop **модули режутся по контекстам, внутри модуля — по slices, а общий доменный модель (агрегаты) живёт рядом и используется теми slices, где есть инварианты**. CRUD-фичам доменная модель не нужна — slice может работать прямо с `DbContext`.

## Цель

Понимать компромиссы layered vs vertical slices, уметь организовать модуль Shop по фичам без потери доменной модели, и выбирать «сколько архитектуры» на конкретную фичу.

## Термины

- **Layered architecture** — слои с направленными зависимостями (UI → Application → Domain ← Infrastructure).
- **Clean / Onion / Hexagonal** — варианты, где домен в центре, инфраструктура — адаптеры портов.
- **Vertical slice** — всё для одного use case в одном месте: endpoint, request, handler, валидация, маппинг, тесты.
- **Feature folder** — папка на фичу.
- **Coupling / Cohesion** — связанность между частями / сцепленность внутри части. Slices: высокая cohesion в фиче, низкая coupling между фичами.
- **Transaction script** — процедура, выполняющая use case напрямую с данными, без доменной модели.

## Теория

### Сравнение

| Критерий | Layered / Clean | Vertical slices |
|---|---|---|
| Единица изменения | Фича размазана по 4–6 проектам/папкам | Фича в одной папке |
| Абстракции | Repository, Service, DTO на каждый слой — по умолчанию | Только где нужны |
| Сложные инварианты | Хорошо (Domain слой) | Нужен общий домен модуля, иначе дублирование |
| CRUD | Много церемоний | Минимум кода |
| Онбординг | Понятная структура «где что» | Понятно «где фича» |
| Риск | «Lasagna»: 7 слоёв ради `SELECT` | Дублирование логики между slices |
| Для AI-агентов | Агенту нужно трогать много мест | Контекст фичи компактный — агенту проще |

### Гибрид для модуля Shop

```mermaid
flowchart TB
    subgraph Orders[Shop.Modules.Orders]
      subgraph F[Features]
        S1[SubmitOrder/<br/>Endpoint, Command, Handler, Validator]
        S2[CancelOrder/]
        S3[GetOrder/<br/>Query → прямой SQL/EF projection]
        S4[ListOrders/]
      end
      D[Domain/<br/>Order, OrderLine, Money, events]
      INF[Infrastructure/<br/>OrdersDbContext, Outbox, Configurations]
      S1 & S2 --> D
      S1 & S2 & S3 & S4 --> INF
      S3 -. "без домена" .-> INF
    end
```

Правила:
1. **Команды с инвариантами** → handler загружает агрегат, вызывает метод, сохраняет. Логика в агрегате, не в handler'е.
2. **Запросы** → handler читает напрямую (`AsNoTracking` + `Select` в DTO, или Dapper). Агрегаты для чтения не грузим (урок 10).
3. **Простые CRUD-фичи** (справочник складов) → transaction script прямо в handler'е. Это честно.
4. Общий код между slices выносится, когда он **реально** общий в третий раз (rule of three), а не «на будущее» ([[YAGNI]]).

### Когда layered (Clean) оправдан

- Модуль — core с богатой моделью и множеством внешних адаптеров (несколько платёжных провайдеров, ERP).
- Команда большая и привыкла; важна однородность.
- Требование «домен без зависимостей» проверяется тестами (урок 6) — это есть и в гибриде.

Важное различие: Clean Architecture **на уровне модуля**, а не всего решения. Проект `Shop.Application` на всё приложение — это layered-монолит, а не модульный.

## Практика

Структура фичи:

```text
Shop.Modules.Orders/
├─ Domain/                    Order.cs, OrderLine.cs, OrderStatus.cs, Events/
├─ Infrastructure/            OrdersDbContext.cs, Configurations/, Outbox/
└─ Features/
   ├─ SubmitOrder/
   │  ├─ SubmitOrder.cs       // request + endpoint + handler + validator в одном файле — нормально
   │  └─ SubmitOrderTests.cs  // (или в тестовом проекте, с тем же именем папки)
   ├─ CancelOrder/CancelOrder.cs
   └─ GetOrder/GetOrder.cs
```

Slice-команда с доменом (Minimal API, без медиатора — handler вызывается напрямую):

```csharp
namespace Shop.Modules.Orders.Features.SubmitOrder;

public sealed record SubmitOrderRequest(Guid CustomerId, string Currency, IReadOnlyList<Line> Lines)
{
    public sealed record Line(Guid ProductId, int Quantity);
}

internal sealed class SubmitOrderValidator : AbstractValidator<SubmitOrderRequest>
{
    public SubmitOrderValidator()
    {
        RuleFor(x => x.Lines).NotEmpty();
        RuleForEach(x => x.Lines).ChildRules(l => l.RuleFor(x => x.Quantity).GreaterThan(0));
        RuleFor(x => x.Currency).Length(3);
    }
}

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

internal sealed class SubmitOrderHandler(OrdersDbContext db, IPricingModule pricing, TimeProvider clock)
{
    public async Task<Result<Guid>> HandleAsync(SubmitOrderRequest req, CancellationToken ct)
    {
        var prices = await pricing.GetPricesAsync(req.Lines.Select(l => l.ProductId).ToArray(), req.Currency, ct);
        var order = Order.Create(req.CustomerId, req.Currency);
        foreach (var line in req.Lines)
        {
            if (!prices.TryGetValue(line.ProductId, out var price))
                return Result.Failure<Guid>($"Unknown product {line.ProductId}");
            order.AddLine(new ProductId(line.ProductId), new Quantity(line.Quantity), new Money(price, req.Currency));
        }
        order.Submit(clock.GetUtcNow());          // инвариант в агрегате
        db.Orders.Add(order);
        await db.SaveChangesAsync(ct);            // + outbox через interceptor (урок 8)
        return order.Id.Value;
    }
}
```

> ⚠️ `IPricingModule` — пример ещё одного модуля (Catalog/Pricing), появился в Event Storming; если его нет в твоей лаборатории — подставь цены из запроса или `IInventoryModule`. `Result<T>` — простой собственный тип из Shared.Kernel (или пакет вроде `Ardalis.Result`/`ErrorOr`).

Slice-запрос без домена:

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

> ⚠️ Проекция через value converters (`o.Id.Value`, `l.Quantity.Value`) в `Select` транслируется не во всех версиях EF Core одинаково — проверь сгенерированный SQL (`ToQueryString()`); при проблемах читай через Dapper или отдельный read model (урок 10).

## Грабли

> [!warning] Логика в handler'е вместо агрегата
> Slices провоцируют «transaction script везде». Для фич с инвариантами handler должен быть тонким: загрузить → вызвать метод агрегата → сохранить.

> [!warning] Slice вызывает slice
> `SubmitOrderHandler` дергает `GetCustomerHandler` — появляется скрытая связанность. Общее — в домен или в shared-сервис модуля.

> [!warning] Медиатор ради медиатора
> `ISender.Send(new GetOrderQuery(id))` из endpoint'а, который единственный вызывает этот handler, — лишний уровень косвенности. Pipeline behaviors (логирование, валидация) решаются endpoint-фильтрами Minimal API.

> [!warning] Clean Architecture на всё решение
> `Shop.Domain`, `Shop.Application`, `Shop.Infrastructure` поверх всех модулей — модулей больше нет, есть слои. Слои — только внутри модуля, если нужны.

## 💡 Архитектор-угол

Организация кода внутри модуля — **локальное решение команды**, а не архитектурное ограничение системы. Архитектор фиксирует жёстко границы модулей и правила зависимостей, а внутри даёт свободу с ориентирами: «core-модули — домен + slices, supporting — slices/transaction script». Это снижает «архитектурную бюрократию», которой команды часто боятся. Дополнительный довод в AI-эпоху: vertical slice — идеальная единица задачи для агента (одна папка, один тест, один endpoint), и такие PR проще ревьюить.

## Самопроверка

> [!question]- Конфликтуют ли модульный монолит и vertical slices?
> Нет: модули режут систему по контекстам, slices — организуют код внутри модуля по use case.

> [!question]- Когда slice может обойтись без доменной модели?
> Для запросов и простых CRUD-операций без инвариантов — transaction script / прямая проекция.

> [!question]- Что такое «lasagna architecture» и как её избежать?
> Множество слоёв и абстракций (repository, service, DTO на слой) ради простых операций. Избегать: абстракции только где есть реальная причина (инварианты, несколько реализаций, тестируемость).

> [!question]- Почему Clean Architecture «на всё решение» ломает модульность?
> Код группируется по техническим слоям поперёк контекстов; один `Application`-проект знает все модули, границ нет.

> [!question]- Чем vertical slices помогают при работе с AI-агентами?
> Контекст задачи компактен (одна папка), изменения локальны, проще ревью и тесты; меньше риска, что агент затронет чужие фичи.

## Задание

- [ ] Переложи модуль Orders в структуру `Domain / Infrastructure / Features`; реализуй `SubmitOrder`, `CancelOrder`, `GetOrder`, `ListOrders` как slices.
- [ ] Inventory: `ReserveStock` (handler команды с агрегатом) и `AdjustStock` (простая операция — transaction script).
- [ ] Integration-тест на `SubmitOrder` через `WebApplicationFactory` + Testcontainers PostgreSQL.
- [ ] Тест архитектуры: типы в `Features.X` не ссылаются на типы в `Features.Y`.
