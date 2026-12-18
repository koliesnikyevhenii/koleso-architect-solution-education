[[04 — Replication|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Индексы и планы запросов PostgreSQL]]

# Урок 5 — Partitioning и sharding

> [!summary] Коротко
> **Partitioning** режет таблицу на части внутри одной БД (управление объёмом, retention, partition pruning). **Sharding** раскладывает части по разным серверам (масштабирование записи и объёма за пределы одной машины). Решающее решение — **shard key**: он определяет, какие запросы остаются локальными, где будет hot shard и насколько больно перебалансировать. Для multi-tenant SaaS почти всегда правильный ключ — `tenant_id`. В PostgreSQL путь — сначала декларативное партиционирование, потом **Citus** (или managed-аналог), а не самописный роутинг. ⏱️ ~2 ч.

## Цель

Понимать, когда партиционирование, когда шардинг, а когда ни то ни другое; выбирать shard key по паттернам доступа; знать, как Citus распределяет таблицы и что ломается в EF Core.

## Термины

- **Partition / shard** — часть данных по ключу; в одной БД / на отдельном узле.
- **Range partitioning** — по диапазонам (даты, id). Хорошо для времени и retention, плохо для «свежих» hot ranges.
- **Hash partitioning** — по хешу ключа. Равномерно, но range-запросы идут во все части.
- **List partitioning** — по перечню значений (регион, тип).
- **Partition pruning** — планировщик отбрасывает партиции, не подходящие под `WHERE`.
- **Shard key / distribution column** — колонка, определяющая шард.
- **Co-location** — связанные строки разных таблиц (заказ и его позиции) лежат на одном шарде → локальные JOIN и транзакции.
- **Reference table** — маленькая таблица, реплицированная на все узлы (справочники).
- **Hot key / hot shard** — ключ/шард с непропорциональной нагрузкой.
- **Rebalancing** — перенос шардов между узлами при добавлении/удалении узлов.
- **Scatter-gather** — запрос рассылается на все шарды, результаты сливаются.

## Теория

### Порядок решений

```mermaid
flowchart TD
    A[Таблица растёт] --> B{Проблема в объёме<br/>и обслуживании?<br/>VACUUM, retention, индексы}
    B -->|да| P[Декларативное партиционирование<br/>по времени]
    B -->|нет| C{Одна машина не тянет<br/>запись / CPU / RAM?}
    C -->|нет| V[Индексы, запросы, вертикальный рост,<br/>реплики для чтения — уроки 4, 6]
    C -->|да| D{Есть ключ, по которому<br/>идут почти все запросы?}
    D -->|да, tenant_id| S[Sharding: Citus /<br/>managed distributed PG]
    D -->|нет| R[Пересмотреть модель:<br/>CQRS, разделение контекстов]
```

Шардинг — последнее средство: он делает дороже всё, что пересекает шарды (JOIN, транзакции, уникальность, агрегаты, миграции). Современный managed PostgreSQL на большой машине тянет десятки тысяч транзакций в секунду и терабайты — сначала посчитай ([[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки|back-of-envelope]]).

### Hash vs range

| | Range | Hash |
|---|---|---|
| Распределение | неравномерное: «сегодня» горячее | равномерное по ключам |
| Range-запросы | дешёвые (pruning) | во все части |
| Retention | `DROP`/`DETACH PARTITION` старого месяца — мгновенно | неприменимо |
| Типичное применение | события, логи, заказы по `created_at` **внутри** узла | распределение tenants/users по узлам |

Часто комбинируют: шардинг по hash(`tenant_id`) между узлами + range по `created_at` внутри.

### Hot keys

Один крупный tenant (или «celebrity»-объект) генерирует 40% нагрузки — его шард перегружен, сколько узлов ни добавляй. Способы:
- **Изоляция**: крупный tenant — на отдельный узел или в отдельный silo (урок 9). В Citus: `isolate_tenant_to_new_shard`.
- **Salting**: ключ `tenant_id + bucket(0..N)` для write-heavy потоков (телеметрия); чтения собирают N частей.
- **Кэш / read model** для горячих чтений (урок 8).

### Rebalancing

- **Hash mod N** — при изменении N переезжают почти все ключи. Не делать.
- **Фиксированное число логических шардов** (например, 32 или 128) >> узлов; переносятся шарды целиком. Так работает Citus (`citus.shard_count`, по умолчанию 32).
- **Consistent hashing** — при добавлении узла переезжает ~1/N ключей (Cassandra, DynamoDB внутри, кэши).
- **Dynamic splitting** — шард делится при росте (HBase, MongoDB chunks).

### Citus — распределённый PostgreSQL

- **Coordinator** принимает запросы, **workers** хранят шарды. `create_distributed_table('orders', 'tenant_id')` — таблица шардится по `tenant_id`; таблицы с тем же ключом **co-located** → JOIN и транзакции внутри tenant выполняются на одном узле.
- `create_reference_table('currencies')` — справочник на всех узлах.
- **Schema-based sharding** (Citus 12+): каждая схема = tenant, распределяется целиком — удобно для silo-подобной модели без изменения таблиц.
- Rebalance онлайн: `citus_add_node(...)` + `citus_rebalance_start()`.
- Managed: Azure Cosmos DB for PostgreSQL и elastic clusters в Azure Database for PostgreSQL построены на Citus; у AWS — Aurora PostgreSQL Limitless Database (свой механизм, не Citus). ⚠️ Доступность и регионы — сверь с документацией провайдера.
- Версии (проверено 2026-12-18): Citus 14.x поддерживает PostgreSQL 16–18, 13.x — PostgreSQL 14–17.

### Что ломается при шардинге

- PK и UNIQUE должны **включать** distribution column: `PRIMARY KEY (tenant_id, id)`.
- FK между distributed-таблицами — только по co-located ключу; на reference table — можно.
- Запрос без `tenant_id` в `WHERE` = scatter-gather по всем шардам.
- Глобальная уникальность (email по всем tenants) — отдельная таблица-индекс или reference/lookup.
- Последовательности — используй UUID (лучше time-ordered, UUIDv7: встроенный `uuidv7()` есть в PostgreSQL 18; в .NET 9+ — `Guid.CreateVersion7()`).

## Практика

### Партиционирование по времени внутри узла

```sql
CREATE TABLE order_events (
    tenant_id uuid NOT NULL,
    id uuid NOT NULL,
    order_id uuid NOT NULL,
    created_at timestamptz NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (tenant_id, id, created_at)   -- ключ партиционирования обязан входить в PK
) PARTITION BY RANGE (created_at);

CREATE TABLE order_events_2026_12 PARTITION OF order_events
    FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');

-- retention: отцепить и удалить месяц — без DELETE и bloat
ALTER TABLE order_events DETACH PARTITION order_events_2025_12 CONCURRENTLY;
DROP TABLE order_events_2025_12;
```

Создание партиций наперёд — `pg_partman` или фоновая задача в .NET (Hangfire/TickerQ). EF Core миграции партиции не создают — это raw SQL в миграции.

### Citus в DataLab (профиль `citus`)

```yaml
  citus-coord:
    image: citusdata/citus:13.0      # PG 17; ⚠️ проверь актуальный тег на Docker Hub
    profiles: ["citus"]
    environment: { POSTGRES_PASSWORD: secret }
    ports: ["5440:5432"]
  citus-w1:
    image: citusdata/citus:13.0
    profiles: ["citus"]
    environment: { POSTGRES_PASSWORD: secret }
  citus-w2:
    image: citusdata/citus:13.0
    profiles: ["citus"]
    environment: { POSTGRES_PASSWORD: secret }
```

```sql
SELECT citus_set_coordinator_host('citus-coord', 5432);
SELECT citus_add_node('citus-w1', 5432);
SELECT citus_add_node('citus-w2', 5432);

SELECT create_reference_table('tenants');
SELECT create_distributed_table('customers',  'tenant_id');
SELECT create_distributed_table('orders',     'tenant_id', colocate_with => 'customers');
SELECT create_distributed_table('order_lines','tenant_id', colocate_with => 'orders');

EXPLAIN SELECT * FROM orders WHERE tenant_id = '...' AND id = '...';  -- Task Count: 1 (router)
EXPLAIN SELECT count(*) FROM orders;                                   -- Task Count: 32 (scatter)
```

> ⚠️ Внутри docker-сети workers должны доверять coordinator'у (пароль/`.pgpass` или `trust` в `pg_hba`) — в образе Citus это обычно уже настроено для лабораторных сценариев; если `citus_add_node` падает на аутентификации — добавь `POSTGRES_HOST_AUTH_METHOD=trust` только для лабы.

### EF Core: составной ключ с tenant

```csharp
b.Entity<Order>(e =>
{
    e.HasKey(o => new { o.TenantId, o.Id });
    e.Property(o => o.Id).HasValueGenerator<GuidV7Generator>();
    e.HasMany(o => o.Lines).WithOne()
        .HasForeignKey(l => new { l.TenantId, l.OrderId });
});

public sealed class GuidV7Generator : ValueGenerator<Guid>
{
    public override bool GeneratesTemporaryValues => false;
    public override Guid Next(EntityEntry entry) => Guid.CreateVersion7();
}
```

Правило для кода: **каждый** запрос к distributed-таблице содержит `TenantId` — проще всего через глобальный query filter (урок 9).

## Грабли

> [!warning] Shard key выбран по «равномерности», а не по запросам
> Шардинг по `order_id` равномерен, но «заказы клиента» и JOIN с позициями становятся scatter-gather и распределёнными транзакциями.

> [!warning] Партиционирование «для скорости»
> Без pruning (нет ключа партиции в `WHERE`) запросы становятся **медленнее**: планировщик обходит все партиции. Тысячи партиций замедляют планирование.

> [!warning] hash mod N в своём роутере
> Добавить узел = перенести почти все данные. Используй фиксированное число логических шардов или готовое решение.

> [!warning] Автоинкремент как ключ
> Последовательности не глобальны между шардами и выдают бизнес-объём. UUIDv7 — монотонный по времени и не ломает B-tree локальность так, как UUIDv4.

## 💡 Архитектор-угол

Shard key — **одно из самых необратимых решений** в системе: смена ключа = миграция всех данных. В ADR зафиксируй: ключ, почему он покрывает ≥95% запросов, список scatter-запросов и как они обслуживаются (read model, OLAP), план для hot tenants, стратегию rebalancing и точку срабатывания («шардируем при > X ТБ или > Y TPS на primary»). До этой точки — design for sharding (tenant_id во всех ключах и запросах), но не shard.

## Самопроверка

> [!question]- Чем партиционирование отличается от шардинга?
> Партиционирование делит таблицу внутри одной БД (обслуживание, retention, pruning); шардинг распределяет данные по узлам (масштабирование записи и объёма) и делает дорогими кросс-шардовые операции.

> [!question]- Почему `tenant_id` — типичный shard key для SaaS?
> Почти все запросы и транзакции — внутри tenant; co-location даёт локальные JOIN/транзакции, изоляцию и возможность вынести крупного tenant.

> [!question]- Как бороться с hot tenant?
> Изолировать на отдельный шард/узел (или silo), salting для write-heavy потоков, кэш/read model для горячих чтений.

> [!question]- Почему Citus требует distribution column в PK?
> Уникальность проверяется локально на шарде; без ключа распределения в PK пришлось бы проверять уникальность глобально между узлами.

> [!question]- Когда range-партиционирование по времени особенно выгодно?
> Retention и архивирование (detach/drop партиции вместо DELETE), запросы по последним периодам с pruning, BRIN-индексы по времени.

## Задание

- [ ] Перевести `order_events` в DataLab на range-партиционирование по месяцу; написать миграцию (raw SQL) и задачу создания партиций наперёд.
- [ ] Поднять профиль `citus`, распределить `customers/orders/order_lines` по `tenant_id`, `tenants` — reference.
- [ ] Через `EXPLAIN` найти три запроса DataLab, которые стали scatter-gather, и решить, что с ними делать.
- [ ] Сгенерировать «кита»: один tenant с 30% заказов; изолировать его (`isolate_tenant_to_new_shard`) и сравнить нагрузку.
- [ ] В `docs/data-design.md` раздел **5. Partitioning & sharding**: ключи, триггеры для шардинга, hot-tenant план.
