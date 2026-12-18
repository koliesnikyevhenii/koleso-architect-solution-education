[[02 — GitHub Actions и Bitbucket Pipelines для .NET|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Progressive delivery — blue-green, canary, feature flags, slots]]

# Урок 3 — OIDC federation и секреты в CI

> [!summary] Коротко
> Долгоживущий ключ облака в переменных CI (`AWS_SECRET_ACCESS_KEY`, `AZURE_CLIENT_SECRET`, publish profile App Service) — самый частый путь компрометации всего облака через pipeline. Замена — **OIDC federation**: CI-провайдер подписывает JWT о конкретном run (репо, ветка, окружение), облако проверяет подпись и **условия на claims** и выдаёт короткоживущие credentials на 15–60 минут. Секретов для хранения и ротации нет; украденный токен бесполезен через час и только для одного scope.

## Цель

Настроить деплой из GitHub Actions в AWS и Azure без ключей, правильно ограничить trust по `sub`/environment, понять, что делать с Bitbucket и с секретами, которые всё-таки нужны приложению.

## Термины

- **OIDC token (ID token)** — JWT, выданный CI-провайдером: `iss`, `aud`, `sub`, + кастомные claims (`repository`, `ref`, `environment`, `job_workflow_ref`).
- **Identity provider (IdP) в облаке** — AWS IAM OIDC provider / Entra ID federated identity credential.
- **Trust policy** (AWS) — кто может `sts:AssumeRoleWithWebIdentity` на роль.
- **Federated identity credential (FIC)** (Azure) — связка `issuer + subject + audience` на App registration или user-assigned managed identity.
- **Flexible FIC** ⚠️ — Entra-функция с выражениями/wildcard по claims (preview на момент написания; проверь статус).
- **Subject claim** — главный предмет условий: у GitHub `repo:org/repo:environment:prod` или `repo:org/repo:ref:refs/heads/main`.
- **Secret sprawl** — секреты, размазанные по CI-переменным, `.env`, чатам.

## Теория

### Поток

```mermaid
sequenceDiagram
    participant J as CI job
    participant P as CI OIDC issuer<br/>(token.actions.githubusercontent.com)
    participant C as Cloud STS / Entra ID
    participant R as Ресурсы (ECR, App Service)
    J->>P: запросить ID token (aud = sts.amazonaws.com / api://AzureADTokenExchange)
    P-->>J: JWT {iss, sub=repo:org/orderflow:environment:prod, ...}
    J->>C: обмен JWT на credentials
    C->>P: JWKS — проверить подпись
    C->>C: проверить iss, aud, sub/условия
    C-->>J: временные credentials (≤ 1 ч)
    J->>R: деплой
```

### Что ограничивать

| Claim | Значение | Почему важно |
|---|---|---|
| `aud` | `sts.amazonaws.com` / `api://AzureADTokenExchange` | Токен для одного облака не принимается другим |
| `sub` | `repo:org/orderflow:environment:prod` | Только job, привязанный к GitHub environment `prod` (с required reviewers) |
| `repository_owner_id` / `repository_id` ⚠️ | числовые ID | Защита от пересоздания репо с тем же именем |
| `job_workflow_ref` | `org/ci-templates/.github/workflows/deploy.yml@refs/tags/v3` | Только доверенный reusable workflow может деплоить |

Главное правило: **одна роль/identity на окружение**. Роль `orderflow-deploy-prod` доверяет только `environment:prod`, роль `orderflow-deploy-dev` — `ref:refs/heads/*`. Никогда `repo:org/*` или `StringLike sub: *`.

### А секреты приложения?

OIDC закрывает доступ **CI → облако**. Секреты **приложения** (строка подключения к партнёрскому API, ключ Stripe) — в Key Vault / Secrets Manager, а приложение читает их через managed identity / IAM role ([[Azure для архитектора — курс/00 — Оглавление|Azure-курс]], урок 3). В CI-переменных остаются только не-секреты (имя ресурса, region).

## Практика

### AWS: роль для GitHub Actions

Terraform (см. [[Terraform — обучающий гайд]]):

```hcl
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  # thumbprint_list больше не обязателен для GitHub — AWS проверяет по доверенным CA ⚠️
}

data "aws_iam_policy_document" "trust_prod" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:acme/orderflow:environment:prod"]
    }
  }
}

resource "aws_iam_role" "deploy_prod" {
  name                 = "orderflow-deploy-prod"
  assume_role_policy   = data.aws_iam_policy_document.trust_prod.json
  max_session_duration = 3600
}
```

Workflow:

```yaml
jobs:
  deploy-prod:
    runs-on: ubuntu-latest
    environment: prod            # → sub = repo:acme/orderflow:environment:prod
    permissions:
      id-token: write            # без этого токен не выдаётся
      contents: read
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/orderflow-deploy-prod
          aws-region: eu-central-1
          role-session-name: gh-${{ github.run_id }}
      - run: aws sts get-caller-identity
      - run: aws ecs update-service --cluster orderflow --service orders-api --force-new-deployment
```

### Azure: federated credential на managed identity

```bash
# user-assigned MI для деплоя prod (не App registration — меньше объектов, нет секрета даже как опции)
az identity create -g rg-orderflow-ci -n id-orderflow-deploy-prod

az identity federated-credential create \
  -g rg-orderflow-ci --identity-name id-orderflow-deploy-prod \
  -n gh-prod \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:acme/orderflow:environment:prod \
  --audiences api://AzureADTokenExchange

# RBAC: только на нужный resource group / app, не Contributor на подписку
az role assignment create \
  --assignee $(az identity show -g rg-orderflow-ci -n id-orderflow-deploy-prod --query principalId -o tsv) \
  --role "Website Contributor" \
  --scope $(az webapp show -g rg-sitehub-prod -n sitehub-public --query id -o tsv)
```

```yaml
  deploy-sitehub:
    runs-on: ubuntu-latest
    environment: prod
    permissions: { id-token: write, contents: read }
    steps:
      - uses: azure/login@v2
        with:
          client-id: ${{ vars.AZURE_CLIENT_ID }}        # clientId MI — не секрет
          tenant-id: ${{ vars.AZURE_TENANT_ID }}
          subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}
      - uses: azure/webapps-deploy@v3
        with:
          app-name: sitehub-public
          slot-name: staging
          package: ./publish
```

Лимит Entra: ⚠️ до 20 FIC на одну identity — поэтому «одна identity на окружение», а не одна на все ветки.

### Bitbucket Pipelines

```yaml
- step:
    name: Deploy prod (AWS)
    deployment: production
    oidc: true
    script:
      - export AWS_ROLE_ARN=arn:aws:iam::123456789012:role/orderflow-deploy-prod
      - export AWS_WEB_IDENTITY_TOKEN_FILE=$(pwd)/web-identity-token
      - echo $BITBUCKET_STEP_OIDC_TOKEN > $AWS_WEB_IDENTITY_TOKEN_FILE
      - aws sts get-caller-identity
```

Issuer Bitbucket: `https://api.bitbucket.org/2.0/workspaces/<workspace>/pipelines-config/identity/oidc`, audience — `ari:cloud:bitbucket::workspace/<workspace-uuid>` (или кастомный через `oidc: audiences:`), `sub` — `{repoUuid}:{stepUuid}` или с deployment environment UUID ⚠️ (формат сверяй в support.atlassian.com «Integrate Pipelines with resource servers using OIDC»). В trust policy AWS ограничивай по `sub` с UUID репозитория и environment.

> [!warning] Bitbucket → Azure: не подтверждено
> На 2026-12-18 официального гайда Atlassian для Azure нет; в 2024 сотрудник Atlassian писал, что токены Bitbucket нельзя использовать для входа в Azure (тикет BCLOUD-22206). Возможный путь — `az login --service-principal -u <clientId> --tenant <tenant> --federated-token $BITBUCKET_STEP_OIDC_TOKEN` с FIC, где subject/audience точно совпадают с claims, но это ⚠️ **не проверено**. Если не работает — fallback: self-hosted runner в Azure с managed identity, либо client secret с коротким сроком + ротация из Key Vault, и ADR о принятом риске.

## Грабли

> [!warning] Слишком широкий `sub`
> `StringLike repo:acme/*` = любой репозиторий организации (включая только что созданный стажёром) может получить prod-роль.

> [!warning] Trust на ветку вместо environment
> `ref:refs/heads/main` — любой, кто может пушить в main (или workflow, триггерящийся на main), получает prod. `environment:prod` + required reviewers в GitHub — дополнительный человеческий gate.

> [!warning] `pull_request` и OIDC
> Для PR из форков `id-token: write` не выдаётся; для PR из веток — `sub` будет `repo:...:pull_request`. Никогда не доверяй этому subject prod-роли.

> [!warning] Publish profile App Service
> Скачанный publish profile = basic auth (SCM) пароль. Отключи SCM/FTP basic auth на App Service и используй только Entra-деплой.

> [!warning] Широкие роли
> OIDC без least privilege — просто удобный способ отдать `Owner` на подписку. Scope — resource group или конкретный ресурс.

## 💡 Архитектор-угол

Сформулируй политику: «**ноль долгоживущих облачных ключей в CI**» и меряй её — инвентаризация секретов во всех Bitbucket/GitHub репозиториях агентства обычно даёт неприятную цифру. Trust-конфигурация (роли, FIC) должна жить в IaC рядом с инфраструктурой проекта, а не создаваться руками в портале. Для мульти-клиентского агентства: отдельная identity на клиента × окружение — это ограничивает blast radius утечки одного pipeline одним клиентом.

## Самопроверка

> [!question]- Почему OIDC безопаснее, чем секрет в CI-переменной, если CI всё равно может деплоить?
> Нет долгоживущего секрета для кражи; токен живёт ≤ 1 ч, привязан к конкретному repo/environment условиями; не нужна ротация; доступ легко отозвать удалением trust.

> [!question]- Какой `sub` у GitHub job с `environment: prod`?
> `repo:<owner>/<repo>:environment:prod` — environment перекрывает ref.

> [!question]- Что произойдёт, если забыть `permissions: id-token: write`?
> Action не сможет запросить OIDC token и упадёт (нет `ACTIONS_ID_TOKEN_REQUEST_URL`).

> [!question]- OIDC решил секреты CI. Где хранить секрет партнёрского API для приложения?
> В Key Vault / Secrets Manager; приложение читает через managed identity / IAM role. В CI — только имя ресурса.

> [!question]- Почему отдельная identity на окружение?
> Разный scope RBAC, разные условия trust, лимит FIC; компрометация dev-пайплайна не даёт доступа в prod.

## Задание

- [ ] Создать OIDC provider + роли `orderflow-deploy-dev/prod` в AWS (Terraform) с `sub` по environment.
- [ ] Создать user-assigned MI + FIC для деплоя SiteHub в слот `staging`; удалить publish profile и отключить basic auth.
- [ ] Проверить негатив: job без `environment: prod` пытается взять prod-роль — должен получить `AccessDenied`.
- [ ] Bitbucket: настроить OIDC → AWS; попробовать Bitbucket → Azure и записать результат (работает / нет) в ADR-002 «Доступ CI к облаку».
