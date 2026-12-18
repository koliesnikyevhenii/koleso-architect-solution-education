[[00 — Оглавление|Оглавление]] · Предыдущий: [[06 — Orca — установка и модель]] · Следующий: [[08 — Выбор, связка и .NET-проекты]]

# Урок 7 — Orca — workflow от задачи до PR

> [!summary] Коротко
> Полный цикл в Orca: **`+` у репо → имя задачи → агент → промпт → статус done → diff → аннотации («Send Review Notes to Agent») → commit/push/PR → checks → удалить worktree**. Чтобы новый worktree сразу запускался, в корень репо кладутся **`orca.yaml`** (setup-скрипт, вкладки, shared-папки) и **`.worktreeinclude`** (какие gitignored-файлы скопировать). Гонка агентов — это просто N worktree с одним промптом.

## Цель

Пройти цикл задача → PR, настроить `orca.yaml` / `.worktreeinclude` для .NET-проекта и провести гонку трёх агентов.

## Термины

- **New Workspace composer** — диалог создания worktree (`+` рядом с репо).
- **Setup script** — `scripts.setup` в `orca.yaml`, выполняется в новом worktree во вкладке «Setup».
- **Archive script** — `scripts.archive`, выполняется перед удалением worktree.
- **Shared directory** — gitignored-папка, которая **линкуется** (symlink/junction) в каждый worktree.
- **Annotate AI Diff** — inline-заметки на строках diff, отправляемые агенту одной командой.

## Теория

### Цикл задачи

```mermaid
flowchart LR
    A["+ у репо<br/>имя задачи / Jira issue"] --> B[Branch from:<br/>origin/main]
    B --> C[Setup script<br/>restore, npm ci]
    C --> D[Агент + промпт]
    D --> E{Статус}
    E -- waiting --> D2[Ответить / approve] --> D
    E -- done --> F[Diff viewer]
    F --> G[Annotate → Send Review Notes]
    G --> D
    F -- ок --> H[Commit · Push · PR]
    H --> I{Checks}
    I -- fail --> J[Отправить failing checks агенту] --> D
    I -- green --> K[Merge на GitHub<br/>→ Delete worktree]
```

1. **Создать**: `+` у репо → имя (пусто = случайное имя морского животного) или привязать Jira/Linear/GitHub item — имя ветки возьмётся из него. Выбрать Branch from и агента (или Blank Terminal). Fetch и создание worktree идут в фоне; при ошибке — Retry.
2. **Работа агента**: следим по статусам; `Ctrl+Shift+J` — прыжок к нужному worktree.
3. **Ревью**: diff против start-from ref. `Ctrl+Shift+A` — Add Review Note на строке; **Send Review Notes to Agent** — по умолчанию без хоткея, назначь в Settings → Shortcuts.
4. **Ship**: Orca генерирует commit message и описание PR из diff (AI-overrides в Settings → Repository), делает push, открывает PR и показывает checks. Упавшие checks и review-комментарии PR можно отправить обратно агенту.
5. **Merge**: в документации in-app merge не описан ⚠️ — мержим на GitHub/Bitbucket как обычно.
6. **Удалить**: `Ctrl+Shift+Backspace` на worktree в сайдбаре (с подтверждением) — удаляет папку и ветку; при ошибке git — Force Delete.

### `orca.yaml` — конфиг репозитория

Лежит в корне репо, **коммитится**. Все ключи опциональны; невалидный YAML или дубль ключа → файл игнорируется целиком.

```yaml
scripts:
  setup: |
    dotnet restore
    npm ci --prefix src/Web.UI
  archive: |
    echo cleanup || true

setupAgentStartupPolicy: wait-for-setup   # или start-immediately (default)

defaultTabs:
  - title: Agent                 # первая вкладка — под агента, её command не выполняется
  - title: Git
    command: git status --short
    color: "#4a9"

worktree:
  sharedDirectories:
    - .cache                     # должны существовать и быть в .gitignore в основном checkout
```

- На **Windows** setup выполняется через `.cmd`-раннер и **останавливается на первой упавшей строке**; Bash — только если настроен Git Bash. Поэтому команды пиши так, чтобы они работали в cmd.
- Переменные в setup: `ORCA_ROOT_PATH` (основной checkout), `ORCA_WORKTREE_PATH` (новый worktree), `ORCA_WORKSPACE_NAME`. В cmd: `%ORCA_WORKTREE_PATH%`.
- Политика запуска setup: Settings → Repository (run / ask / skip); источник команд: `orca.yaml` only / Local only / Run both.
- Важная тонкость: setup и вкладки читаются из `orca.yaml` **нового** worktree, а shared dirs, правила копирования и archive — из **основного** checkout.

### `.worktreeinclude` — что скопировать

```gitignore
# копируются (не линкуются) в каждый новый worktree
.env
src/Web/appsettings.Local.json
src/Web/appsettings.Development.json
.vscode/settings.json
```

Правила: одна **буквальная** строка на путь от корня; **без glob** (`*`, `?`) и без `!` — такие строки пропускаются с предупреждением. Лимиты: 2 GiB и 50 000 файлов на копию.

| Способ | Механизм | Для чего |
|---|---|---|
| `.worktreeinclude` | **Копия** | Секреты/конфиги, которые агент может менять локально |
| `orca.yaml` `sharedDirectories` | **Линк** | Тяжёлые кэши только для чтения |
| Settings → Repository → Worktree Shared Paths | Клон/линк | То же, но локально, без коммита |

### Гонка трёх агентов

Рецепт из docs: `fix-login-race` (Claude Code), `fix-login-race-2` (Codex), `fix-login-race-3` (Cursor CLI или OpenCode) — **один промпт**, затем сравнить три diff. Отдельного «compare view» нет: сравниваешь diff по очереди, лучший — в PR, остальные удаляешь.

> [!tip] Когда гонка оправдана
> Неочевидные баги, где важна идея (race condition, перформанс), и UI, где хочется вариантов. Для рутинных CRUD-задач — лишняя трата лимитов и твоего ревью.

## Практика

1. Добавь в pet-проект `orca.yaml` (setup: `dotnet restore`) и `.worktreeinclude` (список файлов из задания урока 2). Закоммить.
2. Создай worktree и убедись, что вкладка Setup прошла, а `dotnet run` работает без ручного копирования.
3. Проведи полный цикл на маленькой задаче: агент → diff → минимум одна Review Note → агент исправляет → PR.
4. Проведи гонку из трёх агентов на одной задаче. Заполни таблицу ниже.

| Агент | Время | Кол-во waiting | Размер diff | Качество (1–5) | Взял? |
|---|---|---|---|---|---|
| Claude Code | | | | | |
| Codex | | | | | |
| третий | | | | | |

## Грабли

> [!warning] Shared `node_modules` между ветками
> Если агент в одной ветке меняет `package.json` и ставит пакеты, а `node_modules` залинкованы — он сломает остальные worktree. Линкуй только то, что не зависит от ветки, или используй `npm ci` в setup.

> [!warning] Секреты в `.worktreeinclude`
> Сам файл коммитится, а содержимое — нет; но копии секретов размножаются по worktree. Агент в Yolo может их прочитать и, например, вставить в лог. Не клади туда продовые ключи.

> [!warning] Setup на Windows падает молча на середине
> `.cmd`-раннер останавливается на первой ошибке. `npm` в cmd — это `npm.cmd`; цепочки вызовов `.cmd` без `call` прерывают скрипт. Если строка не важна — `|| true` не сработает в cmd, используй `|| exit /b 0` ⚠️ или вынеси логику в `setup.ps1` и вызови `powershell -File`.

> [!warning] Diff против start-from ref
> Если main ушёл вперёд, diff покажет только изменения агента, но PR может конфликтовать. Перед ship — rebase/merge main в worktree (или попроси агента).

## Самопроверка

> [!question]- Чем `.worktreeinclude` отличается от `sharedDirectories`?
> `.worktreeinclude` **копирует** файлы (каждый worktree получает свою копию), `sharedDirectories` **линкует** папку (общая для всех).

> [!question]- Откуда Orca читает setup-скрипт — из основного checkout или нового worktree?
> Setup и defaultTabs — из `orca.yaml` нового worktree; shared dirs, правила копирования и archive — из основного.

> [!question]- Почему первая вкладка в `defaultTabs` без команды?
> Её занимает агент: при запуске агента command первой вкладки не выполняется.

> [!question]- Как вернуть агенту упавший CI?
> Из панели checks PR — отправить failing checks агенту в его worktree.

## Задание

Запиши в конец заметки итоговые `orca.yaml` и `.worktreeinclude` для одного своего рабочего проекта (без секретов) — переиспользуем в уроке 8.

## Мой orca.yaml
