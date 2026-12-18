[[05 — C4 model|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — arc42-lite]]

# Урок 6 — ADR — Architecture Decision Records

> [!summary] Коротко
> **ADR** — короткий (1–2 страницы) Markdown-файл об **одном** архитектурном решении: контекст и проблема, рассмотренные варианты, решение, последствия. Хранится в репозитории рядом с кодом, нумеруется, **не редактируется задним числом** — устаревшее решение заменяется новым ADR со статусом *superseded*. ADR отвечает на главный вопрос будущего: «**почему так?**». Шаблон по умолчанию — **MADR 4.0**.

## Цель

Писать ADR по MADR, знать жизненный цикл статусов, вести каталог решений, понимать, что заслуживает ADR, а что нет, и встроить ADR в процесс команды (PR, ревью, Definition of Done).

## Термины

- **ADR** — Architecture Decision Record (Michael Nygard, 2011).
- **MADR** — Markdown Architectural Decision Records; актуальный релиз **4.0.0** (2024-09-17, проверено 2026-12-18).
- **Decision log / ADR catalogue** — индекс всех ADR со статусами.
- **Status** — `proposed` → `accepted` → (`deprecated` | `superseded by ADR-NNNN`); также `rejected`.
- **Decision drivers** — силы, влияющие на выбор (QA-сценарии, ограничения, сроки).
- **Confirmation** — как проверить, что решение реально соблюдается (тест, ревью, метрика).
- **Y-statement** — однострочная форма: «In the context of …, facing …, we decided for … and neglected …, to achieve …, accepting that …».

## Теория

### Шаблон MADR 4.0 (секции)

| Секция | Обязательна | Что писать |
|---|---|---|
| Frontmatter: `status`, `date`, `decision-makers`, `consulted`, `informed` | опционально | Кто решал, кого спрашивали, кого уведомили (RACI-light) |
| `# Title` | да | Короткая формулировка решённой проблемы и решения |
| `## Context and Problem Statement` | да | 2–4 предложения, вопрос в конце |
| `## Decision Drivers` | опц. | Ссылки на QA-сценарии и ограничения |
| `## Considered Options` | да | Список вариантов (минимум 2, «ничего не делать» — тоже вариант) |
| `## Decision Outcome` | да | «Chosen option: X, because …» |
| `### Consequences` | опц. | Good / Bad / Neutral |
| `### Confirmation` | опц. | Как проверяем соблюдение (fitness function, ревью) |
| `## Pros and Cons of the Options` | опц. | По каждому варианту |
| `## More Information` | опц. | Ссылки, условия пересмотра |

### Жизненный цикл

```mermaid
stateDiagram-v2
    [*] --> Proposed: PR с ADR
    Proposed --> Accepted: ревью + merge
    Proposed --> Rejected: отклонено (файл остаётся!)
    Accepted --> Deprecated: больше не актуально
    Accepted --> Superseded: новый ADR заменяет
    Superseded --> [*]
    Deprecated --> [*]
```

Правила:
- **Immutable**: принятый ADR не переписывают по сути. Опечатки — можно; смену решения — только новым ADR, а в старом меняется статус и ставится ссылка.
- **Rejected тоже хранится** — это защищает от повторного обсуждения «а давайте Kafka» каждые полгода.
- **Один ADR = одно решение.** «Архитектура проекта» — не ADR.

### Что заслуживает ADR

- Выбор хостинга, облака, CMS, БД, брокера, identity-провайдера.
- Стиль интеграции (sync REST vs async events), формат контрактов, версионирование API.
- Сквозные политики: логирование, секреты, кэширование, multi-tenancy, обработка PII.
- Осознанные отклонения от стандартов агентства.
- Решения «не делать» (не переходим на микросервисы в этом году).

Не заслуживает: выбор библиотеки форматирования, имена классов, всё, что меняется за день без последствий.

### Каталог ADR

`docs/architecture/adr/README.md` — таблица: номер | заголовок | статус | дата | заменяет/заменён. Генерируется скриптом или инструментом (`adr-tools`, `log4brains` ⚠️ — проверь активность проектов перед внедрением). Важнее инструмента — **дисциплина**: ADR в том же PR, что и изменение.

## Практика

Пример ADR для лаборатории — `docs/architecture/adr/0003-async-lead-delivery-via-outbox.md`:

```markdown
---
status: accepted
date: 2026-12-18
decision-makers: Architect (я), Tech Lead проекта
consulted: DevOps агентства, IT клиента
informed: PM, маркетинг клиента
---

# Доставлять лиды в CRM асинхронно через Transactional Outbox и Service Bus

## Context and Problem Statement

Форма на сайте сейчас синхронно вызывает REST API CRM клиента. CRM недоступна 2–4 раза в месяц
(обслуживание, 5–30 мин), в это время пользователи видят ошибку и лиды теряются (~40 лидов за прошлый
квартал по логам). Как принимать заявки надёжно, не завися от доступности CRM?

## Decision Drivers

* QA-сценарий AV-2: недоступность CRM не приводит к потере лидов и ошибкам для пользователя.
* QA-сценарий P-3: отправка формы p95 ≤ 500 мс.
* Команда знает EF Core и Azure Service Bus; бюджет на новые сервисы ≤ $50/мес ⚠️.

## Considered Options

* Синхронный вызов + Polly retry (как сейчас, улучшить)
* Transactional Outbox в Leads DB + Service Bus + фоновый доставщик
* Hangfire job из обработчика формы
* Отправка через n8n webhook

## Decision Outcome

Chosen option: «Transactional Outbox + Service Bus», because это единственный вариант, гарантирующий
сохранение лида атомарно с ответом пользователю и доставку at-least-once при любой длительности
недоступности CRM.

### Consequences

* Good, потому что пользователь получает 202 за ~100 мс независимо от CRM.
* Good, потому что повторная доставка управляема (DLQ, ручной replay).
* Bad, потому что появляется eventual consistency: лид в CRM через секунды–минуты.
* Bad, потому что CRM-адаптер обязан быть идемпотентным (дедуп по LeadId).
* Neutral: +1 Azure-ресурс (Service Bus Standard) в каждом окружении.

### Confirmation

* Архитектурный тест: контроллеры Integration API не зависят от `CrmClient` (урок 10).
* Chaos-тест на staging: CRM возвращает 503 в течение 30 мин → 0 потерянных лидов.
* Метрика: возраст самого старого сообщения outbox < 5 мин (алерт).

## Pros and Cons of the Options

### Синхронный вызов + Polly retry
* Good: просто, нет новой инфраструктуры.
* Bad: retry не переживёт 30-минутный простой; пользователь ждёт.

### Hangfire job
* Good: команда знает Hangfire.
* Bad: enqueue job и сохранение лида — не одна транзакция без доп. настроек ⚠️; хранилище Hangfire — ещё одна нагрузка на SQL.

### n8n webhook
* Good: маркетинг может менять маршрутизацию.
* Bad: новая платформа в эксплуатации ради одного сценария; надёжность доставки зависит от конфигурации очередей n8n.

## More Information

Пересмотреть, если CRM клиента предоставит собственную очередь/вебхук с гарантиями.
Связанные заметки: [[Transactional Outbox]], [[At-Least-Once Delivery]], [[Idempotency]].
```

Генератор следующего номера (маленький `dotnet` file-based скрипт ⚠️ .NET 10, или PowerShell):

```csharp
// new-adr.cs — dotnet run new-adr.cs "Use Azure Front Door as CDN"
var dir = Path.Combine("docs", "architecture", "adr");
var next = Directory.EnumerateFiles(dir, "????-*.md")
    .Select(f => int.TryParse(Path.GetFileName(f)[..4], out var n) ? n : 0)
    .DefaultIfEmpty(0).Max() + 1;
var title = args.Length > 0 ? args[0] : "Untitled decision";
var slug = string.Join('-', title.ToLowerInvariant().Split(' ', StringSplitOptions.RemoveEmptyEntries));
var path = Path.Combine(dir, $"{next:D4}-{slug}.md");
File.WriteAllText(path, $"""
    ---
    status: proposed
    date: {DateTime.UtcNow:yyyy-MM-dd}
    decision-makers:
    ---

    # {title}

    ## Context and Problem Statement

    ## Considered Options

    ## Decision Outcome

    ### Consequences

    ### Confirmation
    """);
Console.WriteLine($"Created {path}");
```

## Грабли

> [!warning] ADR после факта «для галочки»
> Написанный через месяц ADR без вариантов — просто описание. Ценность ADR — в **рассмотренных альтернативах** и drivers, это возможно только до или во время решения.

> [!warning] Редактирование принятых ADR
> Переписали ADR-0003 под новое решение — история потеряна. Новый ADR, старый — superseded со ссылкой.

> [!warning] ADR в Confluence, код в Git
> Разные места = рассинхрон. ADR рядом с кодом, публикация в Confluence — автоматически (если нужна клиенту).

> [!warning] Роман вместо ADR
> 10 страниц никто не прочтёт. Если не помещается в 2 страницы — это несколько решений или нужен отдельный design doc, на который ADR ссылается.

## 💡 Архитектор-угол

Первый ADR в любом проекте — **ADR-0001 «Record architecture decisions»**: он устанавливает правило. Дальше ADR — твой инструмент **делегирования**: лид команды пишет ADR, ты ревьюишь в PR. Так ты масштабируешься через людей и растишь будущих архитекторов. Для клиента ADR — доказательство профессионализма: через год, когда новый CTO спросит «почему Service Bus?», ответ уже есть.

## Самопроверка

> [!question]- Почему ADR нельзя переписывать после принятия?
> ADR — исторический журнал решений в их контексте. Переписывание стирает информацию о том, что знали и почему решили. Смена решения фиксируется новым ADR со ссылкой, старый получает статус superseded.

> [!question]- Зачем хранить отклонённые ADR?
> Чтобы не обсуждать повторно уже отвергнутые варианты и показать, какие аргументы были против. При изменении условий отклонённое решение можно пересмотреть осознанно.

> [!question]- Что даёт секция Confirmation в MADR 4?
> Связывает решение с проверкой его соблюдения: архитектурный тест, метрика, ревью. Без неё решение остаётся декларацией и тихо нарушается.

> [!question]- Какие решения не требуют ADR?
> Локальные, дешёвые для изменения: выбор утилитарной библиотеки, именование, внутренняя структура одной фичи. Критерий — стоимость отмены и масштаб влияния.

> [!question]- Сформулируй ADR в виде Y-statement.
> «In the context of отправки форм с сайта, facing нестабильной CRM клиента, we decided for Transactional Outbox + Service Bus and neglected синхронный retry и Hangfire, to achieve нулевой потери лидов и быстрого ответа, accepting eventual consistency и требование идемпотентности CRM-адаптера».

## Задание

- [ ] Создать `docs/architecture/adr/` с ADR-0001 «Record architecture decisions» и `README.md`-каталогом.
- [ ] Написать **ретроспективные** ADR для 2 уже принятых решений в системе (хостинг, CMS/headless) — честно восстановив альтернативы и drivers; статус `accepted`, дата — когда решение реально принималось (примерно).
- [ ] Написать 1 ADR со статусом `proposed` для улучшения, найденного в уроке 4 (например, outbox для интеграции).
- [ ] Договориться с командой: «изменение архитектуры без ADR в PR не мерджится» — добавить пункт в PR template.
