[[00 — Оглавление|← Оглавление]] · [[00 — Оглавление|Оглавление]] · Следующий: [[02 — App Service глубоко]]

# Урок 1 — Mapping AWS ↔ Azure для архитектора

> [!summary] Коротко
> Большинство облачных сервисов AWS и Azure решают одни и те же задачи, но **модели управления, identity и сети устроены по-разному**. Наивный маппинг «S3 = Blob, Lambda = Functions» работает для 70% решений и ломается на оставшихся 30%: иерархия ресурсов (Management Group → Subscription → Resource Group vs Organization → OU → Account), identity (Entra ID как единый каталог vs IAM внутри аккаунта), сеть (VNet integration и private endpoints у PaaS vs ENI в VPC), и сам «центр тяжести» Azure — PaaS (App Service, Azure SQL), а не IaaS/контейнеры. Архитектор должен знать, **где аналогия честная, а где обманчивая**.

## Цель

Уметь переводить архитектуру из AWS-терминов в Azure и обратно, видеть различия, влияющие на дизайн (границы изоляции, IAM, сеть, стоимость), и объяснить клиенту, почему решение для Azure выглядит иначе, чем для AWS.

## Термины

- **Tenant (Entra ID tenant)** — каталог identity организации; над всеми подписками.
- **Management group** — контейнер подписок для политик и RBAC (≈ AWS OU).
- **Subscription** — граница биллинга, квот и части RBAC (≈ AWS account, но слабее как граница безопасности — identity общая на tenant).
- **Resource group** — логическая группа ресурсов с общим жизненным циклом; в AWS прямого аналога нет (ближе всего — тег + CloudFormation stack).
- **Azure RBAC** — role assignments (principal + role definition + scope); **Azure Policy** — deny/audit/modify правила (≈ SCP + AWS Config rules).
- **Landing zone** — подготовленная структура management groups/subscriptions/сети/политик (≈ AWS Control Tower).
- **Region pair / Availability Zone** — у Azure есть парные регионы для geo-репликации; AZ — как у AWS, но не во всех регионах и не у всех SKU.

## Теория

### Иерархия и границы изоляции

```mermaid
flowchart TB
    subgraph AZURE[Azure]
      T[Entra ID tenant] --> MG[Management groups]
      MG --> S1[Subscription: prod]
      MG --> S2[Subscription: non-prod]
      S1 --> RG1[RG sitehub-prod-weu]
      RG1 --> R1[App Service, SQL, ...]
    end
    subgraph AWS[AWS]
      O[Organization] --> OU[OUs]
      OU --> A1[Account: prod]
      OU --> A2[Account: non-prod]
      A1 --> R2[Ресурсы + IAM внутри аккаунта]
    end
```

Ключевое различие: в AWS **account — жёсткая граница**, внутри которой живёт свой IAM. В Azure identity одна на весь tenant, а subscription — граница биллинга/квот/RBAC-scope. Поэтому «отдельный аккаунт на окружение» в AWS переводится в «отдельная подписка на окружение» в Azure, но **плюс** аккуратный RBAC и Policy на уровне management group — иначе Owner на tenant-уровне видит всё.

### Таблица маппинга (с честностью аналогии)

| Задача | AWS | Azure | Аналогия |
|---|---|---|---|
| Identity людей | IAM Identity Center | Entra ID (+ PIM) | ⚠️ Entra — полноценный IdP, шире |
| Identity приложений | IAM role для EC2/ECS/Lambda | Managed identity | ✅ честная |
| CI без ключей | IAM OIDC provider + role | Federated credential на app/UAMI | ✅ честная |
| PaaS web hosting | Elastic Beanstalk / App Runner | **App Service** | ⚠️ App Service намного зрелее и центральнее |
| Контейнеры serverless | ECS Fargate / App Runner | **Container Apps** | ⚠️ ACA = K8s+KEDA+Dapr под капотом |
| Kubernetes | EKS | AKS | ✅ |
| FaaS | Lambda | Functions (Flex Consumption / Premium) | ⚠️ модели масштаба и cold start разные |
| Реляционная БД | RDS / Aurora | Azure SQL DB / Azure Database for PostgreSQL Flexible | ⚠️ Azure SQL = SQL Server PaaS, сильнее для .NET |
| NoSQL | DynamoDB | Cosmos DB | ⚠️ Cosmos мульти-API, RU-модель |
| Объекты | S3 | Blob Storage (в Storage Account) | ✅ + Storage Account как контейнер настроек |
| Кэш | ElastiCache | **Azure Managed Redis** | ✅ |
| Очередь | SQS | Service Bus queues (или Storage Queues) | ⚠️ Service Bus ближе к SQS+SNS FIFO с сессиями |
| Pub/sub события | EventBridge / SNS | Event Grid / Service Bus topics | ⚠️ |
| Оркестрация | Step Functions | Durable Functions / Logic Apps | ⚠️ Durable = код, не JSON |
| Сеть | VPC, subnets, SG | VNet, subnets, NSG | ✅ |
| Приватный доступ к PaaS | VPC endpoints / PrivateLink | **Private endpoints** (Private Link) | ✅ |
| Глобальный edge | CloudFront + WAF | **Front Door** + WAF | ✅ |
| L7 LB в сети | ALB | Application Gateway | ✅ |
| Секреты | Secrets Manager | Key Vault | ✅ |
| Наблюдаемость | CloudWatch + X-Ray | Azure Monitor (Log Analytics + App Insights) | ⚠️ KQL — сильнее CloudWatch Logs Insights |
| IaC | CloudFormation / CDK | **Bicep** / ARM | ✅ (Terraform — общий) |
| LLM платформа | Bedrock | **Microsoft Foundry** (Azure OpenAI + каталог моделей, включая Claude) | ⚠️ см. урок 7 |
| RAG retrieval | Bedrock Knowledge Bases / OpenSearch | Azure AI Search | ⚠️ |

### Где аналогия обманывает

1. **Identity.** В AWS «роль» — объект IAM в аккаунте. В Azure есть три разных сущности: **app registration** (определение приложения), **service principal** (его экземпляр в tenant) и **managed identity** (service principal, которым управляет Azure). Права выдаются **role assignment** на scope (MG / subscription / RG / ресурс). Плюс **data-plane RBAC**: чтобы читать blob, мало роли `Contributor` — нужна `Storage Blob Data Reader`. Это самая частая ошибка AWS-инженеров в Azure (урок 3).
2. **Сеть PaaS.** В AWS Lambda/ECS ты сам кладёшь в subnet. App Service по умолчанию живёт **вне твоей сети**: входящий трафик закрывается access restrictions или private endpoint, исходящий направляется в VNet через **VNet integration**. Две разные настройки на две стороны (урок 4).
3. **Resource group.** Удобная единица жизненного цикла (`az group delete` убирает всё), но **не граница безопасности** в той же степени, что AWS account.
4. **Ценообразование.** App Service платится за **план** (VM), а не за запросы — 5 сайтов на одном плане стоят как один. Это делает App Service очень выгодным для агентства с десятками небольших Umbraco-сайтов и сильно отличается от модели App Runner/Fargate.
5. **Регионы.** Не каждый сервис/SKU/модель есть в каждом регионе Azure. Для AI (урок 7) это главный ограничитель: модель может быть доступна в Sweden Central и East US 2, но не в West Europe. Проверяй **до** выбора региона.

### Как выбирать облако для клиента

| Фактор | Тянет к Azure | Тянет к AWS |
|---|---|---|
| Identity клиента | M365 / Entra ID, Windows AD | Нет MS-экосистемы |
| Стек | .NET + SQL Server + Umbraco | Контейнеры, polyglot |
| Команда | Опыт App Service | Опыт ECS/EKS, IAM |
| AI | Нужны модели OpenAI + Claude через один enterprise-контракт | Bedrock (Claude, Nova, Llama) |
| Рынок (Израиль) | Госсектор и банки — часто Azure (локальный регион Israel Central) ⚠️ | Стартапы и продукт — в основном AWS (регион Tel Aviv `il-central-1`) |

## Практика

Посмотри на свою текущую подписку глазами архитектора:

```bash
az login
az account list -o table                          # подписки в tenant
az account management-group list -o table         # есть ли MG (часто нет — это находка)
az group list --query "[].{name:name, loc:location, tags:tags}" -o table
az role assignment list --all --include-inherited \
  --query "[?roleDefinitionName=='Owner'].{who:principalName, scope:scope}" -o table
az policy assignment list -o table
```

Bicep-скелет для лаборатории (RG + теги, которые понадобятся для cost management в уроке 8):

```bicep
targetScope = 'subscription'

param env string = 'dev'
param location string = 'westeurope'

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-sitehub-${env}-weu'
  location: location
  tags: {
    app: 'sitehub'
    env: env
    owner: 'team-web'
    costCenter: 'agency-clients'
  }
}
```

```bash
az deployment sub create -l westeurope -f main.bicep -p env=dev
```

## Грабли

> [!warning] «Мы же в отдельной подписке — значит изолированы»
> Owner на уровне tenant root / management group видит и меняет все подписки. Изоляция окружений в Azure = подписки **+** RBAC на правильном scope **+** Policy. Проверь, у кого есть Owner на корне.

> [!warning] Contributor не даёт доступа к данным
> `Contributor` управляет ресурсом (control plane), но не читает blob, не шлёт сообщения в Service Bus и не вызывает модель. Нужны data-plane роли (`Storage Blob Data Contributor`, `Azure Service Bus Data Sender`, `Cognitive Services OpenAI User`).

> [!warning] Регион выбран до проверки AI-моделей
> Сайт в West Europe, а нужная модель — только в Sweden Central. Межрегиональный вызов — латентность и вопросы data residency. Проверяй доступность моделей и AI Search SKU в регионе до старта.

> [!warning] Слепой перенос Lambda-first дизайна
> То, что в AWS естественно делается на Lambda + API Gateway, в Azure для .NET-команды часто проще и дешевле на App Service + WebJobs/Functions на том же плане. Не копируй архитектуру — копируй требования.

## 💡 Архитектор-угол

Для агентства, которое ведёт десятки клиентских Umbraco-сайтов, Azure — естественная «домашняя» платформа (App Service + Azure SQL + Blob), а AWS — то, что требует рынок и работодатель. Ценный навык архитектора — **держать одну логическую архитектуру и две физические реализации**. Пиши ADR с колонкой «AWS-вариант / Azure-вариант» и явными отличиями (identity, сеть, цена). Это же основа для мульти-облачного разговора с клиентом: не «мы умеем всё», а «вот trade-offs для вашего случая».

## Самопроверка

> [!question]- Чем Azure subscription отличается от AWS account как граница изоляции?
> AWS account содержит собственный IAM и является жёсткой границей. Subscription в Azure — граница биллинга, квот и RBAC-scope, но identity (Entra ID tenant) общая; привилегированные роли на уровне MG/tenant видят все подписки.

> [!question]- Что нужно, чтобы App Service читал blob без ключа?
> Managed identity у App Service + role assignment data-plane роли `Storage Blob Data Reader` (или Contributor) на storage account/контейнер + `DefaultAzureCredential`/`ManagedIdentityCredential` в коде.

> [!question]- Почему App Service часто дешевле для агентства, чем Fargate/App Runner?
> Оплата за план (набор VM), а на одном плане можно разместить несколько web apps. Много маленьких сайтов делят одни инстансы.

> [!question]- Какой аналог AWS VPC endpoint в Azure и в чём отличие для App Service?
> Private endpoint (Private Link). Для App Service входящий приватный доступ — private endpoint самого app, а исходящий в VNet — отдельная настройка VNet integration.

> [!question]- Почему регион надо выбирать с оглядкой на AI?
> Модели Foundry/Azure OpenAI и SKU AI Search доступны не во всех регионах; межрегиональные вызовы добавляют латентность и проблемы data residency.

## Задание

- [ ] Нарисовать (mermaid или Excalidraw) текущий проект команды в Azure: подписки, RG, App Service Plans, БД, storage. Отметить, что сейчас на ключах/строках подключения.
- [ ] Создать подписку/RG для лаборатории SiteHub через Bicep-скелет выше; завести теги `app/env/owner/costCenter`.
- [ ] Заполнить таблицу «SiteHub в AWS vs в Azure» (10 строк) — она пойдёт в ADR урока 9.
- [ ] Проверить, какие модели Foundry и SKU AI Search доступны в выбранном регионе; записать вывод.
