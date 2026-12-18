[[06 — Zero Trust и сетевая сегментация|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Software Supply Chain Security]]

# Урок 7 — Secrets и ключи

> [!summary] Коротко
> Лучший секрет — тот, которого нет. Иерархия предпочтений архитектора: **1) identity вместо секрета** (managed identity, workload identity federation, IAM roles) → **2) секрет в хранилище** (Key Vault, AWS Secrets Manager) с автоматической ротацией → **3) секрет в конфигурации платформы** (App Service settings / Key Vault references) → **никогда**: в репозитории, `appsettings.json`, CI-переменных «навсегда», Slack. Ключи шифрования живут в KMS/Key Vault и используются через **envelope encryption**.

## Цель

Уметь спроектировать хранение и ротацию секретов для проекта на Azure и AWS, убрать долгоживущие секреты из CI и приложений, правильно настроить ASP.NET Core Data Protection в многоинстансовом Umbraco.

## Термины

- **Secret** — то, что даёт доступ: пароль, API key, client secret, connection string, signing key.
- **Managed identity** (Azure) / **IAM role** (AWS) — identity ресурса, токены выдаёт платформа, секрета нет.
- **Workload identity federation** — внешняя система (GitHub Actions, Bitbucket Pipelines, Kubernetes) обменивает свой OIDC-токен на облачный токен без хранения секрета.
- **Rotation** — регулярная замена секрета; **dual secret** — два действующих значения на время перехода.
- **KEK / DEK** — Key Encryption Key (в KMS) / Data Encryption Key (шифрует данные).
- **Data Protection key ring** — ключи ASP.NET Core для cookie, antiforgery, `IDataProtector`.
- **Secret sprawl** — один секрет скопирован в десяток мест.

## Теория

### Иерархия: убрать → спрятать → ротировать

```mermaid
flowchart TD
    Q{Нужен доступ<br/>к ресурсу} --> A{Ресурс поддерживает<br/>Entra ID / IAM auth?}
    A -- да --> MI[Managed identity / IAM role<br/>секрета нет]
    A -- нет --> B{Это CI/CD или k8s?}
    B -- да --> WIF[Workload identity federation<br/>OIDC → короткий токен]
    B -- нет --> C[Секрет в Key Vault /<br/>Secrets Manager]
    C --> R{Можно ротировать<br/>автоматически?}
    R -- да --> AR[Автоматическая ротация<br/>dual secret]
    R -- нет --> MR[Ручная ротация по runbook<br/>+ алерт на возраст]
```

### Что поддерживает identity вместо секрета

| Ресурс | Azure | AWS |
|---|---|---|
| SQL | Azure SQL — Entra auth, managed identity | RDS — IAM database authentication (MySQL/Postgres) ⚠️ для SQL Server нет |
| Blob/S3 | RBAC (`Storage Blob Data Contributor`) | IAM role policy |
| Очереди | Service Bus RBAC | SQS IAM |
| LLM | Azure OpenAI / Foundry RBAC | Bedrock IAM |
| Внешний SaaS (Anthropic API, платёжка, SMTP) | Только секрет → Key Vault | Только секрет → Secrets Manager |

### Ротация

- **Azure Key Vault**: версии секретов, Event Grid событие `SecretNearExpiry` → Function, которая создаёт новый ключ у провайдера и пишет новую версию ⚠️ (имя события сверить). App Service **Key Vault references** подтягивают новую версию (если в ссылке нет версии) — с задержкой до ~24 ч или после рестарта ⚠️.
- **AWS Secrets Manager**: встроенная ротация через Lambda (стратегии single user / alternating users), для RDS — managed rotation. Клиентам — кеш с TTL, чтобы подхватить новое значение.
- **Dual secret**: провайдер должен принимать старый и новый ключ одновременно, иначе ротация = даунтайм.

### Ключи шифрования: envelope encryption

```mermaid
sequenceDiagram
    participant App
    participant KMS as KMS / Key Vault (KEK)
    participant DB as Хранилище
    App->>KMS: GenerateDataKey
    KMS-->>App: DEK (plaintext) + DEK (зашифр. KEK)
    App->>App: шифрует данные DEK (AES-GCM), стирает plaintext DEK
    App->>DB: ciphertext + зашифрованный DEK
    Note over App,KMS: Чтение: Decrypt(зашифр. DEK) → DEK → расшифровка данных
```

KEK никогда не покидает HSM/KMS; ротация KEK не требует перешифровки всех данных — только перешифровку DEK. Это же лежит в основе customer-managed keys (CMK) у Azure SQL TDE, Storage, S3 SSE-KMS (урок 9).

## Практика

**Azure**: конфигурация из Key Vault по managed identity и SQL без пароля:

```csharp
// пакеты: Azure.Identity, Azure.Extensions.AspNetCore.Configuration.Secrets
var credential = builder.Environment.IsDevelopment()
    ? new DefaultAzureCredential()                      // az login / VS у разработчика
    : new ManagedIdentityCredential(ManagedIdentityId.SystemAssigned); // ⚠️ API Azure.Identity 1.12+

builder.Configuration.AddAzureKeyVault(
    new Uri(builder.Configuration["KeyVault:Uri"]!), credential);

// Connection string без пароля:
// "Server=tcp:sql-portal-prod.database.windows.net;Database=portal;Authentication=Active Directory Managed Identity;Encrypt=True"
```

**Data Protection** в многоинстансовом Umbraco/BFF — ключи общие для всех инстансов и защищены ключом в Key Vault. Без этого после рестарта или scale-out пользователи разлогиниваются, а antiforgery-токены ломаются:

```csharp
// пакеты: Azure.Extensions.AspNetCore.DataProtection.Blobs / .Keys
builder.Services.AddDataProtection()
    .SetApplicationName("agency-portal")               // одинаково на всех инстансах
    .PersistKeysToAzureBlobStorage(new Uri(cfg["DataProtection:BlobUri"]!), credential)
    .ProtectKeysWithAzureKeyVault(new Uri(cfg["DataProtection:KeyUri"]!), credential);
```

**AWS**: секрет из Secrets Manager с кешем (сервис работает под IAM role задачи ECS):

```csharp
// пакет: AWSSDK.SecretsManager (+ AWSSDK.SecretsManager.Caching ⚠️)
builder.Services.AddSingleton<IAmazonSecretsManager>(new AmazonSecretsManagerClient());
builder.Services.AddSingleton(sp =>
    new SecretsManagerCache(sp.GetRequiredService<IAmazonSecretsManager>(),
        new SecretCacheConfiguration { CacheItemTTL = 300_000 })); // 5 мин — подхват ротации

app.MapPost("/chat", async (SecretsManagerCache cache, ChatRequest req) =>
{
    var apiKey = await cache.GetSecretString("prod/portal/anthropic");
    // ...
});
```

**CI без секретов** — GitHub Actions → Azure через OIDC (federated credential на app registration):

```yaml
permissions:
  id-token: write
  contents: read
steps:
  - uses: azure/login@v2
    with:
      client-id: ${{ vars.AZURE_CLIENT_ID }}     # не секрет
      tenant-id: ${{ vars.AZURE_TENANT_ID }}
      subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}
```

Аналогично `aws-actions/configure-aws-credentials` с `role-to-assume`; Bitbucket Pipelines тоже выдаёт OIDC-токен ⚠️ (проверь настройку для вашего workspace).

## Грабли

> [!warning] `DefaultAzureCredential` в проде
> Перебирает цепочку источников: медленный старт и неожиданная identity (например, переменные окружения разработчика в контейнере). В проде — явный `ManagedIdentityCredential`.

> [!warning] Секрет в истории git
> Удаление файла не удаляет секрет из истории и форков. Скомпрометированный секрет **ротируется**, а не «вычищается».

> [!warning] Data Protection по умолчанию на App Service
> Ключи в локальной папке инстанса: scale-out или слот-свап — и cookie/antiforgery ломаются. Ключи хранятся централизованно и шифруются.

> [!warning] Один Key Vault на все окружения
> Dev-доступ к vault, где лежат prod-секреты, — дыра. Vault на окружение (и на чувствительную систему), RBAC-модель, без access policies.

> [!warning] LLM API key в клиенте
> Ключ Anthropic/OpenAI в JS-бандле или мобильном приложении будет украден за часы. Только серверный вызов с квотами.

## 💡 Архитектор-угол

Сделай «нет секретов в коде и CI» **стандартом агентства**: шаблон проекта с managed identity, Key Vault, Data Protection и OIDC-деплоем. Для каждого оставшегося секрета веди **реестр**: где хранится, кто владелец, как ротируется, когда последний раз. Это ровно то, о чём спросят на security-ревью клиента и что системно закрывает типовую находку пентеста «ключи/секреты в коде».

## Самопроверка

> [!question]- Какой порядок предпочтений для доступа сервиса к ресурсу?
> Identity без секрета (managed identity / IAM role / federation) → секрет в хранилище с автоматической ротацией → ручная ротация по runbook.

> [!question]- Что такое envelope encryption и зачем она?
> Данные шифруются DEK, DEK — KEK в KMS. KEK не покидает KMS, ротация KEK требует перешифровки только DEK, доступ контролируется политикой KMS.

> [!question]- Почему Data Protection требует настройки в многоинстансовом Umbraco?
> Cookie и antiforgery-токены защищены ключами key ring; разные или потерянные ключи на инстансах = невалидные cookie и токены.

> [!question]- Как деплой из CI обходится без секрета облака?
> Workload identity federation: CI выдаёт OIDC-токен, облако по доверенной federated credential обменивает его на короткоживущий токен.

> [!question]- Что делать, если секрет попал в публичный репозиторий?
> Немедленно ротировать (отозвать), проверить логи использования, затем почистить историю; считать секрет скомпрометированным.

## Задание

- [ ] Составь реестр секретов Agency Portal (`docs/security/secrets-register.md`): что можно заменить identity, что остаётся секретом, как ротируется.
- [ ] Переведи доступ к SQL и Blob на managed identity, Anthropic key — в Key Vault.
- [ ] Настрой Data Protection с Blob + Key Vault и проверь, что cookie живёт после рестарта двух инстансов.
- [ ] Настрой деплой лабы из CI через OIDC без секретов.
