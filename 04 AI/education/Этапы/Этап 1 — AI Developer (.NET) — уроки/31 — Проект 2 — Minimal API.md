[[Этап 1 — AI Developer (.NET)|← Этап 1]] · [[30 — Проект 2 — структурированный анализ|← День 30]] · [[32 — Проект 2 — простой фронтенд|День 32 →]]

# День 31. Проект 2 — Minimal API

⏱️ 3 ч · Неделя 6–7

> [!summary] Коротко
> К концу дня 30 у тебя есть работающее «ядро» анализатора резюме: PDF превращается в текст, текст — в строго типизированный `ResumeAnalysis`. Но пользоваться им может только тот, кто запускает консольный тест у себя на машине.
>
> Сегодня мы ставим перед ядром дверь — HTTP-API на ASP.NET Core Minimal API. Один endpoint `POST /analyze`: принимает файл резюме (и, по желанию, текст вакансии), отдаёт JSON с анализом. Ошибки возвращаются не стектрейсом, а в стандартном формате **ProblemDetails**.
>
> Главная мысль урока архитектурная: endpoint должен быть **тонким**. Он только принимает запрос, зовёт сервисы и переводит результат в HTTP. Вся AI-логика остаётся в `ResumeAnalyzerService`, а клиент к модели — тот же production-клиент из AiCore, который ты собрал в первую неделю.

## Цель

После урока ты сможешь:

1. Объяснить, зачем AI-логику выносят в сервис, а HTTP-слой держат тонким, и как это помогает тестам и переиспользованию.
2. Принять файл в Minimal API через `IFormFile` и понимать, что происходит с multipart-запросом.
3. Подключить `IChatClient` из пакета AiCore в DI веб-приложения одной строкой и проверить, что логирование, телеметрия и retry работают и здесь.
4. Возвращать ошибки в формате ProblemDetails, а не голым текстом или стектрейсом.
5. Проверить API без фронтенда: через OpenAPI-документ, `.http`-файл или `curl`.

## Где мы в курсе и зачем этот урок

Проект 2 мы начали в [[28 — Проект 2 — дизайн анализатора резюме|день 28]] с контракта: `ResumeAnalysis { Summary, Strengths[], Weaknesses[], Fit, Score }` и поток extract → analyze → serve. В [[29 — Проект 2 — извлечение текста из PDF|день 29]] сделали шаг extract (`PdfTextExtractor`, `TextNormalizer`), в [[30 — Проект 2 — структурированный анализ|день 30]] — шаг analyze (`ResumeAnalyzerService` + `AnalysisValidator`).

Остался шаг **serve**. Пока ядро живёт внутри теста или консоли, им нельзя пользоваться из браузера, его нельзя задеплоить и показать рекрутеру. Сегодня — HTTP-слой. Завтра на него ляжет страница, послезавтра — защита от реального ввода.

| Результат урока | Где используется |
|---|---|
| Проект `ResumeAnalyzer.Api` с `POST /analyze` | [[32 — Проект 2 — простой фронтенд\|день 32]]: страница вызывает этот endpoint |
| Регистрация AiCore (`AddLlmClient`) в веб-приложении | [[33 — Проект 2 — ошибки, лимиты и стоимость\|день 33]]: таймаут и учёт токенов поверх того же клиента |
| ProblemDetails для ошибок | день 32 (показ ошибок на странице), день 33 (полный список ошибочных кейсов) |
| `.http`-файл с примерами запросов | [[34 — Проект 2 — README и деплой\|день 34]]: раздел «Контракт API» в README |
| Заметка `Project2 api.md` | README Проекта 2 и [[35 — Capstone Этапа 1 — ревизия, mock-интервью, ретро\|capstone]] |

## Термины

- **Minimal API** — способ описывать HTTP-endpoints в ASP.NET Core прямо в `Program.cs` (или в статических классах) через `app.MapGet/MapPost`, без контроллеров. Пример: `app.MapPost("/analyze", AnalyzeEndpoint.HandleAsync)`.
- **Endpoint** — пара «HTTP-метод + путь» и код, который её обрабатывает. У нас один бизнес-endpoint: `POST /analyze`.
- **multipart/form-data** — формат тела HTTP-запроса, в котором можно передать сразу несколько «частей»: файл и обычные поля. Браузер отправляет так любую форму с `<input type="file">`. Наш запрос — две части: `file` (PDF) и `jobDescription` (текст).
- **`IFormFile`** — объект ASP.NET Core, представляющий загруженный файл: имя, `ContentType`, `Length` и `OpenReadStream()`. Сам файл может лежать в памяти или во временном файле на диске — это решает фреймворк.
- **DI (Dependency Injection)** — контейнер, который создаёт сервисы и передаёт их в конструкторы и параметры handler'ов. В Minimal API параметры handler'а, которые зарегистрированы в DI, подставляются автоматически: `ResumeAnalyzerService analyzer`.
- **Тонкий endpoint (thin endpoint)** — handler, который не содержит бизнес-логики: «принял → проверил форму запроса → вызвал сервис → перевёл результат в HTTP-ответ».
- **DTO (Data Transfer Object)** — тип, описывающий форму данных на границе системы. `ResumeAnalysis` — одновременно контракт с моделью (structured output) и DTO ответа API. Это сознательное упрощение (см. Архитектор-угол).
- **ProblemDetails** — стандартный JSON-формат ошибок HTTP API (RFC 9457, ранее RFC 7807): поля `type`, `title`, `status`, `detail`, `instance` и свои расширения. Пример: `{"title":"Файл не загружен","status":400,"detail":"Поле file обязательно"}`.
- **`TypedResults` / `Results<T1,T2>`** — способ вернуть из handler'а несколько вариантов ответа так, чтобы компилятор и OpenAPI знали их типы: `Results<Ok<ResumeAnalysis>, ProblemHttpResult>`.
- **OpenAPI** — машиночитаемое описание API (JSON). В .NET 9+ генерируется встроенным `AddOpenApi()`; UI к нему (Swagger UI, Scalar) подключается отдельным пакетом.
- **Antiforgery** — защита от CSRF-атак для форм. В .NET 8+ endpoint, который привязывает `IFormFile`, по умолчанию требует antiforgery-проверку — с этим мы столкнёмся в практике.

## Теория

### 1. Проблема: ядро есть, а пользоваться им нельзя

Представь, что ты показываешь проект знакомому специалисту из HR. У тебя на экране консоль, ты пишешь `dotnet run -- samples/resume-anna.pdf`, через десять секунд появляется JSON. Тебе кивают и спрашивают: «А как мне загрузить своё?» Ответ «склонируй репозиторий и поставь .NET 10 SDK» заканчивает демо.

Чтобы ядром мог пользоваться кто-то кроме тебя, нужен **сетевой интерфейс**. Для веб-приложения это HTTP API: кто угодно — браузерная страница, Postman, другой сервис компании, n8n-воркфлоу — отправляет запрос и получает ответ. Ядро при этом не меняется: оно не знает, откуда пришёл текст.

### 2. Аналогия: окошко приёма в химчистке

В химчистке есть приёмщик и цех. Приёмщик принимает вещь, проверяет, что это вообще одежда, а не утюг, выписывает квитанцию и через время выдаёт результат. Он не чистит пятна. Цех чистит пятна и не разговаривает с клиентами.

- **Приёмщик** — наш endpoint `POST /analyze`. Принимает файл, проверяет форму запроса, отдаёт квитанцию (JSON) или вежливый отказ (ProblemDetails).
- **Цех** — сервисы `PdfTextExtractor`, `TextNormalizer`, `ResumeAnalyzerService`. Они ничего не знают об HTTP.

Если приёмщик начнёт сам выводить пятна, очередь встанет, а когда откроется второе окошко (например, Telegram-бот или пакетная обработка из папки), всю химию придётся дублировать. Ровно это и случается, когда промпт и вызов модели пишут прямо в handler'е.

### 3. Что даёт тонкий endpoint

Разделим ответственность по слоям:

```mermaid
flowchart LR
    B[Браузер / curl / Postman] -->|multipart: file + jobDescription| E["POST /analyze<br/>AnalyzeEndpoint"]
    E -->|Stream| X[PdfTextExtractor]
    X -->|сырой текст| N[TextNormalizer]
    N -->|чистый текст| A[ResumeAnalyzerService]
    A -->|IChatClient из AiCore| M[(LLM)]
    A -->|ResumeAnalysis| E
    E -->|200 JSON или ProblemDetails| B
```

Что заметить на схеме:

- endpoint знает только о `Stream`, строках и `ResumeAnalysis` — никакого промпта, никакой модели;
- `ResumeAnalyzerService` получает `IChatClient`, а не конкретный SDK — провайдер меняется конфигом (неделя 3);
- `IChatClient` приходит из AiCore уже с пайплайном: логирование → телеметрия → кэш → вызов функций → retry ([[06 — Сборка production-grade клиента|день 6]]).

Выигрыши от такой формы:

1. **Тестируемость.** `ResumeAnalyzerService` тестируется с фейковым `IChatClient` без поднятия веб-сервера. Endpoint тестируется с фейковым сервисом через `WebApplicationFactory`.
2. **Переиспользование.** Тот же сервис можно позвать из консольной утилиты, фонового обработчика очереди или MCP-сервера ([[Этап 3 — MCP-трек (.NET Lead)|Этап 3A]]).
3. **Понятные ошибки.** Перевод исключений в HTTP-коды сосредоточен в одном месте.

### 4. Как ASP.NET Core принимает файл

Когда браузер отправляет форму с файлом, тело запроса выглядит примерно так:

```text
POST /analyze HTTP/1.1
Content-Type: multipart/form-data; boundary=----X42

------X42
Content-Disposition: form-data; name="file"; filename="anna.pdf"
Content-Type: application/pdf

%PDF-1.7 ...бинарные байты...
------X42
Content-Disposition: form-data; name="jobDescription"

Senior .NET Developer, Azure, микросервисы
------X42--
```

ASP.NET Core разбирает это тело, кладёт части в `HttpRequest.Form`, а Minimal API привязывает их к параметрам handler'а:

- параметр типа `IFormFile` с именем `file` получает часть `name="file"`;
- параметр `[FromForm] string? jobDescription` получает текстовое поле.

Две важные детали:

- **Буферизация.** Маленькие файлы фреймворк держит в памяти, большие — сбрасывает во временный файл. Для резюме до 5 МБ это неважно, но поэтому у `IFormFile` есть только `OpenReadStream()`, а не готовый массив байт.
- **Лимиты.** По умолчанию Kestrel принимает тело до ~30 МБ, а разбор формы — ещё больше. Это слишком щедро для резюме; закрутим лимиты в [[33 — Проект 2 — ошибки, лимиты и стоимость|день 33]].

### 5. Почему handler вдруг требует antiforgery

В .NET 8 команда ASP.NET Core сделала безопасное поведение по умолчанию: если endpoint привязывает данные формы (`IFormFile`, `[FromForm]`), он помечается как требующий antiforgery-проверки. Без зарегистрированного antiforgery-middleware такой endpoint падает при запросе с ошибкой о том, что метаданные antiforgery есть, а middleware нет ⚠️ (точный текст зависит от версии).

Antiforgery защищает от CSRF: злой сайт заставляет браузер жертвы отправить форму на твой сайт, **а браузер автоматически прикладывает cookie жертвы**. Опасность есть только тогда, когда API аутентифицирует пользователя по cookie.

У нас аутентификации нет вообще (публичное демо), а страница из дня 32 будет вызывать API через `fetch` с того же origin. Поэтому сознательное решение для этого проекта — `.DisableAntiforgery()` на endpoint'е, с комментарием «почему». Если позже добавишь вход по cookie — antiforgery нужно вернуть. Это хороший пример: безопасность по умолчанию отключают только **осознанно и письменно**.

### 6. Ошибки как контракт: ProblemDetails

Плохое API на ошибку отдаёт `500` и HTML-страницу со стектрейсом или `400` с текстом «bad request». Клиенту (странице, другому сервису) с этим нечего делать: не понятно, показать ли пользователю сообщение, повторить ли запрос.

ProblemDetails — договорённость о форме ошибки:

```json
{
  "type": "https://httpstatuses.io/422",
  "title": "Не удалось извлечь текст",
  "status": 422,
  "detail": "В файле нет текстового слоя — возможно, это скан. Нужен OCR.",
  "instance": "/analyze",
  "traceId": "00-4bf92f..."
}
```

Что важно:

- `status` дублирует HTTP-код — удобно, когда JSON логируется отдельно;
- `title` — короткая человеческая фраза, её можно показать пользователю;
- `detail` — подробность для конкретного случая;
- `traceId` — связь с логами и трейсами из [[04 — Middleware — телеметрия OpenTelemetry|дня 4]]: пользователь присылает скриншот, ты находишь запрос.

Три строки в `Program.cs` включают ProblemDetails для всего приложения: `AddProblemDetails()`, `UseExceptionHandler()`, `UseStatusCodePages()`. После этого и необработанные исключения, и «пустые» 404/405 возвращаются в одном формате.

Таблица кодов, которые будут у нашего API (сегодня реализуем первые три, остальные — в день 33):

| Код | Когда | Кто виноват | Можно повторить? |
|---|---|---|---|
| 200 | Анализ готов | — | — |
| 400 | Нет файла, пустой файл, кривой запрос | Клиент | Нет, исправить запрос |
| 500 | Необработанная ошибка | Мы | Возможно |
| 413 | Файл больше 5 МБ | Клиент | Нет |
| 415 | Не PDF/DOCX | Клиент | Нет |
| 422 | Текст не извлечён / это не резюме | Содержимое | Нет |
| 429 | Превышен лимит запросов | Клиент | Да, после `Retry-After` |
| 502 | Модель вернула невалидный анализ дважды или провайдер недоступен после всех retry | Провайдер | Да, позже |
| 504 | Модель не ответила за 30 с | Провайдер | Да, позже |

Колонка «Можно повторить?» — ровно то, что нужно знать фронтенду, чтобы показать кнопку «Попробовать ещё раз» или нет.

### 7. Как проверить API без фронтенда

У тебя три инструмента:

1. **OpenAPI-документ.** В .NET 9+ `builder.Services.AddOpenApi()` + `app.MapOpenApi()` отдают JSON-описание по `/openapi/v1.json`. Встроенного Swagger UI больше нет ⚠️ — UI подключают пакетом (`Scalar.AspNetCore` или `Swashbuckle.AspNetCore.SwaggerUI`).
2. **`.http`-файл.** Visual Studio, Rider и VS Code (расширение REST Client) умеют отправлять запросы из текстового файла. Файл живёт в репозитории — это одновременно тест и документация.
3. **`curl`.** Самый переносимый: `curl -F "file=@samples/resume-anna.pdf" http://localhost:5080/analyze`.

Рекомендация: `.http`-файл в репозиторий обязательно (он пойдёт в README), UI — по вкусу.

## Практика

Работаем в репозитории `resume-analyzer`. Если в днях 28–30 ты назвал проекты иначе — подставь свои имена.

### Шаг 1. Создать веб-проект и подключить ядро

```bash
cd resume-analyzer
dotnet new web -n ResumeAnalyzer.Api -o src/ResumeAnalyzer.Api
dotnet sln add src/ResumeAnalyzer.Api
# ядро из дней 29–30 — если оно в отдельной библиотеке ResumeAnalyzer.Core:
dotnet add src/ResumeAnalyzer.Api reference src/ResumeAnalyzer.Core
# production-клиент из Этапа 1, неделя 1: кладём пакет в папку packages/ внутри репозитория
mkdir packages
cp ~/nuget-local/AiCore.0.1.0.nupkg packages/
dotnet add src/ResumeAnalyzer.Api package AiCore --version 0.1.0
dotnet add src/ResumeAnalyzer.Api package Microsoft.AspNetCore.OpenApi
dotnet user-secrets init --project src/ResumeAnalyzer.Api
dotnet user-secrets set "Anthropic:ApiKey" "<ключ>" --project src/ResumeAnalyzer.Api
```

`nuget.config` в корне репозитория — источник `packages/` указан относительным путём, поэтому пакет находится на любой машине, в CI и при `docker build` (день 34):

```xml
<configuration>
  <packageSources>
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
    <add key="repo-local" value="packages" /> <!-- путь относительно nuget.config -->
  </packageSources>
</configuration>
```

`appsettings.json`:

```json
{
  "Llm": {
    "Provider": "Anthropic",
    "Model": "claude-sonnet-5-6"
  },
  "Logging": {
    "LogLevel": { "Default": "Information", "Microsoft.AspNetCore": "Warning" }
  }
}
```

**Что заметить:**

- ключа в `appsettings.json` нет — он в User Secrets, как во всём Этапе 0 и 1;
- модель для анализа — Sonnet 5.6: задача требует аккуратного суждения; дешёвую Haiku 5.5 задействуем в день 33 для проверки «это вообще резюме?»;
- `~/nuget-local` из дня 6 есть только на твоей машине, поэтому `.nupkg` копируется в репозиторий. Это осознанный компромисс для портфолио: бинарник в git. В команде вместо него публикуют AiCore в GitHub Packages / Azure Artifacts или подключают исходники через git submodule + ProjectReference;
- при новой версии AiCore: `dotnet pack` → скопировать новый `.nupkg` в `packages/` → поднять версию в `.csproj`.

### Шаг 2. Program.cs — композиция

```csharp
using AiCore;
using ResumeAnalyzer.Api.Endpoints;
using ResumeAnalyzer.Core;

var builder = WebApplication.CreateBuilder(args);

// 1. AI-клиент со всем пайплайном недели 1 (logging, OTel, cache, functions, retry)
builder.Services.AddLlmClient(builder.Configuration);

// 2. Ядро анализатора (дни 29–30)
builder.Services.AddSingleton<IResumeTextExtractor, PdfTextExtractor>();
builder.Services.AddSingleton<TextNormalizer>();
builder.Services.AddSingleton<AnalysisValidator>();
builder.Services.AddScoped<ResumeAnalyzerService>();

// 3. HTTP-инфраструктура
builder.Services.AddProblemDetails();
builder.Services.AddOpenApi();

var app = builder.Build();

app.UseExceptionHandler();   // необработанные исключения → ProblemDetails 500
app.UseStatusCodePages();    // пустые 404/405 → ProblemDetails

if (app.Environment.IsDevelopment())
    app.MapOpenApi();        // /openapi/v1.json

app.MapAnalyzeEndpoints();

app.Run();

public partial class Program; // для WebApplicationFactory в тестах
```

**Что заметить:**

- `Program.cs` читается как оглавление: что подключено и в каком порядке. Ни строчки бизнес-логики;
- `AddLlmClient` — та самая одна строка из [[06 — Сборка production-grade клиента|дня 6]]. Логи, трейсы и retry появились в веб-проекте бесплатно;
- `ResumeAnalyzerService` — scoped: на каждый запрос свой экземпляр. Можно и singleton, если сервис не хранит состояния, но scoped безопаснее, когда позже появятся scoped-зависимости (например, `DbContext` для истории анализов);
- `public partial class Program` нужен, чтобы интеграционные тесты могли поднять приложение в памяти.

### Шаг 3. Endpoint — тонкий приёмщик

`src/ResumeAnalyzer.Api/Endpoints/AnalyzeEndpoints.cs`:

```csharp
using Microsoft.AspNetCore.Http.HttpResults;
using Microsoft.AspNetCore.Mvc;
using ResumeAnalyzer.Core;

namespace ResumeAnalyzer.Api.Endpoints;

public static class AnalyzeEndpoints
{
    public static IEndpointRouteBuilder MapAnalyzeEndpoints(this IEndpointRouteBuilder app)
    {
        app.MapPost("/analyze", AnalyzeAsync)
           .WithName("AnalyzeResume")
           .WithSummary("Анализирует резюме (PDF) и возвращает ResumeAnalysis")
           // Нет аутентификации по cookie → CSRF неприменим. Включим обратно, если появится вход.
           .DisableAntiforgery()
           .Produces<ResumeAnalysis>(StatusCodes.Status200OK)
           .ProducesProblem(StatusCodes.Status400BadRequest)
           .ProducesProblem(StatusCodes.Status422UnprocessableEntity);

        return app;
    }

    private static async Task<Results<Ok<ResumeAnalysis>, ProblemHttpResult>> AnalyzeAsync(
        IFormFile? file,
        [FromForm] string? jobDescription,
        IResumeTextExtractor extractor,
        TextNormalizer normalizer,
        ResumeAnalyzerService analyzer,
        CancellationToken ct)
    {
        // 1. Форма запроса — дело приёмщика
        if (file is null || file.Length == 0)
            return TypedResults.Problem(
                title: "Файл не загружен",
                detail: "Отправь резюме в поле формы 'file' (multipart/form-data).",
                statusCode: StatusCodes.Status400BadRequest);

        // 2. Цех: extract → normalize
        await using var stream = file.OpenReadStream();
        var extraction = await extractor.ExtractAsync(stream, ct);   // ExtractionResult(Text, Pages, Warnings)
        var text = normalizer.Normalize(extraction.Text);

        if (string.IsNullOrWhiteSpace(text))
            return TypedResults.Problem(
                title: "Не удалось извлечь текст",
                detail: "В файле нет текстового слоя — возможно, это скан.",
                statusCode: StatusCodes.Status422UnprocessableEntity);

        // 3. Цех: analyze
        var analysis = await analyzer.AnalyzeAsync(text, jobDescription, ct);

        // 4. Перевод в HTTP
        return TypedResults.Ok(analysis);
    }
}
```

**Что заметить:**

- handler — 25 строк, и в нём нет ни промпта, ни модели, ни JSON-схемы;
- `IFormFile?` nullable: если клиент забыл поле, мы сами вернём понятный 400, а не дефолтную ошибку привязки;
- `CancellationToken ct` — это `HttpContext.RequestAborted`. Пользователь закрыл вкладку → токен отменяется → вызов модели прерывается, и ты не платишь за ответ, который никто не прочитает;
- возвращаемый тип `Results<Ok<ResumeAnalysis>, ProblemHttpResult>` попадает в OpenAPI: потребители видят оба варианта ответа;
- проверка «пустой текст» — временная; в день 33 её заменит `ResumeGuard` с порогом 200 символов и проверкой «это вообще резюме?».

> [!tip] Если `ExtractAsync` у тебя синхронный
> В дне 29 экстрактор мог получиться синхронным (PdfPig читает документ синхронно). Это нормально: оберни вызов или оставь `Extract(stream)`. Главное — не читать файл в `byte[]` дважды.

### Шаг 4. Перевод исключений ядра в HTTP

Ядро может бросить исключения, которые означают не «баг», а «плохой ввод» — например, PdfPig на зашифрованном или битом PDF. Их не нужно ловить в каждом handler'е: в .NET 8+ есть `IExceptionHandler`.

```csharp
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;

namespace ResumeAnalyzer.Api;

public sealed class ResumeExceptionHandler(IProblemDetailsService problems, ILogger<ResumeExceptionHandler> log)
    : IExceptionHandler
{
    public async ValueTask<bool> TryHandleAsync(HttpContext http, Exception ex, CancellationToken ct)
    {
        var (status, title) = ex switch
        {
            UnreadableDocumentException u => (StatusCodes.Status422UnprocessableEntity, $"Файл не удалось прочитать ({u.Reason})"),
            AnalysisFailedException       => (StatusCodes.Status502BadGateway, "Не удалось получить корректный анализ"),
            _ => (0, "")
        };
        if (status == 0) return false;               // не наше — пусть обработает дефолтный handler (500)

        log.LogWarning(ex, "Resume request failed: {Title}", title);
        http.Response.StatusCode = status;
        return await problems.TryWriteAsync(new ProblemDetailsContext
        {
            HttpContext = http,
            ProblemDetails = new ProblemDetails { Status = status, Title = title, Detail = ex.Message },
            Exception = ex
        });
    }
}
```

Регистрация в `Program.cs` (до `Build()`):

```csharp
builder.Services.AddExceptionHandler<ResumeExceptionHandler>();
```

**Что заметить:**

- `UnreadableDocumentException` (с `Reason`: `Empty`, `Corrupted`, `Encrypted`, `Unsupported`) и `AnalysisFailedException` — исключения ядра из дней 29–30: экстрактор оборачивает ошибки PdfPig в `UnreadableDocumentException`, сервис после неудачного повтора валидации ([[10 — Валидация и обработка ошибок вывода|паттерн дня 10]]) бросает `AnalysisFailedException`;
- 502 Bad Gateway для «модель вернула мусор» честен: проблема у вышестоящей системы, а не у клиента и не в нашем коде;
- `ex.Message` в `detail` — только для наших исключений, где сообщение написано для людей. Для неизвестных исключений текст не показываем (там может быть путь к файлу или строка подключения).

### Шаг 5. Проверить через `.http`-файл и curl

`src/ResumeAnalyzer.Api/ResumeAnalyzer.Api.http`:

```http
@host = http://localhost:5080

### Успешный анализ
POST {{host}}/analyze
Content-Type: multipart/form-data; boundary=boundary

--boundary
Content-Disposition: form-data; name="file"; filename="resume-anna.pdf"
Content-Type: application/pdf

< ../../samples/resume-anna.pdf
--boundary
Content-Disposition: form-data; name="jobDescription"

Senior .NET Developer: ASP.NET Core, Azure, микросервисы, опыт менторства
--boundary--

### Нет файла → 400
POST {{host}}/analyze
Content-Type: multipart/form-data; boundary=boundary

--boundary
Content-Disposition: form-data; name="jobDescription"

Что угодно
--boundary--
```

То же через `curl`:

```bash
curl -s -F "file=@samples/resume-anna.pdf" \
     -F "jobDescription=Senior .NET Developer, Azure" \
     http://localhost:5080/analyze | jq
```

Ожидаемый ответ (пример — у тебя текст будет другим):

```json
{
  "summary": "Backend-разработчик .NET с 7 годами опыта, последние 3 года — тимлид команды из 5 человек.",
  "strengths": ["ASP.NET Core и EF Core в продакшене", "Опыт с Azure Service Bus", "Менторство джунов"],
  "weaknesses": ["Нет упоминания Kubernetes", "Мало конкретики о масштабе систем"],
  "fit": "Strong",
  "score": 82
}
```

**Что заметить:**

- `fit` пришёл строкой `"Strong"`, а не числом `0`. Если у тебя число — включи `JsonStringEnumConverter` в `ConfigureHttpJsonOptions` (и тот же конвертер должен быть у structured output в ядре, иначе контракты разъедутся);
- в консоли приложения видны логи вызова модели из `UseLogging` (модель, токены, время) — пайплайн AiCore работает в вебе без единой строчки нового кода;
- запрос без файла вернул ProblemDetails с `traceId`, а не HTML.

Включение строковых enum'ов:

```csharp
builder.Services.ConfigureHttpJsonOptions(o =>
    o.SerializerOptions.Converters.Add(new System.Text.Json.Serialization.JsonStringEnumConverter()));
```

### Шаг 6 (по желанию). UI для OpenAPI

```bash
dotnet add src/ResumeAnalyzer.Api package Scalar.AspNetCore
```

```csharp
if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
    app.MapScalarApiReference();   // ⚠️ имя метода сверь с README пакета; UI по /scalar
}
```

**Что заметить:** UI — только для Development. Публичное описание API в проде — отдельное решение (иногда нужно, иногда это лишняя поверхность атаки).

### Шаг 7. Интеграционный тест endpoint'а

Тонкий endpoint легко проверить, подменив AI-часть. В тестовом проекте:

```csharp
public sealed class AnalyzeEndpointTests(WebApplicationFactory<Program> factory)
    : IClassFixture<WebApplicationFactory<Program>>
{
    [Fact]
    public async Task Returns400_WhenFileMissing()
    {
        var client = factory.CreateClient();
        using var form = new MultipartFormDataContent { { new StringContent("x"), "jobDescription" } };

        var response = await client.PostAsync("/analyze", form);

        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        Assert.Equal("application/problem+json", response.Content.Headers.ContentType?.MediaType);
    }

    [Fact]
    public async Task Returns200_WithFakeModel()
    {
        var client = factory.WithWebHostBuilder(b => b.ConfigureServices(s =>
        {
            s.RemoveAll<IChatClient>();
            s.AddSingleton<IChatClient>(new FakeChatClient(CannedJson.GoodAnalysis)); // отдаёт заранее заготовленный JSON
        })).CreateClient();

        using var form = new MultipartFormDataContent
        {
            { new ByteArrayContent(File.ReadAllBytes("samples/resume-anna.pdf")), "file", "resume-anna.pdf" }
        };

        var response = await client.PostAsync("/analyze", form);

        response.EnsureSuccessStatusCode();
        var analysis = await response.Content.ReadFromJsonAsync<ResumeAnalysis>(JsonOptions.Web);
        Assert.InRange(analysis!.Score, 0, 100);
    }
}
```

**Что заметить:**

- первый тест не трогает модель вообще — проверяет только приёмщика;
- во втором `FakeChatClient` (тот же приём, что `ChaosChatClient` из [[05 — Middleware — retry и устойчивость|дня 5]]) возвращает заготовленный JSON. Тест бесплатный, быстрый и детерминированный;
- ключ к модели тестам не нужен — значит, они пойдут и в CI.

## Грабли

> [!warning] Промпт и вызов модели прямо в handler'е
> **Симптом:** в `Program.cs` 150 строк: чтение PDF, сборка промпта, `GetResponseAsync<ResumeAnalysis>`, валидация, маппинг. **Почему плохо:** не протестировать без HTTP, не переиспользовать из другого входа (бот, очередь, MCP), любое изменение промпта трогает веб-слой. **Что делать:** endpoint только принимает и переводит в HTTP; вся логика в `ResumeAnalyzerService`.

> [!warning] Ошибка «antiforgery metadata, but no middleware»
> **Симптом:** endpoint с `IFormFile` падает 500 при первом же запросе. **Почему:** с .NET 8 привязка формы по умолчанию требует antiforgery. **Что делать:** либо `AddAntiforgery()` + `UseAntiforgery()` и токен в форме, либо осознанный `.DisableAntiforgery()` с комментарием, почему CSRF здесь неприменим (нет cookie-аутентификации). Не отключай «потому что мешало».

> [!warning] Стектрейс в ответе
> **Симптом:** при ошибке клиент получает текст исключения с путями к файлам и именами классов. **Почему плохо:** утечка внутренностей и бесполезно для клиента. **Что делать:** `AddProblemDetails` + `UseExceptionHandler`; свои исключения переводить в понятные коды через `IExceptionHandler`; для неизвестных — только `traceId`.

> [!warning] Игнорирование `CancellationToken`
> **Симптом:** пользователь закрыл вкладку, а в логах через 15 секунд всё равно «analysis completed», и токены списаны. **Почему:** токен запроса не передан в `AnalyzeAsync` и дальше в `IChatClient`. **Что делать:** прокидывать `ct` до самого вызова модели — `HttpContext.RequestAborted` приходит в handler бесплатно.

> [!warning] Разные настройки JSON у API и у structured output
> **Симптом:** модель возвращает `"fit": "Strong"`, а API отдаёт `"fit": 0`, или наоборот — десериализация в ядре падает. **Почему:** у `ConfigureHttpJsonOptions` и у опций structured output разные конвертеры enum'ов. **Что делать:** одно место с `JsonSerializerOptions` (например, `JsonOptions.Web` в ядре) и использовать его в обоих местах.

> [!warning] Пакет AiCore, который есть только у тебя
> **Симптом:** `dotnet restore` на чужой машине, в CI или в `docker build`: «Unable to find package AiCore». **Почему:** `nuget.config` указывает на `~/nuget-local`, а эта папка существует только на твоём компьютере. **Что делать:** положить `.nupkg` в `packages/` репозитория и указать относительный путь (шаг 1); в командной разработке — приватный фид (GitHub Packages, Azure Artifacts).

## 💡 Архитектор-угол

**Держи контроллер тонким: вся AI-логика в сервисе. Так её легко тестировать и переиспользовать.** Это совет из исходного плана, и у него есть продолжение, важное именно для AI-систем: модель — самая дорогая, медленная и непредсказуемая зависимость в приложении. Чем лучше она изолирована за интерфейсом (`IChatClient`) и сервисом (`ResumeAnalyzerService`), тем дешевле её заменить, закэшировать, замокать в тестах или вынести в отдельный процесс.

Про DTO. Сейчас `ResumeAnalysis` одновременно контракт с моделью и контракт API. Для портфолио это нормальное упрощение. В реальной системе их разделяют: схему для модели меняют часто (добавили поле `Reasoning`, переименовали для лучшего понимания моделью), а публичный контракт API — редко и с версионированием. Когда разойдутся — заведи `ResumeAnalysisResponse` и маппинг. Запиши это решение в заметку как «осознанный долг».

Про синхронность. Анализ длится 5–15 секунд. Для демо синхронный `POST /analyze` идеален. Под нагрузкой (сотни резюме в час, HR загружает пачку) правильнее асинхронная схема: `POST /analyses` → `202 Accepted` + `Location: /analyses/{id}`, обработка в фоне через очередь, клиент опрашивает статус или получает уведомление. Это паттерн из [[Этап 4 — AI Architecture]]; сегодня достаточно уметь объяснить, когда на него переходить.

## Самопроверка

> [!question]- Почему AI-логику выносят из endpoint'а в сервис? Назови три выигрыша.
> Тестируемость (сервис тестируется с фейковым `IChatClient` без веб-сервера, endpoint — с фейковым сервисом), переиспользование (тот же анализ из консоли, очереди, бота, MCP-сервера), локализация изменений (промпт меняется без касания HTTP-слоя). Плюс понятная граница ответственности: endpoint переводит в HTTP, сервис решает задачу.

> [!question]- Что такое multipart/form-data и почему файл не приходит JSON'ом?
> Это формат тела, в котором несколько частей с отдельными заголовками; так браузер отправляет формы с файлами. JSON не умеет бинарные данные — пришлось бы кодировать файл в Base64 (+33 % размера и весь файл в памяти). Multipart передаёт байты как есть и позволяет рядом передать обычные поля (`jobDescription`).

> [!question]- Почему endpoint с `IFormFile` в .NET 8+ может требовать antiforgery и когда её разумно отключить?
> Привязка формы по умолчанию помечает endpoint как требующий antiforgery — защита от CSRF. CSRF опасен, когда браузер сам прикладывает учётные данные (cookie). Если аутентификации по cookie нет (публичное демо, или API с токеном в заголовке), можно отключить `.DisableAntiforgery()` — осознанно, с комментарием. При появлении cookie-входа защиту нужно вернуть.

> [!question]- Чем ProblemDetails лучше, чем `return Results.BadRequest("ошибка")`?
> Единый машиночитаемый формат для всех ошибок (`type`, `title`, `status`, `detail`, `traceId`). Фронтенд и другие сервисы обрабатывают ошибки одним кодом, показывают `title` пользователю, по `traceId` ты находишь запрос в логах и трейсах. Стандарт (RFC 9457) понятен любым клиентам и инструментам.

> [!question]- Зачем прокидывать `CancellationToken` до вызова модели?
> Если пользователь закрыл вкладку или клиент оборвал соединение, `HttpContext.RequestAborted` отменяется. Без проброса вызов модели продолжится: ты потратишь время сервера и заплатишь за токены ответа, который никто не увидит. С пробросом SDK прерывает HTTP-запрос к провайдеру.

> [!question]- Какой HTTP-код вернуть, если модель после повторной попытки так и не дала валидный анализ, и почему?
> 502 Bad Gateway: сервис работает, запрос клиента корректный, а вышестоящая система (модель) вернула некорректный ответ. 500 означал бы баг у нас, 422 — проблему во входных данных. Код влияет на поведение клиента: 502 и 504 можно повторить позже, 4xx — нет.

> [!question]- Почему тест с `FakeChatClient` полезнее, чем тест с настоящей моделью, для проверки endpoint'а?
> Он проверяет именно приёмщика (привязку, коды, формат), а не качество модели. Детерминированный (всегда тот же ответ), быстрый, бесплатный, не требует ключа — значит, работает в CI. Качество модели проверяется отдельно — evals на наборе резюме ([[Evals и LLMOps — курс/03 — Golden sets|golden set]]).

> [!question]- Когда синхронный `POST /analyze` перестаёт подходить и что вместо него?
> Когда анализ долгий относительно таймаутов прокси/браузера, а запросов много (пакетная загрузка, нагрузка, дорогие модели с thinking). Тогда — асинхронная схема: `202 Accepted` + идентификатор, обработка в фоне через очередь, опрос статуса или уведомление (webhook, SignalR). Так соединения не висят, нагрузку можно сглаживать, а сбои — ретраить без участия пользователя.

## Задание

- [ ] **1.** Создай `ResumeAnalyzer.Api` с `POST /analyze` поверх ядра дней 29–30 и AiCore.

> [!info] Как делать задание 1
> **Зачем:** превратить ядро в сервис, которым можно пользоваться без твоей машины, — это шаг «serve» из дизайна дня 28.
> **Как это выглядит на реальных проектах:** AI-функция почти всегда живёт за HTTP API или очередью; `Program.cs` — композиция, endpoints — тонкие, логика — в сервисах, клиент к модели — общий модуль команды.
> **Как делать:**
> 1. Шаг 1: проект, ссылки на ядро и пакет AiCore, User Secrets, `nuget.config`.
> 2. Шаг 2: `Program.cs` с `AddLlmClient`, регистрацией сервисов и ProblemDetails.
> 3. Шаг 3: `AnalyzeEndpoints` с `.DisableAntiforgery()` и комментарием, почему.
> 4. Шаг 4: `ResumeExceptionHandler` для исключений ядра.
> 5. Включи строковые enum'ы (шаг 5) и сверь, что ядро использует те же `JsonSerializerOptions`.
>
> **Готово, когда:** `curl -F "file=@samples/resume-anna.pdf" …/analyze` возвращает `ResumeAnalysis` с `fit` строкой, запрос без файла — ProblemDetails 400, в консоли видны логи вызова модели.
> **Время:** 70 мин.

- [ ] **2.** Заведи `.http`-файл минимум с четырьмя запросами: успех, успех с вакансией, нет файла, битый PDF.

> [!info] Как делать задание 2
> **Зачем:** запросы в репозитории — это и ручной тест, и живая документация API, которая пойдёт в README.
> **Как это выглядит на реальных проектах:** в репозитории сервиса лежит `.http`- или Bruno/Postman-коллекция; новый человек в команде проверяет API за минуту, не читая код.
> **Как делать:**
> 1. Возьми шаблон из шага 5.
> 2. Для «битого PDF» положи в `samples/` файл `broken.pdf` — переименованный `.txt` или обрезанный PDF.
> 3. Прогони все четыре, запиши фактические коды и `title`.
>
> **Шаблон записи:**
> ```text
> Запрос                 | Ожидаемый код | Фактический | title
> успех                  | 200           |             |
> успех + вакансия       | 200           |             |
> нет файла              | 400           |             |
> битый PDF              | 422           |             |
> ```
> **Готово, когда:** все четыре запроса дают ожидаемые коды; если битый PDF даёт 500 — допиши обёртку исключения в экстракторе.
> **Время:** 25 мин.

- [ ] **3.** Напиши два интеграционных теста через `WebApplicationFactory`: 400 без файла и 200 с `FakeChatClient`.

> [!info] Как делать задание 3
> **Зачем:** доказать, что endpoint тонкий: его можно проверить без модели, бесплатно и в CI.
> **Как это выглядит на реальных проектах:** AI-сервисы покрывают двумя уровнями — детерминированные тесты кода с фейковой моделью (в каждом PR) и evals качества на наборе данных (по расписанию или перед релизом).
> **Как делать:**
> 1. Тестовый проект `tests/ResumeAnalyzer.Tests` (xUnit), пакет `Microsoft.AspNetCore.Mvc.Testing`.
> 2. `FakeChatClient : IChatClient`, который на любой запрос отдаёт заготовленный JSON анализа (можно взять реальный ответ из шага 5).
> 3. Два теста из шага 7; убедись, что они проходят без ключа API (временно убери User Secrets или запусти в чистом окружении).
>
> **Готово, когда:** `dotnet test` зелёный без доступа к модели, оба теста проверяют и код, и `Content-Type: application/problem+json` для ошибки.
> **Время:** 45 мин.

- [ ] **4.** Заметка `Project2 api.md` в `ai-foundations/notes/stage-1/`.

> [!info] Как делать задание 4
> **Зачем:** зафиксировать контракт API и DI-схему — из этой заметки собирается раздел README в день 34.
> **Как это выглядит на реальных проектах:** у каждого сервиса есть страница «API contract»: endpoints, форматы, коды ошибок, кто вызывает.
> **Как делать:**
> 1. Таблица endpoints (пока один) с полями запроса и ответа.
> 2. Таблица кодов ошибок из теории (п. 6) с колонкой «реализовано сегодня / в день 33».
> 3. DI-схема: что регистрируется, с каким lifetime и почему.
> 4. Раздел «Осознанные решения»: `DisableAntiforgery` (почему), DTO = контракт модели (долг), синхронный endpoint (когда менять на 202).
>
> **Шаблон:**
> ````markdown
> # Project 2 — API
> ## Endpoints
> | Метод | Путь | Вход | Выход |
> |---|---|---|---|
> | POST | /analyze | multipart: file (PDF), jobDescription? | 200 ResumeAnalysis / ProblemDetails |
> ## Ошибки
> ...
> ## DI
> - IChatClient — AddLlmClient (AiCore 0.1.0), singleton
> - ResumeAnalyzerService — scoped, потому что ...
> ## Осознанные решения
> ...
> ````
> **Готово, когда:** по заметке другой разработчик может вызвать API и понять, какие ошибки обрабатывать, не открывая код.
> **Время:** 20 мин.

## Почитать дальше

- Microsoft Learn: «Minimal APIs overview», «File uploads in Minimal APIs», «Handle errors in Minimal APIs» (ProblemDetails, `IExceptionHandler`).
- Microsoft Learn: «Antiforgery with Minimal APIs» — почему привязка формы требует проверку с .NET 8.
- RFC 9457 «Problem Details for HTTP APIs».
- Microsoft Learn: «Generate OpenAPI documents» (.NET 9+), «Integration tests in ASP.NET Core» (`WebApplicationFactory`).
