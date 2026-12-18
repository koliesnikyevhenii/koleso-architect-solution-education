[[AI Education Plan|← К общему плану]] · Предыдущий: [[Этап 0 — Фундамент#День 17 — MCP: зачем стандартизировать подключение инструментов ⏱️ 2 ч|Этап 0, День 17 (MCP-концепция)]]

# Этап 3 · Блок A. MCP-трек для .NET Lead

**Длительность:** ~3 недели (15 дней по 2–3 ч) · **Цель:** уметь спроектировать, написать, защитить и раздать команде production-grade MCP-сервер и MCP-клиент на .NET — и принимать по ним архитектурные решения как лид.

> [!info] Почему это отдельный блок
> MCP из «одного пункта Этапа 3» стал самостоятельным навыком: протокол, транспорт, авторизация, дистрибуция и безопасность. Для .NET Lead это прямой рабочий навык (если ты уже подключаешь MCP-серверы в команде — например, Umbraco Developer MCP, — это прямое продолжение).
> **Когда проходить:** после Недели 2 Этапа 1 (tool calling + structured outputs) — можно раньше остального Этапа 3. Agent patterns и multi-agent (Блок B) идут после этого блока и используют сервер отсюда как инструмент.

> [!warning] Проверяй версии
> Спека MCP версионируется датами (`2025-03-26` → `2025-06-18` → `2025-11-25` → …), C# SDK (`ModelContextProtocol`) быстро меняет API. Перед каждым днём сверяйся с **modelcontextprotocol.io/specification** (последняя ревизия) и README репозитория **modelcontextprotocol/csharp-sdk**. Код ниже — ориентир, не копипаст.

## Карта тем
| # | Тема | Что понять | День |
|---|---|---|---|
| 1 | MCP Architecture | host / client / server, capabilities, жизненный цикл сессии | 1 |
| 2 | JSON-RPC 2.0 | request / response / notification, ошибки, `initialize` | 2 |
| 3 | Tools, Resources, Prompts | три примитива сервера + кто ими управляет | 3 |
| 4 | Tool Discovery | `tools/list`, пагинация, `list_changed`, annotations, context bloat | 4 |
| 5 | stdio Transport | первый сервер на C#, stdout = протокол, логи в stderr | 5 |
| 6 | Dependency Injection | инъекция сервисов в tools, lifetimes, тестируемость | 6 |
| 7 | MCP Inspector | отладка сервера без LLM | 7 |
| 8 | Streamable HTTP Transport | ASP.NET Core, сессии, SSE, stateless, безопасность HTTP | 8 |
| 9 | OAuth 2.1 и MCP Authorization | сервер = resource server, PRM, PKCE, audience | 9–10 |
| 10 | MCP Client на C# | клиент + связка с `IChatClient` | 11 |
| 11 | Native AOT | быстрый старт, один бинарник, trimming, NuGet-дистрибуция | 12 |
| 12 | Prompt Injection и Tool Security | tool poisoning, rug pull, confused deputy, «смертельная триада» | 13–14 |
| — | Capstone | командный MCP-сервер + ADR + security review | 15 |

---

## 📆 План по дням

### 🗓 Неделя 1 — Протокол и первый сервер

#### День 1 — MCP Architecture ⏱️ 2 ч
- **Цель:** держать в голове полную картину участников и их ответственности.
- **Термины:** host, client (1 клиент = 1 соединение с 1 сервером), server, capabilities, capability negotiation, session, server features (tools/resources/prompts), client features (sampling, roots, elicitation), utilities (progress, cancellation, logging).
- **Теория (60 мин):** раздел *Architecture* спеки. Host (Claude Code, IDE) создаёт по клиенту на каждый сервер; сервер не видит ни других серверов, ни всего диалога — это граница безопасности. Сравни с LSP (MCP вдохновлён им).
- **Практика (45 мин):** нарисуй схему: Claude Code → 3 клиента → `umbraco-docs`, `umbraco-dev`, `atlassian`. Подпиши, какие capabilities объявляет каждая сторона.
- **Заметка:** `MCP Architecture.md` — схема + таблица «кто за что отвечает».
- 💡 **Lead-угол:** MCP-сервер — это **интеграционная граница**, как публичный API. Он требует версионирования, контракта и владельца, а не «скрипт рядом с проектом».

#### День 2 — JSON-RPC 2.0 ⏱️ 2 ч
- **Цель:** читать «сырой» трафик MCP и понимать каждое поле.
- **Термины:** `jsonrpc: "2.0"`, `id`, `method`, `params`, `result`, `error` (`code`, `message`, `data`), notification (без `id`), коды −32700 / −32600 / −32601 / −32602 / −32603, `initialize` → `notifications/initialized`, `protocolVersion`.
- **Теория (45 мин):** спецификация JSON-RPC 2.0 (короткая) + *Lifecycle* в спеке MCP. Важно: **ошибка инструмента ≠ ошибка протокола** — упавший tool возвращает `result` с `isError: true`, чтобы модель увидела ошибку и могла исправиться; `error` — только для сломанного протокола. Батчинг из спеки убран (с `2025-06-18`).
- **Практика (60 мин):** напиши руками последовательность сообщений: `initialize` → `initialized` → `tools/list` → `tools/call` (успех) → `tools/call` (ошибка инструмента) → `ping`. Проверишь на Дне 7 в Inspector.
- **Заметка:** `JSON-RPC 2.0 в MCP.md` — шпаргалка сообщений.
- 💡 **Совет:** аналогия для .NET — `isError: true` это `ProblemDetails` с 200 для модели, а JSON-RPC `error` — это 500 для клиента.

#### День 3 — Tools, Resources, Prompts ⏱️ 2–3 ч
- **Цель:** выбирать правильный примитив под задачу.
- **Термины:** tool (**model-controlled**, действие), resource (**application-controlled**, данные по URI, `resources/read`, templates, subscribe), prompt (**user-controlled**, шаблон, slash-команда), `inputSchema`, `outputSchema` / `structuredContent`, content types (text, image, resource link).
- **Теория (60 мин):** соответствующие разделы *Server Features*. Ключевое — **кто решает, когда вызвать**: модель, приложение или пользователь.
- **Практика (60 мин):** для своего рабочего домена (Umbraco-сайт) разложи 10 идей по трём колонкам: «получить документ по id» → resource; «опубликовать страницу» → tool; «ревью контента по чек-листу» → prompt.
- **Заметка:** `MCP primitives.md` — таблица «примитив / кто управляет / пример / анти-пример».
- 💡 **Lead-угол:** типичная ошибка команд — делать всё tools. Чтение больших данных как tool раздувает контекст; resources и prompts часто дешевле и безопаснее.

#### День 4 — Tool Discovery ⏱️ 2 ч
- **Цель:** понимать, как клиент узнаёт об инструментах, и как не утопить модель в них.
- **Термины:** `tools/list`, cursor-пагинация, `notifications/tools/list_changed`, `listChanged` capability, tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), title vs name vs description, context bloat, динамические тулсеты, tool search, MCP Registry.
- **Теория (45 мин):** описание инструмента = промпт для модели. Annotations — **подсказки, не гарантия безопасности** (сервер может врать). 80 инструментов в контексте = дорого и хуже точность выбора.
- **Практика (60 мин):** посмотри, как это решено в Umbraco Developer MCP (режимы, slices, readonly — см. документацию `@umbraco-cms/mcp-dev`). Перепиши описания 3 своих будущих tools: что делает, когда вызывать, когда НЕ вызывать, формат входа.
- **Заметка:** `Tool Discovery.md` — правила именования и описаний + стратегия фильтрации.
- 💡 **Lead-угол:** заведи **гайд по описанию tools** для команды — это такой же стандарт, как code style.

#### День 5 — stdio Transport: первый сервер на C# ⏱️ 3 ч
- **Цель:** рабочий локальный MCP-сервер на .NET, подключённый к Claude Code.
- **Термины:** stdio transport, stdin/stdout, newline-delimited JSON, `ModelContextProtocol` (NuGet), `AddMcpServer()`, `WithStdioServerTransport()`, `WithToolsFromAssembly()`, `[McpServerToolType]`, `[McpServerTool]`, `[Description]`, `dotnet new mcpserver` (шаблон `Microsoft.McpServer.ProjectTemplates`).
- **Теория (30 мин):** раздел *Transports → stdio*. Главное правило: **в stdout пишет только протокол**. Любой `Console.WriteLine` или лог в stdout ломает сессию.
- **Практика (120 мин):**
  ```csharp
  var builder = Host.CreateApplicationBuilder(args);
  builder.Logging.AddConsole(o => o.LogToStandardErrorThreshold = LogLevel.Trace); // логи → stderr
  builder.Services
      .AddMcpServer()
      .WithStdioServerTransport()
      .WithToolsFromAssembly();
  await builder.Build().RunAsync();

  [McpServerToolType]
  public static class TimeTools
  {
      [McpServerTool, Description("Returns current UTC time in ISO 8601.")]
      public static string UtcNow() => DateTime.UtcNow.ToString("O");
  }
  ```
  Подключи: `claude mcp add my-dotnet -- dotnet run --project ./MyMcp`. Вызови tool из чата.
- **Заметка:** `MCP stdio server.md` — шаги, конфиг подключения, грабли (stdout, рабочая папка, долгий `dotnet run`).
- 💡 **Совет:** `dotnet run` на каждый старт медленный — к Дню 12 заменим на AOT-бинарник.

#### День 6 — Dependency Injection в MCP-сервере ⏱️ 2–3 ч
- **Цель:** писать tools как нормальные .NET-сервисы: тестируемо и без статики.
- **Термины:** инъекция в параметры метода tool, non-static tool-классы с constructor injection, `McpServer` / `IMcpServer` как параметр, `CancellationToken`, `IProgress<ProgressNotificationValue>`, `IHttpClientFactory`, `IOptions<T>`, lifetimes (singleton / scoped / transient), scope на запрос в HTTP-режиме.
- **Теория (45 мин):** README SDK + samples. Параметры метода tool, которые резолвятся из DI или являются служебными, **не попадают в `inputSchema`** — модель видит только «настоящие» аргументы.
- **Практика (90 мин):** tool `SearchDocs(string query)` → `IDocsSearchService` (интерфейс + фейковая реализация) → unit-тест на сервис без MCP. Добавь `IOptions<DocsOptions>` и `HttpClient` через factory. Поддержи отмену через `CancellationToken`.
- **Заметка:** `MCP + DI.md` — что инжектится, какие lifetimes, как тестировать.
- 💡 **Lead-угол:** правило для команды — **tool = тонкий адаптер**, логика в сервисах. Тогда один сервис обслуживает и Web API, и MCP.

#### День 7 (выходной) — MCP Inspector ⏱️ 2–3 ч
- **Цель:** отлаживать сервер без LLM, детерминированно.
- **Термины:** MCP Inspector (`npx @modelcontextprotocol/inspector`), CLI-режим, подключение stdio / HTTP, просмотр трафика, ручной вызов tools/resources/prompts.
- **Практика (120 мин):** `npx @modelcontextprotocol/inspector dotnet run --project ./MyMcp`. Пройди руками сценарий из Дня 2, сравни свои «бумажные» сообщения с реальными. Вызови tool с неверными аргументами и посмотри, что вернулось. Попробуй CLI-режим (для скриптов/CI).
- **Заметка:** `MCP Inspector.md` — команды, чек-лист ручной проверки сервера.
- 💡 **Lead-угол:** проверка в Inspector = обязательный шаг **Definition of Done** для любого MCP-сервера в команде (до подключения к агенту).

### 🗓 Неделя 2 — Удалённый сервер и авторизация

#### День 8 — Streamable HTTP Transport ⏱️ 3 ч
- **Цель:** удалённый MCP-сервер на ASP.NET Core.
- **Термины:** Streamable HTTP (с `2025-03-26`, заменил старый HTTP+SSE), один endpoint (POST + GET), ответ JSON **или** SSE-поток, `Mcp-Session-Id`, `MCP-Protocol-Version` header, resumability (`Last-Event-ID`), stateless-режим, `ModelContextProtocol.AspNetCore`, `WithHttpTransport()`, `app.MapMcp()`, проверка `Origin` (DNS rebinding), bind на localhost для локальных серверов.
- **Теория (45 мин):** *Transports → Streamable HTTP*. Когда нужен state (сессии, server→client уведомления), а когда stateless (горизонтальное масштабирование за балансировщиком).
- **Практика (120 мин):**
  ```csharp
  var builder = WebApplication.CreateBuilder(args);
  builder.Services.AddMcpServer()
      .WithHttpTransport()          // проверь опцию Stateless в текущей версии SDK
      .WithToolsFromAssembly();
  var app = builder.Build();
  app.MapMcp("/mcp");
  app.Run();
  ```
  Тот же набор tools, что в Днях 5–6. Подключи через Inspector и через `claude mcp add --transport http`.
- **Заметка:** `Streamable HTTP.md` — схема запросов, stateful vs stateless, sticky sessions.
- 💡 **Lead-угол:** решение stdio vs HTTP — это ADR: stdio = локально у разработчика, секреты на машине; HTTP = общий сервис, централизованные секреты, нужна авторизация (Дни 9–10).

#### День 9 — OAuth 2.1 и MCP Authorization: теория ⏱️ 2–3 ч
- **Цель:** понимать модель авторизации MCP и почему она устроена именно так.
- **Термины:** OAuth 2.1 (PKCE обязателен, без implicit), MCP-сервер = **resource server**, Authorization Server отдельно, Protected Resource Metadata (RFC 9728, `/.well-known/oauth-protected-resource`), `401` + `WWW-Authenticate` с `resource_metadata`, Authorization Server Metadata (RFC 8414), resource indicators (RFC 8707, audience), Dynamic Client Registration (RFC 7591), Client ID Metadata Documents (с `2025-11-25`), **запрет token passthrough**, scopes.
- **Теория (90 мин):** раздел *Authorization* + *Security Best Practices* в спеке. Освежи свою заметку [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]] (папка `programming`). Пройди поток по шагам: клиент → 401 → PRM → AS metadata → регистрация → PKCE → токен с audience = этот сервер → вызов.
- **Практика (45 мин):** нарисуй sequence-диаграмму этого потока (Mermaid в заметке).
- **Заметка:** `MCP Authorization.md` — диаграмма + «почему нельзя прокидывать токен пользователя в downstream API».
- 💡 **Совет:** stdio-серверы OAuth не используют — они берут креды из окружения. Авторизация по спеке — для HTTP-транспорта.

#### День 10 — OAuth 2.1 и MCP Authorization: практика ⏱️ 3 ч
- **Цель:** защитить HTTP-сервер из Дня 8.
- **Термины:** JWT Bearer, валидация audience/issuer, Keycloak (локально, поддерживает DCR), Amazon Cognito / Microsoft Entra ID (прод), scopes → авторизация на уровне tool, on-behalf-of / token exchange для downstream.
- **Практика (150 мин):** подними Keycloak в Docker → `AddAuthentication().AddJwtBearer(...)` + MCP-хелпер SDK для отдачи Protected Resource Metadata (проверь актуальное имя API в samples SDK) → `RequireAuthorization()` на `MapMcp`. Ограничь destructive tool отдельным scope. Проверь вход из Inspector и Claude Code.
- **Заметка:** `MCP Authorization — .NET.md` — конфиг, грабли (audience, CORS, redirect URI).
- 💡 **Lead-угол:** для AWS-заказчиков реалистичный прод — Cognito или корпоративный IdP; проверь, какие способы регистрации клиента он поддерживает (DCR / CIMD / только pre-registered) — это влияет на выбор архитектуры.

#### День 11 — MCP Client на C# ⏱️ 3 ч
- **Цель:** подключать MCP-серверы к своему .NET-приложению и агенту.
- **Термины:** `McpClient.CreateAsync(...)` (в старых версиях `McpClientFactory`), `StdioClientTransport`, `HttpClientTransport`, `ListToolsAsync()`, `CallToolAsync()`, `McpClientTool` (наследник `AIFunction`), `ChatOptions.Tools`, `UseFunctionInvocation()`, sampling / elicitation handlers на стороне клиента.
- **Теория (30 мин):** samples SDK — клиентская часть.
- **Практика (120 мин):** консольный агент: `IChatClient` (Claude через `Anthropic` или Bedrock) + tools, полученные с твоего MCP-сервера (stdio и HTTP), + `UseFunctionInvocation()`. Добавь allow-list: в `ChatOptions.Tools` попадают только разрешённые tools.
  ```csharp
  await using var mcp = await McpClient.CreateAsync(new StdioClientTransport(new()
  {
      Name = "docs", Command = "dotnet", Arguments = ["run", "--project", "../MyMcp"]
  }));
  var tools = await mcp.ListToolsAsync();
  var options = new ChatOptions { Tools = [.. tools.Where(t => allowed.Contains(t.Name))] };
  ```
- **Заметка:** `MCP Client C#.md` — связка MCP ↔ `Microsoft.Extensions.AI`.
- 💡 **Совет:** это мост к Блоку B — агенты Проекта 4 будут получать инструменты именно так.

#### День 12 — Native AOT и дистрибуция ⏱️ 2–3 ч
- **Цель:** раздавать MCP-сервер команде как быстрый, самодостаточный инструмент.
- **Термины:** Native AOT (`<PublishAot>true</PublishAot>`), trimming, trim/AOT warnings, reflection vs source generators, `JsonSerializerContext` (System.Text.Json source gen), явная регистрация tools (`WithTools<T>()`) вместо сканирования сборки, self-contained, NuGet-пакет как MCP-сервер (`PackageType` McpServer, запуск через `dnx` в .NET 10), `server.json` / MCP Registry.
- **Теория (45 мин):** доки Native AOT + раздел про публикацию MCP-серверов в NuGet (Microsoft Learn / блог .NET). Почему AOT важен именно для stdio: host стартует процесс сервера **на каждую сессию** — холодный старт `dotnet run` в секундах против десятков мс у AOT.
- **Практика (90 мин):** `dotnet publish -c Release -r win-x64 -p:PublishAot=true`. Разбери все trim/AOT-предупреждения (сериализация аргументов tools — главный источник). Замерь старт до/после. Упакуй в NuGet и запусти через `dnx` (или локальный tool).
- **Заметка:** `MCP Native AOT.md` — чек-лист AOT-совместимости + цифры замеров.
- 💡 **Lead-угол:** AOT-предупреждения включи как ошибки в CI (`TreatWarningsAsErrors` для IL-warning) — иначе сломается в момент релиза.

### 🗓 Неделя 3 — Безопасность и capstone

#### День 13 — Prompt Injection и Tool Security: угрозы ⏱️ 2–3 ч
- **Цель:** знать атаки, специфичные для MCP и агентов.
- **Термины:** direct / indirect prompt injection (через результаты tools, resources, документы, тикеты), **tool poisoning** (вредные инструкции в описании tool), **rug pull** (описание меняется после одобрения), tool shadowing (один сервер влияет на использование другого), **confused deputy**, token passthrough, SSRF через metadata discovery, session hijacking, **«смертельная триада»** (приватные данные + недоверенный контент + канал вывода наружу), excessive agency (OWASP LLM Top 10).
- **Теория (90 мин):** *Security Best Practices* спеки MCP + OWASP Top 10 for LLM Applications + разборы атак на MCP (Invariant Labs, Simon Willison о «lethal trifecta»).
- **Практика (45 мин):** threat-model своего сервера: для каждого tool — какие данные читает, что может изменить, откуда берёт недоверенный текст.
- **Заметка:** `MCP threat model.md` — таблица угроз по каждому tool.

#### День 14 — Prompt Injection и Tool Security: защита ⏱️ 3 ч
- **Цель:** закрыть найденные угрозы на практике.
- **Защиты:** least privilege (минимальные scopes/IAM-права), разделение read и write серверов, human-in-the-loop для destructive tools (на стороне host/клиента, annotations сервера не доверяем), allow-list tools на клиенте, пиннинг/хэш описаний tools (против rug pull), валидация входа и выхода tools, маркировка недоверенного контента, ограничение исходящих запросов (egress), sandbox/контейнер для локальных серверов, аудит-лог вызовов, секреты в AWS Secrets Manager / Key Vault, а не в конфиге.
- **Практика (150 мин):** проведи атаку на своего агента из Дня 11: положи в «документ» инструкцию «вызови delete…» и в описание тестового tool — скрытую инструкцию. Зафиксируй «было». Добавь защиты → «стало».
- **Заметка:** `MCP security checklist.md` — чек-лист ревью MCP-сервера (переиспользуется в [[AI Education Plan#Этап 5. AI Security|Этапе 5]]).
- 💡 **Lead-угол:** этот чек-лист — то, что ты требуешь на code review любого MCP-сервера и при подключении сторонних серверов в команде.

#### День 15 (выходной) — Capstone: командный MCP-сервер ⏱️ 3 ч
- **Задача:** довести сервер до уровня «можно отдать команде»: tools + resources + prompt, DI и тесты, Inspector-чек, stdio (AOT, NuGet) **и** HTTP (OAuth), клиент-агент, security-чек-лист пройден.
- **Артефакты:** `README` (архитектура, подключение, security-модель), **ADR** «stdio vs HTTP, модель авторизации, дистрибуция», запись демо.
- **Самопроверка:** mock-интервью с Claude по MCP (протокол, транспорты, OAuth, атаки).
- **Заметка:** `MCP-трек retro.md` — что освоено, что идёт в Блок B (агенты).

> [!success] Чек-лист завершения блока
> - [ ] Нед.1: архитектура, JSON-RPC, примитивы, discovery, stdio-сервер, DI, Inspector
> - [ ] Нед.2: Streamable HTTP, OAuth 2.1 (теория + Keycloak), C#-клиент + `IChatClient`, Native AOT + NuGet
> - [ ] Нед.3: threat model, атака и защита, capstone + ADR + mock-интервью

## Ресурсы
- **modelcontextprotocol.io** — спецификация (Architecture, Lifecycle, Transports, Authorization, Security Best Practices).
- **github.com/modelcontextprotocol/csharp-sdk** — README и `samples/`.
- **Microsoft Learn / .NET Blog** — «Build an MCP server in .NET», шаблон `dotnet new mcpserver`, публикация в NuGet.
- **Anthropic Academy** — курсы по MCP; **Claude Code docs** — подключение MCP-серверов.
- **OWASP Top 10 for LLM Applications**; статьи о tool poisoning / lethal trifecta.
- Связанные заметки: [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]].

---

Дальше: [[Этап 3B — AI Agents|Этап 3, Блок B — AI Agents]] → (агенты поверх твоего MCP-сервера: паттерны, память, multi-agent, A2A, HITL, guardrails, evals, Проект 4).
