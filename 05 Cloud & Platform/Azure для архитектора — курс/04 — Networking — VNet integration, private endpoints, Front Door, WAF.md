[[03 — Entra ID, managed identity, workload identity federation|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Данные — Azure SQL, Cosmos DB, Blob, Redis]]

# Урок 4 — Networking: VNet integration, private endpoints, Front Door, App Gateway / WAF

> [!summary] Коротко
> У PaaS в Azure **две независимые сетевые стороны**. **Входящая**: кто может достучаться до App Service — закрывается access restrictions, private endpoint или Front Door Private Link. **Исходящая**: куда App Service ходит — VNet integration направляет трафик в твою VNet, где SQL, Storage, Redis и Service Bus доступны только через **private endpoints** с private DNS. Перед всем этим — **Front Door** (глобальный edge, CDN, TLS, WAF) для публичного сайта или **Application Gateway** (региональный L7 в VNet) для внутренних сценариев. Половина сетевых инцидентов в Azure — это DNS private endpoints.

## Цель

Спроектировать для SiteHub сеть, в которой публичный сайт доступен только через Front Door + WAF, backoffice — только из доверенных сетей/через Entra, а данные не имеют публичных endpoint'ов; понимать, как при этом не сломать деплой и диагностику.

## Термины

- **VNet integration (regional)** — исходящий трафик app идёт через делегированную подсеть VNet.
- **Private endpoint (PE)** — NIC с приватным IP для конкретного PaaS-ресурса (sub-resource: `blob`, `sqlServer`, `sites`, `namespace`…).
- **Private DNS zone** — `privatelink.*` зона, которая разрешает публичное имя ресурса в приватный IP внутри VNet.
- **Access restrictions** — IP/VNet/service tag-правила на входе App Service (отдельно для main site и SCM/Kudu).
- **Service tag** — именованный набор IP Azure-сервиса (`AzureFrontDoor.Backend`).
- **Front Door Standard/Premium** — глобальный L7 edge; Premium добавляет Private Link к origin и managed WAF rule sets/bot protection.
- **Application Gateway v2 + WAF** — региональный L7 LB внутри VNet.
- **WAF policy** — managed rule set (Default Rule Set на базе OWASP CRS) + custom rules + rate limiting; режимы Detection / Prevention.
- **NAT Gateway** — фиксированный исходящий IP (для allowlist у партнёров).

## Теория

### Целевая топология SiteHub

```mermaid
flowchart LR
    U[Посетитель] --> FD[Front Door Premium<br/>WAF: DRS + rate limit + bot]
    FD -- Private Link --> PEW[PE: sites<br/>app-sitehub-public]
    ED[Редактор] --> AGW[Entra auth / IP allowlist<br/>или App Gateway]
    AGW --> ADM[app-sitehub-admin]
    subgraph VNET[vnet-sitehub 10.20.0.0/16]
      subgraph SNI[snet-integration /26<br/>delegated Microsoft.Web]
      end
      subgraph SNPE[snet-pe /24]
        PESQL[PE sqlServer]
        PEBLOB[PE blob]
        PESB[PE namespace]
        PERED[PE redis]
        PEW
      end
      NAT[NAT Gateway]
    end
    PUB[app-sitehub-public] -. VNet integration .-> SNI
    ADM -. VNet integration .-> SNI
    SNI --> PESQL & PEBLOB & PESB & PERED
    SNI --> NAT --> EXT[Внешние API<br/>с allowlist]
    DNS[(Private DNS zones<br/>privatelink.*)] -. linked .-> VNET
```

### Входящая сторона — три уровня строгости

| Вариант | Как | Плюсы | Минусы |
|---|---|---|---|
| Access restrictions: service tag `AzureFrontDoor.Backend` + заголовок `X-Azure-FDID` = ID твоего профиля | Front Door Standard, публичный origin | Дёшево, просто | App остаётся публичным по IP; без проверки FDID пройдёт **чужой** Front Door |
| Front Door Premium + Private Link к app, public network access = Disabled | PE `sites`, одобрение подключения | App вообще не виден из интернета | Premium дороже; деплой/Kudu надо продумать |
| App Gateway + PE app (внутренний сценарий) | Всё внутри VNet | Полный контроль, интеграция с hub-spoke | Свой VNet-ресурс, платишь за инстансы |

Для backoffice Umbraco (`/umbraco`): отдельный app не выставляется через публичный Front Door endpoint; вход — по IP-allowlist офиса/VPN или через App Gateway/Front Door с отдельным маршрутом и **жёстким WAF + Entra ID login** для редакторов. На публичном домене путь `/umbraco` блокируется WAF custom rule.

### Исходящая сторона и DNS

VNet integration сама по себе **не делает** ресурсы приватными — она лишь даёт app маршрут в VNet. Чтобы `sql-sitehub.database.windows.net` разрешился в `10.20.1.4`, нужны:

1. Private endpoint для SQL в `snet-pe`.
2. Private DNS zone `privatelink.database.windows.net` с A-записью (создаётся автоматически через `privateDnsZoneGroups`).
3. Link этой зоны к VNet.
4. App использует DNS VNet (по умолчанию, если интеграция включена; кастомные DNS-серверы в hub — отдельная история с conditional forwarder на `168.63.129.16`).
5. Весь исходящий трафик идёт в VNet (`vnetRouteAllEnabled` / `outboundVnetRouting` ⚠️ имя свойства в новых API) — иначе публичные адреса уходят мимо NAT/firewall.

| Ресурс | Sub-resource PE | Private DNS zone |
|---|---|---|
| Azure SQL | `sqlServer` | `privatelink.database.windows.net` |
| Blob | `blob` | `privatelink.blob.core.windows.net` |
| Key Vault | `vault` | `privatelink.vaultcore.azure.net` |
| Service Bus | `namespace` | `privatelink.servicebus.windows.net` (Premium tier!) |
| Azure Managed Redis | `redisEnterprise` ⚠️ | `privatelink.redis.azure.net` ⚠️ |
| App Service (входящий) | `sites` | `privatelink.azurewebsites.net` |
| AI Search / Foundry | `searchService` / `account` | `privatelink.search.windows.net` / `privatelink.openai.azure.com`, `privatelink.cognitiveservices.azure.com` |

Важно: Service Bus private endpoints доступны только на **Premium** — это архитектурное решение на сотни долларов в месяц, а не галочка.

### Front Door vs Application Gateway

| | Front Door | Application Gateway |
|---|---|---|
| Масштаб | Глобальный anycast edge | Регион, внутри VNet |
| CDN/кэш | Да | Нет |
| Private origin | Premium + Private Link | Да (бэкенды в VNet) |
| WAF | Да (DRS, bot manager в Premium) | Да (CRS/DRS) |
| Типичный случай | Публичный сайт, multi-region, кэш статики | Внутренние приложения, hub-spoke, mTLS к бэкенду |

Для публичного Umbraco-сайта почти всегда — Front Door (кэш медиа и страниц для анонимных, TLS на edge, WAF). Помни: кэширование HTML Umbraco на edge требует правильных `Cache-Control` и инвалидации при публикации (purge через API по событию публикации — урок 6).

### WAF без самоубийства

- Начинай в **Detection** mode 1–2 недели, смотри логи (`AzureDiagnostics` / `FrontDoorWebApplicationFirewallLog`), добавляй **exclusions** (rich-text поля backoffice, JSON блоков Umbraco часто ловятся правилами SQLi/XSS), только потом Prevention.
- Rate limiting custom rule на `/umbraco/api/*`, формы и поиск.
- Geo-фильтр — только если это требование бизнеса, не «на всякий случай».

### Umbraco и прокси

За Front Door app видит `Host` origin'а, если не настроено иное. Нужно: Front Door передаёт оригинальный host (origin host header = пусто/оригинальный домен с кастомным доменом на app) **или** ASP.NET Core `ForwardedHeaders` с доверием к Front Door, и `Umbraco:CMS:WebRouting:UmbracoApplicationUrl` выставлен явно — иначе абсолютные ссылки, редиректы и письма идут на `*.azurewebsites.net`. Похожая история для AWS ALB (TLS терминируется на балансировщике, приложение видит HTTP — нужен `ForwardedHeaders` с `X-Forwarded-Proto`).

## Практика

Bicep: VNet integration + PE для SQL с DNS:

```bicep
resource vnet 'Microsoft.Network/virtualNetworks@2024-01-01' = {
  name: 'vnet-sitehub-${env}'
  location: location
  properties: {
    addressSpace: { addressPrefixes: [ '10.20.0.0/16' ] }
    subnets: [
      {
        name: 'snet-integration'
        properties: {
          addressPrefix: '10.20.0.0/26'
          delegations: [ { name: 'web', properties: { serviceName: 'Microsoft.Web/serverFarms' } } ]
          natGateway: { id: nat.id }
        }
      }
      { name: 'snet-pe', properties: { addressPrefix: '10.20.1.0/24' } }
    ]
  }
}

resource webVnet 'Microsoft.Web/sites/networkConfig@2023-12-01' = {
  parent: web
  name: 'virtualNetwork'
  properties: { subnetResourceId: '${vnet.id}/subnets/snet-integration', swiftSupported: true }
}

resource sqlPe 'Microsoft.Network/privateEndpoints@2024-01-01' = {
  name: 'pe-sql-sitehub-${env}'
  location: location
  properties: {
    subnet: { id: '${vnet.id}/subnets/snet-pe' }
    privateLinkServiceConnections: [ {
      name: 'sql'
      properties: { privateLinkServiceId: sqlServer.id, groupIds: [ 'sqlServer' ] }
    } ]
  }
}

resource sqlZone 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: 'privatelink${environment().suffixes.sqlServerHostname}'   // privatelink.database.windows.net
  location: 'global'
}
resource sqlZoneLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: sqlZone
  name: 'link-${vnet.name}'
  location: 'global'
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}
resource sqlZoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-01-01' = {
  parent: sqlPe
  name: 'default'
  properties: { privateDnsZoneConfigs: [ { name: 'sql', properties: { privateDnsZoneId: sqlZone.id } } ] }
}
```

После этого — `publicNetworkAccess: 'Disabled'` на SQL server. Диагностика DNS изнутри app (Kudu console / SSH):

```bash
nslookup sql-sitehub-dev.database.windows.net   # ожидаем 10.20.1.x, а не публичный IP
tcpping sql-sitehub-dev.database.windows.net:1433   # Windows Kudu; на Linux — nc -zv
```

ASP.NET Core за Front Door (вариант с forwarded headers):

```csharp
builder.Services.Configure<ForwardedHeadersOptions>(o =>
{
    o.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto | ForwardedHeaders.XForwardedHost;
    o.KnownNetworks.Clear(); o.KnownProxies.Clear();   // трафик всё равно только от FD (PE / access restrictions)
    o.AllowedHosts = ["www.sitehub.example"];          // защита от подмены Host
});

var app = builder.Build();
app.UseForwardedHeaders();

// Доп. защита для варианта без Private Link: принимать только свой Front Door
app.Use(async (ctx, next) =>
{
    var expected = app.Configuration["FrontDoor:Id"];
    if (!string.IsNullOrEmpty(expected) && ctx.Request.Headers["X-Azure-FDID"] != expected
        && !ctx.Request.Path.StartsWithSegments("/healthz"))
    { ctx.Response.StatusCode = 403; return; }
    await next();
});
```

(Лучше проверять FDID в access restrictions самого App Service — правило с `httpHeaders: { 'x-azure-fdid': [ id ] }` — тогда запрос не доходит до приложения.)

WAF custom rule — закрыть backoffice на публичном домене:

```bicep
customRules: {
  rules: [ {
    name: 'BlockUmbracoBackoffice'
    priority: 10
    ruleType: 'MatchRule'
    action: 'Block'
    matchConditions: [ {
      matchVariable: 'RequestUri'
      operator: 'Contains'
      matchValue: [ '/umbraco' ]
      transforms: [ 'Lowercase' ]
    } ]
  } ]
}
```

(⚠️ проверь, не используют ли публичные части сайта `/umbraco/api/...` или Delivery API `/umbraco/delivery/api` — их нужно исключить отдельным правилом выше по приоритету.)

## Грабли

> [!warning] PE создан, а трафик идёт публично
> Нет private DNS zone/link или DNS-сервер в hub не форвардит `privatelink.*`. Проверяй `nslookup` изнутри app, а не со своей машины.

> [!warning] Public network access выключили — деплой сломался
> Если SCM (Kudu) закрыт, GitHub-hosted runner не задеплоит zip. Варианты: оставить SCM с отдельными access restrictions (IP runner'ов нестабильны — плохо), self-hosted runner в VNet, или деплой через `WEBSITE_RUN_FROM_PACKAGE` с URL blob (app забирает пакет сам через VNet). Решай заранее.

> [!warning] Front Door без проверки `X-Azure-FDID`
> Service tag `AzureFrontDoor.Backend` пропускает трафик **любого** Front Door любого клиента Azure. Без проверки ID профиля злоумышленник обходит твой WAF через свой Front Door.

> [!warning] WAF сразу в Prevention
> Rich-text и JSON блоков Umbraco срабатывают на SQLi/XSS-правила → редакторы не могут сохранить страницу. Detection → exclusions → Prevention.

> [!warning] Service Bus Standard + «закроем сетью»
> Private endpoints для Service Bus — только Premium. На Standard остаются IP-правила/trusted services ⚠️ — заложи это в бюджет и ADR.

## 💡 Архитектор-угол

Сеть — то место, где решение «сделаем безопасно» превращается в **стоимость и операционную сложность**: Front Door Premium, Service Bus Premium, NAT Gateway, private DNS в hub-spoke, self-hosted runners. Архитектор предлагает клиенту **уровни**: «Baseline» (Front Door Standard + FDID + access restrictions + firewall rules на данных + MI), «Private» (Premium + PE везде + public access off), и показывает разницу в цене и рисках. Не каждому маркетинговому сайту нужен Private Link; банку или минздраву — нужен, и это фиксируется требованием, а не вкусом.

## Самопроверка

> [!question]- Чем VNet integration отличается от private endpoint для App Service?
> VNet integration — исходящий трафик app в VNet. Private endpoint app — входящий приватный доступ к app из VNet/Front Door Premium. Это независимые настройки разных направлений.

> [!question]- Почему private endpoint без private DNS zone не работает?
> Клиент продолжает разрешать публичное имя ресурса в публичный IP; трафик идёт мимо PE (и блокируется, если public access выключен). Private DNS zone `privatelink.*` даёт приватный IP внутри VNet.

> [!question]- Зачем проверять `X-Azure-FDID`, если уже разрешён только service tag Front Door?
> Service tag включает инфраструктуру всех Front Door всех клиентов; проверка ID профиля гарантирует, что трафик прошёл через твой Front Door и твой WAF.

> [!question]- Когда Application Gateway предпочтительнее Front Door?
> Внутренние приложения в VNet, hub-spoke с централизованным egress/ingress, требования к региональному L7 с mTLS к бэкенду, отсутствие необходимости в глобальном edge/CDN.

> [!question]- Как задеплоить в App Service с выключенным публичным доступом?
> Self-hosted runner в VNet, отдельные access restrictions для SCM, или run-from-package из blob по приватной сети; выбор фиксируется в ADR.

> [!question]- Почему WAF надо начинать в Detection mode для Umbraco?
> Контент backoffice (rich text, JSON блоков) часто совпадает с сигнатурами SQLi/XSS; нужны exclusions, иначе редакторы не смогут сохранять контент.

## Задание

- [ ] Развернуть VNet SiteHub с `snet-integration` и `snet-pe`, включить VNet integration у обоих apps.
- [ ] Private endpoints + DNS для SQL, Blob, Key Vault; выключить public access; проверить `nslookup` изнутри app.
- [ ] Front Door (Standard для лаборатории, Premium — описать в ADR) перед `sitehub-public`; access restrictions с service tag + FDID.
- [ ] WAF в Detection: прогнать сохранение страницы с rich text в backoffice через прокси, найти срабатывания, написать exclusions.
- [ ] Решить и записать, как деплоить при закрытом SCM; выбрать уровень «Baseline / Private» для SiteHub и обосновать стоимостью.
