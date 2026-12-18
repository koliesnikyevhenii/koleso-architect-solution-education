[[09 — AI в n8n — AI Agent node|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — n8n в production]]

# Урок 10 — AI Agent Orchestration и MCP

> [!summary] Коротко
> Agent orchestration — как координировать **несколько LLM-шагов и агентов**: prompt chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer, agent-as-tool. В n8n это собирается из графа (детерминированная оркестрация) и из **AI Agent Tool / Call n8n Workflow Tool** (агент делегирует агенту). **MCP** соединяет n8n с остальным AI-миром в обе стороны: **MCP Client Tool** — агент n8n использует инструменты внешнего MCP-сервера (например, твоего C#-сервера из [[Этап 3 — MCP-трек (.NET Lead)|Этапа 3]]); **MCP Server Trigger** — workflow n8n становятся инструментами для Claude Code/Claude Desktop/других агентов; **instance-level MCP** — подключение к инстансу n8n целиком с выбором доступных workflow.

## Цель

Знать паттерны оркестрации агентов, собрать в лабе multi-agent сценарий с контролем и связать n8n с MCP в обе стороны.

## Термины

- **Prompt chaining** — последовательные LLM-шаги, выход одного — вход другого, с проверками между ними.
- **Routing** — классификатор направляет к специализированной цепочке/агенту.
- **Parallelization** — несколько LLM-вызовов параллельно (секции, голосование) + агрегация.
- **Orchestrator-workers** — агент-оркестратор разбивает задачу и делегирует агентам-исполнителям.
- **Evaluator-optimizer** — один генерирует, другой оценивает и возвращает на доработку.
- **Agent-as-tool** — агент, вызываемый другим агентом как инструмент (AI Agent Tool в n8n).
- **MCP Client Tool / MCP Server Trigger** — n8n как MCP-клиент / как MCP-сервер.

## Теория

### Паттерны и как они выглядят в n8n

| Паттерн | В n8n | Когда |
|---|---|---|
| Prompt chaining | Цепочка LLM Chain → If (проверка) → LLM Chain | Извлечь → проверить → сформулировать ответ |
| Routing | Text Classifier → Switch → разные sub-workflows | Триаж, разные типы запросов |
| Parallelization | Ветки с разными LLM-шагами → Merge → агрегирующий LLM | Проверка ответа на тон/факты/PII параллельно |
| Orchestrator-workers | AI Agent + несколько **AI Agent Tool** / Call Workflow Tool (специалисты) | Задача, которую заранее нельзя разбить |
| Evaluator-optimizer | Loop: LLM генерирует → LLM-судья оценивает → If score < X → снова (с лимитом) | Черновик ответа клиенту |
| Agent-as-tool | Agent → AI Agent Tool (своя модель, промпт, инструменты) | Изоляция контекста и инструментов специалиста |

### Детерминированная vs агентная оркестрация

```mermaid
flowchart TB
    subgraph D[Граф управляет — предпочтительно]
      C[Classifier] --> SW{Switch}
      SW --> B[Billing agent]
      SW --> T[Tech agent]
      SW --> H[Человек]
    end
    subgraph A[Агент управляет]
      O[Orchestrator agent] --> BA[Billing agent tool]
      O --> TA[Tech agent tool]
      O --> CT[Create ticket tool<br/>human review]
    end
```

Принцип **«граф снаружи, агенты внутри»**: высокоуровневый поток, ретраи, идемпотентность, HITL и аудит — в графе n8n; агентам — ограниченные подзадачи с минимальным набором инструментов. Так ты сохраняешь гарантии уроков 5–8 и получаешь гибкость там, где она нужна.

### Контроль multi-agent

- **Лимит итераций** у каждого агента; общий бюджет токенов/стоимости на execution.
- **Минимальные права**: специалист billing не видит tools tech-агента. Agent-as-tool изолирует контекст.
- **Human review** на инструментах с эффектами работает и во вложенных агентах.
- **Трассировка**: в execution видно, какой агент какой tool вызвал с какими параметрами — сохраняй ключевое в аудит.
- **Evals** на уровне всего сценария, а не только отдельных агентов.

### MCP: три направления

```mermaid
flowchart LR
    subgraph n8n
      AG[AI Agent] --> MC[MCP Client Tool]
      ST[MCP Server Trigger] --> WT[Tools: workflows]
      INST[Instance-level MCP<br/>выбранные workflows]
    end
    MC -->|Streamable HTTP + auth| CS[Твой C# MCP-сервер<br/>TicketApi tools]
    CC[Claude Code / Desktop /<br/>другой агент] -->|MCP| ST
    CC -->|MCP| INST
```

1. **n8n → MCP-сервер (MCP Client Tool).** Агент n8n получает инструменты внешнего сервера. Применение: твой MCP-сервер на C# поверх TicketApi из Этапа 3 Блока A — один и тот же набор tools для Claude Code и для агента n8n. Фильтруй, какие tools отдавать агенту (allow-list).
2. **Клиент → n8n (MCP Server Trigger).** Workflow с этим триггером и подключёнными tool-нодами становится MCP-сервером. Применение: «Claude Code, создай тикет в поддержке» → вызывает workflow n8n с идемпотентностью и HITL.
3. **Instance-level MCP.** Одно подключение к инстансу: MCP включается на уровне инстанса, затем **каждый workflow отдельно**; клиент получает только те права, что выданы при подключении (например, читать workflows, но не запускать). Tools охватывают управление workflows, агентами, data tables. Применение: Claude Code помогает **строить и отлаживать** workflows.

> Безопасность MCP — всё из урока 12 MCP-трека: аутентификация, минимальные права, tool poisoning, confused deputy, «смертельная триада» (недоверенный ввод + приватные данные + канал наружу). n8n-workflow, выставленный как MCP-tool, — это **публичный API**: валидация входа, идемпотентность, лимиты.

## Практика

1. **Routing + специалисты.** После Classify: Switch → `billing` → AI Agent «Billing specialist» (tools: read-only поиск по KB billing) пишет черновик ответа; `bug` → «Tech specialist» (tools: поиск похожих тикетов `GET /tickets?q=`). Ответ — structured: `{draftReply, suggestedActions[]}`.
2. **Evaluator-optimizer.** Черновик → LLM-судья (Haiku) со схемой `{score, issues[]}` → если `score < 0.8` и итерация < 2 → назад к специалисту с issues. Иначе → Approval (урок 8) → отправка.
3. **Orchestrator-workers (сравнение).** Сделай альтернативный вариант: один AI Agent «Support lead» с двумя AI Agent Tool (billing, tech) и Call Workflow Tool «Create ticket» (human review). Сравни на 20 тестовых письмах: точность, стоимость, время, предсказуемость.
4. **MCP Server Trigger.** Выстави sub-workflow Create ticket как MCP-tool; подключи к Claude Code (`claude mcp add --transport http ...` ⚠️ проверь синтаксис и способ аутентификации триггера). Попроси Claude Code создать тикет — сработали dedup и idempotency?
5. **MCP Client Tool.** Если есть C#-сервер из Этапа 3 — подключи его к Tech specialist вместо HTTP Request Tool.

## Грабли

> [!warning] Оркестратор-агент без лимитов
> Агенты зовут друг друга по кругу, контекст растёт, стоимость тоже. Лимит итераций, бюджет, таймаут workflow.

> [!warning] MCP-tool без идемпотентности
> Внешний агент склонен повторять вызовы при неясном ответе. Каждый MCP-tool с эффектом — с idempotency key (может предложить сам клиент — или вычисляй из параметров).

> [!warning] Instance-level MCP с полными правами
> Подключение, умеющее создавать и запускать любые workflow, = удалённое выполнение кода с твоими credentials. Минимальные права, отдельный инстанс/проект для экспериментов.

## 💡 Архитектор-угол

- Ключевая мысль для собеседования и заказчика: **оркестрация агентов — это та же workflow orchestration**, только часть шагов недетерминированна. Поэтому все гарантии (идемпотентность, durability, HITL, observability) проектируются так же — в графе вокруг агентов.
- MCP делает n8n **интеграционной шиной для AI**: workflows → tools для любых агентов компании. Это архитектурное решение уровня платформы — с каталогом tools, владельцами и правами.
- Сравни с Этапом 3 Блоком B плана: те же паттерны в коде (Claude agentic loop, Agent Framework, AgentCore). В ADR объясняй, почему часть — в n8n, часть — в коде.

## Самопроверка

> [!question]- Что значит «граф снаружи, агенты внутри»?
> Поток процесса, гарантии (ретраи, идемпотентность, HITL, аудит) задаются детерминированным графом, а агентам даются ограниченные подзадачи с минимальным набором инструментов.

> [!question]- Чем MCP Client Tool отличается от MCP Server Trigger?
> Client Tool — агент n8n использует инструменты внешнего MCP-сервера. Server Trigger — workflow n8n выставляются как инструменты для внешних MCP-клиентов.

> [!question]- Какие ограничения есть у instance-level MCP?
> Включается на уровне инстанса и затем для каждого workflow отдельно; права клиента ограничены тем, что выдано при подключении.

> [!question]- Когда orchestrator-workers лучше routing?
> Когда задачу нельзя заранее разложить на известные категории и подзадачи зависят от входа; ценой предсказуемости и стоимости.

## Задание

Раздел ADR «Оркестрация агентов и MCP»: выбранный паттерн и результаты сравнения (точность/стоимость/время), лимиты, какие workflows выставлены как MCP-tools, кому и с какими правами.
