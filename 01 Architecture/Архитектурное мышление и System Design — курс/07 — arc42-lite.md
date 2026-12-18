[[06 — ADR — Architecture Decision Records|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Trade-off analysis]]

# Урок 7 — arc42-lite

> [!summary] Коротко
> **arc42** — шаблон архитектурной документации из 12 разделов (Starke & Hruschka). Полный arc42 для агентского проекта — перебор: его не напишут и не будут поддерживать. **arc42-lite** — 6–7 разделов, один Markdown-файл на 3–6 страниц, который **собирает** то, что ты уже сделал (цели, QA-сценарии, C4, ADR, риски), и отвечает новичку, security-аудитору и клиенту на вопрос «как устроена система и почему». Принцип: **документируй решения и контекст, а не то, что видно в коде**.

## Цель

Знать 12 разделов arc42, выбрать минимальный поддерживаемый поднабор, собрать `arc42.md` для лаборатории из уже готовых артефактов и настроить процесс, при котором документация не умирает.

## Термины

- **arc42** — шаблон (arc42.org), свободная лицензия, есть «Lean»-подход и примеры.
- **Building block view** — статическая декомпозиция (≈ C4 Container/Component).
- **Runtime view** — важные сценарии в динамике (sequence diagrams).
- **Deployment view** — инфраструктура (≈ C4 Deployment).
- **Crosscutting concepts** — сквозные решения: логирование, безопасность, кэш, обработка ошибок, i18n.
- **Docs-as-code** — документация в Git рядом с кодом, ревью через PR, публикация автоматически.
- **Living documentation** — документация, часть которой генерируется/проверяется из кода.

## Теория

### 12 разделов arc42 и что берём в lite

| # | Раздел arc42 | В lite? | Откуда берётся |
|---|---|---|---|
| 1 | Introduction and Goals (требования, качества, стейкхолдеры) | ✅ | Урок 1 + топ-5 QA из урока 2 |
| 2 | Architecture Constraints | ✅ | Ограничения: Azure, .NET, Umbraco-версия, бюджет, регуляторика |
| 3 | Context and Scope | ✅ | C4 Context (урок 5) + внешние интерфейсы |
| 4 | Solution Strategy | ✅ | 5–10 ключевых решений одной строкой со ссылками на ADR |
| 5 | Building Block View | ✅ | C4 Container (+ Component для сложного контейнера) |
| 6 | Runtime View | ✅ (2–3 сценария) | Sequence для критичных сценариев |
| 7 | Deployment View | ✅ | C4 Deployment / схема Azure |
| 8 | Crosscutting Concepts | ✅ (кратко) | Логирование, секреты, кэш, auth, ошибки |
| 9 | Architecture Decisions | 🔗 ссылка | Каталог ADR (урок 6) |
| 10 | Quality Requirements | 🔗 ссылка | `quality-scenarios.md` (урок 2) |
| 11 | Risks and Technical Debt | ✅ | Таблица рисков |
| 12 | Glossary | ✅ (кратко) | Доменные термины клиента |

```mermaid
flowchart LR
    G[1 Цели + стейкхолдеры] --> S[4 Solution strategy]
    C[2 Ограничения] --> S
    CTX[3 Context] --> BB[5 Building blocks]
    S --> BB
    BB --> RT[6 Runtime]
    BB --> DP[7 Deployment]
    S --> X[8 Crosscutting]
    S -. ссылки .-> ADR[9 ADR каталог]
    G -. ссылки .-> QA[10 QA-сценарии]
    BB --> R[11 Риски и долг]
```

### Что делает документацию живой

1. **Короткая** — 3–6 страниц. Каждый раздел — «что нельзя узнать из кода за 5 минут».
2. **Рядом с кодом** — `docs/architecture/arc42.md`, изменения через PR.
3. **Ссылки вместо копий** — диаграммы из `workspace.dsl`, решения — ссылки на ADR, сценарии — ссылка на файл.
4. **Владелец** — архитектор/лид проекта; пункт «обновить arc42, если изменились контейнеры/интеграции» в Definition of Done.
5. **Ревизия** — раз в квартал или при крупном релизе, с датой «last reviewed» в начале.
6. **Публикация** — если клиент живёт в Confluence, синхронизация из репозитория (docs-to-confluence), а не ручная копия.

### Solution Strategy — самый ценный раздел

Если читатель прочитает только один раздел — пусть это будет он. Формат: короткая таблица «цель/QA → подход → ADR».

| Цель / QA | Подход | ADR |
|---|---|---|
| Пиковые кампании ×30 | Front Door кэширует анонимные страницы, origin масштабируется по CPU | ADR-0002 |
| Заявки не теряются | Outbox + Service Bus, идемпотентный CRM-адаптер | ADR-0003 |
| Редакторы без разработчика | Block List/Grid с набором блоков, preview | ADR-0004 |
| Релиз без даунтайма | Deployment slots + swap, миграции backward-compatible | ADR-0005 |

## Практика

Скелет `docs/architecture/arc42.md` (заполнить для своей системы; пример — заполненные строки для ClientSite):

```markdown
# ClientSite — архитектура (arc42-lite)
> Last reviewed: 2026-12-18 · Owner: <архитектор> · Диаграммы: workspace.dsl · Решения: adr/README.md

## 1. Цели и стейкхолдеры
Корпоративный сайт + лидогенерация для <клиент>. Топ-качества: availability в кампании,
modifiability для маркетинга, security (PT ежегодно), cost.
Стейкхолдеры → 00-role-and-stakeholders.md. QA-сценарии → quality-scenarios.md.

## 2. Ограничения
- Azure (West Europe), App Service; .NET 8 LTS; Umbraco 13 LTS ⚠️ (план миграции на актуальную LTS — ADR-0007)
- Данные лидов — PII: хранение ≤ 24 мес, доступ только IT клиента
- Бюджет хостинга ≤ $X/мес ⚠️

## 3. Контекст
![[context.png]]  ← экспорт из Structurizr, или ссылка на view "Context"
| Внешняя система | Интерфейс | Направление | Владелец |
|---|---|---|---|
| CRM клиента | REST, API key | out | IT клиента |
| Entra ID | OIDC | out | IT клиента |

## 4. Solution strategy
(таблица цель → подход → ADR)

## 5. Building blocks
View "Containers". Integration API: Leads, CrmAdapter, OutboxProcessor (Component view).

## 6. Runtime — ключевые сценарии
### 6.1 Отправка заявки
(sequence: Browser → Front Door → Nuxt → Integration API → Leads DB(+outbox) → 202 → OutboxProcessor → Service Bus → CrmAdapter → CRM)
### 6.2 Публикация контента и инвалидация кэша

## 7. Deployment
Prod: 2× App Service plan P1v3 ⚠️ (web+cms, api), slots staging/production, Azure SQL S-tier/vCore, Front Door Standard ⚠️.

## 8. Сквозные концепции
- Логирование: Serilog → OpenTelemetry → Application Insights; correlation id через W3C traceparent
- Секреты: Key Vault + Managed Identity, без секретов в appsettings
- Кэш: Front Door (анонимные) → output cache → HybridCache для данных
- Ошибки: ProblemDetails (RFC 9457), без stack trace наружу

## 11. Риски и технический долг
| Риск/долг | Вероятность | Влияние | Митигация | Срок |
|---|---|---|---|---|
| Umbraco 13 выходит из поддержки ⚠️ | H | M | Миграция по ADR-0007 | Q2 |
| Нет нагрузочного теста перед кампаниями | M | H | k6 в pipeline перед релизом кампании | Q1 |

## 12. Глоссарий
| Термин | Значение |
|---|---|
| Лид | Заявка с формы, уходит в CRM |
```

Runtime-сценарий как mermaid прямо в arc42:

```mermaid
sequenceDiagram
    participant B as Browser
    participant FD as Front Door
    participant W as Nuxt (Web)
    participant API as Integration API
    participant DB as Leads DB
    participant OP as OutboxProcessor
    participant SB as Service Bus
    participant CRM as CRM клиента
    B->>FD: POST /api/v1/leads (Idempotency-Key)
    FD->>API: forward (без кэша)
    API->>DB: INSERT lead + outbox (1 транзакция)
    API-->>B: 202 Accepted + statusUrl
    OP->>DB: SELECT pending outbox
    OP->>SB: publish LeadSubmitted
    SB->>API: CrmAdapter consumes
    API->>CRM: upsert lead (dedup по LeadId)
```

## Грабли

> [!warning] Полный arc42 «по шаблону»
> 12 разделов, половина — «TBD». Пустой раздел хуже отсутствующего: он учит не доверять документу. Лучше 6 заполненных.

> [!warning] Копировать код в документацию
> Списки классов, схемы таблиц, конфиги — устаревают через неделю. В документе — решения, контекст и ссылки.

> [!warning] Документация без даты ревизии
> Читатель не знает, можно ли ей верить. «Last reviewed» в шапке — минимальная защита.

> [!warning] Документ для архитектора, а не для читателя
> Пиши для трёх персон: новичок в команде (разделы 1, 3, 5), security/IT клиента (3, 7, 8), следующий архитектор (4, 9, 11).

## 💡 Архитектор-угол

arc42-lite — **продаваемый артефакт** агентства: «каждый проект сдаётся с архитектурным паспортом» — аргумент на тендере и снижение стоимости передачи проекта (клиенту или другой команде). Сделай шаблон стандартом агентства, а заполнение раздела 11 (риски) — обязательным перед каждым крупным релизом: это превращает документ в инструмент управления, а не в архив.

## Самопроверка

> [!question]- Какие разделы arc42 нельзя выбрасывать даже в lite-версии?
> Цели/стейкхолдеры, ограничения, контекст, solution strategy, building blocks, риски. Решения и качества можно вынести в отдельные файлы (ADR, сценарии) и сослаться.

> [!question]- Чем Solution Strategy отличается от раздела Architecture Decisions?
> Strategy — краткий обзор ключевых подходов и того, как они достигают целей (одна строка на подход). Decisions — подробные ADR с вариантами и последствиями. Strategy ссылается на ADR.

> [!question]- Как не дать документации устареть?
> Docs-as-code в репозитории, ссылки вместо копий, генерация диаграмм из модели, пункт в Definition of Done, владелец и дата последнего ревью, плановые ревизии.

> [!question]- Что писать в Crosscutting Concepts?
> Решения, которые действуют во многих частях системы: логирование и трассировка, аутентификация/авторизация, обработка ошибок, секреты, кэширование, i18n, обработка PII.

## Задание

- [ ] Собрать `docs/architecture/arc42.md` для своей системы по скелету: разделы 1–8, 11, 12 заполнены, 9–10 — ссылками.
- [ ] Добавить 2 runtime-сценария (mermaid sequence): самый важный бизнес-поток и публикация контента/инвалидация кэша.
- [ ] Заполнить таблицу рисков минимум 5 строками с вероятностью, влиянием и митигацией.
- [ ] Дать прочитать arc42 новичку (или коллеге из другого проекта) и записать 3 вопроса, на которые документ не ответил — дописать.
