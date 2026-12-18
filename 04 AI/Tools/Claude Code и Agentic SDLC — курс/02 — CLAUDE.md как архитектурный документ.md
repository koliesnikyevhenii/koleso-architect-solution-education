[[01 — Модель работы агента и контекст|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Skills и slash-команды]]

# Урок 2 — CLAUDE.md как архитектурный документ

> [!summary] Коротко
> CLAUDE.md — это не README и не style guide. Это **набор решений, которые агент обязан учитывать в каждой сессии**, и стоят эти строки дорого: они занимают контекст всегда и конкурируют за внимание друг с другом. Архитектор относится к CLAUDE.md как к ADR-индексу: короткие правила в форме ALWAYS / NEVER, указатели на `/docs` вместо копий, path-scoped rules для локальных конвенций, hooks и permissions для того, что должно выполняться **гарантированно**. И регулярная проверка на гниение — потому что устаревшее правило вреднее отсутствующего.

## Цель

Уметь спроектировать слой контекста репозитория: решить, какое правило куда идёт (CLAUDE.md / `.claude/rules/` / skill / permission / hook / `REVIEW.md`), написать CLAUDE.md, который реально меняет поведение агента, и настроить процесс его сопровождения.

## Термины

- **Context layer** — всё, что даёт агенту знание о проекте: CLAUDE.md, rules, skills, `/docs`, MCP-доступ к документации.
- **Hard constraint** — правило без исключений, сформулированное как ALWAYS / NEVER.
- **Pointer vs copy** — ссылка `docs/spec.md#auth` или `src/Api/Program.cs:40` вместо вставленного кода/текста.
- **Path-scoped rule** — файл `.claude/rules/<topic>.md` с frontmatter `paths:` (единственное поле, которое Claude Code там читает); грузится, только когда агент работает с подходящими файлами. Rules без `paths` грузятся при старте.
- **Rot (гниение)** — правило перестало соответствовать коду, но продолжает уверенно направлять агента.
- **Instruction budget** — условный лимит числа правил, которые модель надёжно соблюдает одновременно.

## Теория

### Иерархия: кто что пишет

| Слой | Где | Кто владеет | Для чего |
|---|---|---|---|
| Managed (organization) | Windows `C:\Program Files\ClaudeCode\CLAUDE.md`, macOS `/Library/Application Support/ClaudeCode/CLAUDE.md`, Linux `/etc/claude-code/CLAUDE.md` | Платформа / security | Обязательные правила организации |
| User | `~/.claude/CLAUDE.md` | Разработчик | Личные привычки (например, «оценки делай через мою skill оценки») |
| Project | `./CLAUDE.md` или `./.claude/CLAUDE.md` | Команда, через PR | Стек, структура, hard constraints |
| Local | `./CLAUDE.local.md` (в `.gitignore`), добавляется после project | Разработчик | Личные заметки по этому репо |
| Path-scoped | `.claude/rules/*.md` + `paths:` | Владелец области | Конвенции миграций, API-слоя, фронта |
| Subdirectory | `src/Web/CLAUDE.md` | Владелец модуля | Подгружается по требованию, когда агент читает/правит файлы в папке (CLAUDE.md в cwd и родителях — при старте) |
| Imports | `@docs/architecture.md` внутри CLAUDE.md | — | Явно подтянуть файл: путь относительно импортирующего файла, максимум 4 уровня вложенности, на Windows — прямые слэши |

Важно: **все слои складываются**, а не перекрывают друг друга. Противоречие между user и project CLAUDE.md модель решит как-нибудь — и по-разному в разных сессиях. Поэтому в user-файле — только личное, в project — только командное.

### Куда идёт правило: дерево решений

Это удобно формализовать в командной skill (условно `/split-claude`), которая раскладывает правила по четырём назначениям. Архитектору стоит знать логику, а не только команду:

```mermaid
flowchart TD
    R[Правило] --> Q1{Скрипт может решить<br/>pass/fail без суждения?}
    Q1 -- да, «никогда X» --> DENY[permissions.deny /<br/>autoMode hard_deny]
    Q1 -- да, «всегда делать Y» --> HOOK[Hook<br/>PreToolUse / PostToolUse]
    Q1 -- нет --> Q2{Важно в любой сессии<br/>в любом файле?}
    Q2 -- да --> CMD[CLAUDE.md]
    Q2 -- нет, только в области --> RULE[.claude/rules/area.md<br/>paths: glob]
    Q2 -- нет, это процедура<br/>или справочник --> SKILL[Skill]
    Q2 -- проверяется на ревью --> REV[REVIEW.md]
```

Ключевая фраза: **«Text asks; the permission system and hooks guarantee»**. Строка «NEVER edit appsettings.Prod.json» в CLAUDE.md — просьба. `Edit(appsettings.Prod.json)` в deny — гарантия. А пока deny-правило не написано и не проверено, текст из CLAUDE.md **не удаляют** — иначе правило не защищено ничем.

### Что писать в project CLAUDE.md

Типичная эволюция командных ориентиров: ранняя библиотека промптов — «под 300 строк, 10–15 hard constraints»; зрелый плагин ужесточает — **60–120 строк, потолок 200**. Хорошая структура:

1. **Назначение продукта** — 2–3 предложения (агент иначе додумает).
2. **Стек и версии** — `.NET 8`, `Umbraco 17 LTS`, `Vue 3`, `uSync`; без версий агент пишет код под «среднюю по интернету» версию.
3. **Карта репозитория** — папки и роли, одна строка на папку.
4. **Verification** — точная команда gate chain (`dotnet build -warnaserror && dotnet test`), как запускать сайт, где логи.
5. **Hard constraints** — ALWAYS/NEVER, каждое предотвращает **называемую** ошибку.
6. **Source of truth** — «архитектура и планы в `/docs`, читать перед изменениями», указатели.
7. **Glossary** — доменные термины, которые агент путает (например, «Event» в музее ≠ domain event).
8. **Model and effort policy** — какой моделью и усилием что делать (эту секцию стоит закладывать в командный шаблон).

Чего **не** писать: стиль кода и форматирование (это `.editorconfig` + `dotnet format` в hook), длинные куски кода (устаревают — указатель), историю проекта, общие советы «пиши чистый код», секреты и client-specific данные в user-файле, который уедет в чужой репозиторий.

### Почему длина вредит

Каждое правило — это токены в **каждом** запросе и конкуренция за внимание. Пятнадцать правил соблюдаются; шестьдесят — выборочно, причём невоспроизводимо. Плюс новые модели **переприменяют** капслок и «CRITICAL» из промптов, написанных для старых моделей, — поэтому плановую чистку CLAUDE.md стоит начинать с аудита промптов (`/doctor prompt-audit` ⚠️ — в docs не проверял, сверь доступность в своей версии) и снятия эмфазы.

### Rot: как CLAUDE.md гниёт

| Причина | Симптом | Лечение |
|---|---|---|
| Копия кода в файле | Агент пишет по старому образцу | Указатель `file:line` |
| Переименовали папку | Агент создаёт файлы в несуществующей структуре | Проверка путей скриптом в CI |
| Правило под старую модель | «IMPORTANT!!!» переприменяется, агент перестраховывается | Квартальный rot-check |
| Нет владельца | Правила только добавляются | CODEOWNERS на CLAUDE.md и `.claude/` |
| Повторяющиеся замечания в PR не попали в файл | Одни и те же комментарии ревьюеров | Ретро-шаг «обновить библиотеку промптов» |

## Практика

Пример project CLAUDE.md для `agentlab-api` (≈ 50 строк — так и должно выглядеть):

```markdown
# TicketDesk API

Internal helpdesk API: tickets, comments, SLA timers. Consumed by a Nuxt front end (separate repo).

## Stack
- .NET 10, ASP.NET Core Minimal API, EF Core 10 + SQLite (dev) / PostgreSQL (prod)
- xUnit v3 + WebApplicationFactory + Testcontainers for integration tests

## Repo map
- src/TicketDesk.Api — endpoints, DI composition (Program.cs)
- src/TicketDesk.Domain — entities, domain services, no EF references
- src/TicketDesk.Infrastructure — EF Core, migrations, external clients
- tests/ — one test project per src project
- docs/ — spec.md, plans/, adr/  ← source of truth, read before changing behaviour

## Verification
- Gate chain: `dotnet build -warnaserror && dotnet test` — must be green before you say "done".
- Run: `dotnet run --project src/TicketDesk.Api` → https://localhost:5001/scalar

## Hard constraints
- NEVER reference EF Core from TicketDesk.Domain (see docs/adr/0002-clean-boundaries.md).
- NEVER add a migration without a matching integration test touching the new column.
- ALWAYS pass CancellationToken through async endpoints down to EF calls.
- ALWAYS map domain errors to RFC 9457 ProblemDetails via ErrorMapping.cs, never ad-hoc Results.BadRequest.
- NEVER change docs/spec.md acceptance criteria to fit an implementation — stop and surface the deviation.

## Glossary
- SLA breach — ticket not in status Resolved within Priority.SlaHours (business hours, local holiday calendar).

## Model and effort policy
- Planning and plan review: strongest model, high effort. Implementation: default model, medium effort.
```

Path-scoped rule — `.claude/rules/migrations.md`:

```markdown
---
paths:
  - "src/TicketDesk.Infrastructure/Migrations/**/*.cs"
  - "src/TicketDesk.Infrastructure/Persistence/**/*.cs"
---
# Migrations
- Generate with `dotnet ef migrations add <Name> -p src/TicketDesk.Infrastructure -s src/TicketDesk.Api`; never hand-edit the snapshot.
- Destructive changes (drop column/table) go in a separate migration, after a release that stops reading the column.
```

И то, что из текста переехало в гарантию — `.claude/settings.json` (фрагмент; `Bash(cmd *)` — prefix-форма, `Bash(cmd:*)` — эквивалентная старая запись, docs/permissions 2026-12-18):

```json
{
  "permissions": {
    "deny": [
      "Edit(src/TicketDesk.Api/appsettings.Production.json)",
      "Bash(dotnet ef database update *)"
    ]
  }
}
```

Проверка, что правило архитектуры действительно держится, — не только текст, но и тест (архитектурный тест не зависит от агента вообще):

```csharp
// tests/TicketDesk.ArchitectureTests/BoundariesTests.cs — NetArchTest.Rules
[Fact]
public void Domain_does_not_reference_EF_Core()
{
    var result = Types.InAssembly(typeof(Ticket).Assembly)
        .ShouldNot().HaveDependencyOn("Microsoft.EntityFrameworkCore")
        .GetResult();

    Assert.True(result.IsSuccessful, string.Join(", ", result.FailingTypeNames ?? []));
}
```

Так одно решение (ADR-0002) живёт в трёх местах, каждое в своей роли: ADR объясняет **почему**, CLAUDE.md направляет агента **заранее**, тест **ловит** нарушение независимо от того, кто писал код.

## Грабли

> [!warning] CLAUDE.md как свалка
> Каждый инцидент добавляет строку, никто не удаляет. Через полгода — 400 строк, агент соблюдает случайные 30. Лимит строк в CI (`wc -l CLAUDE.md`) + владелец через CODEOWNERS.

> [!warning] Правило без называемой ошибки
> «Пиши поддерживаемый код» не предотвращает ничего конкретного. Хороший тест: если не можешь назвать ошибку, которую строка предотвращает, — строку удаляют.

> [!warning] Удалили текст до того, как появилась гарантия
> Перенесли «не трогай .env» в «будет hook» — и не написали hook. Сначала deny/hook, проверка, что он **срабатывает**, потом удаление текста.

> [!warning] Личное в командном и наоборот
> Предпочтения одного разработчика в project CLAUDE.md («отвечай по-русски») раздражают остальных. Командные правила в `~/.claude/CLAUDE.md` не видит никто, кроме тебя, — и они уезжают в репозитории других клиентов.

> [!warning] Client-specific данные в переносимых файлах
> Имена клиентов, хосты, тенанты в user-файле или в общем плагине — путь утечки одного клиента в репозиторий другого (это стоит явно проверять перед публикацией плагина).

## 💡 Архитектор-угол

CLAUDE.md — это **исполняемая часть архитектурной документации**. ADR отвечает на «почему», CLAUDE.md — на «что агенту делать завтра утром», и между ними должна быть трассировка: каждое hard constraint ссылается на ADR или на раздел spec. Для агентства с десятками репозиториев это превращается в стандарт: **шаблон CLAUDE.md** (секции выше) + обязательный rot-check раз в квартал + метрика «сколько повторяющихся замечаний в PR не покрыто правилом». На собеседовании на архитектора хороший ответ на «как вы управляете качеством AI-кода» начинается не с модели, а с этого слоя.

## Самопроверка

> [!question]- Почему правило «NEVER edit .env» в CLAUDE.md недостаточно?
> Это просьба, которая конкурирует с остальным контекстом и может проиграть (особенно после compaction или в длинной сессии). Гарантию даёт deny-правило в settings или `hard_deny` в auto mode, плюс sandbox/hook как вторая линия.

> [!question]- Чем `.claude/rules/x.md` с `paths:` лучше секции в CLAUDE.md?
> Не тратит контекст, пока агент не работает с подходящими файлами, и не размывает внимание в сессиях, где правило нерелевантно. Глоб надо проверять: глоб, который ничего не матчит, создаёт иллюзию защиты.

> [!question]- Зачем указатель `file:line` вместо примера кода?
> Пример в CLAUDE.md устаревает молча, и агент уверенно копирует старый паттерн. Указатель либо ведёт на актуальный код, либо явно ломается (это ловит rot-check).

> [!question]- Как понять, что CLAUDE.md пора чистить?
> Длина за пределами 120–200 строк, повторяющиеся замечания ревьюеров, правила, которые агент стабильно игнорирует, правила под старые модели (капслок, «CRITICAL»), правила о несуществующих путях. Плановый ритм — квартал.

> [!question]- Где записать правило «проверяй, что у каждого endpoint есть авторизация»?
> Это проверка на ревью, требующая суждения: в `REVIEW.md` для Code Review и в бриф ревью-subagent'а; плюс тест-конвенция (integration test на 401). В CLAUDE.md — только если это нарушают **при написании** кода.

## Задание

- [ ] Создать `agentlab-api` (Minimal API + Domain + Infrastructure + tests) и написать CLAUDE.md по шаблону выше, ≤ 80 строк.
- [ ] Вынести одну конвенцию в `.claude/rules/` с `paths:` и проверить, что глоб матчит реальные файлы.
- [ ] Одно правило перевести в deny и убедиться, что агент получает отказ (попроси его отредактировать запрещённый файл).
- [ ] Разобрать CLAUDE.md любого своего репозитория по дереву решений выше (только отчёт, без применения) и записать, сколько правил ушло бы из файла.
- [ ] В `team-claude-kit` положить `templates/CLAUDE.template.md` — командный шаблон секций.
