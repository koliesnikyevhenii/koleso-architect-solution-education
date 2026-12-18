[[02 — CLAUDE.md как архитектурный документ|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Subagents и делегирование]]

# Урок 3 — Skills и slash-команды

> [!summary] Коротко
> Skill — это **процедура или справочник, упакованный в папку** (`SKILL.md` + скрипты, шаблоны, reference-файлы), который агент подгружает либо сам — по описанию, — либо по `/name`. Slash-команды (`.claude/commands/*.md`) теперь **слились со skills**: старый формат работает, но новые вещи пишут как skills, потому что только они умеют иметь вспомогательные файлы. Для команды skill — это способ превратить «промпт из Confluence» в **версионируемый, тестируемый, распространяемый плагином инструмент**. Типичная эволюция командной библиотеки — от папки с набором команд к плагину с десятками skills, разложенных по стадиям delivery.

## Цель

Уметь спроектировать и написать skill (frontmatter, аргументы, вставка вывода команд, supporting files), решить, что делать skill'ом, а что — subagent'ом или hook'ом, и упаковать набор skills в плагин с marketplace.

## Термины

- **`SKILL.md`** — главный файл skill'а: YAML frontmatter + инструкции.
- **Model-invoked vs user-invoked** — skill вызывается моделью по описанию или пользователем через `/name`; управляется `disable-model-invocation` и `user-invocable`.
- **Progressive disclosure** — описания всех skills всегда в контексте; тело грузится при вызове; supporting files — когда skill их читает.
- **Supporting files** — скрипты, шаблоны, справочники в папке skill'а; путь — `${CLAUDE_SKILL_DIR}`.
- **Shell injection** — `` !`команда` `` в теле skill'а: вывод команды подставляется **до** отправки модели.
- **`context: fork`** — skill выполняется в отдельном контексте (как subagent), возвращая результат.
- **Plugin** — пакет (`.claude-plugin/plugin.json` + `skills/`, `commands/`, `agents/`, `hooks/hooks.json`, `.mcp.json`…), вызывается с namespace `/plugin:skill`.
- **Marketplace** — git-репозиторий с `.claude-plugin/marketplace.json`, каталог плагинов.

## Теория

### Где живут skills и кто побеждает

| Уровень | Путь | Видимость |
|---|---|---|
| Enterprise | managed-каталог | Вся организация |
| Personal | `~/.claude/skills/<name>/SKILL.md` | Ты во всех проектах |
| Project | `.claude/skills/<name>/SKILL.md` (и вложенные `.claude/skills/` в подпапках) | Все, кто клонировал репо |
| Plugin | `<plugin>/skills/<name>/SKILL.md` | Те, у кого включён плагин; `/plugin-name:skill-name` |

При конфликте имён: enterprise > personal > project; плагины изолированы namespace'ом. Команда `.claude/commands/deploy.md` по-прежнему работает как `/deploy` и принимает тот же frontmatter (кроме `name` и `paths`).

### Frontmatter: поля, которые реально нужны

| Поле | Зачем |
|---|---|
| `name`, `description` | Имя и **триггер**: модель решает вызвать skill по description. Пиши, *когда* использовать, с фразами пользователя |
| `when_to_use` | Отдельное поле для условий вызова |
| `argument-hint`, `arguments` | Подсказка в автодополнении; именованные аргументы → `$name` |
| `disable-model-invocation: true` | Только ручной вызов — для процедур с побочными эффектами (release, deploy-плана) |
| `user-invocable: false` | Только модель вызывает — фоновое знание (например, конвенции uSync) |
| `allowed-tools` / `disallowed-tools` | Сузить инструменты на время skill'а |
| `model`, `effort` | Тяжёлый review — сильнее модель; рутина — дешевле |
| `context: fork` + `agent` | Выполнить в изолированном контексте, опционально конкретным subagent'ом |
| `paths` | Skill активен только при работе с подходящими файлами |
| `hooks` | Hooks, действующие пока skill активен |

Подстановки: `$ARGUMENTS`, `$0`/`$1` (или `$ARGUMENTS[N]`), `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PROJECT_DIR}`, в плагине — `${CLAUDE_PLUGIN_ROOT}`. Тело держи **до ~500 строк**; длинные справочники — в supporting files.

> [!note] Частая находка в старых библиотеках
> Скопированные через вики или заметки команды иногда начинаются с `***` вместо `---` (редактор «улучшил» разделитель). Для YAML frontmatter нужны именно `---`: с `***` Claude Code не увидит `description`/`argument-hint` и будет считать весь файл телом. Это ещё один аргумент брать команды из плагина, а не из копий.

### Что делать skill'ом, а что — нет

```mermaid
flowchart TD
    X[Повторяемая вещь] --> A{Должна происходить<br/>всегда, без суждения?}
    A -- да --> H[Hook / permission<br/>урок 5]
    A -- нет --> B{Нужен чистый контекст,<br/>независимый взгляд?}
    B -- да --> S[Subagent<br/>урок 4<br/>или skill с context: fork]
    B -- нет --> C{Процедура со шагами<br/>или справочник?}
    C -- да --> SK[Skill]
    C -- нет, правило --> CM[CLAUDE.md / rules<br/>урок 2]
    SK --> D{Нужна внешняя система?}
    D -- да --> MCP[Skill + MCP<br/>урок 6]
```

Хороший skill: **узкий, с ясным триггером, с точками остановки и проверяемым результатом**. Паттерны, которые стоит закладывать в командные skills: секция «Argument resolution» (не угадывать аргументы — показать список и спросить), явные `STOP`, «Do not write from memory — read the docs first». Это и есть паттерны качественного skill'а.

### Shell injection — контекст без лишних tool calls

```markdown
## Current state
- Branch: !`git branch --show-current`
- Changed files: !`git diff --name-only origin/main...HEAD`
```

Вывод подставляется до запуска модели: агент сразу видит актуальное состояние, без трёх tool calls. В организации это можно запретить (`disableSkillShellExecution`), если skills приходят из недоверенных источников.

### Плагин и marketplace

```text
team-claude-kit/
  .claude-plugin/
    marketplace.json          # каталог: name, owner, plugins[{name, source}]
  plugins/
    team-kit/
      .claude-plugin/plugin.json   # name (обязательно), version, description, author
      skills/
        verify/SKILL.md
        umbraco-schema-change/SKILL.md
        jira-to-spec/SKILL.md
      agents/
        umbraco-reviewer.md
      hooks/hooks.json
      .mcp.json               # без секретов!
      README.md
```

Установка: `/plugin marketplace add <git-url или owner/repo>` → `/plugin install team-kit@team-claude-kit`. В репозитории — `enabledPlugins` и `extraKnownMarketplaces` в `.claude/settings.json`, чтобы новый человек получил плагин при клонировании (так подключают и основной командный workflow-плагин). **Плагин не везёт CLAUDE.md** — CLAUDE.md в корне плагина не загружается; правила едут skill'ом или `SessionStart`-hook'ом (подробнее — урок 13).

## Практика

Skill `verify` — gate chain как одна команда (зрелый командный плагин может генерировать его сам; здесь — ручная версия для понимания):

````markdown
---
name: verify
description: Run the project gate chain (build with warnings as errors, tests, format check) and report a short pass/fail summary. Use before saying a task is done, before committing, or when the user asks "is it green", "run checks", "verify".
allowed-tools: Bash(dotnet *), Read
---

# Verify

Run exactly this, from the repo root:

!`dotnet --version`

1. `dotnet run tools/verify.cs` — prints one line per step and at most 20 error lines; full logs go to `artifacts/verify-*.log`.
2. `dotnet format --verify-no-changes --verbosity quiet`

Report in this format and nothing else:

```
verify: PASS | FAIL
build:  OK | FAILED (n errors)
test:   OK | FAILED (n failed) — names of failed tests
format: OK | CHANGES NEEDED
```

If anything failed, read the relevant `artifacts/verify-*.log` and name the first root cause in one sentence.
Never "fix" a failure by skipping, deleting or weakening a test.
````

Skill с процедурой и supporting file — `umbraco-schema-change`:

```markdown
---
name: umbraco-schema-change
description: Procedure for changing Umbraco document types, data types or compositions safely — via the Umbraco Developer MCP, then uSync export, ModelsBuilder and build. Use when the user asks to add/rename/remove a property, doc type, composition or data type.
disable-model-invocation: false
argument-hint: "[what to change, e.g. add seoDescription to blogPost]"
---

# Umbraco schema change: $ARGUMENTS

Follow ${CLAUDE_SKILL_DIR}/checklist.md step by step. Key rules:
1. Read-only first: inspect the current doc type with MCP `get-document-type-by-id` and list where it is used (`get-document-by-id-referenced-by`).
2. Propose the change as a table (alias, editor, group, mandatory) and STOP for approval.
3. Apply with the MCP profile `umbraco-modeling` (delete slice is excluded).
4. Confirm uSync wrote `.config` files under `uSync/v*/ContentTypes` — show `git status --short uSync/`.
5. STOP and ask me to regenerate ModelsBuilder and restart the site, then run /verify.
Never touch production. Never delete a property that has content without explicit confirmation.
```

Связать с командами библиотеки: команда планирования (`/plan`) в Umbraco-проекте ссылается на этот skill в фазе («Phase 2 uses /team-kit:umbraco-schema-change»), и шаги uSync/ModelsBuilder перестают теряться между планом и реальностью (урок 7).

## Грабли

> [!warning] Расплывчатый description
> «Helps with tests» — модель вызовет skill не тогда или никогда. Description — это интерфейс: глаголы, триггерные фразы, когда **не** использовать.

> [!warning] Skill с побочными эффектами, вызываемый моделью
> Skill, который пушит, публикует или пишет в Jira, должен быть `disable-model-invocation: true` — только явный вызов человеком.

> [!warning] Копии вместо плагина
> Промпты в Confluence и в личных папках расходятся с плагином. Один источник — marketplace; Confluence описывает, а не дублирует.

> [!warning] Секреты и клиентские данные в плагине
> `.mcp.json` с токеном, пример с именем клиента, путь `C:\Projects\<client>` в скрипте — уедет во все репозитории. Перед публикацией — safety scan (grep по именам клиентов, хостам, абсолютным путям, токенам).

> [!warning] Бесконечный skill
> SKILL.md на 1500 строк грузится целиком при каждом вызове. Ядро до ~500 строк, детали — в supporting files, которые читаются по необходимости.

## 💡 Архитектор-угол

Skills — это **API вашего процесса**. У API есть контракт (description + аргументы), версия (`version` в `plugin.json`), документация (README), тесты (eval: «на этих 10 запросах skill вызывается и даёт результат лучше baseline без плагина» — `experimental.evals` в манифесте ⚠️ экспериментально) и владелец. Архитектор задаёт правила для этого API: именование, когда skill vs subagent vs hook, обязательные точки STOP, политика вызова моделью. Так библиотека промптов перестаёт быть «папкой текстов» и становится платформой, которую можно развивать и мерить.

## Самопроверка

> [!question]- Чем skill отличается от записи в CLAUDE.md?
> CLAUDE.md всегда в контексте и содержит правила. Skill — процедура или справочник, в контексте всегда только его описание, тело грузится при вызове. Процедуры и длинные справочники — в skills, инварианты — в CLAUDE.md/hooks.

> [!question]- Когда ставить `disable-model-invocation: true`?
> Когда у skill'а побочные эффекты или он должен запускаться только осознанно: публикация, изменения во внешних системах, длинные дорогие процедуры.

> [!question]- Что даёт `` !`git diff --name-only` `` в теле skill'а?
> Вывод команды подставляется до отправки модели — агент сразу видит актуальное состояние без лишних tool calls и с меньшим шумом в контексте.

> [!question]- Почему CLAUDE.md нельзя «доставить» плагином и как быть?
> CLAUDE.md в корне плагина не загружается. Общие правила везут skill'ом (по требованию) или `SessionStart`-hook'ом с `additionalContext` (всегда, но невидимо в репозитории) — у каждого варианта своя цена.

> [!question]- Почему копии команд с `***` в начале работают «не так»?
> Frontmatter распознаётся только между `---`. С `***` описание и argument-hint не парсятся, команда теряет подсказки и метаданные.

## Задание

- [ ] Создать репозиторий `team-claude-kit` с `marketplace.json` и плагином `team-kit` (`plugin.json` с `version: 0.1.0`).
- [ ] Написать skill `verify` (на основе `tools/verify.cs` из урока 1) и подключить плагин в `agentlab-api` через `.claude/settings.json`.
- [ ] Написать skill `umbraco-schema-change` с `checklist.md` (или аналогичную процедуру для своего стека).
- [ ] Третий skill — `jira-to-spec`: по ключу тикета через Atlassian MCP собирает черновик раздела spec с `AC-nn` и open questions, **ничего не пишет в Jira** (`disable-model-invocation: true`).
- [ ] Если у тебя есть старые копии командных промптов (в вики, заметках) — исправить frontmatter (`***` → `---`) или пометить их историческими и указать на плагин как единственный источник.
