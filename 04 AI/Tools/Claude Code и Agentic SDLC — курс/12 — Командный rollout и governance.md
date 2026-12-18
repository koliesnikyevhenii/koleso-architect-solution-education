[[11 — Метрики, стоимость и качество|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Практикум и итоговый тест]]

# Урок 12 — Командный rollout и governance

> [!summary] Коротко
> Инструмент, которым хорошо пользуется лид, и инструмент, которым безопасно и предсказуемо пользуется команда из 10 человек на 15 клиентских репозиториях, — разные вещи. Rollout = **дистрибуция** (плагин + marketplace, managed settings), **политики** (что разрешено, на каких данных, через какого провайдера), **обучение** (не «вот вам инструмент», а процесс + практика + champions) и **управление рисками** (утечки между клиентами, prompt injection, деградация навыков, стоимость). Governance — это не запреты, а **ограждения, внутри которых можно ехать быстро**.

## Цель

Составить rollout-план Claude Code для команды/агентства: этапы, политики, артефакты (плагин, managed settings, шаблон CLAUDE.md), обучение, риск-реестр и критерии успеха.

## Термины

- **Managed settings** — настройки организации с наивысшим приоритетом: `managed-settings.json` (Windows `C:\Program Files\ClaudeCode\`, macOS `/Library/Application Support/ClaudeCode/`, Linux `/etc/claude-code/`), drop-ins `managed-settings.d/*.json`, MDM или server-managed из админки claude.ai (Team/Enterprise).
- **Marketplace** — git-репозиторий-каталог плагинов (`.claude-plugin/marketplace.json`); обычно — внутренний репозиторий команды на GitHub/Bitbucket.
- **Champion** — разработчик-проводник практики в своём проекте.
- **Data classification** — какие данные клиента можно отправлять какому провайдеру.
- **Provider routing** — Anthropic API / Claude Team-Enterprise / Bedrock / Vertex / Foundry: где обрабатываются данные и кто платит.
- **Paved road** — официальный путь, который проще любого обходного.
- **Skill atrophy** — деградация навыков у тех, кто перестаёт читать и понимать код.

## Теория

### Уровни зрелости

| Уровень | Как выглядит | Риск |
|---|---|---|
| 0. Энтузиасты | Каждый настраивает сам, промпты в личных заметках | Разные процессы, утечки, нет метрик |
| 1. Общая библиотека | Библиотека промптов в Confluence/вики, копии команд | Версии расходятся, копии устаревают |
| 2. Плагин | Командный workflow-плагин в marketplace, `enabledPlugins` в project settings | Плагин стоит, но не обновляется / не используется |
| 3. Платформа | Managed settings, политика данных, метрики, CI, обучение | Бюрократия, если перегнуть |
| 4. Непрерывное улучшение | Postmortem → context layer, квартальный rot-check, eval плагина | — |

Многие команды сейчас между 2 и 3. Урок — про переход на 3 без потери скорости.

### Дистрибуция: кто чем владеет

```mermaid
flowchart TB
    subgraph Org[Организация / платформа]
      MS[Managed settings<br/>deny, autoMode, MCP allowlist,<br/>telemetry, disable bypass]
      MP[Командный marketplace<br/>workflow-плагин + team kits]
      POL[AI usage policy<br/>data classification]
    end
    subgraph Repo[Репозиторий клиента]
      PS[.claude/settings.json<br/>enabledPlugins, permissions, hooks]
      CM[CLAUDE.md + rules]
      MCPJ[.mcp.json]
      REV[REVIEW.md]
    end
    subgraph Dev[Разработчик]
      US[~/.claude/settings.json<br/>autoMode environment]
      UC[~/.claude/CLAUDE.md]
    end
    MS -->|наивысший приоритет| PS & US
    MP --> PS
    POL --> MS
```

Порядок приоритета settings (docs/settings, 2026-12-18): **managed > CLI (`--settings`) > project local > project shared > user**. Массивы (`permissions.allow` и т. п.) **сливаются** между уровнями; deny на любом уровне блокирует, и managed deny не обходится `--allowedTools`.

Ключи, которые делают managed-уровень реальной границей:

| Ключ | Что даёт |
|---|---|
| `allowManagedPermissionRulesOnly` | Действуют только permission-правила из managed — локальные allow не расширяют доступ |
| `allowManagedHooksOnly` | Только hooks организации |
| `allowManagedMcpServersOnly` (+ `allowedMcpServers` / `deniedMcpServers`) | MCP только из разрешённого списка |
| `permissions.disableBypassPermissionsMode: "disable"` | Нельзя запустить `--dangerously-skip-permissions` |
| `permissions.disableAutoMode` | Запретить auto mode (если политика клиента требует подтверждений) |
| `sandbox.allowManagedDomainsOnly` | Сеть sandbox — только домены из managed |

> [!important] autoMode не читается из project settings
> По docs (auto-mode-config, 2026-12-18) классификатор auto mode берёт блок `autoMode` (`environment`, `allow`, `soft_deny`, `hard_deny`) только из **user** `~/.claude/settings.json`, **managed** settings или `--settings`/SDK — **не из `.claude/settings.json` репозитория**. Значит командные `hard_deny` надо раскатывать через managed settings (или через user-файлы по инструкции), а не коммитить в репо в надежде, что они сработают. Проверь, как это сделано в вашей командной skill настройки прав, — это хороший пример, почему правило «не пиши настройки по памяти, сверяй с docs» существует. Подробно — [[05 — Hooks и permissions|урок 5]].

Принципы:

1. **Policy-as-code**: всё, что выражается настройкой, — в settings через PR, а не в вики.
2. **Один источник процесса** — плагин; страница в Confluence/вики — его документация, а не параллельная версия.
3. **Project settings коммитятся**: `enabledPlugins`, `extraKnownMarketplaces`, `permissions`, `.mcp.json` без секретов — новый человек получает процесс при клонировании (marketplace применяется после того, как папке выдано доверие).
4. **User-слой — личный**: никаких командных правил и клиентских данных.

### Политика данных — главный вопрос клиента

| Вопрос | Варианты решения |
|---|---|
| Где обрабатываются данные? | Anthropic API / Team-Enterprise vs Bedrock (AWS-аккаунт и регион) vs Foundry (Azure) — см. [[Трек — Amazon Bedrock (.NET Solution Architect)]]; GitHub Action и GitLab CI поддерживают `use_bedrock` / `use_vertex` / `use_foundry` |
| Обучение на данных, retention | По **актуальным** Commercial Terms и договору ⚠️ — не цитируй по памяти |
| ZDR / HIPAA | Managed Code Review недоступен → self-hosted ревью (урок 9) |
| Что агент читает | deny/`sandbox.filesystem.denyRead` на секреты, `.env` вне доступа |
| Какие MCP | Allowlist на уровне организации; prod — никогда |
| Персональные данные | Никаких прод-дампов в локальной среде агента; синтетика / анонимизация |

Сформулируй классификацию **Public / Internal / Client-confidential / Regulated** и для каждого уровня — разрешённые провайдеры и инструменты. Одна страница, которую можно показать клиенту.

### Обучение: не курс, а практика

| Шаг | Формат | Результат |
|---|---|---|
| 1. Почему | 30 мин: модель контекста, workflow plan → implement → audit, как меняются роли | Общий язык |
| 2. Как | 2 ч воркшоп на песочнице (`agentlab-api`): одна фича по flow | Каждый прошёл цикл руками |
| 3. Pairing | 1–2 недели: champion в паре на реальном тикете | Перенос на реальный код |
| 4. Ритуалы | Еженедельно 15 мин «что сломалось у агента» → правка командной библиотеки промптов | Процесс учится |
| 5. Enablement pack | Одностраничник, FAQ, onboarding guide (можно генерировать командной skill) | Самостоятельный онбординг |

Отдельный трек — **QA и PM**: QA-трек из spec (Track Q), доступ к spec через Confluence/Claude Project (публикация `docs/` из репозитория в Confluence), [[Claude в Slack — курс/00 — Оглавление|Claude в Slack]] для вопросов по коду без IDE.

### Риск-реестр

| Риск | Вероятность | Влияние | Митигация |
|---|---|---|---|
| Данные клиента A уехали в репозиторий B (user CLAUDE.md, плагин, auto memory) | Средняя | Высокое | Safety scan плагина перед публикацией, ревью плагинов, нет клиентских данных в user-слое |
| Prompt injection через тикет / PR / веб / MCP-ответ | Средняя | Высокое | Rule of Two для unattended, обёртка внешнего текста как данных, read-only MCP, нет секретов в окружении |
| Необратимое действие (deploy, drop, force-push) | Низкая | Критическое | `hard_deny` в managed, нет прод-кредов у агента, «Claude does not press the button» |
| Рост стоимости без эффекта | Средняя | Среднее | Бюджеты, cost per PR (урок 11), модели и effort по политике |
| Падение качества | Средняя | Высокое | Fresh-session audit, Code Review, тесты из spec, ревью человеком |
| Skill atrophy у джунов | Высокая | Среднее | Объяснение diff на ревью, задачи без агента, менторство, output style `Learning`/`Explanatory` |
| Shadow tooling (личные ключи, левые MCP) | Средняя | Среднее | `allowManagedMcpServersOnly`, удобный официальный путь |
| Vendor lock-in | Средняя | Среднее | Процесс в markdown/git, MCP как стандарт, Bedrock/Foundry как опция |

### Что запрещать

Короткий список, который **всегда** держится, лучше длинного, который отключают (хороший принцип для любой командной политики прав):

- Никогда: деплой, удаление веток, force-push, деструктивный SQL вне local, правка `.env`/секретов/prod-конфигов, MCP к prod.
- Никогда без человека: внешняя коммуникация (письма, комментарии клиенту), merge в main.
- Остальное разрешено, но проходит через gate chain и ревью.

## Практика

Шаблон `managed-settings.json` для агентства (ключи сверены с docs/settings-reference 2026-12-18; значения — иллюстрация):

```json
{
  "permissions": {
    "deny": [
      "Bash(git push --force *)",
      "Bash(git push -f *)",
      "Bash(az webapp deploy *)",
      "Edit(**/.env)",
      "Edit(**/appsettings.Production.json)",
      "Read(**/.env)"
    ],
    "disableBypassPermissionsMode": "disable"
  },
  "autoMode": {
    "environment": [
      "$defaults",
      "Cloud: Azure App Service (production slots contain 'prod'), AWS for some clients",
      "Source control: Bitbucket; protected branches: master, main"
    ],
    "hard_deny": [
      "$defaults",
      "Any deploy to an environment whose name contains prod or production",
      "Any destructive SQL (DROP, TRUNCATE, DELETE without WHERE) against a non-local database"
    ]
  },
  "allowManagedMcpServersOnly": true,
  "allowedMcpServers": [
    { "serverUrl": "https://docs.umbraco.com/*" },
    { "serverUrl": "https://mcp.atlassian.com/*" },
    { "serverUrl": "https://mcp.figma.com/*" },
    { "serverCommand": ["npx", "-y", "@umbraco-cms/mcp-dev@lts-17"] }
  ],
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://otel.internal.example:4318"
  }
}
```

> Элементы `allowedMcpServers` — объекты с одним ключом: `serverUrl` (с `*`), `serverCommand` (точное совпадение массива команды и аргументов) или `serverName`. **`serverName` — не security control**: это метка, которую пользователь сам даёт серверу, поэтому для удалённых — `serverUrl`, для stdio — `serverCommand` (docs/managed-mcp, 2026-12-18). Пустой массив `[]` = запрещено всё; отсутствие ключа = разрешено всё. Для «общего набора серверов всем» есть `managedMcpServers` (только HTTP/SSE), для полного контроля — отдельный файл `managed-mcp.json` рядом с managed settings. URL Figma MCP — ⚠️ сверь. Поле `autoMode.hard_deny` описывается **прозой**, его читает классификатор; `"$defaults"` сохраняет встроенные правила. Проверка: `claude auto-mode config` и `claude auto-mode critique`.

Хороший личный user-файл обычно уже содержит рабочий пример: `autoMode.soft_deny` с правилом вроде «`dotnet publish` на Prod — только по явной просьбе» и подробный `environment` (облако, ветки, чувствительные пути). Для команды — вынести общую часть в managed, а проектную (имена репозиториев, хосты) оставить в user-файлах конкретных людей на конкретном клиенте.

Скелет rollout-плана (`team-claude-kit/docs/rollout-plan.md`):

```markdown
# Claude Code rollout — <team>

## Goal and success criteria (90 days)
- ≥ 80% of merged PRs went through the plan → implement → audit workflow (plugin commands in session logs / PR template)
- Lead time for changes −20% vs baseline; change failure rate not worse
- Cost per merged PR within budget; zero data incidents

## Phases
1. Pilot (weeks 1–4): 2 champions, 1 internal + 1 client repo, baseline metrics
2. Team (weeks 5–8): workshop, pairing, plugin enabled in all active repos, managed settings rolled out
3. Clients (weeks 9–12): data classification agreed per client, provider decided (API / Bedrock / Foundry)

## Policies
- AI usage policy v1, data classification, managed settings (repo link)

## Training
- Why (30 min), How workshop (2 h), pairing, weekly 15-min retro

## Risks (top 5) with owners
## Cadence: monthly metrics review; quarterly policy + CLAUDE.md rot check
```

## Грабли

> [!warning] Политика в вики, а не в настройках
> «Мы договорились не трогать prod» без deny-правил — пожелание. Всё выразимое — в settings через PR.

> [!warning] Настройка не в том файле
> `autoMode` в project settings молча игнорируется; опечатка в ключе — тоже молча. После раскатки — проверка, что правило **срабатывает** (`/permissions`, `claude auto-mode config`, попытка запрещённого действия в песочнице).

> [!warning] Bus factor 1
> Плагин, marketplace и знание о процессе у одного человека — процесс умирает с его отпуском. Минимум 2 владельца плагина + champions.

> [!warning] Запретить всё
> Слишком жёсткие правила → личные инструменты и ключи (shadow tooling) → потеря контроля и метрик. Официальный путь должен быть самым удобным.

> [!warning] Обновления плагина без версии
> Команды меняются под ногами. Semver в `plugin.json`, changelog, eval перед релизом (`experimental.evals` / `claude plugin eval` ⚠️ — экспериментальная функция).

> [!warning] Клиент узнал последним
> AI на клиентском коде без согласования — репутационный риск. Провайдер и классификация данных — в договоре или письменном согласовании.

## 💡 Архитектор-угол

Rollout AI-инструментов — классическая задача платформенного архитектора: **paved road**. Ты не заставляешь людей — ты делаешь правильный путь самым коротким: плагин уже включён в репозитории, `/verify` уже есть, MCP уже настроен с правильными правами, политика уже в managed settings, метрики уже собираются. В разговоре с CTO клиента это звучит так: «Мы не "разрешили ChatGPT", мы построили контролируемую платформу: вот границы данных, вот гарантии в конфигурации, вот метрики эффекта, вот как мы учим людей». Это и есть разница между лидом, который пользуется инструментом, и архитектором, который отвечает за систему.

## Самопроверка

> [!question]- Почему процесс распространяется плагином, а не копиями промптов?
> Одна версия, обновления через marketplace, namespacing, состав (skills + agents + hooks + MCP) едет вместе. Копии расходятся — старая версия в вики против свежей в плагине — типичный пример.

> [!question]- Где должны жить командные `hard_deny` для auto mode и почему не в репо?
> В managed settings (или в user settings по инструкции): по docs классификатор читает `autoMode` только из user, managed и `--settings`/SDK, а project `.claude/settings.json` игнорирует.

> [!question]- Что даёт `allowManagedPermissionRulesOnly`?
> Локальные/проектные allow-правила перестают действовать — разрешено только то, что задала организация. Сильная мера для регулируемых клиентов, но она же убивает гибкость: использовать точечно.

> [!question]- Как ответить клиенту «наши данные не утекут в модель?»
> Классификацией данных и выбором провайдера (API/Enterprise по условиям договора, Bedrock/Foundry в своём облаке), техническими гарантиями (deny и sandbox на секреты, нет prod-доступа и prod-данных) и процессом (ревью, логи, телеметрия).

> [!question]- Почему жёсткие запреты могут ухудшить безопасность?
> Люди уходят в личные инструменты и ключи — организация теряет контроль и видимость. Нужен короткий список гарантированных запретов и удобный официальный путь.

## Задание

- [ ] Написать `team-claude-kit/docs/rollout-plan.md` по скелету (цели, фазы, политики, обучение, риски с владельцами).
- [ ] Написать `team-claude-kit/policy/managed-settings.template.json`, **сверить каждый ключ** с docs/settings-reference и записать дату проверки.
- [ ] Проверить, где на самом деле живут `hard_deny` в ваших проектах, и что классификатор их видит (`claude auto-mode config`).
- [ ] Составить одностраничную классификацию данных (4 уровня × провайдеры/инструменты).
- [ ] Провести 30-минутный «Почему» для 2–3 коллег; вопросы — в FAQ.
