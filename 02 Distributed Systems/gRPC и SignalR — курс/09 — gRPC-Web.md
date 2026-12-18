[[08 — Interceptors|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Load Balancing]]

# Урок 9 — gRPC-Web

> [!summary] Коротко
> Браузер **не может** говорить нативный gRPC: JavaScript не управляет HTTP/2-фреймами и не читает trailers. **gRPC-Web** — вариант протокола, где trailers упаковываются в тело ответа, и который работает поверх HTTP/1.1 и HTTP/2 через `fetch`. В ASP.NET Core он включается middleware `UseGrpcWeb()` без Envoy. Ограничение: **нет client streaming и bidi** в браузере. Альтернатива для «публичного» API — **gRPC JSON transcoding**: тот же сервис отдаётся как REST/JSON.

## Цель

Сделать `RobotService` доступным из браузера (Blazor WebAssembly и TypeScript), понять ограничения gRPC-Web, настроить CORS, и научиться выставлять тот же сервис как REST через JSON transcoding + OpenAPI.

## Термины

- **gRPC-Web** — протокол `application/grpc-web` (бинарный) и `application/grpc-web-text` (base64, нужен для server streaming в некоторых клиентах).
- **`Grpc.AspNetCore.Web`** — серверное middleware; **`Grpc.Net.Client.Web`** — `GrpcWebHandler` для .NET-клиентов (Blazor WASM).
- **Envoy gRPC-Web filter** — классический прокси-переводчик (нужен, если бэкенд не ASP.NET Core).
- **Connect** (connectrpc.com) — альтернативный протокол и JS/TS-библиотеки, совместимые с gRPC и gRPC-Web.
- **JSON transcoding** — `Microsoft.AspNetCore.Grpc.JsonTranscoding`: аннотации `google.api.http` в `.proto` → REST-эндпоинты.

## Теория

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

### Что поддерживается

| Тип вызова | Native gRPC | gRPC-Web в браузере | JSON transcoding |
|---|---|---|---|
| Unary | ✅ | ✅ | ✅ |
| Server streaming | ✅ | ✅ (текстовый режим надёжнее) | ⚠️ как поток JSON-объектов (newline-delimited) |
| Client streaming | ✅ | ❌ | ❌ |
| Bidi | ✅ | ❌ | ❌ |

Для двунаправленного real-time в браузере — **SignalR** (уроки 14–16) или WebSockets.

### gRPC-Web vs JSON transcoding vs отдельный REST

| | gRPC-Web | JSON transcoding | Отдельный REST-контроллер |
|---|---|---|---|
| Клиент | Сгенерированный из `.proto` | Любой HTTP/JSON | Любой |
| Размер | Бинарный protobuf | JSON | JSON |
| Кеширование CDN/HTTP | Нет (POST) | Да для GET | Да |
| Кодовая база | Одна | Одна | Дублирование |
| Для кого | Свой SPA / Blazor | Партнёры, curl, low-code | Когда REST-модель сильно отличается |

## Практика

### Сервер: gRPC-Web + CORS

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

### Клиент: Blazor WebAssembly

```csharp
builder.Services
    .AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new Uri("https://api.fleet.local"))
    .ConfigurePrimaryHttpMessageHandler(() => new GrpcWebHandler(GrpcWebMode.GrpcWebText, new HttpClientHandler()));
```

Дальше код вызова тот же, что в уроках 3–4, включая `await foreach` по server stream.

### Клиент: TypeScript (Connect)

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

for await (const t of client.watchTelemetry({ robotIds: ["r7"] }, { signal: abort.signal })) {
  render(t);
}
```

> [!tip] Имена API Connect меняются между мажорами
> `createClient` / `createPromiseClient`, `protoc-gen-es` v1 vs v2 — сверяйся с connectrpc.com/docs/web перед использованием.

### JSON transcoding

```xml
<PackageReference Include="Microsoft.AspNetCore.Grpc.JsonTranscoding" Version="10.*" />
<PackageReference Include="Microsoft.AspNetCore.Grpc.Swagger" Version="*" />
```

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
```

Ошибки транслируются в HTTP-коды (`NotFound` → 404, `InvalidArgument` → 400, `Unauthenticated` → 401…).

## Грабли

> [!warning] Нет `WithExposedHeaders`
> Вызов из браузера «успешный» в DevTools, а клиент бросает ошибку про отсутствующий статус. CORS скрыл `grpc-status`.

> [!warning] Ожидание bidi в браузере
> gRPC-Web его не умеет. Для телеуправления из браузера: SignalR или WebSocket, а на бэкенде — переход в gRPC bidi к роботу.

> [!warning] Прокси буферизует server streaming
> nginx/ALB/CDN с буферизацией ответа превратит стрим в «всё в конце». Отключать буферизацию (`proxy_buffering off`) или использовать текстовый режим/SSE.

> [!warning] Нативный gRPC-клиент на gRPC-Web-эндпоинт и наоборот
> `DefaultEnabled = true` — эндпоинт понимает оба; без него gRPC-Web надо явно включить `EnableGrpcWeb()`. Клиент в браузере без `GrpcWebHandler` не заработает.

> [!warning] Transcoding меняет контракт
> Имена полей в JSON = lowerCamelCase из `.proto`, enum как строки. Переименование поля в `.proto` безопасно для бинарного gRPC, но **ломает JSON-клиентов** (урок 12).

> [!tip] .NET-аналогия
> gRPC-Web ≈ адаптер, который упаковывает «HTTP/2-only» вещи (trailers) в тело, как SignalR упаковывает WebSocket-сообщения в long polling. JSON transcoding ≈ генерация Minimal API из того же сервиса.

## 💡 Архитектор-угол

- Типичная архитектура: **внешний край — REST/JSON** (transcoding или API Gateway), **внутренний трафик — native gRPC**, **браузерный real-time — SignalR**. gRPC-Web — когда у вас свой SPA/Blazor и вы хотите один контракт end-to-end.
- JSON transcoding ≠ полноценный REST-дизайн: HATEOAS, ETag, кеширование, versioning по URL придётся продумывать отдельно.
- Если бэкенд не .NET или нужен единый край для многих сервисов — Envoy/Gateway с gRPC-Web фильтром.

## Самопроверка

> [!question]- Почему браузер не может сделать native gRPC-вызов?
> JS (fetch/XHR) не даёт контролировать HTTP/2 (принудительный HTTP/2, фреймы) и не отдаёт trailers, где gRPC хранит статус.

> [!question]- Какие типы вызовов доступны через gRPC-Web из браузера?
> Unary и server streaming. Client streaming и bidi — нет.

> [!question]- Когда выбрать JSON transcoding, а не gRPC-Web?
> Когда клиенты — внешние партнёры, curl, low-code, нужен OpenAPI и HTTP-кеширование; gRPC-Web — когда клиент свой и может сгенерировать код из `.proto`.

> [!question]- Зачем `WithExposedHeaders("Grpc-Status", ...)`?
> Cross-origin браузер скрывает нестандартные заголовки ответа от JS; без этого клиент не прочитает статус вызова.

## Задание

- [ ] Включить gRPC-Web + CORS в `Fleet.Api`, вызвать `GetRobot` из Blazor WASM-страницы.
- [ ] Отобразить `WatchTelemetry` в браузере через Connect/TS (или Blazor) — убедиться, что сообщения идут потоком.
- [ ] Добавить `google.api.http` для `GetRobot`, открыть Swagger UI, вызвать через curl.
- [ ] Записать в заметку: какой клиент Fleet каким способом будет ходить (оператор-браузер, партнёр, робот, сервисы).
