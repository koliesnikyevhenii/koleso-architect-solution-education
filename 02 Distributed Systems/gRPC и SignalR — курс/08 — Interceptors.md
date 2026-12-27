[[07 — Deadlines и Cancellation|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — gRPC-Web]]

# Урок 8 — Interceptors

> [!summary] Коротко
> За семь уроков в `Fleet.Api` накопилось много одинакового кода: в каждом методе свой `try/catch`, своё логирование, своя проверка входных данных. Этот урок о том, **как вынести общее поведение из методов в одно место**.
>
> Такое место в gRPC называется **interceptor** — перехватчик вызова. Он стоит между сетью и твоим методом, как вахтёр на входе в здание: видит каждого входящего, может записать его в журнал, проверить пропуск или развернуть. В отличие от ASP.NET Core middleware, interceptor видит не сырые байты, а уже **типизированное сообщение** (`GetRobotRequest`, `TeleopCommand`) и `ServerCallContext`.
>
> Interceptor'ы бывают **серверные** (маппинг исключений в статусы, логирование, валидация, метрики) и **клиентские** (deadline по умолчанию из урока 7, correlation id, токены). Базовый класс — `Grpc.Core.Interceptors.Interceptor`. В нём по паре методов на каждый тип вызова, и главная ловушка урока — переопределить только unary и забыть про стримы.
>
> Правило урока: в interceptor'ы выносят **платформенные соглашения**, а не бизнес-логику.

## Цель

После урока ты сможешь:

1. Объяснить, чем interceptor отличается от middleware, и выбрать между ними для конкретной задачи.
2. Написать серверный interceptor, который превращает исключения во все четыре типа вызовов в правильные gRPC-статусы.
3. Добавить логирование с длительностью и валидацию входных сообщений — включая сообщения внутри стрима.
4. Обернуть stream writer или reader, чтобы считать или проверять каждое сообщение.
5. Написать клиентский interceptor для correlation id и подключить deadline по умолчанию из урока 7.
6. Правильно задать порядок interceptor'ов и понимать, кто кого оборачивает.

## Где мы в курсе и зачем этот урок

Что уже есть в Fleet:

- **Уроки 3–6.** Четыре типа вызовов: `GetRobot` (unary), `WatchTelemetry` (server streaming), `UploadTelemetry` (client streaming), `Teleop` (bidirectional).
- **Урок 7.** Deadline на каждом вызове и `DefaultDeadlineInterceptor` — первый interceptor, который мы написали, пока не разбираясь, как он устроен.

Проблема видна, если открыть `RobotApiService` целиком:

- в каждом методе одинаковый `try/catch`, который превращает `RobotNotFoundException` в `NotFound`, и где-то его забыли — там клиент получает непонятный `Unknown`;
- логирование «метод, статус, длительность» скопировано пять раз и в двух местах пишет тело сообщения с координатами роботов;
- проверка «скорость мотора от −100 до 100» есть в `Teleop`, но её нет в новом методе `SetSpeedLimit`.

Каждое из этих правил касается **всех** методов. Пока оно живёт в каждом методе, его обязательно где-нибудь забудут. Interceptor делает правило частью платформы.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| `ExceptionMappingInterceptor` | Урок 11: ошибки авторизации и `PermissionDenied`; урок 18: клиенты понимают причину отказа |
| `LoggingInterceptor` + correlation id | Урок 13: логи и трейсы в Kubernetes; урок 18: поиск ошибки по `x-correlation-id` |
| `ValidationInterceptor` (включая стримы) | Урок 12: валидация новых полей при эволюции контракта |
| Клиентские `CorrelationClientInterceptor` + `DefaultDeadlineInterceptor` | Урок 9: те же interceptor'ы в Blazor-клиенте через gRPC-Web; урок 10: рядом с retry policy |
| Общий пакет «Fleet.Grpc.Defaults» | Урок 13: каждый сервис в кластере подключает одинаковый набор одной строкой |

## Термины

Каждый термин — с примером из Fleet.

- **Interceptor** — класс-наследник `Grpc.Core.Interceptors.Interceptor`. Переопределяешь только нужные методы. Пример: `LoggingInterceptor` переопределяет `UnaryServerHandler` и пишет в лог метод, статус и длительность каждого `GetRobot`.
- **Server handlers** — четыре серверных метода, по одному на тип вызова: `UnaryServerHandler` (`GetRobot`), `ClientStreamingServerHandler` (`UploadTelemetry`), `ServerStreamingServerHandler` (`WatchTelemetry`), `DuplexStreamingServerHandler` (`Teleop`).
- **Client methods** — клиентские методы: `AsyncUnaryCall`, `BlockingUnaryCall` (синхронный unary), `AsyncClientStreamingCall`, `AsyncServerStreamingCall`, `AsyncDuplexStreamingCall`. Пример: `DefaultDeadlineInterceptor` из урока 7 переопределяет `AsyncUnaryCall`.
- **`continuation`** — «следующий» в цепочке: следующий interceptor или сам метод сервиса. То же, что `next` в middleware. Не вызвал `continuation` — вызов до сервиса не дошёл.
- **Metadata** — заголовки gRPC-вызова. На сервере — `context.RequestHeaders` (пришли от клиента) и `context.ResponseTrailers` (уйдут клиенту в конце). На клиенте — `CallOptions.Headers`. Пример: `x-correlation-id` в trailers ответа, чтобы поддержка нашла ошибку в логах.
- **Trailers** — заголовки, которые приходят **после** тела ответа. В них gRPC передаёт статус вызова (урок 2). Поэтому correlation id ошибки кладут именно туда.
- **Декоратор stream writer / reader** — обёртка вокруг `IServerStreamWriter<T>` или `IAsyncStreamReader<T>`, которая видит каждое сообщение стрима. Пример: `CountingWriter` считает, сколько сообщений телеметрии ушло операторам.
- **Middleware** — компонент конвейера ASP.NET Core. Видит `HttpContext` и сырые байты, работает для любых HTTP-запросов: REST, gRPC, SignalR. Пример: authentication middleware проверяет токен оператора.

## Теория

### 1. История: три сообщения в чате поддержки за одну смену

Вечерняя смена, Fleet работает. В чат поддержки приходят три сообщения.

**Первое.** «Карточка робота R-42 показывает "Unknown error". Что это?» Разработчик смотрит: робота R-42 удалили из базы, сервис бросил `RobotNotFoundException`. В `GetRobot` исключение превращается в `NotFound`, а в новом методе `GetRobotHistory`, откуда открылась карточка, этот `try/catch` забыли. Без обработки gRPC отдаёт клиенту `StatusCode.Unknown` — и ни Dashboard, ни оператор не понимают, что робота просто нет.

**Второе.** «У оператора упал `WatchTelemetry`, в логах ничего». В стриме случился `NullReferenceException`. Логирование есть только в unary-методах — про стримы никто не подумал. Ошибка ушла клиенту как `Unknown` и нигде не записана.

**Третье, самое неприятное.** В новой версии пульта оператора ошибка округления: при резком повороте пульт шлёт `left = 250` вместо `100`. Проверка диапазона была в `Teleop` в одной ветке кода, а в новой ветке её нет. Робот получил команду вне допустимого диапазона, контроллер моторов ушёл в защиту, робот встал посреди проезда.

У всех трёх проблем одна причина: правило, которое касается **всех** вызовов, жило внутри отдельных методов. Его надо вынести туда, где его нельзя забыть.

### 2. Аналогия: вахтёр и ресепшен

В офисном здании десятки кабинетов. Можно поручить каждому кабинету самому проверять пропуска, записывать посетителей в журнал и объяснять, куда идти, если нужного сотрудника нет. Через месяц половина кабинетов будет делать это по-своему, а часть вообще перестанет.

Поэтому на входе стоит **ресепшен**: проверяет пропуск, записывает время входа и выхода, а если человек ищет несуществующий кабинет — вежливо объясняет это, а не отправляет бродить по этажам. Кабинеты занимаются своей работой.

Interceptor — это ресепшен gRPC-сервиса. Методы сервиса (кабинеты) занимаются бизнес-логикой, а interceptor на входе делает общее для всех: журнал, проверку, перевод «внутренних» ошибок на понятный клиенту язык статусов.

Важное отличие от охранника на улице (middleware): ресепшен видит не просто «кто-то вошёл в дверь», а **с какой бумагой** человек пришёл. Interceptor видит уже разобранное сообщение `TeleopCommand` с полями `left` и `right`, а middleware — только поток байтов HTTP-тела.

### 3. Interceptor или middleware: где что живёт

Запрос к `Fleet.Api` проходит два слоя. Сначала ASP.NET Core middleware: маршрутизация, аутентификация, CORS, gRPC-Web (урок 9). Потом gRPC-эндпоинт десериализует protobuf в типизированное сообщение, и начинается цепочка interceptor'ов, на конце которой — метод сервиса.

```mermaid
flowchart LR
    REQ[HTTP/2 request] --> MW1[Middleware: Routing, Auth, CORS, gRPC-Web]
    MW1 --> EP[gRPC endpoint: десериализация]
    EP --> I1[Interceptor 1: Exceptions]
    I1 --> I2[Interceptor 2: Logging]
    I2 --> I3[Interceptor 3: Validation]
    I3 --> SVC[Service method]
```

Отсюда простое правило выбора:

- если поведение одинаково для **любых HTTP-запросов** (REST, gRPC, SignalR) — это middleware: аутентификация, CORS, rate limiting;
- если поведению нужно **типизированное сообщение** или gRPC-статус — это interceptor: маппинг исключений в `StatusCode`, валидация полей, метрики по gRPC-методам;
- если нужно видеть **каждое сообщение стрима** — только interceptor: middleware видит стрим как один длинный HTTP-запрос.

Теперь таблица читается как сводка этих правил. Колонка «Видит» — что доступно коду, «Работает для» — какие запросы проходят через этот слой, «Стримы» — насколько подробно виден стрим.

| | Middleware | Interceptor |
|---|---|---|
| Видит | `HttpContext`, сырые байты | Типизированный `TRequest`, `ServerCallContext` |
| Работает для | Любых HTTP-запросов | Только gRPC |
| Стримы | Только как целый HTTP-запрос | Может обернуть reader/writer и видеть каждое сообщение |
| Клиентская сторона | `DelegatingHandler` (HTTP-уровень) | Client interceptor (gRPC-уровень) |
| Типичное | AuthN, CORS, gRPC-Web, rate limiting | Маппинг исключений, валидация, аудит, метрики по методам |

Клиентская строка важна для связи с курсом [[Resilient HTTP Communication в .NET — курс/05 — IHttpClientFactory глубоко|Resilient HTTP]]: gRPC-клиент .NET работает поверх того же `HttpClient`, поэтому у него есть оба уровня. `DelegatingHandler` видит HTTP-запрос (заголовки, байты), client interceptor — gRPC-вызов (метод, сообщение, `CallOptions`).

### 4. Четыре пары методов: почему нельзя переопределить только unary

У базового класса `Interceptor` отдельный метод на каждый тип вызова. Это не формальность: у каждого типа своя «форма». У unary есть одно сообщение на входе и одно на выходе. У server streaming — одно на входе и `IServerStreamWriter` на выходе. У bidi — `IAsyncStreamReader` и `IServerStreamWriter`, которые живут столько, сколько сессия.

Если переопределить только `UnaryServerHandler`, стримы пройдут **мимо** interceptor'а. Именно это случилось во второй истории: логирование и маппинг исключений были только для unary, и `NullReferenceException` в `WatchTelemetry` ушёл клиенту как `Unknown` без единой строки в логе.

| Тип вызова | Серверный метод | Клиентский метод | Пример во Fleet |
|---|---|---|---|
| Unary | `UnaryServerHandler` | `AsyncUnaryCall`, `BlockingUnaryCall` | `GetRobot` |
| Server streaming | `ServerStreamingServerHandler` | `AsyncServerStreamingCall` | `WatchTelemetry` |
| Client streaming | `ClientStreamingServerHandler` | `AsyncClientStreamingCall` | `UploadTelemetry` |
| Bidirectional | `DuplexStreamingServerHandler` | `AsyncDuplexStreamingCall` | `Teleop` |

Для платформенных interceptor'ов (исключения, логирование) правило простое: **все четыре серверных метода**. Для узких (валидация конкретного сообщения) — те, где это сообщение встречается.

### 5. Порядок: кто кого оборачивает

Interceptor'ы вкладываются друг в друга как матрёшки. Первый зарегистрированный — **самый внешний**: он получает вызов первым, а ответ или исключение — последним. Поэтому порядок регистрации — это решение, а не случайность.

Серверные interceptor'ы выполняются в порядке регистрации (`o.Interceptors.Add` — первый = самый внешний). Глобальные — раньше сервис-специфичных (`AddServiceOptions<T>`). Для клиентских в `AddGrpcClient(...).AddInterceptor<T>()` — тоже в порядке добавления.

Для Fleet порядок такой:

1. **`ExceptionMappingInterceptor`** — снаружи. Он должен поймать исключения **отовсюду**: из сервиса, из валидации, из логирования. Если поставить его внутри, исключение из внешних interceptor'ов уйдёт клиенту как `Unknown`.
2. **`LoggingInterceptor`** — внутри маппинга. Он видит «сырое» исключение раньше, чем оно станет статусом, поэтому должен логировать **любое** исключение, а не только `RpcException` (это ошибка исходной версии кода, исправлена в Практике).
3. **`ValidationInterceptor`** — ближе всего к сервису. Неправильное сообщение отсекается до бизнес-логики, но попадает и в лог, и в маппинг.

### 6. Чего в interceptor быть не должно

Interceptor легко превратить в «скрытую бизнес-логику»: «а давайте в interceptor'е проверим, что робот не на зарядке, прежде чем принимать миссию». Это плохая идея. Тот, кто читает `CreateMission`, не увидит этого правила, а при отладке будет гадать, почему вызов отклонён.

Граница простая: interceptor знает **про вызовы** (метод, статус, время, заголовки, форма сообщения), а не **про домен** (зарядка, миссии, зоны склада). Правило «скорость от −100 до 100» — на границе: это валидация формы сообщения, её можно держать в валидаторе и подключать через interceptor. Правило «нельзя дать миссию роботу на зарядке» — доменное, оно в сервисе.

## Практика

Соберём набор interceptor'ов для Fleet: маппинг исключений → логирование → валидация (включая стрим `Teleop`) → метрики стрима → регистрация → клиентские interceptor'ы.

### Шаг 1. Маппинг исключений (сервер, все четыре типа вызовов)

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

    public override async Task<TResponse> ClientStreamingServerHandler<TRequest, TResponse>(
        IAsyncStreamReader<TRequest> requestStream, ServerCallContext context,
        ClientStreamingServerMethod<TRequest, TResponse> continuation)
    {
        try { return await continuation(requestStream, context); }
        catch (Exception ex) { throw Map(ex, context); }
    }

    public override async Task DuplexStreamingServerHandler<TRequest, TResponse>(
        IAsyncStreamReader<TRequest> requestStream, IServerStreamWriter<TResponse> responseStream,
        ServerCallContext context, DuplexStreamingServerMethod<TRequest, TResponse> continuation)
    {
        try { await continuation(requestStream, responseStream, context); }
        catch (Exception ex) { throw Map(ex, context); }
    }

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

**Что заметить:**

- **Все четыре handler'а.** В исходной версии урока стримы были отмечены «аналогично»; здесь они написаны полностью, потому что именно их и забывают (вторая история).
- **Таблица «исключение → статус» — это контракт с клиентом.** `NotFound` — робота нет, показать «не найден». `FailedPrecondition` — робот в аварии, повторять бессмысленно. `Aborted` — конкурентное обновление, можно повторить. `InvalidArgument` — ошибка клиента, повторять бессмысленно. `Internal` — наша ошибка. Урок 10 опирается на эту таблицу: retry policy повторяет только «временные» статусы.
- **Детали `Internal` не уходят клиенту.** Клиент видит только «Internal error, id=…», а стек и сообщение исключения — в логе сервера. Так не утекают внутренности (имена таблиц, пути, SQL), а поддержка находит ошибку по `x-correlation-id`.
- **`Cancelled` отделён от ошибок.** Если клиент ушёл (урок 7) и сервис бросил `OperationCanceledException`, это не авария, и в лог ошибок она не попадает.
- `await` стоит **внутри** `try` во всех четырёх методах. Без него исключение произойдёт позже, когда `try` уже закончится (грабли «Await в обёртке стрима»).

### Шаг 2. Логирование с длительностью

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
        catch (Exception ex)
        {
            // Внутри ExceptionMappingInterceptor сюда приходят «сырые» исключения — статус им назначит внешний interceptor
            log.LogWarning("gRPC {Method} failed with {Exception} in {Ms} ms",
                context.Method, ex.GetType().Name, sw.ElapsedMilliseconds);
            throw;
        }
    }

    public override async Task ServerStreamingServerHandler<TRequest, TResponse>(
        TRequest request, IServerStreamWriter<TResponse> responseStream,
        ServerCallContext context, ServerStreamingServerMethod<TRequest, TResponse> continuation)
    {
        var sw = Stopwatch.StartNew();
        try
        {
            await continuation(request, responseStream, context);
            log.LogInformation("gRPC stream {Method} completed in {Ms} ms", context.Method, sw.ElapsedMilliseconds);
        }
        catch (Exception ex)
        {
            log.LogWarning("gRPC stream {Method} ended with {Exception} after {Ms} ms",
                context.Method, ex.GetType().Name, sw.ElapsedMilliseconds);
            throw;
        }
    }
    // ClientStreaming / Duplex — по тому же образцу (задание 1)
}
```

> [!note] Метрики и трейсы уже есть
> ASP.NET Core и `Grpc.Net.Client` публикуют `Activity` (OpenTelemetry tracing) и метрики (`Microsoft.AspNetCore.Hosting`, `Grpc.AspNetCore.Server`, `Grpc.Net.Client` meters). Свой interceptor для метрик нужен только для бизнес-измерений. См. [[Observability]].

**Что заметить:**

- **Исправлена ошибка исходной версии.** Там ловился только `RpcException`. Но `LoggingInterceptor` стоит **внутри** маппинга (раздел 5): `RobotNotFoundException` и `NullReferenceException` приходят к нему ещё «сырыми», и в логе их не было бы. Второй `catch` закрывает эту дыру.
- **Логируется метод, статус и длительность — но не тело сообщения.** В `TeleopCommand` и телеметрии есть координаты роботов, в других сообщениях могут быть данные операторов. Тело в логе — это утечка данных и мегабайты мусора (грабли «Логирование тела сообщений»).
- **Для стрима длительность — это длительность сессии.** `WatchTelemetry` может длиться часами, поэтому в логе «completed in 7 200 000 ms» нормален. Это не латентность, а время жизни подписки.

### Шаг 3. Валидация (FluentValidation) — для unary и для каждого сообщения стрима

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

    // Bidi (Teleop): проверяем КАЖДУЮ команду, а не только первую
    public override Task DuplexStreamingServerHandler<TRequest, TResponse>(
        IAsyncStreamReader<TRequest> requestStream, IServerStreamWriter<TResponse> responseStream,
        ServerCallContext context, DuplexStreamingServerMethod<TRequest, TResponse> continuation)
        => sp.GetService<IValidator<TRequest>>() is { } validator
            ? continuation(new ValidatingReader<TRequest>(requestStream, validator), responseStream, context)
            : continuation(requestStream, responseStream, context);
}

sealed class ValidatingReader<T>(IAsyncStreamReader<T> inner, IValidator<T> validator) : IAsyncStreamReader<T>
{
    public T Current => inner.Current;

    public async Task<bool> MoveNext(CancellationToken ct)
    {
        if (!await inner.MoveNext(ct)) return false;
        var result = await validator.ValidateAsync(inner.Current, ct);
        if (!result.IsValid)
            throw new RpcException(new Status(StatusCode.InvalidArgument,
                string.Join("; ", result.Errors.Select(e => $"{e.PropertyName}: {e.ErrorMessage}"))));
        return true;
    }
}
```

Валидатор команды телеуправления:

```csharp
public sealed class TeleopCommandValidator : AbstractValidator<TeleopCommand>
{
    public TeleopCommandValidator()
    {
        RuleFor(c => c.Left).InclusiveBetween(-100, 100);
        RuleFor(c => c.Right).InclusiveBetween(-100, 100);
        RuleFor(c => c.Seq).GreaterThanOrEqualTo(0);
    }
}

builder.Services.AddSingleton<IValidator<TeleopCommand>, TeleopCommandValidator>();
```

**Что заметить:**

- **Исправлена ошибка исходного задания.** Там предлагалось проверить валидатор `TeleopCommand` через interceptor, у которого был только `UnaryServerHandler`. Но `Teleop` — bidi-стрим, и такой interceptor его просто не видел бы. Декоратор `ValidatingReader` проверяет каждую команду в момент чтения — ровно то, что спасло бы робота из третьей истории.
- **Что происходит при неверной команде.** `MoveNext` бросает `RpcException(InvalidArgument)`, метод `Teleop` выходит из цикла, срабатывает его `finally` — **моторы останавливаются** (урок 6). Для управления роботом это правильное поведение: пульт шлёт мусор — сессию надо закрыть и разбираться, а не пропускать «плохие» команды молча.
- Валидаторы ищутся в DI по типу сообщения. Нет валидатора — нет проверки, и interceptor ничего не тормозит.
- Interceptor получает scoped `IServiceProvider` вызова, потому что по умолчанию создаётся на каждый вызов (шаг 5). Если зарегистрировать его как singleton, scoped-валидаторы из него получить нельзя.

### Шаг 4. Обёртка стрима — считать сообщения

```csharp
public sealed class StreamMetricsInterceptor(FleetMetrics metrics) : Interceptor
{
    public override Task ServerStreamingServerHandler<TRequest, TResponse>(
        TRequest request, IServerStreamWriter<TResponse> responseStream,
        ServerCallContext context, ServerStreamingServerMethod<TRequest, TResponse> continuation)
        => continuation(request, new CountingWriter<TResponse>(responseStream, metrics, context.Method), context);
}

sealed class CountingWriter<T>(IServerStreamWriter<T> inner, FleetMetrics m, string method) : IServerStreamWriter<T>
{
    public WriteOptions? WriteOptions { get => inner.WriteOptions; set => inner.WriteOptions = value; }
    public Task WriteAsync(T message) { m.StreamMessageSent(method); return inner.WriteAsync(message); }
    public Task WriteAsync(T message, CancellationToken ct) { m.StreamMessageSent(method); return inner.WriteAsync(message, ct); }
}

public sealed class FleetMetrics
{
    private readonly Counter<long> _sent;
    public FleetMetrics(IMeterFactory meters) =>
        _sent = meters.Create("Fleet.Api").CreateCounter<long>("fleet.stream.messages_sent");
    public void StreamMessageSent(string method) => _sent.Add(1, new KeyValuePair<string, object?>("method", method));
}
```

**Что заметить:**

- Сервис `WatchTelemetry` не меняется: он пишет в `responseStream`, не зная, что это обёртка. Так считают бизнес-метрику «сколько сообщений телеметрии ушло операторам» — при 100 роботах и 5 Гц ожидается порядка 500 сообщений в секунду на всех подписчиков робота.
- В исходной версии `metrics` появлялся в коде «из воздуха»; здесь показан interceptor целиком и класс `FleetMetrics` на `IMeterFactory`.
- ⚠️ Перегрузка `WriteAsync(T, CancellationToken)` есть в новых версиях `Grpc.Core.Api`; в старых её нет — тогда вторая строка не нужна.

### Шаг 5. Регистрация на сервере

```csharp
builder.Services.AddGrpc(o =>
{
    o.Interceptors.Add<ExceptionMappingInterceptor>(); // внешний — ловит всё ниже
    o.Interceptors.Add<LoggingInterceptor>();
    o.Interceptors.Add<ValidationInterceptor>();
    o.Interceptors.Add<StreamMetricsInterceptor>();
});
builder.Services.AddSingleton<FleetMetrics>();
// только для одного сервиса
builder.Services.AddGrpc().AddServiceOptions<RobotApiService>(o => o.Interceptors.Add<AuditInterceptor>());
```

Interceptor'ы по умолчанию создаются из DI с **per-call** временем жизни (можно инжектить scoped-зависимости); можно зарегистрировать как singleton для производительности.

`AuditInterceptor` — пример сервис-специфичного interceptor'а: записать, кто из операторов вызвал управляющие методы `RobotApiService`.

```csharp
public sealed class AuditInterceptor(ILogger<AuditInterceptor> log) : Interceptor
{
    private static readonly HashSet<string> Audited = ["/fleet.v1.RobotService/CreateMission", "/fleet.v1.RobotService/Teleop"];

    public override Task<TResponse> UnaryServerHandler<TRequest, TResponse>(
        TRequest request, ServerCallContext context, UnaryServerMethod<TRequest, TResponse> continuation)
    {
        if (Audited.Contains(context.Method))
            log.LogInformation("AUDIT {Operator} called {Method}",
                context.GetHttpContext().User.Identity?.Name ?? "anonymous", context.Method);
        return continuation(request, context);
    }
    // Teleop — bidi: аналогичная запись в DuplexStreamingServerHandler при открытии сессии
}
```

**Что заметить:**

- Порядок регистрации — из раздела 5: маппинг снаружи, валидация ближе к сервису.
- Глобальные interceptor'ы выполняются раньше сервис-специфичных, поэтому `AuditInterceptor` видит вызов уже после логирования и валидации.
- В аудит пишется **кто** и **что** вызвал, но не содержимое команды. Имя оператора берётся из аутентификации (урок 11), а не из поля сообщения, которое клиент может подделать.

### Шаг 6. Клиентские interceptor'ы: correlation id и deadline по умолчанию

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
builder.Services.AddSingleton(new DefaultDeadlineInterceptor(TimeSpan.FromSeconds(1)));   // из урока 7
builder.Services.AddGrpcClient<RobotService.RobotServiceClient>(o => o.Address = new Uri("https://fleet-api"))
    .AddInterceptor<CorrelationClientInterceptor>()
    .AddInterceptor<DefaultDeadlineInterceptor>();
```

> [!tip] W3C `traceparent` уже пробрасывается
> `Grpc.Net.Client` + ASP.NET Core автоматически передают `traceparent` через `HttpClient`-диагностику. Свой correlation id нужен для бизнес-логов/поддержки, не для трейсинга.

**Что заметить:**

- **Тот же `DefaultDeadlineInterceptor`, что в уроке 7.** Теперь видно, что это обычный клиентский interceptor: переопределяет `AsyncUnaryCall` и меняет `CallOptions`.
- **Correlation id совпадает с TraceId.** Оператор присылает в поддержку id из сообщения об ошибке (`x-correlation-id` из шага 1), и по нему находятся и логи Dashboard, и логи `Fleet.Api`, и трейс в OpenTelemetry.
- Как и у deadline-interceptor'а, здесь переопределён только unary. Для подписок и `Teleop` correlation id тоже полезен — дополни `AsyncServerStreamingCall` и `AsyncDuplexStreamingCall` по тому же образцу (задание 3).

## Грабли

> [!warning] Переопределили только Unary
> **Симптом:** ошибки в `WatchTelemetry` и `Teleop` приходят клиенту как `Unknown` и не видны в логах. **Почему:** исключения в стримах проходят мимо interceptor'а, у которого есть только `UnaryServerHandler`. **Что делать:** маппинг исключений и логирование — во **всех четырёх** server handlers (шаг 1).

> [!warning] Логирование тела сообщений
> **Симптом:** в логах координаты роботов, данные операторов, токены и мегабайты телеметрии. **Почему:** `log.LogInformation("{Req}", request)` пишет всё содержимое сообщения. **Что делать:** логировать метод, статус, длительность, id — а не payload.

> [!warning] Await в обёртке стрима
> **Симптом:** `try/catch` в interceptor'е есть, но исключение из стрима всё равно уходит клиенту как `Unknown`. **Почему:** `ServerStreamingServerHandler` без `await` в `try` не поймает исключение — оно произойдёт позже, когда `try` уже закончится. **Что делать:** всегда `await continuation(...)` внутри `try`.

> [!warning] Логирующий interceptor ловит только `RpcException`
> **Симптом:** в логе есть только «красивые» ошибки, а `NullReferenceException` и доменные исключения не видны. **Почему:** логирование стоит внутри маппинга и видит исключения до того, как они стали `RpcException`. **Что делать:** второй `catch (Exception)` или перенос логирования наружу маппинга — главное, осознанно (раздел 5).

> [!warning] Валидация только для unary
> **Симптом:** валидатор `TeleopCommand` зарегистрирован, а команды вне диапазона доходят до робота. **Почему:** interceptor проверяет только unary-запросы, а `Teleop` — bidi. **Что делать:** декоратор reader'а, проверяющий каждое сообщение (шаг 3).

> [!warning] Auth в interceptor'е
> **Симптом:** самописная проверка токена в interceptor'е, которая по-разному работает для gRPC и SignalR. **Почему:** работает, но гораздо проще и надёжнее стандартные `[Authorize]` + authentication middleware (урок 11). **Что делать:** interceptor — для дополнительной проверки (например, что `robot_id` в сообщении совпадает с claim).

> [!warning] Бизнес-правило спрятано в interceptor
> **Симптом:** `CreateMission` отклоняется «непонятно почему», а в коде сервиса такой проверки нет. **Почему:** кто-то положил доменное правило («робот на зарядке») в interceptor. **Что делать:** в interceptor — только правила про вызовы; доменные — в сервисе (раздел 6).

> [!tip] .NET-аналогия
> Server interceptor ≈ MVC `IAsyncActionFilter` (типизированный аргумент действия), client interceptor ≈ `DelegatingHandler`, но на уровне сообщений, а не HTTP.

## 💡 Архитектор-угол

- **Interceptor'ы — место для платформенных соглашений:** маппинг ошибок, обязательный deadline, correlation id, аудит. Оформить как общий NuGet «Company.Grpc.Defaults» (во Fleet — «Fleet.Grpc.Defaults») — одна строка `AddCompanyGrpc()` в каждом сервисе. Так новый сервис получает правильное поведение по умолчанию, а не после первого инцидента.
- **Таблица «исключение → статус» — часть контракта API.** Клиенты строят на ней поведение: что повторять, что показывать пользователю. Её стоит записать в документацию сервиса рядом с `.proto`, а изменение маппинга рассматривать как изменение контракта.
- **Cross-cutting по HTTP оставлять в middleware** (rate limiting, CORS, auth) — так он работает одинаково для REST, gRPC и SignalR.
- **Не превращайте interceptor'ы в «скрытую бизнес-логику»:** если поведение важно для домена — оно в сервисе.
- **Interceptor'ы передают решения команде и AI-агентам.** Правило в interceptor'е выполняется автоматически, а правило в wiki — только если его прочитали. Для валидации команд роботов это особенно важно: ошибку в пульте должна ловить платформа, а не внимательность ревьюера.

## Самопроверка

> [!question]- Почему маппинг исключений регистрируют первым?
> Первый зарегистрированный — самый внешний; он оборачивает остальные и ловит исключения из всех внутренних interceptor'ов и сервиса. Следствие: interceptor'ы внутри него видят исключения ещё «сырыми», поэтому логирование должно ловить любые исключения, а не только `RpcException`.

> [!question]- Чем interceptor удобнее middleware для валидации?
> Он видит уже десериализованный типизированный `TRequest`, а middleware — только байты HTTP-тела.

> [!question]- Как посчитать количество сообщений в server stream без изменения сервиса?
> Обернуть `IServerStreamWriter<T>` в декоратор внутри `ServerStreamingServerHandler`.

> [!question]- Что вернётся клиенту при необработанном `NullReferenceException` без interceptor'а и с ним?
> Без — `Unknown` (детали только при `EnableDetailedErrors`). С ним — `Internal` + `x-correlation-id` в trailers, ошибка залогирована.

> [!question]- Почему `ValidationInterceptor` с одним `UnaryServerHandler` не защищает `Teleop`?
> `Teleop` — bidi-стрим, его вызов идёт через `DuplexStreamingServerHandler`. Чтобы проверить каждую команду, нужно обернуть `IAsyncStreamReader<TeleopCommand>` декоратором, который валидирует сообщение при каждом `MoveNext`.

> [!question]- Что произойдёт с роботом, если валидация отклонит команду внутри `Teleop`?
> `MoveNext` бросит `RpcException(InvalidArgument)`, метод выйдет из цикла, сработает `finally`, и моторы остановятся. Сессия закроется с понятным статусом, а плохая команда до робота не дойдёт.

> [!question]- Куда положить проверку «оператор управляет только роботами своей зоны»: в middleware, interceptor или сервис?
> Аутентификацию оператора — в middleware (`[Authorize]`, урок 11). Сравнение `robot_id` из сообщения с зонами в claims оператора — в interceptor, если правило одинаково для всех методов с `robot_id`; если у разных методов разные правила доступа — в сервис.

> [!question]- Зачем свой `x-correlation-id`, если `traceparent` и так передаётся автоматически?
> `traceparent` нужен системам трейсинга. Correlation id нужен людям: оператор видит его в сообщении об ошибке и присылает в поддержку, а поддержка ищет его в бизнес-логах. Во Fleet он равен TraceId, поэтому ведёт и к трейсу.

## Задание

> [!info] Перед началом
> Задания продолжают лабу Fleet из урока 7: `Fleet.Api` с методами всех четырёх типов, `Fleet.Maps` и `Fleet.Dashboard`. Наблюдения записывай в `lab/08-interceptors.md`.

- [ ] **1.** Добавить в Fleet `ExceptionMappingInterceptor` (все 4 handler'а), `LoggingInterceptor`, `ValidationInterceptor`.

> [!info] Как делать задание 1
> **Зачем.** Убрать три истории из теории: `Unknown` вместо `NotFound`, ошибки стримов без логов, команды вне диапазона. После задания каждое новое правило для всех методов пишется один раз.
>
> **Как это выглядит на реальных проектах.** Набор серверных interceptor'ов лежит в общем проекте (`Fleet.Grpc.Defaults`) с методом расширения `AddFleetGrpc()`. В сервисах не остаётся ни одного `try/catch` «для статуса».
>
> **Как делать.**
> 1. Создай проект `Fleet.Grpc.Defaults` и перенеси туда три interceptor'а из шагов 1–3.
> 2. В `LoggingInterceptor` допиши `ClientStreamingServerHandler` и `DuplexStreamingServerHandler` по образцу шага 2.
> 3. Сделай метод `AddFleetGrpc(this IServiceCollection)` с регистрацией в порядке шага 5.
> 4. Удали из `RobotApiService` все `try/catch`, которые только превращали исключения в статусы.
> 5. Проверь каждый тип вызова: брось `RobotNotFoundException` в `GetRobot` и `NullReferenceException` в `WatchTelemetry`, `UploadTelemetry`, `Teleop`.
>
> **Готово, когда:** во всех четырёх случаях клиент получает осмысленный статус (`NotFound` или `Internal` с `x-correlation-id`), в логе сервера по каждой ошибке есть строка с методом и длительностью, в `RobotApiService` не осталось «статусных» `try/catch`.
>
> **Время:** 60–90 мин.

- [ ] **2.** Валидатор для `TeleopCommand` (`left/right ∈ [-100; 100]`), проверить через grpcurl.

> [!info] Как делать задание 2
> **Зачем.** Повторить третью историю в безопасных условиях и убедиться, что платформа ловит ошибку пульта: команда вне диапазона не доходит до робота, а сессия закрывается с остановкой моторов.
>
> **Как это выглядит на реальных проектах.** Валидаторы лежат рядом с контрактом или в модуле сервиса и регистрируются в DI. Тесты валидатора — обычные unit-тесты; поведение стрима проверяют интеграционным тестом или вручную через `grpcurl`.
>
> **Как делать.**
> 1. Добавь `TeleopCommandValidator` из шага 3 и зарегистрируй его.
> 2. Убедись, что в `ValidationInterceptor` есть `DuplexStreamingServerHandler` с `ValidatingReader`.
> 3. Unary-проверка: вызови через `grpcurl` метод с невалидным запросом (например, `SetSpeedLimit` с `limit = 500`) — ожидай `InvalidArgument`.
> 4. Стрим-проверка: открой `Teleop` через `grpcurl -d @` и отправь сначала корректную команду (`left: 40, right: 40`), потом `left: 250`.
> 5. В логе `Fleet.Api` найди, что моторы остановлены (`StopMotorsAsync` из `finally`).
>
> **Пример запуска** (⚠️ флаги сверь со своей версией grpcurl):
>
> ```bash
> grpcurl -plaintext -d @ localhost:5001 fleet.v1.RobotService/Teleop <<EOF
> {"robotId":"R-17","seq":1,"left":40,"right":40}
> {"robotId":"R-17","seq":2,"left":250,"right":40}
> EOF
> ```
>
> **Готово, когда:** первая команда подтверждена ack'ом, на второй сессия закончилась статусом `InvalidArgument` с текстом про `Left`, в логе есть остановка моторов; результат записан в `lab/08-interceptors.md`.
>
> **Время:** 40 мин.

- [ ] **3.** Клиентские `CorrelationClientInterceptor` + `DefaultDeadlineInterceptor` из урока 7 в `Fleet.Dashboard`.

> [!info] Как делать задание 3
> **Зачем.** Связать клиента и сервер одним идентификатором: оператор видит id ошибки, поддержка находит по нему и логи Dashboard, и логи `Fleet.Api`. Заодно закрепить, что deadline по умолчанию — обычный клиентский interceptor.
>
> **Как это выглядит на реальных проектах.** Клиентские interceptor'ы лежат в том же общем пакете, что и серверные, и подключаются методом вроде `AddFleetGrpcClient<T>()`, чтобы ни один клиент не остался без deadline и correlation id.
>
> **Как делать.**
> 1. Добавь `CorrelationClientInterceptor` из шага 6, допиши `AsyncServerStreamingCall` и `AsyncDuplexStreamingCall`.
> 2. Подключи его и `DefaultDeadlineInterceptor` ко всем gRPC-клиентам `Fleet.Dashboard`.
> 3. На сервере выведи в лог `x-correlation-id` из `context.RequestHeaders` (в `LoggingInterceptor`).
> 4. Вызови `GetRobot` для несуществующего робота и сравни id в ответе (trailers) и в логах обеих сторон.
>
> **Готово, когда:** один и тот же id виден в логе Dashboard, в логе `Fleet.Api` и в trailers ошибки; у `WatchTelemetry` correlation id тоже передаётся; deadline по умолчанию по-прежнему не трогает стримы.
>
> **Время:** 40 мин.

- [ ] **4.** Включить OpenTelemetry (console exporter) и найти спаны gRPC клиента и сервера с одним TraceId.

> [!info] Как делать задание 4
> **Зачем.** Убедиться, что трейсинг работает «из коробки» и свой interceptor для него не нужен (заметка «Метрики и трейсы уже есть»). Это экономит код и показывает, где граница между платформенными сигналами и бизнес-метриками.
>
> **Как это выглядит на реальных проектах.** OpenTelemetry подключается в общем `ServiceDefaults` (Aspire) или аналогичном пакете; спаны уходят в коллектор, а не в консоль. Свой interceptor добавляют только для бизнес-метрик вроде `fleet.stream.messages_sent`.
>
> **Как делать.**
> 1. Добавь в `Fleet.Dashboard` и `Fleet.Api` пакеты OpenTelemetry (hosting, ASP.NET Core instrumentation, `Grpc.Net.Client` / HttpClient instrumentation, console exporter).
> 2. Включи tracing и metrics с console exporter.
> 3. Вызови `GetRobot` из Dashboard и найди в выводе спан клиента и спан сервера.
> 4. Сравни их `TraceId` между собой и с `x-correlation-id` из задания 3.
> 5. Найди в метриках счётчик `fleet.stream.messages_sent` после открытия `WatchTelemetry`.
>
> **Готово, когда:** у спанов клиента и сервера один `TraceId`, он совпадает с correlation id; счётчик сообщений стрима растёт; в `lab/08-interceptors.md` записано, какие сигналы дала платформа, а какие — твои interceptor'ы.
>
> **Время:** 30–45 мин.
