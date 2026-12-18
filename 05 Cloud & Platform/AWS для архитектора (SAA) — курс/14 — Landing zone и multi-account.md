[[13 — Well-Architected Framework и Generative AI Lens|← Урок 13]] · [[00 — Оглавление|Оглавление]] · Следующий: [[15 — IaC на AWS — CDK for .NET vs Terraform]]

# Урок 14 — Landing zone и multi-account

> [!summary] Коротко
> На AWS **аккаунт — главная граница изоляции**: безопасности, квот, стоимости и blast radius. Поэтому зрелая организация живёт в десятках–сотнях аккаунтов, объединённых **AWS Organizations** в дерево **OU** с **SCP/RCP**-guardrails. **Landing zone** — преднастроенная такая среда: management, log archive, security/audit, shared network, workload-аккаунты на окружение и продукт. **AWS Control Tower** разворачивает и поддерживает её (controls, Account Factory), **IAM Identity Center** даёт людям SSO, **Transit Gateway**/RAM — общую сеть, делегированные администраторы — централизованную безопасность. Для агентства — ещё и естественная модель «аккаунт(ы) на клиента».

**SAA-домены:** 1 (Secure — SCP, централизованный аудит), 4 (Cost — консолидированный биллинг). **⏱️ 2.5 ч**

## Цель

- Спроектировать структуру OU и аккаунтов для агентства/продукта.
- Понимать, что делает Control Tower, а что нужно достраивать.
- Написать базовый набор SCP-guardrails.
- Знать механизмы шаринга между аккаунтами (RAM, resource policies, TGW, cross-account роли).

## Термины

- **Management account** — корень организации, биллинг; рабочих нагрузок здесь нет, SCP на него не действуют.
- **OU (Organizational Unit)** — папка аккаунтов, к которой применяются политики.
- **SCP** — потолок прав для principals аккаунта; **RCP (Resource Control Policy)** — потолок для ресурсов (например, запрет доступа к S3 извне организации) ⚠️ (появились в конце 2024).
- **Declarative policies** — декларативные настройки сервисов на уровне организации (например, запрет публичных AMI, IMDSv2) ⚠️.
- **Tag / backup / AI services opt-out policies** — другие типы политик Organizations.
- **Control Tower** — сервис развёртывания landing zone: аккаунты Log Archive и Audit, **controls** (preventive = SCP/RCP, detective = Config rules, proactive = CloudFormation hooks), **Account Factory** (в т.ч. **AFT** — Account Factory for Terraform).
- **Delegated administrator** — аккаунт-член, которому делегировано управление сервисом организации (GuardDuty, Security Hub, Config, Backup…).
- **AWS RAM** — шаринг ресурсов между аккаунтами (подсети, TGW, Route 53 Resolver rules, License Manager…).
- **Consolidated billing** — один счёт, суммарные объёмные скидки, Savings Plans/RI делятся между аккаунтами.

## Теория

### Зачем много аккаунтов

| Причина | Что даёт отдельный аккаунт |
|---|---|
| Безопасность | компрометация dev не даёт доступа к prod; разные Identity Center permission sets |
| Квоты | лимиты (Lambda concurrency, API rate) не делятся между командами |
| Стоимость | счёт по аккаунту — без зависимости от дисциплины тегов |
| Blast radius | ошибка `terraform destroy` ограничена одним аккаунтом |
| Регуляторика | данные PCI/медицинские — в отдельном OU со строгими guardrails |

### Эталонная структура для агентства

```mermaid
flowchart TB
    ROOT[Root / Management<br/>биллинг, Organizations, Identity Center] --> SEC[OU Security]
    ROOT --> INF[OU Infrastructure]
    ROOT --> WL[OU Workloads]
    ROOT --> SBX[OU Sandbox]
    ROOT --> SUS[OU Suspended]
    SEC --> LOG[Log Archive<br/>CloudTrail org trail, Config, Object Lock]
    SEC --> AUD[Audit / Security Tooling<br/>delegated admin GuardDuty, Security Hub]
    INF --> NET[Network<br/>TGW, egress, Route 53 Resolver]
    INF --> SHR[Shared Services<br/>CI/CD, ECR, артефакты]
    WL --> PROD[OU Prod] & NONPROD[OU NonProd]
    PROD --> CA[client-a-prod] & CB[client-b-prod]
    NONPROD --> CAD[client-a-staging] & CBD[client-b-dev]
    SBX --> DEV1[sandbox-dev]
```

- Workload-аккаунты разделяются **по окружению** (prod/nonprod — в разных OU с разными guardrails) и **по клиенту/продукту**.
- Sandbox — свобода экспериментов, но с бюджетом и регион-ограничением, без связности с prod-сетью.
- Suspended — для закрытых аккаунтов (политика Deny all) перед удалением.

### Control Tower: что даёт и что нет

**Даёт:** развёртывание структуры с Log Archive и Audit, org trail CloudTrail, Config, набор controls (обязательные + рекомендованные), Account Factory, интеграцию с Identity Center, dashboard соответствия, drift detection самой landing zone.

**Не даёт (достраиваешь сам):** сетевую топологию (TGW, egress), стандарты приложений, бюджеты на аккаунт (можно через AFT customizations), CI/CD-роли, бэкап-политики, тонкие SCP под твою организацию.

Альтернативы: **Landing Zone Accelerator on AWS** (LZA — конфигурация большого набора security-настроек через YAML, для регулируемых отраслей), собственная landing zone на Terraform (модули org/SCP) — для команд, которые хотят полный контроль.

### Базовые guardrails (SCP)

1. Запрет выхода из организации (`organizations:LeaveOrganization`).
2. Запрет отключать CloudTrail, GuardDuty, Config, Security Hub.
3. Разрешённые регионы (`aws:RequestedRegion`) с исключениями для глобальных сервисов.
4. Запрет root user в member-аккаунтах (или centralized root access management ⚠️ — с 2024 можно вообще убрать root-креды у member-аккаунтов).
5. Запрет создавать IAM users/access keys (люди — только через Identity Center).
6. Обязательное шифрование / запрет отключения Block Public Access.
7. Защита ролей платформы (`OrganizationAccountAccessRole`, роли CI) от изменения командами.

## Практика

SCP «регион + защита аудита» (сокращённо):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DenyOutsideAllowedRegions",
      "Effect": "Deny",
      "NotAction": ["iam:*", "organizations:*", "sts:*", "route53:*", "cloudfront:*", "support:*", "budgets:*", "ce:*", "waf:*", "wafv2:*", "kms:*"],
      "Resource": "*",
      "Condition": {
        "StringNotEquals": { "aws:RequestedRegion": ["eu-central-1", "eu-west-1", "il-central-1"] },
        "ArnNotLike": { "aws:PrincipalARN": "arn:aws:iam::*:role/platform-admin" }
      }
    },
    {
      "Sid": "ProtectAuditServices",
      "Effect": "Deny",
      "Action": ["cloudtrail:StopLogging", "cloudtrail:DeleteTrail", "guardduty:DeleteDetector", "config:StopConfigurationRecorder", "securityhub:DisableSecurityHub"],
      "Resource": "*"
    },
    {
      "Sid": "NoIamUsers",
      "Effect": "Deny",
      "Action": ["iam:CreateUser", "iam:CreateAccessKey"],
      "Resource": "*",
      "Condition": { "ArnNotLike": { "aws:PrincipalARN": "arn:aws:iam::*:role/platform-admin" } }
    }
  ]
}
```

> `NotAction` + Deny — правильное использование `NotAction` (урок 02): запрещаем всё вне регионов, кроме глобальных сервисов. Список исключений сверяй с примером SCP в документации Organizations — он меняется ⚠️.

Аккаунт через AFT (Account Factory for Terraform) — запрос аккаунта как PR:

```hcl
module "client_a_prod" {
  source = "./modules/aft-account-request"
  control_tower_parameters = {
    AccountEmail              = "aws+client-a-prod@agency.example"
    AccountName               = "client-a-prod"
    ManagedOrganizationalUnit = "Prod"
    SSOUserEmail              = "platform@agency.example"
    SSOUserFirstName          = "Platform"
    SSOUserLastName           = "Team"
  }
  account_tags = { client = "client-a", env = "prod", cost-center = "client-a" }
  account_customizations_name = "workload-baseline" # бюджеты, VPC через RAM, роли CI
}
```

Доступ из .NET-инструмента платформы ко всем аккаунтам (инвентаризация) — assume role в цикле:

```csharp
var org = new Amazon.Organizations.AmazonOrganizationsClient(); // из management/delegated admin
var accounts = new List<Amazon.Organizations.Model.Account>();
await foreach (var a in org.Paginators.ListAccounts(new()).Accounts) accounts.Add(a); // ⚠️ paginator API в SDK v4

foreach (var acc in accounts.Where(a => a.Status == Amazon.Organizations.AccountStatus.ACTIVE))
{
    var creds = new AssumeRoleAWSCredentials(baseCreds, $"arn:aws:iam::{acc.Id}:role/platform-readonly", "inventory");
    using var ec2 = new Amazon.EC2.AmazonEC2Client(creds, Amazon.RegionEndpoint.EUCentral1);
    var vpcs = await ec2.DescribeVpcsAsync(new());
    Console.WriteLine($"{acc.Name}: {vpcs.Vpcs?.Count ?? 0} VPC");
}
```

## Грабли

> [!warning] Нагрузки в management account
> SCP на него не действуют, а компрометация = компрометация всей организации. Только биллинг и Organizations.

> [!warning] Email на личный ящик сотрудника
> Root email каждого аккаунта — на групповой/алиасный ящик компании (`aws+<account>@`). Уволился сотрудник — восстановление доступа становится квестом.

> [!warning] SCP без тестирования
> Неверный SCP на Root OU ломает все аккаунты разом (включая CI). Тестируй на Sandbox OU, раскатывай по уровням.

> [!warning] Одна общая VPC «для простоты» через RAM на всех клиентов
> Удобно, но смешивает blast radius и затрудняет передачу аккаунта клиенту. Для агентства, где клиент может уйти со своей инфраструктурой, лучше VPC в аккаунте клиента.

## 💡 Архитектор-угол

Landing zone — продукт платформенной команды, и у него есть пользователи (команды разработки) и SLA (новый аккаунт за час, а не за неделю). Для агентства ключевые решения: **чей это аккаунт** (агентства или клиента — влияет на биллинг, передачу и ответственность), стандартный **workload baseline** (VPC, роли CI, бюджеты, логи, бэкапы) и процесс **передачи аккаунта** клиенту при окончании контракта (вывод из организации, смена root email, ротация доступов). Зафиксируй это в ADR — это то, о чём тебя спросят на собеседовании на Solution Architect в AWS-shop.

## Самопроверка

> [!question]- Разработчики не должны создавать ресурсы вне двух регионов ни в одном аккаунте. Механизм?
> SCP с Deny по `aws:RequestedRegion` на OU (с исключениями для глобальных сервисов); или соответствующий control в Control Tower (Region deny).

> [!question]- Нужно централизованно хранить CloudTrail-логи всех аккаунтов так, чтобы их никто не мог удалить. Решение?
> Organization trail в S3-бакет отдельного Log Archive аккаунта, bucket policy + Object Lock, SCP запрещает отключать CloudTrail.

> [!question]- Как поделиться подсетями одной VPC с несколькими аккаунтами?
> AWS RAM — VPC sharing: аккаунты-участники создают ресурсы в общих подсетях, владелец VPC управляет сетью.

> [!question]- SCP разрешает `s3:*`, но пользователь аккаунта не может читать бакет. Почему?
> SCP не дают прав, только ограничивают. Нужна identity-based (или resource-based) политика с Allow.

> [!question]- Чем Control Tower отличается от просто AWS Organizations?
> Organizations — механизм (аккаунты, OU, политики, биллинг). Control Tower — оркестрация лучших практик поверх: готовые аккаунты Log Archive/Audit, controls, Account Factory, дашборд соответствия.

## Задание

- [ ] Нарисовать (mermaid) структуру OU и аккаунтов для своего агентства с 5 клиентами; решить, где живут CI/CD и ECR.
- [ ] Создать в лабе организацию (если аккаунт личный — можно с 2 аккаунтами: management + sandbox) и применить SCP «регион + защита аудита» на Sandbox OU; проверить отказ при создании ресурса в `us-west-2`.
- [ ] Написать ADR `docs/adr/0004-account-strategy.md`: аккаунт на клиента/окружение, владение, процесс передачи клиенту.
