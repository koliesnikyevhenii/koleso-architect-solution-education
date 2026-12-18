[[00 — Оглавление|Оглавление]] · Предыдущий: [[02 — Git worktrees — фундамент]] · Следующий: [[04 — herdr — ежедневная работа]]

# Урок 3 — herdr — установка и модель

> [!summary] Коротко
> **herdr** — терминальный workspace manager / multiplexer для coding-агентов: один Rust-бинарник, без Electron, Apache 2.0 (репозиторий `herdrdev/herdr`, сайт herdr.dev). Работает **внутри твоего терминала** (Windows Terminal, WezTerm, Ghostty…), держит панели в **фоновом server-процессе** и для каждой панели с агентом показывает состояние. На Windows 11 работает **нативно** (ConPTY, панели по умолчанию — PowerShell), с несколькими ограничениями.

## Цель

Поставить herdr на Windows, понять иерархию Session → Workspace → Tab → Pane → Agent и разницу server/client.

## Термины

- **Server** — фоновый процесс, владеет PTY и процессами. Живёт, когда UI закрыт.
- **Client** — UI в терминале: рисует, передаёт ввод. Закрыл клиент — работа продолжается.
- **Session** — namespace сервера. `herdr` без аргументов подключается к сессии по умолчанию; именованные — `herdr session attach work`. У каждой сессии свои workspaces, процессы и socket.
- **Workspace** (в сайдбаре — Space) — верхний контейнер, обычно **один на репозиторий**. Агрегирует состояния агентов. ID вида `w1`.
- **Tab** — раскладка внутри workspace (agents, dev, tests, logs). ID `w1:t1`.
- **Pane** — реальный терминал (PTY): shell, агент, dev-сервер. ID `w1:p2`.
- **Agent** — распознанный процесс агента в pane. Только у агентов есть состояния.

## Теория

```mermaid
flowchart TB
    T[Windows Terminal] --> C[herdr client<br/>UI + ввод]
    C <-->|socket| S[herdr server<br/>фон, владеет PTY]
    S --> SES[Session: default / work]
    SES --> W1[Workspace w1: pet-shop]
    SES --> W2[Workspace w2: umbraco-site]
    W1 --> T1[Tab agents]
    W1 --> T2[Tab dev]
    T1 --> P1["Pane w1:p1 — claude ● working"]
    T1 --> P2["Pane w1:p2 — codex ● blocked"]
    T2 --> P3["Pane w1:p3 — dotnet watch"]
```

> [!tip] Аналогия
> Server/client — как **Windows Service + админская консоль**: сервис работает всегда, консоль можно закрыть и открыть снова. Для знающих tmux: это tmux server + tmux client, только сайдбар показывает, что агенты делают.

### Два продукта под одним именем

| | **herdr (terminal app)** — этот курс | **Herdr desktop app** |
|---|---|---|
| Что | TUI в твоём терминале | Нативное окно, построено на `herdr-core` (CLI `hc`) |
| Состояние агентов | Распознаёт по экрану + интеграции + OSC 7501 | Только OSC 7501 |
| Mobile | Нет | iOS/Android клиенты (через SSH/Tailscale) |
| Телеметрия | Нет | По умолчанию вкл. (выключается в Settings → Privacy) |

Терминалы и агенты этих двух продуктов **не видят друг друга**. В курсе — terminal app; desktop app — тема для отдельной заметки.

## Практика — установка на Windows 11

```powershell
# Нативно (PowerShell)
powershell -ExecutionPolicy Bypass -c "irm https://herdr.dev/install.ps1 | iex"

# Проверка
herdr --version
herdr status
```

- Если endpoint protection блокирует PowerShell-установку — на herdr.dev есть вариант `install.cmd` для Command Prompt.
- Бинарник **не подписан** → SmartScreen может ругаться.
- Бинарники вручную: github.com/herdrdev/herdr/releases.
- macOS/Linux/WSL: `curl -fsSL https://herdr.dev/install.sh | sh` или `brew install herdr` / `mise use -g herdr`.

> [!question]- Нативно или в WSL?
> **Нативно**, если проекты и агенты живут в Windows (наш случай: .NET, Umbraco, Visual Studio/Rider). **WSL** — если репо лежат внутри WSL и агенты запускаются там; тогда ставь Linux-версию в WSL через curl. Смешивать не стоит: herdr в Windows не увидит агентов в WSL-процессах как отдельный server.

### Первый запуск

```powershell
cd C:\Projects\pet-shop
herdr
```

- Первый запуск спрашивает, как показывать уведомления (`onboarding = false` в конфиге отключает этот вопрос).
- Появится workspace для текущей папки и pane с PowerShell.
- Запусти `claude` в pane — в сайдбаре появится агент со статусом.

### Конфиг

| ОС | Путь |
|---|---|
| Windows | `%APPDATA%\herdr\config.toml` |
| macOS/Linux | `~/.config/herdr/config.toml` |

Минимальный стартовый конфиг:

```toml
onboarding = false      # не спрашивать про уведомления при старте
allow_nested = false    # запретить herdr внутри herdr-панели

[keys]
prefix = "ctrl+b"       # по умолчанию; можно "ctrl+space", если ctrl+b занят

[worktrees]
directory = "~/.herdr/worktrees"   # ⚠️ из вторичного источника — сверь с herdr config check
```

```powershell
herdr config check            # валидация конфига
herdr server reload-config    # применить без рестарта
```

### Обновление и удаление

```powershell
herdr update      # для установки через install-скрипт
herdr status      # версия клиента/сервера
```

Отдельной команды uninstall нет: `herdr server stop` → удалить бинарник → (опционально) удалить папку конфига и `~/.herdr/worktrees`.

## Ограничения нативного Windows (на 2026-12)

- Нет **direct terminal attach** и **live handoff** (`herdr update --handoff`).
- Нет clipboard image bridge в локальных панелях (вставка картинки агенту).
- Плагины — preview.
- Windows-сборки перешли из preview в stable в августе 2026 ⚠️ (один источник); старые preview-установки переключаются `herdr channel set stable`.

## Грабли

> [!warning] Ctrl+b занят
> В PowerShell/PSReadLine `Ctrl+b` = «курсор влево», а в некоторых терминалах — свои хоткеи. herdr перехватывает prefix раньше; если мешает — смени `prefix`.

> [!warning] herdr внутри tmux / tmux внутри herdr
> Вложенный мультиплексор между herdr и агентом **прячет агента** от распознавания — статусы пропадут.

> [!warning] Закрыл окно ≠ остановил
> Закрытие терминала только отключает клиента. Агенты продолжают тратить токены. Остановить всё: `herdr server stop`.

## Самопроверка

> [!question]- Что произойдёт с агентом, если закрыть окно Windows Terminal?
> Ничего: процесс живёт в herdr server, клиент просто отключился. `herdr` снова подключит к сессии.

> [!question]- Что произойдёт после перезагрузки ПК?
> Процессы умрут. Раскладка (workspaces/tabs/panes/папки) восстановится с чистыми shell; агенты с интеграцией смогут продолжить разговор по сохранённому session ID (урок 5).

> [!question]- Чем Workspace отличается от Tab?
> Workspace — проект/репозиторий, агрегирует состояния. Tab — раскладка внутри проекта (agents, dev, logs).

> [!question]- Где конфиг на Windows?
> `%APPDATA%\herdr\config.toml`.

## Задание

Установи herdr, создай конфиг с `onboarding = false`, прогони `herdr config check`, запусти `claude` в pane, закрой окно терминала, открой новое, выполни `herdr` и убедись, что агент жив.
