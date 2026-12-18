[[01 — Trunk-based development и pipeline design|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — OIDC federation и секреты в CI]]

# Урок 2 — GitHub Actions и Bitbucket Pipelines для .NET

> [!summary] Коротко
> Хороший .NET CI — это **детерминированный restore** (lock files + Central Package Management), **кэш** NuGet и Docker-слоёв, **матрица** там, где она реально ловит баги, **артефакты** с явным временем жизни и **переиспользуемые шаблоны**, чтобы 15 клиентских проектов не копировали 15 разных YAML. GitHub Actions и Bitbucket Pipelines решают это похоже, но с разными примитивами — архитектору нужно знать оба, потому что агентство живёт в Bitbucket, а рынок и open source — в GitHub.

## Цель

Собрать быстрый и воспроизводимый pipeline для .NET-монорепо на обеих платформах и понимать, где у них разные модели (runners, caches, reuse, permissions).

## Термины

- **Runner / runner image** — машина, где выполняется job (GitHub-hosted `ubuntu-latest`, self-hosted; Bitbucket — Docker image шага).
- **`packages.lock.json`** — lock file NuGet; `RestoreLockedMode` запрещает restore, который его меняет.
- **Central Package Management (CPM)** — версии пакетов в `Directory.Packages.props`.
- **Cache key** — хэш входов (lock files), по которому кэш находится/инвалидируется.
- **Artifact** — файл, передаваемый между jobs/шагами или сохраняемый после run.
- **Reusable workflow** (`workflow_call`) / **composite action** — шаблоны GitHub. **Bitbucket Pipes** и **shared pipeline configuration** ⚠️ — аналоги у Bitbucket.
- **Matrix** — запуск job по комбинациям параметров (OS, .NET version, сервис).

## Теория

### Сравнение моделей

| Аспект | GitHub Actions | Bitbucket Pipelines |
|---|---|---|
| Единица | workflow → jobs (параллельно) → steps | pipeline → steps (последовательно) / `parallel` блоки |
| Окружение шага | VM runner (+ `container:` опционально) | Docker image на каждый step |
| Кэш | `actions/cache`, встроенный в `setup-*` | `caches:` (предопределённые `dotnetcore`, `docker` + custom с `key.files`) |
| Передача файлов | `actions/upload-artifact` / `download-artifact` | `artifacts:` (автоматически в следующие шаги) |
| Переиспользование | reusable workflows, composite actions, marketplace | Pipes (Docker-образы), YAML anchors, shared configuration ⚠️ |
| Окружения/approvals | `environment:` + protection rules | `deployment:` + deployment permissions (Premium) |
| Матрица | `strategy.matrix` | нет нативной; `parallel` + anchors |
| OIDC | `permissions: id-token: write` | `oidc: true` на шаге (урок 3) |

### Детерминированный restore

```xml
<!-- Directory.Build.props -->
<Project>
  <PropertyGroup>
    <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
    <RestoreLockedMode Condition="'$(CI)' == 'true'">true</RestoreLockedMode>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <ManagePackageVersionsCentrally>true</ManagePackageVersionsCentrally>
  </PropertyGroup>
</Project>
```

`CI=true` выставляют и GitHub, и Bitbucket. Без locked mode `dotnet restore` на CI может подтянуть новую транзитивную версию (floating `*` или range) — сборка становится невоспроизводимой. Плюс `global.json` фиксирует SDK.

### Стратегия кэширования

```mermaid
flowchart TD
    A[Изменился код] -->|key = hash packages.lock.json| C{NuGet cache hit?}
    C -->|да| R[restore ~5 с]
    C -->|нет| N[restore из nuget.org ~60 с] --> S[сохранить кэш]
    D[Dockerfile] --> L{Слои: restore отдельно от COPY src}
    L --> BX[buildx cache-to type=gha / registry]
```

Кэшируй то, что **дорого получить и дёшево проверить**: `~/.nuget/packages`, Docker-слои, `node_modules` фронта (Vue/Nuxt). Не кэшируй `bin/obj` между runs — это источник «у меня зелёное, а на чистом агенте красное».

### Матрица — когда нужна

- Библиотека для NuGet с `net8.0;net10.0` → матрица по SDK оправдана.
- Монорепо сервисов → матрица **по сервисам** с фильтром изменённых путей (не собирать всё на каждую правку README).
- Web-приложение под один runtime → матрица по ОС обычно бесполезна (кроме проверки Windows-only кода, например Kerberos).

## Практика

### GitHub Actions: reusable workflow для образа

```yaml
# .github/workflows/build-image.yml
name: build-image
on:
  workflow_call:
    inputs:
      service: { type: string, required: true }
    outputs:
      digest:
        value: ${{ jobs.build.outputs.digest }}

permissions:
  contents: read
  packages: write

jobs:
  build:
    runs-on: ubuntu-latest
    outputs:
      digest: ${{ steps.push.outputs.digest }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-dotnet@v4
        with:
          global-json-file: global.json
          cache: true
          cache-dependency-path: '**/packages.lock.json'
      - run: dotnet test src/${{ inputs.service }}.Tests -c Release --logger trx --results-directory tr
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: tests-${{ inputs.service }}
          path: tr
          retention-days: 7
      - uses: docker/setup-buildx-action@v3
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: push
        uses: docker/build-push-action@v6
        with:
          context: .
          file: src/${{ inputs.service }}/Dockerfile
          push: true
          tags: ghcr.io/${{ github.repository }}/${{ inputs.service }}:${{ github.sha }}
          cache-from: type=gha,scope=${{ inputs.service }}
          cache-to: type=gha,mode=max,scope=${{ inputs.service }}
```

Матрица по изменённым сервисам:

```yaml
# .github/workflows/main.yml
jobs:
  changes:
    runs-on: ubuntu-latest
    outputs:
      services: ${{ steps.f.outputs.changes }}
    steps:
      - uses: actions/checkout@v4
      - id: f
        uses: dorny/paths-filter@v3
        with:
          filters: |
            orders-api:   ['src/Orders.Api/**', 'src/Shared.Contracts/**']
            payments-api: ['src/Payments.Api/**', 'src/Shared.Contracts/**']
            gateway:      ['src/Gateway/**']
  images:
    needs: changes
    if: needs.changes.outputs.services != '[]'
    strategy:
      fail-fast: false
      matrix:
        service: ${{ fromJSON(needs.changes.outputs.services) }}
    uses: ./.github/workflows/build-image.yml
    with:
      service: ${{ matrix.service }}
```

Альтернатива для .NET-монорепо — `dotnet publish /t:PublishContainer` (SDK container support, без Dockerfile): меньше YAML, но меньше контроля над слоями.

### Dockerfile с кэшируемым restore

```dockerfile
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY Directory.*.props global.json ./
COPY src/Orders.Api/*.csproj src/Orders.Api/packages.lock.json src/Orders.Api/
COPY src/Shared.Contracts/*.csproj src/Shared.Contracts/packages.lock.json src/Shared.Contracts/
RUN dotnet restore src/Orders.Api/Orders.Api.csproj --locked-mode
COPY src/ src/
RUN dotnet publish src/Orders.Api -c Release -o /app --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=build /app .
USER $APP_UID
ENTRYPOINT ["dotnet", "Orders.Api.dll"]
```

### Bitbucket Pipelines: то же самое

```yaml
# bitbucket-pipelines.yml
image: mcr.microsoft.com/dotnet/sdk:10.0

definitions:
  caches:
    nuget-locked:
      key:
        files: ['**/packages.lock.json']
      path: ~/.nuget/packages
  steps:
    - step: &test
        name: Build & test
        caches: [nuget-locked]
        script:
          - dotnet restore --locked-mode
          - dotnet build -c Release --no-restore
          - dotnet test -c Release --no-build --logger "junit;LogFilePath=test-results/{assembly}.xml"
        artifacts: [ 'test-results/**' ]
    - step: &image
        name: Build image
        services: [docker]
        caches: [docker]
        script:
          - docker build -f src/Orders.Api/Dockerfile -t $REGISTRY/orders-api:$BITBUCKET_COMMIT .
          - docker push $REGISTRY/orders-api:$BITBUCKET_COMMIT

pipelines:
  pull-requests:
    '**':
      - step: *test
  branches:
    main:
      - parallel:
          - step: *test
          - step:
              name: Lint
              script: [ dotnet format --verify-no-changes ]
      - step: *image
      - step:
          name: Deploy staging
          deployment: staging
          script: [ ./deploy.sh staging $BITBUCKET_COMMIT ]
```

Bitbucket подхватывает JUnit-отчёты из `test-results/` автоматически ⚠️ (нужен логгер `JunitXml.TestLogger`). YAML anchors (`&test` / `*test`) — главный механизм reuse внутри файла; между репозиториями — Pipes или shared pipelines configuration ⚠️ (проверь доступность в своём плане).

## Грабли

> [!warning] Кэш по ключу ветки, а не по lock file
> Ключ `nuget-${{ github.ref }}` → на каждой новой ветке холодный restore. Ключ — хэш lock files; ветка — максимум в restore-keys.

> [!warning] `GITHUB_TOKEN` с правами по умолчанию
> В старых организациях default permissions = read/write на всё. Задай `permissions:` явно на уровне workflow и job (минимум: `contents: read`).

> [!warning] `pull_request_target` + checkout кода PR
> Workflow с секретами выполняет код из форка → утечка секретов. Для внешних PR — только `pull_request` без секретов.

> [!warning] Артефакты без retention
> Тестовые отчёты и publish-папки по 90 дней съедают квоту storage. Задавай `retention-days`.

> [!warning] Bitbucket: 1 step = 1 контейнер
> Состояние между шагами не сохраняется — только `artifacts`. `dotnet build` в одном шаге и `dotnet test --no-build` в другом не сработает без передачи `bin/obj`.

## 💡 Архитектор-угол

Pipeline — это код, который запускается чаще любого другого кода компании. Поэтому к нему те же требования: **DRY через шаблоны**, версионирование шаблонов (`uses: org/ci-templates/.github/workflows/dotnet.yml@v3`), владелец, changelog. Для агентства шаблон `dotnet-umbraco-ci` с CPM, lock files, кэшем и стандартным деплоем в App Service окупается уже на третьем клиенте. Метрика здоровья CI — **p50/p90 времени PR-проверок и flaky rate**; выведи их на дашборд рядом с DORA.

## Самопроверка

> [!question]- Зачем `RestoreLockedMode` в CI, если lock file и так в репозитории?
> Без locked mode restore может молча обновить lock file (новая транзитивная версия) и собрать не то, что в репо. Locked mode валит сборку при расхождении.

> [!question]- Почему Dockerfile копирует `*.csproj` отдельно до `COPY src/`?
> Чтобы слой `dotnet restore` кэшировался и инвалидировался только при изменении проектов/зависимостей, а не любого `.cs`.

> [!question]- Чем reusable workflow отличается от composite action?
> Reusable workflow — целые jobs (свои runners, `environment`, secrets, outputs). Composite action — набор steps внутри чужого job. Workflow — для стандарта pipeline, composite — для повторяющихся шагов.

> [!question]- Как в Bitbucket сделать аналог матрицы?
> `parallel` с несколькими шагами, собранными из anchors с разными переменными; динамической матрицы нет.

> [!question]- Что кэшировать нельзя?
> `bin/obj`, результаты сборки между runs, всё, что содержит секреты, — источник невоспроизводимости и утечек.

## Задание

- [ ] Включить CPM + lock files + `RestoreLockedMode` в OrderFlow; сломать lock file руками и убедиться, что CI падает.
- [ ] Сделать `build-image.yml` (reusable) и матрицу по изменённым сервисам; замерить время холодного и тёплого прогона.
- [ ] Написать `bitbucket-pipelines.yml` с тем же поведением (тесты в PR, образ + staging на `main`) и сравнить время.
- [ ] Вынести общий шаблон в отдельный репозиторий `ci-templates` с тегом `v1`.
