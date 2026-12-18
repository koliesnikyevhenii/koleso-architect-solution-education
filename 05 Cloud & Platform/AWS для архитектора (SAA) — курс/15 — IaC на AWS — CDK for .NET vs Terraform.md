[[14 — Landing zone и multi-account|← Урок 14]] · [[00 — Оглавление|Оглавление]] · Следующий: [[16 — Практикум и итоговый тест]]

# Урок 15 — IaC на AWS: CDK for .NET vs Terraform

> [!summary] Коротко
> На AWS три основных пути описывать инфраструктуру: **CloudFormation** (нативный декларативный YAML/JSON, state хранит AWS), **AWS CDK** (код на C#/TypeScript/…, синтезируется в CloudFormation; высокоуровневые **constructs**) и **Terraform/OpenTofu** (HCL, свой state, мультиоблако и сотни провайдеров). Для .NET-команды CDK на C# соблазнителен — тот же язык, IntelliSense, юнит-тесты; для агентства с Azure + AWS и для landing zone на AFT — **Terraform** обычно стратегически правильнее. Архитектор выбирает по команде, мультиоблачности и экосистеме, а затем стандартизирует: модули, state, окружения, CI/CD, policy-as-code, drift. База Terraform — в [[Terraform — обучающий гайд]].

**SAA-домены:** косвенно (Operational Excellence; на экзамене — CloudFormation, StackSets). **⏱️ 3.5 ч**

## Цель

- Сравнить CDK for .NET и Terraform по критериям, важным для агентства.
- Описать часть OrderFlow на CDK (C#) и на Terraform — почувствовать разницу.
- Спроектировать структуру Terraform-репозитория: модули, окружения, state в S3, CI/CD через OIDC.
- Знать экзаменационные факты CloudFormation: StackSets, change sets, drift detection, DeletionPolicy.

## Термины

- **CloudFormation stack / change set / StackSets** — набор ресурсов / предпросмотр изменений / развёртывание стека во многие аккаунты и регионы.
- **DeletionPolicy / UpdateReplacePolicy** — `Retain`/`Snapshot` для защиты данных при удалении/замене.
- **CDK construct levels** — L1 (`Cfn*`, один к одному с CloudFormation), L2 (умные дефолты, `grant*`-методы), L3 (patterns, например `ApplicationLoadBalancedFargateService`).
- **cdk synth / diff / deploy / bootstrap** — генерация шаблона / различия / развёртывание / подготовка аккаунта (бакет ассетов, роли).
- **Terraform state / backend / lock** — карта «код ↔ реальные ресурсы» / где хранится (S3) / защита от параллельных apply (в S3 backend теперь нативная блокировка `use_lockfile` вместо DynamoDB ⚠️ — с Terraform 1.10+).
- **Module** — переиспользуемая единица Terraform с входами/выходами.
- **Drift** — ресурс изменён вне IaC.
- **Policy as code** — проверки до apply: Checkov, tfsec/Trivy, OPA/Conftest, cfn-guard, **CDK Nag**.

## Теория

### Сравнение

| Критерий | CDK (C#) | Terraform |
|---|---|---|
| Язык | C# — привычно .NET-команде, циклы/условия/классы | HCL — декларативный, проще читать ревьюерам/ops |
| Облака | только AWS (CDKTF для Terraform-провайдеров — проект свёрнут ⚠️ проверь статус) | AWS, Azure, GCP, Cloudflare, GitHub, Datadog… |
| State | CloudFormation (managed, rollback автоматически) | свой state (S3), нужна дисциплина |
| Скорость новых сервисов | L1 сразу, L2 позже | провайдер AWS обычно быстро |
| Абстракции | мощные L2/L3: `bucket.GrantRead(role)` генерирует политику | модули сообщества (`terraform-aws-modules`) |
| Тестирование | юнит-тесты шаблона (`Template.FromStack`) на xUnit | `terraform test`, Terratest (Go) |
| Ограничения | лимиты CloudFormation (500 ресурсов на стек ⚠️), медленные откаты, сборка .NET + Node.js CLI | управление state, импорты, нет автоматического rollback |
| Landing zone | Control Tower + CfCT/LZA | AFT |
| Найм/рынок | реже в вакансиях | де-факто стандарт в вакансиях DevOps/Platform |

**Рекомендация для агентства**: Terraform как стандарт (Azure + AWS, один язык для клиентов на обоих облаках, AFT), CDK — допустим для изолированных AWS-only продуктов, где команда .NET сама владеет инфраструктурой. Главное — **не смешивать** оба для одного и того же ресурса.

### Структура Terraform-репозитория

```mermaid
flowchart TB
    subgraph modules[modules/ — версии через git tags]
      M1[network] & M2[ecs-service] & M3[aurora] & M4[queue-with-dlq] & M5[s3-bucket-standard]
    end
    subgraph live[envs/]
      DEV[dev/main.tf] & STG[staging/main.tf] & PRD[prod/main.tf]
    end
    DEV & STG & PRD --> modules
    DEV --> SD[(S3 state: orderflow/dev)]
    PRD --> SP[(S3 state: orderflow/prod<br/>в prod-аккаунте или state-аккаунте)]
    CI[CI: plan на PR, apply после approve<br/>OIDC-роль на аккаунт] --> live
```

Правила:
- **State на окружение** (и часто — на слой: network / data / app), чтобы ошибка в app не трогала сеть и БД.
- Окружения — отдельные каталоги (или Terragrunt), а не `terraform workspace` для prod/dev разных аккаунтов ⚠️ (workspaces удобны для одинаковых копий в одном аккаунте).
- Данные (`aurora`, `s3`) — `prevent_destroy` и `deletion_protection`.
- CI: `fmt` → `validate` → `tflint` → `checkov` → `plan` (комментарий в PR) → ручной approve → `apply` с OIDC-ролью нужного аккаунта (урок 02).

### CloudFormation — для экзамена

- **StackSets** — один шаблон во многие аккаунты/регионы организации (например, baseline-роль во все аккаунты).
- **Change sets** — что изменится до применения; **drift detection** — что поменяли руками.
- `DeletionPolicy: Retain/Snapshot` — защита RDS/S3 при удалении стека.
- **Custom resources** (Lambda) — для того, чего нет в CloudFormation.
- **Service Catalog** — каталог одобренных шаблонов для самообслуживания команд.

## Практика

CDK for .NET — OrderApi на Fargate с ALB одной L3-конструкцией:

```csharp
// dotnet new console; dotnet add package Amazon.CDK.Lib; npm i -g aws-cdk (CLI на Node.js)
using Amazon.CDK;
using Amazon.CDK.AWS.EC2;
using Amazon.CDK.AWS.ECS;
using Amazon.CDK.AWS.ECS.Patterns;
using Amazon.CDK.AWS.SQS;
using Constructs;

var app = new App();
new OrderFlowStack(app, "OrderFlow-Dev", new StackProps
{
    Env = new Amazon.CDK.Environment { Account = "123456789012", Region = "eu-central-1" }
});
app.Synth();

public sealed class OrderFlowStack : Stack
{
    public OrderFlowStack(Construct scope, string id, IStackProps props) : base(scope, id, props)
    {
        var vpc = new Vpc(this, "Vpc", new VpcProps { MaxAzs = 2, NatGateways = 1 });

        var dlq = new Queue(this, "OrdersPlacedDlq", new QueueProps { RetentionPeriod = Duration.Days(14) });
        var queue = new Queue(this, "OrdersPlaced", new QueueProps
        {
            VisibilityTimeout = Duration.Seconds(180),
            DeadLetterQueue = new DeadLetterQueue { Queue = dlq, MaxReceiveCount = 5 }
        });

        var svc = new ApplicationLoadBalancedFargateService(this, "OrderApi", new ApplicationLoadBalancedFargateServiceProps
        {
            Vpc = vpc,
            Cpu = 512,
            MemoryLimitMiB = 1024,
            DesiredCount = 2,
            RuntimePlatform = new RuntimePlatform { CpuArchitecture = CpuArchitecture.ARM64, OperatingSystemFamily = OperatingSystemFamily.LINUX },
            TaskImageOptions = new ApplicationLoadBalancedTaskImageOptions
            {
                Image = ContainerImage.FromAsset("../src", new AssetImageProps { File = "OrderApi/Dockerfile" }),
                ContainerPort = 8080,
                Environment = new Dictionary<string, string> { ["Queues__OrdersPlaced"] = queue.QueueUrl }
            },
            CircuitBreaker = new DeploymentCircuitBreaker { Rollback = true }
        });

        svc.TargetGroup.ConfigureHealthCheck(new Amazon.CDK.AWS.ElasticLoadBalancingV2.HealthCheck { Path = "/health/live" });
        queue.GrantSendMessages(svc.TaskDefinition.TaskRole); // L2 сам пишет минимальную IAM-политику
    }
}
```

Юнит-тест инфраструктуры (xUnit):

```csharp
using Amazon.CDK.Assertions;

public class OrderFlowStackTests
{
    [Fact]
    public void Queue_has_dlq_and_visibility_timeout()
    {
        var app = new Amazon.CDK.App();
        var stack = new OrderFlowStack(app, "Test", new Amazon.CDK.StackProps());
        var template = Template.FromStack(stack);

        template.HasResourceProperties("AWS::SQS::Queue", Match.ObjectLike(new Dictionary<string, object>
        {
            ["VisibilityTimeout"] = 180,
            ["RedrivePolicy"] = Match.ObjectLike(new Dictionary<string, object> { ["maxReceiveCount"] = 5 })
        }));
    }
}
```

То же в Terraform — модуль `queue-with-dlq` и его использование:

```hcl
# modules/queue-with-dlq/main.tf
variable "name" { type = string }
variable "visibility_timeout" {
  type    = number
  default = 60
}
resource "aws_sqs_queue" "dlq" {
  name                      = "${var.name}-dlq"
  message_retention_seconds = 1209600
}
resource "aws_sqs_queue" "this" {
  name                       = var.name
  visibility_timeout_seconds = var.visibility_timeout
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true
  redrive_policy             = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dlq.arn, maxReceiveCount = 5 })
}
output "queue_arn" { value = aws_sqs_queue.this.arn }
output "queue_url" { value = aws_sqs_queue.this.url }

# envs/dev/main.tf
terraform {
  backend "s3" {
    bucket       = "agency-tfstate-dev"
    key          = "orderflow/app.tfstate"
    region       = "eu-central-1"
    use_lockfile = true   # ⚠️ Terraform ≥ 1.10; раньше — dynamodb_table
    encrypt      = true
  }
}
module "orders_placed" {
  source             = "git::https://bitbucket.org/agency/tf-modules.git//queue-with-dlq?ref=v1.3.0"
  name               = "orders-placed"
  visibility_timeout = 180
}
```

Policy-as-code в CI:

```bash
terraform fmt -check -recursive
terraform validate
tflint --recursive
checkov -d envs/dev --framework terraform --quiet
terraform plan -out tfplan && terraform show -json tfplan > plan.json
```

## Грабли

> [!warning] Ручные изменения в консоли
> «Быстро поправлю SG руками» → drift → следующий apply откатывает исправление или ломается. Правило: консоль только на чтение в prod (permission set ReadOnly), изменения — через PR.

> [!warning] Один state на всё
> Огромный state: медленный plan, риск задеть БД при правке тега на ALB. Разделяй по слоям и окружениям.

> [!warning] Переименование ресурса = пересоздание
> И в Terraform (адрес ресурса), и в CDK (logical ID зависит от пути construct'а). Для БД — катастрофа. Terraform: блок `moved`; CDK: `OverrideLogicalId` или осторожный рефакторинг; всегда смотри plan/diff на `replace`.

> [!warning] Секреты в state
> Terraform state содержит значения (включая пароли, если ты их передал). State-бакет — шифрование KMS, доступ только CI-роли; пароли БД — `manage_master_user_password`, а не переменные.

## 💡 Архитектор-угол

IaC — это не инструмент, а **платформа самообслуживания**: команды получают проверенные модули («сервис ECS со всеми стандартами» за 20 строк), а архитектор — гарантию, что guardrails (теги, шифрование, логи, алармы) встроены по умолчанию. Метрика успеха: время от «нужен новый сервис» до работающего окружения с наблюдаемостью и бэкапами. Для агентства с Azure и AWS — общий Terraform-подход и библиотека модулей для обоих облаков (с Azure — `azurerm`), один CI-шаблон для Bitbucket Pipelines.

## Самопроверка

> [!question]- Развернуть одинаковую IAM-роль аудита во все 80 аккаунтов организации и в новые автоматически. Инструмент?
> CloudFormation StackSets с service-managed permissions и auto-deployment на OU (или AFT customizations в Terraform-мире).

> [!question]- Как защитить RDS от удаления при удалении CloudFormation-стека?
> `DeletionPolicy: Snapshot` или `Retain` (плюс `DeletionProtection` на самой БД).

> [!question]- Почему для мультиоблачного агентства чаще выбирают Terraform, а не CDK?
> Один инструмент и язык для AWS и Azure (и SaaS-провайдеров), больше специалистов на рынке, AFT для landing zone; CDK — только AWS.

> [!question]- Что даёт L2-конструкция CDK по сравнению с L1?
> Безопасные дефолты и методы высокого уровня (`grantRead`, `addToResourcePolicy`, связка с другими конструкциями), меньше кода; L1 — один к одному с CloudFormation.

> [!question]- Как безопасно переименовать ресурс в Terraform без пересоздания?
> Блок `moved { from = ..., to = ... }` (или `terraform state mv`), затем проверить, что `plan` не показывает replace.

## Задание

- [ ] Перенести всё, что ты создавал руками в уроках 02–14, в `infra/` на Terraform: модули `network`, `ecs-service`, `aurora`, `queue-with-dlq`, `s3-bucket-standard`; state в S3 с `use_lockfile`.
- [ ] CI-пайплайн (Bitbucket Pipelines или GitHub Actions): plan на PR, apply после approve, OIDC-роль; Checkov без HIGH-находок.
- [ ] Ради сравнения описать `OrdersPlaced` + OrderApi на CDK for .NET в отдельной ветке, написать один тест на `Template` и сравнить объём кода и время до первого deploy.
- [ ] ADR `docs/adr/0005-iac-tool.md`: Terraform vs CDK для агентства.
