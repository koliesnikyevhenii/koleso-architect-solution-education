[[08 — Read models, CQRS-проекции и материализованные представления|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Data lifecycle, PII, retention и GDPR]]

# Урок 9 — Multi-tenancy данных

> [!summary] Коротко
> Три модели размещения данных арендаторов: **silo** (БД на tenant), **bridge** (схема на tenant в общей БД), **pool** (общие таблицы с `tenant_id`). Они различаются изоляцией, стоимостью, сложностью миграций и «шумными соседями». Pool дешевле и проще в эксплуатации, но изоляция держится на коде — поэтому в PostgreSQL её подкрепляют **Row-Level Security**, а в EF Core — глобальным query filter (defense in depth). Реальные SaaS часто гибридны: pool для массы, silo для крупных/регулируемых клиентов. ⏱️ ~2 ч.

## Цель

Выбирать модель multi-tenancy по требованиям изоляции, стоимости и масштабу; реализовать pool с RLS + EF Core filter; знать, где tenant-контекст должен проходить «насквозь» (кэш, поиск, события, векторы, логи).

## Термины

- **Tenant** — клиент-организация SaaS со своими пользователями и данными.
- **Silo / Bridge / Pool** — БД / схема / строки на tenant (терминология AWS SaaS Lens).
- **Tenant context** — идентификатор tenant текущего запроса, полученный из аутентификации.
- **Noisy neighbor** — tenant, чья нагрузка ухудшает работу остальных.
- **RLS (Row-Level Security)** — политика PostgreSQL, автоматически добавляющая условие к запросам роли.
- **`BYPASSRLS` / table owner** — роли, на которые RLS по умолчанию не действует.
- **Tenant catalog** — реестр: tenant → модель, строка подключения/шард, тариф, регион.
- **Tiering** — разные модели размещения для разных тарифов.

## Теория

### Сравнение моделей

| | Silo (DB per tenant) | Bridge (schema per tenant) | Pool (shared + `tenant_id`) |
|---|---|---|---|
| Изоляция | Сильная (отдельная БД, можно отдельный сервер/регион/ключ шифрования) | Средняя (права на схему) | Логическая — код + RLS |
| Стоимость на tenant | Высокая | Средняя | Низкая |
| Миграции | N баз × миграция; нужен оркестратор и откат по частям | N схем; каталог PG пухнет при тысячах схем | Одна |
| Noisy neighbor | Изолирован | Общие ресурсы сервера | Общие ресурсы; нужны лимиты на уровне приложения |
| Кросс-tenant аналитика | Сложно (федерация, ETL) | Средне | Просто |
| Backup / restore одного tenant | Просто | Средне (`pg_dump -n`) | Сложно (выборочно) |
| Удаление tenant (offboarding) | `DROP DATABASE` | `DROP SCHEMA` | `DELETE` по всем таблицам + производные копии |
| Масштаб | Десятки–сотни | Сотни–тысячи | До миллионов |
| Шардинг | Естественный | Citus schema-based sharding (урок 5) | По `tenant_id` (Citus) |

```mermaid
flowchart TD
    R[Запрос с JWT] --> TR[Tenant resolver:<br/>claim tenant_id]
    TR --> CAT[(Tenant catalog)]
    CAT -->|tier = enterprise| S[(Silo DB<br/>tenant-42)]
    CAT -->|tier = standard| P[(Pool DB<br/>RLS по tenant_id)]
    P --> POL[RLS policy:<br/>tenant_id = app.tenant_id]
```

### Где tenant должен проходить насквозь

Изоляцию ломает не основная таблица, а **производные копии**:
- кэш-ключи (`t:{tenantId}:product:{id}`) — см. [[Caching Patterns — архитектура и согласованность]];
- поисковые индексы (фильтр или индекс на tenant);
- события и топики (tenant_id в каждом событии; ключ партиции);
- read models и OLAP (урок 8, 11);
- **векторный индекс RAG** — без tenant-фильтра ассистент «процитирует» чужой документ (урок 12);
- blob storage (`/tenants/{id}/...`), логи и трейсы (tenant как атрибут, но без PII);
- фоновые задачи — у job нет HTTP-контекста, tenant передаётся явно.

### RLS в PostgreSQL — как это работает

```sql
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders FORCE ROW LEVEL SECURITY;        -- применять и к владельцу таблицы

CREATE POLICY tenant_isolation ON orders
    USING (tenant_id = current_setting('app.tenant_id')::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid);
```

- `USING` фильтрует видимые строки, `WITH CHECK` запрещает вставить/обновить строку чужого tenant.
- Приложение подключается ролью **без** `BYPASSRLS` и **не владельцем** таблиц (или `FORCE`); миграции — отдельной ролью-владельцем.
- `current_setting('app.tenant_id')` без значения → ошибка (безопасный отказ); `current_setting('app.tenant_id', true)` → `NULL` → ноль строк.
- Политика — это предикат в плане: индекс должен начинаться с `tenant_id` (урок 6). Функции в политике должны быть `STABLE`/`LEAKPROOF`, иначе планировщик может не использовать индекс.

### Установка контекста и пулы соединений

Параметр сессии живёт на **физическом соединении**, а соединения переиспользуются пулом. Варианты:
- `set_config('app.tenant_id', @t, true)` (= `SET LOCAL`) **внутри транзакции** — безопасно и с PgBouncer в transaction mode;
- установка при открытии соединения (`is_local = false`) — работает со встроенным пулом Npgsql, который сбрасывает состояние при возврате соединения; **не** работает с PgBouncer в transaction mode. ⚠️ проверь поведение сброса (`No Reset On Close`) для своей версии Npgsql.

## Практика

### Tenant context

```csharp
public interface ITenantContext { Guid TenantId { get; } }

public sealed class HttpTenantContext(IHttpContextAccessor http) : ITenantContext
{
    public Guid TenantId => Guid.Parse(
        http.HttpContext?.User.FindFirstValue("tenant_id")
        ?? throw new UnauthorizedAccessException("No tenant")); // только из токена, не из заголовка
}
```

### EF Core: глобальный фильтр (EF Core 10 — именованный)

```csharp
public sealed class DataLabDb(DbContextOptions<DataLabDb> o, ITenantContext tenant) : DbContext(o)
{
    protected override void OnModelCreating(ModelBuilder b)
    {
        b.Entity<Order>().HasQueryFilter("Tenant", x => x.TenantId == tenant.TenantId);
        b.Entity<Customer>().HasQueryFilter("Tenant", x => x.TenantId == tenant.TenantId);
        b.Entity<Order>().HasQueryFilter("SoftDelete", x => !x.IsDeleted);
    }
}
// Отключить только один фильтр (EF Core 10): db.Orders.IgnoreQueryFilters(["SoftDelete"])
```

### RLS-контекст через interceptor (transaction-local)

```csharp
public sealed class TenantRlsInterceptor(ITenantContext tenant) : DbTransactionInterceptor
{
    public override async ValueTask<DbTransaction> TransactionStartedAsync(
        DbConnection conn, TransactionEndEventData data, DbTransaction tx, CancellationToken ct = default)
    {
        await using var cmd = conn.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = "SELECT set_config('app.tenant_id', @t, true)";
        cmd.Parameters.Add(new NpgsqlParameter("t", tenant.TenantId.ToString()));
        await cmd.ExecuteNonQueryAsync(ct);
        return tx;
    }
}
```

> ⚠️ Запросы EF вне явной транзакции (обычный `ToListAsync`) транзакцию не открывают — interceptor не сработает и RLS вернёт ошибку/0 строк. Варианты: открывать транзакцию на запрос (middleware / `IDbContextFactory` + `BeginTransaction`), либо `ConnectionOpened`-interceptor с `is_local = false` при встроенном пуле Npgsql. Выбери один и покрой тестом.

### Тест изоляции — обязательный

```csharp
[Fact]
public async Task Tenant_A_cannot_see_or_write_tenant_B_rows()
{
    await using var dbA = Factory.For(tenantA);
    var leaked = await dbA.Orders.IgnoreQueryFilters().Where(o => o.TenantId == tenantB).CountAsync();
    Assert.Equal(0, leaked);  // EF фильтр снят — RLS всё равно не пускает

    dbA.Orders.Add(new Order { TenantId = tenantB, /*...*/ });
    await Assert.ThrowsAsync<DbUpdateException>(() => dbA.SaveChangesAsync()); // WITH CHECK
}
```

### Silo: резолв строки подключения

```csharp
builder.Services.AddDbContext<DataLabDb>((sp, o) =>
{
    var t = sp.GetRequiredService<ITenantContext>();
    var catalog = sp.GetRequiredService<ITenantCatalog>();
    o.UseNpgsql(catalog.GetConnectionString(t.TenantId));   // кэшировать NpgsqlDataSource на tenant
});
```

Миграции в silo — отдельный инструмент (job), который идёт по каталогу, применяет `migrationBundle` к каждой БД, умеет продолжить с места сбоя и отчитывается по версиям.

## Грабли

> [!warning] tenant_id из заголовка или query string
> Любой пользователь подставит чужой id. Tenant берётся из подписанного токена (и сверяется с членством пользователя).

> [!warning] Приложение ходит ролью-владельцем
> RLS молча не применяется к владельцу таблицы и к ролям с `BYPASSRLS` (и суперпользователю). `FORCE ROW LEVEL SECURITY` + отдельная роль приложения.

> [!warning] `IgnoreQueryFilters()` в админке и фоновых задачах
> Один забытый вызов = утечка между tenants. RLS как второй слой ловит это; кросс-tenant операции — только отдельной ролью и отдельным кодом.

> [!warning] Schema-per-tenant в EF Core
> Модель кэшируется по типу контекста — нужен `IModelCacheKeyFactory` с учётом схемы; миграции на N схем; тысячи схем замедляют каталог и `pg_dump`.

> [!warning] Unique без tenant
> `UNIQUE (sku)` в pool-модели запрещает двум tenants одинаковый SKU. Уникальности — `(tenant_id, sku)`.

## 💡 Архитектор-угол

Модель multi-tenancy — **коммерческое** решение не меньше, чем техническое: enterprise-клиенты (банки, госсектор, Израиль с требованиями к резидентности данных) платят за silo и отдельный ключ шифрования; массовый сегмент живёт в pool. Проектируй **tenant catalog и tenant context с первого дня**, даже если сейчас один клиент: добавить `tenant_id` в каждую таблицу, ключ и событие задним числом — дороже всего остального в этом уроке. Изоляцию доказывай тестом и пентестом, а не код-ревью.

## Самопроверка

> [!question]- Сравни silo, bridge и pool по изоляции, стоимости и миграциям.
> Silo — сильная изоляция, дорого, N миграций; bridge — средняя изоляция, средняя цена, N схем; pool — логическая изоляция, дёшево, одна миграция.

> [!question]- Почему RLS не сработает, если приложение подключено владельцем таблицы?
> Владелец и роли с `BYPASSRLS`/суперпользователь по умолчанию не подчиняются политикам; нужен `FORCE ROW LEVEL SECURITY` и отдельная роль приложения.

> [!question]- В чём проблема `SET app.tenant_id` с пулом соединений?
> Параметр сессии остаётся на физическом соединении и может «перетечь» к следующему запросу другого tenant (особенно с PgBouncer). Безопасно — `SET LOCAL` внутри транзакции.

> [!question]- Назови производные копии, где tenant-изоляцию часто забывают.
> Кэш-ключи, поисковые индексы, векторный индекс RAG, read models, OLAP, blob-пути, фоновые задачи, логи.

> [!question]- Зачем и EF query filter, и RLS одновременно?
> Defense in depth: фильтр даёт удобство и правильные планы, RLS — гарантию на уровне БД, если фильтр отключён или запрос написан сырым SQL.

## Задание

- [ ] Включить RLS на всех tenant-таблицах DataLab, создать роли `datalab_app` (без BYPASSRLS) и `datalab_migrator`.
- [ ] Реализовать `ITenantContext` из JWT-claim, именованный фильтр `Tenant` и установку `app.tenant_id`.
- [ ] Написать набор тестов изоляции (чтение, запись, `IgnoreQueryFilters`, сырой SQL, фоновые задачи).
- [ ] Добавить tenant catalog и один «enterprise» tenant в отдельной БД (silo); миграция обоих через `efbundle`.
- [ ] В `docs/data-design.md` раздел **9. Multi-tenancy**: модель по тарифам, носители tenant-контекста, тесты изоляции.
