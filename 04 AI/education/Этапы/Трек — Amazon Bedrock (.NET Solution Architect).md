[[AI Education Plan|← К общему плану]] · Связано: [[Этап 3 — MCP-трек (.NET Lead)]]

# Трек: Amazon Bedrock для .NET Solution Architect / AI Integrator

**Длительность:** ~4 недели (20 дней по 2–3 ч), разбито на 4 модуля · **Цель:** уметь спроектировать, собрать и посчитать по деньгам AI-решение на Bedrock из .NET — от одного вызова модели до агентов в проде.

> [!info] Почему отдельный трек
> AWS — облако №1 на рынке Израиля и боевой стек компании. В основном плане Bedrock раскидан по этапам по одному дню; здесь он собран в **сквозную линию** с глубиной, нужной архитектору: **Converse API, Tool Calling, RAG (Knowledge Bases), AgentCore, стоимость inference**.

> [!important] Когда проходить — модули привязаны к этапам
> | Модуль | Тема | Дни | Когда | Заменяет / углубляет в плане |
> |---|---|---|---|---|
> | 1 | Converse API + Tool Calling | 1–6 | после Нед. 3 Этапа 1 | Этап 1, День 16 «Claude через Bedrock» |
> | 2 | RAG на Bedrock (Knowledge Bases) | 7–11 | Нед. 4 Этапа 2 | Этап 2, Дни 21–22 |
> | 3 | Агенты: Bedrock Agents → AgentCore | 12–16 | Этап 3, Блок B (после MCP-трека) | Этап 3, п. 3.3 |
> | 4 | Стоимость inference | 17–20 | Этап 4, п. 4.3 | Этап 4, Cost Optimization |
>
> Можно пройти и подряд за месяц, если на работе нужен Bedrock прямо сейчас.

> [!warning] Проверяй актуальность
> Bedrock очень быстро меняется: новые модели, регионы, цены, сервисы AgentCore и имена пакетов AWS SDK. Перед каждым днём сверяйся с **docs.aws.amazon.com/bedrock**, **aws.amazon.com/bedrock/pricing** и примерами **AWS SDK for .NET**. Код ниже — ориентир, не копипаст. Цены в заметки записывай с датой.

## Подготовка (один раз, ~1 ч)
- Личный AWS-аккаунт или sandbox от компании (**не** прод). Включи **AWS Budgets** с алертом (например $20/мес) **до** первого вызова.
- IAM: отдельный пользователь/роль с минимальными правами на Bedrock; локально — `aws configure sso` или профиль. Никаких ключей в `appsettings.json`.
- Регион с нужными моделями (Claude, Titan/Cohere embeddings); в консоли Bedrock проверь доступ к моделям.
- NuGet: `AWSSDK.BedrockRuntime` (Converse), `AWSSDK.BedrockAgentRuntime` (Knowledge Bases, Agents), `AWSSDK.Bedrock` (control plane), адаптер `Microsoft.Extensions.AI` для Bedrock (`AWSSDK.Extensions.Bedrock.MEAI` — проверь актуальное имя пакета), `Anthropic.Bedrock` (уже знаком по Этапу 1).

---

## 📆 План по дням

### 🗓 Модуль 1 — Converse API и Tool Calling (Дни 1–6)

#### День 1 — Карта Bedrock для архитектора ⏱️ 2 ч
- **Цель:** понимать, из чего состоит Bedrock и что выбирать.
- **Термины:** foundation model, model access, model ID vs **inference profile** (cross-region / global inference), `InvokeModel` vs **`Converse`**, runtime vs control plane, квоты (RPM/TPM), IAM-политики (`bedrock:InvokeModel*`), VPC endpoint (PrivateLink), Bedrock Marketplace.
- **Теория (60 мин):** обзор Bedrock в доках + страница inference profiles. Ключевая идея: `InvokeModel` = родной JSON каждой модели, **`Converse` = единый формат для всех моделей** (как `IChatClient`, только на стороне AWS).
- **Практика (45 мин):** в консоли — Playground с Claude; посмотри квоты своего аккаунта в Service Quotas; найди ID inference profile для Claude в своём регионе.
- **Заметка:** `Bedrock map.md` — таблица «сервис / зачем / Azure-аналог».
- 💡 **Lead-угол:** три способа вызывать Claude из .NET — `Anthropic.Bedrock` (полные фичи Claude), `AWSSDK.BedrockRuntime` Converse (любая модель, единый API), MEAI-адаптер (провайдер-агностично). Выбор — это ADR, а не вкусовщина.

#### День 2 — Converse API из .NET ⏱️ 3 ч
- **Цель:** первый вызов через Converse и понимание ответа.
- **Термины:** `AmazonBedrockRuntimeClient`, `ConverseRequest` (`ModelId`, `Messages`, `System`, `InferenceConfig`), `ContentBlock`, `ConversationRole`, `StopReason`, `Usage` (input/output/cache tokens), `Metrics.LatencyMs`, `additionalModelRequestFields`.
- **Практика (150 мин):**
  ```csharp
  var client = new AmazonBedrockRuntimeClient(RegionEndpoint.EUCentral1);
  var response = await client.ConverseAsync(new ConverseRequest
  {
      ModelId = modelOrInferenceProfileId, // из конфига, не хардкод
      System = [new SystemContentBlock { Text = "You are a concise .NET assistant." }],
      Messages = [new Message { Role = ConversationRole.User,
                                Content = [new ContentBlock { Text = "Explain IHostedService in 3 lines" }] }],
      InferenceConfig = new InferenceConfiguration { MaxTokens = 512, Temperature = 0.2f }
  });
  Console.WriteLine(response.Output.Message.Content[0].Text);
  Console.WriteLine($"{response.Usage.InputTokens} in / {response.Usage.OutputTokens} out, {response.StopReason}");
  ```
  Сделай чат с историей (`Messages` копится), логируй usage на каждый ход. Обработай `ThrottlingException` (retry с backoff).
- **Заметка:** `Bedrock Converse.md` — структура запроса/ответа, ошибки, ретраи.

#### День 3 — Streaming и Converse через `Microsoft.Extensions.AI` ⏱️ 2–3 ч
- **Цель:** стриминг и подключение Bedrock к уже знакомому MEAI-пайплайну.
- **Термины:** `ConverseStreamAsync`, события потока (`contentBlockDelta`, `messageStop`, `metadata` с usage), `IChatClient` поверх Bedrock (`AsIChatClient(...)`), middleware (логирование, кэш, OpenTelemetry) из Этапа 1.
- **Практика (150 мин):** стриминг в консоль через нативный API → тот же чат через MEAI-адаптер с твоими middleware из Этапа 1. Сравни: что теряется в абстракции (cache points, guardrails, `additionalModelRequestFields`).
- **Заметка:** `Bedrock + MEAI.md` — когда абстракция, когда нативный API.
- 💡 **Lead-угол:** правило команды — бизнес-код зависит от `IChatClient`, Bedrock-специфику (кэш, guardrails) прячем в адаптер/middleware.

#### День 4 — Tool Calling в Converse (руками) ⏱️ 3 ч
- **Цель:** понимать tool use на уровне протокола Bedrock.
- **Термины:** `ToolConfiguration`, `ToolSpecification` (`Name`, `Description`, `InputSchema` JSON Schema), `ToolChoice` (auto / any / конкретный tool), `StopReason == tool_use`, `ToolUseBlock` (`ToolUseId`, `Input`), `ToolResultBlock` (`Status = error`), agentic loop.
- **Практика (150 мин):** 2 инструмента (`GetOrderStatus`, `GetWeather`) → цикл: запрос → `tool_use` → вызов C#-метода → `ToolResultBlock` с тем же `ToolUseId` → снова Converse, пока не `end_turn`. Ограничь число итераций. Верни ошибку инструмента со статусом `error` и посмотри, как модель реагирует.
- **Заметка:** `Bedrock tool calling.md` — диаграмма цикла + грабли (id, документ-JSON, лимит итераций).
- 💡 **Совет:** это ровно тот же цикл, что в MCP и в Этапе 1 — только формат Bedrock. После этого дня `UseFunctionInvocation()` перестаёт быть магией.

#### День 5 — Tool Calling через MEAI + MCP + Structured Output ⏱️ 2–3 ч
- **Цель:** прод-подход к инструментам на Bedrock.
- **Термины:** `AIFunctionFactory.Create`, `UseFunctionInvocation()`, MCP-tools как `AIFunction` (из [[Этап 3 — MCP-трек (.NET Lead)#День 11 — MCP Client на C# ⏱️ 3 ч|MCP-трека]]), structured output через forced tool (`ToolChoice` = конкретный tool с JSON-схемой ответа).
- **Практика (120 мин):** переведи День 4 на MEAI. Подключи tools своего MCP-сервера (если трек MCP пройден). Получи строгий JSON (анализ тикета → `{severity, area, summary}`) через forced tool.
- **Заметка:** дополни `Bedrock tool calling.md`.

#### День 6 (выходной) — Guardrails, документы и мини-проект ⏱️ 2–3 ч
- **Цель:** собрать модуль в один рабочий сервис.
- **Термины:** **Bedrock Guardrails** (content filters, denied topics, PII redaction, contextual grounding), `GuardrailConfig` в Converse, `ApplyGuardrail` API, document / image content blocks.
- **Практика:** Minimal API «AI-ассистент по тикетам»: загрузка PDF/DOCX как document block → анализ → tools → guardrail с PII-маскированием. Логи usage + стоимость запроса (пригодится в Модуле 4).
- **Заметка:** `Bedrock Guardrails.md`.

> [!success] Чек-лист Модуля 1
> - [ ] Converse (обычный + стрим), usage/latency в логах, ретраи на throttling
> - [ ] Bedrock за `IChatClient` с middleware из Этапа 1
> - [ ] Tool calling руками и через MEAI, structured output через forced tool
> - [ ] Guardrails + документы, мини-сервис собран

### 🗓 Модуль 2 — RAG на Bedrock (Дни 7–11)

#### День 7 — Архитектура Knowledge Bases ⏱️ 2–3 ч
- **Цель:** понимать каждое решение внутри managed-RAG.
- **Термины:** Knowledge Base, data source (S3, web crawler, Confluence, SharePoint…), parsing (default / FM-parser / Bedrock Data Automation), chunking (fixed, hierarchical, semantic, none, custom через Lambda), embedding-модели (Titan Text Embeddings v2, Cohere Embed), **vector store** (OpenSearch Serverless, Aurora PostgreSQL pgvector, **S3 Vectors**, Pinecone…), metadata-файлы.
- **Теория (60 мин):** доки Knowledge Bases. Сопоставь с тем, что ты руками строил в Этапе 2, Недели 1–3 — это те же шаги, только managed.
- **Практика (60 мин):** создай KB на корпусе из Этапа 2 (документация Umbraco), S3 + Titan v2 + самый дешёвый подходящий vector store.
- **Заметка:** `Bedrock KB architecture.md` — таблица решений: chunking / embeddings / vector store и почему.
- 💡 **Lead-угол:** выбор vector store — главный драйвер стоимости KB (у некоторых бэкендов есть минимальный почасовой платёж даже без трафика). Проверь цены до создания.

#### День 8 — `Retrieve` и `RetrieveAndGenerate` из .NET ⏱️ 3 ч
- **Цель:** вызывать KB из кода и понимать разницу API.
- **Термины:** `AmazonBedrockAgentRuntimeClient`, `RetrieveAsync` (только чанки + score), `RetrieveAndGenerateAsync` (чанки + ответ + citations), `numberOfResults`, metadata filters, hybrid search, reranking-модель, session для многоходового диалога.
- **Практика (150 мин):** оба вызова на одном вопросе; выведи цитаты с источниками; добавь фильтр по метаданным (например `version = 13`); включи hybrid search и reranking — сравни топ-5.
- **Заметка:** `Bedrock KB API.md`.

#### День 9 — Гибрид: `Retrieve` + своя генерация через Converse ⏱️ 2–3 ч
- **Цель:** держать промпт и стоимость под контролем.
- **Термины:** retrieve-then-generate, свой grounding-промпт, цитаты своими руками, query rewriting / decomposition, KB как tool агента.
- **Практика (150 мин):** `Retrieve` → собрать контекст → Converse (через `IChatClient`) с промптом и цитатами из Этапа 2. Сравни качество и цену с `RetrieveAndGenerate`. Оформи KB-поиск как tool (пригодится агентам в Модуле 3).
- **Заметка:** `Managed vs hybrid RAG on Bedrock.md`.
- 💡 **Lead-угол:** `RetrieveAndGenerate` — быстрый старт, «Retrieve + свой Converse» — контроль. В прод-системах чаще выигрывает второй.

#### День 10 — Ingestion как часть системы ⏱️ 2–3 ч
- **Цель:** KB как управляемая инфраструктура, а не «нажал Sync в консоли».
- **Термины:** `StartIngestionJob`, инкрементальная синхронизация, удаление документов, триггер по S3-событию (EventBridge → Lambda), **AWS CDK на C#** (IaC для KB), окружения dev/stage/prod.
- **Практика (150 мин):** опиши KB + data source в CDK (C#); сделай Lambda/скрипт на .NET, который запускает ingestion при загрузке файла в S3; проверь, что удалённый документ исчезает из выдачи.
- **Заметка:** `Bedrock KB ingestion & IaC.md`.

#### День 11 (выходной) — Качество и цена RAG ⏱️ 2–3 ч
- **Цель:** измерить, а не «вроде работает».
- **Термины:** Bedrock Evaluations (RAG evaluation, LLM-as-a-judge: correctness, faithfulness, citation precision), golden dataset из Этапа 2, стоимость одного ответа (embeddings запроса + vector store + reranker + генерация).
- **Практика:** прогон golden set через `RetrieveAndGenerate` и через гибрид из Дня 9; таблица качество × цена × латентность. Обнови `Managed vs DIY RAG.md` из Этапа 2.
- **Заметка:** `Bedrock RAG eval.md`.

> [!success] Чек-лист Модуля 2
> - [ ] KB создана осознанно (chunking / embeddings / vector store обоснованы)
> - [ ] `Retrieve` и `RetrieveAndGenerate` из .NET, фильтры, hybrid, rerank
> - [ ] Гибрид Retrieve + Converse, KB как tool
> - [ ] Ingestion автоматизирован, KB в CDK
> - [ ] Качество и цена измерены на golden set

### 🗓 Модуль 3 — Агенты: Bedrock Agents → AgentCore (Дни 12–16)

#### День 12 — Ландшафт агентов на AWS ⏱️ 2 ч
- **Цель:** выбирать между managed-агентом, AgentCore и своим циклом.
- **Термины:** **Bedrock Agents** (конфигурируемый managed-агент: instructions, action groups на Lambda/OpenAPI, KB, return of control), inline agents, multi-agent collaboration; **Amazon Bedrock AgentCore** — инфраструктура для агентов на **любом** фреймворке и модели: **Runtime**, **Memory**, **Gateway**, **Identity**, **Code Interpreter**, **Browser**, **Observability** (+ новые сервисы — проверь текущий список).
- **Теория (60 мин):** обзоры Bedrock Agents и AgentCore. Bedrock Agents = «агент как конфиг», AgentCore = «хостинг и платформа для своего агента».
- **Практика (45 мин):** таблица решений: Bedrock Agents / AgentCore + свой .NET-агент / свой агент на ECS/Lambda без AgentCore / Azure AI Agent Service.
- **Заметка:** `AWS agents landscape.md`.
- 💡 **Lead-угол:** AgentCore не привязывает к фреймворку — твой .NET-агент на MEAI / Agent Framework остаётся твоим, AWS даёт изоляцию, память, auth и наблюдаемость.

#### День 13 — AgentCore Runtime: .NET-агент в контейнере ⏱️ 3 ч
- **Цель:** задеплоить свой агент в AgentCore Runtime.
- **Термины:** контейнер агента, HTTP-контракт Runtime (эндпоинты вызова и health-check — проверь актуальный контракт и требования к архитектуре образа), ECR, изоляция сессий, долгие сессии, вызов агента (`InvokeAgentRuntime`), IAM execution role.
- **Практика (150 мин):** обёртка агента из Модуля 1 (Converse + tools) в ASP.NET Core Minimal API по контракту Runtime → Docker → ECR → AgentCore Runtime → вызов из консольного .NET-клиента.
- **Заметка:** `AgentCore Runtime .NET.md` — контракт, Dockerfile, IAM, грабли.

#### День 14 — AgentCore Gateway + Identity: инструменты через MCP ⏱️ 3 ч
- **Цель:** давать агенту инструменты безопасно и стандартно.
- **Термины:** **Gateway** (превращает Lambda / OpenAPI / существующие API в **MCP-tools**, подключает MCP-серверы, семантический поиск tools), **Identity** (inbound auth — JWT от Cognito / корпоративного IdP; outbound — OAuth-токены и API-ключи к внешним сервисам в хранилище токенов), workload identity.
- **Практика (150 мин):** Lambda на .NET `GetOrderStatus` → target в Gateway → агент из Дня 13 получает её как MCP-tool. Подключи свой MCP-сервер из MCP-трека как target. Inbound auth через Cognito.
- **Заметка:** `AgentCore Gateway & Identity.md`.
- 💡 **Совет:** здесь сходится всё: MCP-трек (протокол, OAuth 2.1, tool security) + Bedrock. Отличная история для собеседования.

#### День 15 — AgentCore Memory + Observability ⏱️ 2–3 ч
- **Цель:** агент, который помнит пользователя и который видно в мониторинге.
- **Термины:** short-term memory (события сессии), long-term memory (стратегии: semantic facts, summaries, user preferences), namespaces / actor id; Observability: OpenTelemetry → CloudWatch (GenAI observability), трейсы шагов агента, токены и латентность по шагам.
- **Практика (120 мин):** добавь Memory в агента (запомнить предпочтения пользователя между сессиями); отправляй OTel-трейсы из .NET (`ActivitySource` + OTLP) и найди их в CloudWatch.
- **Заметка:** `AgentCore Memory & Observability.md`.

#### День 16 (выходной) — Мини-проект: AWS-версия «AI Team Lead» ⏱️ 3 ч
- **Задача:** агент Проекта 4 (Этап 3, Блок B) на AgentCore: Runtime + Gateway (KB-поиск из Модуля 2 + MCP-сервер) + Memory + Observability + human-approve на destructive-шаге.
- **Артефакты:** диаграмма, ADR «Bedrock Agents vs AgentCore vs свой хостинг», оценка стоимости (вход в Модуль 4).

> [!success] Чек-лист Модуля 3
> - [ ] Обоснованный выбор: Bedrock Agents / AgentCore / свой цикл
> - [ ] .NET-агент в AgentCore Runtime
> - [ ] Tools через Gateway (Lambda + свой MCP-сервер), auth через Identity
> - [ ] Memory + трейсы в CloudWatch

### 🗓 Модуль 4 — Стоимость inference (Дни 17–20)

#### День 17 — Модель ценообразования Bedrock ⏱️ 2 ч
- **Цель:** считать стоимость любого AI-сценария до того, как он попадёт в прод.
- **Термины:** on-demand (цена за 1M input / output токенов), cache write / cache read, **batch inference** (заметно дешевле on-demand), **Provisioned Throughput**, service tiers (приоритетный / стандартный / гибкий — проверь актуальные), cross-region inference, квоты как ограничитель, `CountTokens`, стоимость KB (embeddings, vector store, rerank), AgentCore (оплата по потреблению сервисов).
- **Теория (60 мин):** страница pricing Bedrock + AgentCore. Output-токены обычно в разы дороже input — главный рычаг часто в длине ответа.
- **Практика (45 мин):** Excel/таблица: стоимость 1 запроса для чата, RAG-ответа и агентного запроса (с 3 tool-итерациями) на Haiku / Sonnet / Opus.
- **Заметка:** `Bedrock pricing model.md` (с датой цен!).

#### День 18 — Рычаги снижения стоимости ⏱️ 3 ч
- **Цель:** знать каждый рычаг и его компромисс.
- **Термины:** **prompt caching** (`CachePointBlock` в Converse — system / tools / длинный контекст), **model routing** (Intelligent Prompt Routing или свой роутер «Haiku → Sonnet → Opus»), **batch inference** (`CreateModelInvocationJob`, JSONL в S3), `MaxTokens` и краткость ответа, обрезка истории, кэш ответов/эмбеддингов (middleware из Этапа 1), model distillation, меньше tool-итераций.
- **Практика (150 мин):** на сервисе из Модуля 1 включи cache point → сравни usage (cache read tokens) и цену; сделай роутер по сложности запроса; прогони 1000 запросов через batch и сравни цену с on-demand.
- **Заметка:** `Bedrock cost levers.md` — таблица «рычаг / экономия / цена компромисса (качество, латентность)».

#### День 19 — Видимость и контроль затрат ⏱️ 2–3 ч
- **Цель:** знать, **кто** и **на что** тратит, и не получить сюрприз в счёте.
- **Термины:** **application inference profiles** + cost allocation tags (стоимость по команде / фиче / клиенту), CloudWatch-метрики Bedrock (вызовы, токены, латентность, throttles), model invocation logging, AWS Budgets + Cost Anomaly Detection, Cost Explorer, учёт стоимости per-tenant в .NET (middleware считает `Usage` → метрика/БД), лимиты на пользователя.
- **Практика (120 мин):** application inference profile с тегом для своего сервиса; middleware, которое пишет стоимость каждого запроса в метрику (OTel); дашборд в CloudWatch: токены и $ по фичам; бюджет с алертом.
- **Заметка:** `Bedrock cost observability.md`.
- 💡 **Lead-угол:** «стоимость на запрос» должна быть в дашборде с первого дня — так же, как latency и error rate.

#### День 20 (выходной) — Capstone: экономика AI-решения ⏱️ 3 ч
- **Задача:** для **AI Contact Center** (Этап 4) — модель стоимости на 10k запросов/день: базовый вариант → с caching → с routing → с batch для оффлайн-части. Выбор on-demand vs Provisioned Throughput с точкой безубыточности.
- **Артефакты:** таблица сценариев, ADR «модель и режим inference», дашборд из Дня 19, одностраничник для заказчика (язык денег, не токенов).
- **Самопроверка:** mock-интервью с Claude по Bedrock (Converse, KB, AgentCore, стоимость).
- **Заметка:** `Bedrock track retro.md`.

> [!success] Чек-лист Модуля 4
> - [ ] Умею посчитать стоимость запроса для чата / RAG / агента
> - [ ] Caching, routing, batch — опробованы и замерены
> - [ ] Стоимость видна по фичам (теги + дашборд + бюджет)
> - [ ] Экономика AI Contact Center + ADR готовы

---

## Ресурсы
- **docs.aws.amazon.com/bedrock** — Converse API, tool use, Knowledge Bases, Guardrails, prompt caching, batch inference, inference profiles; **AgentCore Developer Guide**.
- **aws.amazon.com/bedrock/pricing** — цены (записывай с датой).
- **AWS SDK for .NET** — примеры кода для Bedrock Runtime / Agent Runtime (GitHub `aws-samples`, `awsdocs/aws-doc-sdk-examples`, папка `dotnetv4`).
- **AWS Skill Builder** — курсы по Bedrock и генеративному AI; workshops (Bedrock, AgentCore).
- **Сертификации:** AWS Certified AI Practitioner (база) → профессиональная сертификация AWS по Generative AI (проверь актуальное название и статус) — сильный сигнал для рынка Израиля.
- Свои заметки: [[Этап 3 — MCP-трек (.NET Lead)]], [[AI Education Plan#Этап 2. RAG Engineer|Этап 2 — RAG]].
