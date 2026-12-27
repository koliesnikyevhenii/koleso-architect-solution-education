[[08 — Interceptors|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Load Balancing]]

# Урок 9 — gRPC-Web

> [!summary] Коротко
> До сих пор с `Fleet.Api` говорили только .NET-программы: симулятор робота, консольный клиент, `Fleet.Dashboard`. Теперь появляются клиенты из **браузера** — и выясняется, что браузер **не умеет** говорить нативный gRPC. JavaScript не управляет HTTP/2-фреймами и не может прочитать **trailers** — тот самый «хвост» ответа, где gRPC передаёт статус вызова.
>
> **gRPC-Web** — вариант протокола, придуманный именно для браузера: trailers упаковываются **в тело** ответа, а всё работает поверх обычного `fetch` и по HTTP/1.1, и по HTTP/2. В ASP.NET Core он включается одним middleware `UseGrpcWeb()`, без отдельного прокси. Цена: в браузере доступны только **unary** и **server streaming**; client streaming и bidi — нет.
>
> Второй инструмент урока — **gRPC JSON transcoding**: тот же сервис, тот же код, но наружу он отдаётся как обычный REST/JSON с OpenAPI. Это для тех, кто не хочет и не должен генерировать клиента из `.proto`: партнёры, `curl`, low-code.
>
> Главная мысль: у одного сервиса может быть **три двери** — нативный gRPC для своих сервисов и роботов, gRPC-Web для своего браузерного приложения, REST/JSON для внешнего мира. Код за дверями один.

## Цель

После урока ты сможешь:

1. Объяснить, почему браузер не может сделать нативный gRPC-вызов и что именно gRPC-Web делает иначе.
2. Включить gRPC-Web и CORS в ASP.NET Core в правильном порядке middleware.
3. Вызвать `RobotService` из Blazor WebAssembly и из TypeScript (Connect), включая server streaming.
4. Выставить тот же сервис как REST/JSON через JSON transcoding и показать его в Swagger UI.
5. Для каждого клиента Fleet выбрать дверь: нативный gRPC, gRPC-Web, REST или SignalR — и обосновать выбор.

## Где мы в курсе и зачем этот урок

Что уже есть:

- **Уроки 1–2.** Контракт `fleet.v1` в `.proto` и понимание, как gRPC едет по HTTP/2: заголовки, сообщения, **trailers** со статусом.
- **Уроки 3–6.** Все четыре типа вызовов на Fleet: карточка робота (`GetRobot`, unary), подписка на телеметрию (`WatchTelemetry`, server streaming), пакетная выгрузка с борта (`UploadTelemetry`, client streaming), телеуправление (`Teleop`, bidi).
- **Урок 7.** Deadlines и отмена: заголовок `grpc-timeout` и статус `DeadlineExceeded`.
- **Урок 8.** Interceptor'ы: маппинг исключений, логирование, валидация, correlation id — одинаково для всех вызовов.

Все клиенты до сих пор были .NET-процессами. Теперь у Fleet появляются три новых:

- **Техники на площадке** хотят открыть в браузере на планшете «карточку робота»: статус, заряд, теги, живая телеметрия. Команда фронтенда пишет это на Blazor WebAssembly (или TypeScript) и хочет **тот же контракт `fleet.v1`**, без ручного REST-слоя.
- **Партнёр** — компания, которая обслуживает аккумуляторы, — хочет раз в час забирать список роботов и заряд. У них нет `.proto`-тулинга, им нужен REST и OpenAPI.
- **Операторы диспетчерской** хотят телеуправлять роботом из браузера. Это bidi — и тут gRPC-Web не поможет (спойлер: SignalR, уроки 14–16).

Проблема урока: как дать браузеру и внешнему миру доступ к `RobotService`, не дублируя код и не ломая нативных клиентов.

| Результат урока | Где используется |
|---|---|
| gRPC-Web + CORS в `Fleet.Api` | Урок 11: тот же CORS-эндпоинт получает JWT оператора; урок 13: ingress не должен буферизовать стрим |
| Blazor/TS-клиент карточки робота | Урок 18: в практикуме карточка — часть «смены в диспетчерской» |
| JSON transcoding + Swagger для партнёра | Урок 12: JSON-совместимость контракта; урок 17: REST на внешнем крае |
| Таблица «клиент → дверь» | Урок 17: матрица выбора REST / gRPC / SignalR |
| Понимание, почему bidi нет в браузере | Уроки 14–16: SignalR для телеуправления и push операторам |

## Термины

- **Trailers** — заголовки, которые сервер отправляет **после** тела ответа. gRPC кладёт туда `grpc-status` и `grpc-message`: статус известен только когда всё отправлено (например, стрим из 1000 сообщений закончился ошибкой). В Fleet: `GetRobot` для несуществующего `r99` отвечает HTTP 200 с пустым телом и trailer'ом `grpc-status: 5` (NotFound).
- **gRPC-Web** — вариант протокола для браузеров. Два режима: `application/grpc-web` (бинарный) и `application/grpc-web-text` (base64; надёжнее для server streaming в части браузерных клиентов). Trailers передаются последним кадром внутри тела.
- **`Grpc.AspNetCore.Web`** — серверное middleware для ASP.NET Core; переводит gRPC-Web в обычный gRPC-вызов сервиса. **`Grpc.Net.Client.Web`** — `GrpcWebHandler` для .NET-клиентов, которые работают в браузере (Blazor WASM).
- **Envoy gRPC-Web filter** — классический способ: прокси перед сервером переводит gRPC-Web в нативный gRPC. Нужен, если бэкенд не на ASP.NET Core или нужен единый край для многих сервисов.
- **Connect** (connectrpc.com) — альтернативный протокол и набор JS/TS-библиотек, совместимых с gRPC и gRPC-Web. Для Fleet это самый удобный TypeScript-клиент.
- **CORS** (Cross-Origin Resource Sharing) — правила браузера для запросов на **другой** домен. Страница с `https://fleet.local` вызывает `https://api.fleet.local` — это cross-origin, и браузер спрашивает сервер «можно?». Важная деталь для gRPC-Web: по умолчанию браузер **прячет от JS** нестандартные заголовки ответа, в том числе `grpc-status`.
- **JSON transcoding** — пакет `Microsoft.AspNetCore.Grpc.JsonTranscoding`: аннотации `google.api.http` в `.proto` превращают gRPC-методы в REST-эндпоинты. `GetRobot` становится `GET /v1/robots/{robot_id}`.
- **Preflight** — предварительный запрос `OPTIONS`, которым браузер спрашивает CORS-разрешение перед «необычным» запросом. gRPC-Web — всегда «необычный» (POST с нестандартным `content-type` и заголовками), так что preflight будет на каждый новый origin/метод (браузер кеширует ответ).

## Теория

### 1. История: техник открыл карточку робота — и ничего не произошло

Фронтенд-разработчик Fleet берёт сгенерированный из `fleet.v1` TypeScript-клиент «для нативного gRPC», открывает страницу на планшете — и видит в DevTools ошибку протокола. Пытается вызвать `fetch` руками с `content-type: application/grpc` — ответ приходит, но статус вызова прочитать невозможно.

Почему так? Вспомни урок 2: нативный gRPC требует трёх вещей, которых у браузерного JS нет.

1. **Гарантированный HTTP/2.** `fetch` не позволяет сказать «только HTTP/2»: версию выбирает браузер, и через корпоративный прокси запрос легко поедет по HTTP/1.1.
2. **Управление фреймами и стримами.** gRPC-клиент сам решает, когда отправить следующее сообщение в открытый стрим (client streaming, bidi). Браузер отправляет тело запроса **целиком** — открыть стрим и подкладывать в него сообщения по одному из `fetch` нельзя (streaming request body в браузерах ограничен и не везде работает поверх HTTP/2 так, как нужно gRPC).
3. **Чтение trailers.** Статус вызова живёт в trailers. Браузерный `fetch` trailers не отдаёт вообще.

Аналогия. Нативный gRPC — это телефонный разговор, где в конце собеседник говорит «всё, записано» или «отказано» отдельной фразой **после** основного текста. Браузер — секретарь, который пересказывает только основной текст письма, а приписку в самом конце обрезает. gRPC-Web говорит: «давай я напишу приписку прямо в последнем абзаце письма» — и тогда секретарь её не потеряет.

### 2. Что делает gRPC-Web

gRPC-Web меняет ровно две вещи:

- **Trailers уезжают в тело.** Последним кадром ответа идёт специальный блок с `grpc-status`, `grpc-message` и остальными trailer'ами. Браузер видит его как часть тела и отдаёт JS.
- **Работает через обычный HTTP-запрос.** HTTP/1.1 или HTTP/2 — неважно, это обычный `POST` через `fetch`.

А вот чего gRPC-Web **не** меняет: запрос по-прежнему отправляется целиком. Поэтому:

- **unary** работает: одно сообщение туда, одно обратно;
- **server streaming** работает: запрос целиком, ответ приходит кусками (браузер читает тело потоком);
- **client streaming** и **bidi** не работают: для них клиенту нужно подкладывать сообщения в уже открытый запрос.

```mermaid
flowchart LR
    subgraph Browser
      B1[Blazor WASM: GrpcWebHandler]
      B2[TS: @connectrpc/connect-web / grpc-web]
      B3[fetch REST /v1/robots/r7]
    end
    B1 -->|application/grpc-web, HTTP/1.1 или 2| MW[UseGrpcWeb middleware]
    B2 -->|application/grpc-web| MW
    B3 -->|JSON| JT[JSON transcoding]
    MW --> S[RobotApiService — один и тот же код]
    JT --> S
    SVC2[Другие сервисы] -->|native gRPC HTTP/2| S
```

**Что заметить на схеме:** справа один и тот же `RobotApiService` из урока 3, с теми же interceptor'ами из урока 8. Слева — три разных протокола. Middleware `UseGrpcWeb` и JSON transcoding — это **переводчики на входе**, а не отдельные сервисы. Нативные клиенты (`Fleet.Robot.Sim`, `Fleet.Dashboard`) ходят напрямую, как раньше.

### 3. Какие вызовы Fleet доступны через какую дверь

Теперь, когда понятно, что gRPC-Web не умеет «подкладывать» сообщения в запрос, таблица читается сама. Колонки — три двери сервиса; строки — четыре типа вызовов из уроков 3–6.

| Тип вызова | Native gRPC | gRPC-Web в браузере | JSON transcoding |
|---|---|---|---|
| Unary | ✅ | ✅ | ✅ |
| Server streaming | ✅ | ✅ (текстовый режим надёжнее) | ⚠️ как поток JSON-объектов (newline-delimited) |
| Client streaming | ✅ | ❌ | ❌ |
| Bidi | ✅ | ❌ | ❌ |

На языке Fleet:

- `GetRobot` (карточка) — из браузера через gRPC-Web, партнёру через REST. ✅
- `WatchTelemetry` (живые цифры на карточке техника) — из браузера через gRPC-Web, server streaming. ✅ Через REST — технически можно, но партнёру это и не нужно.
- `UploadTelemetry` (выгрузка буфера с борта) — только робот, только нативный gRPC. Браузеру это не нужно.
- `Teleop` (телеуправление, 20 Гц, бюджет ≈ 100 мс) — bidi. **Из браузера через gRPC-Web невозможно.** Решение: браузер оператора говорит с `Fleet.Dashboard` через **SignalR** (WebSocket), а Dashboard уже держит нативный gRPC bidi к `Fleet.Api`/роботу. Это тема уроков 14–16.

### 4. gRPC-Web, JSON transcoding или отдельный REST — как выбирать

Вернёмся к трём новым клиентам Fleet.

- **Техник на планшете.** Клиент — наше же приложение. Мы можем сгенерировать код из `.proto` и хотим один контракт end-to-end: поменяли `fleet.v1` — компилятор подсказал фронту, что изменилось. Это **gRPC-Web**.
- **Партнёр по аккумуляторам.** Чужая команда, свой стек, хочет OpenAPI и `curl`. Генерировать клиента из `.proto` они не будут. Это **JSON transcoding**: REST «бесплатно» из того же сервиса.
- **Публичный API для заказчиков** (гипотетически, через год) с HATEOAS, ETag, версиями в URL и моделью, которая сильно отличается от внутренней. Тогда честнее написать **отдельный REST-слой**, а не натягивать transcoding.

Сведём. Колонки — три варианта; строки — что важно при выборе.

| | gRPC-Web | JSON transcoding | Отдельный REST-контроллер |
|---|---|---|---|
| Клиент | Сгенерированный из `.proto` | Любой HTTP/JSON | Любой |
| Размер | Бинарный protobuf | JSON | JSON |
| Кеширование CDN/HTTP | Нет (POST) | Да для GET | Да |
| Кодовая база | Одна | Одна | Дублирование |
| Для кого | Свой SPA / Blazor | Партнёры, curl, low-code | Когда REST-модель сильно отличается |

Строка «Кеширование» часто решает спор: каждый gRPC-Web-вызов — это `POST`, а CDN и браузер `POST` не кешируют. Если карточку робота смотрят тысячи раз в минуту и данные можно отдавать с задержкой — `GET` через transcoding дешевле.

### 5. CORS: почему «успешный» вызов падает

Ещё одна история, которая случается почти у всех. Фронт с `https://fleet.local` вызывает `https://api.fleet.local`. В DevTools видно: ответ 200, тело пришло. А клиент бросает ошибку вида «missing grpc-status».

Что произошло: запрос cross-origin. Браузер по правилам CORS **отдаёт JS только «безопасные» заголовки ответа** (`content-type` и ещё несколько). `grpc-status` и `grpc-message` к ним не относятся — браузер их спрятал. Клиент не видит статус и не может понять, успешен ли вызов.

Лечение — явно разрешить их показ: `WithExposedHeaders("Grpc-Status", "Grpc-Message", "Grpc-Encoding", "Grpc-Accept-Encoding")`. И разрешить заголовки **запроса**, которые шлёт gRPC-Web-клиент: `x-grpc-web`, `grpc-timeout` (deadline из урока 7), `authorization` (урок 11) — проще всего `AllowAnyHeader()` для своего origin.

> [!example] Что стоит в trailers на самом деле
> В режиме gRPC-Web для unary-ответа часть статусов приходит прямо в HTTP-заголовках (если ответ без тела, так называемый trailers-only), а часть — в последнем кадре тела. Именно поэтому `WithExposedHeaders` нужен даже при gRPC-Web: в trailers-only ответах (например, мгновенный `NotFound`) статус лежит в заголовке.

## Практика

Соберём три двери для `RobotService` по шагам: сервер с gRPC-Web и CORS → Blazor-клиент → TypeScript-клиент → JSON transcoding для партнёра.

### Шаг 1. Сервер: gRPC-Web + CORS

```csharp
builder.Services.AddGrpc();
builder.Services.AddCors(o => o.AddPolicy("spa", p => p
    .WithOrigins("https://fleet.local")
    .AllowAnyMethod()
    .AllowAnyHeader()
    .WithExposedHeaders("Grpc-Status", "Grpc-Message", "Grpc-Encoding", "Grpc-Accept-Encoding")));

var app = builder.Build();
app.UseRouting();
app.UseGrpcWeb(new GrpcWebOptions { DefaultEnabled = true }); // между UseRouting и Map*
app.UseCors();

app.MapGrpcService<RobotApiService>().EnableGrpcWeb().RequireCors("spa");
```

> [!note] Порядок middleware
> `UseGrpcWeb` — после `UseRouting` и **до** эндпоинтов; `UseCors` — тоже до эндпоинтов. Без `WithExposedHeaders` браузер не отдаст JS заголовок `grpc-status` → клиент не поймёт результат.

**Что заметить:**

- **`DefaultEnabled = true` и `EnableGrpcWeb()` дублируют друг друга.** С `DefaultEnabled = true` gRPC-Web включён для всех gRPC-эндпоинтов; `EnableGrpcWeb()` нужен, если оставить `DefaultEnabled = false` и включать выборочно. Выборочное включение надёжнее: `UploadTelemetry` и `Teleop` браузеру не нужны, и незачем открывать им лишнюю дверь (хотя вызвать их через gRPC-Web всё равно не получится).
- **Эндпоинт понимает оба протокола.** С включённым gRPC-Web тот же путь `/fleet.v1.RobotService/GetRobot` принимает и нативный gRPC от `Fleet.Dashboard`, и gRPC-Web из браузера. Отдельный порт не нужен.
- **`WithOrigins` — конкретный домен, а не `AllowAnyOrigin`.** Когда в уроке 11 появится JWT в заголовке `authorization`, открытый всем CORS станет дырой.
- **HTTP/1.1 должен быть разрешён на порту.** Если Kestrel настроен как `Protocols = Http2` (часто так делают для нативного gRPC без TLS), браузер по HTTP/1.1 не достучится. Для эндпоинта с gRPC-Web — `Http1AndHttp2` с TLS.

### Шаг 2. Клиент: Blazor WebAssembly (карточка робота техника)

```csharp
builder.Services
    .AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new Uri("https://api.fleet.local"))
    .ConfigurePrimaryHttpMessageHandler(() => new GrpcWebHandler(GrpcWebMode.GrpcWebText, new HttpClientHandler()));
```

Дальше код вызова тот же, что в уроках 3–4, включая `await foreach` по server stream:

```csharp
@inject RobotService.RobotServiceClient Robots
@implements IDisposable

@code {
    private readonly CancellationTokenSource _cts = new();
    private Robot? _robot;
    private Telemetry? _last;

    protected override async Task OnInitializedAsync()
    {
        _robot = await Robots.GetRobotAsync(new GetRobotRequest { RobotId = "r7" },
            deadline: DateTime.UtcNow.AddSeconds(1));                  // deadline из урока 7

        using var call = Robots.WatchTelemetry(new WatchTelemetryRequest { RobotIds = { "r7" } },
            cancellationToken: _cts.Token);
        try
        {
            await foreach (var t in call.ResponseStream.ReadAllAsync(_cts.Token))
            {
                _last = t;
                StateHasChanged();                                    // 5 Гц — перерисовка 5 раз в секунду
            }
        }
        catch (RpcException ex) when (ex.StatusCode == StatusCode.Cancelled) { /* ушли со страницы */ }
    }

    public void Dispose() => _cts.Cancel();
}
```

**Что заметить:**

- **`GrpcWebMode.GrpcWebText`** выбран ради server streaming: в бинарном режиме часть браузерных стеков буферизует ответ, и телеметрия приходит пачкой «в конце». Текстовый режим на ~33% тяжелее (base64), но для 5 сообщений в секунду это неважно.
- **Код вызова не отличается от .NET-консоли.** Это и есть главный плюс gRPC-Web для своего фронта: тот же сгенерированный клиент, те же типы, те же deadlines.
- **Отмена при уходе со страницы.** Без `Dispose` → `Cancel` стрим будет жить, пока жив браузерный таб, и держать ресурсы на сервере (урок 4: каждая подписка — открытый стрим).

### Шаг 3. Клиент: TypeScript (Connect)

```bash
npm i @connectrpc/connect @connectrpc/connect-web @bufbuild/protobuf
npx buf generate   # buf.gen.yaml с плагином protoc-gen-es
```

```ts
import { createClient } from "@connectrpc/connect";
import { createGrpcWebTransport } from "@connectrpc/connect-web";
import { RobotService } from "./gen/fleet/v1/robot_pb";

const transport = createGrpcWebTransport({ baseUrl: "https://api.fleet.local" });
const client = createClient(RobotService, transport);

const robot = await client.getRobot({ robotId: "r7" });

const abort = new AbortController();
for await (const t of client.watchTelemetry({ robotIds: ["r7"] }, { signal: abort.signal })) {
  render(t);
}
```

> [!tip] Имена API Connect меняются между мажорами
> `createClient` / `createPromiseClient`, `protoc-gen-es` v1 vs v2 — сверяйся с connectrpc.com/docs/web перед использованием.

**Что заметить:**

- **`createGrpcWebTransport`** — транспорт именно gRPC-Web, потому что наш сервер говорит gRPC-Web. У Connect есть и свой протокол (`createConnectTransport`), но ASP.NET Core его из коробки не понимает.
- **`abort.signal`** — аналог `CancellationToken`. В оригинале урока `abort` использовался без объявления; здесь он создан явно. Вызови `abort.abort()`, когда компонент уходит со страницы.
- **Имена полей — lowerCamelCase** (`robotId`, `robotIds`): так protobuf-ES генерирует поля из `robot_id`.

### Шаг 4. JSON transcoding для партнёра

```xml
<PackageReference Include="Microsoft.AspNetCore.Grpc.JsonTranscoding" Version="10.*" />
<PackageReference Include="Microsoft.AspNetCore.Grpc.Swagger" Version="*" />
```

> ⚠️ `Microsoft.AspNetCore.Grpc.Swagger` долго жил в preview-версиях (0.x). `Version="*"` возьмёт что угодно, включая preview, — в реальном проекте зафиксируй конкретную версию, сверившись с nuget.org.

```proto
import "google/api/annotations.proto";   // google/api/annotations.proto + http.proto кладутся в Protos/

service RobotService {
  rpc GetRobot (GetRobotRequest) returns (Robot) {
    option (google.api.http) = { get: "/v1/robots/{robot_id}" };
  }
  rpc WatchTelemetry (WatchTelemetryRequest) returns (stream Telemetry) {
    option (google.api.http) = { get: "/v1/telemetry:watch" };
  }
}
```

```csharp
builder.Services.AddGrpc().AddJsonTranscoding();
builder.Services.AddGrpcSwagger();
builder.Services.AddSwaggerGen(c => c.SwaggerDoc("v1", new() { Title = "Fleet API", Version = "v1" }));
...
app.UseSwagger(); app.UseSwaggerUI();
```

```bash
curl https://localhost:5001/v1/robots/r7
# {"robotId":"r7","name":"Scout","status":"ROBOT_STATUS_IDLE","maxSpeedCmS":120,"tags":["outdoor"]}

curl -N "https://localhost:5001/v1/telemetry:watch?robotIds=r7"
# поток JSON-объектов, по одному на сообщение
```

Ошибки транслируются в HTTP-коды (`NotFound` → 404, `InvalidArgument` → 400, `Unauthenticated` → 401…).

**Что заметить:**

- **`{robot_id}` в шаблоне пути** связывается с полем `robot_id` в `GetRobotRequest`. Поля, которых нет в пути, для `GET` берутся из query string — поэтому `robotIds=r7` в запросе к стриму.
- **JSON-представление — часть контракта.** Ответ содержит `"robotId"` и `"ROBOT_STATUS_IDLE"`. Если завтра переименовать поле в `.proto`, бинарные клиенты ничего не заметят (у них номера полей), а **партнёр сломается** (у него имена). Подробно — урок 12.
- **Interceptor'ы работают и здесь.** Маппинг исключений из урока 8 превращает доменную ошибку в `NotFound`, а transcoding — в 404. Партнёр получает осмысленный HTTP-код, а не 500.
- **Swagger UI** — это и есть документация для партнёра. Отдай ссылку вместо `.proto`-файла.

## Грабли

> [!warning] Нет `WithExposedHeaders`
> **Симптом:** вызов из браузера «успешный» в DevTools (200, тело есть), а клиент бросает ошибку про отсутствующий статус. **Почему:** CORS скрыл от JS `grpc-status` и `grpc-message`. **Что делать:** `WithExposedHeaders("Grpc-Status", "Grpc-Message", "Grpc-Encoding", "Grpc-Accept-Encoding")` в политике CORS.

> [!warning] Ожидание bidi в браузере
> **Симптом:** команда планирует телеуправление роботом прямо из браузера через gRPC-Web и упирается в «not supported». **Почему:** gRPC-Web не умеет подкладывать сообщения в открытый запрос — ни client streaming, ни bidi. **Что делать:** браузер ↔ `Fleet.Dashboard` через SignalR или WebSocket, а на бэкенде — переход в gRPC bidi к роботу (уроки 14–16). Не забудь про безопасность телеуправления: потеря связи браузера должна останавливать робота (deadman), а не оставлять последнюю команду «ехать вперёд».

> [!warning] Прокси буферизует server streaming
> **Симптом:** локально телеметрия на карточке идёт плавно 5 раз в секунду, а на стенде — пачками раз в 30 секунд или «всё в конце». **Почему:** nginx/ALB/CDN буферизует ответ целиком. **Что делать:** отключать буферизацию (`proxy_buffering off`), использовать текстовый режим или SSE (урок 19); проверять стрим именно через тот же ingress, что в проде (урок 13).

> [!warning] Нативный gRPC-клиент на gRPC-Web-эндпоинт и наоборот
> **Симптом:** браузерный клиент получает непонятные ошибки протокола; или эндпоинт молча не отвечает на gRPC-Web. **Почему:** `DefaultEnabled = true` — эндпоинт понимает оба протокола; без него gRPC-Web надо явно включить `EnableGrpcWeb()`. Клиент в браузере без `GrpcWebHandler` (или без gRPC-Web-транспорта в TS) не заработает. **Что делать:** проверить обе стороны: сервер включил gRPC-Web на этом эндпоинте, клиент использует gRPC-Web-транспорт.

> [!warning] Transcoding меняет контракт
> **Симптом:** после безобидного переименования поля в `.proto` партнёр жалуется, что «пропало поле». **Почему:** имена полей в JSON = lowerCamelCase из `.proto`, enum — строки. Переименование безопасно для бинарного gRPC, но **ломает JSON-клиентов**. **Что делать:** считать JSON-имена частью контракта, проверять их в CI (урок 12), при необходимости фиксировать `json_name`.

> [!warning] Открытый CORS «на время разработки»
> **Симптом:** в проде `AllowAnyOrigin()`. **Почему:** любой сайт в браузере оператора может вызвать `Fleet.Api` от его имени, как только появится авторизация через cookie или токен в хранилище браузера. **Что делать:** конкретные origins из конфигурации, отдельные политики для dev и prod.

> [!tip] .NET-аналогия
> gRPC-Web ≈ адаптер, который упаковывает «HTTP/2-only» вещи (trailers) в тело, как SignalR упаковывает WebSocket-сообщения в long polling. JSON transcoding ≈ генерация Minimal API из того же сервиса.

## 💡 Архитектор-угол

- Типичная архитектура: **внешний край — REST/JSON** (transcoding или API Gateway), **внутренний трафик — native gRPC**, **браузерный real-time — SignalR**. gRPC-Web — когда у вас свой SPA/Blazor и вы хотите один контракт end-to-end.
- JSON transcoding ≠ полноценный REST-дизайн: HATEOAS, ETag, кеширование, versioning по URL придётся продумывать отдельно.
- Если бэкенд не .NET или нужен единый край для многих сервисов — Envoy/Gateway с gRPC-Web фильтром.
- Для Fleet это выглядит так: роботы и `Fleet.Dashboard` — нативный gRPC; карточка техника — gRPC-Web; партнёр — REST через transcoding; браузер оператора — SignalR. **Один контракт `fleet.v1`, четыре способа доставки.** Записывай такое решение в ADR: через полгода кто-нибудь обязательно предложит «давайте просто сделаем REST для всех» — и в ADR будет видно, что теряется (стримы, типизация) и почему так не сделали.

## Самопроверка

> [!question]- Почему браузер не может сделать native gRPC-вызов?
> JS (fetch/XHR) не даёт контролировать HTTP/2 (принудительный HTTP/2, фреймы, подкладывание сообщений в открытый стрим) и не отдаёт trailers, где gRPC хранит статус.

> [!question]- Какие типы вызовов доступны через gRPC-Web из браузера?
> Unary и server streaming. Client streaming и bidi — нет: браузер отправляет тело запроса целиком.

> [!question]- Когда выбрать JSON transcoding, а не gRPC-Web?
> Когда клиенты — внешние партнёры, curl, low-code, нужен OpenAPI и HTTP-кеширование; gRPC-Web — когда клиент свой и может сгенерировать код из `.proto`.

> [!question]- Зачем `WithExposedHeaders("Grpc-Status", ...)`?
> Cross-origin браузер скрывает нестандартные заголовки ответа от JS; без этого клиент не прочитает статус вызова (особенно в trailers-only ответах вроде мгновенного `NotFound`).

> [!question]- Оператор хочет телеуправлять роботом из браузера. Почему не gRPC-Web и что вместо него?
> Телеуправление — bidi (команды 20 Гц туда, подтверждения обратно), а gRPC-Web bidi не поддерживает. Браузер говорит с `Fleet.Dashboard` через SignalR/WebSocket, Dashboard держит нативный gRPC bidi к роботу. Потеря связи с браузером должна останавливать робота.

> [!question]- Карточку робота в браузере смотрят тысячи раз в минуту, данные могут отставать на 10 секунд. Что выбрать и почему?
> `GET` через JSON transcoding (или отдельный REST) с HTTP-кешированием/CDN. gRPC-Web-вызов — это `POST`, его не кешируют ни браузер, ни CDN.

> [!question]- Почему безобидное для бинарного gRPC переименование поля может сломать партнёра?
> Бинарный protobuf опирается на номера полей, а JSON transcoding — на имена (lowerCamelCase). Партнёр с REST-клиентом ищет поле по старому имени и его не находит.

> [!question]- В чём разница режимов `GrpcWeb` и `GrpcWebText` и зачем Fleet выбрал текстовый?
> `GrpcWeb` — бинарное тело, `GrpcWebText` — base64. Текстовый тяжелее примерно на треть, но надёжнее для server streaming в браузерных стеках, которые буферизуют бинарный ответ. Для телеметрии 5 Гц лишний объём не важен, важна плавность.

## Задание

> [!info] Перед началом
> Задания продолжают лабу Fleet: `Fleet.Api` с `RobotService` из уроков 3–8 (unary, server streaming, interceptor'ы). Добавь в solution проект `Fleet.Web` (Blazor WebAssembly) и папку `web/` для TypeScript-клиента. Заметки — в `lab/09-grpc-web.md`.

- [ ] **1.** Включить gRPC-Web + CORS в `Fleet.Api`, вызвать `GetRobot` из Blazor WASM-страницы.

> [!info] Как делать задание 1
> **Зачем.** Увидеть своими глазами, что браузер не говорит нативный gRPC, и что одно middleware это исправляет без изменения кода сервиса.
>
> **Как это выглядит на реальных проектах.** gRPC-Web включают выборочно на тех сервисах и методах, которые нужны фронту. CORS-политики — из конфигурации (`Cors:AllowedOrigins`), разные для dev/stage/prod.
>
> **Как делать.**
> 1. Сначала **без** gRPC-Web: создай Blazor WASM-проект, подключи клиента без `GrpcWebHandler` и вызови `GetRobot`. Запиши ошибку из консоли браузера.
> 2. Добавь на сервер `Grpc.AspNetCore.Web`, `UseGrpcWeb`, CORS-политику как в шаге 1 Практики. Включи gRPC-Web только для `RobotService` (`DefaultEnabled = false` + `EnableGrpcWeb()`).
> 3. На клиенте добавь `GrpcWebHandler(GrpcWebMode.GrpcWebText, ...)`. Вызови `GetRobot` для `r7` и для несуществующего `r99`.
> 4. Убери `WithExposedHeaders` и повтори вызов `r99` — посмотри, как ломается обработка `NotFound`. Верни обратно.
>
> **Шаблон записи в `lab/09-grpc-web.md`:**
>
> ```markdown
> ## Задание 1
> - Без gRPC-Web: ошибка в браузере: ...
> - С gRPC-Web: GetRobot(r7) → ...; GetRobot(r99) → StatusCode = ...
> - Без WithExposedHeaders: что увидел клиент: ...
> - Порядок middleware в Program.cs: ...
> ```
>
> **Готово, когда:** страница показывает карточку `r7`; для `r99` отображается понятное «робот не найден», а не исключение; нативный клиент (`Fleet.Dashboard` или консоль) продолжает работать с тем же эндпоинтом; эксперимент без `WithExposedHeaders` записан.
>
> **Время:** 45–60 мин.

- [ ] **2.** Отобразить `WatchTelemetry` в браузере через Connect/TS (или Blazor) — убедиться, что сообщения идут потоком.

> [!info] Как делать задание 2
> **Зачем.** Server streaming — главная причина брать gRPC-Web вместо REST для своего фронта. Нужно убедиться, что поток действительно поток, а не «всё в конце».
>
> **Как это выглядит на реальных проектах.** Живые виджеты (статус, телеметрия, прогресс) подписываются на стрим при открытии страницы и отписываются при уходе. Обязательно проверяют поведение через настоящий ingress — именно там чаще всего включена буферизация.
>
> **Как делать.**
> 1. Сгенерируй TS-клиент через `buf generate` с `protoc-gen-es` (или используй Blazor-клиент из задания 1).
> 2. Подпишись на `WatchTelemetry` для `r7`, выводи время прихода каждого сообщения рядом со значением.
> 3. Запусти `Fleet.Robot.Sim` с частотой 5 Гц. Проверь: интервалы между сообщениями ≈ 200 мс, а не одна пачка.
> 4. Переключи `GrpcWebText` → `GrpcWeb` (бинарный) и сравни поведение в своём браузере.
> 5. Уйди со страницы (или вызови `abort.abort()`) — убедись по логам сервера (логирующий interceptor из урока 8), что стрим закрылся со статусом `Cancelled`.
>
> **Готово, когда:** сообщения приходят с интервалом ≈ 200 мс; при уходе со страницы сервер видит отмену; в заметке записано, как вёл себя бинарный режим.
>
> **Время:** 45–60 мин.

- [ ] **3.** Добавить `google.api.http` для `GetRobot`, открыть Swagger UI, вызвать через curl.

> [!info] Как делать задание 3
> **Зачем.** Дать партнёру REST из того же сервиса и увидеть, что JSON-имена полей становятся частью контракта.
>
> **Как это выглядит на реальных проектах.** Transcoding включают на внешнем крае для партнёрских методов; Swagger UI или OpenAPI-файл отдают партнёру как документацию; в CI проверяют, что JSON-контракт не сломан.
>
> **Как делать.**
> 1. Положи `google/api/annotations.proto` и `google/api/http.proto` в `Protos/`.
> 2. Добавь аннотацию `get: "/v1/robots/{robot_id}"` к `GetRobot` и, если хочешь, `get: "/v1/telemetry:watch"` к `WatchTelemetry`.
> 3. Подключи `AddJsonTranscoding()`, `AddGrpcSwagger()`, Swagger UI. Зафиксируй версию пакета Swagger.
> 4. Вызови через `curl`: существующий робот, несуществующий (должно быть 404), невалидный id (валидация из урока 8 → 400).
> 5. Эксперимент: переименуй поле `name` в `display_name` в `.proto` (не меняя номер). Убедись, что нативный клиент работает, а JSON-ответ изменился. Откати.
>
> **Готово, когда:** Swagger UI показывает `GET /v1/robots/{robot_id}`; `curl` возвращает JSON, 404 и 400 в нужных случаях; эксперимент с переименованием описан в заметке.
>
> **Время:** 30–45 мин.

- [ ] **4.** Записать в заметку: какой клиент Fleet каким способом будет ходить (оператор-браузер, партнёр, робот, сервисы).

> [!info] Как делать задание 4
> **Зачем.** Решение «какая дверь для какого клиента» — архитектурное. Если его не записать, через полгода в проекте будет пять способов вызвать один метод.
>
> **Как это выглядит на реальных проектах.** Такая таблица живёт в архитектурной документации (раздел «Интеграции» или ADR) и обновляется при появлении нового клиента. В уроке 17 она станет частью матрицы выбора REST / gRPC / SignalR.
>
> **Шаблон:**
>
> ```markdown
> | Клиент | Что вызывает | Дверь | Почему | Ограничения |
> |---|---|---|---|---|
> | Робот (Fleet.Robot.Sim / Pi) | UploadTelemetry, Teleop | native gRPC | client streaming и bidi | mTLS (урок 11) |
> | Fleet.Dashboard | GetRobot, WatchTelemetry, Teleop | native gRPC | ... | ... |
> | Техник (браузер, планшет) | ... | gRPC-Web | ... | нет bidi |
> | Оператор (браузер) | телеуправление, push | SignalR → Dashboard | ... | ... |
> | Партнёр по аккумуляторам | ... | REST (transcoding) | ... | JSON-контракт |
> ```
>
> **Готово, когда:** в таблице все пять клиентов; для каждого указан тип вызова из уроков 3–6 и причина выбора двери; для телеуправления из браузера явно записано, почему не gRPC-Web и что происходит при потере связи.
>
> **Время:** 20–30 мин.
