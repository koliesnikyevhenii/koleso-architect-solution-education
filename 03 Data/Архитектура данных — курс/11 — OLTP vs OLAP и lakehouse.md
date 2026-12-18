[[10 — Data lifecycle, PII, retention и GDPR|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — pgvector vs vector store для RAG]]

# Урок 11 — OLTP vs OLAP и lakehouse

> [!summary] Коротко
> OLTP-база оптимизирована под короткие транзакции по ключу; отчёты «выручка по регионам за 3 года» читают миллионы строк и пару колонок — это **OLAP**, и на продовой БД он мешает пользователям, раздувает реплики (урок 4) и требует индексов, вредных для записи. Решение — **отдельный аналитический контур**: данные уходят из OLTP (CDC, урок 7, или пакетная выгрузка), ложатся в колоночном формате (**Parquet**), моделируются в **star schema** и читаются колоночным движком — от **DuckDB** на ноутбуке до **Redshift/Snowflake/Athena/Fabric**. **Lakehouse** = открытые файлы в object storage + табличный формат (Iceberg/Delta) + любые движки. ⏱️ ~2 ч.

## Цель

Определять момент, когда аналитику пора выносить, выбирать между warehouse и lakehouse, моделировать факты и измерения и собрать минимальный аналитический контур для DataLab на Parquet + DuckDB.

## Термины

- **OLTP / OLAP** — транзакционная нагрузка (много коротких операций по ключу) / аналитическая (мало запросов, сканы и агрегаты).
- **Row store / column store** — хранение строками / колонками (детали форматов — [[High-Performance Data Processing в .NET — курс/09 — Форматы хранения данных|HPDP, урок 9]]).
- **ETL / ELT** — трансформация до загрузки / загрузка «как есть» и трансформация внутри аналитического хранилища (dbt).
- **Data warehouse** — управляемая колоночная СУБД для аналитики (Redshift, Snowflake, BigQuery, Synapse/Fabric Warehouse).
- **Data lake** — сырые файлы в object storage (S3, ADLS).
- **Lakehouse** — lake + табличный формат с транзакциями и схемой: **Apache Iceberg**, **Delta Lake**, Apache Hudi.
- **Medallion (bronze/silver/gold)** — слои: сырые данные / очищенные и нормализованные / бизнес-витрины.
- **Star schema** — таблица фактов (события с мерами) + таблицы измерений (кто, что, где, когда).
- **SCD Type 2** — медленно меняющееся измерение с историей версий (valid_from / valid_to).
- **HTAP** — одна система для OLTP и OLAP (компромиссы).

## Теория

### Признаки, что аналитику пора выносить

- Отчёты или BI-инструмент (Power BI, Metabase) ходят в продовую БД или реплику и создают нагрузку/конфликты recovery.
- Появляются индексы «только для отчёта» на write-heavy таблицах.
- Нужно объединять данные нескольких сервисов/баз ([[pet project How to learn microservices|database-per-service]]).
- Нужна история изменений (как было на дату), которой в OLTP нет.
- Аналитикам нужен SQL-доступ без доступа к PII (урок 10).

### Архитектура аналитического контура

```mermaid
flowchart LR
    subgraph OLTP
      PG[(PostgreSQL<br/>DataLab)]
    end
    PG -->|CDC / outbox, урок 7| K[(Kafka)]
    PG -->|ночной COPY / pg_dump| B
    K -->|sink| B[Bronze<br/>сырые изменения, Parquet]
    B -->|dedup, типы, PII-маскирование| S[Silver<br/>Iceberg / Delta таблицы]
    S -->|dbt / SQL| G[Gold<br/>star schema, витрины]
    G --> BI[BI: Power BI,<br/>Metabase, QuickSight]
    G --> DUCK[DuckDB<br/>ad-hoc, CI, ноутбук]
    G --> WH[Redshift / Snowflake /<br/>Athena / Fabric]
```

### Warehouse vs lakehouse vs «просто DuckDB»

| Вариант | Когда | Плюсы | Минусы |
|---|---|---|---|
| Реплика PostgreSQL для отчётов | Малый объём, мало отчётов | Ноль новых технологий | Row store, конфликты с WAL, та же схема |
| **DuckDB по Parquet** (embedded) | До сотен ГБ, отчёты в приложении, ad-hoc аналитика, CI-проверки данных | Бесплатно, in-process в .NET (DuckDB.NET), SQL по файлам | Один процесс, нет многопользовательского сервиса (MotherDuck — managed-вариант) |
| **Managed warehouse** (Redshift, Snowflake, BigQuery, Fabric Warehouse) | Много аналитиков, BI, ТБ данных, governance | Масштаб, конкуренция запросов, безопасность | Стоимость (compute часы/кредиты), vendor lock-in форматов |
| **Lakehouse** (S3/ADLS + Iceberg/Delta + Athena/Spark/Trino/Snowflake/DuckDB) | Много движков и команд, ML, долгое хранение дёшево | Открытый формат, разделение storage/compute | Больше частей: каталог, compaction, обслуживание файлов |
| HTAP / zero-ETL (Aurora → Redshift zero-ETL, Fabric mirroring) | Хочется без своего пайплайна | Минимум кода | Привязка к провайдеру, ограничения по типам/DDL ⚠️ |

На AWS-стеке клиентов: Aurora PostgreSQL → zero-ETL в Redshift или CDC в S3 (Iceberg, в т.ч. S3 Tables) → Athena. На Azure: Fabric (OneLake на Delta, mirroring из Azure SQL / PostgreSQL). ⚠️ Названия и возможности этих сервисов быстро меняются — проверь документацию перед решением.

### Табличные форматы — зачем поверх Parquet

Parquet-файл неизменяем; «таблица» из тысяч файлов требует: атомарных коммитов (кто-то пишет, кто-то читает), эволюции схемы, `DELETE`/`UPDATE` (GDPR-стирание, урок 10), time travel, партиционирования без «магии путей». Iceberg и Delta хранят **метаданные** (снапшоты, манифесты), дающие это поверх файлов. Обслуживание: compaction мелких файлов, expire snapshots (иначе стёртые данные остаются в старых снапшотах).

### Моделирование: star schema

```mermaid
erDiagram
    FACT_ORDER_LINE }o--|| DIM_DATE : "date_key"
    FACT_ORDER_LINE }o--|| DIM_PRODUCT : "product_key"
    FACT_ORDER_LINE }o--|| DIM_CUSTOMER : "customer_key (SCD2)"
    FACT_ORDER_LINE }o--|| DIM_TENANT : "tenant_key"
    FACT_ORDER_LINE {
        bigint order_line_id
        int quantity
        decimal amount
        decimal discount
    }
```

- **Grain** факта определяется первым: «одна строка = одна позиция заказа».
- Измерения денормализованы (категория товара прямо в `dim_product`).
- `dim_customer` — SCD2: смена региона клиента не переписывает прошлые продажи.
- PII в gold не нужна: `customer_key` вместо email (урок 10).

## Практика

### Выгрузка в Parquet (bronze → silver) через DuckDB

DuckDB умеет читать PostgreSQL напрямую — для лабы это самый короткий путь (механика записи Parquet из .NET — в [[High-Performance Data Processing в .NET — курс/09 — Форматы хранения данных|HPDP, урок 9]]):

```sql
-- duckdb CLI
INSTALL postgres; LOAD postgres;
ATTACH 'host=localhost dbname=datalab user=postgres password=secret' AS pg (TYPE postgres, READ_ONLY);

COPY (
    SELECT o.tenant_id, o.id AS order_id, l.product_id, l.quantity, l.price * l.quantity AS amount,
           o.created_at, CAST(o.created_at AS DATE) AS order_date
    FROM pg.public.orders o JOIN pg.public.order_lines l ON l.order_id = o.id AND l.tenant_id = o.tenant_id
    WHERE o.status <> 'Cancelled'
) TO 'lake/silver/order_lines' (FORMAT parquet, PARTITION_BY (order_date), OVERWRITE_OR_IGNORE);
```

### Gold-витрина и запрос

```sql
CREATE OR REPLACE VIEW gold_daily_revenue AS
SELECT tenant_id, order_date, sum(amount) AS revenue, count(DISTINCT order_id) AS orders
FROM read_parquet('lake/silver/order_lines/*/*.parquet', hive_partitioning = true)
GROUP BY ALL;

SELECT * FROM gold_daily_revenue WHERE order_date >= DATE '2026-11-01' ORDER BY revenue DESC LIMIT 10;
```

### Отчёт из .NET без нагрузки на OLTP

```csharp
using DuckDB.NET.Data;

app.MapGet("/reports/revenue", async (Guid tenantId, DateOnly from, CancellationToken ct) =>
{
    await using var conn = new DuckDBConnection("Data Source=:memory:");
    await conn.OpenAsync(ct);
    await using var cmd = conn.CreateCommand();
    cmd.CommandText = """
        SELECT order_date, sum(amount) AS revenue
        FROM read_parquet('lake/silver/order_lines/*/*.parquet', hive_partitioning = true)
        WHERE tenant_id = $tenant AND order_date >= $from
        GROUP BY order_date ORDER BY order_date
        """;
    cmd.Parameters.Add(new DuckDBParameter("tenant", tenantId));
    cmd.Parameters.Add(new DuckDBParameter("from", from.ToDateTime(TimeOnly.MinValue)));
    // ... читать reader в DTO
});
```

> ⚠️ Синтаксис именованных параметров DuckDB.NET (`$name`) и маппинг `Guid`/`DateOnly` — сверь с документацией DuckDB.NET для своей версии. Tenant-фильтр здесь — в коде; для lakehouse с многими потребителями нужен контроль доступа на уровне каталога (Lake Formation, Unity Catalog, Fabric).

Сравни время этого запроса с тем же `GROUP BY` на PostgreSQL по 5 млн заказов (урок 6) и посмотри нагрузку на primary.

## Грабли

> [!warning] BI напрямую в продовую БД
> Один неудачный отчёт с full scan — и p99 API растёт для всех. Минимум — отдельная реплика с лимитами; правильно — отдельный контур.

> [!warning] Тысячи мелких Parquet-файлов
> Потоковая запись (CDC каждые секунды) порождает мелкие файлы — запросы тормозят на открытии файлов. Нужны micro-batch и compaction.

> [!warning] Стёртые данные живут в time travel
> `DELETE` в Iceberg/Delta создаёт новый снапшот, старые файлы остаются до expire/vacuum. Для GDPR — регламент expire snapshots.

> [!warning] Аналитика «как в OLTP»
> Перенос нормализованной схемы в warehouse 1:1 — запросы с 12 JOIN и непонятная семантика метрик. Моделируй факты и измерения, фиксируй grain.

> [!warning] Время и деньги без контракта
> UTC vs local, precision `decimal` — разные инструменты читают по-разному (см. HPDP урок 9). Зафиксируй в контракте данных.

## 💡 Архитектор-угол

Для агентства правильная лестница: реплика → **DuckDB + Parquet в Blob/S3** (почти бесплатно, закрывает 80% «нам нужны отчёты») → managed warehouse/lakehouse, когда появляются аналитики, BI и десятки источников. В design doc фиксируй: какие данные уходят в аналитику, с какой свежестью (обычно D-1 или час), без PII или с маскированием, кто владелец метрик (semantic layer — одна формула «выручки»), и стоимость compute. Вопрос «а можно отчёт прямо из базы?» — это вопрос про quality attributes OLTP, а не про удобство.

## Самопроверка

> [!question]- Почему OLAP-запросы вредны для OLTP-базы даже на реплике?
> Full scans вытесняют кэш, долгие запросы конфликтуют с применением WAL (отмена или lag/bloat), требуют индексов, вредных для записи, а row store неэффективен для чтения пары колонок из миллионов строк.

> [!question]- Что добавляет табличный формат (Iceberg/Delta) к Parquet?
> Атомарные коммиты, снапшоты и time travel, эволюцию схемы, DELETE/UPDATE/MERGE, скрытое партиционирование — «таблицу» поверх неизменяемых файлов.

> [!question]- Что такое grain факта и почему его определяют первым?
> Что представляет одна строка факта (позиция заказа, заказ, день). От него зависят меры, измерения и корректность агрегатов; смешение grain даёт двойной счёт.

> [!question]- Когда DuckDB достаточно, а когда нужен warehouse?
> DuckDB — для данных до сотен ГБ, встроенных отчётов, ad-hoc и CI, одного процесса. Warehouse — много одновременных пользователей и BI, ТБ данных, управление доступом и governance.

> [!question]- Как GDPR-стирание доходит до lakehouse?
> Событие стирания → `DELETE`/`MERGE` в Iceberg/Delta → compaction и expire snapshots, чтобы старые файлы с PII физически удалились; лучше — не класть PII в silver/gold вообще.

## Задание

- [ ] Выгрузить DataLab в `lake/silver/order_lines` (Parquet, партиции по дате) через DuckDB `ATTACH`.
- [ ] Построить gold-витрины: `gold_daily_revenue`, `gold_top_products`, `dim_customer` (SCD2 — по истории `customers` из CDC-топика урока 7, если успеешь).
- [ ] Добавить эндпоинт отчёта на DuckDB.NET и сравнить с тем же запросом на PostgreSQL (время, нагрузка на primary).
- [ ] Обработать `CustomerErased.v1` для lake: убедиться, что в silver/gold нет PII.
- [ ] В `docs/data-design.md` раздел **11. Analytics**: контур, свежесть, слои, PII-политика, целевой вариант на AWS/Azure.
