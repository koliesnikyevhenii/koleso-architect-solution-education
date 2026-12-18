[[AI Education Plan|← К общему плану]] · Связано: [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]] · [[Этап 3 — MCP-трек (.NET Lead)]]

# Трек: Local LLM — Ollama & LM Studio (self-hosted инференс)

**Длительность:** ~2,5 недели (12 дней по 2–3 ч), 4 модуля · **Цель:** уметь запускать open-weight модели локально и на своём сервере, подключать их к .NET-приложению через тот же `IChatClient`, что и Claude/Bedrock, и **аргументированно решать**, когда приватный self-hosted инференс оправдан, а когда облачный API проще и дешевле.

> [!info] Почему отдельный трек, а не этап
> Основная линия плана — облачные модели (Claude, Bedrock, Azure). Локальные LLM — **боковая, но архитектурно важная** линия: в Израиле много клиентов с регуляторикой (финтех, медицина, госсектор, оборонка), где данные нельзя отправлять во внешний API. Solution Architect должен уметь ответить «можно ли это сделать on-prem, на каком железе и за сколько». Как и [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]], модули привязаны к этапам.

> [!quote] Исходная заметка (Medium, «LM Studio & Ollama: self-hosted/local LLM runners»)
> - **Зачем:** приватные / on-prem сценарии (чувствительные корпоративные данные, закрытый код) — генеративная помощь **без отправки секретов во внешний API**.
> - **Когда брать:** команды с регуляторными ограничениями или с требованием низкой латентности приватного инференса.
> - **Когда не брать:** нужен масштаб, а инфраструктуру держать не хочется — облачный API проще.
> - **Prod tip:** использовать для PoC и для специализированных моделей; обязательно rate limits и мониторинг.
>
> Трек ниже превращает этот тезис в навык: модули 1–2 — «как», модули 3–4 — «когда и с какими гарантиями».

> [!important] Когда проходить — модули привязаны к этапам
> | Модуль | Тема | Дни | Когда | Опирается на |
> |---|---|---|---|---|
> | 1 | Основы локального инференса: GGUF, квантизация, VRAM, Ollama, LM Studio | 1–3 | после Этапа 0 (или в любой момент) | токены, context window (Этап 0) |
> | 2 | .NET-интеграция: `IChatClient`, tools, structured outputs, локальные embeddings | 4–6 | Этап 1, Нед. 3 (провайдеры) | middleware-пайплайн MEAI (Этап 1, Нед. 1–2) |
> | 3 | Приватный RAG и агенты полностью локально | 7–9 | Этап 2 / Этап 3 Блок A | RAG-пайплайн, MCP-клиент |
> | 4 | Self-hosted в проде: безопасность, мониторинг, TCO, гибрид | 10–12 | Этап 4–5 (архитектура, security) | cost optimization, threat model |
>
> Если на работе нужен приватный ассистент по закрытому коду прямо сейчас — Модули 1 + 2 (Дни 1–5) дают рабочий результат без остального плана.

> [!warning] Проверяй актуальность (факты сверены 2026-12-18)
> Обе программы обновляются каждые пару недель. Перед каждым днём сверяйся с первоисточником:
> - **Ollama** — docs.ollama.com, GitHub releases (версии 0.x меняются часто). REST API на `http://localhost:11434`, **OpenAI-совместимый** эндпоинт `/v1/...` и (с января 2026) **совместимость с Anthropic Messages API** — Claude Code и Anthropic SDK подключаются сменой base URL. Это подмножество API: что поддерживается — смотри страницу «Anthropic compatibility».
> - **LM Studio** — lmstudio.ai/docs. Десктоп-приложение + CLI `lms` + headless-демон **`llmster`** (`lms daemon up`); сервер по умолчанию на порту `1234`, OpenAI-совместимый REST + собственный REST/SDK. Поддержку MCP и лицензию для коммерческого использования проверяй в доках — не сверено.
> - **.NET:** `OllamaSharp` реализует `IChatClient` и `IEmbeddingGenerator` из `Microsoft.Extensions.AI` (рекомендован Microsoft Learn в quickstart «Chat with a local AI model»; старый пакет `Microsoft.Extensions.AI.Ollama` не используй). Версии — на NuGet.
> - **Модели** (Llama, Qwen, Gemma, Mistral, Phi, DeepSeek, gpt-oss…) выходят ежемесячно — имена ниже только примеры, бери актуальные из ollama.com/library и рейтингов.
>
> Код и команды ниже — ориентир, не копипаст.

## Подготовка (один раз, ~1 ч)
- **Узнай своё железо:** GPU и объём **VRAM** (`nvidia-smi` или Диспетчер задач → Производительность → GPU), объём RAM. От этого зависит, модели какого размера реально запускать (см. День 1).
- Установи **Ollama** (Windows installer) и **LM Studio**. Обе на одной машине — нормально, порты разные (11434 / 1234).
- Docker Desktop (для Qdrant и Open WebUI в Модуле 3).
- Учебный репо `local-llm-lab` (private): .NET 10 console + позже ASP.NET Core Minimal API.

---

## 📆 План по дням

### 🗓 Модуль 1 — Основы локального инференса (Дни 1–3)

#### День 1 — Как модель живёт на твоём железе ⏱️ 2 ч
- **Цель:** понимать, почему одна модель «летает», а другая не влезает или ползёт.
- **Термины:** open-weight vs open-source, параметры (7B / 14B / 32B / 70B), **квантизация** (FP16 → Q8 → Q4_K_M), **GGUF**, `llama.cpp` (движок под капотом обеих программ), VRAM vs RAM offload, tokens/sec, prompt processing vs generation, context length и **KV-cache** (растёт с контекстом), MoE.
- **Теория (60 мин):** правило на пальцах — память ≈ параметры × байт на вес (Q4 ≈ 0,5–0,6 байта) + KV-cache. 8B в Q4 ≈ 5 ГБ, 32B в Q4 ≈ 20 ГБ. Что происходит, когда модель не влезает в VRAM (частичный offload на CPU → скорость падает в разы).
- **Практика (45 мин):** посчитай для своего железа таблицу «какой максимальный размер модели в Q4 / Q8 влезает целиком в GPU». Сверь с калькулятором на Hugging Face (страница модели → «Use this model» / hardware compatibility).
- **Заметка:** `Local LLM — железо.md` — формула, твоя таблица, термины.
- 💡 **Совет:** для ассистента по коду и RAG маленькая модель (7–14B) с хорошим промптом и контекстом часто полезнее большой, которая еле ворочается. Скорость = качество UX.

#### День 2 — Ollama: CLI, Modelfile, API ⏱️ 2–3 ч
- **Цель:** запускать, настраивать и вызывать модели через Ollama.
- **Термины:** `ollama pull / run / list / ps / rm`, теги моделей (`:8b`, `:q4_K_M`), **Modelfile** (`FROM`, `PARAMETER temperature`, `PARAMETER num_ctx`, `SYSTEM`), `keep_alive`, `/api/chat` vs `/api/generate`, `/v1/chat/completions`, переменные `OLLAMA_HOST`, `OLLAMA_MODELS`, `OLLAMA_NUM_PARALLEL`.
- **Теория (40 мин):** docs.ollama.com — Quickstart, Modelfile reference, API, OpenAI compatibility, Anthropic compatibility.
- **Практика (110 мин):** скачай 2 модели разного размера; посмотри `ollama ps` (сколько в GPU / CPU). Создай свой Modelfile `code-reviewer` с system-промптом и увеличенным `num_ctx`. Вызови модель тремя способами: `curl` на `/api/chat`, на `/v1/chat/completions`, и Anthropic SDK / Claude Code через смену base URL.
- **Заметка:** `Ollama.md` — команды, Modelfile, три API, грабли.
- 💡 **Совет:** дефолтный `num_ctx` у Ollama небольшой — длинный документ молча обрежется, и модель «не видит» начало. Первое, что проверяешь, когда локальный RAG отвечает мимо.

#### День 3 — LM Studio + сравнение ⏱️ 2–3 ч
- **Цель:** знать вторую программу и когда какую брать.
- **Термины:** GUI-каталог моделей (Hugging Face), выбор квантизации при скачивании, GPU offload slider, Developer → local server, `lms` CLI (`lms ls / load / ps / server start`), **`llmster`** (headless-демон), MLX (Apple Silicon), JIT-загрузка моделей.
- **Теория (30 мин):** lmstudio.ai/docs — «lmstudio vs llmster vs lms», headless, OpenAI-compatible API.
- **Практика (120 мин):** загрузи ту же модель, что в Ollama, в LM Studio; сравни tokens/sec и потребление памяти при одинаковой квантизации. Подними сервер через `lms server start` и вызови тем же OpenAI-клиентом, поменяв только порт. Заполни таблицу сравнения.
- **Заметка:** `LM Studio vs Ollama.md` — таблица: UX, API, headless/сервер, Docker, лицензия, кому что.
- 💡 **Совет:** рабочая эвристика — **LM Studio для исследования** (быстро перебрать модели и квантизации глазами), **Ollama для интеграции** (CLI, Docker-образ, Aspire, сервер). Для настоящей нагрузки в проде — ни то ни другое, см. День 10.

> [!success] Чек-лист Модуля 1
> - [ ] Таблица «что влезает в моё железо», понимание GGUF/квантизации/KV-cache
> - [ ] Ollama: свой Modelfile, вызовы через native / OpenAI / Anthropic API
> - [ ] LM Studio: сервер через `lms`, замер скорости, таблица сравнения

---

### 🗓 Модуль 2 — .NET-интеграция (Дни 4–6)

#### День 4 — Локальная модель через `IChatClient` ⏱️ 2–3 ч
- **Цель:** подключить локальную модель так, чтобы код не знал, локальная она или облачная.
- **Термины:** `OllamaApiClient` (OllamaSharp) как `IChatClient`, OpenAI-клиент с кастомным endpoint (для LM Studio), keyed services, конфиг-переключатель провайдера.
- **Теория (30 мин):** Microsoft Learn — quickstart «Chat with a local AI model»; раздел OllamaSharp про MEAI.
- **Практика (120 мин):** возьми чат из Этапа 0/1 и добавь третий провайдер: `Provider = Claude | Bedrock | Ollama` в `appsettings.json`. Тот же middleware-пайплайн (logging, cache, OpenTelemetry) поверх локального клиента. Сравни ответы и латентность на 10 одинаковых вопросах.
- **Заметка:** `Local LLM in .NET.md` — регистрация в DI, конфиг, что отличается.
- 💡 **Совет:** приведение к `IChatClient` прячет Ollama-специфичные методы (pull, list моделей). Для админских операций держи отдельный `IOllamaApiClient`, в бизнес-коде — только абстракцию.

#### День 5 — Tool calling и Structured Outputs на локальных моделях ⏱️ 3 ч
- **Цель:** понять, где локальные модели проседают по сравнению с Claude.
- **Термины:** модели с поддержкой tools (метка `tools` в библиотеке Ollama), structured outputs через JSON Schema (`format`), надёжность вызова инструментов, ретраи при невалидном JSON.
- **Теория (30 мин):** docs.ollama.com — tool calling, structured outputs.
- **Практика (140 мин):** прогони демо Этапа 1 Нед. 2 (`UseFunctionInvocation` + structured output + валидация) на 2 локальных моделях и на Claude. Посчитай: % корректных вызовов tools, % валидного JSON с первой попытки, латентность.
- **Заметка:** `Local vs Claude — tools.md` — таблица результатов + выводы.
- 💡 **Совет:** это и есть твой первый **eval** (Этап 6 в миниатюре). На вопрос «а давайте заменим Claude на локальную модель» отвечай не мнением, а такой таблицей.

#### День 6 (выходной) — Локальные embeddings + Aspire ⏱️ 2–3 ч
- **Практика:** подключи локальную embedding-модель (например, `nomic-embed-text` / `bge-m3` / `qwen3-embedding` — проверь актуальные) через `IEmbeddingGenerator`. Посчитай cosine для пар фраз из Этапа 0 День 14, сравни с облачными embeddings. Добавь Ollama в **.NET Aspire** AppHost (CommunityToolkit Aspire-интеграция для Ollama — проверь имя пакета на NuGet): модель + твой API в одном графе.
- **Заметка:** `Local embeddings + Aspire.md`.
- 💡 **Совет:** embeddings — самый дешёвый выигрыш от локального инференса: модели маленькие, работают даже на CPU, а для ingestion больших корпусов экономят реальные деньги и не выносят документы наружу.

> [!success] Чек-лист Модуля 2
> - [ ] Чат работает с Ollama / LM Studio через тот же `IChatClient` и middleware
> - [ ] Таблица «локальные модели vs Claude» по tools и structured outputs
> - [ ] Локальные embeddings, Ollama в Aspire AppHost

---

### 🗓 Модуль 3 — Приватный RAG и агенты полностью локально (Дни 7–9)

#### День 7 — Air-gapped RAG ⏱️ 3 ч
- **Цель:** RAG, при котором **ни один байт** не уходит за пределы машины/сети.
- **Термины:** air-gapped / offline, локальная векторная БД (Qdrant в Docker), data residency, утечки через телеметрию и «тихие» облачные вызовы библиотек.
- **Практика (150 мин):** переключи Проект 1 / Проект 3 (RAG) на полностью локальный стек: локальные embeddings + Qdrant + Ollama. Проверка «air-gap»: отключи интернет и прогони сценарий целиком. Сравни качество ответов с облачной версией на 10–15 вопросах из твоего eval-набора.
- **Заметка:** `Private RAG.md` — схема стека (mermaid), что пришлось поменять, где качество просело.
- 💡 **Совет:** для локального RAG качество retrieval важнее размера модели — хороший chunking + rerank с моделью 8B бьёт плохой retrieval с моделью 70B.

#### День 8 — Локальная модель в агентах и Claude Code ⏱️ 2–3 ч
- **Цель:** понять пределы локальных моделей в агентных сценариях.
- **Термины:** Anthropic-совместимый эндпоинт Ollama, `ANTHROPIC_BASE_URL`, agentic loop, длинный контекст и tool use как «узкое горлышко» маленьких моделей, MCP-клиент + локальная модель.
- **Практика (120 мин):** подключи Claude Code (или свой агент из MCP-трека) к локальной модели через Ollama по инструкции из доков/блога Ollama. Дай одну и ту же задачу (маленький рефакторинг в `local-llm-lab`) локальной модели и Claude. Подключи свой MCP-сервер из Этапа 3A к агенту на локальной модели.
- **Заметка:** `Local agents.md` — что получилось, где ломается (обычно: много шагов, длинный контекст, точность tool calls).
- 💡 **Совет:** локальная модель в агенте — нормальный вариант для **узких, повторяемых** шагов (классификация, извлечение, суммаризация внутри пайплайна), а не для «сделай фичу целиком». Это и есть гибридная архитектура Модуля 4.

#### День 9 (выходной) — Приватный ассистент для команды ⏱️ 2–3 ч
- **Практика:** подними **Open WebUI** (Docker) поверх Ollama — внутренний «ChatGPT» для команды с RAG по документам. Ограничь доступ (логин, только внутренняя сеть). Опиши, как бы ты предложил это клиенту с регуляторикой.
- **Заметка:** `Private assistant PoC.md` — архитектура, скриншоты, список «что нужно для прода» (вход в Модуль 4).
- 💡 **Lead-угол:** это ровно тот PoC, о котором говорит исходная статья: показать клиенту ценность за 1–2 дня на его данных, не отправляя их наружу. Отличный артефакт для портфолио и пресейла.

> [!success] Чек-лист Модуля 3
> - [ ] RAG работает полностью офлайн, качество сравнено с облачным
> - [ ] Агент / Claude Code на локальной модели, границы применимости записаны
> - [ ] PoC приватного ассистента (Open WebUI) с ограниченным доступом

---

### 🗓 Модуль 4 — Self-hosted в проде (Дни 10–12)

#### День 10 — От «запустил у себя» к серверу ⏱️ 2–3 ч
- **Цель:** знать, чем Ollama/LM Studio отличаются от серверов инференса и когда переходить.
- **Термины:** single-user vs multi-tenant инференс, concurrency и `OLLAMA_NUM_PARALLEL`, continuous batching, **vLLM**, **TGI**, **llama.cpp server**, throughput vs latency, GPU-инстансы (AWS g5/g6/p-серия, Azure NC), SageMaker / Bedrock Custom Model Import как managed-альтернатива.
- **Теория (60 мин):** почему Ollama хорош для PoC и небольших команд, но для десятков параллельных пользователей берут vLLM (батчинг, PagedAttention). Bedrock Custom Model Import — «свои веса без своих серверов».
- **Практика (60 мин):** нагрузочный тест своего Ollama (k6 / NBomber — простой .NET-скрипт на 1, 4, 16 параллельных запросов): tokens/sec и p95 латентности. Запиши, где деградирует.
- **Заметка:** `Self-hosted inference servers.md` — таблица Ollama / LM Studio / vLLM / TGI / managed, результаты нагрузки.
- 💡 **Совет:** на собеседовании на Solution Architect частый вопрос — «как бы вы развернули open-source модель для 200 пользователей». Ответ «поставим Ollama» — красный флаг; правильный — vLLM/managed + обоснование через замеры.

#### День 11 — Безопасность, rate limits, мониторинг ⏱️ 2–3 ч
- **Цель:** закрыть то, что в статье названо «prod tip»: лимиты и мониторинг, плюс безопасность.
- **Термины:** у Ollama **нет аутентификации** из коробки, опасность `OLLAMA_HOST=0.0.0.0` / `--bind 0.0.0.0` (тысячи открытых инстансов в интернете), reverse proxy (YARP / nginx) с auth, ASP.NET Core rate limiting, OpenTelemetry-метрики (tokens, латентность, ошибки, загрузка GPU), supply chain моделей (откуда веса, лицензии, pickle vs safetensors/GGUF).
- **Практика (120 мин):** поставь перед Ollama **YARP-шлюз** на ASP.NET Core: API-ключ, rate limiter (`AddRateLimiter`, по ключу), логирование токенов, метрики в OpenTelemetry → Aspire dashboard. Убедись, что сам Ollama слушает только localhost.
- **Заметка:** `Local LLM — security & ops.md` — threat model (связь с Этапом 5), схема шлюза.
- 💡 **Совет:** «локально = безопасно» — заблуждение. Данные не уходят провайдеру, но prompt injection, утечки через логи и открытый порт никуда не деваются. Шлюз с auth + лимитами — обязательный минимум ещё на PoC.

#### День 12 (выходной) — Capstone: ADR «облако vs self-hosted vs гибрид» + ретро ⏱️ 3 ч
- **Практика:** напиши **ADR** для вымышленного клиента (например, страховая с медданными): требования (приватность, нагрузка, качество, бюджет) → варианты (Claude через Bedrock в нужном регионе / self-hosted vLLM / гибрид: локальная модель для PII-классификации и маскирования + облачная для сложных задач) → **TCO** (GPU-инстанс 24/7 vs pay-per-token при твоём объёме, цены с датой) → решение. Реализуй мини-гибрид в коде: роутер на `IChatClient`, отправляющий запросы с PII на локальную модель.
- **Самопроверка (30 мин):** mock-интервью с Claude: квантизация и VRAM, Ollama vs vLLM, безопасность self-hosted, когда облако выгоднее.
- **Заметка:** `ADR — Local vs Cloud LLM.md` + `Local LLM track retro.md`.
- 💡 **Lead-угол:** честный вывод почти всегда гибрид. Bedrock даёт приватность на уровне договора и региона (данные не идут на обучение) — для многих «регуляторных» клиентов этого достаточно, и self-hosted не нужен. Умение показать это на цифрах — то, что отличает архитектора от энтузиаста.

> [!success] Чек-лист Модуля 4
> - [ ] Нагрузочный тест, понимание Ollama vs vLLM/TGI vs managed
> - [ ] YARP-шлюз: auth + rate limiting + метрики, Ollama не торчит наружу
> - [ ] ADR с TCO и гибридный роутер в коде, mock-интервью пройдено

---

## Ресурсы
- **Ollama:** [docs.ollama.com](https://docs.ollama.com) — [OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility), [Anthropic compatibility](https://docs.ollama.com/api/anthropic-compatibility), [блог: Claude Code с Ollama](https://ollama.com/blog/claude); модели — ollama.com/library.
- **LM Studio:** [lmstudio.ai/docs](https://lmstudio.ai/docs) — [lmstudio vs llmster vs lms](https://lmstudio.ai/docs/app/basics/lmstudio-vs-llmster-vs-lms), [headless](https://lmstudio.ai/docs/developer/core/headless), [CLI `lms`](https://lmstudio.ai/docs/cli).
- **.NET:** [Microsoft Learn — Chat with a local AI model](https://learn.microsoft.com/dotnet/ai/quickstarts/chat-local-model), [OllamaSharp на NuGet](https://www.nuget.org/packages/OllamaSharp), [Local AI models with .NET Aspire](https://devblogs.microsoft.com/dotnet/local-ai-models-with-dotnet-aspire/).
- **Прод-инференс:** vLLM (docs.vllm.ai), Hugging Face TGI, llama.cpp server; Amazon Bedrock Custom Model Import.
- **UI:** Open WebUI (openwebui.com).
- **В vault:** [[AI Education Plan]], [[Трек — Amazon Bedrock (.NET Solution Architect)]], [[Этап 3 — MCP-трек (.NET Lead)]].
