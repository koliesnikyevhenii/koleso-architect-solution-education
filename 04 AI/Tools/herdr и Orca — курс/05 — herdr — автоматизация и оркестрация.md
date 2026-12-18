[[00 — Оглавление|Оглавление]] · Предыдущий: [[04 — herdr — ежедневная работа]] · Следующий: [[06 — Orca — установка и модель]]

# Урок 5 — herdr — автоматизация и оркестрация

> [!summary] Коротко
> Сильнейшая сторона herdr — всё, что делается мышью, доступно через **CLI**, а CLI — это фронт к **socket API**. Значит **агент может управлять herdr**: создать pane, запустить второго агента, дать ему промпт, **дождаться `blocked`/`done`** и прочитать вывод. Плюс: **интеграции** (хуки + восстановление сессии агента после рестарта), **OSC 7501** (любой скрипт сообщает свой статус) и **удалённые машины** в одном сайдбаре.

## Цель

Настроить интеграцию с Claude Code, освоить ключевые CLI-команды и собрать сценарий «implementer + reviewer», где один агент дирижирует другим.

## Термины

- **Integration** — официальный хук для агента: точнее статусы + сохранение native session ID для resume.
- **Socket API** — локальный socket сессии; CLI — его клиент.
- **Agent skill** — инструкция для агента, как пользоваться herdr (`herdr --skill` печатает её).
- **OSC 7501** — escape-последовательность «моё состояние такое-то».
- **Machine** — удалённый herdr server, подключённый по SSH.

## Теория

### Интеграции

```powershell
herdr integration install claude     # также: codex, opencode
herdr integration status
herdr integration uninstall claude
herdr agent explain <name>           # почему агент в таком состоянии
```

Интеграция записывает хук в настройки агента (для Codex, например, `~/.codex/hooks.json` + скрипт). Для Claude Code смотри, что именно добавилось в `~/.claude/settings.json`, — это может пересекаться с твоими собственными хуками (см. урок 5 курса [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]]).

> [!tip] Зачем, если и так распознаёт
> 1) Точнее статусы (не по экрану, а по событиям). 2) После `herdr server stop`/перезагрузки агент может **продолжить разговор** по сохранённому session ID (как `claude --resume`). Произвольные команды (dev-сервер) herdr не возобновляет — только раскладку.

### Ключевые CLI-команды

> [!warning] Имена команд
> Часть списка ниже взята из пересказа документации, не дословно. Перед использованием: `herdr --help`, `herdr pane --help`, `herdr agent --help`, и docs на herdr.dev/docs/socket-api/.

| Задача | Команда |
|---|---|
| Workspaces | `herdr workspace list` · `herdr workspace create --cwd C:\Projects\shop --label shop` |
| Tabs | `herdr tab list --workspace w1` · `herdr tab create --workspace w1 --label tests` |
| Worktree | `herdr worktree create --cwd C:\Projects\shop --branch fix-header` · `herdr worktree remove --workspace <id>` |
| Panes | `herdr pane list` · `herdr pane split --current --direction right` · `herdr pane run w1:p2 "dotnet test"` · `herdr pane read` · `herdr pane wait-output` |
| Agents | `herdr agent list` · `herdr agent start reviewer --kind codex --pane w1:p2` · `herdr agent prompt reviewer "..." --wait` · `herdr agent read reviewer` · `herdr agent wait reviewer --until blocked` |
| Manifests | `herdr server agent-manifests` · `herdr server update-agent-manifests` |

В каждой pane есть переменная `HERDR_ENV=1` — агент (или скрипт) может понять, что работает внутри herdr.

### Агент дирижирует агентами

```mermaid
sequenceDiagram
    participant Me as Я
    participant A as Claude (implementer)
    participant H as herdr CLI/socket
    participant R as Codex (reviewer)
    Me->>A: Реализуй фичу, потом попроси ревью у reviewer
    A->>A: пишет код, коммитит
    A->>H: pane split + agent start reviewer --kind codex
    A->>H: agent prompt reviewer "review git diff main...HEAD" --wait
    H->>R: промпт
    R-->>H: done
    A->>H: agent read reviewer
    A->>A: исправляет замечания
    A-->>Me: done — ревью пройдено
```

Чтобы агент знал команды, дай ему skill: `herdr --skill` выведет текст — сохрани как Claude Skill или вставь в `CLAUDE.md` проекта (см. урок 3 курса [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]]).

### OSC 7501 — статус из любого скрипта

```bash
printf '\e]7501;state=blocked:app=my-agent\e\\'
```

PowerShell-эквивалент (для своего .NET-инструмента или долгого скрипта):

```powershell
$e = [char]27
Write-Host -NoNewline "$e]7501;state=working:app=migrator$e\"
# ... долгая работа ...
Write-Host -NoNewline "$e]7501;state=blocked:app=migrator$e\"   # нужен человек
```

В C#: `Console.Write("\u001b]7501;state=done:app=migrator\u001b\\");` — так твой консольный ETL/миграционный инструмент появится в сайдбаре как «агент».

### Удалённые машины

```powershell
herdr --remote workbox                      # тонкий клиент к серверу на машине workbox (ssh-алиас)
herdr machine add workbox --label "Build box"
herdr machine list
herdr machine disable <id>                  # только отключает клиент, процессы там живут
```

Аутентификация — обычный OpenSSH (ключи через `ssh-agent`); herdr ключей не хранит. Ограничение: агент-координатор на одной машине пока **не может** промптить агентов на другой.

### Плагины (preview на Windows)

Манифест `herdr-plugin.toml`, код на Bash/JS/Lua/Rust, хуки вроде `worktree.created`. Пример — `herdr plugin install ogulcancelik/herdr-plugin-examples/worktree-bootstrap` ⚠️. Плагины работают с твоими правами — читай код перед установкой.

## Практика

1. `herdr integration install claude`, проверь `herdr integration status`, посмотри diff в `~/.claude/settings.json`.
2. Сохрани вывод `herdr --skill` как skill проекта.
3. Попроси Claude: *«Создай worktree `add-tests` через herdr, запусти там второго агента Claude с задачей написать тесты для `CartService`, дождись, пока он закончит, и покажи итог `dotnet test`»*. Наблюдай, какие команды он вызывает.
4. Напиши PowerShell-скрипт с OSC 7501, который 30 секунд `working`, потом `blocked`. Убедись, что пришёл toast.

## Грабли

> [!warning] Агенты без границ
> Агент, который может запускать агентов, может запустить их десять и сжечь лимит. Явно пиши в промпте лимит («максимум 1 вспомогательный агент») и проверяй `herdr agent list`.

> [!warning] Общие файлы
> Координатор + воркер в **одной папке** = конфликт правок. Для воркера — отдельный worktree. herdr не даёт ни task graph, ни блокировок файлов, ни approval policy — это ответственность промпта и git.

> [!warning] Интеграция трогает конфиг агента
> Если у тебя свои hooks в Claude Code, проверь, что интеграция их не перезаписала, и что `uninstall` их не удалит.

## Самопроверка

> [!question]- Что дают интеграции сверх распознавания по экрану?
> Точные статусы по событиям и сохранение native session ID, чтобы агент продолжил разговор после рестарта сервера.

> [!question]- Какой командой агент ждёт, пока другой агент упрётся в вопрос?
> `herdr agent wait <name> --until blocked`.

> [!question]- Как сделать, чтобы собственный .NET-консольный инструмент отображал статус в herdr?
> Писать в stdout OSC 7501: `\e]7501;state=<state>:app=<name>\e\\`.

> [!question]- Что herdr **не** делает в оркестрации?
> Нет графа задач, политик approve, блокировок файлов, истории событий; агенты делят состояние только через файлы, git и команды.

## Задание

Собери сценарий «implementer + reviewer» на pet-проекте и запиши итоговый промпт координатора в конец заметки — он пригодится в практикуме.

## Мой промпт координатора
