[[09 — Observability — CloudWatch, X-Ray, OpenTelemetry|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Resilience и Disaster Recovery]]

# Урок 10 — Security services: KMS, Secrets Manager, WAF, Shield, GuardDuty, Security Hub

> [!summary] Коротко
> После IAM и сети (уроки 02–03) остаются четыре вопроса безопасности, и на каждый у AWS есть сервис. **Как шифровать?** — KMS (ключи, envelope encryption, key policies) и ACM (TLS-сертификаты). **Где хранить секреты?** — Secrets Manager (ротация) или SSM Parameter Store (дешевле, без ротации). **Как отбиваться от атак на периметре?** — WAF (L7-правила) и Shield (DDoS). **Как заметить, что нас уже взломали или мы сами настроили дыру?** — GuardDuty (угрозы), Inspector (уязвимости), Macie (PII в S3), Config (комплаенс), Security Hub (единая панель и стандарты). Домен Security на экзамене весит 30 %, и половина его — эти сервисы.

**SAA-домен:** 1 — Secure. **⏱️ 3 ч**

## Цель

- Понимать envelope encryption и разницу AWS owned / AWS managed / customer managed keys.
- Убрать все секреты из конфигурации OrderFlow: Secrets Manager + ротация пароля Aurora.
- Поставить WAF с managed rules и rate limiting перед ALB/CloudFront.
- Включить детективный контур: GuardDuty, Security Hub, Config, Inspector.

## Термины

- **KMS key** — логический ключ (материал никогда не покидает HSM KMS в открытом виде); symmetric (AES-256) или asymmetric (RSA/ECC), HMAC.
- **AWS owned / AWS managed (`aws/s3`) / customer managed key (CMK)** — невидимый тебе / видимый, но без контроля политики / полный контроль: key policy, ротация, отключение, cross-account.
- **Envelope encryption** — данные шифруются data key, data key шифруется KMS-ключом; KMS видит только маленький ключ.
- **Key policy** — resource policy ключа; без неё IAM-права на ключ не работают.
- **Grants** — временные делегирования прав на ключ (используют сервисы, например EBS).
- **Multi-Region keys** — один ключевой материал в нескольких регионах (для DR и глобальных таблиц).
- **CloudHSM** — выделенный HSM, ты управляешь ключами полностью (FIPS 140-3 L3 ⚠️) — для строгих регуляторных требований.
- **Secrets Manager** — секреты с ротацией (Lambda-ротатор, managed rotation для RDS), репликацией между регионами, versioning stages (`AWSCURRENT`, `AWSPENDING`).
- **Parameter Store** — иерархия параметров (`/orderflow/prod/…`), `SecureString` через KMS, бесплатный standard tier.
- **WAF** — web ACL с правилами (managed rule groups, rate-based, geo, IP sets, Bot Control, ATP/ACFP) на CloudFront, ALB, API Gateway, AppSync, Cognito, App Runner ⚠️.
- **Shield Standard / Advanced** — бесплатная защита L3/L4 для всех / платная с DRT, cost protection и L7-автоматизацией.
- **GuardDuty** — ML/правила по CloudTrail, VPC Flow Logs, DNS logs, + защиты S3, EKS, RDS, Lambda, Runtime Monitoring, Malware Protection.
- **Security Hub** — агрегирует findings, проверяет стандарты (AWS Foundational Security Best Practices, CIS), делегированный администратор в организации ⚠️ (сервис переработан в 2025 — проверь текущую модель цен и функций).

## Теория

### Envelope encryption

```mermaid
sequenceDiagram
    participant App as OrderApi
    participant KMS
    participant S3 as Хранилище
    App->>KMS: GenerateDataKey(KeyId)
    KMS-->>App: plaintext DK + encrypted DK
    App->>App: AES-GCM(data, plaintext DK)<br/>затереть plaintext DK
    App->>S3: ciphertext + encrypted DK
    Note over App,S3: Чтение: Decrypt(encrypted DK) в KMS → расшифровать локально
```

Почему так: KMS шифрует напрямую не больше 4 КБ и тарифицирует запросы; envelope позволяет шифровать гигабайты локально и одним `Decrypt` за сессию. Именно так работают SSE-KMS в S3, EBS, RDS. Для своего кода — **AWS Encryption SDK** (есть для .NET ⚠️ `AWS.Cryptography.EncryptionSDK`) с кэшированием data keys.

### Какой ключ выбрать

| Требование | Ключ |
|---|---|
| «Просто зашифровать» | AWS managed / SSE-S3 |
| Аудит каждого использования, отключение ключа как kill switch, cross-account доступ, своя ротация | Customer managed key |
| Ключ сгенерирован у нас / импорт материала (BYOK) | CMK с imported key material |
| Ключ вне AWS, внешнее HSM | External Key Store (XKS) |
| Выделенный HSM, полный контроль | CloudHSM (+ custom key store KMS) |

Ротация CMK: автоматическая (по умолчанию ежегодно, настраивается 90–2560 дней ⚠️), старые версии материала сохраняются — ранее зашифрованное читается. Удаление ключа — только с ожиданием 7–30 дней; удалённый ключ = безвозвратно потерянные данные.

### Secrets Manager vs Parameter Store

| | Secrets Manager | Parameter Store |
|---|---|---|
| Цена | за секрет/мес + за API-вызовы | standard — бесплатно, advanced — платно |
| Ротация | встроенная (RDS/Aurora — managed) | нет |
| Межрегион | репликация секрета | нет |
| Размер | до 64 КБ | 4 КБ standard / 8 КБ advanced |
| Кейс | пароли БД, API-ключи партнёров | конфигурация, feature flags, некритичные значения |

Для RDS/Aurora — **managed master user password** (`manage_master_user_password = true`): пароль создаёт и ротирует сам RDS в Secrets Manager.

### WAF: что включать по умолчанию

1. `AWSManagedRulesCommonRuleSet` (OWASP-подобный базовый), `KnownBadInputsRuleSet`, `SQLiRuleSet`, `AmazonIpReputationList`.
2. **Rate-based rule** — например, 1 000 запросов / 5 мин с IP на `/api/*`, отдельный жёсткий лимит на `/login`.
3. Geo-match, если бизнес работает в одной стране.
4. Bot Control / ATP (account takeover prevention) — для логинов, платно.
5. Сначала режим **Count**, анализ логов WAF, затем Block — managed rules ломают легитимные запросы (большие формы Umbraco back-office, rich text) ⚠️ — исключай back-office пути отдельным правилом или отдельным ACL.

### Детективный контур

```mermaid
flowchart LR
    CT[CloudTrail] & FL[VPC Flow Logs] & DNS[DNS logs] --> GD[GuardDuty]
    ECR[ECR images] & EC2[EC2] & LAM[Lambda] --> INS[Inspector]
    S3[S3 buckets] --> MAC[Macie]
    RES[Ресурсы] --> CFG[AWS Config rules]
    GD & INS & MAC & CFG --> SH[Security Hub]
    SH --> EB[EventBridge] --> AUTO[Автоматизация: SNS, Lambda-ремедиация, тикет]
```

В организации все эти сервисы включаются через **delegated administrator** в security-аккаунте и автоматически покрывают новые аккаунты (урок 14).

## Практика

Секреты в ECS — через `secrets` в task definition (урок 04), значение попадает в env при старте. Для «живого» обновления без рестарта — читать из Secrets Manager с кэшем:

```csharp
// dotnet add package AWSSDK.SecretsManager.Caching  ⚠️ проверь совместимость с SDK v4
using Amazon.SecretsManager.Extensions.Caching;

builder.Services.AddSingleton<ISecretsManagerCache>(sp =>
    new SecretsManagerCache(sp.GetRequiredService<IAmazonSecretsManager>(),
        new SecretCacheConfiguration { CacheItemTTL = 300_000 })); // 5 мин, в мс

public sealed class PartnerApiKeyProvider(ISecretsManagerCache cache)
{
    public Task<string> GetAsync() => cache.GetSecretString("orderflow/prod/payment-provider-api-key");
}
```

Конфигурация из Parameter Store как обычный `IConfiguration`:

```csharp
// dotnet add package Amazon.Extensions.Configuration.SystemsManager
builder.Configuration.AddSystemsManager($"/orderflow/{builder.Environment.EnvironmentName}/",
    reloadAfter: TimeSpan.FromMinutes(5));
// /orderflow/Production/Invoices/Bucket → cfg["Invoices:Bucket"]
```

Data Protection keys ASP.NET Core в SSM с шифрованием KMS (для нескольких инстансов за ALB):

```csharp
// dotnet add package Amazon.AspNetCore.DataProtection.SSM
builder.Services.AddDataProtection()
    .PersistKeysToAWSSystemsManager("/orderflow/prod/dataprotection");
```

Key policy CMK для счетов (ключевые части):

```json
{
  "Statement": [
    { "Sid": "AccountAdmin", "Effect": "Allow",
      "Principal": { "AWS": "arn:aws:iam::123456789012:root" }, "Action": "kms:*", "Resource": "*" },
    { "Sid": "AppUse", "Effect": "Allow",
      "Principal": { "AWS": ["arn:aws:iam::123456789012:role/orderapi-task", "arn:aws:iam::123456789012:role/invoice-worker"] },
      "Action": ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey*"], "Resource": "*",
      "Condition": { "StringEquals": { "kms:ViaService": "s3.eu-central-1.amazonaws.com" } } }
  ]
}
```

`kms:ViaService` разрешает использование ключа только через S3 — роль не сможет расшифровать что-то напрямую.

WAF (Terraform, фрагмент):

```hcl
resource "aws_wafv2_web_acl" "orderflow" {
  name  = "orderflow"
  scope = "REGIONAL" # для CloudFront — "CLOUDFRONT" и регион us-east-1
  default_action {
    allow {}
  }
  rule {
    name     = "common"
    priority = 10
    override_action {
      count {} # сначала наблюдаем
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesCommonRuleSet"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "common"
      sampled_requests_enabled   = true
    }
  }
  rule {
    name     = "rate-limit"
    priority = 20
    action {
      block {}
    }
    statement {
      rate_based_statement {
        limit              = 1000
        aggregate_key_type = "IP"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "rate"
      sampled_requests_enabled   = true
    }
  }
  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "orderflow"
    sampled_requests_enabled   = true
  }
}
```

## Грабли

> [!warning] Key policy без root-statement
> Убрал `arn:aws:iam::<account>:root` из key policy и ошибся в остальном — ключ стал неуправляемым; восстановление — только через AWS Support. Не удаляй административный statement.

> [!warning] Секреты в переменных окружения Lambda «как есть»
> Env шифруется, но видна всем с `lambda:GetFunctionConfiguration`. Секреты — в Secrets Manager (+ Parameters and Secrets Lambda Extension для кэширования).

> [!warning] WAF сразу в Block
> Managed rules на Umbraco back-office блокируют сохранение контента (SQLi/XSS-ложные срабатывания на HTML). Count → анализ → исключения → Block.

> [!warning] GuardDuty включён — и никто не смотрит
> Findings без маршрута (EventBridge → SNS/тикет) бесполезны. Детекция без реакции — театр.

## 💡 Архитектор-угол

Безопасность — это **превентивные guardrails + детекция + реакция**. Превентивно — SCP, Block Public Access, шифрование по умолчанию, отсутствие долгоживущих ключей; детекция — GuardDuty/Security Hub/Config во всех аккаунтах через delegated admin; реакция — EventBridge-правила с автоматической ремедиацией и runbook. Для агентства, которое регулярно проходит pentest у заказчиков (и держит свой чек-лист типовых находок), стандартный WAF-модуль и Security Hub-отчёт по FSBP — сильный аргумент в продаже.

## Самопроверка

> [!question]- Требуется аудит каждого использования ключа шифрования и возможность мгновенно «отключить» доступ к данным. Какой ключ?
> Customer managed KMS key: все вызовы в CloudTrail, `DisableKey` блокирует расшифровку. AWS managed key нельзя отключить или управлять его политикой.

> [!question]- Пароль БД должен автоматически меняться каждые 30 дней без простоя приложения. Сервис?
> Secrets Manager с ротацией (для RDS/Aurora — managed rotation); приложение читает секрет из Secrets Manager с кэшем и ретраем при ошибке аутентификации.

> [!question]- Сайт получает HTTP-флуд с тысяч IP и SQL-инъекции. Что поставить?
> AWS WAF на CloudFront/ALB: managed rules (SQLi, Common), rate-based правило; Shield Standard уже защищает L3/L4; при крупных атаках и нужде в DRT/cost protection — Shield Advanced.

> [!question]- Нужно обнаружить EC2, общающийся с известным командным сервером майнинга. Сервис?
> GuardDuty — анализирует VPC Flow Logs и DNS-запросы, имеет threat intelligence.

> [!question]- Найти бакеты с персональными данными (номера паспортов, кредитные карты). Сервис?
> Amazon Macie.

> [!question]- Чем Secrets Manager отличается от Parameter Store SecureString?
> Secrets Manager — встроенная ротация, репликация между регионами, больший размер, платный. Parameter Store — дешевле/бесплатно, иерархия конфигурации, без ротации.

## Задание

- [ ] Создать CMK `orderflow-data` с политикой из практики, использовать для S3-счетов (Bucket Key) и Aurora.
- [ ] Перевести Aurora на managed master password, OrderApi — на чтение секрета; убедиться, что в репозитории и task definition нет ни одного секрета.
- [ ] Поставить WAF на ALB: managed rules в Count, rate limit в Block; прогнать `k6` и увидеть блокировку.
- [ ] Включить GuardDuty, Security Hub (FSBP), Config, Inspector в лабе; разобрать топ-5 findings и исправить через Terraform.
