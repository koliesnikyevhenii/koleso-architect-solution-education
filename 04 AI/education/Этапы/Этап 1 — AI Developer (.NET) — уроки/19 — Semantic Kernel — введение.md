[[Этап 1 — AI Developer (.NET)|← Этап 1]] · [[18 — Матрица провайдеров|← День 18]] · [[20 — Prompt templates в SK и выбор инструмента|День 20 →]]

# День 19. Semantic Kernel — введение

⏱️ 2–3 ч (теория 50 мин · практика 100 мин · заметка 20 мин) · Неделя 4

> [!summary] Коротко
> Три недели ты строил ассистента поддержки Shop на голом `Microsoft.Extensions.AI` (MEAI): `IChatClient`, пайплайн middleware, `AIFunctionFactory`, `GetResponseAsync<T>`. Этого хватило на всё: инструменты, structured output, четыре провайдера за одним конфигом.
>
> Но в .NET-мире ты постоянно будешь слышать ещё одно имя — **Semantic Kernel (SK)**. Это библиотека Microsoft уровнем выше MEAI. Она добавляет «ядро» (`Kernel`), куда складываются сервисы и **плагины** — наборы функций, которые модель может вызывать. Плюс шаблоны промптов, фильтры, готовые коннекторы к векторным хранилищам.
>
> Сегодня ты соберёшь минимальный `Kernel`, зарегистрируешь в нём плагин `ShopPlugin` с твоими функциями `GetOrderStatus` и `CalcDeliveryCost` и дашь модели вызвать их сама. А главное — поймёшь, **что SK добавляет поверх того, что у тебя уже есть**, и когда это стоит лишней зависимости.
>
> Спойлер: Проекты 1 и 2 этого этапа мы строим на MEAI + `AiCore`. SK — знание для собеседований, чужих кодовых баз и Этапа 3.

## Цель

После урока ты сможешь:

1. Объяснить, что такое `Kernel`, плагин, `KernelFunction`, native function и prompt function — своими словами и на примере Shop.
2. Собрать минимальный `Kernel` поверх уже знакомого `IChatClient` и зарегистрировать его через DI.
3. Написать native-плагин `ShopPlugin` и дать модели автоматически вызвать его функции.
4. Сравнить один и тот же сценарий на MEAI и на SK и назвать, что именно сделал за тебя SK.
5. Сформулировать в двух абзацах, когда SK оправдан, а когда это лишний слой.

## Где мы в курсе и зачем этот урок

Что у тебя уже есть к концу Недели 3:

- **`AiCore`** (День 6) — библиотека с `AddLlmClient(config)`: Logging → OpenTelemetry → DistributedCache → FunctionInvocation → Resilience → провайдер.
- **`ShopTools`** (Дни 7–8) — `GetOrderStatus`, `GetTime`, `CalcDeliveryCost(DeliveryZone, weightKg)`, `SearchFaq`, `CreateReturnRequest` с подтверждением. Модель вызывает их через `UseFunctionInvocation()`.
- **`TicketTriager` + `TriageValidator`** (Дни 9–10) и шаблон `ExtractionPrompt` (День 11).
- **Матрица провайдеров** (День 18): `Llm:Provider` ∈ `Anthropic` | `Bedrock` | `OpenAI` | `AzureOpenAI`.

Всё работает. Зачем тогда ещё один фреймворк? Три причины.

1. **Чужой код.** Многие enterprise-проекты на .NET начинали AI-интеграцию в 2023–2024 годах, когда MEAI ещё не было. Почти все они на SK. Придёшь ревьюить такой проект — должен читать его свободно.
2. **Собеседования.** Вопрос «MEAI, Semantic Kernel или Agent Framework — что и когда?» — стандартный для AI-интегратора на .NET.
3. **Этап 3.** Агенты и оркестрация в мире Microsoft строятся на наследниках SK. Сегодня — фундамент, завтра (День 20) — шаблоны и решающее правило, послезавтра (День 21) — карта Agent Framework.

| Результат урока | Где используется |
|---|---|
| Минимальный `Kernel` поверх `IChatClient` из `AiCore` | День 20 (prompt functions), День 21 (сравнение с Agent Framework) |
| Плагин `ShopPlugin` (`GetOrderStatus`, `CalcDeliveryCost`) | День 20 — композиция плагинов; [[Этап 3B — AI Agents]] — инструменты агента |
| Сравнение «тот же сценарий на MEAI и на SK» | День 20 — решающее правило MEAI vs SK vs Agent Framework |
| Заметка `Semantic Kernel intro.md` | День 20 (дополняется), День 35 (mock-интервью) |

## Термины

- **Semantic Kernel (SK)** — open-source SDK от Microsoft для встраивания LLM в приложения (C#, Python, Java). Даёт контейнер `Kernel`, плагины, шаблоны промптов, фильтры, коннекторы. *В Shop:* альтернативный способ собрать того же ассистента поддержки.
- **Kernel** — объект-«ядро»: внутри него DI-контейнер с AI-сервисами (чат, embeddings) и коллекция плагинов. Через него вызываются функции и промпты. *Аналогия:* `IServiceProvider` + реестр команд в одном объекте. *В Shop:* `Kernel`, где лежат `IChatClient` из `AiCore` и `ShopPlugin`.
- **Plugin (плагин)** — именованная группа функций, которые модель может вызвать. Раньше назывался «skill». *В Shop:* `ShopPlugin` с функциями `GetOrderStatus` и `CalcDeliveryCost`.
- **`KernelFunction`** — одна функция внутри Kernel: у неё есть имя, описание, параметры и способ выполнения. Бывает двух видов (ниже). *В Shop:* `ShopPlugin.GetOrderStatus`.
- **Native function** — `KernelFunction`, написанная обычным C#-кодом и помеченная атрибутом `[KernelFunction]`. *В Shop:* метод, который ходит в (мок) базу заказов.
- **Prompt function** — `KernelFunction`, внутри которой не код, а **шаблон промпта**: при вызове шаблон заполняется аргументами и отправляется модели. *В Shop:* «Суммаризируй {{$input}} в стиле {{$style}}» — подробно в Дне 20.
- **`KernelArguments`** — словарь аргументов для вызова функции или промпта (плюс настройки выполнения). *В Shop:* `{ ["orderId"] = "1042" }`.
- **`FunctionChoiceBehavior`** — настройка «может ли модель сама вызывать функции из Kernel»: `Auto()` (сама решает), `Required()` (обязана вызвать), `None()` (только видит описания). Аналог `UseFunctionInvocation()` + `ChatOptions.ToolMode` в MEAI.
- **Filter (фильтр)** — перехватчик вызовов функций и промптов в SK (`IFunctionInvocationFilter`, `IPromptRenderFilter`). Аналог middleware. *В Shop:* фильтр, который запрещает `CreateReturnRequest` без подтверждения.
- **DI в SK** — `Kernel` строится через `Kernel.CreateBuilder()`, у которого есть `Services` (обычный `IServiceCollection`) и `Plugins`. Плагины получают зависимости через конструктор, как контроллеры.

## Теория

### 1. История: тот же ассистент, другая команда

Представь, что Shop купил небольшой стартап, у которого тоже есть чат-бот поддержки. Тебя просят посмотреть их код и решить: сливать два бота в один или нет.

Открываешь их репозиторий и видишь:

```csharp
var kernel = Kernel.CreateBuilder()
    .AddOpenAIChatCompletion("gpt-…", apiKey)
    .Build();
kernel.Plugins.AddFromType<OrdersPlugin>();
var result = await kernel.InvokePromptAsync("{{$question}}", new(settings) { ["question"] = q });
```

Ни `IChatClient`, ни `AIFunctionFactory`, ни `UseFunctionInvocation()`. Вместо этого `Kernel`, `Plugins`, `InvokePromptAsync`, какие-то `{{$...}}`. Это Semantic Kernel.

Хорошая новость: под капотом происходит ровно то, что ты уже делал руками. Модель получает описания функций, просит вызвать `OrdersPlugin.GetOrder`, SK выполняет метод, возвращает результат модели, модель пишет ответ. Тот же цикл tool calling, что в [[13 — Tool Calling|Дне 13 Этапа 0]] и в Дне 7 этого этапа. Просто обёрнут в другие имена.

Задача урока — научиться видеть это соответствие и понимать, где SK реально добавляет ценность.

### 2. Аналогия: ящик с инструментами против мастерской

**MEAI** — это хороший ящик с инструментами. В нём есть всё базовое: дрель (`IChatClient`), насадки (middleware), набор бит (`AIFunction`). Ты сам решаешь, как их разложить и в каком порядке использовать.

**Semantic Kernel** — это мастерская, где уже стоит верстак (`Kernel`), на стене висят подписанные полки (плагины), лежат шаблоны деталей (prompt templates), а у входа охранник (фильтры). Удобно, если ты делаешь много однотипных изделий и работаешь бригадой. Избыточно, если нужно повесить одну полку.

Важная деталь, которая изменилась за последние годы: **верстак SK теперь собран из того же ящика**. Современный SK использует абстракции MEAI (`IChatClient`, `AIFunction`) внутри ⚠️ — в ранних версиях у SK были свои `IChatCompletionService` и коннекторы. Поэтому `IChatClient` из твоего `AiCore` можно положить в Kernel, и весь пайплайн (логирование, кэш, retry) продолжит работать.

### 3. Как устроен Kernel

```mermaid
flowchart LR
    App[Код приложения] -->|InvokeAsync / InvokePromptAsync| K[Kernel]
    K --> S[Services: IChatClient, embeddings, логгер]
    K --> P[Plugins]
    P --> N[ShopPlugin: native functions]
    P --> PF[SummaryPlugin: prompt functions]
    K --> F[Filters]
    S --> M[(Модель через AiCore-пайплайн)]
```

Последовательность при вызове промпта с автоматическим вызовом функций:

1. Код вызывает `kernel.InvokePromptAsync(prompt, args)`.
2. SK **рендерит** шаблон: подставляет `{{$question}}` и т.п.
3. SK собирает описания всех функций из плагинов (имя, `[Description]`, параметры) и передаёт их модели как tools.
4. Модель отвечает текстом или просит вызвать функцию, например `ShopPlugin-GetOrderStatus(orderId: "1042")`.
5. SK пропускает вызов через фильтры, выполняет метод, отдаёт результат модели.
6. Шаги 4–5 повторяются, пока модель не вернёт финальный ответ.
7. Результат возвращается как `FunctionResult`.

Сравни с MEAI: шаги 3–6 у тебя делает `FunctionInvokingChatClient` (`UseFunctionInvocation()`). Шаг 2 ты делал строковой интерполяцией или `ExtractionPrompt`. Шаг 5 с «фильтрами» ты делал внутри самого инструмента (`CreateReturnRequest` проверял `confirmed`).

### 4. Плагины: native и prompt

**Native function** — обычный метод:

```csharp
public sealed class ShopPlugin
{
    [KernelFunction, Description("Возвращает статус заказа Shop по его номеру")]
    public string GetOrderStatus([Description("Номер заказа, 4+ цифры")] string orderId) => …;
}
```

Это почти то же, что `AIFunctionFactory.Create(ShopTools.GetOrderStatus)`. Разница в том, что функции **сгруппированы** в плагин с именем, и модель видит их как `ShopPlugin-GetOrderStatus` ⚠️ (разделитель зависит от коннектора). Группировка полезна, когда функций десятки: можно включать и выключать плагины целиком.

**Prompt function** — функция, тело которой — шаблон промпта. С точки зрения вызывающего кода она выглядит так же, как native: имя, параметры, результат. Это позволяет **смешивать**: одна функция ходит в БД, другая просит модель суммаризировать, и обе вызываются одинаково. Подробно — завтра.

### 5. Что SK даёт сверх MEAI

Сначала словами, потом таблица.

У MEAI задача узкая: дать **единый интерфейс к модели** и средства для его обёртки. Всё остальное — твоя ответственность: как хранить промпты, как группировать инструменты, как перехватывать вызовы функций.

SK отвечает на эти вопросы готовыми решениями: шаблоны промптов с синтаксисом и файлами YAML, плагины с группировкой и импортом из OpenAPI/MCP ⚠️, фильтры на вызовы функций и рендер промптов, коннекторы к векторным хранилищам, а исторически — планировщики и агенты.

Цена — ещё одна зависимость со своими концепциями, версиями и breaking changes. И ещё один слой, через который надо продираться при отладке.

| Задача | Голый MEAI (что ты делал) | Semantic Kernel |
|---|---|---|
| Единый интерфейс к модели | `IChatClient` | Использует тот же `IChatClient` ⚠️ |
| Middleware (логи, кэш, retry) | `ChatClientBuilder.Use…()` | Тот же пайплайн внутри + свои фильтры |
| Инструменты | `AIFunctionFactory.Create`, список в `ChatOptions.Tools` | Плагины с `[KernelFunction]`, группировка, импорт OpenAPI |
| Автовызов инструментов | `UseFunctionInvocation()` | `FunctionChoiceBehavior.Auto()` |
| Перехват вызова инструмента | Логика внутри инструмента или свой `DelegatingChatClient` | `IFunctionInvocationFilter` |
| Шаблоны промптов | Строки, `ExtractionPrompt` | `{{$var}}`, Handlebars, Liquid, YAML-файлы |
| Структурированный ответ | `GetResponseAsync<T>` | `ResponseFormat = typeof(T)` в настройках ⚠️ |
| Векторные хранилища | `IEmbeddingGenerator` + свой код | Коннекторы `Microsoft.Extensions.VectorData` ⚠️ (общие с MEAI) |

Как читать таблицу: левая колонка — то, что ты уже умеешь. Если в правой колонке нет ничего, что тебе нужно прямо сейчас, — SK тебе не нужен.

### 6. Где SK сейчас в экосистеме

Хронология, чтобы не путаться в статьях разных лет:

- **2023** — SK появляется как основной .NET-SDK для LLM. Свои абстракции, планировщики (planners).
- **2024** — появляется `Microsoft.Extensions.AI`: низкоуровневые общие абстракции. SK начинает переходить на них.
- **2025** — Microsoft объявляет **Agent Framework** как объединение SK и AutoGen для агентов (День 21). Планировщики SK уже устарели в пользу автоматического function calling.
- **Сейчас** — SK поддерживается, но новые агентные сценарии Microsoft направляет в Agent Framework ⚠️ (проверь актуальный статус в репозитории `microsoft/semantic-kernel` и в документации на learn.microsoft.com).

Вывод: читать SK-код ты обязан уметь. Начинать на нём новый проект — решение, которое нужно обосновать.

## Практика

Работаешь в `ai-foundations`. Создай рядом с `src/AiFoundations` новый консольный проект `src/SkPlayground` — так эксперименты не смешаются с основным ассистентом.

### Шаг 1. Проект и пакеты

```bash
cd ai-foundations
dotnet new console -n SkPlayground -o src/SkPlayground -f net10.0
dotnet add src/SkPlayground reference src/AiCore
dotnet add src/SkPlayground package Microsoft.SemanticKernel
dotnet add src/SkPlayground package Microsoft.Extensions.Hosting
dotnet user-secrets init --project src/SkPlayground
dotnet user-secrets set "Anthropic:ApiKey" "<ключ>" --project src/SkPlayground
```

`appsettings.json` — тот же формат, что во всех проектах этапа:

```json
{
  "Llm": { "Provider": "Anthropic", "Model": "claude-haiku-5-5" }
}
```

**Что заметить:** SK не требует своего провайдерского пакета. Модель придёт из `AiCore` как готовый `IChatClient`. Если в статьях видишь `AddOpenAIChatCompletion` / `AddAzureOpenAIChatCompletion` — это коннекторы SK к конкретным вендорам; нам они не нужны.

### Шаг 2. Native-плагин `ShopPlugin`

`ShopPlugin.cs` — обёртка над уже существующей логикой `ShopTools` (код не дублируем):

```csharp
using System.ComponentModel;
using Microsoft.SemanticKernel;

public sealed class ShopPlugin
{
    [KernelFunction, Description("Возвращает текущий статус заказа Shop по его номеру.")]
    public string GetOrderStatus(
        [Description("Номер заказа: только цифры, минимум 4, например 1042")] string orderId)
        => ShopTools.GetOrderStatus(orderId);        // мок: 1042 → «в пути, доставка завтра»

    [KernelFunction, Description("Считает стоимость доставки посылки Shop.")]
    public decimal CalcDeliveryCost(
        [Description("Зона доставки")] DeliveryZone zone,
        [Description("Вес посылки в килограммах")] decimal weightKg)
        => ShopTools.CalcDeliveryCost(zone, weightKg);
}
```

**Что заметить:**
- атрибуты `[Description]` — те же, что в Дне 8. Правило «описание — это промпт» работает и здесь;
- `DeliveryZone` — enum из Дня 8; SK превратит его в JSON-schema enum, как и MEAI;
- плагин — тонкий адаптер. Бизнес-логика остаётся в `ShopTools`, фреймворк можно заменить без её переписывания.

### Шаг 3. Kernel поверх `IChatClient` из `AiCore`

`Program.cs`:

```csharp
using AiCore;
using Microsoft.Extensions.AI;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.SemanticKernel;

var config = new ConfigurationBuilder()
    .AddJsonFile("appsettings.json")
    .AddUserSecrets<Program>()
    .Build();

var kb = Kernel.CreateBuilder();
kb.Services.AddLogging();
kb.Services.AddDistributedMemoryCache();
kb.Services.AddLlmClient(config);             // наш модуль из Дня 6 регистрирует IChatClient
kb.Plugins.AddFromType<ShopPlugin>("ShopPlugin");
Kernel kernel = kb.Build();
```

**Что заметить:**
- `kb.Services` — обычный `IServiceCollection`. Поэтому наш `AddLlmClient` встал без адаптеров;
- SK находит чат-сервис в контейнере. В зависимости от версии он берёт `IChatClient` напрямую или ему нужен адаптер `chatClient.AsChatCompletionService()` ⚠️ — если Kernel пишет «no chat completion service», зарегистрируй адаптер явно;
- пайплайн `AiCore` (логи, телеметрия, кэш, retry) работает и под SK — проверишь на шаге 5 по логам.

> [!warning] Двойной автовызов функций
> В `AiCore` уже есть `UseFunctionInvocation()`. Если SK тоже включит автоматический вызов функций, цикл может запуститься на двух уровнях. На практике SK передаёт функции как tools, а выполняет их тот слой, который первым увидит запрос модели. Чтобы не гадать, для SK-экспериментов собери клиент без `UseFunctionInvocation()` — например, флагом `AddLlmClient(config, functionInvocation: false)` ⚠️ (добавь такой параметр в `AiCore`, если его нет) — и дай управлять циклом SK.

### Шаг 4. Вызов функции напрямую (без модели)

```csharp
var status = await kernel.InvokeAsync("ShopPlugin", "GetOrderStatus",
    new KernelArguments { ["orderId"] = "1042" });
Console.WriteLine($"Напрямую: {status}");
```

**Что заметить:** модель здесь не участвует. Kernel работает как реестр функций: по имени плагина и функции нашёл метод, привёл аргументы, вызвал. Именно так prompt-шаблоны в Дне 20 смогут вызывать native-функции изнутри текста.

### Шаг 5. Модель сама вызывает плагин

```csharp
var settings = new PromptExecutionSettings
{
    FunctionChoiceBehavior = FunctionChoiceBehavior.Auto()   // модель решает сама
};

var answer = await kernel.InvokePromptAsync(
    """
    Ты — ассистент поддержки Shop. Отвечай кратко.
    Вопрос клиента: {{$question}}
    """,
    new KernelArguments(settings)
    {
        ["question"] = "Где мой заказ 1042 и сколько будет стоить доставка ещё одной посылки 3 кг по стране?"
    });

Console.WriteLine(answer);
```

Запусти с уровнем логов `Debug` и найди в логах:

1. отрендеренный промпт (вопрос подставлен вместо `{{$question}}`);
2. два запроса функций: `GetOrderStatus("1042")` и `CalcDeliveryCost(Country, 3)`;
3. финальный ответ с обоими фактами.

**Что заметить:** это ровно задача Дня 7. Там тот же результат дали `AIFunctionFactory` + `UseFunctionInvocation()`. Поведение модели одинаковое, отличается только «обвязка».

### Шаг 6. Фильтр вместо проверки внутри инструмента

Добавь в плагин `CreateReturnRequest` (обёртка над `ShopTools.CreateReturnRequest` из Дня 8) и фильтр, который логирует каждый вызов и блокирует функцию с побочным эффектом:

```csharp
public sealed class SideEffectGuardFilter : IFunctionInvocationFilter
{
    private static readonly HashSet<string> Guarded = ["CreateReturnRequest"];

    public async Task OnFunctionInvocationAsync(
        FunctionInvocationContext context, Func<FunctionInvocationContext, Task> next)
    {
        Console.WriteLine($"→ {context.Function.PluginName}.{context.Function.Name}");

        if (Guarded.Contains(context.Function.Name)
            && context.Arguments["confirmed"] is not true and not "true")
        {
            context.Result = new FunctionResult(context.Function,
                "Нужно явное подтверждение клиента. Спроси клиента и вызови снова с confirmed=true.");
            return;                     // метод не выполняется
        }
        await next(context);
    }
}

kb.Services.AddSingleton<IFunctionInvocationFilter, SideEffectGuardFilter>();
```

Спроси: «Оформи возврат по заказу 1042, товар не подошёл».

**Что заметить:**
- проверка «нужно подтверждение» вынесена из бизнес-метода в сквозной слой — как авторизация в ASP.NET Core;
- одним фильтром можно закрыть все опасные функции всех плагинов;
- в MEAI то же самое делается своим `DelegatingChatClient` или обёрткой вокруг `AIFunction` — работает, но пишешь сам. Это один из реальных плюсов SK.

### Шаг 7. Сравнение «MEAI vs SK» на одном сценарии

Прогони сценарий шага 5 в основном `AiFoundations` (День 7) и в `SkPlayground`. Заполни:

| Критерий | MEAI (День 7) | SK (сегодня) |
|---|---|---|
| Строк кода обвязки | | |
| Новых понятий | | |
| Как видны вызовы функций в логах | | |
| Где живёт проверка подтверждения | | |
| Что пришлось гуглить | | |

**Что заметить:** на одном простом сценарии SK почти всегда **длиннее**. Его выгода проявляется на десятках функций, многих промптах и сквозных правилах.

## Грабли

> [!warning] Статьи и примеры из 2023 года
> **Симптом:** код из блога не компилируется: нет `SKContext`, `ISKFunction`, `ImportSkill`, планировщиков. **Почему:** SK пережил несколько крупных переделок API до 1.0 и после. **Что делать:** смотри дату статьи и версию пакета; ориентируйся на официальные samples в репозитории `microsoft/semantic-kernel` и на learn.microsoft.com.

> [!warning] Вендорный коннектор вместо `IChatClient`
> **Симптом:** в проекте `AddOpenAIChatCompletion(...)`, а логирование, retry и кэш настроены отдельно и криво. **Почему:** коннектор создаёт клиента в обход твоего пайплайна. **Что делать:** регистрируй в Kernel `IChatClient` из `AiCore`; тогда весь пайплайн Дня 6 работает и под SK.

> [!warning] Бизнес-логика внутри плагина
> **Симптом:** запросы к БД и расчёты прямо в методах с `[KernelFunction]`. **Почему плохо:** код привязан к фреймворку; смена SK → Agent Framework → MEAI означает переписывание. **Что делать:** плагин — тонкий адаптер над доменным сервисом (`ShopTools`, позже — настоящий `OrderService`).

> [!warning] SK «потому что так принято»
> **Симптом:** в проекте Kernel, который используется только для одного `InvokePromptAsync`. **Почему плохо:** лишняя зависимость и понятия без выгоды. **Что делать:** начинай с MEAI; добавляй SK, когда появилась конкретная потребность из таблицы раздела 5.

> [!warning] Неявные имена функций
> **Симптом:** модель зовёт не ту функцию или путается в параметрах. **Почему:** имена `Get`, `Do`, описания пустые. **Что делать:** правила Дня 8 — глагол + объект, `[Description]` на функции и каждом параметре, enum вместо строки.

## 💡 Архитектор-угол

Не каждому проекту нужен SK. Для простой интеграции — «вызвать модель, получить типизированный ответ, дать пару инструментов» — хватает MEAI. SK оправдан, когда тебе нужны из коробки **плагины** (много функций, группировка, импорт OpenAPI), **шаблоны промптов** как отдельные артефакты и **сквозные фильтры** на вызовы функций.

Второй аргумент архитектора — **обратимость решения**. Если плагины — тонкие адаптеры, а модель приходит через `IChatClient`, то SK можно убрать или заменить на Agent Framework за день. Если бизнес-логика вросла в `KernelFunction`, это уже недели. Закладывай обратимость с первого дня: доменные сервисы отдельно, фреймворк — снаружи.

На ревью чужого SK-проекта задай три вопроса: какой версии SK (до или после перехода на MEAI-абстракции)? Где живёт бизнес-логика — в плагинах или в сервисах? Используются ли фичи SK, ради которых его взяли, или он там «для галочки»?

## Самопроверка

> [!question]- Что такое Kernel в Semantic Kernel и с чем его можно сравнить в ASP.NET Core?
> Kernel — объект, который держит DI-контейнер с AI-сервисами (чат, embeddings, логгер) и коллекцию плагинов, а также фильтры. Через него вызываются функции и промпты. Ближайшая аналогия — `IServiceProvider` плюс реестр команд: ты регистрируешь сервисы и «эндпоинты» (функции), а Kernel их находит по имени и вызывает.

> [!question]- Чем native function отличается от prompt function?
> Native function — обычный C#-метод с атрибутом `[KernelFunction]`, выполняется кодом (например, читает статус заказа). Prompt function — функция, тело которой — шаблон промпта: при вызове шаблон заполняется аргументами и отправляется модели. Снаружи обе выглядят одинаково: имя, параметры, результат. Поэтому их можно комбинировать.

> [!question]- Какой элемент MEAI соответствует `FunctionChoiceBehavior.Auto()` в SK?
> `UseFunctionInvocation()` (то есть `FunctionInvokingChatClient`) плюс список `ChatOptions.Tools` с режимом `ToolMode` auto. Оба механизма передают модели описания функций, выполняют запрошенные вызовы и возвращают результаты модели в цикле до финального ответа.

> [!question]- Почему мы регистрируем в Kernel `IChatClient` из `AiCore`, а не вендорный коннектор SK?
> Чтобы сохранить пайплайн Дня 6: логирование, OpenTelemetry, кэш ответов, retry, переключение провайдера через `Llm:Provider`. Вендорный коннектор создаёт клиента в обход этого пайплайна, и половину инфраструктуры пришлось бы настраивать заново и иначе.

> [!question]- Что даёт `IFunctionInvocationFilter` и как то же сделать в MEAI?
> Фильтр перехватывает каждый вызов функции: можно залогировать, проверить права или подтверждение, подменить результат, не выполняя метод. В MEAI аналог пишется руками: своя обёртка вокруг `AIFunction` или `DelegatingChatClient`, который анализирует запрошенные tool calls. Работает так же, но SK даёт это готовым и единообразным для всех плагинов.

> [!question]- Почему плагин должен быть тонким адаптером?
> Чтобы бизнес-логика не зависела от фреймворка. Плагин только описывает функцию для модели и вызывает доменный сервис. Тогда переход SK → Agent Framework или обратно на MEAI затрагивает только адаптеры, а не расчёты доставки и работу с заказами. Это и есть обратимость архитектурного решения.

> [!question]- Ты видишь в проекте Kernel, который используется для одного вызова `InvokePromptAsync` без плагинов. Что скажешь на ревью?
> Что SK здесь не приносит пользы: нет плагинов, фильтров, шаблонов как артефактов. Тот же результат даёт `IChatClient.GetResponseAsync` с интерполированной строкой. Предложу убрать зависимость или зафиксировать, ради какой будущей потребности её оставляют.

> [!question]- Почему код SK из статьи 2023 года часто не компилируется?
> До и после версии 1.0 API SK серьёзно менялся: исчезли `SKContext`, skills переименованы в plugins, планировщики устарели, позже SK перешёл на абстракции `Microsoft.Extensions.AI`. Поэтому надо смотреть на дату статьи и версию пакета и опираться на официальные samples.

## Задание

- [ ] **1.** Собери `SkPlayground`: Kernel поверх `IChatClient` из `AiCore`, плагин `ShopPlugin`, вызов функции напрямую и через модель (шаги 1–5).

> [!info] Как делать задание 1
> **Зачем:** руками пройти путь «Kernel → плагин → автовызов», чтобы SK-код в чужом проекте читался так же легко, как твой MEAI-код.
> **Как это выглядит на реальных проектах:** в SK-проектах обычно есть `Plugins/` с классами-адаптерами и одно место сборки Kernel в `Program.cs` или extension-методе `AddAiKernel()`.
> **Как делать:**
> 1. Создай проект и подключи `AiCore` (шаг 1).
> 2. Напиши `ShopPlugin` как адаптер над `ShopTools` (шаг 2).
> 3. Собери Kernel через `kb.Services.AddLlmClient(config)` (шаг 3). Если SK не видит чат-сервис — зарегистрируй адаптер (см. ⚠️ в шаге 3).
> 4. Вызови `GetOrderStatus` напрямую, затем задай вопрос из шага 5.
> 5. Сохрани фрагмент логов, где видны оба вызова функций.
>
> ```text
> Напрямую: в пути, доставка завтра
> → ShopPlugin.GetOrderStatus(orderId=1042)
> → ShopPlugin.CalcDeliveryCost(zone=Country, weightKg=3)
> Ответ: Заказ 1042 в пути, доставка завтра. Доставка посылки 3 кг по стране — …
> ```
>
> **Готово, когда:** модель сама вызывает обе функции, а в логах видны запросы через пайплайн `AiCore` (логирование и телеметрия срабатывают).
> **Время:** 60 мин.

- [ ] **2.** Добавь `SideEffectGuardFilter` и `CreateReturnRequest` (шаг 6). Покажи, что без `confirmed=true` возврат не создаётся.

> [!info] Как делать задание 2
> **Зачем:** увидеть главный «плюс» SK — сквозной перехват вызовов функций — и сравнить с тем, как ты решал это в Дне 8.
> **Как это выглядит на реальных проектах:** фильтры используют для аудита вызовов, проверки прав пользователя на функцию и human-in-the-loop для действий, которые меняют данные.
> **Как делать:**
> 1. Добавь функцию в плагин, вызывающую `ShopTools.CreateReturnRequest`.
> 2. Зарегистрируй фильтр в `kb.Services`.
> 3. Попроси оформить возврат без подтверждения — проверь, что `returns.jsonl` не изменился.
> 4. Ответь «да, подтверждаю» — проверь, что строка появилась ровно одна (идемпотентность по `orderId`).
>
> **Готово, когда:** в `returns.jsonl` одна запись после подтверждения и ни одной до него; в консоли видны все вызовы функций.
> **Время:** 30 мин.

- [ ] **3.** Заметка `Semantic Kernel intro.md`: Kernel и плагины в двух абзацах + таблица сравнения шага 7 + «когда SK оправдан».

> [!info] Как делать задание 3
> **Зачем:** завтра ты дополнишь её решающим правилом MEAI vs SK vs Agent Framework, а в Дне 35 она станет шпаргалкой для mock-интервью.
> **Как это выглядит на реальных проектах:** такие короткие «technology notes» архитектор прикладывает к ADR о выборе фреймворка.
> **Как делать:**
> 1. Создай `ai-foundations/notes/stage-1/Semantic Kernel intro.md`.
> 2. Два абзаца: что такое Kernel, что такое плагин (с примером `ShopPlugin`).
> 3. Вставь заполненную таблицу из шага 7.
> 4. Раздел «Когда SK оправдан» — 3–5 пунктов своими словами.
> 5. Добавь термины дня в `GLOSSARY.md`.
>
> ```markdown
> # Semantic Kernel intro
> ## Kernel
> …
> ## Плагины
> …
> ## MEAI vs SK на одном сценарии
> | Критерий | MEAI | SK |
> |---|---|---|
> ## Когда SK оправдан
> - …
> ## Решающее правило (День 20)
> ```
>
> **Готово, когда:** коллега, не видевший SK, по заметке понимает, что это и стоит ли брать его в проект.
> **Время:** 20 мин.

## Почитать дальше

- Semantic Kernel overview — learn.microsoft.com (раздел Semantic Kernel).
- Репозиторий `microsoft/semantic-kernel`, папка `dotnet/samples` — актуальные примеры под текущую версию.
- Документация `Microsoft.Extensions.AI` — раздел о том, как SK и Agent Framework используют общие абстракции.
- [[Этап 3B — AI Agents]] — где плагины станут инструментами агентов.
