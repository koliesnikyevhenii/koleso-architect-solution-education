[[07 — Secrets и ключи|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Data Protection и приватность]]

# Урок 8 — Software Supply Chain Security

> [!summary] Коротко
> В типичном Umbraco-проекте ваш код — меньше 10% того, что уходит в прод: остальное — NuGet, npm, Docker-образы, Umbraco-пакеты, GitHub Actions и сам CI. Поэтому в OWASP Top 10:2025 supply chain поднялся до **A03**. Задача архитектора — ответить на три вопроса: **что внутри артефакта** (SBOM), **откуда он взялся и кто его собрал** (provenance, SLSA, подписи) и **как быстро мы узнаём и обновляем уязвимое** (SCA, Dependabot, политика обновлений).

## Цель

Построить для проекта агентства минимально достаточный supply chain контроль: зафиксированные зависимости, аудит уязвимостей, SBOM, подписанные артефакты с provenance и защищённый CI.

## Термины

- **SCA** (Software Composition Analysis) — поиск известных уязвимостей и лицензий в зависимостях.
- **SBOM** — опись компонентов артефакта; форматы **CycloneDX** и **SPDX**.
- **Provenance** — подписанное утверждение «этот артефакт собран из такого коммита таким билдером».
- **SLSA** — Supply-chain Levels for Software Artifacts; v1.2 (текущая): **Build track** L0–L3 и **Source track**.
- **Sigstore** — открытая инфраструктура подписи: **cosign** (подпись), **Fulcio** (короткоживущие сертификаты по OIDC — «keyless»), **Rekor** (прозрачный журнал).
- **Dependency confusion** — публичный пакет с именем вашего внутреннего пакета подменяет его.
- **Typosquatting** — `Newtonsoft.Jsom`, `lodahs`.
- **VEX** — заявление «уязвимость в компоненте есть, но нас не затрагивает».

## Теория

### Где атакуют цепочку

```mermaid
flowchart LR
    DEV[Разработчик<br/>IDE, AI-агент,<br/>расширения] --> SRC[Репозиторий<br/>branch protection]
    SRC --> CI[CI<br/>runners, actions,<br/>секреты]
    DEP[Зависимости<br/>NuGet, npm,<br/>Umbraco packages] --> CI
    BASE[Базовые образы<br/>mcr, ECR] --> CI
    CI --> ART[Артефакт<br/>zip, image, nupkg]
    ART --> REG[Registry<br/>ACR, ECR, feed]
    REG --> DEPLOY[Deploy<br/>App Service, ECS]
    X1[[Typosquat /<br/>compromised maintainer]] -.-> DEP
    X2[[Compromised action /<br/>pwn request]] -.-> CI
    X3[[Подмена артефакта]] -.-> REG
    X4[[Вредоносный коммит]] -.-> SRC
```

Реальные кейсы последних лет: компрометация GitHub Action `tj-actions/changed-files` (2025, утечка секретов из логов тысяч репозиториев), самораспространяющийся npm-червь Shai-Hulud (2025, кража токенов и публикация заражённых версий), xz-utils backdoor (2024, социальная инженерия мейнтейнера). Общий урок: **доверие к имени пакета или тега ≠ доверие к содержимому**.

### SLSA v1.2 — уровни Build track

| Уровень | Требование | Как достичь в .NET-проекте |
|---|---|---|
| Build L1 | Provenance существует | Генерировать provenance в CI |
| Build L2 | Provenance подписан хостед-билдером | GitHub Actions + `actions/attest-build-provenance` |
| Build L3 | Билд изолирован, секреты подписи недоступны пользовательским шагам | Reusable workflow / изолированный билдер, ephemeral runners |

Source track (новое в v1.2) описывает доверие к тому, **как появилась ревизия исходников**: защищённые ветки, обязательный review, неизменяемая история. Для агентства реалистичная цель — **Build L2 + базовые требования Source track** (branch protection, обязательный PR review).

### Контроли по уровням

| Риск | Контроль |
|---|---|
| Неизвестно, что внутри | SBOM (CycloneDX) на каждый релиз, хранится рядом с артефактом |
| Известные CVE | NuGetAudit при restore, `npm audit`, Dependabot/Renovate, Trivy/Grype по образу |
| Плавающие версии | Lock files: `packages.lock.json` + `--locked-mode`, `package-lock.json` + `npm ci` |
| Dependency confusion | NuGet **package source mapping**, scoped npm registry (`@agency:registry=`) |
| Подмена артефакта | Подпись (cosign / NuGet signing), проверка при деплое |
| Скомпрометированный CI | Actions по SHA, минимальные `permissions`, OIDC вместо секретов, без `pull_request_target` с чекаутом PR |
| npm install scripts | `npm ci --ignore-scripts` где возможно; allowlist для пакетов со скриптами |

## Практика

**NuGet**: lock file, аудит, source mapping — `Directory.Build.props` + `nuget.config`:

```xml
<!-- Directory.Build.props -->
<Project>
  <PropertyGroup>
    <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
    <RestoreLockedMode Condition="'$(CI)' == 'true'">true</RestoreLockedMode>
    <NuGetAudit>true</NuGetAudit>
    <NuGetAuditMode>all</NuGetAuditMode>          <!-- включая транзитивные ⚠️ дефолт зависит от версии SDK -->
    <NuGetAuditLevel>moderate</NuGetAuditLevel>
    <WarningsAsErrors>$(WarningsAsErrors);NU1903;NU1904</WarningsAsErrors> <!-- high/critical ломают билд -->
  </PropertyGroup>
</Project>
```

```xml
<!-- nuget.config -->
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
    <add key="agency" value="https://pkgs.example.com/agency/nuget/v3/index.json" />
  </packageSources>
  <packageSourceMapping>
    <packageSource key="agency"><package pattern="Agency.*" /></packageSource>
    <packageSource key="nuget.org"><package pattern="*" /></packageSource>
  </packageSourceMapping>
</configuration>
```

**GitHub Actions**: SBOM, provenance, подпись образа (keyless cosign):

```yaml
permissions:
  contents: read
  id-token: write        # OIDC для Sigstore/облака
  attestations: write
  packages: write
steps:
  - uses: actions/checkout@<full-sha>            # pin по SHA, Dependabot обновит
  - run: dotnet restore --locked-mode && dotnet publish src/Portal.Api -c Release -o out
  - run: |
      dotnet tool install --global CycloneDX   # ⚠️ имя tool и флаги сверить
      dotnet CycloneDX src/Portal.Api/Portal.Api.csproj -o sbom -j
  - name: Build & push image
    id: push
    uses: docker/build-push-action@<full-sha>
    with: { push: true, tags: "ghcr.io/agency/portal-api:${{ github.sha }}" }
  - uses: actions/attest-build-provenance@<full-sha>
    with:
      subject-name: ghcr.io/agency/portal-api
      subject-digest: ${{ steps.push.outputs.digest }}
      push-to-registry: true
  - uses: sigstore/cosign-installer@<full-sha>
  - run: cosign sign --yes ghcr.io/agency/portal-api@${{ steps.push.outputs.digest }}
```

Проверка перед деплоем:

```bash
gh attestation verify oci://ghcr.io/agency/portal-api@sha256:... --owner agency
cosign verify ghcr.io/agency/portal-api@sha256:... \
  --certificate-identity-regexp 'https://github.com/agency/portal/.github/workflows/release.yml@.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**Dependabot** — `.github/dependabot.yml`:

```yaml
version: 2
updates:
  - package-ecosystem: nuget
    directory: "/"
    schedule: { interval: weekly }
    groups:
      umbraco: { patterns: ["Umbraco.*"] }       # Umbraco обновлять пакетом, с регрессом
      minor-and-patch: { update-types: ["minor", "patch"] }
  - package-ecosystem: npm
    directory: "/src/frontend"
    schedule: { interval: weekly }
  - package-ecosystem: github-actions
    directory: "/"
    schedule: { interval: weekly }
```

На Bitbucket аналог — Renovate (bot в пайплайне) ⚠️.

## Грабли

> [!warning] Actions по тегу `@v4`
> Тег можно перезаписать — так и работала атака на `tj-actions`. Pin по полному SHA, обновления — через Dependabot.

> [!warning] Подпись без проверки
> Подписывать образы и не проверять подпись при деплое — театр. Проверка должна быть в пайплайне деплоя или admission policy (k8s).

> [!warning] Umbraco-пакеты из маркетплейса без ревью
> Пакет бэкофиса исполняется с правами приложения и видит БД. Перед добавлением — кто мейнтейнер, активность, исходники, лицензия.

> [!warning] SBOM, который никто не читает
> SBOM полезен, когда по нему можно ответить «где у нас уязвимая версия X?» за минуты. Храни SBOM всех релизов в одном месте (Dependency-Track или хотя бы артефакты релизов).

> [!warning] AI-агент ставит пакеты
> Агенты иногда «галлюцинируют» имена пакетов, а атакующие регистрируют такие имена (slopsquatting). Новый пакет от агента — только через review.

## 💡 Архитектор-угол

Для агентства с десятками клиентских проектов supply chain — это **масштабная** проблема: одна критичная CVE в Umbraco или популярном пакете — и надо за день понять, какие проекты затронуты. Отсюда требования: единый шаблон CI с SBOM, централизованный инвентарь (Dependency-Track / GitHub dependency graph), группировка обновлений Umbraco и SLA на patching (critical — 72 ч, high — 2 недели). Это отличный материал для ADR и для разговора с руководством об инвестициях в платформу.

## Самопроверка

> [!question]- Что нового в OWASP Top 10:2025 про supply chain?
> Категория A03 Software Supply Chain Failures расширила «Vulnerable and Outdated Components»: теперь это вся цепочка — зависимости, CI, билд, дистрибуция.

> [!question]- Чем SBOM отличается от provenance?
> SBOM — что внутри артефакта; provenance — откуда он, из какого коммита и каким билдером собран, подписанное утверждение.

> [!question]- Как package source mapping защищает от dependency confusion?
> Явно задаёт, из какого источника брать пакеты по шаблону имени; пакет `Agency.*` не будет взят с nuget.org, даже если там появится такое имя.

> [!question]- Что такое keyless signing в Sigstore?
> Cosign получает короткоживущий сертификат от Fulcio по OIDC-identity (например, workflow GitHub), подписывает, запись уходит в Rekor; долгоживущего ключа нет, проверяется identity подписавшего.

> [!question]- Какой уровень SLSA Build реалистичен для агентства и как его достичь?
> L2: хостед-билдер (GitHub Actions) генерирует подписанный provenance через `attest-build-provenance`; L3 — с изолированными reusable workflows.

## Задание

- [ ] Включи в лабе lock files, `--locked-mode`, NuGetAudit с ошибкой на high/critical, package source mapping.
- [ ] Настрой Dependabot (или Renovate) для NuGet, npm и actions, с группой Umbraco.
- [ ] Добавь в CI генерацию SBOM и provenance; проверь `gh attestation verify`.
- [ ] Запиши в `docs/security/supply-chain.md` SLA на обновления и процесс «новая критичная CVE → какие проекты затронуты».
