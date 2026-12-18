[[08 — Parallel agents и worktrees|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Claude Agent SDK]]

# Урок 9 — Headless и CI

> [!summary] Коротко
> `claude -p` превращает агента в **команду**: вход — промпт, выход — текст или JSON, без человека. На этом строятся CI-шаги (ревью PR, генерация release notes, triage), scheduled-задачи (ночной аудит зависимостей) и fan-out (урок 8). Для GitHub есть готовые `claude-code-action` и managed **Code Review**; для GitLab — документированная интеграция (beta); для **Bitbucket — готового нет**, и если твоя команда живёт в Bitbucket (типичный случай для агентств), шаг в Bitbucket Pipelines собираем сами. Главное архитектурное правило unattended-режима: **нет человека — нет необратимых действий**, плюс жёсткие лимиты времени, бюджета и прав.

## Цель

Уметь запустить агента headless с правильными флагами, встроить его в pipeline (GitHub Actions и Bitbucket Pipelines), спроектировать безопасный unattended-запуск (Rule of Two, лимиты, Stop-gate) и выбрать между managed Code Review, action и своей сборкой.

## Термины

- **Print mode** — `claude -p "<prompt>"`: один запуск без интерактивного UI.
- **`--output-format json | stream-json`** — машиночитаемый результат (`result`, `session_id`, `is_error`, `total_cost_usd`, с `--json-schema` — `structured_output`).
- **`--bare`** — запуск без project hooks, skills, subagents, MCP, CLAUDE.md и auto memory — воспроизводимо для скриптов.
- **Unattended run** — запуск, где некому ответить; для него полезна стандартная преамбула (командная skill, условно `/unattended-run`).
- **Routine / scheduled task** — агент по расписанию.
- **Managed Code Review** — сервис Anthropic, ревьюит PR на GitHub (Team/Enterprise), читает `REVIEW.md` из base-ветки.

## Теория

### Флаги, которые нужны в CI

| Флаг | Зачем |
|---|---|
| `-p "…"` | Print mode |
| `--output-format json` | Парсить результат, стоимость, ошибку |
| `--json-schema '<schema>'` | Структурированный ответ (findings как JSON) |
| `--max-turns N` | Ограничить число шагов агента |
| `--max-budget-usd X` | Потолок стоимости запуска |
| `--permission-mode plan` / `acceptEdits` / `auto` | Сколько агенту можно без человека |
| `--allowedTools "Read,Grep,Bash(dotnet test *)"` | Явный список инструментов |
| `--permission-prompts none` | Отклонять всё, что потребовало бы вопроса (v2.1.259+) |
| `--append-system-prompt-file` | Добавить правила запуска (например, преамбулу unattended) |
| `--settings <file>` | Отдельные настройки для CI: Stop-gate, `autoMode` для этого запуска |
| `--bare` | Ничего из репозитория не грузить — когда репозиторий недоверенный |
| `--resume <id>` / `--continue` | Продолжить сессию (многошаговые сценарии) |

Факты сверены с docs/headless и docs/cli-reference 2026-12-18.

### Выбор механизма для ревью PR

Кратко, с поправкой на хостинг репозиториев:

| | Managed Code Review | `anthropics/claude-code-action@v1` | GitLab CI (beta) | Bitbucket Pipelines + `claude -p` |
|---|---|---|---|---|
| Хостинг | GitHub | GitHub | GitLab | Bitbucket |
| Кто поддерживает | Anthropic | Anthropic (action) | GitLab | **Вы сами** |
| Где выполняется | Инфраструктура Anthropic | Твои runners | Твои runners | Твои runners |
| Провайдер | Anthropic | API / Bedrock / Vertex / Foundry | API / Bedrock (OIDC) | Любой, через env |
| Ограничения | Team/Enterprise, не для ZDR/HIPAA | — | Beta | Публикация комментариев пишем сами |

### Архитектура безопасного unattended-запуска

```mermaid
flowchart LR
    TR[Триггер:<br/>PR, расписание, тег] --> J[CI job<br/>timeout 20 мин]
    J --> C[claude -p<br/>plan / allowedTools<br/>max-turns, max-budget]
    C --> O[JSON result<br/>findings]
    O --> P[Публикация:<br/>комментарии PR,<br/>артефакт, PR с фиксом]
    P --> H[Человек решает]
    subgraph Fence[Ограждения]
      S1[Нет prod-кредов]
      S2[Токен VCS: только comment / PR]
      S3[Stop-gate: /verify зелёный]
      S4[Rule of Two]
    end
    Fence -.-> C
```

Rule of Two для CI: ревью PR из **форка** (недоверенный код и описание) + токен с правом push + секреты в env = классическая эксфильтрация. Поэтому: PR из форков не ревьюим автоматически (managed Code Review их и так пропускает), токен — минимальный, секретов в job нет, кроме ключа модели.

### Что автоматизировать в агентстве

| Задача | Триггер | Выход |
|---|---|---|
| Ревью PR по `REVIEW.md` | PR opened / ready | Комментарии + сводка |
| Release notes из коммитов и тикетов | Тег | Markdown-артефакт |
| Аудит зависимостей и CVE (`dotnet list package --vulnerable`) | Еженедельно | PR с апдейтами (только PR) |
| Rot-check CLAUDE.md | Ежемесячно | PR с предложениями (skill rot-check) |
| Triage ошибок из логов | Расписание / алерт | Комментарий в Jira, **без** правок кода |
| Проверка uSync-дрейфа | PR | Комментарий, если doc type изменён без uSync |

## Практика

### GitHub Actions — минимальный workflow ревью

```yaml
# .github/workflows/claude-review.yml
name: claude-review
on:
  pull_request:
    types: [opened, ready_for_review]
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    if: github.event.pull_request.head.repo.full_name == github.repository   # не из форков
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: anthropics/claude-code-action@v1
        with:
          anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          trigger_phrase: "@claude-ci"          # не конфликтовать с managed `@claude review`
          prompt: |
            Review this PR against REVIEW.md and CLAUDE.md. Post inline comments only for
            Important findings, max 5 nits. Do not push commits.
          claude_args: "--max-turns 30 --allowedTools Read,Grep,Glob,Bash(git diff *)"
```

> ⚠️ Inputs `prompt`, `claude_args`, `anthropic_api_key`, `trigger_phrase` подтверждены в docs/github-actions; точную семантику `trigger_phrase` при наличии `prompt` проверь там же.

### Bitbucket Pipelines — своя сборка

Случай команды на Bitbucket. Шаг получает diff, запускает Claude headless со структурированным выводом и публикует комментарии через Bitbucket REST API.

```yaml
# bitbucket-pipelines.yml (фрагмент)
pipelines:
  pull-requests:
    '**':
      - step:
          name: Claude review
          image: mcr.microsoft.com/dotnet/sdk:10.0
          max-time: 20
          script:
            - curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y nodejs
            - npm install -g @anthropic-ai/claude-code
            - git fetch origin $BITBUCKET_PR_DESTINATION_BRANCH
            - git diff origin/$BITBUCKET_PR_DESTINATION_BRANCH...HEAD > pr.diff
            - >
              claude -p "Review pr.diff against REVIEW.md and CLAUDE.md. Report only real defects."
              --output-format json
              --json-schema "$(cat .ci/review-schema.json)"
              --permission-mode plan
              --allowedTools "Read,Grep,Glob"
              --max-turns 30 --max-budget-usd 3
              > review.json
            - dotnet run .ci/post-review.cs -- review.json
          artifacts: [review.json]
```

`.ci/review-schema.json`:

```json
{
  "type": "object",
  "properties": {
    "findings": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "severity": { "enum": ["important", "nit"] },
          "file": { "type": "string" },
          "line": { "type": "integer" },
          "message": { "type": "string" }
        },
        "required": ["severity", "file", "line", "message"]
      }
    }
  },
  "required": ["findings"]
}
```

`.ci/post-review.cs` — публикация inline-комментариев (.NET 10 file-based app):

```csharp
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

var doc = JsonDocument.Parse(await File.ReadAllTextAsync(args[0])).RootElement;
if (doc.GetProperty("is_error").GetBoolean()) { Console.Error.WriteLine("Claude run failed"); return 1; }

var findings = doc.GetProperty("structured_output").GetProperty("findings").EnumerateArray().ToList();
var ws = Environment.GetEnvironmentVariable("BITBUCKET_WORKSPACE");
var repo = Environment.GetEnvironmentVariable("BITBUCKET_REPO_SLUG");
var pr = Environment.GetEnvironmentVariable("BITBUCKET_PR_ID");
var token = Environment.GetEnvironmentVariable("BB_REVIEW_TOKEN"); // repo access token: pull requests write only

using var http = new HttpClient { BaseAddress = new Uri("https://api.bitbucket.org/2.0/") };
http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);

foreach (var f in findings.Take(15))
{
    var body = new
    {
        content = new { raw = $"**{f.GetProperty("severity").GetString()}** — {f.GetProperty("message").GetString()}\n\n_Claude CI review_" },
        inline = new { path = f.GetProperty("file").GetString(), to = f.GetProperty("line").GetInt32() }
    };
    var resp = await http.PostAsJsonAsync($"repositories/{ws}/{repo}/pullrequests/{pr}/comments", body);
    if (!resp.IsSuccessStatusCode) Console.Error.WriteLine($"{resp.StatusCode}: {await resp.Content.ReadAsStringAsync()}");
}

Console.WriteLine($"Posted {Math.Min(findings.Count, 15)} of {findings.Count} findings; cost ${doc.GetProperty("total_cost_usd").GetDouble():F2}");
return 0;
```

> ⚠️ Bitbucket API (`/pullrequests/{id}/comments`, поле `inline.to`) и установка Claude Code через npm в образе — по памяти, не проверялись; npm-пакет `@anthropic-ai/claude-code` сверь с docs/setup (есть и нативный установщик). Ключ модели — secured variable `ANTHROPIC_API_KEY`; для Bedrock — переменные AWS через OIDC.

### Unattended-задача по расписанию

```bash
claude -p "/unattended-run Update vulnerable NuGet packages reported by 'dotnet list package --vulnerable', one PR per package, run /verify before each PR" \
  --settings .ci/unattended-settings.json \
  --permission-mode auto \
  --max-budget-usd 10 --max-turns 150 \
  --output-format json > run.json
```

`.ci/unattended-settings.json` — тот самый Stop-gate, который не кладут в общий settings (урок 5), плюс `autoMode` для этого запуска (через `--settings` классификатор его читает).

## Грабли

> [!warning] Секреты в job ревью форков
> PR из форка может изменить скрипты сборки или подсунуть инструкции в описание. Автоматический агент — только для веток своего репозитория.

> [!warning] Нет таймаута и бюджета
> Агент в цикле ретраев может работать час. `max-time` в pipeline + `--max-turns` + `--max-budget-usd`.

> [!warning] Конфликт триггеров
> Managed Code Review и action с дефолтным `@claude` реагируют на одну фразу. Разведи `trigger_phrase`.

> [!warning] Агент коммитит в main
> Unattended-агент открывает только PR. Права токена — минимальные; branch protection — на сервере.

> [!warning] Шумные комментарии
> 40 nits на PR — люди перестают читать. Лимит на nits, только Important inline, остальное — в сводку.

## 💡 Архитектор-угол

Headless-агент — это **сервис без SLA**: недетерминированный, платный за вызов, с переменной латентностью. Проектируй вокруг него как вокруг ненадёжной зависимости: таймауты, бюджеты, идемпотентная публикация (повторный запуск не дублирует комментарии — помечай свои комментарии и обновляй, а не создавай), структурированный выход со схемой, метрики (стоимость/запуск, доля полезных находок). И правило необратимости: всё, что агент производит в CI, должно быть **предложением** (комментарий, PR, артефакт), которое принимает человек. Для клиентов на Bitbucket и с ZDR своя сборка — не временный костыль, а продукт агентства, и к нему нужны ADR и владелец.

## Самопроверка

> [!question]- Зачем `--json-schema` в CI?
> Получить структурированный `structured_output` вместо свободного текста: его можно валидировать, публиковать построчно и считать метрики.

> [!question]- Почему Stop-gate передают через `--settings` в CI, а не в `.claude/settings.json`?
> Он нужен только в unattended-запусках и мешает интерактивной работе; плюс `autoMode` классификатор читает из `--settings`, но не из project settings.

> [!question]- Какие три ограничения обязательны для любого unattended-запуска?
> Жёсткий таймаут/бюджет (job + `--max-turns`/`--max-budget-usd`), минимальные права (allowedTools, токены, нет prod-кредов) и отсутствие необратимых действий (только PR/комментарии/артефакты).

> [!question]- Почему для Bitbucket нужна своя сборка и что в ней самое рискованное?
> Ни managed Code Review, ни action не поддерживают Bitbucket. Риски — токен с лишними правами, ревью недоверенных PR, дублирование комментариев и отсутствие лимитов стоимости.

> [!question]- Когда использовать `--bare`?
> Когда нужно воспроизводимое поведение без влияния репозитория (hooks, skills, CLAUDE.md, MCP), например при обработке недоверенного репозитория или в утилитных скриптах.

## Задание

- [ ] Сделать в `agentlab-api` Bitbucket-шаг ревью (или GitHub-workflow, если песочница на GitHub) с `--json-schema` и публикацией комментариев.
- [ ] Прогнать на 3 PR с заранее посаженными дефектами (SQL injection, пропущенная авторизация, N+1); записать recall, стоимость, время.
- [ ] Настроить одну scheduled-задачу (аудит уязвимых пакетов) с преамбулой unattended, бюджетом и Stop-gate.
- [ ] Записать ADR «Ревью PR в Bitbucket: своя сборка vs переезд на GitHub vs без AI-ревью».
