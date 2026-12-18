[[02 — HTTP2 и multiplexing|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Server Streaming]]

# Урок 3 — Unary RPC

> [!summary] Коротко
> **Unary** — один запрос → один ответ, аналог обычного REST-вызова. В ASP.NET Core это класс-наследник сгенерированного `RobotServiceBase` + `MapGrpcService<T>()`; на клиенте — `AddGrpcClient<T>()` из `Grpc.Net.ClientFactory`. Ошибки — **не исключения с HTTP-кодом, а `RpcException` со `StatusCode`**, и выбор правильного кода решает, будет ли клиент ретраить.

## Цель

Поднять `Fleet.Api` с методом `GetRobot`, вызвать его из клиента через DI, правильно маппить ошибки домена в gRPC status codes, подключить reflection и health checks для инструментов.

## Термины

- **Service base** — `RobotService.RobotServiceBase`, сгенерированный абстрактный класс; переопределяешь методы.
- **`ServerCallContext`** — контекст вызова: `Deadline`, `CancellationToken`, `RequestHeaders`, `ResponseTrailers`, `Peer`, `GetHttpContext()`.
- **Client stub** — `RobotService.RobotServiceClient`: `GetRobotAsync(...)` возвращает `AsyncUnaryCall<Robot>` (awaitable), есть и блокирующий `GetRobot(...)`.
- **`RpcException`** — исключение с `Status` (`StatusCode` + detail) и trailers.
- **Rich error model** — `google.rpc.Status` с `details` (`BadRequest`, `ErrorInfo`, `RetryInfo`) — пакет `Grpc.StatusProto`.
- **gRPC reflection** — сервис, отдающий описание контрактов инструментам (grpcurl, Postman).
- **`grpc.health.v1`** — стандартный health-протокол (используется Kubernetes, урок 13).

## Теория

### Жизненный цикл вызова в ASP.NET Core

```mermaid
flowchart LR
    R[HTTP/2 request /fleet.v1.RobotService/GetRobot] --> MW[ASP.NET Core middleware: auth, routing]
    MW --> EP[gRPC endpoint]
    EP --> I[Interceptors — урок 8]
    I --> SVC[RobotApiService.GetRobot — новый экземпляр на вызов, scoped DI]
    SVC --> RESP[Robot → protobuf → DATA + trailers grpc-status 0]
    SVC -.throw RpcException.-> ERR[trailers grpc-status N, grpc-message]
```

Сервис **создаётся на каждый вызов** (как контроллер) — можно инжектить scoped `DbContext`.

### Status codes: что возвращать

| StatusCode | Когда | Клиенту ретраить? |
|---|---|---|
| `OK` (0) | Успех | — |
| `InvalidArgument` (3) | Невалидный запрос независимо от состояния системы | Нет |
| `NotFound` (5) | Нет ресурса | Нет |
| `AlreadyExists` (6) | Создание дубликата | Нет |
| `FailedPrecondition` (9) | Система не в том состоянии (робот в FAULT) | Нет, пока не исправят состояние |
| `Aborted` (10) | Конфликт конкурентности (optimistic lock) | Да, на уровне выше (перечитать) |
| `PermissionDenied` (7) / `Unauthenticated` (16) | AuthZ / AuthN | Нет |
| `ResourceExhausted` (8) | Квота, rate limit, слишком большое сообщение | С backoff |
| `DeadlineExceeded` (4) | Не успели до deadline | Осторожно (урок 7) |
| `Unavailable` (14) | Временная недоступность, рестарт pod | **Да** — канонический retryable код |
| `Internal` (13) / `Unknown` (2) | Баг, необработанное исключение | Обычно нет |
| `Unimplemented` (12) | Метода нет на сервере (старая версия) | Нет |

> [!tip] Правило
> `InvalidArgument` vs `FailedPrecondition`: «запрос плохой сам по себе» vs «запрос нормальный, но сейчас нельзя». От этого зависит, покажет ли UI ошибку валидации или «попробуйте позже».

## Практика

### Сервер

```xml
<PackageReference Include="Grpc.AspNetCore" Version="2.*" />
<PackageReference Include="Grpc.AspNetCore.Server.Reflection" Version="2.*" />
<PackageReference Include="Grpc.AspNetCore.HealthChecks" Version="2.*" />
<PackageReference Include="Grpc.StatusProto" Version="2.*" />
```

```csharp
// Program.cs (Fleet.Api)
builder.Services.AddGrpc(o =>
{
    o.EnableDetailedErrors = builder.Environment.IsDevelopment(); // текст исключения в grpc-message — только dev!
    o.MaxReceiveMessageSize = 4 * 1024 * 1024;                    // дефолт 4 MB
    o.MaxSendMessageSize = null;                                  // без лимита
});
builder.Services.AddGrpcReflection();
builder.Services.AddGrpcHealthChecks().AddCheck("db", () => HealthCheckResult.Healthy());
builder.Services.AddScoped<IRobotRepository, RobotRepository>();

var app = builder.Build();
app.MapGrpcService<RobotApiService>();
app.MapGrpcHealthChecksService();
if (app.Environment.IsDevelopment()) app.MapGrpcReflectionService();
app.Run();
```

```csharp
public sealed class RobotApiService(IRobotRepository repo, ILogger<RobotApiService> log)
    : RobotService.RobotServiceBase
{
    public override async Task<Robot> GetRobot(GetRobotRequest request, ServerCallContext context)
    {
        if (string.IsNullOrWhiteSpace(request.RobotId))
            throw new RpcException(new Status(StatusCode.InvalidArgument, "robot_id is required"));

        var entity = await repo.FindAsync(request.RobotId, context.CancellationToken)
            ?? throw new RpcException(new Status(StatusCode.NotFound, $"Robot '{request.RobotId}' not found"));

        context.ResponseTrailers.Add("x-served-by", Environment.MachineName);

        return new Robot
        {
            RobotId = entity.Id,
            Name = entity.Name ?? "",
            Status = entity.IsFaulted ? RobotStatus.Fault : RobotStatus.Idle,
            MaxSpeedCmS = entity.MaxSpeed,     // int? → Int32Value
            Tags = { entity.Tags }             // RepeatedField — через collection initializer
        };
    }
}
```

### Rich error model — валидация по полям

```csharp
var status = new Google.Rpc.Status
{
    Code = (int)Code.InvalidArgument,
    Message = "Validation failed",
    Details =
    {
        Any.Pack(new BadRequest
        {
            FieldViolations =
            {
                new BadRequest.Types.FieldViolation { Field = "robot_id", Description = "must match r[0-9]+" }
            }
        })
    }
};
throw status.ToRpcException();

// клиент
catch (RpcException ex) when (ex.GetRpcStatus()?.GetDetail<BadRequest>() is { } br)
{
    foreach (var v in br.FieldViolations) Console.WriteLine($"{v.Field}: {v.Description}");
}
```

Это аналог `ProblemDetails` с `errors` в REST.

### Клиент через DI

```xml
<PackageReference Include="Grpc.Net.ClientFactory" Version="2.*" />
```

```csharp
builder.Services
    .AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new Uri("https://localhost:5001"))
    .ConfigureChannel(c => c.MaxRetryAttempts = 3)
    .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { EnableMultipleHttp2Connections = true });

// использование — как typed HttpClient
public sealed class RobotCardQuery(RobotService.RobotServiceClient client)
{
    public async Task<Robot?> GetAsync(string id, CancellationToken ct)
    {
        try
        {
            return await client.GetRobotAsync(
                new GetRobotRequest { RobotId = id },
                deadline: DateTime.UtcNow.AddSeconds(2),   // урок 7: всегда!
                cancellationToken: ct);
        }
        catch (RpcException ex) when (ex.StatusCode == StatusCode.NotFound)
        {
            return null;
        }
    }
}
```

Получить заголовки/trailers ответа:

```csharp
using var call = client.GetRobotAsync(req);
var headers = await call.ResponseHeadersAsync;
var robot = await call.ResponseAsync;
var servedBy = call.GetTrailers().GetValue("x-served-by");
```

### Инструменты

```bash
grpcurl -plaintext localhost:5000 list
grpcurl -plaintext localhost:5000 describe fleet.v1.Robot
grpcurl -plaintext -d '{"robotId":"r7"}' localhost:5000 fleet.v1.RobotService/GetRobot
grpcurl -plaintext localhost:5000 grpc.health.v1.Health/Check
```

Также: Postman (gRPC request), `grpcui`, `dotnet-grpc` (`dotnet grpc add-file`, `add-url` — добавляет `<Protobuf>` в csproj).

## Грабли

> [!warning] `EnableDetailedErrors = true` в проде
> Текст исключения (SQL, пути, stack) уходит клиенту в `grpc-message`. Только для Development; в проде — маппинг исключений в interceptor (урок 8).

> [!warning] Необработанное исключение = `Unknown`
> Клиент получает `StatusCode.Unknown` без деталей и не может принять решение. Доменные ошибки → явные `RpcException`; остальное — interceptor → `Internal` + correlation id в trailers.

> [!warning] `new GrpcChannel` на каждый запрос
> Утечка сокетов и handshake на каждый вызов. Только `AddGrpcClient` или singleton channel.

> [!warning] Синхронный `client.GetRobot(...)`
> Блокирующая версия в ASP.NET Core = thread pool starvation. Всегда `...Async`.

> [!warning] 4 MB лимит
> Большой ответ → `ResourceExhausted: Received message exceeds the maximum configured message size`. Не поднимать лимит до 100 MB, а стримить или делить (урок 4).

> [!tip] .NET-аналогия
> `RobotServiceBase` ≈ контроллер, `MapGrpcService` ≈ `MapControllers`, `AddGrpcClient` ≈ typed `HttpClient` из `IHttpClientFactory`, `RpcException(StatusCode.NotFound)` ≈ `Results.NotFound()`, `BadRequest` detail ≈ `ValidationProblemDetails`.

## 💡 Архитектор-угол

- Зафиксируйте в гайдлайне **таблицу маппинга доменных ошибок → StatusCode**. Без неё каждый сервис изобретает свою, и retry-политики на клиентах становятся лотереей.
- Reflection в проде — компромисс: удобно для отладки, но раскрывает контракт. Обычно включают за auth или только во внутренних окружениях.
- Для внешних партнёров unary-gRPC почти всегда хуже REST (инструменты, кеширование, браузеры) — см. урок 17.

## Самопроверка

> [!question]- Робот в состоянии FAULT, оператор шлёт команду «ехать». Какой код?
> `FailedPrecondition` — запрос корректный, но система не в нужном состоянии; ретраить без изменения состояния бессмысленно.

> [!question]- Какой HTTP-статус у ответа с `grpc-status: 5 (NotFound)`?
> 200. Статус gRPC — в trailers.

> [!question]- Почему сервис можно инжектить со scoped `DbContext`?
> Экземпляр gRPC-сервиса создаётся на каждый вызов в DI scope запроса, как контроллер.

> [!question]- Чем `Unavailable` отличается от `Internal` для клиента?
> `Unavailable` — временная проблема, безопасно ретраить (если метод идемпотентен). `Internal` — баг/инвариант нарушен, повтор обычно не поможет.

## Задание

- [ ] Поднять `Fleet.Api` с `GetRobot` на in-memory репозитории (3 робота), reflection и health.
- [ ] Вызвать через grpcurl: успех, `NotFound`, `InvalidArgument` с `BadRequest` detail.
- [ ] Написать клиент-консоль через `AddGrpcClient` (Generic Host) и вывести trailer `x-served-by`.
- [ ] Записать в заметку свою таблицу «доменная ошибка → StatusCode» для Fleet.
