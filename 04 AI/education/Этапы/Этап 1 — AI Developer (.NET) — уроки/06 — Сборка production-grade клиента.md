[[Этап 1 — AI Developer (.NET)|← Этап 1]] · [[05 — Middleware — retry и устойчивость|← День 5]] · [[07 — Автоматический tool calling|День 7 →]]

# День 6. Сборка production-grade клиента

⏱️ 2–3 ч · Неделя 1 · выходной

> [!summary] Коротко
> За пять дней у тебя накопилось пять кусочков: `ChatClientBuilder` и `ChatOptions` (день 1), логирование (день 2), кэш ответов (день 3), телеметрия (день 4), retry (день 5). Сейчас они живут в фабрике учебного консольного приложения. Но впереди ещё два проекта — помощник по документации и анализатор резюме — и в каждом понадобится ровно такой же клиент.
>
> Сегодня ты соберёшь всё в **одну цепочку в правильном порядке** — UseLogging → UseOpenTelemetry → ConfigureOptions → выборочный кэш → FunctionInvocation → UsageLogging → Resilience → драйвер — и вынесешь её в отдельную библиотеку **`AiCore`** с одной точкой входа: `services.AddLlmClient(configuration)`. Проекты будут подключать её как локальный NuGet-пакет. Главная мысль дня — **порядок слоёв важен**: от него зависит, что видит телеметрия, что попадает в кэш и что повторяется при сбое.

## Цель

После урока ты сможешь:

1. Собрать пайплайн Logging → OpenTelemetry → ConfigureOptions → выборочный кэш → FunctionInvocation → UsageLogging → Resilience → провайдер и объяснить роль каждой позиции.
2. Объяснить, почему retry стоит **внутри** цикла инструментов, а не снаружи, как было в исходном плане.
3. Вынести клиент в библиотеку `AiCore` с методом `AddLlmClient(IConfiguration)` и опциями из конфигурации.
4. Упаковать библиотеку в локальный NuGet-пакет (`dotnet pack` → `ai-foundations/artifacts/`, для локальной разработки ещё и в `~/nuget-local`) и подключить его в другом проекте.
5. Проверить пайплайн «снаружи»: один вопрос → видно лог, span, кэш-хит на повторе и повторы при хаосе.

## Где мы в курсе и зачем этот урок

Это сборочный день Недели 1. Ничего принципиально нового — только соединение и упаковка того, что ты уже сделал:

- [[01 — Архитектура IChatClient и ChatOptions|день 1]] — `ChatClientBuilder`, decorator pattern, `CreateInner` и `.ConfigureOptions(o => o.MaxOutputTokens ??= 800)`;
- [[02 — Middleware — логирование|день 2]] — `.UseLogging()` и свой `UsageLoggingChatClient` (одна строка на вызов модели: модель, finish reason, токены, время);
- [[03 — Middleware — кэширование ответов|день 3]] — `SelectiveCachingChatClient` (кэширует только при Temperature 0 и без инструментов, TTL 24 ч, ключ с моделью и `prompts-v1`);
- [[04 — Middleware — телеметрия OpenTelemetry|день 4]] — `.UseOpenTelemetry()`;
- [[05 — Middleware — retry и устойчивость|день 5]] — `ResilientChatClient` и `.UseResilience()`.

Проблема, которую решаем: если каждый следующий проект будет копировать фабрику, через месяц у тебя будет три фабрики с разными политиками повторов и разным порядком слоёв. Нужна **одна** библиотека, которую исправляют в одном месте.

| Результат урока | Где используется |
|---|---|
| Порядок слоёв и его обоснование | [[07 — Автоматический tool calling\|день 7]]: `UseFunctionInvocation` оживает на своём месте; [[12 — Демо — tools, structured output и валидация\|день 12]] |
| Библиотека `AiCore`: `ChatClientFactory.CreateInner` + `AddLlmClient(config)` | [[13 — Anthropic Claude напрямую\|дни 13]]–[[18 — Матрица провайдеров\|18]]: новые провайдеры добавляются в одну фабрику |
| Параметр `functionInvocation: false` | [[19 — Semantic Kernel — введение\|дни 19]]–[[21 — Microsoft Agent Framework — обзор\|21]]: SK и Agent Framework крутят цикл инструментов сами |
| Локальный пакет `AiCore` 0.1.0 | Проект 1 ([[26 — Проект 1 — CLI, конфиг и сборка\|день 26]]), Проект 2 ([[28 — Проект 2 — дизайн анализатора резюме\|день 28]], [[34 — Проект 2 — README и деплой\|34]]) |
| Заметка `Configured client.md` | Capstone, [[35 — Capstone Этапа 1 — ревизия, mock-интервью, ретро\|день 35]] |

## Термины

- **Pipeline / луковица** — цепочка декораторов вокруг драйвера провайдера. Каждый слой — `IChatClient`, который вызывает следующий. В Shop: запрос покупателя проходит логирование, телеметрию, кэш, цикл инструментов, retry и только потом уходит к Claude.
- **Inner client / driver** (внутренний клиент, драйвер) — `IChatClient` конкретного провайдера без всяких слоёв: Anthropic, Bedrock, OpenAI. В `AiCore` его создаёт ровно один метод — `ChatClientFactory.CreateInner(config)`.
- **Outermost / innermost** (внешний / внутренний слой) — первый `.Use…()` в `ChatClientBuilder` — самый внешний: его вызывают первым, и он видит всё, что происходит внутри. Последний `.Use…()` — ближе всего к драйверу. Как порядок `app.Use…()` в ASP.NET Core.
- **Composition root** — единственное место приложения, где собираются зависимости. Для LLM-клиента это `AddLlmClient`: остальной код просит у DI `IChatClient` и не знает, из чего он собран.
- **Options pattern** — привязка секции конфигурации к типизированному классу (`LlmOptions`) через `AddOptions<T>().Bind(...)`, с валидацией на старте.
- **Class library / NuGet package** — `AiCore` как отдельный проект `.csproj`, упакованный командой `dotnet pack` в `.nupkg`.
- **Local NuGet feed** — обычная папка на диске (`~/nuget-local`), зарегистрированная как источник пакетов. Пакеты из неё ставятся так же, как с nuget.org.
- **Stub tool** (заглушка инструмента) — в исходном плане дня FunctionInvocation подключён «заглушкой»: слой уже стоит в пайплайне, но настоящие инструменты появятся в [[07 — Автоматический tool calling|день 7]].

## Теория

### 1. Почему порядок слоёв — архитектурное решение

Возьмём один вопрос покупателя Shop: «Где мой заказ 1042 и можно ли его вернуть?». С инструментами (день 7) он превращается в несколько вызовов модели. Посмотрим, что видит каждый слой при таком порядке:

```csharp
var client = new ChatClientBuilder(inner)
    .UseLogging()                                         // 1 outermost: sees the whole user request
    .UseOpenTelemetry(sourceName: "AiFoundations")        // 2 span covers everything below
    .ConfigureOptions(o => o.MaxOutputTokens ??= 800)     // 3 defaults before the cache key is computed
    .Use(i => new SelectiveCachingChatClient(i, cache, TimeSpan.FromHours(24)))   // 4 a cache hit skips everything below
    .UseFunctionInvocation()                              // 5 tool loop: several model calls per request
    .Use((i, sp) => new UsageLoggingChatClient(i, sp.GetRequiredService<ILogger<UsageLoggingChatClient>>())) // 6 one line per model call
    .UseResilience(pipeline)                              // 7 innermost: retries ONE model call
    .Build(services);
```

```mermaid
flowchart LR
    U[ChatSession] --> L[Logging]
    L --> T[OpenTelemetry]
    T --> O[ConfigureOptions]
    O --> C{Selective cache}
    C -- hit --> O
    C -- miss --> F[FunctionInvocation]
    F -->|вызов модели| UL[UsageLogging]
    UL --> R[Resilience]
    R --> P[Драйвер Anthropic]
    P --> R
    R --> UL
    UL --> F
    F -->|tool call| G[GetOrderStatus]
    G --> F
```

Слой за слоем:

1. **Logging (`UseLogging`) — снаружи всех.** Видит запрос ровно так, как его отправил `ChatSession`, и итоговый ответ. Одна запись на вопрос покупателя — то, что нужно для разбора «что спросили и что ответили».
2. **OpenTelemetry — сразу за логированием.** Span охватывает всё: кэш, все вызовы модели и инструменты. Длительность = ровно то, что ощущает пользователь, включая повторы. (Почему это так и чем опасно для подсчёта стоимости — [[04 — Middleware — телеметрия OpenTelemetry|день 4]].)
3. **ConfigureOptions — до кэша.** Подставляет значения по умолчанию (`MaxOutputTokens ??= 800` из [[01 — Архитектура IChatClient и ChatOptions|дня 1]]; в `AiCore` — из конфига). Он должен стоять **до** кэша: опции входят в ключ кэша, и если дефолт подставить после, одинаковые по смыслу запросы получат разные ключи.
4. **Выборочный кэш (`SelectiveCachingChatClient`) — до цикла инструментов.** Ключ считается по исходным сообщениям покупателя, модели и версии промптов (`prompts-v1`). При кэш-хите ни инструменты, ни модель не вызываются. Кэш сам решает, что кэшировать: только запросы с Temperature 0 и **без инструментов** ([[03 — Middleware — кэширование ответов|день 3]]). Поэтому вопрос «где мой заказ 1042?» (идёт с `GetOrderStatus` в `Tools`) не кэшируется никогда, а разбор отзыва в `ReviewAnalyzer` — кэшируется. Мы выбираем его, а не обычный `UseDistributedCache`: обычный кэш вернул бы вчерашний статус заказа.
5. **FunctionInvocation — внутри кэша.** Крутит цикл «модель просит инструмент → выполняем → снова модель». Один запрос сверху = несколько вызовов вниз. Подключается, только если `functionInvocation: true` (по умолчанию).
6. **UsageLogging (`UsageLoggingChatClient`) — внутри цикла инструментов.** Пишет одну строку Information на **каждый** вызов модели: модель, finish reason, input/output токены, время ([[02 — Middleware — логирование|день 2]]). Снаружи цикла он видел бы только сумму за весь вопрос и не показал бы, какой шаг дорогой. Он стоит снаружи retry, поэтому пишет одну строку на логический вызов, а повторы видны отдельно в предупреждениях `LLM retry`.
7. **Resilience — самый внутренний, прямо перед драйвером.** Повторяет **один** упавший вызов модели. Уже выполненные инструменты не повторяются.

### 2. Исходный порядок плана и почему мы его поменяли

В исходном плане Этапа 1 порядок был такой: Logging → Telemetry → Caching → **Resilience → FunctionInvocation** → провайдер. То есть retry снаружи цикла инструментов. Чем это плохо, видно на сценарии:

1. Модель просит `GetOrderStatus("1042")` — выполняем, «в пути, доставка завтра».
2. Модель просит `CreateReturnRequest("1042", Damaged)` ([[08 — Проектирование инструментов|день 8]]) — в `returns.jsonl` записана заявка.
3. Финальный вызов модели падает с `529`.

| | Retry снаружи FunctionInvocation (исходный план) | Retry внутри (наш порядок) |
|---|---|---|
| Что повторяется | Весь запрос с шага 1 | Только шаг 3 |
| Вызовов инструментов | 4 (два дубля) | 2 |
| Заявок на возврат | **2** — дубль | 1 |
| Вызовов модели после сбоя | 3 | 1 |
| Стоимость сбоя | высокая | минимальная |

Колонки читаются так: слева — что происходит, если повторяется вся работа цикла, справа — если повторяется только упавший сетевой вызов. Правая колонка лучше по всем строкам. Общее правило из распределённых систем: **повторяй самую маленькую операцию, которая упала, а не всю бизнес-операцию** — иначе повторяешь и побочные эффекты ([[Distributed Systems Resilience — курс/05 — Idempotency для безопасного retry|курс Distributed Systems Resilience, урок 5]]).

Есть ли плюс у исходного порядка? Один: если модель вернула битый tool call, внешний retry «перезапустит» весь диалог. Но это не транзиентная ошибка, и её правильно обрабатывать валидацией ([[10 — Валидация и обработка ошибок вывода|день 10]]), а не сетевыми повторами.

> [!tip] Запомни мнемонику
> «Наблюдатели снаружи, экономия посередине, провайдер внутри». Логи и телеметрия — первыми, дефолты и кэш — до дорогой работы, цикл инструментов — дальше, поштучный учёт и retry — у самого провайдера.

### 3. Почему отдельная библиотека, а не копия фабрики

Представь, что через месяц провайдер меняет поведение: начинает присылать `Retry-After` в другом формате. Если фабрика скопирована в три проекта — правишь три раза и забываешь один. Если она в `AiCore` — правишь один раз, поднимаешь версию пакета до `0.1.1`, обновляешь зависимость в проектах.

Это та же идея, что внутренние платформенные пакеты в больших компаниях: «как правильно вызывать LLM» — решение платформы, а не каждой команды. На учебном уровне достаточно локальной папки-фида. В реальной команде это внутренний NuGet-фид (Azure Artifacts, GitHub Packages, AWS CodeArtifact).

Альтернатива — `ProjectReference` через git submodule: проекты включают исходники `AiCore` напрямую. Проще отлаживать, но версии размываются: каждый проект живёт на «каком-то коммите». Для двух учебных проектов годится любой вариант; мы выбираем пакет, потому что он учит версионированию.

### 4. Что настраивается снаружи, а что зашито

Хорошая библиотека даёт настроить то, что отличается между проектами, и прячет то, что должно быть одинаковым.

| Параметр | Где задаётся | Почему |
|---|---|---|
| Провайдер, модель | конфиг `Llm:Provider`, `Llm:Model` | Меняется между проектами и окружениями (день 18) |
| Лимит ответа по умолчанию | конфиг `Llm:MaxOutputTokens` (800) | Чату нужно немного, анализу резюме — больше |
| Ключи, регион | User Secrets / переменные окружения (`Anthropic:ApiKey`, `Bedrock:Region`) | Секреты не в коде и не в `appsettings.json` |
| Кэш вкл/выкл | конфиг `Llm:Cache:Enabled` | Для A/B-замеров промптов ([[11 — Промпт-шаблоны и замер few-shot\|день 11]]) кэш мешает — его выключают |
| Что кэшировать | зашито в `SelectiveCachingChatClient` | Temperature 0 и без инструментов — иначе кэш опасен |
| Имя источника телеметрии | конфиг `Llm:TelemetrySource` | Чтобы в мониторинге различать проекты |
| Свой цикл инструментов или нет | параметр `functionInvocation` в `AddLlmClient` | SK и Agent Framework крутят цикл сами (дни 19–21) |
| Политика retry (3 / 2 с / jitter / `Retry-After`) | зашита в `AiCore` | Должна быть одинаковой везде; меняется через новую версию пакета |
| Порядок слоёв | зашит в `AiCore` | Это и есть смысл библиотеки |

Колонка «Почему» отвечает на главный вопрос дизайна библиотеки: если параметр законно отличается между проектами — он в конфиге; если отличие было бы ошибкой — он зашит.

## Практика

### Шаг 1. Создаём `AiCore` и переносим код

```bash
cd ai-foundations
dotnet new classlib -n AiCore -o src/AiCore -f net10.0
dotnet sln add src/AiCore
cd src/AiCore
dotnet add package Microsoft.Extensions.AI
dotnet add package Microsoft.Extensions.Caching.Memory
dotnet add package Microsoft.Extensions.Options.ConfigurationExtensions
dotnet add package Microsoft.Extensions.Options.DataAnnotations
dotnet add package Polly.Core
dotnet add package Anthropic          # ⚠️ официальный NuGet Anthropic, драйвер для IChatClient
cd ../AiFoundations
dotnet add reference ../AiCore        # пока ProjectReference, пакет — на шаге 5
```

Перенеси в `src/AiCore/` из `AiFoundations/Llm/`: `ChatClientFactory.cs`, `UsageLoggingChatClient.cs` (день 2), `SelectiveCachingChatClient.cs` (день 3), `ResilientChatClient.cs` + `ResilientChatClient.Classifier.cs`, `LlmResilience.cs`, `ChaosChatClient.cs` (день 5). Поменяй namespace на `AiCore`.

**Что заметить:** в `AiCore` нет ничего про Shop — ни промптов, ни инструментов, ни правил возврата. Библиотека знает только «как вызывать модель». Shop-специфика остаётся в `AiFoundations`.

### Шаг 2. Опции и фабрика драйвера

```csharp
namespace AiCore;

public sealed class LlmOptions
{
    public const string Section = "Llm";

    public required string Provider { get; init; }          // Anthropic | Bedrock | OpenAI | AzureOpenAI | Chaos
    public required string Model { get; init; }             // например claude-haiku-5-5
    public int MaxOutputTokens { get; init; } = 800;        // лимит ответа по умолчанию (как в дне 1)
    public LlmCacheOptions Cache { get; init; } = new();    // Llm:Cache:Enabled
    public string TelemetrySource { get; init; } = "AiCore";
}

public sealed class LlmCacheOptions
{
    public bool Enabled { get; init; } = true;              // выборочный кэш безопасен, поэтому включён по умолчанию
}
```

Фабрика теперь делает **одно**: создаёт драйвер провайдера. Всё, что раньше в Этапе 0 и днях 1–5 навешивалось в ней же (`ChatClientBuilder`, логирование, `UseFunctionInvocation`), переезжает в `AddLlmClient`:

```csharp
namespace AiCore;

public static class ChatClientFactory
{
    /// Только драйвер провайдера, без middleware. Пайплайн собирает AddLlmClient.
    public static IChatClient CreateInner(IConfiguration config)
    {
        var opts = config.GetSection(LlmOptions.Section).Get<LlmOptions>()
                   ?? throw new InvalidOperationException("Секция Llm не найдена");

        return opts.Provider switch
        {
            // ⚠️ сверь точные имена типов с README официального NuGet Anthropic
            "Anthropic" => new Anthropic.AnthropicClient(new() { ApiKey = Require(config, "Anthropic:ApiKey") })
                               .AsIChatClient(opts.Model),
            "Chaos" => new ChaosChatClient(failTimes: 2),
            // ветки Bedrock / OpenAI / AzureOpenAI добавятся в днях 16–17
            _ => throw new NotSupportedException($"Провайдер {opts.Provider} не поддержан")
        };
    }

    private static string Require(IConfiguration config, string key) =>
        config[key] ?? throw new InvalidOperationException(
            $"Нет ключа. Выполни: dotnet user-secrets set \"{key}\" \"...\"");
}
```

`appsettings.json` в `AiFoundations`:

```json
{
  "Llm": {
    "Provider": "Anthropic",
    "Model": "claude-haiku-5-5",
    "MaxOutputTokens": 800,
    "Cache": { "Enabled": true },
    "TelemetrySource": "AiFoundations"
  }
}
```

**Что заметить:** в Этапе 0 `LlmOptions` был record из двух полей; теперь это класс опций с `required`-полями и значениями по умолчанию. Ключ API по-прежнему **не** здесь — он в User Secrets (`Anthropic:ApiKey`). Метод называется `CreateInner`, потому что возвращает внутренний клиент луковицы — в днях 13–18 провайдеры будут добавляться только сюда.

### Шаг 3. Точка входа `AddLlmClient`

```csharp
using Microsoft.Extensions.AI;
using Microsoft.Extensions.Caching.Distributed;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace AiCore;

public static class LlmServiceCollectionExtensions
{
    public static ChatClientBuilder AddLlmClient(
        this IServiceCollection services, IConfiguration config, bool functionInvocation = true)
    {
        services.AddOptions<LlmOptions>()
            .Bind(config.GetSection(LlmOptions.Section))
            .Validate(o => !string.IsNullOrWhiteSpace(o.Model), "Llm:Model не задан")
            .ValidateOnStart();

        services.AddLogging();
        services.AddDistributedMemoryCache();   // dev-кэш; в проде проект регистрирует Redis

        var builder = services.AddChatClient(_ => ChatClientFactory.CreateInner(config))
            .UseLogging()
            .UseOpenTelemetry(configure: c => c.EnableSensitiveData = false) // ⚠️ sourceName см. ниже
            .ConfigureOptions(o => o.MaxOutputTokens ??=
                config.GetSection(LlmOptions.Section).Get<LlmOptions>()?.MaxOutputTokens ?? 800)
            .Use((inner, sp) =>
            {
                var opts = sp.GetRequiredService<IOptions<LlmOptions>>().Value;
                return opts.Cache.Enabled
                    ? new SelectiveCachingChatClient(inner, sp.GetRequiredService<IDistributedCache>(), TimeSpan.FromHours(24))
                    : inner;                                    // Llm:Cache:Enabled = false — слоя нет
            });

        if (functionInvocation)
            builder.UseFunctionInvocation();

        return builder
            .Use((inner, sp) => new UsageLoggingChatClient(inner, sp.GetRequiredService<ILogger<UsageLoggingChatClient>>()))
            .Use((inner, sp) => new ResilientChatClient(inner,
                LlmResilience.CreatePipeline(sp.GetRequiredService<ILoggerFactory>().CreateLogger("AiCore.Resilience"))));
    }
}
```

**Что заметить:**
- `CreateInner` создаёт только драйвер; весь порядок слоёв — здесь, в одном месте;
- метод возвращает `ChatClientBuilder` — проект может дописать свои слои **снаружи** (например, аудит), но не может сломать внутренний порядок;
- кэш читает флаг `Llm:Cache:Enabled`: если `false`, слой просто возвращает `inner` — в луковице его нет (так делают при A/B-замерах промптов в [[11 — Промпт-шаблоны и замер few-shot|день 11]], чтобы каждая попытка реально шла в модель); если `true` — `SelectiveCachingChatClient` сам пропускает запросы с Temperature > 0 или с инструментами;
- `functionInvocation: false` убирает наш цикл инструментов: Semantic Kernel и Agent Framework (дни 19–21) крутят его сами, и два цикла друг в друге дали бы двойные вызовы;
- `ValidateOnStart` роняет приложение при запуске, если в конфиге нет модели, — а не при первом вопросе покупателя;
- `ConfigureOptions` подставляет `MaxOutputTokens` из конфига, только если вызывающий код не задал своё значение (`??=`); стоит до кэша, потому что опции входят в ключ кэша;
- `UsageLoggingChatClient` — внутри цикла инструментов (строка на каждый вызов модели), но снаружи retry;
- имя источника телеметрии: найди в своей версии пакета, как передать `sourceName` из опций (перегрузка с `IServiceProvider` или чтение `IOptions` внутри `Use`) ⚠️; подпиши то же имя в `AddSource` проекта (грабли дня 4);
- `EnableSensitiveData = false` зашит: библиотека не даёт случайно включить промпты в телеметрию прода;
- `UseFunctionInvocation()` стоит уже сейчас — это та самая «заглушка» исходного плана: пока в `ChatOptions.Tools` пусто, слой ничего не делает. В день 7 он оживёт без правки `AiCore`.

`Program.cs` в `AiFoundations` становится коротким:

```csharp
var builder = Host.CreateApplicationBuilder(args);
builder.Configuration.AddUserSecrets<Program>();

builder.Services.AddLlmClient(builder.Configuration);

builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("ai-foundations"))
    .WithTracing(t => t.AddSource("AiFoundations").AddConsoleExporter())
    .WithMetrics(m => m.AddMeter("AiFoundations").AddConsoleExporter());

builder.Services.AddSingleton(_ => new HistoryTrimmer(maxTokens: 4_000));
builder.Services.AddTransient<ChatSession>();
builder.Services.AddTransient<ReviewAnalyzer>();
builder.Services.AddTransient<TermExplainer>();

using var host = builder.Build();
await host.Services.GetRequiredService<ChatSession>().RunAsync();
```

**Что заметить:** ни одного упоминания Anthropic, Polly или кэша в приложении. `ChatSession`, `ReviewAnalyzer` и `TermExplainer` получают `IChatClient` через конструктор и не знают, что внутри пять слоёв.

### Шаг 4. Проверка снаружи: пять сценариев

| Сценарий | Конфиг | Ожидание в логах / трейсе |
|---|---|---|
| Разбор отзыва (`ReviewAnalyzer`, Temperature 0) | `Provider=Anthropic`, `Cache:Enabled=true` | 1 запись `UseLogging`, 1 строка `UsageLogging`, 1 span ≈ 1–2 с ⚠️ |
| Тот же отзыв повторно | то же | span ≈ миллисекунды, строки `UsageLogging` нет — до модели не дошли |
| «Где мой заказ 1042?» дважды (с инструментами, день 7) | то же | оба раза модель вызывается: кэш пропускает запросы с `Tools` |
| Сбой провайдера | `Provider=Chaos` (2 × `429`) | 2 строки `LLM retry`, ответ, span ≈ 5 с |
| Нет модели в конфиге | убери `Llm:Model` | падение **на старте** с `Llm:Model не задан` |

**Что заметить:** второй и третий сценарии показывают, почему мы выбрали выборочный кэш. Разбор отзыва зависит только от текста отзыва — кэш уместен и экономит деньги. «Где мой заказ 1042?» зависит от живого статуса — и выборочный кэш его не трогает, потому что запрос идёт с инструментами. Обычный `UseDistributedCache` вернул бы вчерашний статус. Строка `UsageLogging` — лучший индикатор «дошли ли до модели»: при кэш-хите её нет. (Третий сценарий станет проверяемым в день 7, когда появятся инструменты; до тех пор сыграй его с Temperature 1 — тоже без кэша.)

### Шаг 5. Локальный NuGet-пакет

В `src/AiCore/AiCore.csproj` добавь метаданные пакета:

```xml
<PropertyGroup>
  <PackageId>AiCore</PackageId>
  <Version>0.1.0</Version>
  <Description>Production-grade IChatClient: logging, OpenTelemetry, cache, function invocation, resilience.</Description>
  <GenerateDocumentationFile>true</GenerateDocumentationFile>
</PropertyGroup>
```

Упакуй и зарегистрируй локальный фид:

```bash
dotnet pack src/AiCore -c Release -o artifacts        # → ai-foundations/artifacts/AiCore.0.1.0.nupkg

# по желанию, для локальной разработки: тот же пакет в общий локальный фид
mkdir -p ~/nuget-local
cp artifacts/AiCore.0.1.0.nupkg ~/nuget-local/
dotnet nuget add source ~/nuget-local --name local     # один раз на машине
```

Проверь в пустом проекте (в любой временной папке вне репозитория), что пакет ставится:

```bash
dotnet new console -n AiCoreSmoke
cd AiCoreSmoke
dotnet add package AiCore --version 0.1.0 --source local
```

**Что заметить:**
- `artifacts/` — каноническое место пакета: репозитории проектов копируют его оттуда (`../ai-foundations/artifacts/AiCore.0.1.0.nupkg`); добавь `artifacts/` в `.gitignore` `ai-foundations`;
- на Windows `~/nuget-local` — это `%USERPROFILE%\nuget-local`; путь можно указать абсолютным;
- каждое изменение `AiCore` = новая версия (`0.1.1`). Переупаковать ту же версию — путь к странным ошибкам: NuGet кэширует пакеты в `~/.nuget/packages` по номеру версии.

> [!tip] Для Docker и CI — пакет внутри репозитория
> Папка `~/nuget-local` есть только на твоей машине: в Docker-сборке или в CI её нет. Поэтому для сборки в Docker/CI скопируй `.nupkg` из `ai-foundations/artifacts/` в `packages/` репо-потребителя и пропиши этот путь в `nuget.config` — так сделаем в днях 28 и 34:
> ```xml
> <configuration>
>   <packageSources>
>     <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
>     <add key="local" value="./packages" />
>   </packageSources>
> </configuration>
> ```

> [!note] Альтернатива: git submodule + ProjectReference
> `git submodule add <url ai-foundations> external/ai-foundations` и `dotnet add reference external/ai-foundations/src/AiCore`. Плюс — можно отлаживать и править `AiCore` прямо из проекта. Минус — версия = коммит submodule, легко забыть обновить. Для этапа выбираем пакет; если выбрал submodule — опиши решение в заметке.

## Грабли

> [!warning] Retry снаружи цикла инструментов
> **Симптом:** после сбоя провайдера дублируются действия инструментов (две заявки на возврат). **Почему:** `UseResilience` стоит до `UseFunctionInvocation` и повторяет весь цикл. **Что делать:** retry — последним, прямо перед драйвером.

> [!warning] Обычный кэш на ответах с живыми данными
> **Симптом:** покупатель спрашивает про заказ 1042 через день и получает вчерашний статус «в пути». **Почему:** обычный `UseDistributedCache` стоит до цикла инструментов и вернул сохранённый ответ, не вызвав `GetOrderStatus`. **Что делать:** `SelectiveCachingChatClient` — кэш только для Temperature 0 и без инструментов; при смене промптов — новая версия в ключе (`prompts-v2`).

> [!warning] Два цикла инструментов друг в друге
> **Симптом:** при подключении Semantic Kernel инструменты вызываются дважды или ведут себя странно. **Почему:** SK крутит свой цикл, а внутри `AiCore` крутит свой `UseFunctionInvocation`. **Что делать:** для SK и Agent Framework — `AddLlmClient(config, functionInvocation: false)`.

> [!warning] Каждый проект собирает свой пайплайн
> **Симптом:** в трёх проектах три разных политики повторов, в одном забыли телеметрию. **Почему:** фабрику копируют, а не переиспользуют. **Что делать:** одна библиотека `AiCore`, проекты только вызывают `AddLlmClient`.

> [!warning] Переупакована та же версия пакета
> **Симптом:** исправил `AiCore`, переупаковал `0.1.0`, а в проекте старое поведение. **Почему:** NuGet взял пакет из локального кэша `~/.nuget/packages`. **Что делать:** каждая правка — новая версия; в крайнем случае `dotnet nuget locals all --clear`.

> [!warning] Shop-специфика в библиотеке
> **Симптом:** в `AiCore` появляются `ShopPrompt`, `GetOrderStatus`, правило 14 дней. **Почему:** «так удобнее». **Что делать:** библиотека знает только «как вызывать модель»; промпты, инструменты и бизнес-правила — в приложении. Иначе Проект 2 (резюме) потащит за собой правила возврата магазина.

## 💡 Архитектор-угол

Запомни порядок: **внешние «наблюдатели» снаружи, провайдер внутри**. Логи и телеметрия видят запрос целиком, кэш стоит до дорогой работы, цикл инструментов — дальше, retry — у самого провайдера. Этот модуль ты переиспользуешь во всех проектах этапа.

Для архитектора важнее не сам код, а то, что ты сделал **решение платформой**. В компании с несколькими командами, встраивающими LLM, самые дорогие ошибки — не в промптах, а в инфраструктуре вокруг: одна команда логирует промпты с персональными данными, другая ретраит снаружи инструментов и дублирует действия, третья вообще без таймаутов. Внутренний пакет «как правильно вызывать модель» с зашитыми правилами (порядок слоёв, `EnableSensitiveData = false`, политика повторов) убирает целый класс таких ошибок. Следующий шаг этой идеи — централизованный **LLM Gateway**, через который идёт весь трафик компании: лимиты, маршрутизация между провайдерами, учёт стоимости по командам. Его ты спроектируешь в [[Этап 4 — AI Architecture]].

На собеседовании сильный ответ на «как вы организуете LLM-клиент в .NET?»: «`IChatClient` из `Microsoft.Extensions.AI`, собранный через `ChatClientBuilder` в общей библиотеке: логирование и OpenTelemetry снаружи, кэш ответов только для детерминированных задач, цикл инструментов, retry с backoff и jitter внутри — чтобы не повторять побочные эффекты инструментов. Приложения видят только `IChatClient`, провайдер меняется конфигом».

## Самопроверка

> [!question]- Какой слой самый внешний в `ChatClientBuilder` и почему это важно?
> Первый `.Use…()`. Его вызывают первым, и он видит всё, что происходит внутри: все повторы, весь цикл инструментов, кэш-хиты. Поэтому наблюдатели (логи, телеметрия) ставятся первыми — они должны видеть запрос так, как его ощущает пользователь.

> [!question]- Почему retry стоит внутри `UseFunctionInvocation`, хотя в исходном плане было наоборот?
> Снаружи повторяется весь цикл, включая уже выполненные инструменты, — побочные эффекты (заявка на возврат) дублируются, а модель вызывается лишние разы. Внутри повторяется только один упавший вызов модели. Ошибки самой модели (битый tool call) лечатся валидацией, а не сетевыми повторами.

> [!question]- Почему кэш ответов стоит до цикла инструментов и чем это опасно?
> До цикла кэш-хит экономит всё: и инструменты, и вызовы модели. Опасно для ответов, зависящих от живых данных: «где мой заказ» вернулся бы из кэша со старым статусом. Поэтому кэш выборочный: только Temperature 0 и без инструментов, то есть задачи, зависящие лишь от входного текста.

> [!question]- Чем `CreateInner` отличается от `AddLlmClient`?
> `CreateInner` создаёт только драйвер провайдера по `Llm:Provider` — без слоёв. `AddLlmClient` регистрирует опции и собирает поверх драйвера весь пайплайн в зашитом порядке. Новый провайдер добавляется в `CreateInner`, новое поведение для всех — в `AddLlmClient`.

> [!question]- Зачем параметр `functionInvocation: false`?
> Semantic Kernel и Agent Framework сами крутят цикл инструментов. Если внутри `AiCore` оставить `UseFunctionInvocation`, получатся два цикла друг в друге и двойные вызовы. Параметр убирает наш слой, остальные остаются.

> [!question]- Что должно быть в `AiCore`, а что — нет?
> В `AiCore` — всё про «как вызывать модель»: фабрика драйверов, порядок слоёв, политика повторов, опции, классификатор ошибок. Не должно быть — промптов, инструментов, бизнес-правил Shop. Иначе библиотеку нельзя переиспользовать в анализаторе резюме.

> [!question]- Зачем `ValidateOnStart` на опциях?
> Чтобы приложение упало при запуске с понятным сообщением («`Llm:Model` не задан»), а не на первом вопросе покупателя в проде. Ошибки конфигурации нужно ловить как можно раньше.

> [!question]- Почему Docker-сборка не найдёт пакет из `~/nuget-local` и что делать?
> Внутри контейнера и на агенте CI нет твоей домашней папки. Решение — положить `.nupkg` в `packages/` репозитория-потребителя и прописать этот путь в `nuget.config`; тогда сборка воспроизводима на любой машине.

## Задание

- [ ] **1.** Собери пайплайн в правильном порядке и вынеси его в `AiCore`.

> [!info] Как делать задание 1
> **Зачем:** получить один переиспользуемый модуль, который войдёт в оба проекта этапа и во все следующие дни.
> **Как это выглядит на реальных проектах:** в командах это внутренний пакет вроде `Company.Ai.Client` с методом `AddLlmClient`; изменения в нём проходят ревью платформенной команды.
> **Как делать:**
> 1. Создай `src/AiCore` (шаг 1) и перенеси туда фабрику, классификатор, пайплайн Polly, `ResilientChatClient`, `ChaosChatClient`.
> 2. Оставь в фабрике только `CreateInner(config)` (шаг 2); добавь `LlmOptions` с `MaxOutputTokens`.
> 3. Напиши `AddLlmClient(config, functionInvocation = true)` с порядком UseLogging → UseOpenTelemetry → ConfigureOptions → выборочный кэш (флаг `Llm:Cache:Enabled`) → FunctionInvocation (параметр) → UsageLogging → Resilience.
> 4. Сократи `Program.cs` в `AiFoundations` до вызова `AddLlmClient` и регистрации OTel.
> 5. Убедись, что в `AiFoundations` нет ни одного `using Anthropic` и `using Polly`.
>
> **Готово, когда:** решение собирается, чат, `ReviewAnalyzer` и `TermExplainer` работают как раньше, а все пять слоёв живут в `AiCore`.
> **Время:** 60 мин.

- [ ] **2.** Прогони пять сценариев проверки.

> [!info] Как делать задание 2
> **Зачем:** убедиться снаружи, что каждый слой стоит на месте и делает своё.
> **Как это выглядит на реальных проектах:** такой smoke-набор («обычный запрос, кэш, сбой провайдера, битый конфиг») запускают после каждого изменения общей библиотеки.
> **Как делать:**
> 1. Прогони сценарии из шага 4.
> 2. Для каждого сохрани фрагмент лога и span (длительность, число повторов).
> 3. Выключи кэш через `Llm:Cache:Enabled=false` и убедись, что повтор отзыва снова идёт в модель.
>
> **Шаблон:**
> ```text
> | Сценарий | Ожидал | Получил | Совпало? |
> |---|---|---|---|
> | Разбор отзыва | | | |
> | Повтор отзыва (кэш) | | | |
> | Заказ 1042 дважды | | | |
> | Chaos 429 × 2 | | | |
> | Нет Llm:Model | | | |
> ```
> **Готово, когда:** все строки совпали с ожиданием, а выключение кэша флагом работает.
> **Время:** 30 мин.

- [ ] **3.** Упакуй `AiCore` 0.1.0 в локальный фид и подключи его в пустом проекте.

> [!info] Как делать задание 3
> **Зачем:** проверить, что библиотеку можно подключить в Проекты 1 и 2 так же, как пакет с nuget.org.
> **Как это выглядит на реальных проектах:** внутренние пакеты публикуют во внутренний фид (Azure Artifacts, GitHub Packages, CodeArtifact) из CI с семантическим версионированием.
> **Как делать:**
> 1. Добавь метаданные пакета в `AiCore.csproj` (шаг 5).
> 2. `dotnet pack src/AiCore -c Release -o artifacts`; по желанию скопируй пакет в `~/nuget-local` и зарегистрируй источник `local`.
> 3. Создай временный консольный проект, поставь `AiCore` 0.1.0, вызови `AddLlmClient` и задай модели один вопрос.
> 4. Повтори с вариантом для Docker/CI: `.nupkg` в `packages/` проекта + `nuget.config` (tip шага 5); проверь `dotnet restore` после удаления источника `local`.
>
> **Готово, когда:** временный проект без ссылки на исходники получает ответ модели через пакет `AiCore`, и restore работает только с `packages/` из репозитория.
> **Время:** 30 мин.

- [ ] **4.** Заметка `Configured client.md`.

> [!info] Как делать задание 4
> **Зачем:** зафиксировать порядок слоёв и его обоснование — это частый вопрос на собеседовании и основа для LLM Gateway в Этапе 4.
> **Как это выглядит на реальных проектах:** README внутреннего пакета объясняет, какие слои внутри, почему в таком порядке и что можно настраивать.
> **Как делать:** в `ai-foundations/notes/stage-1/Configured client.md`:
> 1. Схема луковицы (mermaid или ASCII).
> 2. Для каждого из семи слоёв — одна фраза «что видит на этой позиции и почему он здесь».
> 3. Таблица «retry снаружи vs внутри FunctionInvocation» на примере заявки на возврат.
> 4. Что настраивается конфигом / параметром, а что зашито в пакет.
> 5. Как подключить `AiCore` в новый проект (фид или `packages/`, версия, `AddLlmClient`).
>
> **Готово, когда:** по заметке можно объяснить порядок слоёв за две минуты и подключить пакет в новый проект без подсказок.
> **Время:** 20 мин.

## Почитать дальше

- Microsoft Learn — `Microsoft.Extensions.AI`: `ChatClientBuilder`, `AddChatClient`, встроенные middleware (`UseLogging`, `UseOpenTelemetry`, `ConfigureOptions`, `UseDistributedCache`, `UseFunctionInvocation`).
- Microsoft Learn — Options pattern, `ValidateOnStart`.
- Microsoft Learn — `dotnet pack`, `nuget.config`, локальные фиды (`dotnet nuget add source`).
- [[Distributed Systems Resilience — курс/05 — Idempotency для безопасного retry|Курс Distributed Systems Resilience, урок 5]] — почему повторы и побочные эффекты несовместимы без идемпотентности.
