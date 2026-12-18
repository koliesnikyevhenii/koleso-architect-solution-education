[[04 — Subagents и делегирование|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — MCP в рабочем процессе]]

# Урок 5 — Hooks и permissions

> [!summary] Коротко
> Всё, что написано текстом (CLAUDE.md, skill, промпт), — **просьба**. Гарантию дают три механизма: **permissions** (что агенту разрешено, запрещено и о чём спросить), **sandbox** (что физически доступно его командам — файлы и сеть) и **hooks** (что *обязательно происходит* на событиях жизненного цикла). Плюс **permission mode** — сколько агент делает без тебя; во многих командах по умолчанию для реализации — **auto mode**, где решения принимает классификатор. Архитектор проектирует эти слои как defense in depth и проверяет, что каждое правило **реально срабатывает**: опечатка в ключе не даёт ошибку — правило просто молча не действует.

## Цель

Уметь составить permission policy (allow / ask / deny, режимы, auto mode, sandbox), написать hook на PowerShell/C# с правильной семантикой exit code и JSON-вывода, и разложить требования «всегда / никогда» по правильным механизмам.

## Термины

- **Permission rule** — `Tool(specifier)`: `Bash(dotnet test *)`, `Edit(**/.env)`, `mcp__umbraco__delete-document`. Списки `allow`, `ask`, `deny`.
- **Permission mode** — `default` (спрашивать), `acceptEdits`, `plan` (только чтение/план), `auto` (классификатор), `dontAsk`, `bypassPermissions`.
- **Auto mode classifier** — модель-классификатор, которая вместо промпта решает, допустимо ли действие; настраивается блоком `autoMode` (`environment`, `allow`, `soft_deny`, `hard_deny`).
- **Sandbox** — изоляция Bash-команд на уровне ОС: разрешённые пути записи/чтения и сетевые домены.
- **Hook** — обработчик события (`PreToolUse`, `PostToolUse`, `Stop`, `SessionStart`, `UserPromptSubmit`…): command, http, mcp_tool, prompt, agent.
- **Exit code 2** — единственный код, который **блокирует**; другие ненулевые — неблокирующая ошибка (если не задан `onFailure: "block"`).

## Теория

### Слои защиты

```mermaid
flowchart LR
    A[Агент хочет<br/>выполнить действие] --> H1[PreToolUse hooks<br/>deny / ask / allow / defer]
    H1 --> P[Permission rules<br/>deny → ask → allow]
    P --> M{Permission mode}
    M -- default --> U[Спросить человека]
    M -- auto --> C[Классификатор<br/>hard_deny / soft_deny / allow]
    M -- plan --> RO[Только чтение]
    C & U --> SB[Sandbox<br/>файлы + сеть]
    SB --> T[Выполнение tool]
    T --> H2[PostToolUse hooks<br/>lint, контекст агенту]
    H2 --> ST[Stop / TaskCompleted hooks<br/>gate перед «готово»]
```

Каждый слой ловит то, что пропустил предыдущий: deny-паттерн обходится эквивалентной командой (`git push origin +main` вместо `--force`) — классификатор и hook это видят; классификатор может ошибиться — sandbox не даст дотянуться до сети или до `~/.aws`; а **отсутствие прод-кредов в окружении агента** — последняя и самая надёжная линия.

### Settings: где что лежит

Приоритет (docs/settings, 2026-12-18): **managed > `--settings` CLI > `.claude/settings.local.json` > `.claude/settings.json` > `~/.claude/settings.json`**. Массивы правил **сливаются** по уровням; deny на любом уровне побеждает.

> [!important] Где живёт `autoMode`
> Классификатор читает `autoMode` только из **user** settings, **managed** settings и `--settings`/SDK — **не из `.claude/settings.json` проекта** (docs/auto-mode-config). Типичный личный `~/.claude/settings.json` так и устроен: `autoMode.soft_deny` с правилом вроде «`dotnet publish` на Prod — только по явной просьбе» и подробный `environment`. Для команды — managed (урок 12). Инструменты проверки: `claude auto-mode defaults | config | critique`, `/auto-mode-setup`.

### Синтаксис правил — короткая шпаргалка

| Правило | Значение |
|---|---|
| `Bash(dotnet test)` | Ровно эта команда |
| `Bash(dotnet test *)` | Префикс (старая форма `Bash(dotnet test:*)` эквивалентна; `:*` — только в конце) |
| `Edit(**/.env)` / `Read(**/.env)` | Пути по glob |
| `mcp__umbraco__*` / `mcp__umbraco__delete-document` | MCP tools сервера / конкретный tool |
| `ask: ["Bash(git push *)"]` | Человеческий checkpoint даже в auto mode |

Prefix-паттерны Bash — **не граница безопасности** сами по себе: `bash -c "…"`, переменные, пайпы их обходят. Поэтому хорошие командные skills настройки прав честно пишут: «pattern-based rule can be evaded — для этого hook и sandbox».

### Hooks: что и когда

| Событие | Типичное применение в .NET/Umbraco |
|---|---|
| `SessionStart` | Показать статус: ветка, зелёный ли `/verify`, напоминание про профиль MCP |
| `UserPromptSubmit` | Подмешать контекст (номер тикета из ветки) |
| `PreToolUse` | Блок правок в `uSync/` вне skill'а, в `appsettings.Production.json`, в сгенерированных моделях |
| `PostToolUse` (`Edit\|Write`) | `dotnet format` по изменённому файлу, вернуть замечания через `additionalContext` |
| `Stop` / `TaskCompleted` | В unattended-запусках: не дать завершиться, пока `/verify` красный |
| `PreCompact` | Сохранить состояние фазы в файл до compaction |
| `InstructionsLoaded` | Лог, какие rules реально грузятся (вход для квартальной чистки CLAUDE.md) |
| `Notification` / `Stop` | Звук/уведомление, например PowerShell-скрипт с `SystemSounds` |

Правила семантики (docs/hooks):
- `matcher` — по имени tool: `Edit|Write`, `Bash`, `mcp__umbraco__.*` (если есть символы кроме букв/цифр/`_-|,` — это regex).
- `if` — **одно** permission-выражение (`"Bash(git commit *)"`, `"Edit(*.cs)"`), сужает срабатывание; работает на tool-событиях.
- Exit 0 + JSON → решение/контекст; **exit 2 → блок** (stderr = причина); прочие коды — не блокируют.
- PreToolUse JSON: `hookSpecificOutput.permissionDecision` = `allow | deny | ask | defer`; при нескольких hooks `deny > defer > ask > allow`. Молчание (exit 0 без вывода) **не одобряет** — вызов идёт обычным permission flow.
- `additionalContext` (до 10 000 символов) попадает агенту как system reminder.
- `"shell": "powershell"` — для Windows-команды; иначе по умолчанию Git Bash.
- `async: true` — фоново, но такой hook не может блокировать.

### Stop-gate: только для unattended

Hook на `Stop`, который не даёт агенту закончить, пока тесты красные, — отличная вещь в CI и **раздражающая** в интерактивной сессии (ты хочешь остановить агента и обсудить). Поэтому разумно держать Stop/TaskCompleted-гейты **вне общего** `.claude/settings.json` — они подключаются в headless-запусках (`--settings` в CI, урок 9).

## Практика

`.claude/settings.json` в `agentlab-api` (project-уровень; `autoMode` здесь бессмыслен — он в managed/user):

```json
{
  "permissions": {
    "allow": [
      "Bash(dotnet build *)",
      "Bash(dotnet test *)",
      "Bash(dotnet format *)",
      "Bash(dotnet run tools/verify.cs)",
      "Bash(git status *)",
      "Bash(git diff *)"
    ],
    "ask": [
      "Bash(git push *)",
      "Bash(dotnet ef migrations remove *)"
    ],
    "deny": [
      "Edit(**/appsettings.Production.json)",
      "Edit(**/.env)",
      "Read(**/.env)",
      "Bash(dotnet ef database update *)"
    ]
  },
  "sandbox": {
    "enabled": true,
    "filesystem": { "denyRead": ["~/.aws", "~/.azure", "~/.ssh"] },
    "network": { "allowedDomains": ["api.nuget.org", "*.nuget.org", "bitbucket.org"] }
  },
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "shell": "powershell",
            "command": "& \"$env:CLAUDE_PROJECT_DIR/.claude/hooks/protect-generated.ps1\""
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "if": "Edit(*.cs)",
            "shell": "powershell",
            "timeout": 60,
            "command": "& \"$env:CLAUDE_PROJECT_DIR/.claude/hooks/format-cs.ps1\""
          }
        ]
      }
    ]
  }
}
```

> ⚠️ Точные ключи sandbox (`filesystem.denyRead`, `network.allowedDomains`) — по settings-reference 2026-12-18; поддержка sandbox на нативном Windows ограничена — проверь `sandbox.failIfUnavailable` и docs/sandboxing для своей ОС. `if` для `Write` с glob не проверялся — при сомнении фильтруй по расширению в самом скрипте.

`protect-generated.ps1` — PreToolUse: запрет правок сгенерированного кода и uSync вне процедуры:

```powershell
# .claude/hooks/protect-generated.ps1
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$path = $payload.tool_input.file_path
if (-not $path) { exit 0 }

$rel = $path.Replace('\', '/')
$blocked = @(
    @{ Pattern = '/umbraco/models/.*\.generated\.cs$'; Reason = 'ModelsBuilder output is generated. Change the doc type and regenerate instead.' },
    @{ Pattern = '/uSync/v\d+/';                     Reason = 'uSync files are written by Umbraco on save. Use /team-kit:umbraco-schema-change.' }
)
foreach ($b in $blocked) {
    if ($rel -match $b.Pattern) {
        @{ hookSpecificOutput = @{
            hookEventName = 'PreToolUse'
            permissionDecision = 'deny'
            permissionDecisionReason = $b.Reason } } | ConvertTo-Json -Depth 3 -Compress
        exit 0
    }
}
exit 0
```

`format-cs.ps1` — PostToolUse: форматировать только изменённый файл и вернуть агенту, что изменилось:

```powershell
# .claude/hooks/format-cs.ps1
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$file = $payload.tool_input.file_path
if (-not $file -or -not $file.EndsWith('.cs')) { exit 0 }

$out = dotnet format whitespace --include "$file" --verify-no-changes 2>&1
if ($LASTEXITCODE -ne 0) {
    dotnet format whitespace --include "$file" | Out-Null
    @{ hookSpecificOutput = @{
        hookEventName = 'PostToolUse'
        additionalContext = "Formatter rewrote whitespace in $file. Re-read the file before editing it again." } } |
        ConvertTo-Json -Depth 3 -Compress
}
exit 0
```

> ⚠️ `dotnet format whitespace --include` по отдельному файлу работает без solution только если в папке один проект/solution; иначе передай путь к `.sln` первым аргументом. Скрипты не запускались.

Проверка, что всё **срабатывает** (обязательный шаг — его стоит зашить в командную skill настройки hooks): попроси агента поправить `*.generated.cs` — должен прийти отказ с твоей причиной; поправь `.cs` с лишними пробелами — должен прийти reminder; `/permissions` — правила видны с источником; `/hooks` ⚠️ — список активных hooks.

## Грабли

> [!warning] Hook с неверным именем события молчит
> `PreToolUSe` или неправильный matcher не дают ошибки — hook просто не вызывается. Всегда проверяй срабатывание руками.

> [!warning] exit 1 вместо exit 2
> Скрипт «блокирует» через `exit 1` — действие проходит. Блок — только exit 2 или `permissionDecision: deny`.

> [!warning] `autoMode` в репозитории
> Командные `hard_deny` в `.claude/settings.json` классификатор не читает. Без managed/user-настройки команда думает, что защищена.

> [!warning] Тяжёлый hook на каждый Edit
> `dotnet build` синхронно после каждой правки — сессия становится в 5 раз медленнее, люди отключают hooks. Тяжёлое — async, батчем или в `/verify`.

> [!warning] Stop-gate в интерактивной сессии
> Агент «не может остановиться», пока тесты красные, а ты хочешь обсудить. Stop-гейты — только для unattended.

> [!warning] Hook — это код с правами пользователя
> Hooks из плагина или чужого репозитория выполняются на твоей машине. Ревьюй их как код; в организации — `allowManagedHooksOnly`.

## 💡 Архитектор-угол

Это **policy-as-code для агентов**, и проектируется он так же, как авторизация в системе: принцип минимальных привилегий, defense in depth, явный deny для необратимого, аудит (OTel-события решений, урок 11). Главный вопрос, который архитектор задаёт: «что произойдёт, если классификатор ошибётся?» Правильный ответ — «ничего необратимого, потому что у агента нет кредов к prod, deploy идёт только через pipeline с человеком, а force-push запрещён на сервере». Конфигурация Claude Code — внутренняя линия; **серверные** гарантии (branch protection, отсутствие секретов, RBAC в Azure/AWS) — внешняя, и она важнее.

## Самопроверка

> [!question]- Чем deny-правило отличается от PreToolUse hook с deny?
> Deny-правило — декларативный паттерн, простой и быстрый, но обходится эквивалентными командами. Hook — код, может анализировать вход (путь, содержимое команды), давать причину и контекст, но его надо писать, поддерживать и проверять.

> [!question]- Какой exit code блокирует действие в hook'е?
> Exit 2 (stderr — причина) или JSON с `permissionDecision: "deny"` при exit 0. Exit 1 и прочие — неблокирующая ошибка, действие продолжается.

> [!question]- Почему командные `hard_deny` нельзя просто закоммитить в `.claude/settings.json`?
> Классификатор auto mode не читает `autoMode` из project settings — только из user, managed и `--settings`/SDK.

> [!question]- Зачем sandbox, если есть deny и классификатор?
> Паттерны и классификатор работают на уровне намерения; sandbox — на уровне ОС: даже если команда прошла, она не прочитает `~/.aws` и не уйдёт в неразрешённый домен.

> [!question]- Почему Stop-гейт не кладут в общий settings?
> В интерактивной сессии он мешает человеку остановить агента. Он нужен в unattended-запусках, где некому проверить «готово».

## Задание

- [ ] Добавить в `agentlab-api` settings из практики; проверить каждое правило попыткой нарушения.
- [ ] В `team-kit` — hook `protect-generated` в `hooks/hooks.json` плагина (с `${CLAUDE_PLUGIN_ROOT}` для пути к скрипту) — это «1 hook» итогового практикума.
- [ ] Запустить `claude auto-mode config` и `claude auto-mode critique` на своём user-файле; записать, что классификатор понимает из твоего `environment`.
- [ ] Сравнить свою конфигурацию с docs/permissions и docs/settings (только отчёт) и найти расхождения: устаревшие ключи, правила, которые ничего не матчат.
