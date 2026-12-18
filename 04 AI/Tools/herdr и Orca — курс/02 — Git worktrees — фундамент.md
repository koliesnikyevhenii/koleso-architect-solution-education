[[00 — Оглавление|Оглавление]] · Предыдущий: [[01 — Зачем параллельные агенты]] · Следующий: [[03 — herdr — установка и модель]]

# Урок 2 — Git worktrees — фундамент

> [!summary] Коротко
> **Git worktree** — дополнительная рабочая папка того же репозитория на **своей ветке**. История и объекты общие (одна `.git`-база), а файлы на диске — свои. Это дешевле клона и даёт каждому агенту изолированную копию кода. Orca построена на worktrees целиком; в herdr ими управляешь сам (или через `herdr worktree` / плагин). Без понимания worktrees оба инструмента будут «магией, которая иногда ломается».

## Цель

Уметь руками создать, использовать и удалить worktree, и понимать, что **не** изолируется (порты, БД, gitignored-файлы).

## Термины

- **Main worktree / primary checkout** — исходная папка репозитория с настоящей `.git`-директорией.
- **Linked worktree** — дополнительная папка; вместо `.git`-директории в ней **файл** `.git` со ссылкой на основную базу.
- **Base ref** — от чего создаём ветку (обычно `origin/main`).
- **Gitignored files** — `.env`, `appsettings.Local.json`, `node_modules`, `bin/obj`: в новый worktree **не попадают**.
- **Prune** — очистка записей о worktree, чьи папки удалили вручную.

## Теория

```mermaid
flowchart TB
    subgraph GIT[".git (общая база: объекты, refs, config)"]
    end
    MAIN["C:\Projects\shop<br/>branch: main"] --> GIT
    W1["C:\Projects\shop-wt\fix-cart<br/>branch: fix-cart"] --> GIT
    W2["C:\Projects\shop-wt\add-tests<br/>branch: add-tests"] --> GIT
```

| | `git clone` ещё раз | `git worktree add` |
|---|---|---|
| Место на диске | Полная копия истории | Только файлы рабочей копии |
| Fetch | В каждом клоне отдельно | Один раз — видят все |
| Ветка | Любая | **Одна ветка — максимум в одном worktree** |
| Коммит в одном виден в другом | Только через push/fetch | Сразу (общие refs) |

### Что изолирует worktree, а что нет

| Изолировано ✅ | Не изолировано ❌ |
|---|---|
| Файлы исходников | Порты (`launchSettings.json`, `nuxt dev` на 3000) |
| Текущая ветка, index (staging) | База данных (одна SQL-строка подключения → одна БД) |
| `bin/obj` (они внутри папки) | Gitignored-конфиги — их **нет вообще**, надо копировать |
| | `node_modules` — нет, нужно `npm ci` или линк |
| | Глобальные кэши (NuGet `~/.nuget/packages`) — общие, и это хорошо |

Это основа уроков 7 и 8: Orca закрывает «нет конфигов» через `.worktreeinclude`, «нет node_modules» через `sharedDirectories`, а порты и БД — **твоя** задача.

## Практика

```powershell
cd C:\Projects\pet-shop
git fetch origin

# 1. Новый worktree на новой ветке от origin/main
git worktree add ..\pet-shop-wt\fix-cart -b fix-cart origin/main

# 2. Список
git worktree list
# C:/Projects/pet-shop             a1b2c3d [main]
# C:/Projects/pet-shop-wt/fix-cart a1b2c3d [fix-cart]

# 3. Скопировать то, чего нет в git
Copy-Item .\src\Web\appsettings.Local.json ..\pet-shop-wt\fix-cart\src\Web\

# 4. Работать там (агент запускается в этой папке)
cd ..\pet-shop-wt\fix-cart
dotnet build
claude

# 5. После merge — убрать
cd C:\Projects\pet-shop
git worktree remove ..\pet-shop-wt\fix-cart
git branch -d fix-cart
git worktree prune
```

> [!tip] Где держать worktrees
> Рядом с репо, но **не внутри** него (иначе `dotnet build` в main подхватит чужие `.csproj`, а IDE/indexer начнёт сканировать копии). Orca и herdr сами кладут их в свои папки (herdr по умолчанию `~/.herdr/worktrees`).

## Грабли

> [!warning] `fatal: 'fix-cart' is already checked out`
> Одна ветка не может быть одновременно в двух worktree. Для гонки агентов — **разные ветки**: `fix-cart`, `fix-cart-2`, `fix-cart-3` (Orca так и делает).

> [!warning] Длинные пути на Windows
> `C:\Users\...\AppData\...\worktrees\very-long-task-name\src\Project.Web\wwwroot\...` легко превышает 260 символов. Включи `git config --global core.longpaths true` и держи короткие имена задач.

> [!warning] Удалил папку руками
> Git продолжает считать worktree живым и не даёт создать ветку заново. Лечится `git worktree prune`.

> [!warning] Незакоммиченные изменения при удалении
> `git worktree remove` откажется удалять «грязный» worktree; `--force` удалит вместе с работой агента. Сначала посмотри `git -C <path> status`.

## Самопроверка

> [!question]- Чем worktree отличается от второго клона?
> Общая `.git`-база (история, refs, fetch один раз), меньше места; но одна ветка может быть только в одном worktree.

> [!question]- Почему после `git worktree add` проект Umbraco не запускается?
> Нет gitignored-файлов: локальных appsettings / connection string / `.env`, нет `node_modules`, нет собранного фронта. Их надо скопировать или сгенерировать setup-скриптом.

> [!question]- Что не изолирует worktree и почему это важно для параллельных агентов?
> Порты, базу данных, внешние сервисы. Два агента, запустившие сайт, подерутся за порт; два агента с миграциями/uSync — за одну БД.

> [!question]- Как запустить 3 агента на одну задачу?
> Три worktree с тремя разными ветками от одного base ref, один и тот же промпт в каждом.

## Задание

На pet-проекте создай два worktree, запусти в каждом `dotnet build` (или `npm run build`) одновременно, затем удали оба корректно. Запиши, какие файлы пришлось копировать руками — это будет содержимое `.worktreeinclude` в уроке 7.
