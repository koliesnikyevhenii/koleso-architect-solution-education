[[09 — Headless и CI|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Метрики, стоимость и качество]]

# Урок 10 — Claude Agent SDK

> [!summary] Коротко
> Claude Agent SDK — это **тот же агентный движок, что в Claude Code, как библиотека**: agentic loop, встроенные tools (Read, Edit, Bash, Grep…), permissions, hooks, subagents, MCP, compaction. Ты пишешь своё приложение, а не промпт к CLI. Официально — **TypeScript** (`@anthropic-ai/claude-agent-sdk`) и **Python** (`claude-agent-sdk`); **для .NET официального Agent SDK нет** — есть официальный C# SDK для Claude API (NuGet `Anthropic`) и вызов CLI в режиме `-p`. Архитектурный вопрос урока: **когда своего агента писать вообще** и как в .NET-ландшафте собрать его так, чтобы не тащить чужой стек туда, где он не нужен.

## Цель

Понимать модель SDK (`query()`, options, custom tools через in-process MCP, permissions, subagents), уметь написать небольшого агента на TypeScript с своим tool'ом и выбрать вариант интеграции для .NET-команды.

## Термины

- **`query()`** — основная функция: принимает prompt и options, возвращает async-поток сообщений (assistant, tool use, result).
- **`ClaudeSDKClient`** (Python) — постоянная сессия с несколькими обменами.
- **In-process MCP server** — `createSdkMcpServer` / `create_sdk_mcp_server`: твои функции как tools без отдельного процесса.
- **`settingSources`** — какие settings (user / project / local) грузит SDK; `[]` — никакие.
- **`canUseTool`** — callback, где твой код решает, разрешить ли вызов tool'а.
- **Messages API** — низкоуровневый API модели (`/v1/messages`); agentic loop над ним пишешь сам.

## Теория

### Лестница вариантов

```mermaid
flowchart TD
    Q[Нужна автоматизация с LLM] --> A{Это шаг в процессе<br/>разработки?}
    A -- да --> CC[Claude Code + skills/hooks<br/>или claude -p в CI<br/>уроки 3–9]
    A -- нет, это продукт/сервис --> B{Агенту нужны файлы,<br/>shell, многошаговая работа?}
    B -- да --> SDK[Claude Agent SDK<br/>TS / Python]
    B -- нет, вызовы своих API,<br/>чат, классификация --> API[Messages API + tool use<br/>C# Anthropic SDK<br/>или M.E.AI IChatClient]
    SDK --> NET{Логика в .NET?}
    NET -- да --> MCP[.NET-логика как MCP-сервер<br/>агент на TS/Python её вызывает]
```

Типичные ошибки — оба края: писать своего агента там, где хватило бы skill'а и `claude -p`, и наоборот, тащить Claude Code CLI внутрь продукта, где нужен простой tool use через API.

### Когда SDK оправдан

| Сценарий | Почему SDK, а не CLI |
|---|---|
| Внутренний бот «поддержка разработчиков» (Slack/Teams), работающий с репозиториями | Своя аутентификация, свой UI, свой аудит, контроль tools |
| Конвейер миграции на 200 модулей с собственной оркестрацией и БД состояния | Программное управление сессиями, ретраи, учёт стоимости |
| Агент в продукте клиента (анализ документов, генерация отчётов) | Своя упаковка, свой домен tools, без «разработческих» tools |
| Ревью-сервис для Bitbucket с логикой публикации и дедупликацией | Контроль над потоком сообщений и structured output |

### Модель SDK

- `query({ prompt, options })` → поток сообщений: `assistant` (текст и `tool_use`), `user` (результаты tools), `result` (`subtype`, `result`, стоимость, ошибки).
- Options (TS camelCase / Python snake_case): `allowedTools`, `disallowedTools`, `tools` (какие встроенные вообще видны), `permissionMode`, `canUseTool`, `mcpServers`, `agents` (subagents), `hooks`, `settingSources`, `systemPrompt`, `cwd`, `model`, `maxTurns`, `maxBudgetUsd`, `resume`, `plugins`, `sandbox`.
- Custom tool = имя + описание + схема (Zod в TS / dict или JSON Schema в Python) + async handler, возвращающий `{ content: [...], isError? }`; регистрируется через in-process MCP server, вызывается как `mcp__<server>__<tool>`.
- Аннотации tools: `readOnlyHint` (можно вызывать параллельно), `destructiveHint` — метаданные, не принуждение.
- `settingSources`: в Python при отсутствии параметра грузятся user/project/local, в TS по умолчанию — все источники CLI ⚠️ (поведение по умолчанию менялось — для продукта **всегда задавай явно**; обычно `[]` или только `project`). Иначе агент в продакшене внезапно подхватит чьи-то hooks и CLAUDE.md.

### .NET-варианты

| Вариант | Что это | Когда |
|---|---|---|
| **A. TS/Python-агент + .NET MCP-сервер** | Агент на SDK; доменная логика — MCP-сервер на C# (`ModelContextProtocol` SDK, [[Этап 3 — MCP-трек (.NET Lead)]]) | Нужны файлы/shell/многошаговость, логика — в .NET. **Рекомендуемый** |
| **B. C# обёртка над `claude -p`** | `Process` + `--output-format stream-json` | Внутренние утилиты, CI-инструменты на .NET; нет нужды в собственном loop |
| **C. C# Anthropic SDK + свой loop** | NuGet `Anthropic` (официальный с v10), Messages API + tool use | Продуктовый агент без файлов/shell, полный контроль, .NET-only деплой |
| **D. Microsoft.Extensions.AI / Agent Framework** | Абстракция `IChatClient`, function calling, провайдер-агностика ⚠️ (пакеты и статус Agent Framework сверь на learn.microsoft.com) | Нужна независимость от провайдера (Bedrock/Azure/Anthropic), интеграция с DI/OTel |

## Практика

### TypeScript: агент triage SLA для TicketDesk

```typescript
// triage-agent.ts — npx tsx triage-agent.ts
import { query, tool, createSdkMcpServer } from "@anthropic-ai/claude-agent-sdk";
import { z } from "zod";

const API = process.env.TICKETDESK_URL ?? "https://localhost:5001";

const getBreached = tool(
  "get_breached_tickets",
  "List open tickets that breached SLA, newest first. Read-only.",
  { limit: z.number().int().min(1).max(50).optional().describe("Max tickets, default 20") },
  async (args) => {
    const res = await fetch(`${API}/tickets?slaBreached=true&take=${args.limit ?? 20}`);
    if (!res.ok) return { content: [{ type: "text", text: `TicketDesk API ${res.status}` }], isError: true };
    return { content: [{ type: "text", text: JSON.stringify(await res.json()) }] };
  },
  { annotations: { readOnlyHint: true } }
);

const ticketdesk = createSdkMcpServer({ name: "ticketdesk", version: "0.1.0", tools: [getBreached] });

for await (const msg of query({
  prompt: "Group today's SLA-breached tickets by probable root cause (look at the code in ./src if a ticket mentions an error) and propose an owner team for each group. Do not modify files.",
  options: {
    cwd: process.env.REPO_DIR,
    settingSources: [],                       // ничего из чужих settings / CLAUDE.md
    mcpServers: { ticketdesk },
    tools: ["Read", "Grep", "Glob"],          // встроенные — только чтение
    allowedTools: ["mcp__ticketdesk__get_breached_tickets", "Read", "Grep", "Glob"],
    permissionMode: "default",
    maxTurns: 40,
    maxBudgetUsd: 2,
    agents: {
      "log-reader": {
        description: "Reads application logs and returns error signatures with counts. Read-only.",
        prompt: "Return a table: signature | count | first seen | example. No speculation.",
        tools: ["Read", "Grep"],
        model: "haiku",
      },
    },
  },
})) {
  if (msg.type === "result") {
    console.log(msg.subtype === "success" ? msg.result : `Failed: ${msg.subtype}`);
    console.error(`cost $${msg.total_cost_usd?.toFixed(2)}`);
  }
}
```

> ⚠️ Форма `tool()`, `createSdkMcpServer`, `allowedTools` с `mcp__<server>__<tool>` и аннотаций — по docs/agent-sdk/custom-tools (2026-12-18). Поля опции `agents` (`description`, `prompt`, `tools`, `model`) и `total_cost_usd` в result-сообщении — сверь в TypeScript reference. Код не запускался.

### C#: вариант B — обёртка над CLI со stream-json

```csharp
// ClaudeCli.cs — минимальный клиент для внутренних .NET-утилит
using System.Diagnostics;
using System.Runtime.CompilerServices;
using System.Text.Json;

public sealed record ClaudeEvent(string Type, JsonElement Raw);

public static class ClaudeCli
{
    public static async IAsyncEnumerable<ClaudeEvent> RunAsync(
        string prompt, string workDir, string allowedTools, decimal maxBudgetUsd,
        [EnumeratorCancellation] CancellationToken ct = default)
    {
        var psi = new ProcessStartInfo("claude")
        {
            WorkingDirectory = workDir,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            RedirectStandardInput = true,
        };
        foreach (var a in new[] { "-p", prompt, "--output-format", "stream-json", "--verbose",
                                  "--permission-mode", "plan", "--allowedTools", allowedTools,
                                  "--max-budget-usd", maxBudgetUsd.ToString(System.Globalization.CultureInfo.InvariantCulture) })
            psi.ArgumentList.Add(a);

        using var p = Process.Start(psi)!;
        p.StandardInput.Close();                                   // не ждать ввода
        _ = p.StandardError.ReadToEndAsync(ct);                    // не дать stderr заблокировать процесс

        while (await p.StandardOutput.ReadLineAsync(ct) is { } line)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement.Clone();
            yield return new ClaudeEvent(root.GetProperty("type").GetString() ?? "unknown", root);
        }
        await p.WaitForExitAsync(ct);
    }
}

// использование
await foreach (var e in ClaudeCli.RunAsync("Summarize risky changes in the last 20 commits", @"C:\Projects\agentlab-api",
                                           "Read,Grep,Glob,Bash(git log *)", 1.5m))
{
    if (e.Type == "result") Console.WriteLine(e.Raw.GetProperty("result").GetString());
}
```

> ⚠️ Для `stream-json` в print mode CLI требует `--verbose` — так было в прежних версиях, сверь с docs/headless. На Windows исполняемый файл может называться `claude.exe` или быть `.cmd`-шимом npm — тогда `ProcessStartInfo("cmd", "/c claude ...")`. Код не компилировался.

### C#: вариант C — Messages API через официальный SDK (набросок)

```csharp
// dotnet add package Anthropic   — официальный C# SDK (v10+); API ниже ⚠️ написан по памяти, сверь с platform.claude.com
using Anthropic;

var client = new AnthropicClient();   // ключ из ANTHROPIC_API_KEY
var response = await client.Messages.Create(new()
{
    Model = "claude-sonnet-5-5",
    MaxTokens = 1024,
    Messages = [ new() { Role = "user", Content = "Classify this ticket: ..." } ],
});
Console.WriteLine(response.Content[0]);
```

Здесь agentic loop (вызов tool → результат → снова модель), permissions, compaction и аудит пишешь **сам**. Для классификации и чата это плюс (просто, предсказуемо), для «агента с руками» — минус (переизобретаешь Claude Code).

## Грабли

> [!warning] SDK подхватывает окружение разработчика
> Без явного `settingSources` агент в проде может загрузить user/project settings, hooks и CLAUDE.md с машины, где запущен. Для продукта — явный список или `[]`.

> [!warning] Встроенный Bash в продуктовом агенте
> Агенту анализа отчётов не нужен shell. `tools` — только нужные встроенные; лишнее убирай из доступности, а не только из разрешений.

> [!warning] «Свой Claude Code на C#»
> Писать agentic loop с файлами, shell, permissions и compaction на Messages API — месяцы работы и слабее результат. Для таких задач — SDK на TS/Python + .NET через MCP.

> [!warning] Нет лимитов
> `maxTurns`, `maxBudgetUsd`, таймаут процесса — обязательны в любом сервисе.

> [!warning] Модель зашита в код
> ID моделей меняются; выноси модель в конфиг (как в AI Education Plan — `anthropic.`-префикс в Bedrock, алиасы в CLI).

## 💡 Архитектор-угол

Решение «писать своего агента» — это **build vs buy** с теми же критериями: дифференцирует ли это продукт, кто будет поддерживать, сколько стоит эксплуатация. Для агентства на .NET самая устойчивая архитектура — **домен в .NET, оркестрация агента там, где лучший SDK**: доменные операции публикуются как MCP-сервер (тестируемый, с авторизацией и аудитом, переиспользуемый и в Claude Code разработчиков, и в агенте), а сам агент — тонкий слой на TS/Python или Claude Code. Так ты не привязываешь бизнес-логику к конкретному агентному фреймворку и можешь сменить его (или провайдера через Bedrock/Foundry), не трогая домен.

## Самопроверка

> [!question]- Чем Agent SDK отличается от Messages API?
> SDK даёт готовый agentic loop, встроенные tools, permissions, hooks, subagents, MCP и compaction — движок Claude Code. Messages API — один запрос к модели; цикл, tools и контроль пишешь сам.

> [!question]- Почему для продуктового агента важно явно задать `settingSources`?
> Чтобы агент не грузил settings, hooks и CLAUDE.md с машины/репозитория, где он запущен — иначе поведение зависит от окружения и может нарушить изоляцию.

> [!question]- Какой вариант интеграции для .NET-команды рекомендуется и почему?
> Доменная логика как MCP-сервер на C#, агент на TS/Python SDK (или Claude Code). Домен остаётся в .NET, тестируемый и переиспользуемый, а агентный слой — там, где есть официальный SDK.

> [!question]- Как сделать custom tool read-only и почему аннотации недостаточно?
> `readOnlyHint: true` — метаданные для планирования параллельных вызовов, а не принуждение. Read-only гарантирует только реализация handler'а и права учётки, с которой он ходит в систему.

> [!question]- Когда хватит `claude -p` вместо SDK?
> Когда это шаг процесса разработки или CI-утилита: вход — промпт, выход — JSON, без своего UI, состояния и сложной оркестрации.

## Задание

- [ ] Запустить TypeScript-агента triage на `agentlab-api` (TicketDesk с endpoint'ом `GET /tickets?slaBreached=true`).
- [ ] Вынести `get_breached_tickets` из TS в .NET MCP-сервер (по [[Этап 3 — MCP-трек (.NET Lead)]]) и подключить его к тому же агенту через `mcpServers` (stdio) — сравнить.
- [ ] Написать `ClaudeCli` (вариант B) и использовать в маленькой .NET-утилите «release notes из git log».
- [ ] Записать ADR «Агент для <сценарий>: Claude Code skill vs `claude -p` vs Agent SDK vs Messages API».
