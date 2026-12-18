[[11 — Resilience и Disaster Recovery|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Well-Architected Framework и Generative AI Lens]]

# Урок 12 — Стоимость и FinOps

> [!summary] Коротко
> Стоимость — архитектурное качество, такое же как надёжность: её проектируют, измеряют и оптимизируют. Рычаги AWS: **модель покупки** (On-Demand, Savings Plans, Reserved, Spot), **правильный размер** (Compute Optimizer, Graviton), **эластичность** (scale to zero, расписания), **архитектура данных** (классы S3, VPC endpoints вместо NAT, меньше cross-AZ трафика) и **видимость** (теги, Cost Explorer, Budgets, CUR/Data Exports, cost allocation по командам). Архитектор доводит это до **unit economics** — сколько стоит один заказ, один тенант, один AI-запрос, — потому что именно это понимает бизнес.

**SAA-домен:** 4 — Cost-Optimized (20 %). **⏱️ 2.5 ч**

## Цель

- Выбирать модель покупки и тип скидки под профиль нагрузки.
- Внедрить стратегию тегирования и cost allocation.
- Найти топ-5 «утечек» в типичном счёте и знать, как их закрыть.
- Посчитать unit cost заказа OrderFlow.

## Термины

- **Compute Savings Plans** — обязательство $/час на 1 или 3 года; скидка на EC2 (любой семейство/регион/ОС), **Fargate и Lambda**.
- **EC2 Instance Savings Plans** — больше скидка, но привязка к семейству в регионе.
- **Reserved Instances** — для RDS, ElastiCache, OpenSearch, Redshift (и устаревающий вариант для EC2).
- **Database Savings Plans** — с декабря 2025: обязательство $/час на 1 год для Aurora, RDS, DynamoDB, ElastiCache и др., до 35 % для serverless и до 20 % для provisioned ⚠️ (цифры с сайта AWS на 2026-12-18; нельзя совмещать с RI на одной нагрузке).
- **Spot** — свободная ёмкость со скидкой до 90 %, прерывание с уведомлением за 2 мин.
- **Cost allocation tags** — пользовательские теги, активированные в Billing, появляются в отчётах.
- **Cost Explorer / Budgets / Cost Anomaly Detection** — анализ и прогноз / пороги с алертами и действиями / ML-аномалии.
- **CUR 2.0 / Data Exports** — детальная выгрузка счёта в S3 для Athena/QuickSight.
- **Compute Optimizer** — рекомендации по размеру EC2, ASG, EBS, Lambda, ECS Fargate, RDS ⚠️.
- **Unit economics** — стоимость на бизнес-единицу (заказ, пользователь, тенант, 1 000 запросов к LLM).

## Теория

### Модель покупки по профилю нагрузки

```mermaid
flowchart TD
    A[Профиль нагрузки] --> B{Базовая, постоянная 24/7?}
    B -- да --> SP[Savings Plans / RI<br/>на 60-80 % базы]
    A --> C{Прерываемая, stateless,<br/>batch, CI?}
    C -- да --> SPOT[Spot / Fargate Spot]
    A --> D{Пики, непредсказуемо?}
    D -- да --> OD[On-Demand + autoscaling]
    A --> E{Редкие события,<br/>ночью ноль?}
    E -- да --> SL[Serverless: Lambda,<br/>Aurora Serverless v2, DynamoDB on-demand]
```

Не покрывай Savings Plans 100 % — покрывай устойчивую базу (по минимуму почасового использования за 30–60 дней), иначе после оптимизации останешься с неиспользуемым обязательством. Рекомендации покупки есть прямо в Cost Explorer.

### Топ «утечек» в счетах

| Утечка | Признак | Лечение |
|---|---|---|
| NAT Gateway data processing | строка `NatGateway-Bytes` | gateway endpoints S3/DynamoDB, interface endpoints для ECR/Logs, кэширование образов |
| Cross-AZ трафик | `DataTransfer-Regional-Bytes` | топология «в своей AZ», меньше болтовни |
| Логи CloudWatch без retention | рост `TimedStorage-ByteHrs` | retention, уровни логирования, sampling |
| Незакреплённые EBS-тома, старые снапшоты, неиспользуемые EIP | Trusted Advisor, Cost Optimization Hub | DLM/Backup lifecycle, уборка |
| Переразмеренные инстансы/задачи | CPU 5–10 % | Compute Optimizer, Graviton |
| Dev/test 24/7 | ровная линия ночью | расписания (Instance Scheduler, ECS desired 0), Aurora auto-pause |
| Aurora I/O | `Aurora:StorageIOUsage` | I/O-Optimized при > ~25 % ⚠️ |
| Межрегиональный/интернет egress | `DataTransfer-Out-Bytes` | CloudFront (egress из CloudFront дешевле и есть бесплатный уровень ⚠️), сжатие |

### Видимость: теги и аккаунты

Самый надёжный разрез стоимости — **аккаунт** (урок 14): аккаунт на окружение и продукт/клиента. Теги — второй уровень: `project`, `env`, `owner`, `cost-center`, `client` (для агентства — обязательно, это основа перевыставления затрат клиенту). Принуждение — **tag policies** в Organizations + SCP с `aws:RequestTag` на создание ресурсов + проверка в CI (tflint/checkov) + `default_tags` в Terraform-провайдере. Ресурсы без тегов — в еженедельный отчёт.

### Unit economics

`стоимость заказа = (общая стоимость сервисов OrderFlow за месяц) / (число заказов за месяц)` — плюс разложение по компонентам. Для мультитенантных систем — стоимость на тенанта (через теги, CUR и split cost allocation data для ECS/EKS ⚠️). Для AI-функций — стоимость на запрос LLM (токены × цена + инфраструктура RAG) — это продолжение в Модуле 4 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]].

## Практика

Теги по умолчанию во всех ресурсах Terraform:

```hcl
provider "aws" {
  region = "eu-central-1"
  default_tags {
    tags = {
      project     = "orderflow"
      env         = var.env
      owner       = "team-orders"
      cost-center = "rnd"
      managed-by  = "terraform"
    }
  }
}
```

SCP: запрет создавать EC2/RDS без тега `project` (фрагмент):

```json
{
  "Sid": "DenyUntaggedCompute",
  "Effect": "Deny",
  "Action": ["ec2:RunInstances", "rds:CreateDBCluster", "rds:CreateDBInstance"],
  "Resource": "*",
  "Condition": { "Null": { "aws:RequestTag/project": "true" } }
}
```

Unit cost из .NET через Cost Explorer API (ежедневная джоба, пишет метрику):

```csharp
using Amazon.CostExplorer;
using Amazon.CostExplorer.Model;

var ce = new AmazonCostExplorerClient(); // CE — глобальный сервис, endpoint us-east-1
var resp = await ce.GetCostAndUsageAsync(new GetCostAndUsageRequest
{
    TimePeriod = new DateInterval { Start = "2026-11-01", End = "2026-12-01" },
    Granularity = Granularity.MONTHLY,
    Metrics = ["UnblendedCost"],
    Filter = new Expression { Tags = new TagValues { Key = "project", Values = ["orderflow"] } },
    GroupBy = [new GroupDefinition { Type = GroupDefinitionType.DIMENSION, Key = "SERVICE" }]
});

var total = resp.ResultsByTime.Single().Groups
    .Sum(g => decimal.Parse(g.Metrics["UnblendedCost"].Amount, CultureInfo.InvariantCulture));
var orders = await db.Orders.CountAsync(o => o.CreatedAt >= new DateTime(2026, 11, 1) && o.CreatedAt < new DateTime(2026, 12, 1));
Console.WriteLine($"Cost per order: {total / Math.Max(orders, 1):F4} USD");
```

> Каждый запрос к Cost Explorer API платный (~$0.01 ⚠️) — раз в день, не на каждый запрос дашборда.

Расписание для dev: ECS desired 0 ночью (Application Auto Scaling scheduled actions):

```hcl
resource "aws_appautoscaling_scheduled_action" "night" {
  name               = "orderapi-night"
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.orderapi.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  schedule           = "cron(0 20 ? * MON-FRI *)"
  timezone           = "Asia/Jerusalem"
  scalable_target_action {
    min_capacity = 0
    max_capacity = 0
  }
}
```

## Грабли

> [!warning] Savings Plan «на всё»
> Купили 3-летний план на текущий пик, затем перешли на Graviton/Lambda или сократили нагрузку — платите за неиспользуемое обязательство. Покрывайте базу, начинайте с 1 года, Compute SP гибче Instance SP.

> [!warning] Теги «потом»
> Без тегов с первого дня невозможно ответить, сколько стоит клиент/проект. Ретроспективно тегировать сотни ресурсов — неделя работы.

> [!warning] Оптимизация копеек
> Неделя на экономию $30/мес — минус. Начинай с топ-5 строк счёта (обычно 80 % затрат).

> [!warning] Бесплатный уровень как стратегия
> Free Tier заканчивается (и модель Free Tier поменялась в 2025 на кредиты для новых аккаунтов ⚠️) — архитектура должна быть экономной сама по себе.

## 💡 Архитектор-угол

FinOps — командная практика: инженеры видят стоимость своих сервисов (дашборд по тегу `owner`), продукт видит unit cost, финансы — прогноз. Архитектор закладывает в каждый ADR раздел «Стоимость: оценка в месяц при X нагрузке, драйверы роста», а в платформу — теги, бюджеты на аккаунт и Cost Anomaly Detection. Для агентства это ещё и коммерческий инструмент: прозрачный отчёт клиенту «ваш проект стоит $X, вот как снизить на 30 %» повышает доверие и даёт допродажу.

## Самопроверка

> [!question]- Постоянная нагрузка на Fargate и Lambda, планируется переход части EC2 на Graviton. Какая скидка гибче?
> Compute Savings Plans — покрывают EC2 любых семейств/регионов, Fargate и Lambda.

> [!question]- Ночные batch-задачи, которые можно перезапустить с контрольной точки. Самый дешёвый compute?
> Spot (EC2 Spot в ASG с несколькими типами инстансов или Fargate Spot), с обработкой уведомления о прерывании.

> [!question]- Счёт за NAT Gateway вырос в 5 раз после запуска ECS-сервисов, которые тянут образы и пишут в S3. Что сделать?
> S3 gateway endpoint (бесплатный), interface endpoints для ECR/Logs (если окупаются), уменьшить размер образов и частоту pull.

> [!question]- Как гарантировать, что все новые ресурсы имеют тег `project`?
> Tag policies в Organizations (стандартизация значений) + SCP с Deny при отсутствии `aws:RequestTag/project` + `default_tags` в IaC + проверки в CI.

> [!question]- Dev-окружение работает 24/7, используется 50 часов в неделю. Как сократить?
> Расписание выключения (ECS desired 0, остановка RDS/Aurora или auto-pause Serverless v2, Instance Scheduler), — экономия ~70 %.

## Задание

- [ ] Добавить `default_tags` в Terraform лабы, активировать cost allocation tags в Billing.
- [ ] Включить Cost Anomaly Detection по сервисам и бюджет на тег `project=orderflow`.
- [ ] Через неделю работы лабы: Cost Explorer по сервисам → таблица топ-5 и план снижения в `docs/cost.md`.
- [ ] Посчитать unit cost заказа при 10 000 заказов/мес: «как сейчас» и после оптимизаций (Graviton, endpoints, Savings Plan, расписания).
