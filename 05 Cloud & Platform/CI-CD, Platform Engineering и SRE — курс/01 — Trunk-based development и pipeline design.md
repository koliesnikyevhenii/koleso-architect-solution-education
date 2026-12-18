[[00 — Оглавление|Оглавление]] · Следующий: [[02 — GitHub Actions и Bitbucket Pipelines для .NET]]

# Урок 1 — Trunk-based development и pipeline design

> [!summary] Коротко
> Скорость и стабильность delivery не противоречат друг другу: исследования DORA раз за разом показывают, что команды, которые деплоят чаще и **маленькими порциями**, ещё и реже ломают прод. Основа — trunk-based development (короткие ветки, частая интеграция в `main`), отделение **deploy** от **release** (feature flags) и pipeline, спроектированный как продукт: быстрый feedback, один артефакт на все окружения, явные quality gates.

## Цель

Уметь выбрать branching-модель для команды, спроектировать стадии pipeline с бюджетом времени и объяснить бизнесу, почему «релиз раз в месяц после code freeze» — это риск, а не осторожность.

## Термины

- **Trunk / mainline** — единственная долгоживущая ветка (`main`).
- **Short-lived feature branch** — ветка, живущая < 1–2 дней, сливается через PR.
- **Continuous Integration** — не «у нас есть Jenkins», а практика: каждый разработчик интегрирует в trunk минимум раз в день, и сборка trunk всегда зелёная.
- **Continuous Delivery** — каждый коммит в trunk *может* уйти в прод нажатием кнопки. **Continuous Deployment** — уходит автоматически.
- **Build once, deploy many** — один и тот же артефакт (образ с digest) продвигается по окружениям; конфигурация — снаружи.
- **Quality gate** — автоматическая проверка, блокирующая продвижение (тесты, покрытие нового кода, scan, SLO-проверка canary).
- **Lead time for changes** — от коммита до прода. **Change failure rate** — доля деплоев, вызвавших деградацию.
- **Merge queue** — очередь, которая проверяет PR поверх актуального `main` перед слиянием.

## Теория

### Модели ветвления

| Модель | Как живёт | Где уместна | Цена |
|---|---|---|---|
| **GitFlow** | `develop`, `release/*`, `hotfix/*`, долгие feature-ветки | Коробочный софт с версиями на поддержке | Merge hell, интеграция в конце, lead time — недели |
| **GitHub Flow** | `main` + короткие PR-ветки, деплой из `main` | Веб-сервисы, большинство команд | Нужны хорошие тесты и flags |
| **Trunk-based** | Коммиты в `main` (или PR < 1 дня), release branches только «срезом» при необходимости | Высокая частота деплоев, зрелые команды | Дисциплина: flags, branch by abstraction |
| **Environment branches** (`dev`/`staging`/`prod` ветки) | Мержи между ветками = продвижение | Часто в агентствах «исторически» | Разные артефакты в окружениях, дрейф, cherry-pick |

Для агентства с Umbraco-проектами типичная картина — environment branches в Bitbucket (`develop` → `staging` → `master`) и сборка **отдельно для каждой ветки**. Проблема: в прод уходит не тот бинарник, который тестировал QA. Целевая модель — GitHub Flow/trunk-based + один артефакт + продвижение через deploy-стадии.

### Deploy ≠ Release

Короткие ветки возможны только если незаконченную фичу можно влить в `main` **выключенной**. Техники:
- **Feature flags** (урок 4) — код есть, поведение выключено.
- **Branch by abstraction** — вводишь интерфейс, за ним старая и новая реализация, переключаешь, удаляешь старую.
- **Dark launch** — новая ветка кода выполняется, но результат не показывается (сравнение).
- **Expand / contract** для БД — сначала добавляешь колонку (совместимо со старым кодом), потом переключаешь код, потом удаляешь старое.

### Анатомия pipeline

```mermaid
flowchart LR
    PR[PR opened] --> F[Fast lane<br/>≤ 10 мин<br/>build · unit · lint · SAST]
    F --> MQ[Merge queue<br/>те же проверки на main+PR]
    MQ --> M[main]
    M --> B[Build artifact<br/>образ@sha256 · SBOM · подпись]
    B --> I[Integration / contract tests<br/>Testcontainers]
    I --> D1[Deploy dev] --> D2[Deploy staging<br/>smoke + e2e]
    D2 -->|approval или SLO gate| D3[Prod canary 5%]
    D3 -->|метрики ок| D4[Prod 100%]
```

Принципы:
1. **Feedback budget**: PR-проверки ≤ 10 минут, иначе люди начинают батчить изменения. Долгие e2e — после merge, а не в PR.
2. **Fail fast order**: дешёвые и самые «ломкие» проверки первыми (restore/build, format, unit), дорогие — позже.
3. **Один артефакт**: собираешь в стадии `build` один раз, дальше только ссылаешься на digest. Конфигурация окружения — env vars / App Configuration / Key Vault, не `#if RELEASE`.
4. **Идемпотентные деплои**: повторный запуск deploy-джоба не должен ломать окружение.
5. **Pipeline as code** в том же репо, с review, с reusable-шаблонами (урок 2, урок 7).
6. **Rollback — тоже путь pipeline**: «откатиться» = задеплоить предыдущий digest или выключить flag, а не ручной FTP.

### DORA как язык с бизнесом

Четыре ключевые метрики (в новых отчётах добавлена **rework rate** ⚠️): deployment frequency, lead time, change failure rate, failed deployment recovery time. Архитектору они нужны, чтобы обсуждать delivery цифрами: «lead time 12 дней, из них 9 — ожидание QA-окна» → аргумент за автоматизацию, а не «давайте внедрим Kubernetes».

## Практика

Branch protection для `main` через GitHub CLI (rulesets — новый механизм вместо классических branch protection rules):

```bash
gh api repos/:owner/orderflow/rulesets -X POST --input - <<'JSON'
{
  "name": "main-protection",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["refs/heads/main"], "exclude": [] } },
  "rules": [
    { "type": "pull_request", "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": true,
        "require_last_push_approval": false,
        "required_review_thread_resolution": true } },
    { "type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [ { "context": "ci / fast-lane" } ] } },
    { "type": "non_fast_forward" },
    { "type": "merge_queue", "parameters": {
        "merge_method": "SQUASH", "grouping_strategy": "ALLGREEN",
        "max_entries_to_build": 5, "min_entries_to_merge": 1,
        "max_entries_to_merge": 5, "min_entries_to_merge_wait_minutes": 1,
        "check_response_timeout_minutes": 30 } }
  ]
}
JSON
```

⚠️ Набор полей `merge_queue` в REST API ruleset написан по памяти — сверь с docs.github.com (Rulesets API) перед запуском.

Скелет workflow, отражающий дизайн выше (детали — в уроке 2):

```yaml
# .github/workflows/ci.yml
name: ci
on:
  pull_request:
  merge_group:          # merge queue запускает те же проверки
  push:
    branches: [main]

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  fast-lane:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-dotnet@v4
        with: { global-json-file: global.json }
      - run: dotnet format --verify-no-changes
      - run: dotnet build -c Release
      - run: dotnet test -c Release --no-build --filter "Category!=Integration"

  build-artifact:
    if: github.event_name == 'push'
    needs: fast-lane
    uses: ./.github/workflows/build-image.yml   # reusable, урок 2
    with: { service: orders-api }
```

Feature flag для незаконченной фичи — минимум, чтобы ветка могла влиться сегодня:

```csharp
// Program.cs — Orders.Api
builder.Services.AddFeatureManagement();

app.MapPost("/orders", async (CreateOrder cmd, IFeatureManager features, OrderService svc) =>
{
    var order = await features.IsEnabledAsync("NewPricingEngine")
        ? await svc.CreateWithNewPricingAsync(cmd)
        : await svc.CreateAsync(cmd);
    return Results.Created($"/orders/{order.Id}", order);
});
```

## Грабли

> [!warning] «Trunk-based» без тестов
> Если unit/integration-покрытие слабое, частые мержи в `main` просто чаще ломают `main`. Порядок: сначала надёжный fast lane и flags, потом сокращение жизни веток.

> [!warning] Сборка на каждое окружение
> `dotnet publish` отдельно в staging и prod = разные бинарники (другие версии транзитивных пакетов, другой SDK на агенте). Собирай один раз, продвигай digest.

> [!warning] Flag debt
> Каждый flag — ветка в коде. Без владельца и даты удаления через год их 200, и никто не знает, какая комбинация в проде. Заводи тикет на удаление вместе с flag.

> [!warning] Merge queue без `merge_group` trigger
> Если workflow не слушает событие `merge_group`, required check никогда не появится, и очередь зависнет.

> [!warning] Схема БД и trunk
> Миграция, удаляющая колонку, в одном релизе с кодом, который перестал её читать, ломает blue/green и rollback. Только expand → migrate → contract в разных релизах.

## 💡 Архитектор-угол

Branching-модель — архитектурное решение, а не вкус команды: она определяет, **сколько версий системы одновременно существует** и сколько интеграционного риска копится. Оформи её ADR'ом с DORA-метриками «до» и целевыми «после». Для агентства с десятком клиентских проектов выигрывает **единый шаблон pipeline** (reusable workflow / Bitbucket pipe) — это зародыш платформы из урока 7. И помни про Conway: если QA работает «окнами» раз в неделю, никакой pipeline не даст lead time меньше недели — меняется процесс, не YAML.

## Самопроверка

> [!question]- Почему environment branches (`develop`/`staging`/`master`) — антипаттерн для CD?
> Каждая ветка собирается отдельно → в прод уходит не протестированный бинарник; мержи между ветками копят конфликты и cherry-pick'и; состояние окружений расходится. CD требует build once, deploy many.

> [!question]- Как влить незаконченную фичу в trunk, не показав её пользователям?
> Feature flag (выключен по умолчанию), branch by abstraction или dark launch. Деплой отделён от релиза.

> [!question]- Зачем merge queue, если PR и так проверен?
> PR проверялся против старого `main`. Два зелёных PR могут вместе дать красный `main`. Очередь проверяет комбинацию «актуальный main + PR» до слияния.

> [!question]- Какой бюджет времени на PR-проверки и почему?
> ≈10 минут. Дольше — разработчики переключаются, батчат изменения, ветки живут дольше, интеграционный риск растёт.

> [!question]- Какие 4 DORA-метрики и что они балансируют?
> Deployment frequency и lead time (скорость) vs change failure rate и recovery time (стабильность). Хорошие команды улучшают обе пары одновременно.

## Задание

- [ ] В репозитории OrderFlow включить ruleset на `main` (PR + 1 review + required check `ci / fast-lane` + merge queue).
- [ ] Нарисовать текущий pipeline своего реального проекта (Bitbucket) и целевой по схеме выше; посчитать текущий lead time по последним 10 PR.
- [ ] Добавить `Microsoft.FeatureManagement` в `Orders.Api` и flag `NewPricingEngine` (выключен).
- [ ] Написать ADR-001 «Branching model и build once, deploy many» для OrderFlow.
