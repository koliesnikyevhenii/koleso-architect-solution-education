[[00 — Оглавление|Оглавление]] · Следующий: [[02 — IAM глубоко]]

# Урок 1 — Карта AWS для .NET-архитектора и экзамен SAA

> [!summary] Коротко
> Из 200+ сервисов AWS архитектору приложений нужно глубоко знать ~30, понимать назначение ещё ~40 и уметь сказать «это не наш случай» про остальные. Экзамен SAA-C03 проверяет ровно этот навык: **выбрать подходящий сервис и конфигурацию под требования** — безопасность, устойчивость, производительность, стоимость. В этом уроке — карта сервисов с .NET/Azure-аналогиями, глобальная инфраструктура (регионы, AZ, edge), устройство экзамена и план подготовки, плюс безопасная настройка своего sandbox-аккаунта.

**SAA-домен:** все четыре (вводный). **⏱️ 2.5 ч**

## Цель

- Иметь в голове «карту метро» AWS: какие сервисы закрывают какие задачи и чем они заменяют знакомые тебе Azure/.NET-вещи.
- Понимать устройство экзамена: домены, веса, тип вопросов, как читать сценарий.
- Настроить учебный аккаунт так, чтобы не получить счёт на $400 и не утечь ключами.

## Термины

- **Region** — географическая зона (`eu-central-1` Франкфурт, `il-central-1` Тель-Авив). Данные не покидают регион, если ты сам их не перенёс.
- **Availability Zone (AZ)** — один или несколько изолированных ДЦ в регионе с независимым питанием и сетью; между AZ — низкая задержка (единицы мс). Обычно 3+ AZ на регион.
- **Local Zone / Wavelength / Outposts** — вынос части инфраструктуры ближе к пользователю / в сеть 5G / в свой ДЦ.
- **Edge location / PoP** — точки присутствия CloudFront, Route 53, Global Accelerator.
- **Shared Responsibility Model** — AWS отвечает за безопасность *облака* (железо, гипервизор), ты — за безопасность *в облаке* (данные, IAM, патчи ОС на EC2, конфигурация).
- **Control plane / data plane** — API управления (создать, изменить) vs обработка трафика. Data plane обычно устойчивее; DR-план не должен зависеть от control plane упавшего региона.
- **Root user** — владелец аккаунта по email; не используется для работы.

## Теория

### Карта сервисов для .NET-архитектора

| Задача | AWS (знать глубоко) | Азур-аналог | Урок |
|---|---|---|---|
| Идентичность и доступ | IAM, STS, IAM Identity Center, Organizations/SCP | Entra ID, RBAC, Management Groups/Azure Policy | 02, 14 |
| Сеть | VPC, subnets, SG/NACL, NAT GW, VPC endpoints, Transit Gateway, Route 53, CloudFront | VNet, NSG, NAT GW, Private Endpoint, vWAN, Azure DNS, Front Door | 03 |
| Compute | EC2 + ASG, ELB (ALB/NLB), ECS/Fargate, EKS, Lambda, App Runner | VM + VMSS, App Gateway/LB, Container Apps, AKS, Functions, App Service | 04, 08 |
| Storage | S3, EBS, EFS, FSx | Blob, Managed Disks, Azure Files | 05 |
| Данные | RDS, Aurora, DynamoDB, ElastiCache, OpenSearch | Azure SQL / PG Flexible, Cosmos DB, Azure Cache for Redis, AI Search | 06 |
| Интеграция | SQS, SNS, EventBridge, Step Functions, Kinesis, MSK | Service Bus queues/topics, Event Grid, Durable Functions/Logic Apps, Event Hubs | 07 |
| Наблюдаемость | CloudWatch (Logs, Metrics, Alarms, Application Signals), X-Ray, ADOT | Azure Monitor, App Insights | 09 |
| Безопасность | KMS, Secrets Manager, Parameter Store, WAF, Shield, GuardDuty, Security Hub, Inspector, Macie | Key Vault, WAF, DDoS Protection, Defender for Cloud | 10 |
| Стоимость | Cost Explorer, Budgets, CUR/Data Exports, Savings Plans, Compute Optimizer | Cost Management, Reservations, Savings Plan | 12 |
| IaC | CloudFormation, CDK, Terraform | ARM/Bicep, Terraform | 15 |
| AI | Bedrock, SageMaker AI, Q | Azure OpenAI/AI Foundry, Azure ML | 13 + Bedrock-трек |

Для агентства на Umbraco + Azure App Service ключевая разница: на AWS **нет одного «App Service»** — есть спектр от Elastic Beanstalk/App Runner (почти PaaS) до ECS Fargate (контейнеры без серверов) и EKS. Архитектор обязан выбирать сознательно (урок 04).

### Глобальная инфраструктура

```mermaid
flowchart TB
    subgraph R1[Region eu-central-1]
      direction LR
      AZa[AZ a] --- AZb[AZ b] --- AZc[AZ c]
    end
    subgraph R2[Region il-central-1]
      direction LR
      AZd[AZ a] --- AZe[AZ b] --- AZf[AZ c]
    end
    U[Пользователь] --> EDGE[Edge: CloudFront / Route 53 / Global Accelerator]
    EDGE --> R1
    EDGE -.failover.-> R2
    R1 <-. cross-region replication .-> R2
```

Правила выбора региона (частый вопрос экзамена): **compliance/резидентность данных → задержка до пользователей → доступность сервисов в регионе → цена** (цены различаются на 10–30 %; `us-east-1` обычно дешевле). Для израильских клиентов `il-central-1` даёт резидентность, но не все сервисы и не все модели Bedrock там есть — проверяй *AWS Regional Services List*.

Типы сервисов по «масштабу»: **глобальные** (IAM, Route 53, CloudFront, Organizations), **региональные** (S3-бакет живёт в регионе, хотя имя глобально уникально; SQS, DynamoDB, Lambda), **зональные** (EC2-инстанс, EBS-том, подсеть). Зональность — основа рассуждений об отказоустойчивости: EBS-том не переживёт потерю своей AZ без снапшота.

### Экзамен SAA-C03 (сверено 2026-12-18)

| Параметр | Значение |
|---|---|
| Код | **SAA-C03** (⚠️ сторонние сайты обсуждают C04 — официально не анонсировано на дату проверки) |
| Вопросов | 65 (50 scored + 15 unscored, не отличимы) |
| Время | 130 мин |
| Типы | multiple choice (1 из 4), multiple response (2+ из 5+) |
| Проходной балл | 720 из 1000, compensatory — проходить каждый домен отдельно не нужно |
| Цена | 150 USD |

| Домен | Вес | Ключевые темы | Уроки |
|---|---|---|---|
| 1. Design Secure Architectures | **30 %** | IAM, SCP, шифрование, VPC-безопасность, WAF/Shield, секреты | 02, 03, 10, 14 |
| 2. Design Resilient Architectures | **26 %** | Слабая связанность (SQS/SNS/EventBridge), multi-AZ, DR, ASG | 04, 07, 11 |
| 3. Design High-Performing Architectures | **24 %** | Выбор compute/storage/DB, кэширование, CloudFront, Kinesis | 04–08 |
| 4. Design Cost-Optimized Architectures | **20 %** | Классы S3, Spot/Savings Plans, правильный размер, NAT vs endpoints | 05, 12 |

### Как читать вопрос

Сценарий почти всегда содержит **ключевое требование-квалификатор**. Найди его — и половина вариантов отпадает:

| Фраза в вопросе | Что обычно означает |
|---|---|
| «LEAST operational overhead» | managed/serverless: Fargate, Lambda, Aurora Serverless, DynamoDB, S3 |
| «MOST cost-effective» | Spot, S3 IA/Glacier, Savings Plans, gateway endpoint вместо NAT |
| «highly available» | multi-AZ, ASG в ≥2 AZ, ALB |
| «decouple» | SQS/SNS/EventBridge |
| «without changes to application code» | инфраструктурное решение (RDS Proxy, CloudFront, ElastiCache без кода не бывает!) |
| «near real-time / streaming» | Kinesis Data Streams / Firehose |
| «durable, 11 nines» | S3 |
| «shared file system for Linux» | EFS; для Windows — FSx for Windows |

Дистракторы — технически работающие, но нарушающие квалификатор (например, «написать скрипт на EC2 с cron» там, где требуют least overhead).

### Стратегия подготовки

1. Курс (уроки 02–15) — понимание и практика.
2. Официальные материалы: *Exam Prep Standard Course* на AWS Skill Builder (бесплатный), официальный *Practice Question Set* (бесплатный, 20 вопросов), *Official Practice Exam* (подписка ⚠️ проверить условия).
3. Три пробных набора урока 16 → разбор каждой ошибки до «понимаю, почему соседний вариант хуже».
4. Цель перед записью — стабильно ≥ 80 % на пробных тестах.

## Практика

Безопасная настройка учебного аккаунта (один раз, ~40 мин):

```bash
# 1. Root: включить MFA (консоль), удалить root access keys, если есть.
# 2. Включить IAM Identity Center (консоль), создать пользователя и permission set AdministratorAccess
#    с session duration 4h. Дальше работать только через SSO.

# 3. CLI v2 через SSO — без долгоживущих ключей на диске
aws configure sso --profile lab
aws sso login --profile lab
aws sts get-caller-identity --profile lab

# 4. Бюджет с алертом (JSON-файлы рядом)
aws budgets create-budget --account-id 123456789012 \
  --budget file://budget.json \
  --notifications-with-subscribers file://notifications.json --profile lab
```

`budget.json`:

```json
{
  "BudgetName": "orderflow-lab",
  "BudgetLimit": { "Amount": "50", "Unit": "USD" },
  "TimeUnit": "MONTHLY",
  "BudgetType": "COST"
}
```

В .NET AWS SDK подхватывает SSO-профиль так же, как CLI:

```csharp
// dotnet add package AWSSDK.Extensions.NETCore.Setup
// dotnet add package AWSSDK.SSO AWSSDK.SSOOIDC   // нужны для SSO-профиля
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddDefaultAWSOptions(builder.Configuration.GetAWSOptions()); // читает "AWS": { "Profile": "lab", "Region": "eu-central-1" }
builder.Services.AddAWSService<Amazon.S3.IAmazonS3>();
```

В проде (ECS/Lambda) секция `Profile` не нужна: SDK возьмёт учётные данные роли из окружения по **default credential chain**.

## Грабли

> [!warning] Работа под root
> Root нельзя ограничить IAM-политиками (только SCP в Organizations, и то не всё). Утечка root-доступа = потеря аккаунта. MFA + никаких ключей.

> [!warning] Access keys в `appsettings.json`
> Классика агентств: `AccessKey/SecretKey` в конфиге, затем в git. Боты сканируют GitHub за минуты и поднимают майнеры. Используй SSO для людей и роли для сервисов.

> [!warning] «Забыл выключить»
> NAT Gateway (~$0.045/ч ⚠️ зависит от региона) + Aurora + ALB = десятки долларов в месяц простоя. Бюджет-алерт обязателен с первого дня.

> [!warning] Регион по умолчанию
> Ресурс создан в `us-east-1`, а ищешь в `eu-central-1` — «пропал». Фиксируй регион в профиле и в Terraform provider.

## 💡 Архитектор-угол

Как тимлид агентства ты привык к одному облаку и одному PaaS. Архитектор на AWS сначала задаёт **вопросы-квалификаторы** заказчику — резидентность данных, целевые RTO/RPO, бюджет, компетенции команды эксплуатации — и только потом рисует сервисы. Лучшая привычка из экзамена в реальную работу: на каждое решение формулируй «почему не соседний сервис». Это готовый раздел *Alternatives considered* в ADR.

## Самопроверка

> [!question]- Почему EBS-том — зональный ресурс, и что из этого следует для HA?
> Том физически реплицируется только внутри своей AZ. Инстанс в другой AZ не может его подключить. Для HA — снапшоты (хранятся в S3, региональны), репликация на уровне приложения/БД или общий EFS (региональный, multi-AZ).

> [!question]- Вопрос требует «least operational overhead» для контейнерного API. EC2 + Docker, ECS на EC2 или ECS на Fargate?
> ECS на Fargate: нет управления инстансами, патчами ОС и ёмкостью кластера. Варианты с EC2 работают, но нарушают квалификатор.

> [!question]- Что AWS отвечает за безопасность в случае RDS, а что ты?
> AWS: железо, ОС и патчи движка БД (в maintenance window), репликация. Ты: сетевой доступ (SG, публичность), IAM/пароли, шифрование (включить при создании), бэкапы и их retention, параметры.

> [!question]- Как устроен балл экзамена: нужно ли проходить каждый домен?
> Нет. Модель compensatory: нужен общий scaled score ≥ 720. Но вес домена Security — 30 %, провал там почти не компенсировать.

> [!question]- Как выбирать регион для системы израильского заказчика с медицинскими данными?
> Сначала регуляторика (резидентность → вероятно `il-central-1`), затем проверить, есть ли там нужные сервисы (и модели Bedrock), затем задержка и цена. Если сервиса нет — архитектурное решение с явным согласием заказчика на обработку в другом регионе.

## Задание

- [ ] Включить MFA на root, создать SSO-пользователя, настроить профиль `lab` в CLI.
- [ ] Создать бюджет $50 с алертами на 40 % и 100 %.
- [ ] Создать solution `OrderFlow`: `src/OrderApi` (Minimal API, .NET 10), `src/InvoiceWorker` (пустой), `infra/` (пустой каталог под Terraform). Подключить `AWSSDK.Extensions.NETCore.Setup` и вывести `sts get-caller-identity` из кода через `IAmazonSecurityTokenService`.
- [ ] Выписать в `docs/exam-notes.md` таблицу квалификаторов из теории — будешь пополнять её до урока 16.
