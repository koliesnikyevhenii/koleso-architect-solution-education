[[01 — Модели данных и выбор хранилища|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Модели согласованности, CAP и PACELC]]

# Урок 2 — Транзакции и isolation levels на практике

> [!summary] Коротко
> «Мы же в транзакции» не значит «конкурентные запросы не мешают друг другу». Isolation level определяет, **какие аномалии допускаются**, и по умолчанию и PostgreSQL, и SQL Server работают в **READ COMMITTED** — уровне, где lost update и write skew случаются в обычном коде «прочитал → проверил → записал». Инструменты архитектора: атомарный `UPDATE` с условием, пессимистичная блокировка (`FOR UPDATE`), оптимистичная конкуренция (`xmin`/`rowversion`), constraints в БД и `SERIALIZABLE` с retry. ⏱️ ~2 ч.

## Цель

Узнавать аномалии в коде ревью, знать различия PostgreSQL и SQL Server по умолчанию и выбирать способ защиты инварианта в EF Core.

## Термины

- **Dirty read** — чтение незакоммиченных данных другой транзакции.
- **Non-repeatable read / read skew** — повторное чтение (или чтение связанных строк) даёт разные или несогласованные значения.
- **Phantom** — повторный запрос с условием возвращает новые строки.
- **Lost update** — две транзакции читают значение, обе пишут производное; одна запись затирает другую.
- **Write skew** — две транзакции читают общее условие, пишут **разные** строки, и вместе нарушают инвариант.
- **MVCC** — каждая транзакция видит снимок; читатели не блокируют писателей (см. [[Computer-Science-Internals]], §5).
- **Snapshot Isolation (SI)** — транзакция видит снимок на момент старта; конфликт «запись в одну строку» обнаруживается.
- **SSI** — Serializable Snapshot Isolation в PostgreSQL: SI + отслеживание опасных зависимостей чтение→запись.
- **SQLSTATE 40001** — `serialization_failure`, нормальный сигнал «повтори транзакцию».

## Теория

### Аномалии × уровни (как реально ведут себя движки)

| Уровень | PostgreSQL | SQL Server (по умолчанию, locking) | SQL Server с RCSI / SNAPSHOT |
|---|---|---|---|
| READ UNCOMMITTED | = READ COMMITTED (dirty read невозможен) | dirty read возможен | — |
| **READ COMMITTED** (default) | снимок **на каждый statement**; lost update, read skew, write skew возможны | чтение под shared lock на время чтения; читатели ждут писателей; те же аномалии | RCSI: снимок на statement, читатели не ждут |
| REPEATABLE READ | **Snapshot Isolation**: нет phantoms; конкурентное обновление той же строки → `40001`; write skew **возможен** | блокирует прочитанные строки до конца; phantoms возможны; deadlocks чаще | SNAPSHOT (`ALLOW_SNAPSHOT_ISOLATION ON`): ≈ SI, конфликт обновления → ошибка 3960 |
| SERIALIZABLE | **SSI**: всё, включая write skew, → `40001` у одной из транзакций | key-range locks: корректно, но блокировки и deadlocks | — |

Ключевые различия для команды, переезжающей с SQL Server (см. [[PostgreSQL для .NET]]):

- В SQL Server «из коробки» (on-prem) читатель **ждёт** писателя под READ COMMITTED; в PostgreSQL — никогда не ждёт, читает последнюю закоммиченную версию. Код, который «случайно работал» благодаря блокировкам, на PostgreSQL может начать терять обновления.
- **Azure SQL Database** включает `READ_COMMITTED_SNAPSHOT` по умолчанию — поведение ближе к PostgreSQL. Один и тот же код ведёт себя по-разному на SQL Server в контейнере и в Azure SQL. ⚠️ проверь настройку конкретной БД: `SELECT is_read_committed_snapshot_on FROM sys.databases`.
- В PostgreSQL REPEATABLE READ **строже**, чем в стандарте SQL (нет phantoms), но write skew пропускает.

### Lost update — самая частая ошибка в EF Core

```mermaid
sequenceDiagram
    participant A as Запрос A
    participant DB as PostgreSQL (READ COMMITTED)
    participant B as Запрос B
    A->>DB: SELECT stock FROM products (=10)
    B->>DB: SELECT stock FROM products (=10)
    A->>DB: UPDATE stock = 9 (10-1), COMMIT
    B->>DB: UPDATE stock = 8 (10-2), COMMIT
    Note over DB: Должно быть 7. Продажа A потеряна.
```

Именно так выглядит «загрузил сущность → поменял свойство → `SaveChanges()`» без concurrency token.

### Write skew — то, что не ловит даже Snapshot Isolation

Инвариант DataLab: **сумма неоплаченных заказов клиента ≤ кредитного лимита**. Две транзакции одновременно читают сумму (900 из 1000), каждая проверяет «+80 ≤ 1000» и **вставляет новый заказ** (разные строки). Конфликта записи в одну строку нет — SI оба коммита пропускает, итог 1060. Защищают: SERIALIZABLE (SSI откатит одну), блокировка общей «родительской» строки (`SELECT ... FROM customers WHERE id = @id FOR UPDATE`), или материализация конфликта (счётчик `customers.open_amount`, который обновляют атомарно).

### Меню защит инварианта

| Способ | Как | Когда |
|---|---|---|
| Атомарный UPDATE с условием | `UPDATE products SET stock = stock - @q WHERE id=@id AND stock >= @q` → проверить affected rows | Счётчики, остатки, балансы. Лучший по умолчанию |
| Constraint в БД | `CHECK (stock >= 0)`, `UNIQUE`, exclusion constraint | Инвариант выражается декларативно |
| Optimistic concurrency | concurrency token (`xmin` в PG, `rowversion` в SQL Server) → `DbUpdateConcurrencyException` → retry/409 | Редкие конфликты, долгие пользовательские сценарии (форма редактирования) |
| Pessimistic lock | `SELECT ... FOR UPDATE` (PG), `UPDLOCK, ROWLOCK` (SQL Server) | Частые конфликты, короткие транзакции, write skew через «родителя» |
| SERIALIZABLE + retry | Уровень на транзакцию + повтор по `40001` | Сложные инварианты по нескольким строкам, когда остальное громоздко |
| Advisory lock | `pg_advisory_xact_lock(hash)` | Сериализация по бизнес-ключу без строки-родителя (см. [[Distributed Locks]]) |

## Практика

### Concurrency token на `xmin` (Npgsql)

```csharp
public sealed class Product
{
    // ...
    [Timestamp]                 // Npgsql 7+: uint + [Timestamp] маппится на системную колонку xmin
    public uint Version { get; set; }
}
```

```csharp
app.MapPost("/products/{id:guid}/price", async (Guid id, decimal price, DataLabDb db) =>
{
    var p = await db.Products.FindAsync(id);
    if (p is null) return Results.NotFound();
    p.Price = price;
    try { await db.SaveChangesAsync(); return Results.NoContent(); }
    catch (DbUpdateConcurrencyException) { return Results.Conflict("Изменено другим пользователем"); }
});
```

### Атомарный декремент остатка (EF Core 7+ `ExecuteUpdate`)

```csharp
var affected = await db.Products
    .Where(p => p.Id == productId && p.Stock >= qty)
    .ExecuteUpdateAsync(s => s.SetProperty(p => p.Stock, p => p.Stock - qty), ct);
if (affected == 0) throw new OutOfStockException(productId);
```

### SERIALIZABLE + retry по 40001

```csharp
builder.Services.AddDbContext<DataLabDb>(o => o.UseNpgsql(cs,
    npg => npg.EnableRetryOnFailure(maxRetryCount: 5)));

// Транзакцию с retry-стратегией нужно заворачивать в ExecuteAsync целиком
var strategy = db.Database.CreateExecutionStrategy();
await strategy.ExecuteAsync(async () =>
{
    db.ChangeTracker.Clear(); // повтор начинается с чистого контекста
    await using var tx = await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct);

    var open = await db.Orders
        .Where(o => o.CustomerId == customerId && o.Status == OrderStatus.Unpaid)
        .SumAsync(o => o.Total, ct);
    var limit = await db.Customers.Where(c => c.Id == customerId).Select(c => c.CreditLimit).SingleAsync(ct);
    if (open + total > limit) throw new CreditLimitExceeded();

    db.Orders.Add(newOrder);
    await db.SaveChangesAsync(ct);
    await tx.CommitAsync(ct);
});
```

> ⚠️ `NpgsqlRetryingExecutionStrategy` повторяет исключения, у которых `PostgresException.IsTransient == true`; что `40001` и `40P01` (deadlock) входят в этот список — написано по памяти, сверь с исходниками Npgsql. Если нет — передай коды через `errorCodesToAdd`.

### Тест на lost update

```csharp
// xUnit + Testcontainers.PostgreSql: два параллельных декремента через "загрузил-поменял-сохранил"
await Task.WhenAll(Enumerable.Range(0, 50).Select(_ => DecrementNaive(productId)));
var stock = await db.Products.Where(p => p.Id == productId).Select(p => p.Stock).SingleAsync();
Assert.Equal(initial - 50, stock); // без токена — упадёт
```

## Грабли

> [!warning] Retry-стратегия + ручная транзакция без `ExecuteAsync`
> С `EnableRetryOnFailure` EF Core бросит `InvalidOperationException` при `BeginTransaction` вне стратегии. А если обойти — повтор выполнит только последнюю команду, а не всю транзакцию.

> [!warning] SERIALIZABLE «на всякий случай» для всего приложения
> Больше `40001`, больше повторов, больше нагрузки. Включай точечно для транзакций с многострочными инвариантами, и только с retry.

> [!warning] Внешние вызовы внутри транзакции
> HTTP к платёжному шлюзу внутри транзакции = блокировки, держащиеся секунды, и повтор транзакции, повторяющий платёж. Внешние эффекты — через outbox после коммита ([[Transactional Outbox]]) и с [[Idempotency]].

> [!warning] Проверка в коде вместо constraint
> `if (!db.Users.Any(u => u.Email == email)) Add(...)` под READ COMMITTED пропустит дубликат при гонке. `UNIQUE`-индекс — единственная надёжная проверка уникальности (см. [[Race condition]]).

## 💡 Архитектор-угол

Для каждого бизнес-инварианта в design doc нужна строка: **инвариант → где проверяется (БД / агрегат / процесс) → механизм (constraint, атомарный update, token, lock, SERIALIZABLE) → что видит пользователь при конфликте (409, повтор, очередь)**. Инварианты внутри агрегата держит БД-транзакция; между агрегатами и сервисами — только eventual consistency с компенсацией ([[Saga Pattern]]). Если инвариант пересекает границу сервиса и должен быть строгим — это сигнал, что граница проведена неправильно.

## Самопроверка

> [!question]- Почему код «загрузил сущность → изменил → SaveChanges» теряет обновления на PostgreSQL?
> READ COMMITTED не мешает двум транзакциям прочитать одно значение и записать производные от него. Без concurrency token EF генерирует `UPDATE ... WHERE id = @id`, и последняя запись побеждает.

> [!question]- Чем REPEATABLE READ в PostgreSQL отличается от REPEATABLE READ в SQL Server?
> В PostgreSQL это Snapshot Isolation на MVCC: нет phantoms, читатели не блокируют, конфликт обновления одной строки даёт `40001`. В SQL Server — блокировки прочитанных строк до конца транзакции; phantoms возможны, deadlocks чаще.

> [!question]- Приведи пример write skew в DataLab и два способа его устранить.
> Кредитный лимит: две транзакции видят сумму 900 и обе вставляют заказ на 80. Устранить: SERIALIZABLE с retry; `FOR UPDATE` на строке клиента; атомарный счётчик `open_amount` с `CHECK`.

> [!question]- Что делать с SQLSTATE 40001?
> Повторить всю транзакцию с начала (с чистым контекстом), ограничив число попыток; это не ошибка, а штатный сигнал оптимистичного движка.

> [!question]- Когда optimistic, а когда pessimistic?
> Optimistic — редкие конфликты и долгие «думающие» сценарии (UI-форма). Pessimistic — частые конфликты на горячих строках в коротких транзакциях, где retry дороже ожидания.

## Задание

- [ ] Написать в DataLab эндпоинт «наивного» декремента остатка и интеграционный тест на 50 параллельных запросов (Testcontainers) — увидеть lost update.
- [ ] Исправить тремя способами (атомарный `ExecuteUpdate`, `xmin`-token + retry, `FOR UPDATE`) и сравнить время прогона.
- [ ] Реализовать проверку кредитного лимита: показать write skew на READ COMMITTED и REPEATABLE READ, устранить SERIALIZABLE + retry.
- [ ] В `docs/data-design.md` раздел **2. Invariants**: таблица инвариантов DataLab с механизмом защиты для каждого.
