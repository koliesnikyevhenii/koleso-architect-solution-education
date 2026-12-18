[[05 — Partitioning и sharding|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — CDC и интеграция данных]]

# Урок 6 — Индексы и планы запросов PostgreSQL

> [!summary] Коротко
> Прежде чем шардировать (урок 5) или добавлять кэш, убедись, что запросы используют правильные индексы. Архитектору не нужно быть DBA, но нужно уметь прочитать `EXPLAIN (ANALYZE, BUFFERS)`, понять, почему планировщик выбрал seq scan, и знать типы индексов PostgreSQL: **B-tree** (по умолчанию), **GIN** (jsonb, массивы, полнотекст, trigram), **GiST** (диапазоны, гео, exclusion), **BRIN** (огромные таблицы, коррелированные со временем). Каждый индекс ускоряет чтение и **замедляет запись** — это решение с ценой. ⏱️ ~2 ч.

## Цель

Находить медленные запросы (`pg_stat_statements`), читать планы, подбирать индекс под паттерн доступа из урока 1 и безопасно выкатывать индексы через EF Core миграции.

## Термины

- **Seq Scan / Index Scan / Index Only Scan / Bitmap Heap Scan** — полный проход / по индексу с походом в таблицу / только по индексу / сначала битовая карта страниц, потом таблица.
- **Selectivity** — доля строк, проходящих фильтр. Индекс выгоден при низкой доле.
- **Statistics / ANALYZE** — гистограммы и частоты значений, на которых планировщик оценивает строки.
- **Covering index (`INCLUDE`)** — индекс содержит дополнительные колонки для index-only scan.
- **Partial index** — индекс по подмножеству строк (`WHERE status = 'Unpaid'`).
- **Expression index** — индекс по выражению (`lower(email)`).
- **Visibility map** — карта «все строки страницы видимы»; без неё index-only scan ходит в таблицу.
- **HOT update** — обновление без изменения индексируемых колонок, не трогающее индексы.
- **Bloat** — мёртвые версии строк и пустые страницы после UPDATE/DELETE (MVCC, VACUUM).

## Теория

### Типы индексов

| Индекс | Операторы | Для чего | Цена |
|---|---|---|---|
| **B-tree** | `= < > BETWEEN`, `ORDER BY`, `LIKE 'abc%'` | Ключи, даты, сортировка, уникальность | Умеренная |
| **Hash** | `=` | Редко нужен: B-tree почти всегда не хуже | — |
| **GIN** | `@> ? ?& @@`, `%` (pg_trgm) | `jsonb`, массивы, full-text `tsvector`, поиск по подстроке через trigram | Дорогие вставки (есть `fastupdate`), большой размер |
| **GiST** | пересечения, `&&`, `<->` | Диапазоны (`tstzrange`), гео (PostGIS), exclusion constraints («нет пересекающихся бронирований») | Средняя |
| **SP-GiST** | префиксы, квадродеревья | IP-адреса, неравномерные данные | Средняя |
| **BRIN** | диапазоны по блокам | Таблицы на сотни ГБ, где значение коррелирует с физическим порядком (время вставки) | Крошечный размер, но грубый |
| **HNSW / IVFFlat** (pgvector) | `<-> <=> <#>` | Векторный поиск (урок 12) | Память, время построения |

### Многоколоночный B-tree: порядок имеет значение

Индекс `(tenant_id, customer_id, created_at)` обслуживает:
- `WHERE tenant_id = ? AND customer_id = ?` ✅
- `WHERE tenant_id = ? AND customer_id = ? ORDER BY created_at DESC LIMIT 20` ✅ (без сортировки)
- `WHERE customer_id = ?` — до PG 18 ❌; в PostgreSQL 18 появился **skip scan** для B-tree, но он эффективен только при малом числе различных значений ведущей колонки.

Правило: равенства — впереди, диапазон/сортировка — последней колонкой.

### Чтение плана

```mermaid
flowchart LR
    Q[Медленный запрос] --> S[pg_stat_statements:<br/>total_exec_time, calls]
    S --> E[EXPLAIN ANALYZE, BUFFERS]
    E --> C{estimated rows<br/>≈ actual rows?}
    C -->|нет, ×10+| ST[Статистика:<br/>ANALYZE, extended stats,<br/>default_statistics_target]
    C -->|да| N{Где время и buffers?}
    N -->|Seq Scan с фильтром| IX[Индекс / partial index]
    N -->|Sort / Hash на диск| WM[work_mem, индекс под ORDER BY]
    N -->|Nested Loop × тысячи| J[Индекс на join-ключе,<br/>переписать запрос]
    N -->|Heap Fetches высокий| VM[VACUUM, covering index]
```

На что смотреть в `EXPLAIN (ANALYZE, BUFFERS)`:
- `actual time=...` последнего узла и `loops` (время × loops).
- `rows=` оценка vs `actual rows=` — расхождение на порядок = плохая статистика = плохой план.
- `Buffers: shared hit=... read=...` — `read` = чтение с диска (или кэша ОС).
- `Rows Removed by Filter` — индекс не покрывает условие.
- `Heap Fetches` в Index Only Scan — visibility map неактуальна.

> PostgreSQL 18 включает `BUFFERS` в `EXPLAIN ANALYZE` по умолчанию. ⚠️ на PG 17 (наша лаба) указывай явно.

### Цена индексов

- Каждый INSERT обновляет **все** индексы; UPDATE индексируемой колонки — тоже (и отключает HOT).
- Индексы занимают shared buffers, вытесняя полезные данные.
- Неиспользуемые индексы — видны в `pg_stat_user_indexes` (`idx_scan = 0`).
- На таблице с интенсивной записью 10+ индексов — повод для ревью.

## Практика

### Найти дорогие запросы

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

SELECT left(query, 80) AS q, calls, round(total_exec_time) AS total_ms,
       round(mean_exec_time, 1) AS mean_ms, rows
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 10;
```

### Связать SQL с кодом EF Core

```csharp
var page = await db.Orders
    .TagWith("Orders.ListByCustomer")              // комментарий попадёт в SQL и в pg_stat_statements
    .Where(o => o.TenantId == tenantId && o.CustomerId == customerId)
    .OrderByDescending(o => o.CreatedAt)
    .Take(20)
    .Select(o => new OrderListItem(o.Id, o.CreatedAt, o.Status, o.Total))
    .ToListAsync(ct);

// В тестах / отладке:
Console.WriteLine(query.ToQueryString());
```

### Индексы в EF Core (Npgsql)

```csharp
b.Entity<Order>(e =>
{
    // список заказов клиента — равенства впереди, сортировка последней; INCLUDE для index-only scan
    e.HasIndex(o => new { o.TenantId, o.CustomerId, o.CreatedAt })
     .IsDescending(false, false, true)
     .IncludeProperties(o => new { o.Status, o.Total });

    // частичный индекс под очередь неоплаченных
    e.HasIndex(o => new { o.TenantId, o.CreatedAt })
     .HasFilter("status = 'Unpaid'")
     .HasDatabaseName("ix_orders_unpaid");
});

b.Entity<Customer>()
 .HasIndex(c => c.Email)
 .HasMethod("gin")
 .HasOperators("gin_trgm_ops");          // поиск по подстроке, нужен CREATE EXTENSION pg_trgm

b.Entity<OrderEvent>()
 .HasIndex(e => e.CreatedAt)
 .HasMethod("brin");
```

### Безопасная выкатка на большой таблице

`CREATE INDEX` блокирует запись в таблицу на всё время построения. В проде — `CONCURRENTLY`, а он не работает внутри транзакции:

```csharp
// В миграции
migrationBuilder.Sql(
    "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_orders_unpaid ON orders (tenant_id, created_at) WHERE status = 'Unpaid';",
    suppressTransaction: true);
```

> ⚠️ В Npgsql есть и `IsCreatedConcurrently()` на index builder — проверь, как твоя версия EF Core обрабатывает транзакцию миграции с ним. Упавший `CONCURRENTLY` оставляет `INVALID`-индекс — его нужно удалить и создать заново.

### Эксперимент

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, created_at, status, total FROM orders
WHERE tenant_id = '...' AND customer_id = '...'
ORDER BY created_at DESC LIMIT 20;
```

Сравни план до индекса (Seq Scan + Sort), с обычным индексом (Index Scan) и с `INCLUDE` после `VACUUM` (Index Only Scan, `Heap Fetches: 0`).

## Грабли

> [!warning] Функция над колонкой убивает индекс
> `WHERE lower(email) = @e` или `WHERE created_at::date = @d` не используют индекс по колонке. Нужен expression index или переписать условие диапазоном (`created_at >= @d AND created_at < @d + 1`).

> [!warning] `Contains` по строке в LINQ
> `.Where(c => c.Name.Contains(q))` → `LIKE '%q%'` → seq scan. Нужен trigram GIN или полнотекст; или вынести поиск в Elasticsearch ([[Elasticsearch — обучающий гайд]]).

> [!warning] OFFSET-пагинация на глубоких страницах
> `Skip(100000).Take(20)` читает и выбрасывает 100 000 строк. Используй keyset pagination: `WHERE (created_at, id) < (@lastCreated, @lastId)`.

> [!warning] Индекс «на всякий случай» на каждую колонку
> Запись замедляется, HOT updates пропадают, bloat растёт. Индекс — только под реальный паттерн доступа из таблицы урока 1.

> [!warning] Тестовая БД без данных
> На 1000 строк планировщик выберет seq scan — и будет прав. Проверяй планы на реалистичном объёме и распределении (DataLab.Seed).

## 💡 Архитектор-угол

Индексная стратегия — часть data design doc, а не ночная импровизация DBA: для каждого паттерна чтения — индекс и ожидаемый план; для каждой write-heavy таблицы — лимит индексов. Включи в Definition of Done: «новый запрос в hot path → `ToQueryString` + `EXPLAIN ANALYZE` на seed-данных приложены к PR». А `pg_stat_statements` + `auto_explain` (для запросов дольше N мс) на всех окружениях — дешёвая страховка, которую стоит требовать в каждом проекте агентства.

## Самопроверка

> [!question]- Почему планировщик может выбрать Seq Scan при наличии индекса?
> Низкая селективность (фильтр проходит большая доля строк), устаревшая статистика, функция над колонкой, несовпадение типов, маленькая таблица — seq scan дешевле.

> [!question]- Какой индекс для «заказы клиента, последние 20» и почему такой порядок колонок?
> `(tenant_id, customer_id, created_at DESC)` + `INCLUDE (status, total)`: равенства впереди, сортировка последней — индекс сразу отдаёт строки в нужном порядке; INCLUDE даёт index-only scan.

> [!question]- Когда BRIN лучше B-tree?
> На очень больших таблицах, где значение коррелирует с физическим порядком строк (время вставки, append-only логи): индекс в тысячи раз меньше, а точности по блокам достаточно для range-запросов.

> [!question]- Зачем `CREATE INDEX CONCURRENTLY` и в чём подвох?
> Строит индекс без блокировки записи. Не работает в транзакции, идёт дольше, при ошибке оставляет INVALID-индекс, который нужно пересоздать.

> [!question]- Что означает большое расхождение estimated rows и actual rows?
> Плохая статистика (или коррелированные колонки) → неверный выбор join/scan. Лечится `ANALYZE`, extended statistics (`CREATE STATISTICS`), увеличением statistics target.

## Задание

- [ ] Залить в DataLab 2–5 млн заказов через `DataLab.Seed` (COPY).
- [ ] Включить `pg_stat_statements`, прогнать нагрузку k6 по эндпоинтам, найти топ-3 запроса.
- [ ] Для каждого: план до/после индекса (сохранить в `docs/plans/*.txt`), размер индекса, влияние на скорость вставки.
- [ ] Перевести список заказов на keyset pagination.
- [ ] В `docs/data-design.md` раздел **6. Indexing**: паттерн → индекс → ожидаемый план; правило выкатки индексов.
