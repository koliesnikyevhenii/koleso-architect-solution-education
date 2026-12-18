[[05 — Storage — S3, EBS, EFS|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Интеграция — SQS, SNS, EventBridge, Step Functions, Kinesis]]

# Урок 6 — Базы данных: RDS, Aurora, DynamoDB, ElastiCache

> [!summary] Коротко
> AWS предлагает «purpose-built databases»: реляционные (**RDS** — managed PostgreSQL/MySQL/SQL Server/…; **Aurora** — переписанное хранилище AWS с PostgreSQL/MySQL-совместимостью), key-value/документные (**DynamoDB** — serverless, однозначные мс на любом масштабе), кэш (**ElastiCache** Valkey/Redis OSS/Memcached), поиск (**OpenSearch**), графы, временные ряды. Выбор определяется **паттернами доступа**, а не модой. Для .NET + EF Core дефолт — **Aurora PostgreSQL**; DynamoDB — когда паттерны известны заранее и нужен масштаб без администрирования; ElastiCache — для снижения нагрузки и задержки чтения.

**SAA-домены:** 2 (Multi-AZ, реплики), 3 (выбор БД, кэш), 4 (Serverless v2, reserved). **⏱️ 4 ч**

## Цель

- Объяснить разницу RDS Multi-AZ, read replicas и Aurora replicas/Global Database.
- Подключить OrderApi к Aurora PostgreSQL безопасно (Secrets Manager / IAM auth, RDS Proxy).
- Спроектировать таблицу DynamoDB под заданные access patterns (single-table design, GSI).
- Выбрать стратегию кэширования (cache-aside, write-through, TTL).

## Термины

- **Multi-AZ (instance)** — синхронная standby-реплика в другой AZ, не обслуживает чтение, failover ~1–2 мин.
- **Multi-AZ DB cluster** (RDS PG/MySQL) — writer + 2 readable standby, failover быстрее ⚠️ (обычно < 35 с).
- **Read replica** — асинхронная копия для чтения, может быть в другом регионе, может быть повышена (promote).
- **Aurora cluster volume** — общее хранилище: 6 копий в 3 AZ, автоматический рост до 128 ТиБ ⚠️.
- **Aurora Replica** — до 15 реплик чтения на общем томе, lag обычно < 100 мс, failover ~30 с.
- **Aurora Serverless v2** — мощность в ACU, масштабируется шагами по 0.5 ACU; может масштабироваться до 0 ACU (auto-pause) ⚠️ проверь поддержку для своей версии.
- **Aurora Global Database** — межрегиональная репликация на уровне хранилища, lag < 1 с, RPO ~1 с, managed failover.
- **RDS Proxy** — пул соединений перед RDS/Aurora, ускоряет failover, обязателен для Lambda.
- **DynamoDB**: partition key (PK), sort key (SK), **GSI/LSI**, capacity modes (on-demand / provisioned + auto scaling), **Streams**, TTL, transactions, **Global Tables**, **DAX** (кэш).

## Теория

### Дерево выбора

```mermaid
flowchart TD
    A[Данные] --> B{Сложные запросы, JOIN,<br/>ACID через сущности,<br/>EF Core?}
    B -- да --> C{Нужны >5 реплик, быстрый failover,<br/>межрегион < 1 c, рост хранилища?}
    C -- да --> AUR[Aurora PostgreSQL]
    C -- нет --> RDS[RDS PostgreSQL<br/>или SQL Server при legacy]
    B -- нет --> D{Известные access patterns,<br/>key-value, огромный масштаб,<br/>serverless?}
    D -- да --> DDB[DynamoDB]
    D -- нет --> E{Полнотекст/векторный поиск?}
    E -- да --> OS[OpenSearch / Aurora pgvector]
    A --> F{Горячее чтение,<br/>сессии, rate limit?} --> EC[ElastiCache Valkey]
```

### RDS vs Aurora

| | RDS PostgreSQL | Aurora PostgreSQL |
|---|---|---|
| Хранилище | EBS, задаётся размер | общий распределённый том, растёт сам |
| Реплики чтения | до 15 ⚠️, асинхронная репликация движком | до 15, на общем томе, lag мс |
| Failover | Multi-AZ: 1–2 мин | ~30 с (быстрее с RDS Proxy) |
| Межрегион | cross-region read replica (минуты lag) | Global Database (< 1 с) |
| Backtrack / clone | нет / snapshot restore | быстрые clone (copy-on-write); backtrack только MySQL |
| Цена | дешевле на малых нагрузках | дороже инстанс, I/O — standard или **I/O-Optimized** |
| Serverless | нет | Serverless v2 |

**SQL Server на RDS** — для legacy Umbraco/.NET Framework-проектов: лицензия включена (License Included) или BYOL на EC2; дорого. Миграция на PostgreSQL — отдельный проект (у Umbraco 14+ официально поддерживаются SQL Server и SQLite ⚠️ — проверь статус PostgreSQL-провайдера, прежде чем предлагать Umbraco на Aurora PG).

### DynamoDB — мыслить запросами

Схему проектируют **от access patterns**. Для OrderFlow:

| Access pattern | Ключ |
|---|---|
| Получить заказ по id | PK=`ORDER#<id>`, SK=`META` |
| Позиции заказа | PK=`ORDER#<id>`, SK begins_with `ITEM#` |
| Заказы клиента за период | GSI1: PK=`CUST#<id>`, SK=`<createdAt>` |
| Заказы в статусе «ожидает оплаты» | GSI2 (sparse): PK=`STATUS#PENDING`, SK=`<createdAt>` ⚠️ горячий ключ — шардировать суффиксом |

Правила: равномерное распределение PK (горячий раздел ограничен ~3 000 RCU / 1 000 WCU), **conditional writes** для оптимистичной блокировки и идемпотентности, **TTL** для автоудаления, **Streams** → Lambda для CDC/outbox. On-demand — для непредсказуемой нагрузки и старта; provisioned + auto scaling — для стабильной (дешевле).

### Кэширование

- **Cache-aside (lazy loading)** — читаем кэш, промах → БД → кладём с TTL. Дефолт.
- **Write-through** — пишем в БД и сразу в кэш: свежие данные, но кэшируем лишнее.
- **TTL + jitter** — против одновременного истечения (cache stampede).
- ElastiCache **Valkey** — open-source форк Redis, AWS продвигает как дефолт и дешевле Redis OSS ⚠️; **Serverless** вариант без управления нодами. Для Lambda/DynamoDB-специфики — **DAX** (прозрачный кэш DynamoDB, микросекунды).
- В .NET 9+ — **`HybridCache`** (L1 in-memory + L2 distributed, защита от stampede) поверх `IDistributedCache` на Redis/Valkey.

## Практика

EF Core + Aurora с паролем из Secrets Manager (через ECS `secrets` → env) и read/write разделением:

```csharp
builder.Services.AddDbContextPool<OrdersDb>(o =>
    o.UseNpgsql(builder.Configuration.GetConnectionString("Orders"), npg =>
        npg.EnableRetryOnFailure(maxRetryCount: 5, maxRetryDelay: TimeSpan.FromSeconds(5), errorCodesToAdd: null)));

// read-only контекст на reader endpoint кластера (…cluster-ro-…)
builder.Services.AddDbContextPool<OrdersReadDb>(o =>
    o.UseNpgsql(builder.Configuration.GetConnectionString("OrdersReader"))
     .UseQueryTrackingBehavior(QueryTrackingBehavior.NoTracking));
```

IAM database authentication (без пароля, токен на 15 мин):

```csharp
using Amazon.RDS.Util;
using Npgsql;

var dsb = new NpgsqlDataSourceBuilder($"Host={host};Port=5432;Database=orders;Username=orderapi;SSL Mode=Require");
dsb.UsePeriodicPasswordProvider(async (_, ct) =>
    RDSAuthTokenGenerator.GenerateAuthToken(host, 5432, "orderapi"),   // ⚠️ в SDK v4 может быть async-версия
    successRefreshInterval: TimeSpan.FromMinutes(10),
    failureRefreshInterval: TimeSpan.FromSeconds(10));
await using var dataSource = dsb.Build();
builder.Services.AddDbContextPool<OrdersDb>(o => o.UseNpgsql(dataSource));
```

DynamoDB — идемпотентная запись по `Idempotency-Key` (conditional put):

```csharp
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;

try
{
    await ddb.PutItemAsync(new PutItemRequest
    {
        TableName = "orderflow-idempotency",
        Item = new()
        {
            ["PK"] = new AttributeValue($"IDEMP#{key}"),
            ["OrderId"] = new AttributeValue(orderId.ToString()),
            ["ExpiresAt"] = new AttributeValue { N = DateTimeOffset.UtcNow.AddDays(1).ToUnixTimeSeconds().ToString() }
        },
        ConditionExpression = "attribute_not_exists(PK)"
    }, ct);
}
catch (ConditionalCheckFailedException)
{
    // повтор: вернуть ранее созданный заказ — см. [[Idempotency]]
}
```

HybridCache поверх Valkey:

```csharp
builder.Services.AddStackExchangeRedisCache(o => o.Configuration = builder.Configuration["Cache:Endpoint"]); // TLS: ",ssl=true"
builder.Services.AddHybridCache(o => o.DefaultEntryOptions = new() { Expiration = TimeSpan.FromMinutes(5) });

app.MapGet("/products/{id:int}", async (int id, HybridCache cache, OrdersReadDb db, CancellationToken ct) =>
    await cache.GetOrCreateAsync($"product:{id}",
        async t => await db.Products.FindAsync([id], t), cancellationToken: ct));
```

## Грабли

> [!warning] Lambda → RDS без Proxy
> Сотни конкурентных Lambda открывают сотни соединений и исчерпывают `max_connections`. RDS Proxy (или Aurora Data API для простых запросов) — обязательно.

> [!warning] Чтение с реплики сразу после записи
> Асинхронная реплика отстаёт: пользователь создал заказ, обновил страницу — «заказа нет». Критичные read-your-writes — с writer.

> [!warning] DynamoDB «как SQL»
> `Scan` с фильтром по всей таблице — дорого и медленно. Нет access pattern под запрос — нужен GSI или другая БД.

> [!warning] Aurora I/O cost
> На Aurora Standard платишь за каждый I/O; при I/O-интенсивной нагрузке (> ~25 % счёта на I/O) выгоднее **I/O-Optimized** ⚠️ — проверь в Cost Explorer.

> [!warning] Кэш без инвалидации
> TTL 1 час на цене товара = клиент видит старую цену час. Определи допустимую несвежесть для каждой сущности.

## 💡 Архитектор-угол

Самая дорогая ошибка — выбрать DynamoDB «потому что serverless» для домена с ad-hoc отчётами и меняющимися запросами (или, наоборот, тащить реляционку туда, где нужен ключ-значение на миллионах RPS). Правило: **по умолчанию реляционная** (Aurora PostgreSQL — ещё и pgvector для RAG, что связывает с [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-треком]]), DynamoDB — для отдельных сервисов с чётко известными паттернами (идемпотентность, сессии, корзины, счётчики), кэш — как оптимизация с явной политикой свежести. Polyglot persistence окупается только при наличии команды, которая его эксплуатирует.

## Самопроверка

> [!question]- Чем Multi-AZ отличается от read replica в RDS?
> Multi-AZ — синхронная standby для HA, не обслуживает чтение (в инстансном варианте), автоматический failover. Read replica — асинхронная копия для масштабирования чтения, может быть в другом регионе, failover ручной (promote).

> [!question]- Глобальное приложение, нужно чтение с низкой задержкой в 3 регионах и RPO ≈ 1 с для реляционной БД. Решение?
> Aurora Global Database: primary регион + до 5 ⚠️ secondary с lag < 1 с; при катастрофе — managed failover/switchover.

> [!question]- Lambda-функции падают с «too many connections» к Aurora. Без переписывания кода?
> RDS Proxy — пулинг и мультиплексирование соединений; поменять endpoint в конфигурации.

> [!question]- Нагрузка на DynamoDB непредсказуема, новые продукт. Capacity mode?
> On-demand. Provisioned + auto scaling — когда профиль стабилен и предсказуем (дешевле).

> [!question]- Сократить нагрузку чтения на RDS для каталога товаров с минимальными изменениями?
> ElastiCache (cache-aside) — требует изменений в коде; read replicas — минимум изменений (другая строка подключения для чтения). На экзамене «без изменения кода» обычно = read replica или RDS Proxy, а не кэш.

## Задание

- [ ] Развернуть Aurora PostgreSQL Serverless v2 (min 0.5 ACU, лаба) в `database_subnets`, пароль — managed master password в Secrets Manager.
- [ ] Подключить OrderApi через EF Core, миграции применить отдельной ECS task (не при старте приложения).
- [ ] Создать DynamoDB-таблицу `orderflow-idempotency` с TTL и реализовать обработку `Idempotency-Key` в `POST /orders`.
- [ ] (Опционально) ElastiCache Serverless Valkey + `HybridCache` на `GET /orders/{id}`; замерить p95 до и после.
