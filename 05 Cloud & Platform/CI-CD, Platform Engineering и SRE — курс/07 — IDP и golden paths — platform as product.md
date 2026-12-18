[[06 — Supply chain security в CI — SBOM, signing, provenance|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — SLI и SLO workshop]]

# Урок 7 — IDP и golden paths: platform as product

> [!summary] Коротко
> Уроки 1–6 дали тебе pipeline, OIDC, canary, GitOps и supply chain. Если каждая команда собирает это сама, через год у тебя 15 разных pipelines, 4 способа деплоя и ни одного человека, который понимает все. **Internal Developer Platform (IDP)** упаковывает принятые решения в **golden paths** — самый лёгкий путь сделать правильно. Главное в платформе — не инструмент (Backstage), а то, что её делают **как продукт**: есть пользователи (разработчики), их боль, метрики adoption и roadmap.

## Цель

Понять, когда команде (или агентству с 5–10 проектами) нужна платформа, из каких слоёв она состоит, что даёт Backstage и когда достаточно `dotnet new`-шаблона + reusable workflow. Уметь спроектировать **thinnest viable platform** для своей компании.

## Термины

- **IDP (Internal Developer Platform)** — набор самообслуживаемых возможностей: создать сервис, получить окружение, задеплоить, увидеть метрики — без тикета в ops.
- **Internal Developer Portal** — UI поверх платформы (Backstage, Port, Cortex). Портал ≠ платформа.
- **Golden path / paved road** — поддерживаемый, задокументированный и автоматизированный путь «как делать X». Не запрет на другие пути, а самый дешёвый.
- **Platform team** — в Team Topologies: команда, которая снижает cognitive load **stream-aligned** команд, предоставляя сервисы в режиме **X-as-a-Service**.
- **Cognitive load** — сколько всего команда должна держать в голове, чтобы выпустить фичу.
- **Thinnest Viable Platform (TVP)** — минимальная платформа, которая уже полезна: иногда это wiki-страница + шаблон репозитория.
- **Software catalog** — реестр всех компонентов (сервисы, библиотеки, API, ресурсы) с владельцами и связями.
- **Scorecard** — автоматическая проверка соответствия сервисов стандартам (есть SLO? есть runbook? .NET ≥ 8?).

## Теория

### Зачем платформа: экономика cognitive load

В агентстве типичная картина: каждый проект Umbraco поднимали разные люди в разные годы. У одного — Bitbucket Pipelines с FTP-деплоем, у другого — Azure DevOps, у третьего — ручной publish из Visual Studio. Новый разработчик на проекте тратит день, чтобы понять, как он деплоится. Lead тратит время на один и тот же review YAML. Это и есть налог, который платформа должна снять.

Платформа оправдана, когда **повторяемость** высока (много однотипных сервисов/сайтов), а **вариативность** низка. Если у тебя 3 сервиса — платформа не нужна, нужен один хороший шаблон.

### Слои IDP

```mermaid
flowchart TB
    subgraph Portal[Developer Portal — Backstage]
      CAT[Software Catalog] --- TPL[Software Templates] --- DOCS[TechDocs] --- SC[Scorecards / plugins]
    end
    subgraph Orchestration[Platform orchestration]
      WF[Reusable CI workflows] --- GO[GitOps — Argo CD] --- IAC[IaC modules — Terraform/Bicep]
    end
    subgraph Resources[Ресурсы]
      K8S[Kubernetes / App Service] --- DB[(БД)] --- OBS[Observability stack] --- SEC[Secrets / OIDC]
    end
    DEV[Разработчик] --> Portal
    Portal --> Orchestration --> Resources
```

Важно: портал — **верхний** слой. Если под ним нет автоматизации (reusable workflows, модули IaC, GitOps), Backstage превращается в красивый каталог ссылок.

### Platform as product

| Проектный подход | Продуктовый подход |
|---|---|
| «Ops сделали Jenkins, пользуйтесь» | Интервью с командами: где больнее всего? |
| Обязательный mandate | Opt-in, конкурирует с «сделаю сам» |
| Успех = проект закрыт | Успех = adoption, lead time, NPS разработчиков |
| Документация — потом | Документация и onboarding — часть фичи |
| Нет roadmap | Roadmap, приоритизация, deprecation policy |

Метрики платформы: **доля сервисов на golden path**, **time to first deploy** нового сервиса, **time to onboard** разработчика, DORA метрики команд (урок 1), **developer satisfaction** (короткий опрос раз в квартал), число тикетов «помогите с деплоем».

### Backstage — что внутри

- **Software Catalog** — каждый репозиторий содержит `catalog-info.yaml`; Backstage их собирает. Сущности: `Component`, `API`, `Resource`, `System`, `Domain`, `Group`, `User`.
- **Software Templates (Scaffolder)** — форма → шаги (`fetch:template`, `publish:github`, `catalog:register`) → новый репозиторий с CI, Dockerfile, Helm/Kustomize, `catalog-info.yaml`.
- **TechDocs** — docs-as-code: `mkdocs.yml` + Markdown в репозитории, рендер в портале.
- **Plugins** — Kubernetes, Argo CD, GitHub Actions, PagerDuty, Grafana; scorecards (Tech Insights / Soundcheck ⚠️ коммерческие варианты).

Цена Backstage: это **React/Node-приложение, которое нужно собрать, хостить и обновлять**. По опыту индустрии — 1–3 инженера на поддержку при серьёзном внедрении. Для команды < 30 разработчиков часто дешевле managed-портал (Port, Cortex, Roadie ⚠️ — проверь цены) или вообще без портала.

### Альтернатива для агентства: TVP без портала

1. **`dotnet new` template** — `OrderFlow.Service` с Minimal API, OTel, health checks, `Microsoft.Extensions.Http.Resilience`, Dockerfile, тестовым проектом.
2. **Reusable workflow** в отдельном репозитории `platform-workflows` — `uses: org/platform-workflows/.github/workflows/dotnet-service.yml@v3`.
3. **Terraform/Bicep-модули** с версиями.
4. **Одна страница** «Golden path: новый сервис за 30 минут».

Это закрывает 80% ценности без новой системы.

## Практика

`catalog-info.yaml` для `Orders.Api`:

```yaml
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: orders-api
  description: Приём заказов и оркестрация саги
  annotations:
    github.com/project-slug: myorg/orderflow
    backstage.io/techdocs-ref: dir:.
    argocd/app-name: orders-api-prod          # ⚠️ ключ аннотации зависит от плагина
  tags: [dotnet, aspire, masstransit]
  links:
    - url: https://grafana.example.com/d/orders-slo
      title: SLO dashboard
spec:
  type: service
  lifecycle: production
  owner: group:team-orders
  system: orderflow
  providesApis: [orders-api]
  dependsOn: [resource:orders-db, component:payments-api]
```

Фрагмент Software Template:

```yaml
apiVersion: scaffolder.backstage.io/v1beta3
kind: Template
metadata:
  name: dotnet-service
  title: .NET 10 сервис (golden path)
spec:
  owner: group:platform
  type: service
  parameters:
    - title: Сервис
      required: [name, owner]
      properties:
        name: { type: string, pattern: '^[a-z][a-z0-9-]+$' }
        owner: { type: string, ui:field: OwnerPicker }
        sloTarget: { type: number, default: 99.5 }
  steps:
    - id: fetch
      action: fetch:template
      input: { url: ./skeleton, values: { name: '${{ parameters.name }}', sloTarget: '${{ parameters.sloTarget }}' } }
    - id: publish
      action: publish:github
      input: { repoUrl: 'github.com?owner=myorg&repo=${{ parameters.name }}' }
    - id: register
      action: catalog:register
      input: { repoContentsUrl: '${{ steps.publish.output.repoContentsUrl }}', catalogInfoPath: /catalog-info.yaml }
```

Лёгкая альтернатива — `dotnet new`:

```json
// .template.config/template.json
{
  "$schema": "http://json.schemastore.org/template",
  "identity": "MyOrg.GoldenPath.Service",
  "name": "MyOrg .NET service (golden path)",
  "shortName": "myorg-svc",
  "sourceName": "OrderFlow.Template",
  "symbols": {
    "sloTarget": { "type": "parameter", "datatype": "float", "defaultValue": "99.5", "replaces": "__SLO_TARGET__" }
  }
}
```

```yaml
# .github/workflows/ci.yml сгенерированного сервиса — 6 строк вместо 200
jobs:
  ci:
    uses: myorg/platform-workflows/.github/workflows/dotnet-service.yml@v3
    with: { project: src/Orders.Api, image: orders-api }
    permissions: { id-token: write, contents: read, packages: write, attestations: write }
```

## Грабли

> [!warning] Портал без платформы
> Подняли Backstage, заполнили каталог — и всё. Разработчики заходят раз, видят устаревшие ссылки и не возвращаются. Начинай с автоматизации (шаблон + workflow), портал — потом.

> [!warning] Mandate вместо продукта
> «С понедельника все деплоят через платформу» без миграционного пути и поддержки = теневые pipelines. Golden path должен быть **легче**, чем альтернатива.

> [!warning] Шаблон, который не обновляется
> Скаффолдинг создаёт копию: через год у сервисов 5 версий скелета. Выноси логику в **версионированные** reusable workflows и NuGet/модули, а в шаблоне держи тонкий слой. Для дрейфа — scorecards или инструменты обновления шаблонов (Cruft/Copier-подобные ⚠️).

> [!warning] Каталог без владельцев
> `owner: unknown` = никто не отвечает на инцидент. Владелец — обязательное поле, проверяемое в CI.

## 💡 Архитектор-угол

Как архитектор ты отвечаешь не за Backstage, а за **решения, которые зашиты в golden path**: какой observability-стек, какой формат логов, какая resilience-конфигурация по умолчанию, какие SLO в шаблоне. Golden path — это способ масштабировать твои ADR без твоего участия в каждом review. Хороший тест: может ли новый разработчик за один день создать сервис, который проходит ваш production readiness review? Если да — платформа работает. Для агентства с Umbraco-проектами golden path — это «новый сайт»: Umbraco-шаблон, uSync, App Service со слотами, Front Door, App Insights, pipeline — за час, а не за неделю.

## Самопроверка

> [!question]- Чем IDP отличается от Internal Developer Portal?
> Платформа — автоматизация и сервисы (workflows, IaC, GitOps, окружения). Портал — UI/каталог поверх неё. Портал без платформы бесполезен; платформа без портала вполне работает.

> [!question]- Что значит «platform as product»?
> У платформы есть пользователи-разработчики, исследование их боли, метрики adoption и удовлетворённости, roadmap и поддержка. Использование добровольное — платформа должна выигрывать у «сделаю сам».

> [!question]- Когда Backstage — избыточно?
> Малая организация (< ~30 разработчиков, мало однотипных сервисов): поддержка Backstage дороже выгоды. Хватит `dotnet new` + reusable workflows + страницы документации.

> [!question]- Почему логику лучше держать в reusable workflow, а не в шаблоне?
> Шаблон копируется один раз и дрейфует; reusable workflow версионируется и обновляется централизованно (bump `@v3 → @v4`).

> [!question]- Какие метрики покажут, что платформа работает?
> Доля сервисов на golden path, time to first deploy, onboarding time, DORA команд, developer satisfaction, падение числа «помогите с деплоем».

## Задание

- [ ] Написать `catalog-info.yaml` для всех сервисов OrderFlow (`System: orderflow`, owners, `dependsOn`).
- [ ] Вынести CI из урока 2 в reusable workflow `dotnet-service.yml` (с OIDC из урока 3 и аттестацией из урока 6) и подключить его во всех сервисах.
- [ ] Сделать `dotnet new myorg-svc` с OTel, health checks, Dockerfile и плейсхолдером SLO; создать им `Notifications.Api` заново и замерить time to first deploy.
- [ ] (Опционально) Поднять Backstage локально (`npx @backstage/create-app` ⚠️) и зарегистрировать каталог.
- [ ] Написать 1-страничный «Golden path: новый сервис» и ADR «Backstage сейчас или позже».
