# PostgreSQL для .NET-разработчика

> [!summary]
> Переход с SQL Server на PostgreSQL для .NET: что не меняется в EF Core, что подколет (UTC, регистр, диалект), и что нужно понимать, чтобы PG работал быстро и надёжно — индексы и `EXPLAIN`, MVCC/VACUUM, уровни изоляции, репликация.

**Что в .NET остаётся практически тем же**

На уровне EF Core разница минимальна — в этом весь смысл провайдеров. Меняется в основном одна строчка:

```csharp
// было (на работе)
builder.Services.AddDbContext<AppDbContext>(o =>
    o.UseSqlServer(connectionString));

// стало
builder.Services.AddDbContext<AppDbContext>(o =>
    o.UseNpgsql(connectionString));
```

Пакеты: вместо `Microsoft.EntityFrameworkCore.SqlServer` ставите `Npgsql.EntityFrameworkCore.PostgreSQL`. Миграции, `DbSet`, LINQ-запросы, `SaveChanges` — всё работает идентично. Если хотите без EF, на сыром ADO.NET — вместо `Microsoft.Data.SqlClient` берёте `Npgsql`, а `SqlConnection`/`SqlCommand` превращаются в `NpgsqlConnection`/`NpgsqlCommand` с тем же API.

Строка подключения отличается:

```
SQL Server: Server=...;Database=...;User Id=sa;Password=...;TrustServerCertificate=True
PostgreSQL: Host=localhost;Port=5432;Database=iot;Username=postgres;Password=...
```

**Что вас реально подколет (короткий, но важный список)**

1. **Главная засада — `timestamp with time zone` и UTC.** Npgsql строгий: если поле в БД `timestamptz`, то `DateTime` обязан быть `Kind = Utc`, иначе словите рантайм-ошибку `Cannot write DateTime with Kind=Local/Unspecified`. На SQL Server такого нет. Правило простое: для сенсорных меток времени всегда используйте `DateTime.UtcNow` (или `DateTimeOffset`). Для вашего IoT-проекта это даже правильно архитектурно.
2. **Регистр идентификаторов.** PostgreSQL приводит неэкранированные имена к нижнему регистру. Это значит `SELECT * FROM SensorReadings` на самом деле ищет `sensorreadings`. EF Core по умолчанию экранирует PascalCase-имена в кавычки (`"SensorReadings"`), и тогда они становятся регистрозависимыми. Совет на старте: называйте таблицы и колонки в `snake_case` (`sensor_readings`, `recorded_at`) — это идиоматично для PG и снимает боль. В EF можно включить через `UseSnakeCaseNamingConvention()` (пакет `EFCore.NamingConventions`).
3. **Схема по умолчанию — `public`, а не `dbo`.** Просто помните при написании сырого SQL.
4. **Диалект SQL** — мелочи, которые отличаются от T-SQL:
    - `SELECT TOP 10` → `LIMIT 10`
    - `ISNULL(x, y)` → `COALESCE(x, y)` (COALESCE, кстати, и в SQL Server есть)
    - `GETDATE()` → `now()` или `CURRENT_TIMESTAMP`
    - вставка с возвратом id: вместо `SCOPE_IDENTITY()` — клаузула `RETURNING id` прямо в `INSERT`
    - регистронезависимый поиск: оператор `ILIKE` (в T-SQL это решается через collation)
    - настоящий тип `boolean` (`true`/`false`) вместо `bit`
5. **Тулинг.** Вместо SSMS — **DBeaver** (универсальный, умеет и SQL Server, и PostgreSQL, пригодится) или pgAdmin. И обязательно поднимайте PostgreSQL в Docker, это одна команда:

```bash
docker run --name iot-pg -e POSTGRES_PASSWORD=secret -p 5432:5432 -d postgres:16
```

**Бонус, ради которого стоит лезть в PG**

Если хочется потрогать то, чего в вашем SQL Server-обиходе нет — поиграйтесь с типом **`jsonb`**. Можно складывать в одну колонку весь «сырой» пакет с устройства как JSON, индексировать его (GIN-индекс) и делать запросы по полям внутри JSON. Npgsql прекрасно маппит `jsonb` на ваши C#-классы или на `JsonDocument`. Для IoT это частый паттерн: структурированные метрики в колонках + произвольный payload в `jsonb`.

---

## Индексы и EXPLAIN

**Типы индексов** — в PG их больше, чем в SQL Server, и выбор влияет сильнее:

| Тип | Для чего | Пример |
|---|---|---|
| **B-tree** (по умолчанию) | `=`, `<`, `>`, `BETWEEN`, `ORDER BY`, префиксный `LIKE 'abc%'` | `CREATE INDEX ix_readings_device_time ON sensor_readings (device_id, recorded_at DESC);` |
| **GIN** | «Много значений в одной колонке»: `jsonb`, массивы, полнотекстовый поиск (`tsvector`), триграммы (`pg_trgm`) | `CREATE INDEX ix_payload ON sensor_readings USING gin (payload jsonb_path_ops);` |
| **GiST / SP-GiST** | Геоданные (PostGIS), диапазоны (`tstzrange`), exclusion constraints | `EXCLUDE USING gist (room WITH =, during WITH &&)` — нет пересекающихся броней |
| **BRIN** | Огромные **append-only** таблицы, где порядок строк коррелирует со значением (время в IoT/логах) — индекс в сотни раз меньше B-tree | `CREATE INDEX ix_time_brin ON sensor_readings USING brin (recorded_at);` |
| **Hash** | Только `=`; редко лучше B-tree | — |

Полезные приёмы:

- **Составной индекс** — порядок колонок важен: сначала колонки с `=`, потом диапазон/сортировка.
- **Covering index** — `CREATE INDEX ... (device_id) INCLUDE (value)` → *Index Only Scan* без чтения таблицы (как `INCLUDE` в SQL Server).
- **Partial index** — индексировать только нужные строки: `CREATE INDEX ix_active ON orders (created_at) WHERE status = 'active';` (аналог filtered index).
- **Expression index** — `CREATE INDEX ix_email_lower ON users (lower(email));` — тогда `WHERE lower(email) = ...` использует индекс.
- На проде — `CREATE INDEX CONCURRENTLY` (не блокирует запись; нельзя внутри транзакции → в EF-миграции через `migrationBuilder.Sql(..., suppressTransaction: true)`).
- В EF Core (Npgsql): `.HasIndex(x => new { x.DeviceId, x.RecordedAt }).IsDescending(false, true)`, `.HasMethod("gin")`, `.HasFilter("status = 'active'")`, `.IncludeProperties(x => x.Value)`.

**EXPLAIN** — план запроса:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM sensor_readings
WHERE device_id = 42 AND recorded_at > now() - interval '1 day'
ORDER BY recorded_at DESC
LIMIT 100;
```

- `EXPLAIN` — оценка планировщика без выполнения; `ANALYZE` — **реально выполняет** запрос (осторожно с `UPDATE/DELETE` — оборачивайте в `BEGIN; ... ROLLBACK;`); `BUFFERS` — сколько страниц прочитано из кэша (`shared hit`) и с диска (`read`).
- Что смотреть: тип узла (`Seq Scan` на большой таблице при селективном фильтре = нет подходящего индекса; `Index Scan` / `Index Only Scan` / `Bitmap Heap Scan`), **`rows` (оценка) vs `actual rows`** — расхождение в разы = устаревшая статистика → `ANALYZE table`, время узлов, `Sort Method: external merge` (не хватает `work_mem`), `Rows Removed by Filter`.
- Визуализация: [explain.dalibo.com](https://explain.dalibo.com), [explain.depesz.com](https://explain.depesz.com).
- Найти медленные запросы в проде: расширение **`pg_stat_statements`** (аналог Query Store в SQL Server); неиспользуемые индексы — `pg_stat_user_indexes` (`idx_scan = 0`).
- Из .NET: `query.ToQueryString()` в EF Core → вставить SQL в `EXPLAIN`; логирование медленных запросов — `LogTo` / OpenTelemetry Npgsql instrumentation.

> [!tip] Отличие от SQL Server
> В PG нет кластерного индекса в смысле SQL Server: таблица — это **heap**, все индексы вторичные. `CLUSTER` переупорядочивает таблицу один раз, но порядок не поддерживается при вставках. Поэтому Index Only Scan и BRIN особенно ценны.

---

## MVCC и VACUUM

**MVCC (Multi-Version Concurrency Control)** — PG не перезаписывает строку при `UPDATE`: он создаёт **новую версию строки** (tuple), а старую помечает как «мёртвую» (поля `xmin`/`xmax` — id транзакций, создавшей и удалившей версию). `DELETE` тоже лишь помечает. Каждая транзакция видит **снимок** (snapshot) — версии, актуальные на момент её начала (или начала оператора).

Следствия:

- **Читатели не блокируют писателей, писатели не блокируют читателей** — в отличие от SQL Server по умолчанию (там это поведение включают через `READ_COMMITTED_SNAPSHOT`, версии хранятся в tempdb; в PG версии лежат прямо в таблице).
- Каждый `UPDATE` = новая строка → **bloat** (раздувание) таблиц и индексов, если мёртвые версии не убирать. Частые `UPDATE` «одного счётчика» — анти-паттерн.
- **HOT update** (Heap-Only Tuple): если обновляемые колонки не входят ни в один индекс и на странице есть место — индексы не трогаются. Помогает `fillfactor < 100` для часто обновляемых таблиц.

**VACUUM** — уборка мёртвых версий:

| Команда | Что делает |
|---|---|
| `VACUUM` | Помечает место мёртвых строк как переиспользуемое (файл не уменьшается), обновляет visibility map (нужна для Index Only Scan). Не блокирует чтение/запись |
| `VACUUM (ANALYZE)` / `ANALYZE` | + обновляет статистику для планировщика |
| `VACUUM FULL` | Переписывает таблицу целиком, возвращает место ОС, но берёт **эксклюзивную блокировку** — на проде только в окно обслуживания (или `pg_repack` онлайн) |
| **autovacuum** | Фоновый демон, запускает VACUUM/ANALYZE по порогам. **Никогда не выключайте**; для больших горячих таблиц понижайте `autovacuum_vacuum_scale_factor` на уровне таблицы |

> [!warning] Что ломает VACUUM
> - **Долгие транзакции** (в т.ч. «idle in transaction» — открыли транзакцию в коде и забыли) и забытые **replication slots** держат «горизонт» — VACUUM не может удалить версии, нужные старому снимку → bloat растёт. Мониторинг: `pg_stat_activity` (`state = 'idle in transaction'`, `xact_start`), `pg_replication_slots`; защита: `idle_in_transaction_session_timeout`.
> - **Transaction ID wraparound** — id транзакций 32-битные; если VACUUM долго не «замораживает» старые строки, PG в итоге остановит запись, чтобы не потерять данные. Autovacuum делает это сам, если ему не мешать.
> - В .NET: короткие транзакции, не держать `DbContext`/транзакцию открытыми во время HTTP-вызовов; батчевые `UPDATE` большими кусками → лучше порциями.

Мониторинг bloat и автovacuum: `pg_stat_user_tables` (`n_dead_tup`, `last_autovacuum`).

---

## Уровни изоляции

| Уровень | В PostgreSQL | Аномалии | Отличие от SQL Server |
|---|---|---|---|
| Read Uncommitted | Ведёт себя как Read Committed (грязного чтения в PG **нет вообще**) | — | В SQL Server даёт dirty reads (`NOLOCK`) |
| **Read Committed** (по умолчанию) | Снимок на начало **каждого оператора** | Non-repeatable read, phantom, lost update при read-modify-write | В SQL Server по умолчанию на блокировках (если не включён RCSI) |
| Repeatable Read | Снимок на начало **транзакции** (snapshot isolation). Конкурентное изменение той же строки → ошибка `40001 could not serialize access` | Write skew | Эквивалент SQL Server `SNAPSHOT`, а не его `REPEATABLE READ` |
| Serializable | **SSI** (Serializable Snapshot Isolation): без лишних блокировок, отслеживает опасные зависимости и откатывает одну из транзакций с `40001` | Нет | В SQL Server — range locks, больше блокировок |

```csharp
// EF Core + Npgsql: Serializable требует retry на 40001 — это норма, а не баг
await using var tx = await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct);
// ... read-modify-write ...
await db.SaveChangesAsync(ct);
await tx.CommitAsync(ct);

// Retry: EnableRetryOnFailure в Npgsql повторяет транзиентные ошибки (включая 40001 serialization_failure)
// — ⚠️ проверьте список кодов в документации Npgsql; при execution strategy транзакцию
// нужно оборачивать в db.Database.CreateExecutionStrategy().ExecuteAsync(...)
```

Практика:

- **Lost update** на Read Committed (прочитали баланс → посчитали → записали) лечится: атомарным `UPDATE ... SET balance = balance - @x WHERE id = @id AND balance >= @x`, пессимистичной блокировкой `SELECT ... FOR UPDATE`, оптимистичной (EF concurrency token — в Npgsql удобно мапить системную колонку `xmin` через `.IsRowVersion()` на `uint Version`) или Repeatable Read/Serializable + retry.
- Очереди задач в таблице: `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 10` — несколько воркеров берут разные строки без ожидания.
- Advisory locks (`pg_advisory_xact_lock(key)`) — именованные блокировки на уровне приложения, освобождаются с транзакцией; см. [[Distributed Locks]], [[Race condition]].

---

## Репликация — основы

**Physical (streaming) replication** — primary шлёт поток **WAL** (Write-Ahead Log, журнал всех изменений) на standby, тот проигрывает его побайтно → точная копия всего кластера.

- **Async** (по умолчанию): commit не ждёт реплику → при падении primary можно потерять последние транзакции (RPO > 0).
- **Sync** (`synchronous_commit = on` + `synchronous_standby_names`): commit ждёт подтверждения реплики → RPO = 0, но выше латентность записи, и при недоступности реплики запись встаёт (поэтому обычно ≥ 2 кандидата, `ANY 1 (...)`).
- **Hot standby** — реплику можно читать (read-only). Возможен **replication lag**: только что записанное на primary ещё не видно на реплике → read-your-writes ломается.
- **Failover** сам PG не делает — нужен оркестратор: **Patroni** (+ etcd), или managed-сервис (AWS RDS/Aurora, Azure Database for PostgreSQL Flexible Server, Cloud SQL) с автоматическим failover.

**Logical replication** — публикация/подписка на уровне **таблиц** (`CREATE PUBLICATION` / `CREATE SUBSCRIPTION`): можно реплицировать часть таблиц, между разными мажорными версиями (апгрейд почти без простоя), в другую схему. Тот же механизм (logical decoding) используют **CDC**-инструменты (Debezium → Kafka) — альтернатива outbox-поллингу (см. [[Transactional Outbox]]).

**Из .NET:**

```text
// Npgsql: несколько хостов + чтение с реплик
Host=pg1,pg2,pg3;Database=iot;Username=app;Password=...;Target Session Attributes=primary
```

```csharp
// NpgsqlDataSource с несколькими хостами: отдельные источники для записи и чтения
var dataSource = new NpgsqlDataSourceBuilder(connString).BuildMultiHost();
await using var writeConn = await dataSource.OpenConnectionAsync(TargetSessionAttributes.Primary);
await using var readConn  = await dataSource.OpenConnectionAsync(TargetSessionAttributes.PreferStandby);
```

> [!tip] Архитектор-угол
> - Реплики масштабируют **чтение**, а не запись. Запись масштабируют партиционированием (`PARTITION BY RANGE (recorded_at)` для IoT-телеметрии — старые партиции просто `DROP`) или шардингом (Citus).
> - Чтение с реплики = eventual consistency: решите явно, какие запросы можно отдавать с lag (отчёты, каталоги), а какие — только с primary (после записи пользователя).
> - Репликация ≠ бэкап: `DROP TABLE` реплицируется мгновенно. Нужны **PITR-бэкапы** (base backup + архив WAL: pgBackRest, Barman, или managed-бэкапы облака).
> - Соединений в PG «дорого» (процесс на соединение): пул Npgsql на клиенте + при многих инстансах — **PgBouncer** (transaction mode; осторожно с prepared statements и advisory locks на сессии).

---

## Связанные заметки

- [[Race condition]] — `SELECT ... FOR UPDATE`, advisory locks, уникальные индексы против дублей
- [[Distributed Locks]] · [[Transactional Outbox]] · [[Idempotency]]

## Ссылки

- [PostgreSQL docs — Indexes](https://www.postgresql.org/docs/current/indexes.html), [Using EXPLAIN](https://www.postgresql.org/docs/current/using-explain.html)
- [MVCC](https://www.postgresql.org/docs/current/mvcc.html), [Routine Vacuuming](https://www.postgresql.org/docs/current/routine-vacuuming.html)
- [Transaction Isolation](https://www.postgresql.org/docs/current/transaction-iso.html)
- [High Availability, Load Balancing, and Replication](https://www.postgresql.org/docs/current/high-availability.html), [Logical Replication](https://www.postgresql.org/docs/current/logical-replication.html)
- [Npgsql EF Core provider](https://www.npgsql.org/efcore/), [Npgsql multi-host / failover](https://www.npgsql.org/doc/failover-and-load-balancing.html)
