[[07 — CDC и интеграция данных|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Multi-tenancy данных]]

# Урок 8 — Read models, CQRS-проекции и материализованные представления

> [!summary] Коротко
> Модель записи оптимизирована под инварианты (нормализация, агрегаты), модель чтения — под экраны и API (денормализация, готовые агрегаты). Между «один `DbContext` с `Include`» и «отдельная read-БД из событий» есть лестница: **view → materialized view → summary-таблица в той же транзакции → асинхронная проекция из событий/CDC → внешний read store** (Elasticsearch, Redis, векторы). Каждая ступень даёт скорость чтения ценой отставания, сложности и необходимости уметь **пересобрать** проекцию. ⏱️ ~2 ч.

## Цель

Выбирать ступень лестницы под конкретный экран, проектировать проекцию с идемпотентностью, порядком, checkpoint'ом и rebuild'ом, и измерять её lag.

## Термины

- **CQRS** — разделение модели команд (запись) и модели запросов (чтение). Не требует event sourcing и не требует двух БД.
- **Read model / projection** — представление данных для чтения, построенное из модели записи или событий.
- **Materialized view** — результат запроса, сохранённый как таблица; обновляется явным `REFRESH`.
- **Summary / denormalized table** — таблица с предрасчитанными агрегатами, обновляемая приложением.
- **Projector** — процесс, применяющий события к read model.
- **Checkpoint** — позиция в потоке, до которой проекция применена.
- **Rebuild / replay** — пересборка проекции с нуля из истории.
- **Projection lag** — разница между временем события и временем его применения.
- **Event sourcing** — хранение состояния как последовательности событий (SoT = события). Отдельное решение, не обязательное для CQRS.

## Теория

### Лестница read models

| Ступень | Свежесть | Сложность | Когда |
|---|---|---|---|
| 0. Запрос к модели записи (`Select` в DTO, `AsNoTracking`) | strong | минимальная | Почти всегда для начала |
| 1. SQL view (`ToView` в EF) | strong | низкая | Повторяющийся сложный JOIN, логика в одном месте |
| 2. **Materialized view** + `REFRESH ... CONCURRENTLY` | на момент refresh | низкая | Дашборды, отчёты, где минуты отставания ок |
| 3. **Summary-таблица в той же транзакции** | strong | средняя | Счётчики и итоги, нужные сразу (баланс, `open_amount` из урока 2) |
| 4. **Асинхронная проекция** из outbox/CDC (урок 7) | секунды | высокая | Данные нескольких агрегатов/сервисов, тяжёлая денормализация |
| 5. Внешний read store (Elasticsearch, Redis, векторы) | секунды–минуты | высокая | Полнотекст, фасеты, сверхнизкая latency, семантический поиск |

```mermaid
flowchart LR
    CMD[Команда] --> W[(Модель записи<br/>orders, lines, payments)]
    W -->|та же транзакция| SUM[(summary:<br/>customer_balance)]
    W -->|REFRESH по расписанию| MV[(materialized view:<br/>daily_sales)]
    W -->|outbox / CDC| BUS[(Kafka / RabbitMQ)]
    BUS --> PR[Projector<br/>idempotent + checkpoint]
    PR --> RM[(order_summaries)]
    PR --> ES[(Elasticsearch)]
    Q[Запрос UI/API] --> RM & ES & SUM & MV
```

### CQRS без фанатизма

CQRS — это прежде всего **разные модели в коде**: команды идут через агрегаты и инварианты, запросы — прямыми проекциями в DTO без загрузки агрегатов. Это можно делать в одной БД и одном `DbContext` (ступени 0–3). Отдельный read store нужен, когда (а) чтение требует данных нескольких сервисов ([[pet project How to learn microservices|пет-проект]], стадия 5), (б) чтение и запись масштабируются несоизмеримо, (в) нужна другая технология (поиск, векторы).

### Анатомия надёжной проекции

1. **Идемпотентность**: повтор события не меняет результат (inbox или upsert с версией).
2. **Порядок**: события агрегата применяются по порядку (ключ партиции = id агрегата; версия в событии).
3. **Checkpoint** в той же транзакции, что и изменение read model.
4. **Rebuild**: проекцию можно пересобрать — из полного лога (Kafka с compaction/долгой retention, event store) или «snapshot из SoT + поток с позиции снапшота».
5. **Versioning**: изменение формы проекции = новая версия (`order_summaries_v2`), строится рядом, переключение чтения флагом — blue/green для данных.
6. **Наблюдаемость**: lag (время и позиция), ошибки, poison messages → DLQ.

### Materialized views в PostgreSQL

- `REFRESH MATERIALIZED VIEW` блокирует чтение на время пересчёта; `CONCURRENTLY` — не блокирует, но требует **уникальный индекс** и считает дольше.
- Инкрементального refresh в ядре PostgreSQL нет — пересчитывается целиком. Для больших объёмов — summary-таблица, которую обновляет проектор, или расширение (⚠️ `pg_ivm` — сторонняя разработка, проверь зрелость).
- Расписание — `pg_cron` или фоновая задача .NET.

### Event sourcing — когда?

Если SoT — поток событий (Marten на PostgreSQL, EventStoreDB/Kurrent), проекции — естественная часть системы (inline / async daemon). Это оправдано для доменов с аудитом и временными запросами («какой была цена на момент заказа»). Для типичного CRUD-проекта агентства — избыточно; outbox + проекции дают 80% пользы.

## Практика

### Ступень 2: materialized view через EF Core миграцию

```csharp
migrationBuilder.Sql("""
    CREATE MATERIALIZED VIEW daily_sales AS
    SELECT tenant_id, date_trunc('day', created_at) AS day, count(*) AS orders, sum(total) AS revenue
    FROM orders WHERE status <> 'Cancelled'
    GROUP BY tenant_id, date_trunc('day', created_at);
    CREATE UNIQUE INDEX ux_daily_sales ON daily_sales (tenant_id, day);
    """);

// Маппинг только для чтения
b.Entity<DailySales>().ToView("daily_sales").HasKey(x => new { x.TenantId, x.Day });

// Refresh по расписанию (Hangfire / TickerQ / BackgroundService)
await db.Database.ExecuteSqlRawAsync("REFRESH MATERIALIZED VIEW CONCURRENTLY daily_sales", ct);
```

### Ступень 4: асинхронная проекция с версией

```sql
CREATE TABLE order_summaries (
    tenant_id uuid NOT NULL,
    order_id uuid NOT NULL,
    customer_name text NOT NULL,
    status text NOT NULL,
    total numeric(12,2) NOT NULL,
    paid_at timestamptz,
    version bigint NOT NULL,           -- версия агрегата из события
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, order_id)
);
```

```csharp
public async Task Apply(ProjectionDb db, OrderEvent e, CancellationToken ct)
{
    // upsert, применяющий только более новую версию — идемпотентно и устойчиво к перестановкам
    await db.Database.ExecuteSqlInterpolatedAsync($"""
        INSERT INTO order_summaries (tenant_id, order_id, customer_name, status, total, paid_at, version, updated_at)
        VALUES ({e.TenantId}, {e.OrderId}, {e.CustomerName}, {e.Status}, {e.Total}, {e.PaidAt}, {e.Version}, now())
        ON CONFLICT (tenant_id, order_id) DO UPDATE SET
            status = EXCLUDED.status, total = EXCLUDED.total, paid_at = EXCLUDED.paid_at,
            version = EXCLUDED.version, updated_at = now()
        WHERE order_summaries.version < EXCLUDED.version
        """, ct);
}
```

Это работает, если событие несёт **полное состояние** нужных полей (event-carried state transfer). Если события дельтовые (`+1 позиция`) — нужен строгий порядок и inbox.

### Метрика lag

```csharp
var meter = new Meter("DataLab.Projector");
var lag = meter.CreateHistogram<double>("projection.lag", unit: "s");
// при применении:
lag.Record((DateTime.UtcNow - e.OccurredAt).TotalSeconds,
    new KeyValuePair<string, object?>("projection", "order_summaries"));
```

Алерт: p99 lag > SLO из consistency matrix (урок 3).

### Rebuild без даунтайма

1. Создать `order_summaries_v2`, новый consumer group `projector-orders-v2`.
2. Заполнить snapshot из SoT (`INSERT ... SELECT` с версией агрегата), запомнить позицию потока.
3. Догнать поток с этой позиции (идемпотентный upsert съест перекрытие).
4. Когда lag v2 ≈ lag v1 — переключить чтение (feature flag), удалить v1.

## Грабли

> [!warning] Проекция, которую нельзя пересобрать
> Kafka с retention 7 дней и нет snapshot-процедуры → баг в проекторе навсегда портит read model. Rebuild-процедура — часть Definition of Done проекции.

> [!warning] Чтение своей записи из асинхронной проекции
> Пользователь создал заказ — в списке пусто. Решения из урока 3: merge на клиенте, чтение карточки из модели записи, ожидание версии.

> [!warning] REFRESH без CONCURRENTLY в рабочее время
> Блокирует все SELECT из view на минуты.

> [!warning] Логика домена в проекторе
> Проектор начинает «решать» (пересчитывать скидки) — теперь бизнес-правило живёт в двух местах. Проекция только **отображает** факты.

> [!warning] Проекция как SoT
> Другой сервис начинает писать в read model или принимать по ней решения с деньгами. Read model всегда производная — см. [[Caching Patterns — архитектура и согласованность]]: те же правила, что для кэша.

## 💡 Архитектор-угол

Для каждой проекции в design doc: **источник, ступень лестницы, допустимый lag, ключ идемпотентности, процедура rebuild, владелец, метрика**. На ревью задавай вопрос «как мы пересоберём это, если проектор месяц писал неправильное поле?» — отсутствие ответа означает, что проекция фактически стала SoT. Начинай со ступени 0–1 и поднимайся только при измеренной проблеме — каждая ступень вверх добавляет отставание и операционку.

## Самопроверка

> [!question]- Обязателен ли event sourcing или отдельная БД для CQRS?
> Нет. CQRS — разделение моделей команд и запросов; можно в одной БД и одном контексте. Event sourcing — отдельное решение о SoT.

> [!question]- Чем materialized view отличается от summary-таблицы, обновляемой в транзакции?
> MV пересчитывается целиком по `REFRESH` и отстаёт до следующего обновления; summary-таблица обновляется инкрементально вместе с данными и всегда актуальна, но требует кода и создаёт конкуренцию за строку.

> [!question]- Как сделать проекцию устойчивой к повторам и перестановкам?
> Событие несёт версию агрегата и полное состояние полей; upsert применяется только при `version` больше текущей. Для дельт — inbox и строгий порядок по ключу.

> [!question]- Опиши rebuild проекции без даунтайма.
> Новая версия таблицы и consumer group; snapshot из SoT с запоминанием позиции; догон потока идемпотентным upsert; переключение чтения флагом; удаление старой версии.

> [!question]- Какие метрики нужны проекции?
> Lag по времени и позиции, ошибки и DLQ, throughput, время последнего успешно применённого события.

## Задание

- [ ] Добавить `daily_sales` как materialized view с concurrent refresh каждые 5 минут.
- [ ] Реализовать в `DataLab.Projector` проекцию `order_summaries` из событий урока 7 с версионным upsert и метрикой lag.
- [ ] Перевести `GET /orders` (список) на `order_summaries`, карточку оставить на модели записи; проверить read-your-writes.
- [ ] Отрепетировать rebuild `order_summaries_v2` с добавленным полем без остановки чтения.
- [ ] В `docs/data-design.md` раздел **8. Read models**: таблица проекций (источник, ступень, lag, rebuild, владелец).
