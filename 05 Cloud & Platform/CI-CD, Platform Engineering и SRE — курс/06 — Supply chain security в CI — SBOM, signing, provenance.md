[[05 — GitOps и environment promotion|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — IDP и golden paths — platform as product]]

# Урок 6 — Supply chain security в CI: SBOM, signing, provenance

> [!summary] Коротко
> Атаки на supply chain (SolarWinds, Codecov, xz-utils, компрометация популярных GitHub Actions и npm-пакетов) бьют не по твоему коду, а по тому, **как он собирается и из чего**. Защита строится из трёх слоёв: **SBOM** — знать, что внутри артефакта; **подпись** — доказать, что артефакт выпустил ты; **provenance** (SLSA) — доказать, где, из какого коммита и каким pipeline он собран. Последний шаг — **проверка при деплое** (admission policy), иначе всё это — просто красивые файлы.

## Цель

Добавить в pipeline генерацию SBOM, keyless-подпись образа, provenance-аттестацию и проверку подписи при деплое в Kubernetes; понимать уровни SLSA и угрозы самого CI.

## Термины

- **SBOM** — Software Bill of Materials; форматы **CycloneDX** (OWASP) и **SPDX** (Linux Foundation).
- **VEX** — Vulnerability Exploitability eXchange: «CVE есть в SBOM, но нас не затрагивает, потому что…».
- **Sigstore** — открытая инфраструктура подписи: **cosign** (подпись), **Fulcio** (CA, выдаёт короткоживущий сертификат по OIDC), **Rekor** (transparency log).
- **Keyless signing** — подпись без хранения ключа: identity = OIDC-токен CI (тот же, что в уроке 3).
- **Attestation** — подписанное утверждение (in-toto) о предмете: provenance, SBOM, результаты тестов.
- **SLSA** — Supply-chain Levels for Software Artifacts; v1.0 Build track: L1 (provenance есть), L2 (hosted build, подписанная provenance), L3 (изолированный, защищённый build).
- **Admission controller** — Kyverno / Sigstore policy-controller / Ratify: проверяют подпись перед запуском пода.

## Теория

### Угрозы цепочки

```mermaid
flowchart LR
    DEV[Разработчик] -->|A: украденный аккаунт,<br/>нет review| SRC[(Source)]
    SRC -->|B: компрометация CI,<br/>вредный action| BLD[Build]
    DEP[(NuGet / npm / base image)] -->|C: typosquatting,<br/>вредная версия| BLD
    BLD -->|D: подмена артефакта<br/>в registry| REG[(Registry)]
    REG -->|E: деплой неподписанного| RUN[Prod]
```

| Угроза | Контроль |
|---|---|
| A. Изменение исходников без review | Branch rulesets, CODEOWNERS, подписанные коммиты (урок 1) |
| B. Компрометация pipeline | Pin actions по SHA, минимальные `permissions`, OIDC вместо секретов (урок 3), изолированные runners |
| C. Вредная зависимость | Lock files + locked mode (урок 2), NuGet package source mapping, `dotnet list package --vulnerable`, Dependabot/Renovate, SBOM + сканирование |
| D. Подмена артефакта | Подпись + digest, immutable tags |
| E. Деплой неизвестного | Admission policy: только подписанные нашим workflow образы с provenance |

Это одна грань threat model из [[Security Architecture — курс/00 — Оглавление|Security]]-курса — там STRIDE для всей системы, здесь — для конвейера.

### SLSA — что реально достижимо

- **L1**: provenance генерируется (даже неподписанная). Почти бесплатно.
- **L2**: build на hosted-платформе, provenance подписана платформой. GitHub-hosted runners + `actions/attest` → L2.
- **L3**: build изолирован от других runs, секреты подписи недоступны пользовательским шагам; provenance генерирует доверенный reusable workflow. GitHub artifact attestations + reusable workflow ⚠️ позиционируются как путь к L3 — сверь формулировку в docs.github.com.

Для агентства цель на год: **L2 для всех образов + admission policy в prod-кластерах**.

### Где хранить и как проверять

Подписи и аттестации хранятся рядом с образом в OCI registry (referrers) и/или в GitHub Attestations API; Rekor даёт публичную прозрачность (для приватных репозиториев GitHub использует собственный instance, не публичный Rekor ⚠️).

## Практика

### Workflow: SBOM + attestation + cosign

```yaml
name: release-image
on:
  push: { branches: [main] }

permissions:
  contents: read
  packages: write
  id-token: write        # OIDC для keyless и attestations
  attestations: write

jobs:
  image:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4          # в проде: пиннинг по SHA, см. Грабли
      - uses: actions/setup-dotnet@v4
        with: { global-json-file: global.json }

      - name: SBOM (CycloneDX for .NET)
        run: |
          dotnet tool install --global CycloneDX
          dotnet CycloneDX src/Orders.Api/Orders.Api.csproj -o sbom -F Json   # ⚠️ флаги формата зависят от версии тула
      - name: Vulnerable packages gate
        run: |
          dotnet list src/Orders.Api package --vulnerable --include-transitive 2>&1 | tee vuln.txt
          ! grep -E "Critical|High" vuln.txt

      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: push
        uses: docker/build-push-action@v6
        with:
          file: src/Orders.Api/Dockerfile
          push: true
          tags: ghcr.io/${{ github.repository }}/orders-api:${{ github.sha }}

      - name: Build provenance attestation
        uses: actions/attest@v2          # ⚠️ версия; attest-build-provenance с v4 — обёртка над actions/attest
        with:
          subject-name: ghcr.io/${{ github.repository }}/orders-api
          subject-digest: ${{ steps.push.outputs.digest }}
          push-to-registry: true

      - name: SBOM attestation
        uses: actions/attest-sbom@v2
        with:
          subject-name: ghcr.io/${{ github.repository }}/orders-api
          subject-digest: ${{ steps.push.outputs.digest }}
          sbom-path: sbom/bom.json
          push-to-registry: true

      - uses: sigstore/cosign-installer@v3
      - name: Keyless sign (cosign)
        run: cosign sign --yes ghcr.io/${{ github.repository }}/orders-api@${{ steps.push.outputs.digest }}
```

Проверка вручную:

```bash
# GitHub attestations
gh attestation verify oci://ghcr.io/acme/orderflow/orders-api@sha256:ab12... -R acme/orderflow
gh attestation verify oci://ghcr.io/acme/orderflow/orders-api@sha256:ab12... -R acme/orderflow \
  --predicate-type https://cyclonedx.org/bom    # ⚠️ predicate type для CycloneDX; для SPDX — https://spdx.dev/Document/v2.3

# cosign keyless: проверяем identity = конкретный workflow
cosign verify ghcr.io/acme/orderflow/orders-api@sha256:ab12... \
  --certificate-identity-regexp '^https://github.com/acme/orderflow/.github/workflows/release-image.yml@refs/heads/main$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

### Admission: Kyverno пускает только подписанные образы

```yaml
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata: { name: verify-orderflow-images }
spec:
  validationFailureAction: Enforce
  webhookTimeoutSeconds: 15
  rules:
    - name: signed-by-release-workflow
      match:
        any:
          - resources:
              kinds: [Pod]
              namespaces: [orderflow-staging, orderflow-prod]
      verifyImages:
        - imageReferences: ["ghcr.io/acme/orderflow/*"]
          mutateDigest: true
          verifyDigest: true
          attestors:
            - entries:
                - keyless:
                    subject: "https://github.com/acme/orderflow/.github/workflows/release-image.yml@refs/heads/main"
                    issuer: "https://token.actions.githubusercontent.com"
                    rekor: { url: https://rekor.sigstore.dev }
```

⚠️ Kyverno 1.13+ вводит новый `ImageValidatingPolicy` CRD; `ClusterPolicy.verifyImages` ещё работает, но сверь с kyverno.io. Для приватных GitHub-репозиториев проверка GitHub-аттестаций требует trusted root GitHub, а не публичного Sigstore ⚠️.

### .NET-специфика

```xml
<!-- nuget.config: package source mapping — пакеты Acme.* только из внутреннего фида -->
<packageSourceMapping>
  <packageSource key="nuget.org"><package pattern="*" /></packageSource>
  <packageSource key="acme-internal"><package pattern="Acme.*" /></packageSource>
</packageSourceMapping>
```

Защищает от dependency confusion: пакет `Acme.Payments` с nuget.org не подтянется вместо внутреннего. Плюс `<NuGetAudit>true</NuGetAudit>` и `<NuGetAuditMode>all</NuGetAuditMode>` (.NET 9+ по умолчанию аудит транзитивных) превращают известные CVE в предупреждения сборки (а с `TreatWarningsAsErrors` — в ошибки).

## Грабли

> [!warning] Actions по тегу
> `uses: some/action@v3` — тег можно переписать (так произошла компрометация tj-actions/changed-files в 2025). Pin по полному commit SHA + Dependabot/Renovate для обновлений.

> [!warning] Подпись без проверки
> Подписывать и не проверять при деплое = театр безопасности. Ценность появляется только с admission policy / проверкой в deploy-джобе.

> [!warning] Identity в проверке слишком широкая
> `--certificate-identity-regexp '.*'` принимает подпись любого GitHub workflow в мире. Фиксируй репозиторий, файл workflow и ref.

> [!warning] SBOM, который никто не читает
> SBOM полезен, когда его сканируют (Dependency-Track, Grype, GitHub dependency graph) и когда по нему можно ответить на «где у нас уязвимая версия X?» за минуты.

> [!warning] Base image без обновлений
> Образ подписан, но собран на `aspnet:8.0` полугодовой давности с CVE в OpenSSL. Регулярная пересборка (weekly) + pin по digest с Renovate.

## 💡 Архитектор-угол

Supply chain — тема, где архитектор говорит с клиентом и аудитором: EU **Cyber Resilience Act** ⚠️ (требования к SBOM и обработке уязвимостей для продуктов с цифровыми элементами, поэтапно до 2027) и запросы enterprise-клиентов «дайте SBOM» уже реальность. Предложи **уровень SLSA как нефункциональное требование** в спецификации, а pipeline-шаблон (урок 7) — как способ дать его всем проектам бесплатно. И помни, что CI — привилегированная система: его компрометация = компрометация всех клиентов агентства.

## Самопроверка

> [!question]- Чем provenance отличается от подписи?
> Подпись доказывает, кто выпустил артефакт. Provenance — подписанное описание, *как* он собран: репозиторий, коммит, workflow, runner, входные параметры.

> [!question]- Что такое keyless signing и где тут ключ?
> Cosign получает короткоживущий сертификат от Fulcio в обмен на OIDC-токен CI; ключ эфемерный, живёт минуты; запись — в transparency log. Хранить ключ не нужно.

> [!question]- Как защититься от dependency confusion в NuGet?
> Package source mapping в `nuget.config`, свои префиксы пакетов (зарезервированные на nuget.org), lock files + locked mode.

> [!question]- Почему SLSA L2, а не L3, — реалистичная цель для агентства?
> L2 достигается hosted runners + платформенной аттестацией почти без усилий; L3 требует изолированной сборки и доверенных reusable workflows, контроля над всеми pipeline — дорого для десятков клиентских репо.

> [!question]- Что проверяет Kyverno-политика из урока?
> Что образ из `ghcr.io/acme/orderflow/*` подписан keyless-подписью конкретного workflow на `main` с issuer GitHub, и подменяет тег на digest.

## Задание

- [ ] Добавить в OrderFlow генерацию CycloneDX SBOM, `NuGetAudit`, package source mapping.
- [ ] Добавить `actions/attest` + `actions/attest-sbom` + cosign keyless; проверить `gh attestation verify` и `cosign verify`.
- [ ] Перевести все `uses:` на SHA-пиннинг; включить Renovate/Dependabot для actions.
- [ ] Установить Kyverno в kind, включить политику для `orderflow-staging`; попытаться задеплоить неподписанный образ — должен быть отказ.
- [ ] Дописать в threat model OrderFlow (курс Security) раздел «CI/CD supply chain».
