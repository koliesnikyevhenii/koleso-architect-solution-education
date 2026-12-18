> [!info] Цель карьеры (3–5 лет)
> **AI Solution Architect (.NET)** → AI Integration Architect → AI Automation Consultant
>
> Учимся **не «ИИ вообще»**, а строим компетенцию слоями: от встраивания LLM в .NET-приложения до проектирования enterprise AI-систем.
>
> ⚠️ Главная ошибка .NET-разработчиков сейчас — лезть в трансформеры, математику LLM и обучение моделей. Это интересно, но деньги ближайшие 5 лет — в **интеграции AI в бизнес**, а не в тренировке моделей.

> [!tip] Что изменилось на рынке (актуально на 2026)
> Стек .NET-AI стабилизировался вокруг нескольких вещей, которые надо знать обязательно:
> - **`Microsoft.Extensions.AI`** — единый абстрактный слой (`IChatClient`, `IEmbeddingGenerator`). Это фундамент, поверх которого теперь живёт всё остальное. Учить в первую очередь.
> - **Microsoft Agent Framework** — преемник, объединивший идеи **Semantic Kernel** и **AutoGen**. SK ещё жив и в продакшене, но новые проекты смотрят сюда.
> - **MCP (Model Context Protocol)** — стандарт подключения инструментов/данных к моделям. Есть официальный **C# SDK** (`ModelContextProtocol`), шаблон `dotnet new mcpserver`, публикация серверов в NuGet. Для .NET Lead это уже отдельный навык: протокол (JSON-RPC), транспорты (stdio / Streamable HTTP), OAuth 2.1, Native AOT и tool security → см. [[Этап 3 — MCP-трек (.NET Lead)]].
> - **Amazon Bedrock** — облако №1 для AI в Израиле (см. callout ниже): managed-доступ к Claude и др. моделям (**Converse API**), Knowledge Bases (managed RAG), Bedrock Agents и **AgentCore** (платформа для своих агентов). Сквозная линия по нему → [[Трек — Amazon Bedrock (.NET Solution Architect)]].
> - **Azure AI Foundry** (бывш. Azure AI Studio) — enterprise-хаб Microsoft: модели, деплой, оценка, observability. Учить как «второе облако».
> - **.NET Aspire** — оркестрация AI-приложений локально и в проде (модель + vector DB + сервисы в одном графе).
> - **Локальные / self-hosted LLM (Ollama, LM Studio)** — open-weight модели на своём железе для приватных и on-prem сценариев; подключаются через тот же `IChatClient` (OllamaSharp). Боковая линия → [[Трек — Local LLM (Ollama & LM Studio)]].
> - **n8n и workflow orchestration** — low-code оркестратор с AI Agent, MCP и Human-in-the-Loop; для AI Integration Architect важен не столько сам инструмент, сколько концепции за ним: Workflow Orchestration, Event-Driven Architecture, Durable Execution, Idempotency, HITL, AI Agent Orchestration. Боковая линия → [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n-курс]].
> - **Структурированные выводы (Structured Outputs)** и **function/tool calling** — must-have базовый навык.
>
> Принцип: учим **провайдер-агностично** через `Microsoft.Extensions.AI`, а конкретику (Anthropic Claude / AWS Bedrock / OpenAI / Azure OpenAI) подключаем как драйверы.

> [!important] Облако: AWS — приоритет №1 (рынок Израиля)
> На израильском рынке **AWS — самый распространённый стек**, заметно популярнее Azure. Поэтому в этом плане **AWS первичен, Azure вторичен** (но знать оба — большой плюс на собеседованиях).
> - **Amazon Bedrock** — основной способ запускать Claude и другие модели в проде на AWS. Managed, без обслуживания инфраструктуры.
> - **AWS AI-стек:** Bedrock + **Knowledge Bases** (managed RAG), **Bedrock Agents**, **OpenSearch Serverless** / **Aurora PostgreSQL + pgvector** (векторный поиск), **S3**, **Lambda**, **Step Functions**, **EventBridge**, **DynamoDB**, **CloudWatch**.
> - Azure-аналоги учим параллельно для кругозора: Azure OpenAI / AI Foundry / AI Search / Functions / Cosmos DB.

> [!important] Стратегия двух облаков — шире рынок
> Цель — **расширить рынок труда**: быть нанимаемым и в AWS-, и в Azure-командах. Поэтому учим **оба облака осознанно**, а не «AWS — всё, Azure — мельком».
> - **AWS — глубина (primary):** боевой стек компании, основной для прод-проектов и портфолио. Здесь идём вглубь.
> - **Azure AI — ширина (strong second):** учим до уровня «могу спроектировать и собрать то же самое». Ключевые сервисы-аналоги:
>
>   | Задача | AWS | Azure |
>   |---|---|---|
>   | Хаб моделей | Amazon Bedrock | **Azure AI Foundry** + **Azure OpenAI** |
>   | Managed RAG / поиск | Bedrock Knowledge Bases | **Azure AI Search** |
>   | Агенты | Bedrock Agents | **Azure AI Agent Service** / Microsoft Agent Framework |
>   | Векторное хранилище | OpenSearch / Aurora pgvector | **Azure AI Search** / Cosmos DB (vector) |
>   | Serverless / оркестрация | Lambda + Step Functions | **Azure Functions / Durable Functions** |
>   | События | EventBridge + SQS/SNS | **Service Bus** + Event Grid |
>   | NoSQL / state | DynamoDB | **Cosmos DB** |
>   | Хранилище | S3 | **Blob Storage** |
>   | Observability | CloudWatch | **Application Insights** |
> - **Сквозной приём:** учим **провайдер-агностично** через `Microsoft.Extensions.AI` — тогда смена облака = смена драйвера, а не переписывание логики. Это и есть навык AI Integration Architect.
> - **Портфолио:** один проект разверни **в обоих облаках** (или хотя бы опиши cross-cloud дизайн) — наглядное доказательство мультиоблачности на собеседовании.

> [!note] Claude (Anthropic) — твой основной инструмент
> Ты используешь **Claude как главный рабочий инструмент** и проходишь официальные курсы Anthropic (**Anthropic Academy / Claude courses**) — встроим это в план как сквозную линию.
> - **Модели (актуально на декабрь 2026):** семейство **Claude 5** — **Claude Fable 5.2** (`claude-fable-5-2`) — самая способная модель для самых тяжёлых задач; **Claude Opus 5.5** (`claude-opus-5-5`) — мощный основной; **Claude Sonnet 5.5** (`claude-sonnet-5-5`) — баланс цена/скорость/интеллект; **Claude Haiku 5.5** (`claude-haiku-5-5`) — быстрый и дешёвый. Модели обновляются часто — сверяй ID в Anthropic Docs перед кодом.
> - **.NET SDK:** официальный пакет **`Anthropic`** (NuGet) для прямого доступа к Claude API; пакет **`Anthropic.Bedrock`** (`AnthropicBedrockMantleClient`) — тот же Claude через AWS Bedrock. Через Bedrock ID моделей с префиксом `anthropic.` (точный ID смотри в консоли Bedrock).
> - **Ключевые навыки Claude:** tool use, **structured outputs**, **adaptive thinking / effort**, **prompt caching**, **MCP**, **agentic loop** и Managed Agents.
> - **Курсы:** проходи Anthropic Academy параллельно с этапами ниже; каждый изученный приём (caching, tool use, agents) сразу применяй в проекте этапа.

---

> [!info] Курсы программы вокруг AI-плана (обновлено 2026-12-18)
> Общий план и календарь — [[ROADMAP|роадмап репозитория]]. Оценка качества LLM-фич (Этапы 2, 4, 6) — [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]]; безопасность (Этап 5) — [[Security Architecture — курс/00 — Оглавление|Security Architecture]]; облако и сертификаты — [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS (SAA)]], [[Azure для архитектора — курс/00 — Оглавление|Azure]]; инструменты команды — [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]]. Азуровский экзамен теперь **AI-103** (AI-102 снят 2026-06-30).

# Этап 0. Усилить фундамент

**Длительность:** ~3–4 недели · **Цель:** свободно понимать современный AI-ландшафт и термины.

## Что изучить (теория)
| Тема | Что именно понять |
|---|---|
| LLM | Как работает inference на высоком уровне (без математики), почему модель «галлюцинирует» |
| Модели | Семейства: OpenAI GPT, Anthropic Claude, Google Gemini, Llama. Чем отличаются, когда что брать |
| Tokens | Что такое токен, как считается стоимость и лимиты |
| Context Window | Что влезает в контекст, чем опасно переполнение |
| Embeddings | Зачем нужны, что такое векторное представление текста |
| Function / Tool Calling | Как модель вызывает твой код |
| Structured Outputs | Как заставить модель вернуть строгий JSON по схеме |
| RAG | Идея «найти → подложить в контекст → ответить» |
| Agents | Чем агент отличается от обычного вызова LLM |
| MCP | Зачем стандартизировать подключение инструментов |
| Fine-tuning vs Prompting vs RAG | Когда что реально нужно (чаще всего — НЕ fine-tuning) |

## Практика
- [ ] Консольное приложение на C# (.NET 8/9) с `Microsoft.Extensions.AI` + один провайдер (OpenAI **или** Azure OpenAI).
- [ ] Простой чат в консоли (стриминг ответа).
- [ ] **Чат с памятью**: хранить историю сообщений, обрезать по лимиту контекста.

## Ресурсы
- **Anthropic Academy / Claude courses** (приоритет — ты их уже проходишь): основы Claude API, prompt engineering, tool use, agents.
- **Anthropic Docs** — модели, tool use, structured outputs, prompt caching, MCP.
- **AWS Skill Builder** — курсы по Amazon Bedrock и AWS AI-сервисам (план по Bedrock → [[Трек — Amazon Bedrock (.NET Solution Architect)]]).
- `Microsoft.Extensions.AI` — официальные доки и сэмплы (`dotnet/ai-samples` на GitHub).
- Microsoft Learn → «Generative AI for .NET developers» / AI Fundamentals (вторично).

> [!success] Definition of Done
> Ты читаешь любую AI-статью и понимаешь ~90% терминов, и у тебя в репо лежит работающий консольный чат с памятью.

---

## 📆 Подробный план по дням → [[Этап 0 — Фундамент]]

> [!info] Кратко (полный план по дням вынесен в отдельную заметку 2026-12-18)
> - **Что:** 20 уроков / ~4 недели, 1 урок = 1 день (Цель → Термины → Теория → Практика → Заметка). Нед. 1 — картина мира (LLM, модели, токены, контекст) + первый вызов из .NET; Нед. 2 — стриминг, чат с памятью, обрезка контекста, промпт-инжиниринг, Structured Outputs; Нед. 3 — концепции tools / embeddings / RAG / agents / MCP / fine-tuning; Нед. 4 — смена провайдера, prompt caching, capstone.
> - **Зачем:** общий словарь и ментальная модель, без которых Этапы 1–3 превращаются в копипаст.
> - **Часы:** ≈50 ч по разметке дней; в Roadmap заложено ≈38 ч (теоретические дни 1–2, 15–18 проходятся за 1–1.5 ч).
> - **Проект:** консольный `AiFoundations` — чат с памятью + structured outputs, репо `ai-foundations` с `README.md` и `GLOSSARY.md`.
> - **План по дням, стартовый сетап, чек-лист:** [[Этап 0 — Фундамент]].

---

# Этап 1. AI Developer (.NET)

**Длительность:** ~6–8 недель · **Цель:** уверенно встраивать LLM в .NET-приложения.

## Что изучить
### 1.1 Базовый слой — `Microsoft.Extensions.AI`
- `IChatClient`, `IEmbeddingGenerator`
- Middleware-пайплайн: логирование, кэширование, телеметрия, retry.
- Function invocation (`UseFunctionInvocation`) — автоматический tool calling.

### 1.2 Провайдеры (Claude + AWS — приоритет)
- **Anthropic Claude** (основной): пакет `Anthropic` (прямой API) и `Anthropic.Bedrock` (через AWS). Tool use, structured outputs, prompt caching, adaptive thinking/effort.
- **AWS Bedrock**: запуск Claude и др. моделей на основном облаке рынка. `AnthropicBedrockMantleClient` или **Converse API** (`AWSSDK.BedrockRuntime`), model ID / inference profile с префиксом `anthropic.`, регион обязателен. Глубина — Модуль 1 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]].
- **OpenAI / Azure OpenAI** (вторично): тот же паттерн вызова через `Microsoft.Extensions.AI` — учим, чтобы уметь подменять провайдера и работать с Azure-заказчиками.

### 1.3 Semantic Kernel / Microsoft Agent Framework (введение)
- Plugins (функции-инструменты), prompt templates, конфигурация.
- Чем SK отличается от голого `Microsoft.Extensions.AI` и когда он нужен.

### 1.4 Промпт-инжиниринг для разработчика
- System / user / few-shot.
- JSON-схемы и валидация ответа.
- Контроль галлюцинаций (grounding, «отвечай только из контекста»).

## Практика
**Проект 1 — AI-помощник по документации (зерно будущего RAG).**
- Вопрос-ответ по статической пачке текстов (.NET / Umbraco / внутренняя wiki).
- Пока без векторной БД — просто подкладываем релевантные куски в контекст.

**Проект 2 — AI-анализатор резюме.**
- Загрузка PDF → извлечение текста → `summary / strengths / weaknesses` **строго через Structured Outputs**.
- Веб-обёртка: минимальный API (ASP.NET Core Minimal API) + простой фронт.

> [!success] Definition of Done
> Умеешь: tool calling, structured outputs, стриминг, смену провайдера через конфиг. Два проекта в GitHub с README.

---

## 📆 Подробный план по дням → [[Этап 1 — AI Developer (.NET)]]

> [!info] Кратко (полный план по дням вынесен в отдельную заметку 2026-12-18)
> - **Что:** 35 уроков / 6–7 недель. Нед. 1 — middleware-пайплайн `IChatClient` (logging, cache, OpenTelemetry, resilience); Нед. 2 — tool calling, проектирование инструментов, Structured Outputs и валидация, промпт-инжиниринг (углубление Дня 10 Этапа 0); Нед. 3 — провайдеры: Claude напрямую, prompt caching, adaptive thinking, Claude через Bedrock, OpenAI/Azure, матрица провайдеров; Нед. 4 — Semantic Kernel / Agent Framework (обзор) + старт Проекта 1; Нед. 5–7 — Проекты 1 и 2, деплой, capstone.
> - **Зачем:** перестать «дёргать API» и начать инженерно встраивать LLM — пайплайн, устойчивость, типизированные ответы, смена провайдера конфигом.
> - **Часы:** ≈89 ч по разметке дней; в Roadmap заложено ≈70 ч (День 16 при прохождении Bedrock-трека — skim).
> - **Проекты:** Проект 1 — AI-помощник по документации; Проект 2 — AI-анализатор резюме (Minimal API + фронт). Оба — в портфолио.
> - **План по дням и чек-лист:** [[Этап 1 — AI Developer (.NET)]].

> [!tip] Боковой трек: Local LLM (Ollama & LM Studio)
> **Модуль 2** [[Трек — Local LLM (Ollama & LM Studio)|Local LLM-трека]] естественно ложится на Нед. 3 (провайдеры): добавь Ollama третьим провайдером за тем же `IChatClient` и сравни с Claude по tools и structured outputs. Модуль 1 (железо, квантизация, Ollama/LM Studio) — в любой момент после Этапа 0, Модуль 3 (приватный RAG, агенты офлайн) — с Этапом 2 / Этапом 3A, Модуль 4 (self-hosted в проде: шлюз, лимиты, мониторинг, TCO, ADR «облако vs гибрид») — с Этапами 4–5.

---

# Этап 2. RAG Engineer

**Длительность:** ~6–8 недель · **Цель:** строить надёжный поиск-по-знаниям. Одна из самых востребованных ролей.

## Что изучить
### 2.1 Векторные БД (AWS — приоритет)
- **Amazon Bedrock Knowledge Bases** — managed-RAG на AWS: ingestion + retrieval из коробки, под капотом векторное хранилище. Самый быстрый путь к прод-RAG на основном облаке.
- **Amazon OpenSearch Serverless** / **Aurora PostgreSQL + pgvector** — векторные бэкенды AWS для своего пайплайна.
- **Qdrant** — быстрый, удобный, хорош для self-hosted прод-RAG.
- **Elasticsearch Vector Search** — у тебя уже есть опыт ES → используй как преимущество.
- **Azure AI Search** (вторично) — enterprise-выбор Microsoft с гибридным поиском из коробки.

### 2.2 Embeddings и подготовка данных
- cosine similarity, размерность векторов.
- **Chunking**: по размеру, по структуре (заголовки/секции), overlap.
- Indexing, метаданные, фильтрация по метаданным.

### 2.3 RAG-пайплайн целиком
- **Ingestion**: загрузка → парсинг (PDF/DOCX/HTML) → chunking → embeddings → запись в индекс.
- **Retrieval**: top-k, фильтры, гибридный поиск (keyword + vector).
- **Reranking**: повышение качества выдачи (cross-encoder / сервисный reranker).
- **Citations**: ответ со ссылками на источник (критично для доверия бизнеса).
- **Оценка качества** (заглядывая вперёд): precision/recall ретривера, faithfulness ответа.

### 2.4 Продвинутый RAG (добавлено 2026-12-18, Неделя 6 плана по дням)
- **GraphRAG** — граф сущностей и связей как второй канал retrieval для multi-hop и агрегирующих вопросов.
- **Text-to-SQL / RAG по структурированным данным** — SQL как инструмент, семантический слой, безопасность запросов, роутинг «RAG / SQL / оба».
- **Свежесть индекса** — CDC / outbox → инкрементальный upsert/delete в vector-индексе, SLO свежести, blue/green переиндексация.
- **Ingestion документов и мультимодальность** — OCR / layout, Amazon Textract, Bedrock Data Automation, vision-модель как парсер.

## Практика
**Проект 3 — Чат по документации Umbraco.**
- Ingestion из PDF / DOCX / статей.
- Гибридный поиск + reranking + ответы с цитатами.
- Сравни два бэкенда (например pgvector vs Qdrant) и запиши выводы.

> [!success] Definition of Done
> Полный RAG-пайплайн с цитатами, который ты можешь объяснить по слоям, и понимание, где он «ломается» по качеству.

---

## 📆 Подробный план по дням → [[Этап 2 — RAG Engineer]]

> [!info] Кратко (полный план по дням вынесен в отдельную заметку 2026-12-18)
> - **Что:** 37 уроков / 7–8 недель. Нед. 1 — векторный поиск (Qdrant, pgvector, фильтры); Нед. 2 — парсинг, chunking, ingestion-пайплайн; Нед. 3 — retrieval: vector, BM25, hybrid, rerank, query transformation; Нед. 4 — grounded-генерация с цитатами, abstention, Bedrock Knowledge Bases, Azure AI Search; Нед. 5 — evaluation (метрики ретривера и ответа, golden set); **Нед. 6 (новое) — GraphRAG, text-to-SQL, CDC → свежесть vector-индекса, ingestion документов (OCR / Textract / Bedrock Data Automation)**; Нед. 7 — финиш Проекта 3.
> - **Зачем:** от «подложил текст в промпт» к инженерии качества поиска — одна из самых нанимаемых ролей и основа почти любого enterprise AI-решения.
> - **Часы:** ≈97 ч по разметке дней (было ≈86 ч + 4 новых урока ≈11 ч); в Roadmap заложено ≈83 ч (Дни 21–22 при прохождении Bedrock-трека — skim).
> - **Проект:** Проект 3 — «Чат по документации Umbraco»: hybrid + rerank + цитаты + eval, сравнение pgvector vs Qdrant.
> - **План по дням и чек-лист:** [[Этап 2 — RAG Engineer]].

---

# Этап 3. AI Agents

**Длительность:** ~8–10 недель (Блок A — MCP ~3 нед., Блок B — агенты ~5–7 нед.) · **Цель:** строить MCP-серверы/клиенты и агентов, multi-agent системы. Самое горячее направление 2026–2030.

> [!important] Порядок внутри этапа (скорректировано 2026-12)
> **Блок A — MCP-трек** идёт **первым** и может стартовать раньше остального этапа — сразу после Недели 2 Этапа 1 (tool calling). Ты уже используешь MCP в работе, отдача максимальная. Подробный план по дням: [[Этап 3 — MCP-трек (.NET Lead)]].
> **Блок B — агенты** (3.1, 3.3, Проект 4) использует сервер из Блока A как инструмент. Подробный план по дням (29 дней, ≈81 ч по разметке, в Roadmap ≈78 ч): [[Этап 3B — AI Agents]].

## Что изучить
### 3.1 Agent Patterns (Блок B)
Полный план по дням → [[Этап 3B — AI Agents]] (паттерны, Claude agentic loop и MEAI, context engineering, память, Microsoft Agent Framework 1.x, multi-agent, A2A, HITL, guardrails, трассировка, evals, стоимость).
- **ReAct** (reason + act), **Planning**, **Reflection**, **Tool use**.
- **Multi-Agent**: оркестратор + специализированные агенты, передача задач.
- Human-in-the-loop, контроль и аппрув действий.
- **Context engineering и память агента** (short-/long-term, векторная память, саммари), **A2A** (агент ↔ агент) vs MCP, **guardrails**, **трассировка, evals траектории и контроль стоимости** — добавлено 2026-12-18, см. [[Этап 3B — AI Agents]].

### 3.2 MCP (Model Context Protocol) — приоритет (Блок A, ~3 недели)
Полный план по дням → [[Этап 3 — MCP-трек (.NET Lead)]]. Темы:
1. **MCP Architecture** — host / client / server, capabilities, жизненный цикл сессии.
2. **JSON-RPC 2.0** — request / response / notification, ошибки протокола vs `isError` инструмента.
3. **Tools, Resources, Prompts** — model- / application- / user-controlled примитивы.
4. **Tool Discovery** — `tools/list`, `list_changed`, annotations, борьба с context bloat.
5. **stdio Transport** — первый сервер на C# (`ModelContextProtocol`), логи только в stderr.
6. **Dependency Injection** — tools как тонкие адаптеры над сервисами, lifetimes, тесты.
7. **MCP Inspector** — отладка без LLM, обязательный шаг DoD.
8. **Streamable HTTP Transport** — ASP.NET Core (`MapMcp`), сессии, stateless, `Origin`-проверка.
9. **OAuth 2.1 и MCP Authorization** — сервер = resource server, PRM (RFC 9728), PKCE, audience, запрет token passthrough.
10. **MCP Client на C#** — `McpClient` + `IChatClient` + `UseFunctionInvocation()`, allow-list tools.
11. **Native AOT** — мгновенный старт stdio-сервера, trimming, source-gen JSON, дистрибуция через NuGet / `dnx`.
12. **Prompt Injection и Tool Security** — tool poisoning, rug pull, confused deputy, «смертельная триада», чек-лист ревью.

### 3.3 Agent Frameworks (Блок B)
- **Claude agentic loop + tool use** (основной): своя петля «модель → вызов инструмента → результат → повтор» на пакете `Anthropic`; structured outputs и MCP как инструменты.
- **Amazon Bedrock Agents** — managed-агенты на AWS (action groups, knowledge bases) — «агент как конфиг».
- **Amazon Bedrock AgentCore** — платформа для **своего** агента на любом фреймворке: Runtime, Memory, Gateway (API/Lambda → MCP-tools), Identity, Observability. Прод-вариант для .NET-агентов на основном облаке → **Модуль 3 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]**.
- **Microsoft Agent Framework** — новый стандарт MS, наследник SK + AutoGen (вторично, для Azure-заказчиков).
- **Semantic Kernel Agents** (ещё в проде у многих).
- (Для кругозора) LangGraph / AutoGen — концепции, не обязательно .NET.

## Практика
**Проект 4 — «AI Team Lead» (multi-agent).**
- Вход: «Сделай техническое ТЗ по фиче X».
- Агенты: **Аналитик** → **Архитектор** → **QA** работают совместно через оркестратор.
- Каждый агент — со своими инструментами (например, поиск по RAG из Этапа 2 как MCP-tool).

> [!success] Definition of Done
> **Блок A:** собственный MCP-сервер, готовый для команды: stdio (Native AOT, NuGet) + Streamable HTTP с OAuth 2.1, проверен в Inspector, прошёл security-чек-лист, есть ADR.
> **Блок B:** multi-agent сценарий с оркестрацией, инструментами через MCP-клиент и human-approve на критичных шагах; есть трассировка, eval-отчёт и бюджет стоимости ([[Этап 3B — AI Agents]]).

> [!tip] Боковой трек: AI-Driven UI Engineering
> После Блока A можно пройти **Модуль 3** [[Трек — AI-Driven UI Engineering|UI-трека]] — Figma MCP и автоматизация design-to-code (фрейм → компонент + story + тест). Модуль 1 (CDD, Atomic Design, Design Tokens, Storybook) — в любой момент, Модуль 2 (Stitch, Relume, DESIGN.md) — после Этапа 1, Модуль 4 (visual regression + a11y в CI) — вместе с Этапом 6. Трек опциональный: он про рабочие проекты агентства, а не про основную линию к AI Solution Architect.

> [!tip] Курс: n8n и Workflow Orchestration (рекомендуется для Блока B)
> [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n-курс]] — 13 уроков: оркестрация, EDA, идемпотентность, durable execution, HITL, AI Agent node, multi-agent паттерны и MCP (n8n ↔ твой C#-сервер из Блока A), прод, выбор «n8n vs Step Functions / Durable Functions / Temporal / код». Уроки 1–8 можно начинать после Этапа 1, уроки 9–10 — вместе с Блоком B (human-approve из DoD Блока B), 11–12 — с Этапом 4.2. Итоговый проект Support Triage + ADR — в портфолио.

---

# Этап 4. AI Architecture

> [!abstract] Подробный план по дням → [[Этап 4 — AI Architecture]] (28 дней, ≈71 ч): слои и reference architectures, LLM gateway, routing, caching, оркестрация (Step Functions / EventBridge / Durable Functions / n8n), voice AI, fine-tune vs distill vs SLM, модель стоимости; Architecture Pack из трёх дизайнов — AI Contact Center, Enterprise RAG Platform, LLM Gateway.

**Длительность:** ~10–12 недель (по Roadmap — ≈6 недель при 10–12 ч/нед) · **Цель:** мыслить как архитектор AI-систем.

## Что изучить
### 4.1 Слои AI-системы
- **Prompt Layer** · **Retrieval Layer** · **Agent Layer** · **Integration Layer**.
- Где хранить состояние, где границы ответственности, где кэш.

### 4.2 Оркестрация и интеграция (AWS — приоритет)
- **AWS Lambda + Step Functions** — serverless-функции и оркестрация длительных AI-процессов.
- **Amazon EventBridge + SQS/SNS** — асинхронные, событийные AI-пайплайны (Event-Driven Architecture).
- **.NET Aspire** — связать модель + vector DB + сервисы в один граф, локально и в проде.
- (Вторично, Azure) **Azure Functions / Durable Functions**, **Service Bus** — те же паттерны на стеке Microsoft.
- **n8n** — low-code оркестратор: где он уместен, его границы durability и гибрид «n8n на краях + durable-ядро в коде» → уроки 11–12 [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n-курс]].

### 4.3 Cost Optimization (ключевой навык архитектора)
> Практика на Bedrock (pricing, caching, routing, batch, Provisioned Throughput, теги стоимости, дашборд) → **Модуль 4 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]**.
- Стоимость токенов, бюджеты на запрос.
- **Prompt caching**, **model routing** (дешёвая модель → дорогая по необходимости).
- Batching, ограничение контекста, кэш ответов/эмбеддингов.
- Где fine-tuning реально дешевле, чем длинный prompt (редко, но бывает).

## Практика
- Спроектировать **AI Contact Center**: диаграммы (C4), потоки данных, выбор моделей, оценка стоимости на 10k запросов/день, fallback-стратегии.

> [!success] Definition of Done
> Есть архитектурный пакет (C4 + ADR + оценка стоимости), который можно показать как артефакт собеседования/заказчику.

---

# Этап 5. AI Security

> [!abstract] Подробный план по дням → [[Этап 5 — AI Security]] (18 дней, ≈45 ч): OWASP LLM Top 10 2026, threat modeling, prompt injection и эксфильтрация, безопасность агентов/MCP, guardrails, PII, red teaming (promptfoo, PyRIT) с отчётом «было / стало»; governance — EU AI Act (сроки после Digital Omnibus), NIST AI RMF, ISO/IEC 42001, Amendment 13, AI-use policy команды, оценка вендоров.

**Длительность:** ~3–4 недели · **Цель:** уметь защищать AI-системы (большинство это игнорирует — твоё преимущество).

## Что изучить
- **OWASP Top 10 for LLM Applications** — как основа.
- **Prompt Injection** (прямой и косвенный, через данные/RAG-документы).
- **Jailbreak**, выход за рамки инструкций.
- **Data Leakage**, утечка system-промпта.
- **PII Detection** и редактирование (**Amazon Bedrock Guardrails** / **Amazon Comprehend** — приоритет; Azure AI Content Safety — вторично).
- **Secrets Management** (**AWS Secrets Manager** + IAM-роли; Key Vault + managed identity на Azure; никаких ключей в коде).
- Guardrails: input/output фильтрация, allow-list инструментов для агентов.
- **MCP / agent security** (база заложена в [[Этап 3 — MCP-трек (.NET Lead)#🗓 Неделя 3 — Безопасность и capstone|MCP-треке]]): tool poisoning, rug pull, confused deputy, token passthrough, excessive agency, «смертельная триада» (приватные данные + недоверенный контент + канал наружу); оценка **сторонних** MCP-серверов перед подключением в команде.

## Практика
- [ ] Провести атаку prompt injection на свои Проекты 1–4 (включая косвенную — через результаты MCP-tools).
- [ ] Прогнать свой и 2–3 сторонних MCP-сервера через `MCP security checklist`.
- [ ] Добавить защиту и записать «было / стало».

> [!success] Definition of Done
> Твои проекты выдерживают базовые атаки, и ты можешь провести threat-modeling AI-фичи.

---

# Этап 6. Enterprise AI

> [!abstract] Подробный план по дням → [[Этап 6 — Enterprise AI]] (28 дней, ≈72 ч): Bedrock в проде (квоты, IAM/SCP, VPC endpoints, KB, AgentCore), Azure-эквивалент + APIM AI gateway, IaC (Terraform / CDK) и CI/CD с eval- и red-team-gate, OTel GenAI + SLO, multi-tenant (квоты, chargeback, изоляция RAG), DR и fallback, rollout моделей, adoption и ROI; итог — Production Readiness Review.

**Длительность:** ~6–8 недель · **Цель:** довести решение до production-ready уровня.

## Что изучить
### 6.1 AWS AI Stack (приоритет)
- **Amazon Bedrock** (Converse, Guardrails) + **Knowledge Bases** + **Bedrock Agents / AgentCore** — модели, RAG, агенты (база — [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]]).
- **Amazon OpenSearch Serverless** / **Aurora pgvector**, **DynamoDB**, **S3**.
- **IAM** (роли/политики), VPC/private networking, квоты и лимиты Bedrock.

### 6.1-alt Azure AI Stack (вторично)
- **Azure AI Foundry**, **Azure OpenAI**, **Azure AI Search**, **Cosmos DB**, **Blob Storage**.
- RBAC, private endpoints, квоты и лимиты.

### 6.2 Observability
- **OpenTelemetry** + GenAI semantic conventions (трейсинг токенов/вызовов/инструментов).
- **AWS CloudWatch** (метрики, логи, дашборды) — основной мониторинг на AWS.
- (Вторично) **Azure Application Insights** — дашборды по латентности, стоимости, ошибкам.

### 6.3 Evaluation (must-have для зрелости)
- **`Microsoft.Extensions.AI.Evaluation`** — оценка прямо в .NET/тестах.
- **RAGAS** (faithfulness, answer/context relevancy), **Promptfoo**.
- Регресс-тесты на промпты и RAG (golden dataset).

## Практика
- Взять один из прошлых проектов и довести до **production-ready**: телеметрия + оценка качества в CI + бюджет на стоимость + деплой в **AWS** (primary; Azure — как cross-cloud вариант или ADR).

> [!success] Definition of Done
> Решение задеплоено, мониторится, имеет автоматическую оценку качества и понятную стоимость.

---

# Этап 7. AI Solution Architect (постоянно)

> [!abstract] Подробный план → [[Этап 7 — Solution Architect]] (8 недельных блоков, ≈43 ч + ~2 ч/нед постоянной практики): роль и стейкхолдеры, discovery и пресейл (RFP), оценка и roadmap, architecture governance, разбор кейсов, сертификации (AIF-C01 → SAA-C03 → AI-103 → AIP-C01 опц.), портфолио, интервью; список кат и недельный ритуал.

Здесь уже **не про код**, а про ценность.

- **Бизнес:** ROI AI-проектов, Discovery, сбор требований, оценка применимости AI.
- **Коммуникация / продажи:** как презентовать AI-решение заказчику, управлять ожиданиями (что AI НЕ может).
- **Архитектура как практика:** **C4 Model**, **ADR**, **Event Storming**.
- **Тренды:** держать руку на пульсе моделей и инструментов (1 час в неделю — обзор).

---

# 🎯 Портфолио для LinkedIn

К концу пути — минимум 5 публичных проектов с README и архитектурными диаграммами:

1. **AI Chat Assistant** (Этап 1) — tool calling + structured outputs.
2. **AI Resume Analyzer** (Этап 1) — PDF → структурированный анализ.
3. **RAG Search System** (Этап 2) — гибридный поиск + цитаты.
4. **Production MCP Server (.NET)** (Этап 3, Блок A) — stdio (AOT, NuGet) + HTTP с OAuth 2.1, security-модель, ADR.
5. **Multi-Agent Team** (Этап 3, Блок B) — оркестрация агентов поверх MCP-инструментов.
6. **Enterprise AI Platform** (Этапы 4/6) — AWS (Bedrock), observability, evaluation, cost control.

> [!tip] Привязка к реальной работе (твоё преимущество)
> Компания использует **AWS** — это сильный рычаг. Привязывай минимум один портфолио-проект (особенно RAG из Этапа 2 и Enterprise из Этапа 6) к **реальной задаче из рабочего домена**, даже в обезличенном/санитизированном виде.
> - «Построил RAG на Bedrock для [реальный кейс]» звучит на собеседовании в разы сильнее, чем клон туториала.
> - Тренируйся на **боевом стеке компании** (Bedrock, Knowledge Bases, OpenSearch/Aurora pgvector, Lambda/Step Functions) — так навык сразу прод-уровня.
> - ⚠️ Перед публикацией в GitHub/LinkedIn: убери внутренние данные, секреты, имена клиентов и проприетарную логику. Публикуй архитектуру и подход, а не код работодателя.

Позиционирование в LinkedIn по мере роста:
`Senior/Lead .NET Engineer` → `AI Integration Engineer (.NET)` → `AI Solution Architect (.NET)`.

---

# 📅 Режим обучения (1 / 2 / 3 часа в день)

Учитывая: .NET Lead + работа + семья + ребёнок. Гибко подстраивайся под день.

> [!important] Текущий темп программы — 10–12 ч/нед (обновлено 2026-12-18)
> Сейчас обучение идёт по роадмапу репозитория: **10–12 ч в неделю** (в среднем 11 ч, 12 учебных недель + 1 буферная в квартале). Режимы «1 / 2 / 3 часа в день» ниже остаются способом разложить эти часы по дням недели; оценки часов по этапам и календарь — в Roadmap.

## Если есть 1 час (минимум — не пропускать!)
- 20 мин теория (видео/доки) → 35 мин код → 5 мин заметка в Obsidian.

## Если есть 2 часа (базовый темп)
- 40 мин теория → 70 мин код → 10 мин заметки.

## Если есть 3 часа (сильный день / выходной)
- 45 мин теория → 120 мин проект/код → 15 мин заметки + рефлексия.

## Недельный ритм
| День | Фокус |
|---|---|
| Пн–Пт | Теория + код по текущему этапу |
| Сб | 2–3 ч — продвижение текущего проекта портфолио |
| Вс | Обзор новостей AI/архитектуры (1 ч) + ретроспектива недели |

> [!note] Темп и ожидания
> ~1 ч/день ≈ **300–350 часов/год**, ~2 ч/день ≈ **600–700 часов/год**.
> Весь маршрут (Этапы 0–6) реалистично занимает **~10–14 месяцев** при 1–2 ч/день. Этап 7 идёт параллельно и бесконечно.
> Главное — **не темп, а регулярность и проекты в GitHub**: именно артефакты, а не часы, делают тебя AI Integration / Solution Architect.

---

# ✅ Трекер прогресса
- [ ] [[Этап 0 — Фундамент|Этап 0 — Фундамент]]
- [ ] [[Этап 1 — AI Developer (.NET)|Этап 1 — AI Developer (.NET)]] · Проект 1, Проект 2
- [ ] [[Этап 2 — RAG Engineer|Этап 2 — RAG Engineer]] · Проект 3 (+ Нед. 6: GraphRAG, text-to-SQL, CDC, ingestion документов)
- [ ] Этап 3, Блок A — [[Этап 3 — MCP-трек (.NET Lead)|MCP-трек]] · production MCP-сервер (можно после Нед. 2 Этапа 1)
- [ ] Этап 3, Блок B — [[Этап 3B — AI Agents|AI Agents]] · Проект 4 (multi-agent поверх MCP)
- [ ] Сквозной [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]] · М1 Converse + tools (после Этапа 1) · М2 RAG (Этап 2) · М3 AgentCore (Этап 3B) · М4 стоимость (Этап 4)
- [ ] Опционально: [[Трек — AI-Driven UI Engineering|UI-трек]] · М1 UI-система (в любой момент) · М2 AI-генерация (после Этапа 1) · М3 Figma MCP / design-to-code (после Этапа 3A) · М4 visual regression + a11y (Этап 6)
- [ ] Опционально: [[Трек — Local LLM (Ollama & LM Studio)|Local LLM-трек]] · М1 железо + Ollama/LM Studio (после Этапа 0) · М2 .NET-интеграция (Этап 1 Нед. 3) · М3 приватный RAG/агенты (Этап 2 / 3A) · М4 self-hosted в проде + ADR (Этапы 4–5)
- [ ] Рекомендуется: [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n-курс]] · уроки 1–8 концепции (после Этапа 1) · 9–10 AI-агенты + MCP (Этап 3B) · 11–12 прод и выбор движка (Этап 4.2) · 13 проект Support Triage + ADR
- [ ] [[Этап 4 — AI Architecture|Этап 4 — AI Architecture]] · Architecture Pack: AI Contact Center, Enterprise RAG Platform, LLM Gateway (C4 + ADR + стоимость)
- [ ] [[Этап 5 — AI Security|Этап 5 — AI Security]] · threat model, red-team «было / стало», AI-use policy, карта регуляторики
- [ ] [[Этап 6 — Enterprise AI|Этап 6 — Enterprise AI]] · production-ready проект в AWS + Production Readiness Review + business case
- [ ] [[Этап 7 — Solution Architect|Этап 7 — Solution Architect]] · структурированная часть (8 блоков) + постоянная практика (кейсы, каты, сертификации)
