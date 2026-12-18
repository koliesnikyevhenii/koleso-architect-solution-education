[[00 — Оглавление|Оглавление]] · Предыдущий: [[05 — herdr — автоматизация и оркестрация]] · Следующий: [[07 — Orca — workflow от задачи до PR]]

# Урок 6 — Orca — установка и модель

> [!summary] Коротко
> **Orca** (stablyai/orca, сайт orca.dev, бывш. onorca.dev) — open-source (MIT) десктопная **agent IDE**: «запускай Claude Code, Codex, Gemini CLI и других агентов бок о бок в изолированных git worktrees». Каждая задача получает **свой worktree, свой терминал агента и свою вкладку браузера**. Внутри — diff viewer, аннотации для агента, commit/push/PR и CI checks. Сама Orca бесплатна; модели оплачиваются твоими подписками агентов.

## Цель

Установить Orca на Windows, подключить репозиторий и понять модель Repo → Worktree → Agent tab.

## Термины

- **Repo / Project** — зарегистрированный локальный git-checkout. У него есть **base ref** (обычно `origin/main`).
- **Worktree** (в UI часто «workspace») — своя ветка, файлы, терминалы агентов, вкладки редактора/браузера, раскладка панелей.
- **Start-from ref** (`Branch from`) — от чего создать worktree: base ref, другая ветка, SHA, remote-ветка.
- **Agent tab** — первая вкладка worktree, где запущен агент. Режим **Chat** (нативный UI) или **CLI** (сырой терминал).
- **Linked work** — привязанная к worktree задача: GitHub PR, GitLab MR, Linear или **Jira** issue.
- **Child worktree** — вложенный worktree под родительским (подзадачи).

## Теория

```mermaid
flowchart TB
    ORCA[Orca] --> R1[Repo: umbraco-site<br/>base ref: origin/main]
    ORCA --> R2[Repo: pet-shop]
    R1 --> W1[Worktree fix-login-race<br/>branch + files + Claude Code]
    R1 --> W2[Worktree fix-login-race-2<br/>Codex]
    R1 --> W3[Worktree PROJ-123-header<br/>linked Jira issue]
    W1 --> T[Терминалы / splits]
    W1 --> D[Diff vs start-from ref]
    W1 --> B[Browser tab]
    W1 --> S[Ship: commit · push · PR · checks]
```

| Понятие Orca | Аналог в herdr | Аналог в git |
|---|---|---|
| Repo | Workspace | основной checkout |
| Worktree | Tab (+ ручной worktree) | `git worktree add` |
| Agent tab | Pane с агентом | — |
| Статус working / waiting / done | working / blocked / done | — |

### Ключевые возможности

- **Статусы** в сайдбаре: working / waiting / done; непрочитанные worktree — жирным.
- **Jump palette**: `Ctrl+Shift+J` (Windows/Linux), `Cmd+J` (macOS) — прыжок к любому worktree.
- **27+ агентов**: Claude Code, Codex, Cursor CLI, Gemini, GitHub Copilot, OpenCode, Amp, Goose, Cline, Rovo Dev, Qwen Code… и «любой CLI-агент».
- **AI Provider Accounts**: несколько аккаунтов Claude/Codex, учёт usage, авто-переключение при лимите.
- **Agent permissions**: Manual / Auto / Yolo; Folder trust включён по умолчанию.
- **Mobile**: iOS «Orca IDE», Android (`dev.orca.app`) — уведомления, ответ агенту, открыть PR. Pairing по QR: Settings → Remote Orca Servers → Mobile.
- **Прочее**: Orca CLI, Automations (промпты по расписанию), Bots (Slack/Linear/GitHub/Sentry-триггеры), SSH worktrees, WSL hosts, браузер с Design Mode, плагины. Много из этого — experimental.

## Практика — установка на Windows 11

1. orca.dev/download → **Windows 10/11 x64 installer** (`orca-windows-setup.exe`; ARM64 — отдельный файл).
2. Первый запуск: разрешить доступ к home-папке; Orca предложит **импортировать `~/.claude`, `~/.codex`** и настройки терминала.
3. **Settings → Terminal → default shell**: PowerShell (рекомендация docs) или CMD.
4. **Settings → Agents**: проверить найденных агентов, выбрать default agent, режим permissions (начни с **Manual**).
5. **Settings → Integrations → GitHub**: Orca использует **`gh` CLI login** (своего OAuth нет). Нужны scopes `repo`, `read:org`, `project`:
   ```powershell
   gh auth status
   gh auth refresh -s repo,read:org,project
   ```
   Jira: Cloud — email + API token. Bitbucket Cloud тоже есть.
6. **Settings → General → Orca Updates**: Off / Check / Install; есть Update Delay (1–30 дней) — разумно поставить 3 дня, чтобы не ловить свежие баги.
7. **Add Repo** в сайдбаре → указать `C:\Projects\pet-shop`.

> [!tip] Settings поиском
> `Ctrl+,` открывает Settings с поиском — быстрее, чем искать по разделам. Все хоткеи переназначаются в Settings → Shortcuts.

macOS: `brew install --cask stablyai/orca/orca` (полное имя! `orca` без префикса — чужой cask). Linux: AppImage (сам обновляется) или `.deb`/`.rpm` (обновление руками); CLI там называется `orca-ide`.

## Грабли

> [!warning] `gh` не залогинен или без scopes
> Без `gh auth login` не будет PR, checks, issues. Ошибки GitHub разбираются на orca.dev/docs/github-errors.

> [!warning] Yolo по умолчанию — плохая идея
> Режим Yolo + 3 параллельных агента = 3 агента, которые без спроса выполняют любые команды. Для клиентских репо — Manual или Auto с понятными allow-правилами.

> [!warning] Телеметрия
> Orca шлёт анонимную usage-телеметрию; отключение описано на orca.dev/docs/telemetry. Проверь политику компании перед использованием на клиентском коде.

> [!warning] Cleanup
> Правила автоматической очистки worktree по умолчанию выключены, но если включишь — удаление может произойти за секунды. Ветки с незамерженными коммитами при bulk delete сохраняются («Review N Branches»).

## Самопроверка

> [!question]- Что получает каждая задача в Orca?
> Свой git worktree с веткой, свой терминал агента, вкладки редактора/браузера и diff против start-from ref.

> [!question]- Как Orca авторизуется в GitHub?
> Через `gh` CLI на этой машине; нужны scopes `repo`, `read:org`, `project`.

> [!question]- Chat vs CLI режим агента?
> Chat — нативный UI Orca поверх агента, CLI — сырой терминал агента. Default в Settings → Chat → «Open agents as», есть переопределение на агента и переключатель в вкладке.

> [!question]- Чем Orca-worktree отличается от обычного `git worktree`?
> Ничем по сути — это настоящий git worktree; Orca добавляет вокруг него терминалы, статусы, diff, setup-скрипты и PR-флоу.

## Задание

Установи Orca, подключи pet-проект, создай один worktree с Claude Code и одну простую задачу. Найди в Settings → Shortcuts три хоткея, которые будешь использовать чаще всего, и запиши их сюда.

## Мои хоткеи
