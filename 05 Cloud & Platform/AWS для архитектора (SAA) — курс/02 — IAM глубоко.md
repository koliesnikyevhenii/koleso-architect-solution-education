[[01 — Карта AWS для .NET-архитектора и экзамен SAA|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — VPC и сеть]]

# Урок 2 — IAM глубоко

> [!summary] Коротко
> IAM — это не «выдать права пользователю», а **язык политик** и **алгоритм их вычисления**. Любой запрос к AWS проходит через evaluation logic: явный Deny побеждает всё, затем должны совпасть Allow во всех применимых слоях (SCP, permission boundary, session policy, identity- или resource-based policy). Сервисы получают права только через **роли** и временные креды **STS**, люди — через **IAM Identity Center**. Архитектор проектирует эти слои так, чтобы команды были самостоятельны, но не могли выйти за guardrails.

**SAA-домен:** 1 — Secure (самый весомый, 30 %). **⏱️ 4 ч**

## Цель

- Читать и писать политики, включая conditions и resource-based policies.
- Пройти по evaluation logic любой запрос «разрешено или нет — и почему».
- Спроектировать доступ для OrderFlow: роли задач ECS, Lambda, CI/CD через OIDC, людей через Identity Center.

## Термины

- **Principal** — кто делает запрос: IAM user, IAM role (сессия), AWS service, federated user, аккаунт.
- **Identity-based policy** — прикреплена к user/group/role: «что *этот* может делать».
- **Resource-based policy** — прикреплена к ресурсу (S3 bucket policy, SQS queue policy, KMS key policy, Lambda resource policy): «*кто* может делать что с этим ресурсом». Имеет поле `Principal`.
- **Trust policy** — resource-based policy роли: кто может её **assume**.
- **STS** — Security Token Service: `AssumeRole`, `AssumeRoleWithWebIdentity`, `GetSessionToken` → временные `AccessKeyId/SecretAccessKey/SessionToken`.
- **Permission boundary** — managed policy, задающая **максимум** прав для user/role; сама прав не даёт.
- **SCP / RCP** — Service/Resource Control Policy в Organizations: потолок прав для всех principals / ресурсов аккаунта (кроме management account).
- **Session policy** — политика, передаваемая при `AssumeRole`, ещё сужает права сессии.
- **IAM Identity Center** — SSO для людей в много-аккаунтной организации: permission sets → роли в аккаунтах.
- **ABAC** — attribute-based access control: решения по тегам (`aws:PrincipalTag`, `aws:ResourceTag`).

## Теория

### Анатомия политики

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "ReadInvoicesOfOwnTenant",
    "Effect": "Allow",
    "Action": ["s3:GetObject"],
    "Resource": "arn:aws:s3:::orderflow-invoices/${aws:PrincipalTag/tenant}/*",
    "Condition": {
      "Bool": { "aws:SecureTransport": "true" }
    }
  }]
}
```

`Effect` + `Action` + `Resource` + опционально `Condition`. Переменные политики (`${aws:PrincipalTag/tenant}`) — основа ABAC: одна политика на все тенанты вместо сотни.

### Evaluation logic (в одном аккаунте)

```mermaid
flowchart TD
    A[Запрос] --> B{Явный Deny<br/>в любой политике?}
    B -- да --> D[DENY]
    B -- нет --> C{SCP / RCP разрешают?}
    C -- нет --> D
    C -- да --> E{Resource-based policy<br/>разрешает principal'у?}
    E -- да --> ALLOW[ALLOW*]
    E -- нет --> F{Permission boundary<br/>разрешает?}
    F -- нет --> D
    F -- да --> G{Session policy<br/>если есть, разрешает?}
    G -- нет --> D
    G -- да --> H{Identity-based<br/>policy разрешает?}
    H -- да --> ALLOW
    H -- нет --> D
```

\* Нюанс: resource-based policy, выдающая права *конкретной сессии роли или пользователю*, может разрешить запрос даже без identity-based Allow в том же аккаунте; boundary и session policy при этом всё равно могут ограничить — точные правила зависят от того, указан ли в `Principal` ARN роли или сессии ⚠️ (см. *Policy evaluation logic* в документации IAM). На экзамене достаточно: **Deny побеждает; по умолчанию implicit deny; в одном аккаунте достаточно Allow в identity ИЛИ resource policy; между аккаунтами нужны оба**.

### Cross-account доступ

| Способ | Как | Когда |
|---|---|---|
| Assume role | В аккаунте B роль с trust policy на аккаунт A; A делает `sts:AssumeRole` | Универсально, аудит в CloudTrail B |
| Resource-based policy | Bucket/queue/key policy разрешает principal из A | S3, SQS, SNS, KMS, Lambda — без смены идентичности |

Для cross-account нужны **оба** разрешения: в A — identity policy «могу вызвать X», в B — resource policy или trust policy «пускаю A».

### Роли для вычислений

| Где выполняется код | Механизм |
|---|---|
| EC2 | Instance profile → IMDSv2 отдаёт креды |
| ECS task | **Task role** (права приложения) ≠ **task execution role** (права агента: pull из ECR, логи, секреты при старте) |
| Lambda | Execution role |
| EKS pod | **EKS Pod Identity** (проще) или IRSA (OIDC) |
| GitHub Actions / Bitbucket Pipelines | OIDC identity provider + `AssumeRoleWithWebIdentity` — без ключей в CI |

### Люди: IAM Identity Center

Пользователи (из встроенного каталога или Entra ID / Okta через SAML+SCIM) → группы → **permission set** (набор политик + длительность сессии) → назначение на аккаунты. В каждом аккаунте автоматически появляется роль `AWSReservedSSO_<PermissionSet>_…`. IAM users для людей — антипаттерн; для агентства с Entra ID это естественно: SSO через тот же Entra.

### Permission boundary — делегирование безопасно

Задача: разрешить разработчикам создавать роли для своих Lambda, но не дать им создать роль-администратора. Решение: разрешить `iam:CreateRole` **только с условием** `iam:PermissionsBoundary = arn:…:policy/DevBoundary`. Любая созданная роль не превысит boundary.

## Практика

Trust policy для task role ECS:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Service": "ecs-tasks.amazonaws.com" },
    "Action": "sts:AssumeRole",
    "Condition": {
      "ArnLike": { "aws:SourceArn": "arn:aws:ecs:eu-central-1:123456789012:*" },
      "StringEquals": { "aws:SourceAccount": "123456789012" }
    }
  }]
}
```

Условия `aws:SourceArn`/`aws:SourceAccount` защищают от **confused deputy** — когда сервис AWS действует от имени чужого аккаунта.

OIDC для CI (GitHub Actions) — trust policy роли деплоя:

```json
{
  "Effect": "Allow",
  "Principal": { "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" },
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {
    "StringEquals": { "token.actions.githubusercontent.com:aud": "sts.amazonaws.com" },
    "StringLike": { "token.actions.githubusercontent.com:sub": "repo:my-org/orderflow:ref:refs/heads/main" }
  }
}
```

Assume role из .NET (например, сервис, который пишет в S3 другого аккаунта):

```csharp
using Amazon.SecurityToken;
using Amazon.SecurityToken.Model;
using Amazon.Runtime;
using Amazon.S3;

var sts = new AmazonSecurityTokenServiceClient();
var resp = await sts.AssumeRoleAsync(new AssumeRoleRequest
{
    RoleArn = "arn:aws:iam::210987654321:role/invoice-archive-writer",
    RoleSessionName = $"orderflow-{Environment.MachineName}",
    DurationSeconds = 3600,
    ExternalId = "orderflow-archive" // если B требует ExternalId (третьи стороны)
});

var creds = new SessionAWSCredentials(
    resp.Credentials.AccessKeyId, resp.Credentials.SecretAccessKey, resp.Credentials.SessionToken);
using var s3 = new AmazonS3Client(creds, Amazon.RegionEndpoint.EUCentral1);
```

В реальном коде лучше `AssumeRoleAWSCredentials` — сам обновляет креды до истечения:

```csharp
var source = FallbackCredentialsFactory.GetCredentials(); // ⚠️ в SDK v4 имя может отличаться: DefaultAWSCredentialsIdentityResolver
var assumed = new AssumeRoleAWSCredentials(source, "arn:aws:iam::210987654321:role/invoice-archive-writer", "orderflow");
var s3 = new AmazonS3Client(assumed, Amazon.RegionEndpoint.EUCentral1);
```

Проверка политики без деплоя — **IAM Policy Simulator** и **IAM Access Analyzer** (`aws accessanalyzer validate-policy`, поиск внешнего доступа, генерация least-privilege политики по CloudTrail).

```bash
aws accessanalyzer validate-policy --policy-type IDENTITY_POLICY \
  --policy-document file://orderapi-task-policy.json --profile lab
```

## Грабли

> [!warning] Task role vs execution role
> Права на `secretsmanager:GetSecretValue` для инъекции секрета в переменную окружения при старте контейнера нужны **execution role**. Если приложение само читает секрет через SDK — **task role**. Перепутал — контейнер падает при старте с непонятной ошибкой.

> [!warning] `"Resource": "*"` «временно»
> Временное в IAM вечно. Начинай с managed policy для прототипа, но в задаче на hardening используй Access Analyzer policy generation, чтобы сузить.

> [!warning] `NotAction` + Allow
> `"Effect":"Allow","NotAction":"iam:*"` разрешает **все остальные** сервисы, включая будущие. `NotAction` безопасен в основном с Deny.

> [!warning] SCP не дают прав
> SCP только ограничивают. Аккаунт с SCP `Allow *` и без identity-политик — ничего не может. И SCP не действуют на management account — поэтому в нём не запускают рабочие нагрузки.

> [!warning] Длинные сессии и долгоживущие ключи
> Ключи IAM user в CI/CD живут годами и утекают. OIDC-федерация убирает их совсем.

## 💡 Архитектор-угол

IAM — это **модель организации**, а не чек-лист. Хороший дизайн отвечает на три вопроса: кто ставит потолок (SCP на OU — платформенная команда), кто делегирует (boundaries — чтобы продуктовые команды создавали роли сами), кто владеет ресурсом (resource policies на общих ресурсах вроде KMS-ключа и S3 с бэкапами). Для мультитенантного SaaS обдумай **ABAC по тегам** — это масштабируется лучше, чем роль на каждого клиента, но требует дисциплины тегирования (урок 12) и защиты тегов от изменения (`aws:TagKeys` в SCP).

## Самопроверка

> [!question]- Identity policy разрешает `s3:GetObject`, bucket policy содержит явный Deny для этой роли. Результат?
> DENY. Явный Deny в любой применимой политике побеждает любой Allow.

> [!question]- Роль в аккаунте A имеет Allow на `sqs:SendMessage` к очереди в аккаунте B. Сообщение не уходит. Почему?
> Cross-account нужны оба разрешения: queue policy в B должна разрешить principal из A. Identity policy в A недостаточно.

> [!question]- Разработчики должны создавать роли для своих Lambda, но не повышать себе права. Что использовать?
> Permission boundary + условие `iam:PermissionsBoundary` на `iam:CreateRole`/`iam:PutRolePolicy`; плюс запрет менять/удалять саму boundary-политику.

> [!question]- Чем task role отличается от task execution role в ECS?
> Execution role использует ECS-агент: pull образа из ECR, запись логов в CloudWatch, получение секретов для инъекции при старте. Task role — креды, которые видит код приложения через SDK.

> [!question]- Как дать GitHub Actions деплоить в AWS без access keys?
> IAM OIDC identity provider для `token.actions.githubusercontent.com` + роль с trust policy на `AssumeRoleWithWebIdentity` с условиями `aud` и `sub` (репозиторий/ветка/environment).

> [!question]- Что такое confused deputy и как от него защищает trust policy?
> Сервис с широкими правами выполняет действие от имени чужого клиента. Условия `aws:SourceArn`/`aws:SourceAccount` (или `sts:ExternalId` для третьих сторон) привязывают assume к конкретному источнику.

## Задание

- [ ] В `infra/iam.tf` (или пока JSON-файлах) описать: `orderapi-task-role` (S3 `PutObject` только в `orderflow-invoices/*`, `sqs:SendMessage` только в `orders-placed`), `orderapi-execution-role`, `invoice-worker-lambda-role`.
- [ ] Прогнать каждую политику через `aws accessanalyzer validate-policy` и исправить предупреждения.
- [ ] Настроить OIDC-роль деплоя для своего CI (GitHub или Bitbucket Pipelines — у Bitbucket свой OIDC-провайдер ⚠️ проверь URL issuer в настройках репозитория).
- [ ] В `docs/exam-notes.md` нарисовать evaluation logic по памяти.
