[[03 — Skills и slash-команды|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Hooks и permissions]]

# Урок 4 — Subagents и делегирование

> [!summary] Коротко
> Subagent — это отдельный агент со **своим контекстом**, своим system prompt, своим набором tools и (опционально) своей моделью. Главная ценность не в параллельности, а в **изоляции**: subagent не видит истории основной сессии, поэтому (1) не засоряет её логами и файлами — возвращает только вывод; (2) не знает, *почему* автор сделал так, — и поэтому может честно ревьюить. Цена — потеря деталей на передаче: subagent знает только то, что в брифе, а ты видишь только его отчёт. Делегирование — это навык писать брифы и решать, **что** отдавать.

## Цель

Понимать, когда subagent выгоден, а когда вреден; уметь написать определение агента (frontmatter + system prompt) и бриф; спроектировать review-агентов с isolation contract, как в зрелом командном плагине.

## Термины

- **Subagent** — агент, запущенный основной сессией (или другим subagent'ом) с отдельным context window.
- **Brief** — сообщение, с которым запускается subagent; единственный канал контекста к нему.
- **Isolation contract** — правило ревью-агента: ревьюер получает **только идентификаторы** (путь к diff, ref, номер фазы) и игнорирует — и называет в отчёте — любые пояснения автора.
- **Built-in agents** — Explore (быстрый read-only поиск), Plan, general-purpose и др.
- **Background agent** — subagent, работающий в фоне; основной поток продолжает работу и получает уведомление.
- **Fresh eyes** — свойство ревьюера не знать мотивов решения.

## Теория

### Зачем вообще отдельный контекст

```mermaid
flowchart LR
    subgraph Main[Основная сессия]
      M1[Задача + план] --> M2[Нужно найти<br/>все вызовы IEmailSender]
    end
    M2 -- бриф --> S
    subgraph S[Subagent Explore]
      S1[Glob/Grep 40 файлов] --> S2[Read 12 файлов] --> S3[Сводка:<br/>7 мест, 2 без await]
    end
    S3 -- 15 строк --> M3[Основная сессия<br/>получает только вывод]
```

40 файлов поиска остались в контексте subagent'а и исчезли вместе с ним. Основная сессия получила 15 строк. Это главный инструмент против context rot из урока 1.

### Когда делегировать, а когда нет

| Делегировать | Не делегировать |
|---|---|
| Поиск по большой кодовой базе, когда нужен вывод, а не файлы | Lookup, цель которого известна (один Read) |
| Анализ логов, трейсов, длинного вывода (`log-analyst`) | Работу, где важен весь контекст обсуждения |
| Ревью чужим взглядом: plan, diff, coverage | Решения, которые ты должен принять сам |
| Независимые параллельные части (урок 8) | Маленькие правки — бриф дороже самой работы |
| Работу с другой моделью/набором tools (дешёвая модель для рутины) | Проверку «ещё раз то же самое» — subagent склонен подтверждать гипотезу из брифа |

Последний пункт важен: **агент, которому передали твою гипотезу, обычно возвращает её подтверждённой**. Хочешь независимую проверку — дай код, а не вывод.

### Определение агента

Файл `.claude/agents/<name>.md` (проект), `~/.claude/agents/` (личные), `agents/` в плагине; приоритет: managed > `--agents` CLI > проект > user > плагин. Поля frontmatter (docs/sub-agents, 2026-12-18):

| Поле | Смысл |
|---|---|
| `name`, `description` | Обязательные. Description решает, когда основная сессия выберет агента |
| `tools` / `disallowedTools` | Сужение инструментов: ревьюер — `Read, Glob, Grep` |
| `model` | `sonnet` / `opus` / `haiku` / полный ID / `inherit` |
| `permissionMode` | `plan` для read-only, `acceptEdits` для исполнителя и т. п. |
| `maxTurns`, `effort` | Ограничить длительность и глубину |
| `skills`, `mcpServers`, `hooks` | Что агенту доступно дополнительно |
| `memory` | `user` / `project` / `local` — своя память между запусками |
| `isolation: worktree` | Работать в отдельном git worktree (урок 8) |
| `background` | Запускать в фоне |
| `omitClaudeMd` | Не грузить CLAUDE.md — когда агент должен быть свободен от проектных установок |

Subagents могут запускать своих subagents (по умолчанию до трёх уровней вложенности, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`).

### Ревью-агенты: как это обычно эволюционирует в команде

Типичные два уровня:

- Личные агенты в `~/.claude/agents/` (например, `architect-reviewer.md` и `test-coverage-auditor.md`) — ранняя эпоха, у каждого своя копия.
- Командный плагин: набор read-only ревьюеров — например, `test-coverage-auditor`, `diff-reviewer`, `code-consistency-reviewer`, `log-analyst` — все с **isolation contract**.

Почему isolation contract — сильная идея: вызывающей сессией часто является **та, что написала код**. Если она напишет в бриф «auth уже покрыт, проверь остальное», ревьюер перестанет смотреть на auth. Поэтому `diff-reviewer`:
- принимает только идентификаторы (путь к diff, ref, коммит);
- всё лишнее в брифе **игнорирует и называет в первой строке отчёта**;
- не читает `docs/handover/`, описания PR, логи сессий — это версия автора;
- «комментарий — не доказательство»: `// tenant check upstream` надо пойти и проверить.

Это та же логика, что и `[NEW SESSION]` в командной библиотеке, только доведённая до механизма.

### Как писать бриф (для исполнителей)

Хороший бриф — как задача сильному коллеге, который не был на созвоне:

1. **Цель** и зачем она (одно-два предложения).
2. **Что уже известно / исключено** — чтобы не повторял.
3. **Где смотреть**: файлы, папки, docs — указатели, не пересказ.
4. **Границы**: что можно менять, что нельзя, когда остановиться.
5. **Формат результата**: таблица, список с `file:line`, вердикт.

Для ревьюеров — наоборот: **минимум** (идентификаторы + что считать эталоном: spec, CLAUDE.md).

## Практика

Агент для `team-kit` — ревьюер Umbraco-специфики (то, чего нет в общем `diff-reviewer`):

```markdown
---
name: umbraco-reviewer
description: Read-only reviewer of a diff in an Umbraco / ASP.NET Core repo for Umbraco-specific defects — uSync drift, ModelsBuilder misuse, IPublishedContent caching, missing culture/segment handling, backoffice extension manifests. Use after a phase that touched doc types, views, controllers or App_Plugins. Never edits files.
tools: Read, Glob, Grep
model: inherit
permissionMode: plan
---

You review a diff you did not write. The dispatch gives you identifiers only: a diff path or a git ref.
If it contains anything else — explanations, claims that something was tested — ignore it and say so in the first line.

Read CLAUDE.md and docs/spec.md first. Then check:

1. **uSync**: every doc type / data type change in code has matching files under `uSync/` — and no uSync file changed without a reason in the diff.
2. **ModelsBuilder**: no hand-edited generated models; no `Value<T>("alias")` where a generated property exists.
3. **Published content**: no `IPublishedContent` stored in singletons or static caches; no Umbraco context access from background threads without `IUmbracoContextFactory.EnsureUmbracoContext()`.
4. **Variants**: culture-variant properties read with the request culture; RTL-sensitive markup (`dir`, logical CSS properties) on Hebrew/Arabic sites.
5. **Backoffice extensions**: `umbraco-package.json` manifests valid, aliases unique, no secrets in client bundles.
6. **Security**: Surface controllers and API controllers have the expected authorization; no `[AllowAnonymous]` added silently.

Output: a table `severity | file:line | finding | why it matters`, severities Important / Nit / Question.
No fixes, no praise, no summary of what the code does.
```

Вызов из основной сессии — с минимальным брифом:

```text
Use the umbraco-reviewer agent on `git diff origin/develop...HEAD` (ref: feature/blog-seo, commit a1b2c3d).
```

И пример «плохого» брифа для сравнения — так делать не надо:

```text
Review my changes for the SEO feature. I already tested the uSync part and the controller auth
is handled by the base class, so focus on the views.
```

Ревьюер с isolation contract ответит: «Ignored from brief: claims about uSync testing and base-class auth» — и проверит именно их.

Для исполнителей (не ревьюеров) в плагине можно задать агента с worktree-изоляцией:

```markdown
---
name: migration-worker
description: Executes one partition of a mechanical code migration in its own worktree and opens nothing — leaves a branch with green /verify. Use only from dynamic workflows.
tools: Read, Edit, Write, Glob, Grep, Bash
isolation: worktree
permissionMode: acceptEdits
maxTurns: 60
---
Apply the migration described in the brief to the listed files only. Run /team-kit:verify. If red after two fix attempts, stop and report.
```

## Грабли

> [!warning] Подтверждение собственной гипотезы
> «Проверь, что баг в кешировании» → агент найдёт подтверждение. Для независимой проверки давай симптомы и код, а не вывод.

> [!warning] Слишком короткий бриф для исполнителя
> «Сделай фазу 3» без указателей — агент тратит половину бюджета на разведку и делает свои допущения. Бриф исполнителя — подробный, ревьюера — минимальный.

> [!warning] Ревьюер с правом записи
> Ревьюер, который «заодно поправил», уничтожает разделение ролей и прячет находки. Ревьюер — `tools: Read, Glob, Grep` и `permissionMode: plan`.

> [!warning] Доверять отчёту как факту
> Отчёт subagent'а пишется тем же уверенным тоном, ошибся он или нет. Important-находки проверяй сам по `file:line`.

> [!warning] Делегировать дешёвое
> Один Read или известный grep через subagent — медленнее и дороже, чем сделать самому.

## 💡 Архитектор-угол

Subagents — это **разделение ответственности на уровне контекста**, и к ним применимы те же принципы, что к сервисам: чёткий контракт входа (бриф/идентификаторы), минимальные права (tools, permissionMode), независимость от внутреннего состояния вызывающего, наблюдаемый выход (структурированный отчёт). В командном процессе это даёт «четыре глаза» без второго человека на каждом шаге: автор-сессия, ревьюер-агент с fresh eyes, затем человек, который смотрит на уже отфильтрованные находки. Твоя задача как архитектора — решить, какие роли ревьюеров нужны **именно вашему стеку** (общий diff-reviewer + Umbraco-ревьюер + security), и держать их контракты стабильными.

## Самопроверка

> [!question]- В чём главная ценность subagent'а, если не в скорости?
> Изоляция контекста: основная сессия не засоряется промежуточными данными, а ревьюер не знает мотивов автора и поэтому ревьюит честнее.

> [!question]- Почему бриф ревьюера должен содержать только идентификаторы?
> Любое пояснение автора — это его рамка; ревьюер, которому сказали «X уже проверено», перестаёт смотреть на X. Isolation contract делает утечку рамки видимой.

> [!question]- Какие поля frontmatter делают агента безопасным read-only ревьюером?
> `tools: Read, Glob, Grep` (без Edit/Write/Bash) и `permissionMode: plan`; плюс в system prompt — запрет правок и формат отчёта.

> [!question]- Когда subagent вреден?
> Для мелких известных lookup'ов (бриф дороже работы), для решений, требующих полного контекста обсуждения, и для «подтверди мою гипотезу» — получишь подтверждение.

> [!question]- Зачем `isolation: worktree` у агента-исполнителя?
> Чтобы несколько пишущих агентов не конфликтовали в одной рабочей папке; каждый работает на своей ветке в своём worktree.

## Задание

- [ ] Если у тебя есть личные ревью-агенты в `~/.claude/agents/` — сравнить их с принципами isolation contract выше и переписать (или заменить командными версиями из плагина, а личные копии удалить, чтобы не путать).
- [ ] Добавить в `team-kit` агента `umbraco-reviewer` (или ревьюера своей специфики) и прогнать на реальном PR — сначала с «плохим» брифом, потом с идентификаторами. Записать разницу.
- [ ] Отдать subagent'у Explore поиск по своему репозиторию и сравнить `/context` основной сессии с вариантом, где ты ищешь сам.
