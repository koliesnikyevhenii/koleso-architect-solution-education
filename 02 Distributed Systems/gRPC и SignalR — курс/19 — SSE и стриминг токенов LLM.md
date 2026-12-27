[[18 — Практикум и итоговый тест|← Урок 18]] · [[00 — Оглавление|Оглавление]]

# Урок 19 — SSE и стриминг токенов LLM

> [!summary] Коротко
> Ты открываешь чат с AI-моделью, задаёшь вопрос — и ответ появляется по словам, а не целиком через 15 секунд. Это **стриминг токенов**, и почти всегда он работает на **Server-Sent Events (SSE)**.
>
> SSE — самый простой способ push по обычному HTTP. Клиент делает один запрос, сервер отвечает с `Content-Type: text/event-stream` и **не закрывает ответ**, а дописывает в него события. Так стримят Anthropic, OpenAI и MCP Streamable HTTP.
>
> В .NET 10 для этого есть `TypedResults.ServerSentEvents`: он принимает `IAsyncEnumerable<SseItem<T>>`, и в него прямо перекладывается поток `IChatClient.GetStreamingResponseAsync` из **Microsoft.Extensions.AI**.
>
> Код здесь короткий. Главное в уроке — три архитектурных вопроса:
> - **отмена** — оператор закрыл вкладку, значит, генерацию и её оплату надо остановить;
> - **буферизация прокси** — nginx, App Service, Front Door могут «съесть» стрим и отдать ответ одним куском;
> - **выбор** между SSE, SignalR и gRPC server streaming.

> [!info] Урок-дополнение
> Добавлен после практикума (урок 18): курс изначально заканчивался на REST/gRPC/SignalR, а для архитектора AI-систем стриминг токенов — самый частый real-time сценарий. Можно проходить сразу после урока 17 или после практикума. Опирается на уроки 4 (server streaming), 7 (cancellation), 14–16 (транспорты и auth SignalR), 17 (матрица выбора).

## Цель

После урока ты сможешь:

1. Объяснить, что летит по проводу в SSE, и прочитать поток событий глазами.
2. Добавить в Fleet сервис `Fleet.Assistant` — AI-ассистента оператора: оператор спрашивает «почему r7 тормозит на подъёме?», сервис собирает контекст из телеметрии и стримит ответ Claude в браузер токен за токеном.
3. Обосновать, почему здесь SSE, а не SignalR или gRPC, и записать это в ADR-007.
4. Сделать так, чтобы закрытая вкладка останавливала генерацию и не тратила деньги.
5. Найти и починить буферизацию на прокси, из-за которой стрим приходит одним куском.
6. Разобраться с heartbeat, ошибками посреди стрима, автоматическим переподключением `EventSource` и ограничением одновременных генераций.

## Где мы в курсе и зачем этот урок

За курс ты построил Fleet: роботы шлют телеметрию по gRPC (уроки 3–6), Dashboard раздаёт её операторам через SignalR (уроки 14–16), а в уроке 17 все взаимодействия разложены в карту и записаны в ADR-007. В уроке 17 впервые появился SSE — для киоска со статусом одного робота.

Теперь новая задача. Операторы 50 человек (в сценарии роста — 500), и они тратят время, разбираясь в графиках телеметрии: почему робот тормозит, почему садится батарея. Бизнес просит AI-ассистента: вопрос текстом — ответ на основе последних 10 минут телеметрии.

Ответ модели генерируется 5–20 секунд. Если показать его целиком в конце, оператор 15 секунд смотрит на спиннер и думает, что всё зависло. Если показывать по словам, первое слово появляется через полсекунды — и ожидание ощущается иначе. Вопрос урока: **как довести поток токенов от модели до браузера**, не потеряв его на прокси, не заплатив за брошенные ответы и не построив лишней инфраструктуры.

| Результат урока | Где используется |
|---|---|
| `Fleet.Assistant` с эндпоинтом `POST /api/assistant/stream` | Курс [[Edge AI Capstone — Robot Fleet Platform — курс/09 — Nuxt Robotics Control Center и SignalR\|Edge AI Capstone, урок 9]]: компонент «Спросить ассистента» |
| Правило «один вопрос — один стрим → SSE» | ADR-007 (урок 17): новая строка про AI-ассистента |
| Чек-лист «стрим не буферизуется» (nginx, App Service, AGW, Front Door) | Любой AI-сервис за прокси; [[Evals и LLMOps — курс/11 — Cost и latency engineering\|Cost и latency engineering]] |
| Метрики TTFT и tokens/sec | [[Evals и LLMOps — курс/07 — Tracing и OpenTelemetry GenAI\|Tracing и OpenTelemetry GenAI]] |
| Понимание SSE как транспорта | [[Этап 3 — MCP-трек (.NET Lead)]]: MCP Streamable HTTP |

## Термины

- **Токен** — кусочек текста, которым модель оперирует и за который берёт деньги: часть слова, слово или знак. Пример: «Робот r7 на подъёме» — это несколько токенов. Модель генерирует их по одному, поэтому и стримить можно по одному.
- **SSE / `text/event-stream`** — формат: блоки строк `event:`, `data:`, `id:`, `retry:`, разделённые пустой строкой; строки, начинающиеся с `:`, — комментарии (heartbeat). Пример: блок `event: token` + `data: {"text":"Робот r7 "}` — один кусочек ответа ассистента.
- **`EventSource`** — браузерный API для SSE: только **GET**, без кастомных заголовков, автоматический reconnect с заголовком `Last-Event-ID`. Пример: киоск статуса робота из урока 17. Для ассистента он не подходит — нужен POST с вопросом.
- **`SseItem<T>`** (`System.Net.ServerSentEvents`) — одно событие: данные `T`, тип события, `EventId` и `ReconnectionInterval`. Пример: `SseItem<AssistantEvent>` с типом `"token"`.
- **`TypedResults.ServerSentEvents`** (.NET 10) — результат эндпоинта, который выставляет `Content-Type: text/event-stream`, отключает буферизацию и сериализует `T` в JSON (строки — как есть). Проверено 2026-12-18 по learn.microsoft.com.
- **`IChatClient`** (Microsoft.Extensions.AI) — общий интерфейс для чат-моделей разных провайдеров. `GetStreamingResponseAsync` возвращает `IAsyncEnumerable<ChatResponseUpdate>`.
- **`ChatResponseUpdate`** — порция потокового ответа: текст, вызовы инструментов, usage (сколько токенов потрачено), `FinishReason`.
- **TTFT** (time to first token) — время до первого токена; главная UX-метрика чата, ради неё и стримят. Пример: ответ ассистента целиком занимает 8 с, но TTFT 600 мс — оператор видит, что ответ пошёл.
- **Backpressure** — замедление производителя, когда потребитель не успевает. Пример: у оператора медленный Wi-Fi — сервер должен читать поток от Claude медленнее, а не копить его в памяти.
- **Буферизация прокси** — прокси (nginx, балансировщик) собирает ответ целиком или крупными кусками, прежде чем отдать клиенту. Для обычного HTTP это ускорение, для стрима — катастрофа.
- **Heartbeat** — пустое служебное событие раз в N секунд, чтобы промежуточные узлы не закрыли «молчащее» соединение по таймауту простоя.

## Теория

### 1. Почему стримят ответ модели

Представь, что ты звонишь в справочную. Вариант А: оператор молчит 15 секунд, потом выдаёт ответ одним абзацем. Вариант Б: оператор сразу начинает говорить, и ты слушаешь ответ по мере того, как он формулируется. Время до конца ответа одинаковое, но во втором случае ты с первой секунды знаешь, что тебя услышали, и можешь перебить, если разговор пошёл не туда.

Модель генерирует ответ токен за токеном — она и так «говорит постепенно». Стриминг просто не прячет это от пользователя. Отсюда главная мысль урока: **стрим — это UX, а не производительность**. Полное время ответа не меняется; меняется TTFT.

Но стрим добавляет и возможность, важную для денег: если оператор понял, что ответ не о том, он жмёт «Стоп» — и генерация прекращается. Модель тарифицирует сгенерированные токены, поэтому каждый неотменённый ответ, который никто не читает, — прямые потери.

### 2. Что летит по проводу

SSE — это обычный HTTP-ответ, который долго не заканчивается.

```
HTTP/1.1 200 OK
Content-Type: text/event-stream
Cache-Control: no-cache

event: token
id: 1
data: {"text":"Робот r7 "}

event: token
id: 2
data: {"text":"на подъёме упирается в лимит тока"}

: ping

event: done
data: {"inputTokens":812,"outputTokens":164,"finishReason":"stop"}
```

Как читать:

- **Заголовки** приходят сразу, статус 200 — тоже сразу. Дальше тело дописывается по мере генерации.
- **Каждое событие** — несколько строк `поле: значение`, а конец события — пустая строка.
- **`event:`** — тип события: `token` (кусок текста), `done` (конец с usage), `error` (ошибка), `ping`.
- **`id:`** — номер события; браузер при переподключении отправит последний в `Last-Event-ID`.
- **`: ping`** — строка-комментарий: клиент её игнорирует, но для прокси соединение «не молчит».

Поскольку это обычный HTTP, SSE проходит через корпоративные прокси, работает с HTTP/2 (мультиплексирование снимает лимит 6 соединений на домен у HTTP/1.1), логируется и авторизуется так же, как REST.

### 3. Путь токена от модели до браузера

```mermaid
sequenceDiagram
    participant B as Nuxt (браузер)
    participant P as nginx / Front Door
    participant A as Fleet.Assistant
    participant C as Claude API
    B->>P: POST /api/assistant/stream (Bearer / cookie BFF)
    P->>A: proxy_pass (буферизация OFF!)
    A->>C: messages.stream (SSE от Anthropic)
    loop каждый chunk
        C-->>A: content_block_delta
        A-->>P: event: token
        P-->>B: event: token
    end
    B--xA: закрыл вкладку → RequestAborted
    A--xC: CancellationToken → обрыв HTTP-запроса к Claude
```

Что здесь важно:

- **Цепочка из двух участков, и оба — SSE.** Claude → `Fleet.Assistant` — тоже поток событий. Microsoft.Extensions.AI прячет его за `IAsyncEnumerable<ChatResponseUpdate>`, и сервис просто перекладывает поток из одного `IAsyncEnumerable` в другой.
- **Прокси посередине** — главный источник проблем (раздел 6). Одна строка конфигурации с буферизацией — и весь стрим приходит одним куском.
- **Отмена идёт в обратную сторону:** вкладка закрыта → обрыв соединения → `RequestAborted` → токен отмены → обрыв HTTP-запроса к Claude. Это та же цепочка отмены, что в уроке 7, только на HTTP.

### 4. SSE vs SignalR vs gRPC server streaming для AI-чата

В уроке 17 правило звучало так: «простой односторонний push без групп → SSE». Проверим, подходит ли оно ассистенту. Колонки — три кандидата, строки — свойства, важные для AI-чата.

| Критерий | SSE (`ServerSentEvents`) | SignalR | gRPC server streaming |
|---|---|---|---|
| Направление | Сервер → клиент; вопрос — отдельный POST | Двусторонне | Сервер → клиент (есть bidi) |
| Браузер | ✅ нативно (`EventSource` / `fetch`) | ✅ через клиентскую библиотеку | ⚠️ только gRPC-Web, хуже DX |
| Состояние на сервере | Нет: один запрос = один ответ | Соединение, группы, sticky/backplane | Нет (HTTP/2 stream) |
| Масштабирование | Как обычный HTTP, любой LB | Sticky sessions + Redis/Azure SignalR | L7/client-side LB |
| Auth | Заголовок (fetch) или cookie | `access_token` в query для WS | Metadata |
| Reconnect / resume | `Last-Event-ID` (но resume генерации — ваша задача) | Stateful reconnect | Нет, переотправить запрос |
| Когда выбирать | **Ответ на один запрос** (чат, генерация, summarization) | Многопользовательские push (кто-то ещё видит ответ, совместная работа, уведомления «агент закончил») | Сервис → сервис, внутренний AI-gateway |

Правило: **«один вопрос — один стрим ответа» → SSE**.

- **SSE** выигрывает, потому что у ассистента ровно такая форма: оператор спросил — получил поток ответа — всё. Ни групп, ни постоянного соединения, ни backplane не нужно, а масштабирование — как у обычного HTTP.
- **SignalR** оправдан, когда ответ агента должны видеть несколько людей сразу (смена в диспетчерской смотрит один разбор аварии) или когда агент сам инициирует сообщения (фоновая задача «проанализируй всю ночь», human-in-the-loop «подтверди действие»).
- **gRPC** — между внутренними сервисами: например, `Fleet.Assistant` → внутренний AI-gateway, который хранит ключи, лимиты и маршрутизацию по моделям.

### 5. Backpressure и отмена

**Backpressure.** SSE работает поверх TCP. Если клиент медленный, `WriteAsync` в ответ начинает ждать (заполнились буферы Kestrel и TCP-окно), `await foreach` не берёт следующий элемент, и **ваш** pull из стрима Claude тоже останавливается. Это естественная pull-модель `IAsyncEnumerable` — без явных очередей.

Аналогия — конвейер, где следующий ящик кладут, только когда предыдущий забрали. Ломается она, если между производителем и потребителем вставить неограниченный склад — `Channel` без лимита или `List`. Тогда backpressure исчезает: сервер читает модель на полной скорости, а память растёт на каждом медленном клиенте.

**Отмена — главное в деньгах.** Модель тарифицирует сгенерированные токены, и генерация, которую никто не читает, — чистые потери. `HttpContext.RequestAborted` срабатывает при обрыве соединения клиентом; передайте его в `GetStreamingResponseAsync` — HTTP-запрос к Claude оборвётся.

Посчитаем: 500 операторов, каждый в среднем бросает 2 ответа в смену, недочитанный остаток — 3 000 токенов. Без отмены это 3 млн выходных токенов в смену, оплаченных впустую.

⚠️ Останавливает ли провайдер генерацию на своей стороне сразу при обрыве соединения и сколько токенов успевает списаться — зависит от провайдера; проверяйте по usage в консоли.

### 6. Буферизация: почему локально стримит, а в облаке нет

Самая частая жалоба: «локально ответ идёт по словам, в Azure приходит одним куском через 10 секунд». Причина почти всегда одна — кто-то посередине **буферизует**: копит ответ, чтобы отдать его крупнее или сжать.

Для обычных ответов буферизация полезна: меньше системных вызовов, лучше сжатие. Для стрима она убивает весь смысл. Узлы, которые могут это делать: middleware сжатия в самом ASP.NET Core, nginx или ingress-nginx, внутренний фронт App Service, Application Gateway, Front Door, CDN.

Как увидеть: в DevTools → Network у запроса смотри **TTFB** (время до первого байта). Если TTFB почти равен полному времени ответа — буферизуют. Если TTFB маленький, а данные приходят постепенно — стрим живой.

Конкретные настройки — в шаге 3 Практики.

### 7. Heartbeat против idle timeout

Модель может «думать» десятки секунд без единого токена — при extended thinking или вызове инструментов. А балансировщики режут соединения, по которым долго ничего не идёт: AWS ALB — 60 с по умолчанию, App Service — около 230 с.

Решение — heartbeat: раз в 15 с отправлять событие `ping` или SSE-комментарий. Клиент его игнорирует, а прокси видит, что соединение живое. 15 с выбрано с запасом под самый строгий таймаут в цепочке.

## Практика

### Шаг 1. Сервер: Claude через `IChatClient` → SSE

```csharp
// Fleet.Assistant/Program.cs  (.NET 10)
// dotnet add package Anthropic                    — официальный C# SDK (проверено 2026-12-18) ⚠️ сверь версию
// dotnet add package Microsoft.Extensions.AI
using System.Net.ServerSentEvents;
using System.Runtime.CompilerServices;
using Anthropic;
using Microsoft.Extensions.AI;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddChatClient(_ =>
        new AnthropicClient()                       // ANTHROPIC_API_KEY из окружения
            .AsIChatClient("claude-sonnet-5-6"))    // ⚠️ актуальный ID модели сверь по документации
    .UseOpenTelemetry()                             // gen_ai.* spans: TTFT, токены
    .UseLogging();

builder.Services.AddSingleton<ITelemetryContext, TelemetryContext>();
builder.Services.AddAuthentication().AddJwtBearer();   // как в уроке 16
builder.Services.AddAuthorization(o =>
    o.AddPolicy("operator", p => p.RequireRole("operator")));

var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();

app.MapPost("/api/assistant/stream", (AskRequest req, IChatClient chat,
        ITelemetryContext ctx, HttpContext http) =>
    TypedResults.ServerSentEvents(StreamAnswer(req, chat, ctx, http.RequestAborted)))
   .RequireAuthorization("operator");

app.Run();

static async IAsyncEnumerable<SseItem<AssistantEvent>> StreamAnswer(
    AskRequest req, IChatClient chat, ITelemetryContext ctx,
    [EnumeratorCancellation] CancellationToken ct)
{
    var facts = await ctx.SummarizeAsync(req.RobotId, TimeSpan.FromMinutes(10), ct);
    List<ChatMessage> messages =
    [
        new(ChatRole.System, "Ты инженер парка роботов. Отвечай кратко, опирайся только на телеметрию."),
        new(ChatRole.User, $"Телеметрия:\n{facts}\n\nВопрос: {req.Question}")
    ];

    var seq = 0;
    UsageDetails? usage = null;
    var options = new ChatOptions { MaxOutputTokens = 800 };

    await foreach (var update in chat.GetStreamingResponseAsync(messages, options, ct))
    {
        if (!string.IsNullOrEmpty(update.Text))
            yield return new SseItem<AssistantEvent>(new AssistantEvent.Token(update.Text), "token")
                { EventId = (++seq).ToString() };

        usage ??= update.Contents.OfType<UsageContent>().FirstOrDefault()?.Details;
    }

    yield return new SseItem<AssistantEvent>(
        new AssistantEvent.Done(usage?.InputTokenCount, usage?.OutputTokenCount), "done");
}

public sealed record AskRequest(string RobotId, string Question);

public interface ITelemetryContext
{
    Task<string> SummarizeAsync(string robotId, TimeSpan window, CancellationToken ct);
}

[System.Text.Json.Serialization.JsonDerivedType(typeof(Token))]
[System.Text.Json.Serialization.JsonDerivedType(typeof(Done))]
[System.Text.Json.Serialization.JsonDerivedType(typeof(Error))]
[System.Text.Json.Serialization.JsonDerivedType(typeof(Ping))]
public abstract record AssistantEvent
{
    public sealed record Token(string Text) : AssistantEvent;
    public sealed record Done(long? InputTokens, long? OutputTokens) : AssistantEvent;
    public sealed record Error(string Code, string Message) : AssistantEvent;
    public sealed record Ping : AssistantEvent;
}
```

**Что заметить:**

- **`[EnumeratorCancellation]`** — без этого атрибута `http.RequestAborted` не попадёт внутрь итератора, и закрытая вкладка не остановит генерацию. Это самая важная строка в файле.
- **Токен отмены передаётся дальше** — в `SummarizeAsync` и в `GetStreamingResponseAsync`. Тот же принцип, что протягивание дедлайна в уроке 7: отмена должна дойти до конца цепочки.
- **`MaxOutputTokens = 800`** — потолок стоимости одного ответа. Без него вопрос «расскажи всё» может стоить в десятки раз дороже обычного.
- **Контекст собирается на сервере.** Браузер присылает только `RobotId` и вопрос; телеметрия за 10 минут подтягивается из `ITelemetryContext` (поверх данных Fleet.Api). Оператор не может «подсунуть» модели чужие данные.
- **Событие `done`** несёт usage — клиент выключает индикатор, а сервер может записать стоимость ответа.
- **Типы `Error` и `Ping`** добавлены для шагов 2 и 4; исходная версия использовала `Token("")` для ping — работает, но клиенту приходится отличать «пустой токен» от heartbeat.

> [!note] Что проверить по факту
> `SseItem<T>.EventId` settable через initializer и сериализация полиморфного `T` — по документации .NET 10; `UsageContent` в последнем update — так ведёт себя большинство `IChatClient`-адаптеров, но ⚠️ сверь с адаптером Anthropic SDK. Код не компилировался.

### Шаг 2. Ошибка посреди стрима

Статус 200 уже ушёл вместе с первым токеном — вернуть 500 нельзя. Ошибку (rate limit, перегрузка, фильтр контента) надо отдать **событием** `error`.

Проблема C#: внутри итератора нельзя писать `yield return` в блоке `try` с `catch`. Поэтому ошибки перехватываются в обёртке, которая сама двигает исходный итератор:

```csharp
static async IAsyncEnumerable<SseItem<AssistantEvent>> WithErrors(
    IAsyncEnumerable<SseItem<AssistantEvent>> source, ILogger log,
    [EnumeratorCancellation] CancellationToken ct)
{
    await using var e = source.GetAsyncEnumerator(ct);
    while (true)
    {
        SseItem<AssistantEvent>? error = null;
        bool hasNext;
        try
        {
            hasNext = await e.MoveNextAsync();
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            yield break;                                    // клиент ушёл — писать некому
        }
        catch (Exception ex)
        {
            log.LogWarning(ex, "Assistant stream failed");
            hasNext = false;
            error = new(new AssistantEvent.Error("upstream_error",
                "Ответ оборван. Попробуйте ещё раз."), "error");   // без текста исключения наружу
        }

        if (error is { } err) { yield return err; yield break; }
        if (!hasNext) yield break;
        yield return e.Current;
    }
}
```

**Что заметить:**

- **`yield return` вынесен за пределы `try/catch`** — так компилятор разрешает.
- **Отмена клиента — не ошибка.** Если `ct` сработал, писать событие некому; просто выходим.
- **Текст исключения не уходит клиенту** — та же логика, что запрет `EnableDetailedErrors` в проде (урок 3).
- **Повтор посреди генерации** делается только целиком и только если клиент ещё ничего не показал. Иначе оператор увидит склейку двух разных ответов.

### Шаг 3. Heartbeat против idle timeout

Смешиваем два потока: ответ модели и «тик» раз в 15 с.

```csharp
static async IAsyncEnumerable<SseItem<AssistantEvent>> WithHeartbeat(
    IAsyncEnumerable<SseItem<AssistantEvent>> source, TimeSpan every,
    [EnumeratorCancellation] CancellationToken ct)
{
    await using var e = source.GetAsyncEnumerator(ct);
    var next = e.MoveNextAsync().AsTask();
    while (true)
    {
        using var tickCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var tick = Task.Delay(every, tickCts.Token);
        var winner = await Task.WhenAny(next, tick);
        if (winner != next)
        {
            ct.ThrowIfCancellationRequested();
            yield return new(new AssistantEvent.Ping(), "ping");
            continue;
        }
        tickCts.Cancel();                       // не оставляем висеть таймер
        if (!await next) yield break;
        yield return e.Current;
        next = e.MoveNextAsync().AsTask();
    }
}

// Сборка конвейера в эндпоинте:
// TypedResults.ServerSentEvents(
//     WithHeartbeat(WithErrors(StreamAnswer(req, chat, ctx, ct), log, ct), TimeSpan.FromSeconds(15), ct))
```

**Что заметить:**

- **`MoveNextAsync` не отменяется при тике** — мы лишь отдаём ping и продолжаем ждать тот же `next`. Нельзя вызывать `MoveNextAsync` повторно, пока предыдущий не завершился.
- **Таймер отменяется** после того, как пришёл реальный элемент — иначе на каждом токене создавался бы и висел 15-секундный `Task.Delay`. В исходной версии этого не было.
- **Порядок обёрток:** `WithErrors` внутри, `WithHeartbeat` снаружи — ping идёт и пока модель «думает», и ошибка превращается в событие до того, как попасть в heartbeat.

### Шаг 4. Прокси и хостинг

nginx (или ingress-nginx) по умолчанию буферизует ответы. Для маршрута ассистента это надо выключить:

```nginx
location /api/assistant/ {
    proxy_pass         http://fleet-assistant;
    proxy_http_version 1.1;
    proxy_set_header   Connection "";
    proxy_buffering    off;          # или заголовок ответа X-Accel-Buffering: no
    proxy_cache        off;
    proxy_read_timeout 300s;         # дольше самой длинной генерации
    gzip               off;          # gzip буферизует мелкие chunk'и
}
```

**Что заметить:**

- **`proxy_buffering off`** — главная строка. Альтернатива — сервис сам отдаёт заголовок `X-Accel-Buffering: no`, и тогда настройка nginx не нужна (удобно, когда nginx чужой).
- **`proxy_read_timeout 300s`** — nginx ждёт следующий кусок не дольше этого времени. Должно быть больше, чем пауза между событиями (с heartbeat — 15 с) и чем самая длинная генерация.
- **`gzip off`** — сжатие копит данные, чтобы было что сжимать.

Остальные слои и что с ними делать:

| Слой | Что ломает стрим | Лечение |
|---|---|---|
| ASP.NET Core `ResponseCompression` | Сжатие копит буфер | `text/event-stream` не входит в MIME-типы по умолчанию — не добавлять |
| nginx / ingress-nginx | `proxy_buffering on` по умолчанию | `proxy_buffering off` / `X-Accel-Buffering: no` |
| Azure App Service (Linux) | Внутренний фронт иногда буферизует | `IHttpResponseBodyFeature.DisableBuffering()` (делает `ServerSentEvents`), проверить на реальном слоте |
| Azure Application Gateway | Response buffering | Отключить буферизацию ответа на ресурсе |
| Azure Front Door | ⚠️ SSE официально не гарантировался (ответы в Q&A Microsoft), есть таймаут ответа origin | Проверить на своём профиле; для стрима — отдельный маршрут в обход AFD или App Gateway |
| AWS ALB / CloudFront | Idle timeout | Heartbeat, поднять idle timeout |

### Шаг 5. Клиент Nuxt: `fetch` + `ReadableStream`

`EventSource` умеет только GET без заголовков, а ассистенту нужен POST с телом. Поэтому читаем поток вручную через `fetch`. С BFF (cookie) и GET-эндпоинтом можно было бы и `EventSource`.

```ts
// composables/useAssistantStream.ts
export function useAssistantStream() {
  const answer = ref('');
  const busy = ref(false);
  const error = ref<string | null>(null);
  let ctrl: AbortController | null = null;

  async function ask(robotId: string, question: string) {
    ctrl?.abort();
    ctrl = new AbortController();
    answer.value = ''; error.value = null; busy.value = true;
    try {
      const res = await fetch('/api/assistant/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify({ robotId, question }),
        signal: ctrl.signal,
        credentials: 'include',            // BFF-cookie
      });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);   // 401/429 приходят до стрима
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value.replace(/\r\n/g, '\n');
        let i: number;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const event = /^event: ?(.*)$/m.exec(block)?.[1] ?? 'message';
          const data = block.split('\n').filter(l => l.startsWith('data:'))
            .map(l => l.slice(5).replace(/^ /, '')).join('\n');
          if (event === 'token') answer.value += JSON.parse(data).text;
          if (event === 'error') error.value = JSON.parse(data).message;
          if (event === 'done') busy.value = false;
          // 'ping' и комментарии ':' игнорируем
        }
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') error.value = 'Ответ оборван';
    } finally { busy.value = false; }
  }

  const stop = () => ctrl?.abort();       // «Стоп» → обрыв → RequestAborted → отмена запроса к Claude
  onScopeDispose(stop);
  return { answer, busy, error, ask, stop };
}
```

**Что заметить:**

- **`AbortController`** — кнопка «Стоп» и уход со страницы (`onScopeDispose`) рвут соединение, на сервере срабатывает `RequestAborted`, и запрос к Claude отменяется. Вся цепочка отмены из раздела 5 начинается здесь.
- **Проверка `res.ok`** — ошибки авторизации (401) и лимита (429) приходят обычным HTTP-статусом **до** начала стрима. В исходной версии их не обрабатывали — клиент пытался парсить JSON ошибки как SSE.
- **Разбор по `\n\n`** — сеть режет поток где угодно, поэтому неполный блок остаётся в `buf` до следующего куска. Нормализация `\r\n` и необязательный пробел после `:` — по спецификации SSE.
- **Повторный `ask`** отменяет предыдущий запрос — оператор не может случайно запустить две генерации из одного компонента.

В Nuxt не стримьте через SSR (`useFetch` на сервере) — стрим живёт только на клиенте; Nitro-proxy (`/api/**` → бэкенд) тоже должен не буферизовать (⚠️ проверь `routeRules`/proxy для своей версии Nitro).

### Шаг 6. Ограничение одновременных генераций

Один оператор может открыть 20 вкладок и в каждой спросить ассистента. Ограничим одновременные генерации на пользователя — это защита и от перегрузки, и от бюджета.

```csharp
// ⚠️ API Microsoft.AspNetCore.RateLimiting — сверь с .NET 10
builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    o.AddPolicy("assistant-per-user", http =>
        RateLimitPartition.GetConcurrencyLimiter(
            http.User.Identity?.Name ?? "anonymous",
            _ => new ConcurrencyLimiterOptions { PermitLimit = 2, QueueLimit = 0 }));
});
// app.UseRateLimiter();  — после UseAuthentication, чтобы User был заполнен
// .RequireRateLimiting("assistant-per-user") на эндпоинте
```

**Что заметить:**

- **Concurrency, а не RPS.** Стрим живёт 5–20 секунд; важно не сколько запросов в секунду, а сколько генераций идёт одновременно.
- **Разрешение держится, пока стрим открыт**, и освобождается при завершении или отмене — поэтому отмена из шага 1 важна и здесь.
- **429 приходит до стрима** — клиент из шага 5 покажет ошибку благодаря проверке `res.ok`.

## Грабли

> [!warning] «Локально стримит, в Azure приходит одним куском»
> **Симптом:** ответ появляется целиком через 10 секунд. **Почему:** почти всегда буферизация на прокси/gateway или включённый gzip. **Что делать:** смотри заголовки ответа и время прихода первого байта в DevTools (TTFB ≈ полное время ответа — значит буферизуют), затем проходи таблицу слоёв из шага 4.

> [!warning] Не передан `CancellationToken`
> **Симптом:** usage в консоли провайдера заметно больше, чем ответов, дочитанных до конца. **Почему:** пользователь закрыл вкладку, а генерация на 4 000 токенов продолжается до конца. При 50 операторах это заметная строка в счёте, при 500 — серьёзная. **Что вместо:** `[EnumeratorCancellation]` + `RequestAborted` в `GetStreamingResponseAsync`.

> [!warning] Ошибка посреди стрима
> **Симптом:** ответ обрывается на полуслове, клиент молча ждёт. **Почему:** статус 200 уже отправлен — вернуть 500 нельзя. **Что вместо:** ошибки (rate limit, overloaded, content filter) отдавай событием `error` с кодом (шаг 2), а клиент должен уметь показать «ответ оборван». Retry посреди генерации — только целиком и только если ещё ничего не показано.

> [!warning] `EventSource` переподключается сам
> **Симптом:** после короткого обрыва Wi-Fi ответ начинается заново и с другим текстом, а usage удвоился. **Почему:** на обрыв `EventSource` заново сделает GET — и для LLM это **новая генерация** и новые деньги. **Что вместо:** для чата отключай авто-reconnect (`fetch`, либо `retry:` + закрытие на `done`) или делай генерацию идемпотентной по `responseId`.

> [!warning] Токен в query string
> **Симптом:** JWT операторов видны в логах nginx. **Почему:** ради `EventSource` (который не умеет заголовки) токен передают в URL — та же проблема, что у SignalR (урок 16). **Что вместо:** BFF-cookie или `fetch` с заголовком `Authorization`.

> [!warning] Неограниченный буфер между моделью и клиентом
> **Симптом:** память сервиса растёт, когда у части операторов медленная сеть. **Почему:** `Channel` без лимита или `List` между чтением модели и записью в ответ ломает backpressure (раздел 5). **Что вместо:** перекладывать `IAsyncEnumerable` напрямую; если очередь нужна — `Channel.CreateBounded`.

> [!tip] .NET-аналогия
> `TypedResults.ServerSentEvents` ≈ server streaming из урока 4, только для браузера и поверх HTTP/1.1+; `IAsyncEnumerable` — тот же контракт, что у `IServerStreamWriter`, но pull, а не push.

## 💡 Архитектор-угол

- **Стрим — это UX, не производительность.** Полное время ответа то же; меняется TTFT. Меряйте TTFT и tokens/sec отдельно (OpenTelemetry GenAI — см. [[Evals и LLMOps — курс/07 — Tracing и OpenTelemetry GenAI|Tracing и OpenTelemetry GenAI]]).
- **Resume генерации.** `Last-Event-ID` даёт только номер события; чтобы продолжить с места обрыва, генерацию надо отвязать от HTTP-запроса: фоновый воркер пишет поток в Redis Streams / таблицу по `responseId`, а SSE-эндпоинт читает из хранилища с позиции `Last-Event-ID`. Это же решает «ответ агента должен пережить перезагрузку страницы» и мультидевайс. Дороже в эксплуатации — вводите, когда ответы долгие (агенты, минуты), а не для чата на 10 секунд. Заметь: при такой схеме отмена по закрытию вкладки уже не работает сама — нужна явная команда «стоп».
- **Guardrails и стриминг конфликтуют.** Модерация вывода по готовому тексту ломает стрим; варианты — проверка по предложениям с задержкой, или модерация только входа + post-hoc аудит. Решение фиксировать в ADR.
- **Rate limit на соединения.** Один оператор может открыть 20 стримов: ограничивайте одновременные генерации на пользователя (`RateLimiter` concurrency, шаг 6) — это и защита бюджета (см. [[Evals и LLMOps — курс/11 — Cost и latency engineering|Cost и latency engineering]]).
- **Safety в Fleet.** Ассистент только советует; команды роботу он не отдаёт. Если когда-нибудь появится «ассистент, который может остановить робота», это отдельное решение с подтверждением человека и своим ADR — и идёт оно через teleop-путь с его deadman, а не через SSE.
- **MCP Streamable HTTP** использует тот же SSE для ответов сервера — понимание этого урока напрямую переносится на [[Этап 3 — MCP-трек (.NET Lead)]].

## Самопроверка

> [!question]- Почему для AI-чата обычно выбирают SSE, а не SignalR?
> Взаимодействие «запрос → поток ответа» не требует постоянного двустороннего соединения, групп и backplane. SSE — обычный HTTP: stateless-масштабирование, любой LB, auth заголовком/cookie. SignalR нужен, если ответ видят несколько клиентов или сервер пушит сам.

> [!question]- Как работает backpressure в цепочке Claude → ASP.NET Core → браузер?
> Через pull-модель `IAsyncEnumerable`: медленный клиент → `WriteAsync` ждёт (буферы Kestrel/TCP полны) → следующий `MoveNextAsync` не вызывается → чтение из стрима Claude приостанавливается. Ломается неограниченным буфером посередине.

> [!question]- Ответ приходит одним куском только в проде. Что проверить?
> Буферизацию: nginx `proxy_buffering`, gzip/ResponseCompression, Application Gateway buffering, Front Door, Nitro proxy. Симптом — TTFB почти равен полному времени.

> [!question]- Что произойдёт, если не прокинуть `CancellationToken` в `GetStreamingResponseAsync`?
> После закрытия вкладки сервер продолжит читать поток от модели до конца — генерация и биллинг продолжатся, плюс занятое соединение, память и слот в лимите одновременных генераций.

> [!question]- Почему `EventSource` с автоматическим reconnect опасен для LLM-эндпоинта?
> Reconnect = повторный запрос = новая генерация (деньги, другой ответ). Нужен либо ручной `fetch` без авто-reconnect, либо идемпотентная генерация с хранением потока и resume по `Last-Event-ID`.

> [!question]- Почему ошибку посреди стрима нельзя вернуть статусом 500 и как её передать?
> Статус и заголовки ушли вместе с первым байтом ответа. Ошибка передаётся событием `error` с кодом и безопасным текстом, клиент показывает «ответ оборван».

> [!question]- Зачем heartbeat, если модель всё равно рано или поздно ответит?
> Пока модель думает (extended thinking, tool calls), по соединению ничего не идёт, и балансировщик закроет его по idle timeout (ALB — 60 с). Ping раз в 15 с держит соединение живым.

> [!question]- Почему для ограничения ассистента нужен concurrency limiter, а не лимит запросов в секунду?
> Каждая генерация держит соединение и стоит денег 5–20 секунд. Опасно не число запросов в секунду, а число одновременно идущих генераций на одного пользователя.

## Задание

> [!info] Перед началом
> Задания делаются в лабе Fleet. Для вызова Claude нужен свой API-ключ в переменной окружения `ANTHROPIC_API_KEY` — не коммить его. Заметки — в `lab/19-*.md`.

- [ ] **1.** Добавить в Fleet проект `Fleet.Assistant` с эндпоинтом `POST /api/assistant/stream` (Claude через `IChatClient`, `TypedResults.ServerSentEvents`), защитить JWT из урока 16.

> [!info] Как делать задание 1
> **Зачем.** Получить работающий стрим токенов от модели до браузера — базу для остальных заданий.
>
> **Как это выглядит на реальных проектах.** Отдельный сервис или модуль AI-ассистента рядом с основным API; доступ к модели — через `IChatClient`, чтобы провайдера можно было сменить конфигурацией.
>
> **Как делать.**
> 1. Создай проект по шагу 1 Практики. `ITelemetryContext.SummarizeAsync` для начала может отдавать заглушку — несколько строк телеметрии r7 (батарея, ток моторов, скорость, уклон).
> 2. Подключи `AddJwtBearer` с той же конфигурацией Keycloak, что в уроке 16; политика `operator`.
> 3. Проверь curl'ом: `curl -N -H "Authorization: Bearer ..." -H "Content-Type: application/json" -d '{"robotId":"r7","question":"почему тормозит?"}' https://localhost:.../api/assistant/stream` — `-N` выключает буферизацию самого curl.
>
> **Готово, когда:** curl показывает события `token` по мере генерации и завершающее `done` с usage; без токена — 401 до начала стрима; TTFT записан в `lab/19-assistant.md`.
>
> **Время:** 1–1,5 ч.

- [ ] **2.** Heartbeat каждые 15 с; событие `error` для ошибок посреди стрима; событие `done` с usage.

> [!info] Как делать задание 2
> **Зачем.** Стрим, который работает только на хорошем пути, сломается в первый же день в проде: таймауты балансировщика и ошибки провайдера случаются регулярно.
>
> **Как это выглядит на реальных проектах.** Общий набор обёрток для всех SSE-эндпоинтов в библиотеке команды.
>
> **Как делать.**
> 1. Добавь `WithErrors` и `WithHeartbeat` из шагов 2–3, собери конвейер.
> 2. Проверь heartbeat: временно добавь в `StreamAnswer` задержку 40 с перед первым токеном — в curl должны появиться события `ping`.
> 3. Проверь ошибку: укажи неверный ID модели или брось исключение после 5-го токена — клиент должен получить `error` без текста исключения.
>
> **Готово, когда:** в выводе curl видны `ping` при задержке, `error` при сбое и `done` при успехе; в логах сервиса есть исключение, а в событии — только безопасный текст.
>
> **Время:** 45 мин.

- [ ] **3.** Проверить отмену: закрыть вкладку посреди ответа и убедиться по логам/трейсам, что запрос к Claude оборван.

> [!info] Как делать задание 3
> **Зачем.** Отмена — это деньги. Её нужно не предполагать, а доказать сигналами.
>
> **Как это выглядит на реальных проектах.** Трейс OpenTelemetry, где спан вызова модели завершается со статусом отмены, и дашборд «отменённые генерации / все генерации».
>
> **Как делать.**
> 1. Задай вопрос, требующий длинного ответа (`MaxOutputTokens` временно подними до 2 000).
> 2. Через 2 секунды закрой вкладку (или нажми «Стоп», или прерви curl Ctrl+C).
> 3. В трейсе найди спан `gen_ai` — он должен закончиться отменой через ~2 с, а не через полное время генерации.
> 4. Убери `[EnumeratorCancellation]`, повтори и сравни.
>
> **Готово, когда:** два скриншота трейса (с атрибутом и без) в `lab/19-cancel.md`; видно, что без атрибута генерация шла до конца; ⚠️ если есть доступ к usage в консоли провайдера — сравни списанные токены в обоих случаях.
>
> **Время:** 30–45 мин.

- [ ] **4.** Поставить перед сервисом nginx с `proxy_buffering on`, воспроизвести «ответ одним куском», починить.

> [!info] Как делать задание 4
> **Зачем.** Самая частая поломка стриминга в проде. Увидеть её один раз своими глазами — и потом узнавать за минуту.
>
> **Как это выглядит на реальных проектах.** Конфигурация ingress в Helm-чарте с аннотацией выключения буферизации для AI-маршрутов; пункт в чек-листе выкладки.
>
> **Как делать.**
> 1. Подними nginx в docker-compose перед `Fleet.Assistant` с настройками по умолчанию.
> 2. Задай вопрос через браузер, в DevTools → Network запиши TTFB и полное время.
> 3. Примени конфигурацию из шага 4 (или отдай из сервиса `X-Accel-Buffering: no`), повтори замер.
> 4. Отдельно включи gzip и проверь, что он тоже ломает стрим.
>
> **Готово, когда:** в `lab/19-proxy.md` таблица «конфигурация → TTFB → полное время» для трёх вариантов (буферизация, без буферизации, gzip); вывод, какой симптом что означает.
>
> **Время:** 45 мин.

- [ ] **5.** Nuxt-компонент «Спросить ассистента» на странице робота (кнопка «Стоп» → abort). Связь с [[Edge AI Capstone — Robot Fleet Platform — курс/09 — Nuxt Robotics Control Center и SignalR|уроком 9 курса Edge AI Capstone]].

> [!info] Как делать задание 5
> **Зачем.** Завершить путь токена до человека и проверить клиентские случаи: 401/429 до стрима, ошибка посреди, «Стоп», уход со страницы.
>
> **Как это выглядит на реальных проектах.** Composable вроде `useAssistantStream` в общем UI-пакете; компонент чата использует его на разных страницах.
>
> **Как делать.**
> 1. Возьми composable из шага 5, сделай компонент: поле вопроса, кнопки «Спросить» и «Стоп», область ответа, сообщение об ошибке.
> 2. Встрой в страницу робота рядом с live-телеметрией из SignalR — два разных канала на одной странице.
> 3. Проверь: «Стоп» посреди ответа; переход на другую страницу посреди ответа; третья одновременная вкладка (должна получить 429 при лимите из шага 6).
>
> **Готово, когда:** все три сценария работают и каждый подтверждён логом сервера (отмена или 429); при ошибке оператор видит понятное сообщение, а не пустоту.
>
> **Время:** 1,5–2 ч.

- [ ] **6.** Дописать в ADR-007 (урок 17) строку: «Ответы AI-ассистента — SSE; уведомления “агент закончил задачу” — SignalR», с обоснованием.

> [!info] Как делать задание 6
> **Зачем.** Каждое новое взаимодействие попадает в карту и в ADR — иначе через полгода никто не вспомнит, почему у ассистента свой протокол.
>
> **Как это выглядит на реальных проектах.** ADR дополняется пунктом в «Решении» и альтернативой в «Рассмотренных альтернативах»; если меняется суть, пишут новый ADR со ссылкой на старый.
>
> **Как делать.**
> 1. В «Решение» ADR-007 добавь пункт 6: «Ответы AI-ассистента оператору: **SSE** (`TypedResults.ServerSentEvents`), отмена по обрыву соединения, лимит 2 одновременные генерации на пользователя. Уведомления «агент закончил фоновую задачу»: **SignalR** через существующий `FleetHub`».
> 2. В альтернативы: SignalR для ответов (не нужны группы и backplane, лишнее состояние), gRPC-Web (хуже DX в браузере, нет выигрыша).
> 3. В последствия: требование «стрим не буферизуется» для всех прокси на пути; метрики TTFT и стоимость ответа.
> 4. Добавь строку в карту взаимодействий из урока 17.
>
> **Готово, когда:** ADR-007 содержит пункт про ассистента с обоснованием, альтернативами и последствиями; карта взаимодействий обновлена.
>
> **Время:** 20–30 мин.
