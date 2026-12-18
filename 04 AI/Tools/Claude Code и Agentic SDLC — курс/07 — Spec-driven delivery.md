[[06 — MCP в рабочем процессе|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Parallel agents и worktrees]]

# Урок 7 — Spec-driven delivery

> [!summary] Коротко
> Агент пишет код быстро, но **решения** — что строить, как делить, когда остановиться — должны быть зафиксированы до кода и проверяемы после. Spec-driven delivery — это конвейер **requirements → spec → plan → phase → test/implement → audit → PR → QA → release**, где каждый шаг — отдельная сессия с явной точкой остановки, а контроль качества делает **свежий контекст**, а не тот, кто писал. Во многих командах это уже есть в виде командной библиотеки промптов или плагина — ваш workflow plan → implement → audit. Урок — про то, **почему конвейер устроен именно так**, где он ломается и что архитектор в нём настраивает.

## Цель

Понимать каждую стадию конвейера через её инженерную причину, понимать, как командная библиотека эволюционирует от набора команд к плагину, уметь выбрать трек (TDD / Direct), сформулировать acceptance criteria, которые проверяются тестами, и встроить конвейер в Jira/Bitbucket-реальность агентства.

## Термины

- **Spec** (`docs/spec.md`) — build-level документ: архитектура, API, numbered acceptance criteria (`AC-01`…), out of scope.
- **Plan** (`docs/plans/*.md`) — фазы, каждая на одну сессию; у каждой фазы — критерии, файлы, тесты.
- **Phase 0 / Walking skeleton** — тривиальный сквозной срез, на котором строится gate chain, CI, деплой на staging и rollback. Обычно появляется на втором витке зрелости процесса.
- **Gate chain / `/verify`** — одна команда, которая прогоняет build + lint + tests + SAST и одинаково работает на ноутбуке и в CI.
- **Track** — TDD (тесты первыми) или Direct (реализация, потом тесты из критериев).
- **Deviation** — расхождение плана и реальности; правило: «stop and surface, never silent».
- **Fresh-session review** — ревью в новом контексте, который не видел, *почему* так сделано.
- **Rule of Two** — в unattended-задаче агент не должен одновременно иметь недоверенный ввод, доступ к секретам/данным и право на внешнее действие (не больше двух из трёх).

## Теория

### Конвейер и его контрольные точки

```mermaid
flowchart LR
    RQ[Requirements pack] --> SP[Spec + AC-nn]
    SP --> CM[CLAUDE.md<br/>stub → refine]
    CM --> PD[Platform decisions<br/>+ guardrails]
    PD --> PL[Plan<br/>Plan Mode]
    PL --> RV{{Plan review<br/>NEW SESSION}}
    RV --> P0[Phase 0:<br/>skeleton, /verify,<br/>CI, rollback]
    P0 --> LOOP
    subgraph LOOP[Per phase — one session]
      ST[start: /verify green?<br/>scope, track] --> TR{TDD / Direct}
      TR --> EN[end: log, evidence]
    end
    LOOP --> AU{{Audit<br/>NEW SESSION}}
    AU --> PR[PR + Code Review]
    PR --> QA[QA Track Q<br/>from Spec]
    QA --> RL[Release plan,<br/>flags, rollback]
    RL --> PM[Postmortem →<br/>context layer]
    PM -. обновляет .-> CM
```

Двойные шестиугольники — точки, где **новый контекст** обязателен. Причина одна: модель, видевшая рассуждения, которые привели к решению, склонна это решение одобрить. Это не «лень модели», это то же, что с людьми: автор плохо ревьюит свой код.

### Почему каждая стадия существует

| Стадия | Какую ошибку предотвращает |
|---|---|
| Spec с `AC-nn` | Агент «додумывает» требования; тесты потом проверяют реализацию, а не требование |
| CLAUDE.md в 2 прохода | Stub до spec — агент знает правила игры; refine после — знает решения spec |
| Platform decisions до плана | План, который нельзя проверить (нет gate chain, нет staging) |
| Plan Mode | Агент начинает писать код, пока ты ещё думаешь |
| Фаза = одна сессия | Огромный diff, который нельзя отревьюить и нельзя откатить по одной причине |
| Plan review в новой сессии | Самоодобрение плана |
| Phase 0 skeleton | Пайплайн строится на работающем коде; первый релиз — не первый деплой |
| `start` прогоняет `/verify` | Агент чинит чужие красные тесты и называет это своей фазой |
| Tests from Spec, not from code | Тесты, «выведенные» из только что написанного кода, подтверждают баги |
| Audit в новой сессии | Автор тестов рационализирует их достаточность |
| Track Q от QA из Spec | QA-план из handover разработчика наследует его слепые пятна |
| «Claude does not press the button» | Деплой/удаление — необратимы, держим вне tool surface |

### Эволюция командной библиотеки: от набора команд к плагину

Командный процесс с агентами обычно проходит два витка. Первый — **набор команд** (`.claude/commands/*.md` в репозитории или в вики): plan → implement → audit, по промпту на шаг. Второй — **плагин в командном marketplace**: стадии от требований до эксплуатации, десятки skills, read-only ревью-агенты. Что меняется концептуально:

| | Набор команд (первый виток) | Плагин (второй виток) |
|---|---|---|
| Стадии | Планирование → реализация → аудит + разрозненные материалы | Добавляются Platform Decisions & Guardrails, QA & Validation, Release & Operate, Adoption |
| CLAUDE.md | «под 300 строк» | 60–120, потолок 200; skills для раскладки правил и квартальной чистки |
| Guardrails | «hooks для lint/SAST» | permissions + auto mode + `hard_deny` + sandbox, hooks отдельно, `REVIEW.md` |
| Phase 0 | нет | walking skeleton + `/verify` skill + CI + rollback rehearsal |
| Audit | промпт с инструкцией | команда делегирует read-only subagent'у с isolation contract |
| Review | plan review | + diff-ревьюер, ревьюер консистентности кода, managed Code Review на PR |
| Unattended | нет | skills для unattended-запусков, dynamic workflows, routines, аудита CI |

> [!note] Признаки, что пора на второй виток
> Копии команд разъехались (в вики одна версия, в репозитории другая), у части файлов сломан frontmatter (`***` вместо `---` — Claude Code его не распарсит), в «общих» командах остались жёсткие ссылки на документы конкретного проекта. Лечение: один источник (плагин), старые копии — пометить как историческое.

### TDD или Direct — как выбирать на самом деле

- **TDD**, когда критерий можно выразить как вход → выход до написания кода: бизнес-правила (SLA-калькулятор), валидация, API-контракт, баг-фикс (тест воспроизводит баг).
- **Direct**, когда форма решения неизвестна: интеграция с незнакомым API, UI в Umbraco backoffice, прототип. Но тесты всё равно пишутся **из критериев**, не из кода, и в той же сессии.
- Сигнал, что Direct выбран зря: тесты прошли с первого раза, и ты не можешь одной фразой сказать, что каждый проверяет. Зрелый процесс добавляет **mutation check** — сломай реализацию и убедись, что тест упал.

### Acceptance criteria, которые проверяются

Плохо: «Тикеты с истёкшим SLA помечаются». Хорошо:

- `AC-07` Ticket created Sunday 16:00 with Priority High (SlaHours = 4) and not resolved is marked `SlaBreached = true` once 4 business hours have passed (Monday after 11:00 Israel time) (business hours Sun–Thu 09:00–18:00).
- `AC-08` Resolved tickets are never marked breached, regardless of time.

Критерий = **имя теста**. Если его нельзя назвать тестом — его нельзя проверить, и проверка размера фаз (условно `/plan-validate`) должна пометить фазу.

### Где конвейер ломается в агентстве

1. **Нет spec, есть Jira-тикет из трёх строк.** Решение — сбор требований и список открытых вопросов (условно `/raise-questions`) до плана, а для мелочи — упрощённый поток (см. ниже).
2. **Фаза не помещается в сессию** — Umbraco: doc type + uSync + view + контроллер + перевод. Делить по «одной причине для revert», а не по слоям.
3. **Нет `/verify`** на legacy-проекте. Phase 0 на существующем коде = аудит gate chain, CI, staging, rollback (это стоит прямо прописать в команде планирования).
4. **Ручные шаги, которые агент не видит**: uSync import на окружении, перегенерация ModelsBuilder, словари. Их надо **записать в spec как шаги**, иначе оценки и планы врут (и хорошая skill оценки считает именно эти шаги отдельно).

### Масштабирование процесса под размер задачи

Не каждая задача заслуживает 20 шагов. Разумная политика для команды:

| Размер | Поток |
|---|---|
| Hotfix / 1 файл | `/raise-questions` → правка → `/verify` → PR + Code Review |
| Тикет ≤ 1 дня | `/plan` (1–2 фазы) → `/phase-*` → audit → PR |
| Фича / эпик | Полный flow, включая plan review, Phase 0 (если нет), Track Q |
| Миграция на 50 репо/модулей | dynamic workflow (урок 8) |

## Практика

Минимальный каркас `docs/` для `agentlab-api`:

```text
docs/
  spec.md                 # AC-01..AC-12, out of scope
  platform.md             # gate chain = /verify, environments, Code Review trigger
  plans/
    feature-sla-timers.md # Phase 0 (audit), Phase 1 (calculator), Phase 2 (endpoint + job)
  adr/
    0001-minimal-api.md
    0002-clean-boundaries.md
  handover/
```

Тест, названный по критерию (TDD-трек, Phase 1):

```csharp
public sealed class SlaCalculatorTests
{
    private static readonly TimeZoneInfo Israel = TimeZoneInfo.FindSystemTimeZoneById("Israel Standard Time");

    [Fact]
    public void AC07_high_priority_ticket_created_sunday_1600_is_breached_monday_1130()
    {
        var created = new DateTimeOffset(2026, 12, 13, 16, 0, 0, TimeSpan.FromHours(2)); // Sunday
        var now     = new DateTimeOffset(2026, 12, 14, 11, 30, 0, TimeSpan.FromHours(2)); // Monday
        var sut = new SlaCalculator(BusinessCalendar.IsraelDefault(Israel));

        var breached = sut.IsBreached(created, Priority.High, status: TicketStatus.Open, now);

        Assert.True(breached); // 2h on Sunday + 2.5h on Monday = 4.5h > SlaHours (4)
    }

    [Theory]
    [InlineData(TicketStatus.Resolved)]
    [InlineData(TicketStatus.Closed)]
    public void AC08_resolved_tickets_are_never_breached(TicketStatus status)
    {
        var sut = new SlaCalculator(BusinessCalendar.IsraelDefault(Israel));
        Assert.False(sut.IsBreached(DateTimeOffset.UnixEpoch, Priority.High, status, DateTimeOffset.MaxValue));
    }
}
```

> ⚠️ На Linux-агентах CI ID таймзоны — `Asia/Jerusalem`; в .NET 6+ работает конверсия IANA ↔ Windows, но проверь на своём образе.

Типичная сессия фазы (имена команд условные — подставь свои из командного плагина, например `/team-workflow:phase-start`):

```text
claude                                    # auto mode, если так решено в guardrails
/phase-start feature-sla-timers.md 1      # /verify зелёный? scope, трек
/phase-tdd feature-sla-timers.md 1        # тесты из AC → красные → реализация → зелёные
/phase-end feature-sla-timers.md 1        # лог, evidence, handover
# новая сессия
claude --permission-mode plan
/phase-audit feature-sla-timers.md 1      # read-only subagent с isolation contract
/phase-pr feature-sla-timers.md 1         # описание PR по фазе
```

## Грабли

> [!warning] Spec, подогнанный под реализацию
> Самая дорогая тихая ошибка: агент «уточнил» критерий, чтобы тест прошёл. Правило в CLAUDE.md + проверка в audit: diff `docs/spec.md` в PR фазы — красный флаг.

> [!warning] Ревью в той же сессии
> «Сделай review своего плана» в сессии, которая его писала, даёт тонкий отчёт. Хорошая команда plan review сама предупреждает об этом в начале отчёта — не игнорируй.

> [!warning] Процесс ради процесса
> Полный flow на опечатку в шаблоне — команда начинает обходить процесс целиком. Нужна явная политика масштабирования (таблица выше).

> [!warning] Устаревшие копии команд
> Разработчик копирует промпт из старой вики-страницы, а коллеги работают на свежем плагине — у вас **разные процессы** под одним названием. Одна версия, один источник: плагин.

> [!warning] Ручные шаги вне плана
> uSync import, ModelsBuilder, словари, кэш CDN — если их нет в плане фазы, «done» агента ≠ done на окружении.

## 💡 Архитектор-угол

Конвейер — это **архитектура процесса**, и у неё те же свойства, что у системной архитектуры: границы (сессии), контракты (spec, plan, AC), изоляция (свежий контекст), наблюдаемость (логи сессий, evidence в `/phase-end`), откат (фаза = одна причина для revert). Твоя роль как архитектора — не прогонять команды, а **владеть контрактами**: шаблон spec, формат AC, политика масштабирования процесса, правила deviation, и метрики, которые показывают, где конвейер протекает (урок 11). На клиентских проектах этот конвейер — ещё и аргумент продажи: «у нас AI-код проходит те же ворота, что и человеческий, и вот доказательства».

## Самопроверка

> [!question]- Почему audit делается в новой сессии, а не командой в конце текущей?
> Текущая сессия написала тесты и знает причины своих решений — она рационализирует их достаточность. Новый контекст читает только spec, план и код, и видит то, что видит независимый ревьюер. В зрелом плагине это ещё и read-only subagent с isolation contract.

> [!question]- Зачем Phase 0, если проект уже существует?
> Чтобы убедиться, что gate chain, CI, staging и rollback реально работают до первой фичи. На legacy Phase 0 — это аудит этих частей; без него агент «проходит» `/verify`, который ничего не проверяет.

> [!question]- Когда выбирать Direct и чем он опасен?
> Когда форма решения неизвестна. Опасность — тесты, выведенные из кода; лечится тестами из критериев, mutation check и обязательным audit в новой сессии.

> [!question]- Что делать, если в середине фазы выяснилось, что план неверен?
> Остановиться и описать конфликт (deviation rule), получить решение, затем отдельная команда (условно `/plan-deviation`) обновляет план и downstream-фазы. Никогда не менять scope молча.

> [!question]- Как применить flow к тикету на 2 часа?
> Сокращённый поток: `/raise-questions` → изменение → `/verify` → PR + Code Review. Полный flow — для фич и эпиков. Политика должна быть записана, иначе каждый решает сам.

## Задание

- [ ] Написать `docs/spec.md` для TicketDesk с 10–12 `AC-nn` и out of scope; `docs/platform.md` с gate chain.
- [ ] `/plan` для SLA timers → `/plan-validate` → `/plan-review` в новой сессии в plan mode. Записать, сколько находок было и сколько ты принял.
- [ ] Реализовать Phase 1 TDD-треком, Phase 2 — Direct; сравнить находки `/phase-audit` для двух треков.
- [ ] В `team-claude-kit/docs/process-policy.md` записать таблицу масштабирования процесса (hotfix / тикет / фича / миграция) для своей команды.
- [ ] Если у команды есть устаревшие копии командных промптов — решить их судьбу (обновить или пометить историческими) отдельной правкой.
