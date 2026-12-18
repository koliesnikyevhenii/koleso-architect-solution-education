[[AI Education Plan|← К общему плану]] · Связано: [[Этап 3 — MCP-трек (.NET Lead)]] · [[Playwright accessibility plugin]]

# Трек: AI-Driven UI Engineering

**Длительность:** ~3 недели (15 дней по 2–3 ч), разбито на 4 модуля · **Цель:** уметь построить конвейер «дизайн → код» с участием AI так, чтобы сгенерированный UI **ложился на дизайн-систему** и **проходил автоматические проверки** (визуальная регрессия + доступность), а не был одноразовой «красивой картинкой».

> [!info] Почему отдельный трек, а не этап
> Основной план ведёт .NET → AI Solution Architect (LLM, RAG, агенты, облака). UI-инженерия — **боковая, но рабочая линия**: в агентстве каждый проект начинается с Figma-макета и заканчивается вёрсткой (Razor / Vue / Nuxt под Umbraco). Половина трека — классическая фронтенд-дисциплина без AI (Atomic Design, tokens, Storybook, тесты); AI-часть опирается на MCP-трек и на навык агентов. Поэтому — сквозной трек с привязкой модулей к этапам, как [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]].

> [!important] Когда проходить — модули привязаны к этапам
> | Модуль | Тема | Дни | Когда | Опирается на |
> |---|---|---|---|---|
> | 1 | Фундамент UI-системы: CDD, Atomic Design, Design Tokens, Storybook | 1–5 | в любой момент (AI не нужен) | — |
> | 2 | AI-генерация UI: Stitch, Relume, DESIGN.md | 6–9 | после Этапа 1 | промпты + structured outputs (Этап 1, Нед. 2) |
> | 3 | Design-to-Code: Figma MCP, автоматизация | 10–12 | после [[Этап 3 — MCP-трек (.NET Lead)\|MCP-трека]] (Этап 3, Блок A) | MCP-клиент, tool security |
> | 4 | Качество: Visual Regression + a11y в CI | 13–15 | вместе с Этапом 6 (evaluation в CI) | идея «AI-вывод проходит гейт» |
>
> Если на работе нужен Figma MCP прямо сейчас — Модуль 3 можно пройти сразу после Модуля 1: протокольная глубина MCP для него не обязательна.

> [!warning] Проверяй актуальность (факты сверены 2026-12-16)
> Инструменты AI-генерации UI меняются помесячно. Перед каждым днём сверяйся с первоисточником:
> - **Google Stitch** — stitch.withgoogle.com; формат **DESIGN.md** открыт Google в апреле 2026, есть CLI `npx @google/design.md` (экспорт в Tailwind-тему и W3C DTCG tokens).
> - **Relume** — relume.io: Site Builder (sitemap → wireframe → style guide), библиотеки компонентов для Figma / Webflow / React (Tailwind + shadcn/ui), **Relume Library MCP** (с июля 2026). Лимиты бесплатного тарифа меняются — смотри pricing.
> - **Figma MCP** — developers.figma.com/docs/figma-mcp-server; рекомендован **remote server** (`https://mcp.figma.com/mcp`), нужен Full или Dev seat. Имена tools (`get_design_context`, `get_variable_defs`, Code Connect…) сверяй в доках.
> - **Storybook** — storybook.js.org: major-версии выходят часто, API аддонов (a11y, test, visual) меняется между ними.
>
> Код и команды ниже — ориентир, не копипаст.

## Подготовка (один раз, ~1 ч)
- **Node.js LTS** + pnpm/npm; VS Code или Rider.
- Учебный репо `ui-kit-lab` (private): **Vite + React + TypeScript + Tailwind**. Почему React, а не Vue: под него экспортируют Relume, Stitch и большинство AI-генераторов (shadcn/ui). Перенос на Vue / Razor — отдельное упражнение в Модуле 3.
- Аккаунты: **Figma** (для MCP нужен Full или Dev seat — на рабочем аккаунте проверь, что можно), **Google Stitch**, **Relume** (free хватит на старт).
- Claude Code с подключённым Figma MCP (настройка — День 10).

---

## 📆 План по дням

### 🗓 Модуль 1 — Фундамент UI-системы (Дни 1–5)

#### День 1 — Component-Driven Development ⏱️ 2 ч
- **Цель:** думать о UI как о дереве переиспользуемых компонентов, а не о страницах.
- **Термины:** CDD (bottom-up), component API (props), presentational vs container, composition, states (default / hover / focus / disabled / loading / error / empty), single source of truth.
- **Теория (60 мин):** componentdriven.org; почему CDD = основа и для дизайн-систем, и для AI-генерации (агенту проще собрать страницу из известных кирпичей, чем рисовать с нуля).
- **Практика (45 мин):** возьми свежий макет с работы (или любой лендинг) и разложи его на компоненты: список + для каждого — props и состояния. Прогони макет по чек-листу валидации дизайна (состояния, адаптив, токены) — увидишь, каких состояний в дизайне не хватает.
- **Заметка:** `CDD.md` — разбор макета на компоненты, таблица «компонент / props / состояния».
- 💡 **Совет:** состояния (loading/error/empty) почти никогда не нарисованы. Их отсутствие — главный источник «доделок» и споров с дизайнером. Ищи их на этапе оценки, а не на этапе QA.

#### День 2 — Atomic Design ⏱️ 2 ч
- **Цель:** иметь общий язык для уровней компонентов.
- **Термины:** atoms / molecules / organisms / templates / pages, composition rules, «где кончается молекула».
- **Теория (50 мин):** Brad Frost, *Atomic Design* (книга бесплатно онлайн) — главы 1–2. Критика подхода (размытые границы, на практике часто 3 уровня: primitives / components / patterns).
- **Практика (60 мин):** разложи компоненты Дня 1 по уровням; создай в `ui-kit-lab` структуру папок под выбранную иерархию.
- **Заметка:** `Atomic Design.md` — уровни своими словами + что взял, что упростил.
- 💡 **Совет:** не воюй за «правильный» уровень компонента. Важна не классификация, а правило: **страницы собираются только из существующих компонентов** — это же правило потом даёшь агенту.

#### День 3 — Design Tokens ⏱️ 2–3 ч
- **Цель:** вынести дизайн-решения (цвет, шрифт, отступы) из кода в данные.
- **Термины:** design token, primitive vs semantic tokens (`blue-600` → `color.action.primary`), aliasing, theming (light/dark, бренды), **W3C DTCG format** (`$value`, `$type`), Style Dictionary, CSS custom properties, Figma Variables.
- **Теория (50 мин):** спецификация DTCG (designtokens.org); как токены живут в Figma Variables и как доезжают до кода.
- **Практика (110 мин):** опиши в `tokens.json` (DTCG) цвета, типографику, spacing, radius — два слоя: primitive + semantic. Сгенерируй CSS-переменные и Tailwind-тему (Style Dictionary или вручную). Сделай dark-тему переопределением semantic-слоя.
- **Заметка:** `Design Tokens.md` — двухслойная модель, пример JSON, путь Figma → JSON → CSS.
- 💡 **Совет:** semantic-токены — это то, что делает AI-генерацию консистентной: агент пишет `bg-surface`, а не `#F4F4F5`. Без токенов любой генератор «плывёт» по цветам с первого же экрана.

#### День 4 — Storybook ⏱️ 3 ч
- **Цель:** рабочее место для компонентов в изоляции + живая документация.
- **Термины:** story, CSF (Component Story Format), args / controls, decorators, autodocs, play function (interaction test), addons.
- **Теория (40 мин):** доки Storybook для React + Vite; что такое CSF и почему одна story = один тест-кейс состояния.
- **Практика (140 мин):** подключи Storybook к `ui-kit-lab`, подтяни токены (decorator с темой), сделай stories для 4–6 атомов/молекул (Button, Input, Badge, Card…) со **всеми состояниями** из Дня 1. Добавь одну play function.
- **Заметка:** `Storybook.md` — структура stories, какие аддоны поставил, как подключил токены.
- 💡 **Совет:** stories — это не только документация. В Модуле 4 каждая story станет снимком для visual regression и целью для a11y-проверки — бесплатно.

#### День 5 (выходной) — Мини-дизайн-система ⏱️ 2–3 ч
- **Практика:** доведи `ui-kit-lab` до 8–10 компонентов на токенах, 2 темы, autodocs-страница «Introduction» с принципами. Собери из компонентов одну страницу-шаблон.
- **Заметка:** `README` репо + скриншот Storybook.
- 💡 **Совет:** это «эталон» для всех AI-экспериментов дальше: в Модулях 2–3 ты будешь сравнивать сгенерированный код именно с этой системой.

> [!success] Чек-лист Модуля 1
> - [ ] Макет разобран на компоненты и состояния (CDD), иерархия Atomic Design выбрана
> - [ ] Токены в DTCG (primitive + semantic), CSS-переменные + Tailwind-тема, dark-тема
> - [ ] Storybook с 8–10 компонентами, все состояния покрыты stories

---

### 🗓 Модуль 2 — AI-генерация UI (Дни 6–9)

#### День 6 — Ландшафт AI UI Generation ⏱️ 2 ч
- **Цель:** понимать классы инструментов и их потолок.
- **Термины:** prompt-to-UI, prompt-to-app, «vibe design», design-to-code, code-to-design, генерация «на дизайн-системе» vs «с нуля», lock-in в экспорт.
- **Теория (60 мин):** классы: (1) **дизайн-генераторы** — Google Stitch, Figma Make; (2) **site builders** — Relume; (3) **генераторы кода/приложений** — v0, Lovable, Bolt; (4) **агенты в IDE** — Claude Code + MCP. Что каждый выдаёт на выходе (макет / Figma / React / целое приложение).
- **Практика (45 мин):** одним и тем же промптом («страница записи на приём в клинику, RTL-ready») сгенерируй экран в 2–3 инструментах. Оцени по 4 критериям: консистентность, доступность, переиспользуемость кода, насколько ложится на твои токены.
- **Заметка:** `AI UI landscape.md` — таблица «инструмент / класс / выход / сильные стороны / потолок».
- 💡 **Совет:** почти все генераторы отлично делают **первый экран** и плохо — **десятый**: стиль плывёт, компоненты дублируются. Ценность трека — в том, как удержать консистентность (DESIGN.md, токены, MCP к дизайн-системе), а не в выборе «лучшего генератора».

#### День 7 — Google Stitch + DESIGN.md ⏱️ 3 ч
- **Цель:** генерировать дизайн и фиксировать стиль в машиночитаемом виде.
- **Термины:** Stitch canvas, варианты экранов, экспорт в Figma / код, **DESIGN.md** (описание дизайн-системы для агентов: цвета, типографика, spacing, стили компонентов + DTCG-токены), `npx @google/design.md` (export → Tailwind / DTCG).
- **Теория (40 мин):** анонс Google о DESIGN.md (blog.google, апрель 2026) и спецификация формата. Позиционирование: `AGENTS.md`/`SKILL.md` описывают **поведение** агента, `DESIGN.md` — **как должен выглядеть** продукт.
- **Практика (140 мин):** сгенерируй в Stitch 3–4 экрана одного продукта; выгрузи DESIGN.md. Затем **напиши DESIGN.md для своего `ui-kit-lab`** вручную (из токенов Дня 3) и проверь экспорт CLI обратно в Tailwind/DTCG — совпадает ли с твоими токенами.
- **Заметка:** `DESIGN.md.md` — структура файла, чем отличается от tokens.json, как связать оба.
- 💡 **Совет:** держи **один источник правды** — токены. DESIGN.md либо генерируй из них, либо генерируй их из DESIGN.md, но не веди два файла руками: они разъедутся за неделю.

#### День 8 — Relume: от брифа до компонентов ⏱️ 2–3 ч
- **Цель:** понять подход «сайт из библиотеки секций» и его экспорт.
- **Термины:** sitemap → wireframe → style guide, Relume component library (Figma / Webflow / React), Client-First, экспорт React (Tailwind + shadcn/ui), **Relume Library MCP**.
- **Теория (40 мин):** доки Relume; чем «сборка из готовых секций» отличается от генерации с нуля (предсказуемость vs уникальность).
- **Практика (110 мин):** по брифу реального типового сайта (корпоративный/маркетинговый, как в агентстве) собери sitemap и wireframes в Relume, сгенерируй style guide, экспортируй 2–3 секции в React и встрои в `ui-kit-lab` **на свои токены** (замени их цвета/шрифты на semantic-токены).
- **Заметка:** `Relume.md` — workflow, что экспортируется, сколько ручной работы после экспорта.
- 💡 **Lead-угол:** sitemap + wireframes из Relume — готовый артефакт для **discovery и оценки** до дизайна. Это ускоряет пресейл/оценку сильнее, чем вёрстку.

#### День 9 (выходной) — Консистентная генерация через Claude Code ⏱️ 2–3 ч
- **Практика:** положи в `ui-kit-lab` DESIGN.md + правило в `CLAUDE.md` («страницы собираются только из компонентов `src/components`, цвета — только semantic-токены»). Попроси Claude Code сгенерировать 3 разных страницы. Сравни с генерацией без этих файлов: сколько захардкоженных цветов, дублей компонентов.
- **Заметка:** `Consistent AI UI.md` — «до/после» в цифрах (хардкод-цвета, новые компоненты-дубли).
- 💡 **Совет:** добавь автоматическую проверку правила (ESLint / `grep` на hex-цвета в `src/pages`) — правило в промпте без проверки агент рано или поздно нарушит.

> [!success] Чек-лист Модуля 2
> - [ ] Сравнение 3+ AI-генераторов по 4 критериям
> - [ ] DESIGN.md для своего ui-kit, синхронизирован с токенами
> - [ ] Relume: sitemap → wireframe → React-секции на своих токенах
> - [ ] Замер «до/после» консистентности генерации Claude Code с DESIGN.md + правилами

---

### 🗓 Модуль 3 — Design-to-Code (Дни 10–12)

#### День 10 — Figma MCP ⏱️ 2–3 ч
- **Цель:** дать агенту прямой доступ к макету вместо скриншотов.
- **Термины:** remote vs desktop MCP server, Dev / Full seat, tools (`get_design_context`, `get_variable_defs`, `get_screenshot`, метаданные — сверяй список в доках), **Code Connect** (связь Figma-компонента с компонентом в коде), code-to-canvas.
- **Теория (40 мин):** developers.figma.com/docs/figma-mcp-server. Связь с MCP-треком: какие это примитивы (tools/resources), какой транспорт (Streamable HTTP), как устроена авторизация (OAuth).
- **Практика (110 мин):**
  ```bash
  claude mcp add --transport http figma https://mcp.figma.com/mcp   # --scope user — для всех проектов
  # затем /mcp → figma → авторизация в браузере
  ```
  Возьми фрейм из макета, вытащи `get_variable_defs` и сравни с токенами Дня 3. Попроси Claude сверстать фрейм — сначала **без** Code Connect, потом с маппингом 2–3 компонентов на `ui-kit-lab`.
- **Заметка:** `Figma MCP.md` — настройка, tools, что реально приходит в контекст, разница с/без Code Connect.
- 💡 **Совет:** Figma MCP хорош ровно настолько, насколько хорош макет: Auto Layout, названные слои, Variables вместо голых hex. Кривой макет → кривой код. Сначала валидация дизайна, потом генерация.

#### День 11 — Design-to-Code на реальном стеке ⏱️ 3 ч
- **Цель:** перенести конвейер на рабочий стек (Razor / Vue / Nuxt под Umbraco).
- **Термины:** target stack mapping, component reuse vs regeneration, правила вёрстки (BEM/Tailwind, RTL, breakpoints), human review.
- **Теория (30 мин):** перечитай свои правила вёрстки (если они есть — например, в отдельном репо с правилами для AI); что из них уже готово для агента.
- **Практика (150 мин):** сверстай один блок реального макета через Figma MCP в стеке проекта (Razor partial или Vue-компонент), используя существующие компоненты проекта. Замерь: время, число правок после генерации, что пришлось объяснять агенту повторно.
- **Заметка:** `Design-to-code real stack.md` — замеры + список повторяющихся правок (кандидаты в правила).
- 💡 **Lead-угол:** повторяющиеся правки = недостающие правила в `CLAUDE.md` / skill. Каждая правка, сделанная дважды, должна стать правилом — так конвейер дешевеет от проекта к проекту. Замеры пригодятся для оценок задач.

#### День 12 (выходной) — Автоматизация: «фрейм → компонент + story + тест» ⏱️ 3 ч
- **Практика:** оформи повторяемый workflow как команду/skill Claude Code: на вход — ссылка на Figma-фрейм; на выход — компонент на существующих токенах + story со всеми состояниями + заготовка теста. Человек ревьюит diff, а не пишет код.
- **Заметка:** `Design-to-code pipeline.md` — шаги, где нужен human-in-the-loop, ограничения.
- 💡 **Совет:** не автоматизируй «целую страницу за один промпт». Автоматизируй **один компонент с проверками** — это надёжно и наращивается. Связь с Этапом 3 Блок B: это маленький агент с инструментами и аппрувом.

> [!success] Чек-лист Модуля 3
> - [ ] Figma MCP подключён, Code Connect для 2–3 компонентов
> - [ ] Один блок реального макета сверстан через MCP в рабочем стеке, замеры записаны
> - [ ] Команда/skill «фрейм → компонент + story + тест»

---

### 🗓 Модуль 4 — Качество: Visual Regression + Accessibility (Дни 13–15)

#### День 13 — Visual Regression Testing ⏱️ 3 ч
- **Цель:** ловить визуальные поломки автоматически, особенно после AI-правок.
- **Термины:** baseline / snapshot, pixel diff, threshold, flaky screenshots (шрифты, анимации, данные), Playwright `toHaveScreenshot`, Storybook + Chromatic (облачный visual review), обновление baseline через ревью.
- **Теория (40 мин):** доки Playwright (visual comparisons) и Storybook visual testing; почему снимки делаются в Docker/CI, а не локально (разные шрифты ОС).
- **Практика (140 мин):** настрой снимки всех stories (Playwright по Storybook или Chromatic free tier). Сломай токен (`color.action.primary`) — увидь, сколько снимков упало. Победи 1–2 источника flakiness (отключи анимации, зафиксируй шрифты).
- **Заметка:** `Visual regression.md` — выбранный подход, борьба с flakiness, как обновлять baseline.
- 💡 **Совет:** visual regression — главный страховочный трос для AI-рефакторинга UI: агент «чуть поправил стили» → 40 упавших снимков ровно там, где нужно смотреть.

#### День 14 — Automated Accessibility Testing ⏱️ 2–3 ч
- **Цель:** автоматический пол доступности для всех компонентов и страниц.
- **Термины:** WCAG 2.2 (A / AA), axe-core, Storybook a11y addon, `@axe-core/playwright`, contrast, ARIA, keyboard / focus, «автоматика ловит ~30–40%».
- **Теория (30 мин):** перечитай [[Playwright accessibility plugin]]; a11y addon в Storybook.
- **Практика (120 мин):** включи a11y-проверку на всех stories + axe-скан 2–3 страниц через Playwright. Прогони **AI-сгенерированные** страницы из Модуля 2 — посчитай нарушения. Почини и добавь правило в DESIGN.md / `CLAUDE.md`, чтобы генерация не повторяла ошибку.
- **Заметка:** `A11y automated.md` — типовые нарушения AI-генерации и правила против них.
- 💡 **Совет:** контраст проверяется на уровне **токенов**: пара `text-on-primary` / `primary` должна проходить AA ещё в Дне 3. Починив токен, чинишь сотню мест сразу.

#### День 15 (выходной) — Capstone: UI-гейт в CI + ретро ⏱️ 3 ч
- **Практика:** CI-пайплайн (GitHub Actions / Bitbucket Pipelines) для `ui-kit-lab`: build Storybook → interaction tests → a11y → visual regression; PR не мёржится при падении. Прогони через него компонент, созданный командой Дня 12. README: архитектура конвейера одной диаграммой «Figma → MCP → агент → компонент → гейт → ревью».
- **Самопроверка (30 мин):** mock-интервью с Claude: design tokens, CDD, Figma MCP, visual regression, границы автоматической a11y.
- **Заметка:** `UI track retro.md` — что применимо на работе завтра, что нет.
- 💡 **Lead-угол:** «AI генерирует UI, гейт проверяет» — та же идея, что evaluation в CI для LLM (Этап 6). Для команды это аргумент: AI-вёрстка допустима, **потому что** есть автоматический пол качества.

> [!success] Чек-лист Модуля 4
> - [ ] Visual regression на всех stories, flakiness под контролем
> - [ ] a11y-проверка stories + страниц, правила против типовых нарушений AI-генерации
> - [ ] CI-гейт для UI; компонент из конвейера Модуля 3 прошёл через него
> - [ ] README с диаграммой конвейера, mock-интервью пройдено

---

## Ресурсы
- **CDD / Atomic Design:** componentdriven.org; Brad Frost — *Atomic Design* (atomicdesign.bradfrost.com).
- **Tokens:** designtokens.org (W3C DTCG), Style Dictionary (styledictionary.com), Figma Variables docs.
- **Storybook:** storybook.js.org — docs, «Visual tests», «Accessibility tests».
- **AI-генерация:** Google Stitch (stitch.withgoogle.com) + DESIGN.md ([анонс Google](https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/)); Relume (relume.io, [Library MCP](https://www.relume.io/relume-library-mcp)).
- **Figma MCP:** [remote server installation](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation), [figma/mcp-server-guide](https://github.com/figma/mcp-server-guide).
- **Тесты:** Playwright visual comparisons; Chromatic; axe-core / `@axe-core/playwright`; WCAG 2.2 quick reference (w3.org/WAI).
- **В репозитории:** [[Playwright accessibility plugin]], [[Этап 3 — MCP-трек (.NET Lead)]].
