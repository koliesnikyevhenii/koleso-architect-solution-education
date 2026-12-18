# Terraform — обучающий гайд

> [!summary] Коротко
> Terraform — инструмент Infrastructure as Code: ты описываешь желаемую инфраструктуру декларативной конфигурацией, а Terraform сравнивает её с state и предлагает план изменений. Provider общается с AWS/Azure/другой платформой. Terraform создаёт инфраструктуру, но обычно не заменяет CI/CD и управление конфигурацией приложения.

## Основные понятия

| Понятие | Роль |
|---|---|
| Provider | Плагин для API платформы, например AWS/Azure |
| Resource | Объект, которым Terraform управляет |
| Data source | Чтение существующего объекта/данных |
| Variable | Входное значение конфигурации |
| Output | Значение, показываемое после применения |
| Module | Повторно используемый набор Terraform-файлов |
| State | Сопоставление ресурсов Terraform с реальными объектами и атрибутами |
| Plan | Предпросмотр ожидаемых изменений |
| Backend | Место хранения state и, в командном режиме, механизм совместной работы/блокировок |

## Рабочий цикл

1. Написать `.tf` конфигурацию.
2. `terraform init` — получить provider/module и инициализировать backend.
3. `terraform fmt` и `terraform validate`.
4. `terraform plan` — внимательно проверить операции.
5. `terraform apply` — применить одобренный план.
6. Изменять инфраструктуру через конфигурацию и снова просматривать plan.
7. Для учебных ресурсов `terraform destroy` и проверить, что они удалены.

## Лабораторный трек

### 1. HCL и локальный старт

Установи Terraform CLI и пройди официальный локальный/Docker getting started. Освой блоки `terraform`, `provider`, `resource`, `variable`, `output`, выражения, `for_each` и references между ресурсами.

### 2. План и граф зависимостей

Создай ресурсы в sandbox либо используй локальный provider. Измени tag/name, запусти plan и определи, что будет обновлено на месте, а что требует пересоздания. Научись читать `+`, `~`, `-`, `-/+` и зависимости.

### 3. Переменные и окружения

Добавь типизированные переменные, defaults и validation. Используй `*.tfvars` для не секретных окруженческих значений. Не помещай реальные ключи, пароли и приватные данные в репозиторий или Terraform state.

### 4. State

Посмотри state на локальном учебном окружении. Пойми, почему нельзя редактировать его вручную и почему удаление state не удаляет реальные ресурсы, а лишь теряет привязку. Изучи remote state, locking, versioning, encryption at rest, access control и backup прежде, чем работать командой.

### 5. Модули

Вынеси небольшую повторяемую конфигурацию в module с inputs/outputs. Создай root module для dev и вызываемый child module. Не превращай каждую строку в модуль: модуль должен давать ясную границу повторного использования.

### 6. AWS как знакомый контекст

В sandbox опиши небольшой набор ресурсов, например S3 bucket и минимальные настройки доступа. Для сети/EC2 избегай публичного доступа по умолчанию и учитывай стоимость. Не применяй учебный код к реальному аккаунту без review plan, IAM ограничений и бюджетных лимитов.

### 7. Drift и импорт

Измени ресурс вручную в sandbox, затем выполни plan и объясни обнаруженный drift. Изучи import существующего ресурса в Terraform; после import код и state должны описывать один и тот же объект.

## Безопасность и эксплуатационные правила

> [!warning] State может содержать секреты
> Даже если значение помечено `sensitive`, это в первую очередь скрывает вывод; оно может присутствовать в state. Защищай backend, ограничивай IAM, не коммить `.tfstate` и проверяй журналы/артефакты CI.

- Фиксируй версии provider и коммить dependency lock file.
- Проверяй plan перед apply; особенно операции удаления и замены.
- Не используй широкие credentials и долгоживущие cloud keys в CI, если есть безопасная федерация ролей.
- Храни общий state удалённо с блокировкой, версионированием и контролем доступа.
- Не запускай `apply` автоматически из ветки/PR без подходящего review и политики.
- Разделяй state по реальным границам владения и blast radius.
- Terraform не обязан быть единственным способом управления всеми аспектами приложения.

## Командный трек: Terraform как часть платформы

> [!info] Дополнение 2026-12-18
> Разделы ниже — для уровня архитектора: Terraform в CI, политики, модули как продукт и выбор между Terraform и OpenTofu. Facts checked 2026-12-18 (developer.hashicorp.com, opentofu.org, отраслевые обзоры); непроверенное помечено ⚠️. Связанный курс: [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|CI/CD, Platform Engineering и SRE]] (урок 3 — OIDC federation).

### 8. Terraform в CI: plan в PR, apply после merge

```mermaid
flowchart LR
    PR[Pull request] --> F[fmt / validate / tflint]
    F --> S[Checkov / Trivy / Conftest]
    S --> P[terraform plan -out=tfplan<br/>роль: read-only]
    P --> C[Комментарий с plan в PR]
    C --> R{Review + approve}
    R --> M[Merge в main]
    M --> A[terraform apply tfplan<br/>роль: write, environment approval]
```

Правила, которые стоит закрепить:

- **Plan в каждом PR**, результат — комментарием (или артефактом) в PR; ревьюер смотрит на `-`/`-/+`, а не на diff `.tf`.
- **Apply только из main** и только **сохранённого plan** (`-out=tfplan` → `apply tfplan`), чтобы применилось ровно то, что одобрили. Для prod — ручной approval через environments (GitHub) / deployments (Bitbucket).
- **Разные роли для plan и apply**: plan — read-only + доступ к state, apply — права на изменение, доступна только из защищённой ветки.
- **Без долгоживущих ключей**: OIDC-федерация CI → облако.

```yaml
# .github/workflows/terraform.yml (фрагмент)
permissions: { id-token: write, contents: read, pull-requests: write }
jobs:
  plan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/tf-plan-readonly
          aws-region: eu-central-1
      - uses: hashicorp/setup-terraform@v3
      - run: terraform init -input=false
      - run: terraform plan -input=false -lock-timeout=5m -out=tfplan
      - run: terraform show -json tfplan > tfplan.json   # вход для policy as code
```

Для Azure — `azure/login` с `client-id`/`tenant-id`/`subscription-id` и federated credential на user-assigned managed identity; провайдер `azurerm` подхватывает OIDC через `ARM_USE_OIDC=true`. Пошаговая настройка trust policy (AWS) и federated credential (Azure) — в уроке 3 CI/CD-курса.

#### Remote state и блокировки

```hcl
terraform {
  required_version = ">= 1.10"
  backend "s3" {
    bucket       = "acme-tfstate-prod"
    key          = "network/terraform.tfstate"
    region       = "eu-central-1"
    encrypt      = true
    use_lockfile = true      # нативная блокировка через S3 (Terraform 1.10+); DynamoDB-lock устарел
  }
}
```

```hcl
backend "azurerm" {
  resource_group_name  = "rg-tfstate"
  storage_account_name = "acmetfstate"
  container_name       = "tfstate"
  key                  = "network.tfstate"
  use_oidc             = true
  use_azuread_auth     = true   # без storage access key
}
# блокировка — blob lease, включена автоматически
```

Бакет/storage account для state: versioning, encryption, запрет публичного доступа, отдельный аккаунт/подписка, доступ только ролям CI и break-glass. **Один state на границу владения и blast radius** (network, data, app-per-env), связь между ними — через outputs/`terraform_remote_state` или, лучше, data sources по тегам.

> [!warning] Lock завис
> Упавший job оставляет lock. `terraform force-unlock <ID>` — только убедившись, что никто не применяет; в runbook, а не «по привычке».

### 9. Policy as code

| Инструмент | Что проверяет | Где работает | Когда выбирать |
|---|---|---|---|
| **Checkov** | Статический анализ `.tf` и plan по сотням встроенных правил (открытый бакет, без шифрования, публичный SG) | Любой CI, pre-commit | Быстрый старт, «гигиена» |
| **Trivy** (`trivy config`) | Misconfiguration-скан IaC; **tfsec влился в Trivy**, новые правила развиваются там | Любой CI | Если Trivy уже сканирует образы |
| **OPA / Conftest** | Ваши правила на Rego по JSON плана | Любой CI | Корпоративные правила: теги, регионы, размеры, запреты |
| **Sentinel** | Политики HashiCorp (advisory / soft / hard mandatory) | Только HCP Terraform / Terraform Enterprise | Если уже на платформе HashiCorp |
| **Azure Policy / AWS SCP / Config** | Ограничения на стороне облака | Облако | Последняя линия: ловит и ClickOps |

```rego
# policy/tags.rego — Conftest: у каждого ресурса AWS должен быть тег owner
package main
import rego.v1

deny contains msg if {
  rc := input.resource_changes[_]
  startswith(rc.type, "aws_")
  rc.change.actions[_] in {"create", "update"}
  not rc.change.after.tags.owner
  msg := sprintf("%s: отсутствует тег owner", [rc.address])
}
```

```bash
checkov -d . --framework terraform --quiet
conftest test tfplan.json -p policy/
```

Принцип: **проверяй plan, а не только код** — модули и переменные раскрываются только в plan. И держи облачные guardrails (SCP/Azure Policy) как второй уровень: IaC-политики не видят ручных изменений.

### 10. Модули и версионирование

- **Модуль = API.** Inputs — контракт (типизированные `variable` с `validation`), outputs — минимально необходимые. Ломающее изменение (переименование переменной, пересоздание ресурса) — **major-версия**.
- **Семантические версии и pinning**: из registry — `version = "~> 3.2"`; из git — `?ref=v3.2.1` (тег, не ветка). Провайдеры — `required_providers` с ограничением версии + коммит `.terraform.lock.hcl`.
- **Где хранить**: приватный registry (HCP Terraform, GitLab, Artifactory, Spacelift) или git-теги; монорепо модулей с тегами `module-name/vX.Y.Z` — компромисс для небольшой команды.
- **Рефакторинг без пересоздания**: блоки `moved {}` (переименование/перенос в модуль), `import {}` (импорт декларативно), `removed {}` (убрать из state, не удаляя ресурс).
- **Тесты**: `terraform test` (файлы `*.tftest.hcl`, Terraform 1.6+) — `plan`-тесты на валидацию и `apply`-тесты в sandbox; Terratest (Go) — для сложных интеграционных сценариев.
- **Автообновления**: Renovate/Dependabot для версий модулей и провайдеров → PR → plan → review.

```hcl
module "app_service" {
  source  = "app.terraform.io/acme/app-service/azurerm"   # или git::https://…?ref=v4.1.0
  version = "~> 4.1"
  name    = "umbraco-${var.env}"
  sku     = var.env == "prod" ? "P1v3" : "B1"
}

moved {
  from = azurerm_linux_web_app.site
  to   = module.app_service.azurerm_linux_web_app.this
}
```

> [!warning] Модуль-«обёртка над одним ресурсом»
> Модуль, который просто пробрасывает все 40 аргументов ресурса, не даёт абстракции, но добавляет версию, которую надо поддерживать. Модуль должен кодировать **решение** (наш стандарт App Service: слоты, диагностика, managed identity, private endpoint).

### 11. OpenTofu: заметка о лицензии

- **Terraform** с августа 2023 — **BSL 1.1** (Business Source License): использовать в своих проектах можно, запрещено строить конкурирующий с HashiCorp продукт; каждая версия через 4 года переходит в MPL 2.0. Последний MPL-релиз — 1.5.7. HashiCorp с февраля 2025 принадлежит **IBM**, условия лицензии не менялись.
- **OpenTofu** — форк 1.5.x под **MPL 2.0**, проект Linux Foundation, с апреля 2025 — CNCF Sandbox. Совместим по HCL и большей части провайдеров (собственный registry провайдеров), но проекты расходятся: у OpenTofu есть, например, **нативное шифрование state**, у Terraform — свои (например, Terraform Stacks в HCP Terraform); часть новых фич появляется в обоих с разным синтаксисом ⚠️ сверяй перед миграцией.
- Версии на 2026-12: OpenTofu 1.12 (май 2026), Terraform 1.16 (август 2026) — по отраслевым обзорам, ⚠️ сверь с релизами перед использованием.

| Выбирать | Когда |
|---|---|
| Terraform | Клиент на HCP Terraform / Enterprise, нужен Sentinel, поддержка от вендора |
| OpenTofu | Важна открытая лицензия (вы строите платформу/продукт вокруг IaC), нужно шифрование state, политика компании против BSL |

Для агентства, которое пишет IaC для клиентов, BSL обычно **не мешает** — но решение и причину стоит записать в ADR, чтобы не спорить заново на каждом проекте.

### 💡 Архитектор-угол

- IaC-платформа — это не `.tf`-файлы, а процесс: PR → plan → политики → review → apply из main, с ролями и state по границам владения.
- Модули — продукт platform-команды с версиями и changelog; приложения потребляют их как NuGet-пакеты.
- Метрика здоровья: drift-детекция по расписанию (`terraform plan -detailed-exitcode` раз в сутки) и число ручных изменений в облаке.

## Готовность после курса

Можешь написать конфигурацию с variables/resources/outputs, прочитать plan, объяснить provider/module/state/backend, выявить риск удаления ресурса и описать безопасное командное хранение state.

После командного трека: построить pipeline plan-в-PR / apply-из-main с OIDC, настроить remote state с блокировкой, написать Conftest-политику, выпустить версионированный модуль с `terraform test` и обосновать выбор Terraform vs OpenTofu.

## Официальные материалы

- [Terraform tutorials](https://developer.hashicorp.com/terraform/tutorials)
- [Terraform language](https://developer.hashicorp.com/terraform/language)
- [State](https://developer.hashicorp.com/terraform/language/state)
- [Modules](https://developer.hashicorp.com/terraform/language/modules)
- [AWS getting started](https://developer.hashicorp.com/terraform/tutorials/aws-get-started)
- [S3 backend (use_lockfile)](https://developer.hashicorp.com/terraform/language/backend/s3) · [azurerm backend](https://developer.hashicorp.com/terraform/language/backend/azurerm)
- [terraform test](https://developer.hashicorp.com/terraform/language/tests) · [moved / import blocks](https://developer.hashicorp.com/terraform/language/modules/develop/refactoring)
- [Checkov](https://www.checkov.io/) · [Conftest](https://www.conftest.dev/) · [Trivy misconfiguration](https://trivy.dev/)
- [OpenTofu](https://opentofu.org/docs/)
