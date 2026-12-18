[[02 — App Service глубоко|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Networking — VNet integration, private endpoints, Front Door, WAF]]

# Урок 3 — Entra ID, managed identity, workload identity federation

> [!summary] Коротко
> Цель архитектора в Azure — **ноль долгоживущих секретов**. Приложения в Azure получают токены через **managed identity** (секрет хранит и ротирует платформа), внешние workload'ы (GitHub Actions, Kubernetes, другой облачный провайдер) — через **workload identity federation**: Entra ID доверяет их OIDC-токену и выдаёт свой. Доступ выдаётся **role assignment** на минимальный scope, причём отдельно для control plane (управлять ресурсом) и data plane (читать данные). Key Vault остаётся для того, что нельзя заменить identity: сторонние API-ключи, сертификаты.

## Цель

Понимать модель identity в Azure (app registration, service principal, managed identity), уметь перевести SiteHub на keyless-доступ к SQL, Blob, Service Bus, Key Vault и Foundry, и настроить деплой из CI без client secret.

## Термины

- **Entra ID** (бывш. Azure AD) — IdP и каталог tenant'а.
- **App registration** — глобальное определение приложения (client ID, redirect URIs, credentials).
- **Service principal (enterprise app)** — экземпляр приложения в конкретном tenant; именно ему выдаются роли.
- **Managed identity (MI)** — service principal, жизненным циклом и credential которого управляет Azure. **System-assigned** — 1:1 с ресурсом; **user-assigned (UAMI)** — отдельный ресурс, можно повесить на несколько.
- **Federated identity credential (FIC)** — правило доверия: «токен от issuer X с subject Y и audience Z = этот app/UAMI».
- **Role assignment** — principal + role + scope.
- **PIM** — Privileged Identity Management: роли «по запросу» на время (JIT) для людей.
- **Conditional Access** — политики входа (MFA, устройство, локация) для людей и (с Workload ID Premium ⚠️) для workload'ов.

## Теория

### Как приложение получает токен без секрета

```mermaid
sequenceDiagram
    participant App as SiteHub (App Service)
    participant IMDS as Локальный identity endpoint<br/>(IDENTITY_ENDPOINT)
    participant Entra as Entra ID
    participant SQL as Azure SQL
    App->>IMDS: токен для https://database.windows.net/
    IMDS->>Entra: (платформа подтверждает identity ресурса)
    Entra-->>IMDS: access token (≈1 ч, кэшируется)
    IMDS-->>App: access token
    App->>SQL: TDS + access token
    SQL->>SQL: проверка: есть ли contained user для MI
```

Код никогда не видит credential — только токен с коротким сроком жизни. `DefaultAzureCredential` (`Azure.Identity`) перебирает источники: env vars → workload identity → managed identity → Visual Studio / Azure CLI / azd (для локальной разработки).

### System-assigned vs user-assigned

| | System-assigned | User-assigned |
|---|---|---|
| Жизненный цикл | Удаляется с ресурсом | Отдельный ресурс |
| Слоты App Service | У каждого слота **своя** MI | Одна UAMI на prod и staging |
| Роли до создания app | Нельзя (principal ещё не существует) | Можно — IaC проще, нет гонки |
| Федерация (FIC) | Нет | Да — UAMI может доверять GitHub/K8s |
| Когда | Простой случай, один ресурс | Слоты, несколько apps, CI, AKS |

Для SiteHub: **UAMI `id-sitehub-web`** на admin, public и staging-слот — иначе после swap staging-identity, которой выдали роли «для теста», оказывается в production.

### Control plane vs data plane

| Нужно | Роль (data plane) | Scope |
|---|---|---|
| Читать/писать media | `Storage Blob Data Contributor` | контейнер `media` |
| Data Protection keys (blob) | `Storage Blob Data Contributor` | контейнер `dataprotection` |
| Обёртка ключей DP | `Key Vault Crypto User` | ключ / vault (RBAC-модель vault) |
| Секреты Key Vault | `Key Vault Secrets User` | vault |
| Отправка в очередь | `Azure Service Bus Data Sender` | очередь |
| Чтение очереди (Function) | `Azure Service Bus Data Receiver` | очередь |
| Вызов моделей Foundry / Azure OpenAI | `Cognitive Services OpenAI User` ⚠️ (или новые роли Foundry `Azure AI User`) | ресурс Foundry |
| Запросы к AI Search | `Search Index Data Reader` | сервис/индекс |
| Azure SQL | не Azure RBAC, а **contained user** в БД + `db_datareader/db_datawriter/db_ddladmin` | база |

Правило: роли на **самый узкий scope**, где это поддерживается; `Owner`/`Contributor` для приложений не выдаются никогда.

### Workload identity federation

```mermaid
sequenceDiagram
    participant GH as GitHub Actions job
    participant GHO as token.actions.githubusercontent.com
    participant Entra as Entra ID
    participant ARM as Azure Resource Manager
    GH->>GHO: запрос OIDC-токена (permissions: id-token: write)
    GHO-->>GH: JWT: iss, sub=repo:org/sitehub:environment:prod, aud=api://AzureADTokenExchange
    GH->>Entra: client_credentials + client_assertion=JWT
    Entra->>Entra: найти FIC с совпадающими iss/sub/aud
    Entra-->>GH: access token Azure (≈1 ч)
    GH->>ARM: деплой
```

- **subject** — главный контроль безопасности. `repo:org/sitehub:environment:prod` + GitHub Environment с required reviewers = «деплоить в прод может только job из этого репо, прошедший approval». `repo:org/sitehub:ref:refs/heads/main` — слабее (любой workflow в main).
- Есть **flexible federated identity credentials** — сопоставление по выражению (например, по любой ветке) ⚠️ (preview на момент проверки — уточни).
- Та же механика: AKS workload identity (ServiceAccount → UAMI), Terraform Cloud, Bitbucket Pipelines (⚠️ Atlassian в 2024 писал, что токены Bitbucket не подходят для Azure login; см. [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|CI/CD-курс]], урок 3).

## Практика

Bicep: UAMI, роли, федерация для GitHub:

```bicep
resource uami 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-sitehub-web-${env}'
  location: location
}

// mediaContainer — ресурс Microsoft.Storage/storageAccounts/blobServices/containers из урока 5
var blobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
resource mediaRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(mediaContainer.id, uami.id, blobDataContributor)
  scope: mediaContainer
  properties: {
    principalId: uami.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', blobDataContributor)
  }
}

resource deployer 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-sitehub-deployer-${env}'
  location: location
}

resource ghFic 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: deployer
  name: 'github-${env}'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    subject: 'repo:my-org/sitehub:environment:${env}'
    audiences: [ 'api://AzureADTokenExchange' ]
  }
}
```

(GUID роли `Storage Blob Data Contributor` — встроенный, но проверь через `az role definition list --name "Storage Blob Data Contributor" --query [].name`.)

Код: один credential на всё приложение, явный client ID UAMI:

```csharp
using Azure.Identity;
using Azure.Storage.Blobs;
using Azure.Messaging.ServiceBus;
using Microsoft.Extensions.Azure;

var uamiClientId = builder.Configuration["AZURE_CLIENT_ID"];   // client ID UAMI
TokenCredential credential = builder.Environment.IsDevelopment()
    ? new DefaultAzureCredential()                              // az login / VS локально
    : new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(uamiClientId));

builder.Services.AddAzureClients(clients =>
{
    clients.UseCredential(credential);
    clients.AddBlobServiceClient(new Uri(builder.Configuration["Storage:BlobEndpoint"]!));
    clients.AddServiceBusClientWithNamespace(builder.Configuration["ServiceBus:Namespace"]!); // sb-sitehub.servicebus.windows.net
});

builder.Configuration.AddAzureKeyVault(
    new Uri(builder.Configuration["KeyVault:Uri"]!), credential);   // Azure.Extensions.AspNetCore.Configuration.Secrets
```

В production явно выбирай `ManagedIdentityCredential`: `DefaultAzureCredential` перебирает цепочку, что медленнее на старте и может «случайно» взять не ту identity. (Конструктор `ManagedIdentityCredential(ManagedIdentityId)` — Azure.Identity 1.13+ ⚠️.)

Azure SQL без пароля:

```text
Server=tcp:sql-sitehub-dev.database.windows.net,1433;Database=sitehub;
Authentication=Active Directory Managed Identity;User Id=<client-id-UAMI>;Encrypt=True;
```

```sql
-- выполнить от Entra-админа сервера
CREATE USER [id-sitehub-web-dev] FROM EXTERNAL PROVIDER;
ALTER ROLE db_datareader ADD MEMBER [id-sitehub-web-dev];
ALTER ROLE db_datawriter ADD MEMBER [id-sitehub-web-dev];
ALTER ROLE db_ddladmin  ADD MEMBER [id-sitehub-web-dev];  -- Umbraco мигрирует схему при апгрейде
```

GitHub Actions — логин без секрета:

```yaml
permissions:
  id-token: write
  contents: read
jobs:
  deploy:
    environment: prod
    runs-on: ubuntu-latest
    steps:
      - uses: azure/login@v2
        with:
          client-id: ${{ vars.AZURE_CLIENT_ID }}      # client ID UAMI deployer — не секрет
          tenant-id: ${{ vars.AZURE_TENANT_ID }}
          subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}
      - run: az webapp deploy -g rg-sitehub-prod-weu -n app-sitehub-public-prod --slot staging --src-path site.zip
```

## Грабли

> [!warning] System-assigned MI и слоты
> У staging-слота своя system-assigned MI. Роли выдали только production → после swap новая версия в production работает под identity без ролей и падает на Blob/SQL. Используй UAMI.

> [!warning] Роль выдана, но доступ «не работает»
> Role assignments распространяются до ~10 минут, а токен с прошлыми claims кэшируется. Плюс Key Vault может быть в старой модели access policies, а не RBAC. Проверь модель vault и подожди перед отладкой кода.

> [!warning] Слишком широкий subject федерации
> `repo:org/sitehub:*` через flexible FIC или subject по ветке `main` позволяет любому workflow деплоить в прод. Привязывай прод к GitHub Environment с approval.

> [!warning] `db_owner` для приложения
> Удобно для миграций Umbraco, но любая SQL-инъекция становится полным контролем БД. Раздели: runtime — reader/writer (+ ddladmin при необходимости апгрейда), миграции — отдельной identity в pipeline.

> [!warning] Секреты «на всякий случай» в app settings
> Если в app settings лежит `AccountKey=` — keyless не случился. Отключи shared key access на storage (`allowSharedKeyAccess: false`) и local auth на Service Bus (`disableLocalAuth: true`) — это делает правильный путь единственным.

## 💡 Архитектор-угол

Keyless — это не только безопасность, это **операционная экономия**: нет ротации секретов, нет инцидентов «истёк client secret в пятницу вечером», нет секретов в CI. Архитектурное правило для SiteHub и всех клиентских проектов: «Секрет допускается только для внешней системы, не поддерживающей OIDC; он лежит в Key Vault, имеет владельца и дату ротации». Внедряй через **Azure Policy** (deny storage с shared key, deny Service Bus с local auth) — тогда правило держится без ревью. Для людей — PIM: никаких постоянных Owner, роль по запросу на 4 часа.

## Самопроверка

> [!question]- Чем service principal отличается от managed identity?
> Managed identity — это service principal, credential которого создаёт и ротирует Azure, и который привязан к ресурсу (system-assigned) или существует как отдельный ресурс (user-assigned). Обычный SP требует секрет/сертификат или федерацию, которыми управляешь ты.

> [!question]- Почему для App Service со слотами лучше user-assigned identity?
> У каждого слота своя system-assigned MI; после swap production-код может оказаться под identity без нужных ролей. UAMI одна на оба слота и создаётся до app, что упрощает IaC.

> [!question]- Что проверяет Entra ID при workload identity federation?
> Подпись токена по JWKS issuer'а, совпадение `iss`, `sub` и `aud` с federated identity credential, срок действия токена.

> [!question]- Почему Contributor на storage account не даёт читать blob через Entra-токен?
> Contributor — control-plane роль (управление ресурсом). Доступ к данным через Entra требует data-plane роли `Storage Blob Data *`.

> [!question]- Как дать приложению доступ к Azure SQL без пароля?
> Включить Entra-админа на сервере, создать contained user `FROM EXTERNAL PROVIDER` для MI, выдать роли БД, использовать `Authentication=Active Directory Managed Identity` в строке подключения.

## Задание

- [ ] Перевести SiteHub на UAMI `id-sitehub-web`: Blob (media + DP), Key Vault, Service Bus, SQL — без единого пароля/ключа в app settings.
- [ ] Отключить shared key на storage и local auth на Service Bus; убедиться, что приложение работает.
- [ ] Создать UAMI `id-sitehub-deployer` с FIC для GitHub Environment `dev` и `prod`; переключить деплой на `azure/login` без секрета.
- [ ] Составить матрицу «identity → роль → scope» для SiteHub (пойдёт в ADR урока 9).
- [ ] Бонус: Azure Policy «Storage accounts should prevent shared key access» в режиме Deny на RG лаборатории.
