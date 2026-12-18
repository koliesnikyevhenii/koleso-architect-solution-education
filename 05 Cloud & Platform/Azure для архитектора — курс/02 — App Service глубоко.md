[[01 — Mapping AWS ↔ Azure для архитектора|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Entra ID, managed identity, workload identity federation]]

# Урок 2 — App Service глубоко

> [!summary] Коротко
> App Service — это **App Service Plan** (набор одинаковых VM-инстансов с ценой за час) и **web apps**, которые на этих инстансах крутятся. Scale up = мощнее инстанс, scale out = больше инстансов; все apps плана масштабируются вместе. **Deployment slots** дают staging-копию с warm-up и swap без простоя. Umbraco в scale-out требует отдельной архитектуры: backoffice (`SCHEDULINGPUBLISHER`) отдельно от публичных `SUBSCRIBER`-инстансов, локальный temp, правильная Examine directory factory, media в Blob, общие Data Protection keys. С Umbraco 17 можно load-balance и сам backoffice — но это отдельная история с SignalR и кэшами.

## Цель

Выбирать план и топологию App Service под нагрузку и бюджет, проектировать безопасный деплой через слоты и правильно настраивать Umbraco для нескольких инстансов.

## Термины

- **SKU плана** — Free/Basic/Standard/Premium v3 (Pv3), Premium v4 (Pv4) ⚠️, Isolated v2 (ASE). Слоты и autoscale — со Standard.
- **Scale up / scale out** — сменить размер инстанса / число инстансов.
- **Autoscale / automatic scaling** — по правилам Azure Monitor (CPU, очередь) или платформенный «automatic scaling» по HTTP-нагрузке (Premium) ⚠️.
- **ARR affinity** — sticky cookie, привязывающая клиента к инстансу.
- **Deployment slot** — отдельный app в том же плане; **slot setting** — настройка, «приклеенная» к слоту и не переезжающая при swap.
- **Swap with preview** — двухфазный swap: применить настройки целевого слота, прогреть, потом переключить.
- **Health check** — путь, который платформа пингует; нездоровый инстанс исключается из балансировки и со временем заменяется.
- **Server role (Umbraco)** — `SchedulingPublisher` / `Subscriber` / `Single`.

## Теория

### План — единица стоимости и масштаба

```mermaid
flowchart TB
    subgraph PLAN1[Plan asp-sitehub-admin · P0v3 · 1 инстанс]
      ADM[sitehub-admin<br/>Umbraco backoffice]
    end
    subgraph PLAN2[Plan asp-sitehub-public · P1v3 · 2–6 инстансов]
      PUB[sitehub-public]
      STG[sitehub-public/staging slot]
    end
    LB[Встроенный балансировщик<br/>front-ends App Service] --> PUB
    PUB --- SQL[(Azure SQL)]
    ADM --- SQL
```

- Все apps плана получают **все** инстансы плана. Если в плане 3 инстанса и 5 сайтов — каждый сайт на 3 инстансах. Тяжёлый сайт «шумит» на соседей → разделяй планы по профилю нагрузки и по клиентам с SLA.
- Слоты живут **в том же плане** и потребляют его CPU/RAM. Прогрев staging-слота под нагрузкой — реальная нагрузка на прод-инстансы.
- Windows vs Linux: Umbraco работает на обоих; Linux дешевле, но часть агентских инструментов (Kudu-расширения, некоторые плагины) рассчитана на Windows. Решение фиксируй в ADR.

### Выбор SKU — ориентиры

| Профиль | Ориентир | Почему |
|---|---|---|
| Маленький маркетинговый сайт | B1/S1 или P0v3, 1 инстанс | Нет SLA-требований к zone redundancy |
| Сайт клиента с SLA 99.9%+ | P1v3 ×2+ в разных AZ (zone redundant ⚠️ мин. число инстансов) | Нужны слоты, autoscale, AZ |
| Backoffice Umbraco | P0v3/P1v3 ×1, scale **up** | До v17 — только один инстанс |
| Высокая нагрузка + жёсткая изоляция сети | Isolated v2 (ASE v3) | Дорого; обычно хватает Premium + private endpoints |

Цены и доступность Pv4 в регионе — проверять в калькуляторе ⚠️.

### Слоты и swap

Что происходит при swap `staging → production`:

1. К инстансам staging применяются **slot settings** production (строки подключения, флаги, помеченные как slot setting).
2. Приложение в staging перезапускается и **прогревается**: платформа шлёт запросы на `/` (или на пути из `applicationInitialization` / настройки `WEBSITE_SWAP_WARMUP_PING_PATH`) ⚠️.
3. Когда все инстансы ответили, переключаются маршруты. Старый production оказывается в staging — **мгновенный откат = обратный swap**.

Какие настройки делать slot setting: всё, что отличается между окружениями (имя БД staging, ключи телеметрии, `UMBRACO__CMS__...` для роли). Какие **не** делать: то, что должно «ехать» с кодом.

> Для Umbraco: staging-слот и production используют **одну и ту же БД** (иначе swap бессмысленен), значит миграции схемы должны быть обратно совместимыми (expand → migrate → contract), а uSync-импорт — идемпотентным.

### Umbraco на нескольких инстансах

Классическая (и до v17 единственная поддерживаемая на App Service) схема из документации Umbraco:

| Настройка | Backoffice app | Public app |
|---|---|---|
| Server role | `SchedulingPublisher` (явно) | `Subscriber` (явно) |
| `Umbraco:CMS:Global:MainDomLock` | `FileSystemMainDomLock` | `FileSystemMainDomLock` |
| `Umbraco:CMS:Hosting:LocalTempStorageLocation` | `EnvironmentTemp` | `EnvironmentTemp` |
| `Umbraco:CMS:Search:Examine:LuceneDirectoryFactory` | `SyncedTempFileSystemDirectoryFactory` | `TempFileSystemDirectoryFactory` |
| Масштаб | 1 инстанс, scale up | scale out 2+ |
| Media | Azure Blob (общая) | Azure Blob |
| Data Protection keys | общие (Blob + Key Vault) | общие |

Почему так:
- **Temp локально** (`EnvironmentTemp`) — общий диск `D:\home` / `/home` у App Service сетевой; Lucene-индексы и кэши на нём — медленно и с блокировками между инстансами.
- **Examine**: у subscriber индекс строится локально из БД; у backoffice — синхронизируется с основным хранилищем, чтобы пережить перезапуск.
- **MainDom** — гарантирует один «главный» процесс Umbraco на инстанс при overlapped recycle; слоты и swap делают это критичным (известны жалобы на `Cannot acquire MainDom` под нагрузкой → `SqlMainDomLock` как вариант, проверяй для своей версии ⚠️).
- **Media в Blob** — иначе файл, загруженный на один инстанс, не виден на другом (пакет `Umbraco.StorageProviders.AzureBlob`).
- **Data Protection** — antiforgery/auth cookies, зашифрованные на одном инстансе, должны расшифровываться на другом.

**Umbraco 17+: load-balanced backoffice.** Теперь можно держать несколько инстансов backoffice. Цена: нужен SignalR-backplane (Redis/SQL Server со sticky sessions — то есть ARR affinity включён) **или** Azure SignalR Service (stateless), согласованные repository caches (isolated cache option), общие Data Protection keys. Для большинства агентских сайтов один backoffice-инстанс по-прежнему проще и дешевле; LB backoffice оправдан при десятках одновременных редакторов или требовании HA для редакции.

### Health check

`Health check path` (например `/healthz`) — платформа пингует каждый инстанс; если он отвечает не-2xx определённое время, его выводят из балансировки и (при ≥2 инстансах) перезапускают/заменяют. Не включай в health check зависимости, которые общие для всех инстансов (SQL): если SQL лёг — все инстансы «больны», и платформа начнёт их перезапускать, ухудшая ситуацию (та же логика, что и readiness vs breaker в [[06 — Circuit Breaker]]).

## Практика

`Program.cs` Umbraco с health checks и общими Data Protection keys:

```csharp
using Azure.Identity;

var builder = WebApplication.CreateBuilder(args);
var credential = new DefaultAzureCredential();

builder.Services.AddDataProtection()
    .SetApplicationName("sitehub")                       // одинаково на admin и public
    .PersistKeysToAzureBlobStorage(
        new Uri(builder.Configuration["DataProtection:BlobUri"]!), credential)
    .ProtectKeysWithAzureKeyVault(
        new Uri(builder.Configuration["DataProtection:KeyUri"]!), credential);
// пакеты: Azure.Extensions.AspNetCore.DataProtection.Blobs / .Keys

builder.Services.AddHealthChecks()
    .AddCheck("self", () => HealthCheckResult.Healthy());   // только liveness процесса

builder.CreateUmbracoBuilder()
    .AddBackOffice()
    .AddWebsite()
    .AddComposers()
    .AddAzureBlobMediaFileSystem()                        // Umbraco.StorageProviders.AzureBlob
    .Build();

var app = builder.Build();
await app.BootUmbracoAsync();
app.MapHealthChecks("/healthz");
app.UseUmbraco()
    .WithMiddleware(u => { u.UseBackOffice(); u.UseWebsite(); })
    .WithEndpoints(u => { u.UseBackOfficeEndpoints(); u.UseWebsiteEndpoints(); });
await app.RunAsync();
```

Явная серверная роль (иначе Umbraco выбирает её по таблице регистраций серверов, что в autoscale непредсказуемо):

```csharp
public sealed class SchedulingPublisherRoleAccessor : IServerRoleAccessor
{
    public ServerRole CurrentServerRole => ServerRole.SchedulingPublisher;
}

public sealed class SubscriberRoleAccessor : IServerRoleAccessor
{
    public ServerRole CurrentServerRole => ServerRole.Subscriber;
}

public sealed class ServerRoleComposer : IComposer
{
    public void Compose(IUmbracoBuilder builder)
    {
        var isAdmin = builder.Config["SITEHUB_ROLE"] == "admin";   // slot setting / app setting
        if (isAdmin) builder.SetServerRegistrar<SchedulingPublisherRoleAccessor>();
        else builder.SetServerRegistrar<SubscriberRoleAccessor>();
    }
}
```

(⚠️ Имена `IServerRoleAccessor` / `SetServerRegistrar` — по документации Umbraco 10–13 («Setting Explicit Server Roles»); сверь с docs.umbraco.com для своей версии.)

Bicep: план, app, staging-слот, slot settings, health check:

```bicep
resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'asp-sitehub-public-${env}'
  location: location
  sku: { name: 'P1v3', capacity: 2 }
  kind: 'linux'
  properties: { reserved: true, zoneRedundant: env == 'prod' }
}

resource web 'Microsoft.Web/sites@2023-12-01' = {
  name: 'app-sitehub-public-${env}'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    clientAffinityEnabled: false          // для SUBSCRIBER sticky не нужен
    siteConfig: {
      linuxFxVersion: 'DOTNETCORE|10.0'
      healthCheckPath: '/healthz'
      alwaysOn: true
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      appSettings: [
        { name: 'Umbraco__CMS__Global__MainDomLock', value: 'FileSystemMainDomLock' }
        { name: 'Umbraco__CMS__Hosting__LocalTempStorageLocation', value: 'EnvironmentTemp' }
        { name: 'Umbraco__CMS__Search__Examine__LuceneDirectoryFactory', value: 'TempFileSystemDirectoryFactory' }
        { name: 'WEBSITE_SWAP_WARMUP_PING_PATH', value: '/healthz' }
        { name: 'WEBSITE_SWAP_WARMUP_PING_STATUSES', value: '200' }
      ]
    }
  }
}

resource staging 'Microsoft.Web/sites/slots@2023-12-01' = {
  parent: web
  name: 'staging'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: { serverFarmId: plan.id }
}

resource sticky 'Microsoft.Web/sites/config@2023-12-01' = {
  parent: web
  name: 'slotConfigNames'
  properties: { appSettingNames: [ 'SITEHUB_ROLE', 'APPLICATIONINSIGHTS_CONNECTION_STRING' ] }
}
```

Деплой и swap:

```bash
az webapp deploy -g rg-sitehub-dev-weu -n app-sitehub-public-dev --slot staging --src-path site.zip --type zip
az webapp deployment slot swap -g rg-sitehub-dev-weu -n app-sitehub-public-dev \
  --slot staging --target-slot production --action preview   # фаза 1
# smoke-тесты на staging-hostname
az webapp deployment slot swap -g rg-sitehub-dev-weu -n app-sitehub-public-dev \
  --slot staging --target-slot production --action swap      # фаза 2
```

## Грабли

> [!warning] Scale out backoffice до v17
> Два инстанса backoffice на старых версиях = рассинхрон кэшей, дубли scheduled publishing, сломанные сессии. До v17 backoffice — один инстанс, только scale up.

> [!warning] Health check, зависящий от SQL
> При падении SQL платформа считает все инстансы больными и начинает их перезапускать. В health check — только состояние процесса; зависимости — в отдельный `/healthz/ready` для мониторинга.

> [!warning] Слот на общем плане под нагрузкой
> Прогрев staging (запуск Umbraco, построение индексов) ест CPU прод-инстансов. Swap в пике трафика = деградация. Делай swap в тихое время или увеличивай план на время релиза.

> [!warning] ARR affinity по умолчанию включён
> Для stateless публичного сайта он мешает равномерной балансировке и маскирует проблемы с Data Protection. Выключай для `SUBSCRIBER`; включай только для backoffice с SignalR backplane.

> [!warning] Деплой «прямо в production» при наличии слота
> Наличие слота ничего не даёт, если pipeline деплоит в production напрямую. Правило: деплой только в staging, в production — только swap.

## 💡 Архитектор-угол

App Service — недооценённая платформа: для монолита Umbraco/ASP.NET Core она даёт 80% того, что даёт Kubernetes (rolling, autoscale, health, слоты, managed identity), при 20% операционной сложности. Архитектор должен уметь **аргументированно не переезжать в AKS**: «у нас 30 клиентских сайтов, 2 DevOps-инженера, нет микросервисов → App Service + слоты + Front Door». И наоборот — признать момент, когда нужны Container Apps/AKS: много сервисов, sidecars, event-driven scale to zero. Фиксируй критерии перехода в ADR заранее.

## Самопроверка

> [!question]- Что масштабируется при scale out плана с тремя web apps?
> Все три: каждый app запускается на каждом инстансе плана. Масштаб — свойство плана, не app.

> [!question]- Что такое slot setting и зачем он нужен при swap?
> Настройка, привязанная к слоту и не переезжающая при swap. Нужна для значений, которые отличаются по окружению (роль сервера, ключи телеметрии, staging-БД), чтобы после swap production получил production-значения.

> [!question]- Почему Umbraco на App Service требует `LocalTempStorageLocation = EnvironmentTemp`?
> Общий диск App Service — сетевое хранилище; temp-файлы и Lucene-индексы на нём медленные и вызывают блокировки между инстансами. `EnvironmentTemp` переносит их на локальный диск инстанса.

> [!question]- Какие условия нужны для load-balanced backoffice в Umbraco 17?
> SignalR backplane (Redis/SQL со sticky sessions) или Azure SignalR Service, общие Data Protection keys, согласованные repository caches (isolated cache), общая media-хранилка и БД.

> [!question]- Как сделать мгновенный откат после неудачного релиза через слоты?
> Повторный swap: предыдущая версия после swap осталась в staging-слоте и прогрета — обратный swap возвращает её в production.

> [!question]- Почему миграции БД при слотах должны быть обратно совместимыми?
> Оба слота работают на одной БД; во время swap и при откате старая версия кода должна работать с новой схемой (expand → migrate → contract).

## Задание

- [ ] Развернуть в лаборатории два плана: `asp-sitehub-admin` (1 инстанс) и `asp-sitehub-public` (2 инстанса) + staging-слот у public.
- [ ] Настроить Umbraco-ключи из таблицы, явные server roles, media в Blob, Data Protection в Blob + Key Vault.
- [ ] Включить `/healthz`, выключить ARR affinity у public; проверить через `az webapp list-instances`, что запросы распределяются.
- [ ] Сделать два релиза через swap with preview, один — с намеренной ошибкой на старте (staging не прогревается) и убедиться, что swap не прошёл.
- [ ] Записать в ADR: Windows vs Linux, SKU, почему backoffice один (или почему LB backoffice на v17).
