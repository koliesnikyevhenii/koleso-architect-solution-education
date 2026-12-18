[[07 — Deadlines и Cancellation|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — gRPC-Web]]

# Урок 8 — Interceptors

> [!summary] Коротко
> **Interceptor** — перехватчик gRPC-вызова, аналог middleware: видит **типизированные** сообщения, `ServerCallContext`/`CallOptions`, и может что-то сделать до, после или вместо вызова. Есть серверные (логирование, маппинг исключений, валидация, метрики) и клиентские (deadline по умолчанию, токены, correlation id). Базовый класс — `Grpc.Core.Interceptors.Interceptor`, четыре пары методов — по типу вызова.

## Цель

Написать набор interceptor'ов для Fleet: маппинг исключений → StatusCode, логирование с длительностью, валидация запросов, клиентские correlation id и deadline; понять, когда interceptor, а когда ASP.NET Core middleware.

## Термины

- **`Interceptor`** — базовый класс; переопределяешь нужные методы.
- **Server handlers**: `UnaryServerHandler`, `ClientStreamingServerHandler`, `ServerStreamingServerHandler`, `DuplexStreamingServerHandler`.
- **Client methods**: `AsyncUnaryCall`, `BlockingUnaryCall`, `AsyncClientStreamingCall`, `AsyncServerStreamingCall`, `AsyncDuplexStreamingCall`.
- **`continuation`** — «следующий» в цепочке (как `next` в middleware).
- **Metadata** — `context.RequestHeaders`, `ResponseTrailers` (сервер), `CallOptions.Headers` (клиент).

## Теория

### Interceptor vs middleware

```mermaid
flowchart LR
    REQ[HTTP/2 request] --> MW1[Middleware: Routing, Auth, CORS, gRPC-Web]
    MW1 --> EP[gRPC endpoint: десериализация]
    EP --> I1[Interceptor 1: Exceptions]
    I1 --> I2[Interceptor 2: Logging]
    I2 --> I3[Interceptor 3: Validation]
    I3 --> SVC[Service method]
```

| | Middleware | Interceptor |
|---|---|---|
| Видит | `HttpContext`, сырые байты | Типизированный `TRequest`, `ServerCallContext` |
| Работает для | Любых HTTP-запросов | Только gRPC |
| Стримы | Только как целый HTTP-запрос | Может обернуть reader/writer и видеть каждое сообщение |
| Клиентская сторона | `DelegatingHandler` (HTTP-уровень) | Client interceptor (gRPC-уровень) |
| Типичное | AuthN, CORS, gRPC-Web, rate limiting | Маппинг исключений, валидация, аудит, метрики по методам |

### Порядок

Серверные interceptor'ы выполняются в порядке регистрации (`o.Interceptors.Add` — первый = самый внешний). Глобальные — раньше сервис-специфичных (`AddServiceOptions<T>`). Для клиентских в `AddGrpcClient(...).AddInterceptor<T>()` — тоже в порядке добавления.

## Практика

### 1. Маппинг исключений (сервер)

```csharp
public sealed class ExceptionMappingInterceptor(ILogger<ExceptionMappingInterceptor> log) : Interceptor
{
    public override async Task<TResponse> UnaryServerHandler<TRequest, TResponse>(
        TRequest request, ServerCallContext context, UnaryServerMethod<TRequest, TResponse> continuation)
    {
        try { return await continuation(request, context); }
        catch (Exception ex) { throw Map(ex, context); }
    }

    public override async Task ServerStreamingServerHandler<TRequest, TResponse>(
        TRequest request, IServerStreamWriter<TResponse> responseStream,
        ServerCallContext context, ServerStreamingServerMethod<TRequest, TResponse> continuation)
    {
        try { await continuation(request, responseStream, context); }
        catch (Exception ex) { throw Map(ex, context); }
    }
    // ClientStreaming / Duplex — аналогично

    private RpcException Map(Exception ex, ServerCallContext ctx)
    {
        if (ex is RpcException rpc) return rpc;
        if (ex is OperationCanceledException && ctx.CancellationToken.IsCancellationRequested)
            return new RpcException(new Status(StatusCode.Cancelled, "Cancelled"));

        var correlationId = Activity.Current?.TraceId.ToString() ?? Guid.NewGuid().ToString("N");
        var status = ex switch
        {
            RobotNotFoundException e   => new Status(StatusCode.NotFound, e.Message),
            RobotFaultedException e    => new Status(StatusCode.FailedPrecondition, e.Message),
            DbUpdateConcurrencyException => new Status(StatusCode.Aborted, "Concurrent update, retry"),
            ValidationException e      => new Status(StatusCode.InvalidArgument, e.Message),
            _                          => new Status(StatusCode.Internal, $"Internal error, id={correlationId}")
        };
        if (status.StatusCode == StatusCode.Internal)
            log.LogError(ex, "Unhandled error in {Method}, id={Id}", ctx.Method, correlationId);

        var trailers = new Metadata { { "x-correlation-id", correlationId } };
        return new RpcException(status, trailers);
    }
}
```

### 2. Логирование с длительностью

```csharp
public sealed class LoggingInterceptor(ILogger<LoggingInterceptor> log) : Interceptor
{
    public override async Task<TResponse> UnaryServerHandler<TRequest, TResponse>(
        TRequest request, ServerCallContext context, UnaryServerMethod<TRequest, TResponse> continuation)
    {
        var sw = Stopwatch.StartNew();
        try
        {
            var resp = await continuation(request, context);
            log.LogInformation("gRPC {Method} OK in {Ms} ms", context.Method, sw.ElapsedMilliseconds);
            return resp;
        }
        catch (RpcException ex)
        {
            log.LogWarning("gRPC {Method} {Status} in {Ms} ms", context.Method, ex.StatusCode, sw.ElapsedMilliseconds);
            throw;
        }
    }
}
```

> [!note] Метрики и трейсы уже есть
> ASP.NET Core и `Grpc.Net.Client` публикуют `Activity` (OpenTelemetry tracing) и метрики (`Microsoft.AspNetCore.Hosting`, `Grpc.AspNetCore.Server`, `Grpc.Net.Client` meters). Свой interceptor для метрик нужен только для бизнес-измерений. См. [[Observability]].

### 3. Валидация (FluentValidation)

```csharp
public sealed class ValidationInterceptor(IServiceProvider sp) : Interceptor
{
    public override async Task<TResponse> UnaryServerHandler<TRequest, TResponse>(
        TRequest request, ServerCallContext context, UnaryServerMethod<TRequest, TResponse> continuation)
    {
        if (sp.GetService<IValidator<TRequest>>() is { } validator)
        {
            var result = await validator.ValidateAsync(request, context.CancellationToken);
            if (!result.IsValid)
                throw new RpcException(new Status(StatusCode.InvalidArgument,
                    string.Join("; ", result.Errors.Select(e => $"{e.PropertyName}: {e.ErrorMessage}"))));
        }
        return await continuation(request, context);
    }
}
```

### 4. Обёртка стрима — считать сообщения

```csharp
public override Task ServerStreamingServerHandler<TRequest, TResponse>(
    TRequest request, IServerStreamWriter<TResponse> responseStream,
    ServerCallContext context, ServerStreamingServerMethod<TRequest, TResponse> continuation)
    => continuation(request, new CountingWriter<TResponse>(responseStream, metrics, context.Method), context);

sealed class CountingWriter<T>(IServerStreamWriter<T> inner, FleetMetrics m, string method) : IServerStreamWriter<T>
{
    public WriteOptions? WriteOptions { get => inner.WriteOptions; set => inner.WriteOptions = value; }
    public Task WriteAsync(T message) { m.StreamMessageSent(method); return inner.WriteAsync(message); }
    public Task WriteAsync(T message, CancellationToken ct) { m.StreamMessageSent(method); return inner.WriteAsync(message, ct); }
}
```

### Регистрация на сервере

```csharp
builder.Services.AddGrpc(o =>
{
    o.Interceptors.Add<ExceptionMappingInterceptor>(); // внешний — ловит всё ниже
    o.Interceptors.Add<LoggingInterceptor>();
    o.Interceptors.Add<ValidationInterceptor>();
});
// только для одного сервиса
builder.Services.AddGrpc().AddServiceOptions<RobotApiService>(o => o.Interceptors.Add<AuditInterceptor>());
```

Interceptor'ы по умолчанию создаются из DI с **per-call** временем жизни (можно инжектить scoped-зависимости); можно зарегистрировать как singleton для производительности.

### Клиентский interceptor: correlation id

```csharp
public sealed class CorrelationClientInterceptor : Interceptor
{
    public override AsyncUnaryCall<TResp> AsyncUnaryCall<TReq, TResp>(
        TReq request, ClientInterceptorContext<TReq, TResp> context,
        AsyncUnaryCallContinuation<TReq, TResp> continuation)
    {
        var headers = context.Options.Headers ?? new Metadata();
        if (Activity.Current is { } a) headers.Add("x-correlation-id", a.TraceId.ToString());
        var options = context.Options.WithHeaders(headers);
        return continuation(request, new ClientInterceptorContext<TReq, TResp>(context.Method, context.Host, options));
    }
}

builder.Services.AddSingleton<CorrelationClientInterceptor>();
builder.Services.AddGrpcClient<RobotService.RobotServiceClient>(...)
    .AddInterceptor<CorrelationClientInterceptor>();
```

> [!tip] W3C `traceparent` уже пробрасывается
> `Grpc.Net.Client` + ASP.NET Core автоматически передают `traceparent` через `HttpClient`-диагностику. Свой correlation id нужен для бизнес-логов/поддержки, не для трейсинга.

## Грабли

> [!warning] Переопределили только Unary
> Исключения в стримах уходят клиенту как `Unknown`. Маппинг исключений — во **всех четырёх** server handlers.

> [!warning] Логирование тела сообщений
> `log.LogInformation("{Req}", request)` — PII, токены, мегабайты в логах. Логировать метод, статус, длительность, id, а не payload.

> [!warning] Await в обёртке стрима
> `ServerStreamingServerHandler` без `await` в `try` не поймает исключение — оно произойдёт позже. Всегда `await continuation(...)` внутри `try`.

> [!warning] Auth в interceptor'е
> Работает, но гораздо проще и надёжнее стандартные `[Authorize]` + authentication middleware (урок 11). Interceptor — для дополнительной проверки (например, что `robot_id` в сообщении совпадает с claim).

> [!tip] .NET-аналогия
> Server interceptor ≈ MVC `IAsyncActionFilter` (типизированный аргумент действия), client interceptor ≈ `DelegatingHandler`, но на уровне сообщений, а не HTTP.

## 💡 Архитектор-угол

- Interceptor'ы — место для **платформенных** соглашений: маппинг ошибок, обязательный deadline, correlation id, аудит. Оформить как общий NuGet «Company.Grpc.Defaults» — одна строка `AddCompanyGrpc()` в каждом сервисе.
- Cross-cutting по HTTP (rate limiting, CORS, auth) оставлять в middleware — так он работает одинаково для REST, gRPC и SignalR.
- Не превращайте interceptor'ы в «скрытую бизнес-логику»: если поведение важно для домена — оно в сервисе.

## Самопроверка

> [!question]- Почему маппинг исключений регистрируют первым?
> Первый зарегистрированный — самый внешний; он оборачивает остальные и ловит исключения из всех внутренних interceptor'ов и сервиса.

> [!question]- Чем interceptor удобнее middleware для валидации?
> Он видит уже десериализованный типизированный `TRequest`, а middleware — только байты HTTP-тела.

> [!question]- Как посчитать количество сообщений в server stream без изменения сервиса?
> Обернуть `IServerStreamWriter<T>` в декоратор внутри `ServerStreamingServerHandler`.

> [!question]- Что вернётся клиенту при необработанном `NullReferenceException` без interceptor'а и с ним?
> Без — `Unknown` (детали только при `EnableDetailedErrors`). С ним — `Internal` + `x-correlation-id` в trailers, ошибка залогирована.

## Задание

- [ ] Добавить в Fleet `ExceptionMappingInterceptor` (все 4 handler'а), `LoggingInterceptor`, `ValidationInterceptor`.
- [ ] Валидатор для `TeleopCommand` (`left/right ∈ [-100; 100]`), проверить через grpcurl.
- [ ] Клиентские `CorrelationClientInterceptor` + `DefaultDeadlineInterceptor` из урока 7 в `Fleet.Dashboard`.
- [ ] Включить OpenTelemetry (console exporter) и найти спаны gRPC клиента и сервера с одним TraceId.
