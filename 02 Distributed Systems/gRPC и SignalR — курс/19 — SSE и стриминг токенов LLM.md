[[18 — Практикум и итоговый тест|← Урок 18]] · [[00 — Оглавление|Оглавление]]

# Урок 19 — SSE и стриминг токенов LLM

> [!summary] Коротко
> **Server-Sent Events (SSE)** — односторонний push по обычному HTTP: ответ `text/event-stream`, который сервер не закрывает и пишет в него события `event:/data:/id:`. Это де-факто стандарт стриминга ответов LLM (так стримят Anthropic, OpenAI, MCP Streamable HTTP). В .NET 10 есть встроенный `TypedResults.ServerSentEvents`, который принимает `IAsyncEnumerable<SseItem<T>>` — и прямо в него можно отдавать `IChatClient.GetStreamingResponseAsync` из **Microsoft.Extensions.AI**. Главные архитектурные вопросы — не код, а **отмена** (закрыл вкладку → остановить генерацию и биллинг), **буферизация прокси** (nginx, App Service, Front Door «съедают» стрим) и **выбор между SSE, SignalR и gRPC server streaming**.

> [!info] Урок-дополнение
> Добавлен после практикума (урок 18): курс изначально заканчивался на REST/gRPC/SignalR, а для архитектора AI-систем стриминг токенов — самый частый real-time сценарий. Опирается на уроки 4 (server streaming), 7 (cancellation), 14–16 (SignalR transports и auth), 17 (матрица выбора).

## Цель

Добавить в лабу **Fleet** сервис `Fleet.Assistant` — AI-ассистент оператора: оператор задаёт вопрос о роботе («почему r7 тормозит на подъёме?»), сервис собирает контекст из телеметрии и стримит ответ Claude в браузер токен за токеном. Уметь объяснить, почему здесь SSE, а не SignalR, и как не потерять деньги на «брошенных» генерациях.

## Термины

- **SSE / `text/event-stream`** — формат: блоки строк `event:`, `data:`, `id:`, `retry:`, разделённые пустой строкой; строки, начинающиеся с `:`, — комментарии (heartbeat).
- **`EventSource`** — браузерный API для SSE: только **GET**, без кастомных заголовков, автоматический reconnect с заголовком `Last-Event-ID`.
- **`SseItem<T>`** (`System.Net.ServerSentEvents`) — событие с данными, типом, `EventId` и `ReconnectionInterval`.
- **`TypedResults.ServerSentEvents`** (.NET 10) — result, который выставляет `Content-Type: text/event-stream`, отключает буферизацию и сериализует `T` в JSON (строки — как есть). Проверено 2026-12-18 по learn.microsoft.com.
- **`ChatResponseUpdate`** — порция потокового ответа `IChatClient` (текст, tool calls, usage, `FinishReason`).
- **TTFT** (time to first token) — время до первого токена; главная UX-метрика чата, ради неё и стримят.
- **Backpressure** — замедление производителя, когда потребитель не успевает.

## Теория

### Что летит по проводу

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

Это обычный HTTP-ответ, поэтому SSE проходит через корпоративные прокси, работает с HTTP/2 (мультиплексирование снимает лимит 6 соединений на домен у HTTP/1.1), логируется, авторизуется так же, как REST.

### Путь токена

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

Цепочка двухсегментная: Claude → ваш сервер — тоже SSE. Microsoft.Extensions.AI прячет его за `IAsyncEnumerable<ChatResponseUpdate>`, и вы просто «перекладываете» поток из одного `IAsyncEnumerable` в другой.

### SSE vs SignalR vs gRPC server streaming для AI-чата

| Критерий | SSE (`ServerSentEvents`) | SignalR | gRPC server streaming |
|---|---|---|---|
| Направление | Сервер → клиент; вопрос — отдельный POST | Двусторонне | Сервер → клиент (есть bidi) |
| Браузер | ✅ нативно (`EventSource` / `fetch`) | ✅ через клиентскую библиотеку | ⚠️ только gRPC-Web, хуже DX |
| Состояние на сервере | Нет: один запрос = один ответ | Соединение, группы, sticky/backplane | Нет (HTTP/2 stream) |
| Масштабирование | Как обычный HTTP, любой LB | Sticky sessions + Redis/Azure SignalR | L7/client-side LB |
| Auth | Заголовок (fetch) или cookie | `access_token` в query для WS | Metadata |
| Reconnect / resume | `Last-Event-ID` (но resume генерации — ваша задача) | Stateful reconnect | Нет, переотправить запрос |
| Когда выбирать | **Ответ на один запрос** (чат, генерация, summarization) | Многопользовательские push (кто-то ещё видит ответ, совместная работа, уведомления «агент закончил») | Сервис → сервис, внутренний AI-gateway |

Правило: **«один вопрос — один стрим ответа» → SSE**. SignalR оправдан, когда ответ агента должны видеть несколько людей сразу или когда агент сам инициирует сообщения (фоновые задачи, human-in-the-loop). gRPC — между внутренними сервисами (например, `Fleet.Assistant` → внутренний AI-gateway).

### Backpressure и отмена

SSE поверх TCP: если клиент медленный, `WriteAsync` в ответ начинает ждать (заполнились буферы Kestrel и TCP-окно), `await foreach` не берёт следующий элемент, и **ваш** pull из Claude-стрима тоже останавливается. Это естественная pull-модель `IAsyncEnumerable` — без явных очередей. Ломается она, если вы вставили между ними неограниченный `Channel` или `List` — тогда backpressure исчезает и память растёт.

Отмена — главное в деньгах: модель тарифицирует сгенерированные токены, и генерация, которую никто не читает, — чистые потери. `HttpContext.RequestAborted` срабатывает при обрыве соединения клиентом; передайте его в `GetStreamingResponseAsync` — HTTP-запрос к Claude оборвётся. ⚠️ Останавливает ли провайдер генерацию на своей стороне сразу при обрыве соединения и сколько токенов успевает списаться — зависит от провайдера; проверяйте по usage в консоли.

## Практика

### 1. Сервер: Claude через `IChatClient` → SSE

```csharp
// Fleet.Assistant/Program.cs  (.NET 10)
// dotnet add package Anthropic                    — официальный C# SDK (проверено 2026-12-18)
// dotnet add package Microsoft.Extensions.AI
using System.Net.ServerSentEvents;
using System.Runtime.CompilerServices;
using Anthropic;
using Microsoft.Extensions.AI;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddChatClient(_ =>
        new AnthropicClient()                       // ANTHROPIC_API_KEY из окружения
            .AsIChatClient("claude-sonnet-5-5"))
    .UseOpenTelemetry()                             // gen_ai.* spans: TTFT, токены
    .UseLogging();

builder.Services.AddSingleton<ITelemetryContext, TelemetryContext>();
builder.Services.AddAuthentication().AddJwtBearer();   // как в уроке 16
builder.Services.AddAuthorization();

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

[System.Text.Json.Serialization.JsonDerivedType(typeof(Token))]
[System.Text.Json.Serialization.JsonDerivedType(typeof(Done))]
public abstract record AssistantEvent
{
    public sealed record Token(string Text) : AssistantEvent;
    public sealed record Done(long? InputTokens, long? OutputTokens) : AssistantEvent;
}
```

> [!note] Что проверить по факту
> `SseItem<T>.EventId` settable через initializer и сериализация полиморфного `T` — по документации .NET 10; `UsageContent` в последнем update — так ведёт себя большинство `IChatClient`-адаптеров, но ⚠️ сверь с адаптером Anthropic SDK. Код не компилировался.

### 2. Heartbeat против idle timeout

Модель может «думать» (extended thinking, tool calls) десятки секунд без единого токена, а балансировщики режут простаивающие соединения (AWS ALB — 60 с по умолчанию, App Service — ~230 с). Отдавайте событие `ping` (или SSE-комментарий) раз в 15 с. Проще всего — смешать два потока:

```csharp
static async IAsyncEnumerable<SseItem<AssistantEvent>> WithHeartbeat(
    IAsyncEnumerable<SseItem<AssistantEvent>> source, TimeSpan every,
    [EnumeratorCancellation] CancellationToken ct)
{
    await using var e = source.GetAsyncEnumerator(ct);
    var next = e.MoveNextAsync().AsTask();
    while (true)
    {
        var winner = await Task.WhenAny(next, Task.Delay(every, ct));
        if (winner != next) { yield return new(new AssistantEvent.Token(""), "ping"); continue; }
        if (!await next) yield break;
        yield return e.Current;
        next = e.MoveNextAsync().AsTask();
    }
}
```

### 3. Прокси и хостинг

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

| Слой | Что ломает стрим | Лечение |
|---|---|---|
| ASP.NET Core `ResponseCompression` | Сжатие копит буфер | `text/event-stream` не входит в MIME-типы по умолчанию — не добавлять |
| nginx / ingress-nginx | `proxy_buffering on` по умолчанию | `proxy_buffering off` / `X-Accel-Buffering: no` |
| Azure App Service (Linux) | Внутренний фронт иногда буферизует | `IHttpResponseBodyFeature.DisableBuffering()` (делает `ServerSentEvents`), проверить на реальном слоте |
| Azure Application Gateway | Response buffering | Отключить буферизацию ответа на ресурсе |
| Azure Front Door | ⚠️ SSE официально не гарантировался (ответы в Q&A Microsoft), есть таймаут ответа origin | Проверить на своём профиле; для стрима — отдельный маршрут в обход AFD или App Gateway |
| AWS ALB / CloudFront | Idle timeout | Heartbeat, поднять idle timeout |

### 4. Клиент Nuxt: `fetch` + `ReadableStream`

`EventSource` умеет только GET без заголовков — для POST с телом и `Authorization` нужен `fetch`. С BFF (cookie) и GET-эндпоинтом можно и `EventSource`.

```ts
// composables/useAssistantStream.ts
export function useAssistantStream() {
  const answer = ref('');
  const busy = ref(false);
  let ctrl: AbortController | null = null;

  async function ask(robotId: string, question: string) {
    ctrl?.abort();
    ctrl = new AbortController();
    answer.value = ''; busy.value = true;
    const res = await fetch('/api/assistant/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ robotId, question }),
      signal: ctrl.signal,
      credentials: 'include',            // BFF-cookie
    });
    const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
    let buf = '';
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let i: number;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const event = /^event: (.*)$/m.exec(block)?.[1] ?? 'message';
          const data = block.split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n');
          if (event === 'token') answer.value += JSON.parse(data).text;
          if (event === 'done') busy.value = false;
        }
      }
    } finally { busy.value = false; }
  }

  const stop = () => ctrl?.abort();       // «Стоп» → обрыв → RequestAborted → отмена запроса к Claude
  onScopeDispose(stop);
  return { answer, busy, ask, stop };
}
```

В Nuxt не стримьте через SSR (`useFetch` на сервере) — стрим живёт только на клиенте; Nitro-proxy (`/api/**` → бэкенд) тоже должен не буферизовать (⚠️ проверь `routeRules`/proxy для своей версии Nitro).

## Грабли

> [!warning] «Локально стримит, в Azure приходит одним куском»
> Почти всегда буферизация на прокси/gateway или включённый gzip. Смотри заголовки ответа и время прихода первого байта в DevTools (TTFB ≈ полное время ответа — значит буферизуют).

> [!warning] Не передан `CancellationToken`
> Пользователь закрыл вкладку, а генерация на 4 000 токенов продолжается до конца. На сотне операторов это заметная строка в счёте. `[EnumeratorCancellation]` + `RequestAborted` в `GetStreamingResponseAsync`.

> [!warning] Ошибка посреди стрима
> Статус 200 уже отправлен — вернуть 500 нельзя. Ошибки (rate limit, overloaded, content filter) отдавай событием `error` с кодом, а клиент должен уметь показать «ответ оборван». Retry посреди генерации — только целиком и только если ещё ничего не показано.

> [!warning] `EventSource` переподключается сам
> На обрыв он заново сделает GET — и для LLM это **новая генерация** и новые деньги. Для чата отключай авто-reconnect (`fetch`, либо `retry:` + закрытие на `done`) или делай генерацию идемпотентной по `responseId`.

> [!warning] Токен в query string
> Если ради `EventSource` передаёте JWT в URL — та же проблема, что у SignalR (урок 16): логи прокси. Лучше BFF-cookie.

> [!tip] .NET-аналогия
> `TypedResults.ServerSentEvents` ≈ server streaming из урока 4, только для браузера и поверх HTTP/1.1+; `IAsyncEnumerable` — тот же контракт, что у `IServerStreamWriter`, но pull, а не push.

## 💡 Архитектор-угол

- **Стрим — это UX, не производительность.** Полное время ответа то же; меняется TTFT. Меряйте TTFT и tokens/sec отдельно (OpenTelemetry GenAI — см. [[Evals и LLMOps — курс/07 — Tracing и OpenTelemetry GenAI|Tracing и OpenTelemetry GenAI]]).
- **Resume генерации.** `Last-Event-ID` даёт только номер события; чтобы продолжить с места обрыва, генерацию надо отвязать от HTTP-запроса: фоновый воркер пишет поток в Redis Streams / таблицу по `responseId`, а SSE-эндпоинт читает из хранилища с позиции `Last-Event-ID`. Это же решает «ответ агента должен пережить перезагрузку страницы» и мультидевайс. Дороже в эксплуатации — вводите, когда ответы долгие (агенты, минуты), а не для чата на 10 секунд.
- **Guardrails и стриминг конфликтуют.** Модерация вывода по готовому тексту ломает стрим; варианты — проверка по предложениям с задержкой, или модерация только входа + post-hoc аудит. Решение фиксировать в ADR.
- **Rate limit на соединения.** Один оператор может открыть 20 стримов: ограничивайте одновременные генерации на пользователя (`RateLimiter` concurrency) — это и защита бюджета (см. [[Evals и LLMOps — курс/11 — Cost и latency engineering|Cost и latency engineering]]).
- **MCP Streamable HTTP** использует тот же SSE для ответов сервера — понимание этого урока напрямую переносится на [[Этап 3 — MCP-трек (.NET Lead)]].

## Самопроверка

> [!question]- Почему для AI-чата обычно выбирают SSE, а не SignalR?
> Взаимодействие «запрос → поток ответа» не требует постоянного двустороннего соединения, групп и backplane. SSE — обычный HTTP: stateless-масштабирование, любой LB, auth заголовком/cookie. SignalR нужен, если ответ видят несколько клиентов или сервер пушит сам.

> [!question]- Как работает backpressure в цепочке Claude → ASP.NET Core → браузер?
> Через pull-модель `IAsyncEnumerable`: медленный клиент → `WriteAsync` ждёт (буферы Kestrel/TCP полны) → следующий `MoveNextAsync` не вызывается → чтение из стрима Claude приостанавливается. Ломается неограниченным буфером посередине.

> [!question]- Ответ приходит одним куском только в проде. Что проверить?
> Буферизацию: nginx `proxy_buffering`, gzip/ResponseCompression, Application Gateway buffering, Front Door, Nitro proxy. Симптом — TTFB почти равен полному времени.

> [!question]- Что произойдёт, если не прокинуть `CancellationToken` в `GetStreamingResponseAsync`?
> После закрытия вкладки сервер продолжит читать поток от модели до конца — генерация и биллинг продолжатся, плюс занятое соединение и память.

> [!question]- Почему `EventSource` с автоматическим reconnect опасен для LLM-эндпоинта?
> Reconnect = повторный запрос = новая генерация (деньги, другой ответ). Нужен либо ручной `fetch` без авто-reconnect, либо идемпотентная генерация с хранением потока и resume по `Last-Event-ID`.

## Задание

- [ ] Добавить в Fleet проект `Fleet.Assistant` с эндпоинтом `POST /api/assistant/stream` (Claude через `IChatClient`, `TypedResults.ServerSentEvents`), защитить JWT из урока 16.
- [ ] Heartbeat каждые 15 с; событие `error` для ошибок посреди стрима; событие `done` с usage.
- [ ] Проверить отмену: закрыть вкладку посреди ответа и убедиться по логам/трейсам, что запрос к Claude оборван.
- [ ] Поставить перед сервисом nginx с `proxy_buffering on`, воспроизвести «ответ одним куском», починить.
- [ ] Nuxt-компонент «Спросить ассистента» на странице робота (кнопка «Стоп» → abort). Связь с [[09 — Nuxt Robotics Control Center и SignalR]].
- [ ] Дописать в ADR-007 (урок 17) строку: «Ответы AI-ассистента — SSE; уведомления “агент закончил задачу” — SignalR», с обоснованием.
