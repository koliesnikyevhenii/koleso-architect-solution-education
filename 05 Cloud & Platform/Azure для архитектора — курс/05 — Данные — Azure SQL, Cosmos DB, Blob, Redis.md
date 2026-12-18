[[04 — Networking — VNet integration, private endpoints, Front Door, WAF|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Integration — Service Bus, Event Grid, Functions, Container Apps]]

# Урок 5 — Данные: Azure SQL, Cosmos DB, Blob, Redis

> [!summary] Коротко
> Для Umbraco-проекта выбор хранилищ почти предопределён: **Azure SQL** (БД CMS), **Blob Storage** (media, Data Protection keys), **Redis** (кэш). Архитектурная работа — в деталях: какая модель покупки SQL (DTU / vCore / serverless / Hyperscale), какая избыточность (LRS/ZRS/GRS), как подключаться без паролей, и что делать с Redis, раз **Azure Cache for Redis уходит на пенсию** в пользу **Azure Managed Redis**. Cosmos DB — для задач, которые в SQL не лезут (глобальная запись, огромный key-value, событийные проекции), а не «потому что NoSQL модно».

## Цель

Уметь обосновать выбор SKU и уровня избыточности для каждого хранилища SiteHub, подключить все хранилища через managed identity и знать AWS-аналоги, чтобы переносить решения между облаками.

## Термины

- **DTU / vCore** — две модели покупки Azure SQL: «пакет» CPU+IO+память vs явные vCPU и память.
- **Serverless (Azure SQL)** — vCore с автоскейлом и auto-pause; платишь за vCore-секунды.
- **Hyperscale** — архитектура с отделённым хранилищем (page servers), до ~128 ТБ ⚠️, быстрые бэкапы и реплики.
- **Elastic pool** — общий пул ресурсов для многих БД (типично для агентства: много маленьких сайтов).
- **Zone redundancy** — реплики в разных availability zones одного региона.
- **Failover group** — гео-реплика + общий listener endpoint для переключения региона.
- **RU/s (Cosmos DB)** — Request Units в секунду, валюта пропускной способности.
- **Partition key** — ключ распределения данных в Cosmos DB; самый важный выбор.
- **Access tier (Blob)** — Hot / Cool / Cold / Archive.
- **Azure Managed Redis (AMR)** — новое Redis-предложение на базе Redis Enterprise; замена Azure Cache for Redis.

## Теория

### Карта хранилищ и AWS-аналогов

| Задача SiteHub | Azure | AWS-аналог | Комментарий |
|---|---|---|---|
| БД Umbraco | Azure SQL Database | RDS for SQL Server / Aurora (PostgreSQL — Umbraco его не поддерживает официально ⚠️) | Umbraco = SQL Server или SQLite |
| Media | Blob Storage | S3 | Через `Umbraco.StorageProviders.AzureBlob` |
| Data Protection keys | Blob + Key Vault (wrap) | S3 + KMS | Общие ключи для всех инстансов |
| Кэш / output cache | Azure Managed Redis | ElastiCache / MemoryDB | Сессии, distributed cache, SignalR backplane |
| Глобальный key-value / профили | Cosmos DB | DynamoDB | Только если есть реальная причина |

### Azure SQL: модель покупки — решение, а не дефолт

```mermaid
flowchart TD
    A[Нагрузка SiteHub] --> B{Предсказуемая<br/>24/7?}
    B -- да --> C{Нужен >4 ТБ<br/>или быстрые реплики?}
    C -- да --> H[Hyperscale]
    C -- нет --> GP[vCore General Purpose<br/>provisioned]
    B -- нет, пики/простои --> S[vCore Serverless<br/>auto-pause для dev/stage]
    A --> M{Много мелких БД<br/>одного клиента/агентства?}
    M -- да --> EP[Elastic pool]
```

- **Prod публичного Umbraco**: General Purpose provisioned, zone-redundant (если регион поддерживает). Umbraco читает в основном из своего кэша (NuCache / HybridCache в v15+), поэтому БД нагружена записью из backoffice и холодным стартом, а не каждым запросом.
- **Dev / staging**: Serverless с auto-pause — экономия 60–80%, но первый запрос после паузы ждёт ~1 мин ⚠️. Для Umbraco это означает долгий старт после ночи — приемлемо для dev, плохо для staging, где QA проверяет утром.
- **Агентство с 30 сайтами**: elastic pool вместо 30 отдельных БД — платишь за суммарный пик, а не за сумму пиков.
- **Business Critical** — локальные SSD, readable secondary, In-Memory OLTP. Для CMS почти никогда не нужен.

### Избыточность и DR

| Уровень | Что защищает | RPO / RTO (ориентир ⚠️) |
|---|---|---|
| Zone-redundant SQL | Отказ одной зоны | RPO 0, RTO секунды |
| Auto backups + PITR (7–35 дней) | Ошибочный DELETE, порча данных | RPO ≤ 5–10 мин, RTO часы |
| Geo-replication / failover group | Отказ региона | RPO ~5 с, RTO минуты–час |
| Blob: LRS → ZRS → GZRS | Диск → зона → регион | GZRS — асинхронная гео-копия |

Для Umbraco DR — это **тройка**, которая должна переключаться вместе: SQL failover group + media в GZRS (или RA-GZRS) + второй App Service в паре регионов. Media без БД (или БД без media) = битые картинки.

### Blob Storage

- Umbraco media через провайдер `Umbraco.StorageProviders.AzureBlob` (+ `.ImageSharp` для кэша ресайзов) ⚠️ сверь версию с Umbraco 17.
- Access tiers: media сайта — **Hot**; старые бэкапы/экспорты — **Cool/Cold** через lifecycle policy.
- **Аутентификация**: `DefaultAzureCredential` + роль `Storage Blob Data Contributor`; отключить shared key (`allowSharedKeyAccess: false`), если все клиенты умеют Entra ID.
- Публичный доступ к контейнеру медиа обычно не нужен: Umbraco отдаёт media через свой middleware, а CDN — через Front Door.

### Redis: что изменилось

> Факт (проверено 2026-12-18, retirement FAQ): создать **новый** Azure Cache for Redis Basic/Standard/Premium нельзя с **2026-04-01**; эти тиры уходят **2028-09-30**, Enterprise/Enterprise Flash — **2027-03-31**. Замена — **Azure Managed Redis** (тиры Memory Optimized / Balanced / Compute Optimized / Flash Optimized ⚠️).

Последствия для архитектора: в новых проектах — сразу AMR; в старых — запланировать миграцию (меняется hostname, порт 10000 вместо 6380 ⚠️, кластерная политика OSS vs Enterprise влияет на клиентов). Entra ID-аутентификация к Redis поддерживается — пароль не нужен.

### Cosmos DB — когда он оправдан

Cosmos DB имеет смысл, если: нужна multi-region write; объём key-value огромен и доступ по ключу; нужен change feed для проекций. Для SiteHub кандидаты: хранилище **сабмитов форм** с TTL или **история диалогов «Спроси сайт»** (partition key = `sessionId`). Модели: provisioned RU/s, autoscale, serverless (для низкого трафика). Главная ошибка — partition key с низкой кардинальностью (`siteId` при одном сайте = горячая партиция).

## Практика

Подключение без паролей (`Program.cs`, Umbraco 17 / .NET 10):

```csharp
using Azure.Identity;
using Microsoft.AspNetCore.DataProtection;

var builder = WebApplication.CreateBuilder(args);
var credential = new DefaultAzureCredential(new DefaultAzureCredentialOptions
{
    ManagedIdentityClientId = builder.Configuration["Azure:UserAssignedClientId"] // user-assigned MI
});

// Data Protection: общие ключи для admin + public инстансов
builder.Services.AddDataProtection()
    .SetApplicationName("sitehub")
    .PersistKeysToAzureBlobStorage(
        new Uri(builder.Configuration["DataProtection:BlobUri"]!), credential)  // .../dp/keys.xml
    .ProtectKeysWithAzureKeyVault(
        new Uri(builder.Configuration["DataProtection:KeyUri"]!), credential);

// Redis (Azure Managed Redis) с Entra ID через Microsoft.Azure.StackExchangeRedis
var redisOptions = await ConfigurationOptions
    .Parse(builder.Configuration["Redis:Endpoint"]!) // sitehub.westeurope.redis.azure.net:10000 ⚠️
    .ConfigureForAzureWithTokenCredentialAsync(credential);
builder.Services.AddStackExchangeRedisCache(o => o.ConfigurationOptions = redisOptions);
builder.Services.AddStackExchangeRedisOutputCache(o => o.ConfigurationOptions = redisOptions);

builder.CreateUmbracoBuilder()
    .AddBackOffice().AddWebsite().AddComposers()
    .AddAzureBlobMediaFileSystem()   // Umbraco.StorageProviders.AzureBlob ⚠️ имя метода
    .Build();
```

Строка подключения SQL без пароля:

```json
"ConnectionStrings": {
  "umbracoDbDSN": "Server=tcp:sitehub-sql.database.windows.net,1433;Database=sitehub;Authentication=Active Directory Default;Encrypt=True;",
  "umbracoDbDSN_ProviderName": "Microsoft.Data.SqlClient"
}
```

```sql
-- выполнить от Entra-админа сервера
CREATE USER [sitehub-mi] FROM EXTERNAL PROVIDER;
ALTER ROLE db_datareader ADD MEMBER [sitehub-mi];
ALTER ROLE db_datawriter ADD MEMBER [sitehub-mi];
ALTER ROLE db_ddladmin  ADD MEMBER [sitehub-mi]; -- Umbraco делает миграции схемы при апгрейде
```

Bicep — storage с ZRS и выключенным shared key:

```bicep
resource st 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'sthubmedia${uniqueString(resourceGroup().id)}'
  location: location
  sku: { name: 'Standard_ZRS' }
  kind: 'StorageV2'
  properties: {
    allowSharedKeyAccess: false
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    publicNetworkAccess: 'Disabled'   // доступ только через private endpoint (урок 4)
  }
}
```

## Грабли

> [!warning] Serverless SQL + Umbraco scheduled publishing
> Auto-pause «усыпляет» БД, а Umbraco на `SCHEDULINGPUBLISHER` периодически ходит в неё (scheduled publishing, health checks) и будит — экономии нет, или наоборот: БД спит, а запланированная публикация срабатывает с задержкой. Проверяй, что именно держит БД.

> [!warning] Data Protection ключи в файловой системе
> Без общего хранилища ключей каждый инстанс генерирует свои → после scale-out или swap слота пользователи разлогиниваются, формы с antiforgery падают. Это частая «загадочная» ошибка у Umbraco в App Service.

> [!warning] `db_ddladmin` забыли
> Managed identity с одними read/write ролями: сайт работает до первого апгрейда Umbraco, затем миграция падает. Либо давай `db_ddladmin`, либо проводи апгрейд отдельной identity из CI.

> [!warning] Миграция Redis — это смена endpoint и клиента
> AMR в кластерном режиме по умолчанию ⚠️; старые клиенты/скрипты с `KEYS *` или мульти-key операциями по разным слотам ломаются. Тестируй до deadline, а не в сентябре 2028.

## 💡 Архитектор-угол

Для каждого хранилища в ADR фиксируй четыре строки: **SKU и почему**, **избыточность (RPO/RTO)**, **аутентификация (какая identity, какая роль)**, **сетевой доступ (private endpoint?)**. Это превращает «у нас Azure SQL» в проверяемое решение. Для агентства с десятками Umbraco-клиентов главный рычаг стоимости — elastic pool и serverless для непрод-окружений, а главный риск — отсутствие отработанного restore: PITR есть по умолчанию, но процедуры восстановления Umbraco (БД + media + перестроение Examine-индексов) обычно нет ни у кого.

## Самопроверка

> [!question]- Почему для dev/stage Umbraco serverless SQL может не сэкономить?
> Umbraco в роли SCHEDULINGPUBLISHER периодически ходит в БД и не даёт ей уйти в auto-pause; а если даёт — холодный старт ~минута мешает QA. Нужно мерить реальную активность.

> [!question]- Что должно переключаться вместе при региональном DR для Umbraco?
> БД (failover group), media (GZRS/копия), App Service во втором регионе и Data Protection keys. Плюс перестройка Examine-индексов на новых инстансах.

> [!question]- Почему новый проект нельзя строить на Azure Cache for Redis Standard?
> С 2026-04-01 новые Basic/Standard/Premium создать нельзя, а сами тиры выводятся 2028-09-30. Новый проект — сразу Azure Managed Redis.

> [!question]- Когда Cosmos DB оправдан в SiteHub?
> Для данных с доступом по ключу, большим объёмом, TTL и/или multi-region write — например, история диалогов «Спроси сайт» с partition key `sessionId`. Не для контента CMS.

> [!question]- Зачем отключать `allowSharedKeyAccess` у storage?
> Account key — «root-пароль» ко всему аккаунту без аудита по identity. Без него доступ только через Entra ID + RBAC, который логируется и отзывается точечно.

## Задание

- [ ] Bicep: Azure SQL (General Purpose, serverless для dev), storage ZRS без shared key, Azure Managed Redis; всё — с `publicNetworkAccess: Disabled` и private endpoints из урока 4.
- [ ] Перевести SiteHub на `Authentication=Active Directory Default`, media — в Blob, Data Protection — в Blob + Key Vault; доказать: swap слота не разлогинивает редактора.
- [ ] Включить output cache в Redis для публичного сайта; замерить p95 главной страницы до/после.
- [ ] Записать в `docs/adr/0003-data-stores.md` таблицу «SKU / RPO-RTO / identity / сеть» для каждого хранилища.
