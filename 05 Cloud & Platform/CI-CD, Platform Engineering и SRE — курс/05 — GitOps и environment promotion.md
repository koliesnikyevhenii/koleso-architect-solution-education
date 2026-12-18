[[04 — Progressive delivery — blue-green, canary, feature flags, slots|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Supply chain security в CI — SBOM, signing, provenance]]

# Урок 5 — GitOps и environment promotion

> [!summary] Коротко
> GitOps — это **pull-модель деплоя**: желаемое состояние каждого окружения описано декларативно в git, агент внутри кластера (Argo CD или Flux) постоянно сверяет его с реальностью и устраняет дрейф. CI больше не ходит в кластер с kubeconfig — он только собирает артефакт и **открывает PR** с новым digest в репозиторий окружений. Продвижение dev → staging → prod становится цепочкой PR'ов с review, историей и откатом через `git revert`.

## Цель

Понимать принципы GitOps, выбрать между Argo CD и Flux, спроектировать структуру репозиториев и процесс environment promotion, и знать, где GitOps не подходит (App Service, Umbraco-контент).

## Термины

- **Desired state / live state** — что в git / что в кластере.
- **Reconciliation** — цикл приведения live к desired (тот же принцип, что у контроллеров Kubernetes — см. [[Kubernetes — обучающий гайд]]).
- **Drift** — расхождение (кто-то сделал `kubectl edit`).
- **Self-heal / prune** — Argo CD откатывает ручные изменения / удаляет ресурсы, которых нет в git.
- **Application / ApplicationSet** (Argo CD) — единица деплоя / генератор Application'ов по шаблону.
- **App of apps** — Application, деплоящий другие Application'ы.
- **Kustomization / HelmRelease** (Flux) — аналоги Application.
- **Promotion** — продвижение проверенной версии в следующее окружение.
- **Config repo** — отдельный репозиторий манифестов окружений.

## Теория

### Четыре принципа (OpenGitOps)

1. **Declarative** — система описана декларативно.
2. **Versioned and immutable** — состояние хранится с историей.
3. **Pulled automatically** — агенты сами забирают состояние.
4. **Continuously reconciled** — агенты постоянно сверяют и исправляют.

### Push vs pull

```mermaid
flowchart LR
    subgraph Push[Push: CI деплоит]
      CI1[CI] -- kubeconfig / cloud creds --> K1[(Кластер)]
    end
    subgraph Pull[Pull: GitOps]
      CI2[CI] -- образ --> REG[(Registry)]
      CI2 -- PR: bump digest --> GR[(Config repo)]
      AG[Argo CD в кластере] -- watch --> GR
      AG -- apply --> K2[(Кластер)]
      AG -- pull --> REG
    end
```

Плюсы pull: у CI нет доступа к кластеру (меньше поверхность атаки), дрейф виден и устраняется, аудит = git log, disaster recovery = указать новый кластер на тот же репо. Минусы: ещё один компонент для эксплуатации, асинхронность (CI «зелёный», а деплой ещё идёт), секреты нельзя класть в git как есть.

### Argo CD vs Flux

| | Argo CD | Flux |
|---|---|---|
| UI | Богатый web UI, визуализация дерева ресурсов | Нет встроенного (есть сторонние) ⚠️ |
| Модель | `Application`, `ApplicationSet`, `AppProject` (RBAC) | Набор контроллеров: `GitRepository`, `Kustomization`, `HelmRelease`, image automation |
| Multi-cluster | Централизованный Argo управляет многими кластерами | Обычно Flux в каждом кластере |
| Image automation | Argo CD Image Updater (отдельный проект) ⚠️ | Встроено (`ImageRepository`, `ImagePolicy`, `ImageUpdateAutomation`) |
| Progressive | Argo Rollouts (урок 4) | Flagger |
| Кому | Командам, которым нужен UI и self-service | Платформенным командам, «всё через git и CRD» |

Оба — CNCF graduated. Для команды, которая впервые идёт в GitOps, Argo CD обычно проще продать: UI сильно снижает порог.

### Структура репозиториев

```text
orderflow/                 # app repo: код, Dockerfile, CI
orderflow-deploy/          # config repo
  base/orders-api/         # Rollout, Service, HPA (kustomize base)
  envs/
    dev/orders-api/kustomization.yaml       # images: newTag / digest
    staging/orders-api/kustomization.yaml
    prod/orders-api/kustomization.yaml
  argocd/
    root-app.yaml          # app of apps
    appset-services.yaml   # ApplicationSet: сервис × окружение
```

Отдельный config repo — чтобы CI-коммиты (bump тега) не запускали CI приложения и чтобы права на prod-папку можно было ограничить через CODEOWNERS. **Не** делай ветку на окружение (`dev`/`prod` ветки) — получишь те же проблемы, что в уроке 1; окружения = папки.

### Promotion

```mermaid
sequenceDiagram
    participant CI as CI (orderflow)
    participant CR as orderflow-deploy
    participant A as Argo CD
    CI->>CR: commit в envs/dev (авто)
    A->>A: sync dev, smoke tests
    CI->>CR: PR «promote orders-api sha256:ab12 → staging» (авто)
    Note over CR: auto-merge, если dev здоров
    A->>A: sync staging, e2e
    CI->>CR: PR → prod (CODEOWNERS: lead + SRE)
    CR-->>A: merge → canary (Argo Rollouts)
```

Продвигается **digest**, а не тег `latest` и не «пересборка». Инструменты, которые автоматизируют promotion поверх Argo CD: **Kargo** (Akuity) — stages/freight/promotion ⚠️ (проект молодой, проверь зрелость), Argo CD Image Updater, Flux image automation, или простой job CI с `kustomize edit set image` + `gh pr create`.

## Практика

ApplicationSet: сервис × окружение через matrix generator:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata: { name: orderflow-services, namespace: argocd }
spec:
  goTemplate: true
  generators:
    - matrix:
        generators:
          - list:
              elements:
                - { service: orders-api }
                - { service: payments-api }
                - { service: gateway }
          - list:
              elements:
                - { env: dev,     autoSync: true }
                - { env: staging, autoSync: true }
                - { env: prod,    autoSync: false }
  template:
    metadata: { name: '{{.service}}-{{.env}}' }
    spec:
      project: orderflow
      source:
        repoURL: https://github.com/acme/orderflow-deploy
        targetRevision: main
        path: 'envs/{{.env}}/{{.service}}'
      destination:
        server: https://kubernetes.default.svc
        namespace: 'orderflow-{{.env}}'
      syncPolicy:
        syncOptions: [ CreateNamespace=true ]
  templatePatch: |
    {{- if .autoSync }}
    spec:
      syncPolicy:
        automated: { prune: true, selfHeal: true }
    {{- end }}
```

⚠️ `templatePatch` и `goTemplate` — сверь синтаксис с версией Argo CD (2.10+).

Job promotion в CI приложения:

```yaml
  promote-staging:
    needs: [build-artifact, smoke-dev]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          repository: acme/orderflow-deploy
          token: ${{ secrets.DEPLOY_REPO_TOKEN }}   # лучше GitHub App token, см. урок 3
      - name: Bump digest
        working-directory: envs/staging/orders-api
        run: kustomize edit set image orders-api=ghcr.io/acme/orderflow/orders-api@${{ needs.build-artifact.outputs.digest }}
      - name: Open PR
        env:
          GH_TOKEN: ${{ secrets.DEPLOY_REPO_TOKEN }}
        run: |
          git checkout -b promote/orders-api-${{ github.sha }}
          git commit -am "promote orders-api ${{ needs.build-artifact.outputs.digest }} → staging"
          git push -u origin HEAD
          gh pr create --fill --label promote --label auto-merge
```

Секреты в GitOps: **External Secrets Operator** (ссылка на Key Vault / Secrets Manager, в git — только `ExternalSecret`) или **Sealed Secrets** / SOPS. Предпочтительно ESO + workload identity: в git нет даже зашифрованных секретов.

### Где GitOps не нужен

- **App Service / Umbraco**: нет агента-reconciler'а; деплой = push в слот (урок 4). «GitOps-подобие» — IaC (Bicep/Terraform) в git + plan в PR.
- **Контент CMS** — это данные, а не конфигурация; uSync-файлы схемы — да, контент — нет.

## Грабли

> [!warning] Тег вместо digest
> `orders-api:1.4` можно перезаписать в registry → git говорит одно, кластер крутит другое. Пинь `@sha256:`.

> [!warning] Self-heal против HPA и операторов
> Если в git зафиксирован `replicas: 4`, а HPA ставит 10, Argo будет бороться с HPA. Не указывай `replicas` у ресурсов под HPA или настрой `ignoreDifferences`.

> [!warning] Секреты в git «потому что приватный репо»
> Приватный репо клонируют на ноутбуки, в CI, в бэкапы. Только ESO / SOPS / Sealed Secrets.

> [!warning] Ручной hotfix через `kubectl`
> Self-heal молча откатит его через минуту. Hotfix — тоже через git (быстрый PR), а «break glass» — с отключением автосинка и тикетом.

> [!warning] Один Argo CD на все кластеры с admin-правами
> Компрометация Argo = компрометация всех окружений. AppProject с ограничением destinations и source repos, SSO, RBAC.

## 💡 Архитектор-угол

GitOps превращает деплой в **изменение данных с review** — это сильный аргумент для аудита и комплаенса (кто, когда, что выкатил — git log). Но он не бесплатен: Argo CD — критический компонент со своим SLO, бэкапом и обновлениями. Решение «GitOps или push» оформи ADR'ом: для Kubernetes-продуктов — GitOps; для App Service-сайтов агентства — push из CI с OIDC (урок 3) и IaC-репо. Promotion-политика (кто апрувит prod, auto-merge для staging, freeze при исчерпанном error budget — урок 9) — тоже часть архитектуры.

## Самопроверка

> [!question]- Чем pull-модель безопаснее push?
> CI не нужен доступ к кластеру; кластер сам тянет из git/registry. Меньше секретов во внешних системах, дрейф устраняется автоматически.

> [!question]- Почему окружения — папки, а не ветки?
> Ветки расходятся, требуют merge/cherry-pick и делают diff между окружениями неочевидным. Папки + kustomize overlays — явный diff, один `main`.

> [!question]- Что продвигается между окружениями?
> Неизменяемый digest образа (и, при необходимости, версия конфигурации), а не пересобранный артефакт.

> [!question]- Чем ApplicationSet лучше 9 вручную написанных Application?
> Генерирует Application'ы по шаблону (сервис × окружение), новые сервисы добавляются одной строкой, меньше копипасты и ошибок.

> [!question]- Как хранить секреты в GitOps?
> External Secrets Operator со ссылками на Key Vault / Secrets Manager (лучше всего), либо SOPS / Sealed Secrets — зашифрованно.

## Задание

- [ ] Установить Argo CD в kind, создать `orderflow-deploy` с base + overlays `dev/staging/prod`.
- [ ] Развернуть ApplicationSet (сервис × окружение), prod — без автосинка.
- [ ] В CI добавить job promotion: авто-commit в dev, PR в staging с auto-merge, PR в prod с CODEOWNERS.
- [ ] Сделать `kubectl scale` вручную и наблюдать self-heal; потом откатить релиз через `git revert`.
- [ ] Записать ADR-003 «GitOps для K8s, push для App Service».
