[[02 — HTTP2 и multiplexing|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Server Streaming]]

# Урок 3 — Unary RPC

> [!summary] Коротко
> **Unary-вызов** — самый простой вид gRPC: клиент отправляет один запрос и получает один ответ. По смыслу это обычный REST-вызов `GET /robots/r7`, только с контрактом из `.proto` и бинарным телом.
>
> В ASP.NET Core сервер — это класс, унаследованный от сгенерированного `RobotService.RobotServiceBase` и подключённый через `MapGrpcService<T>()`. Устроено это почти как контроллер. Клиент регистрируется в DI через `AddGrpcClient<T>()` — как typed `HttpClient` из `IHttpClientFactory`.
>
> Главное отличие от REST — **ошибки**. HTTP-статус у gRPC-ответа почти всегда 200, а настоящий результат (`grpc-status`) приходит в конце ответа, в trailers. В коде ошибка — это `RpcException` со `StatusCode`. От того, какой код ты выберешь (`NotFound`, `FailedPrecondition`, `Unavailable`…), зависит, будет ли клиент повторять вызов и что покажет оператору.

## Цель

После урока ты сможешь:

1. Поднять в `Fleet.Api` gRPC-сервис с методом `GetRobot` и объяснить, что происходит с вызовом внутри ASP.NET Core.
2. Выбрать правильный `StatusCode` для любой доменной ошибки и объяснить, как этот выбор влияет на повторы на клиенте.
3. Отдать клиенту ошибки валидации по полям через rich error model (аналог `ValidationProblemDetails`).
4. Подключить клиента через `AddGrpcClient`, задать deadline и прочитать заголовки и trailers ответа.
5. Включить reflection и health checks и проверить сервис через `grpcurl`.

## Где мы в курсе и зачем этот урок

Что уже есть:

- **Урок 1 (Protocol Buffers).** Контракт `fleet.v1` в `Fleet.Contracts`: сообщения `Robot`, `Telemetry`, `GetRobotRequest` и сервис `RobotService` с четырьмя методами — по одному на каждый тип вызова. Мы разобрались, почему телеметрия 100 роботов в protobuf занимает в разы меньше места, чем в JSON.
- **Урок 2 (HTTP/2).** Мы знаем, что один gRPC-вызов — это один HTTP/2 stream, метод — это путь `/fleet.v1.RobotService/GetRobot`, а результат приходит в trailers.

Но пока это только контракт и теория: ни одного работающего вызова нет. В диспетчерской оператор кликает на робота `r7` на карте, и дашборд должен показать его карточку — имя, статус, максимальную скорость, теги. Это первый и самый простой вызов в Fleet: один вопрос — один ответ. С него и начнём, потому что на нём удобно разобрать всё, что потом повторится в стримах: жизненный цикл вызова, ошибки, клиента через DI, deadline, инструменты.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Сервис `RobotApiService` в `Fleet.Api` | Уроки 4–6 добавляют в него три стриминговых метода |
| Таблица «доменная ошибка → StatusCode» | Урок 8: interceptor маппит исключения по этой таблице; урок 10: retry policy повторяет только «повторяемые» коды |
| Клиент через `AddGrpcClient` | Урок 7 (deadline и propagation), урок 8 (клиентские interceptors), урок 10 (балансировка) |
| Deadline на каждом вызове | Урок 7 разбирает, откуда берётся 1 с и как он делится между хопами |
| Health checks `grpc.health.v1` | Урок 13: liveness/readiness probes в Kubernetes |
| Reflection + `grpcurl` | Отладка во всех следующих уроках |

## Термины

- **Unary RPC** — вызов «один запрос → один ответ». В Fleet: `GetRobot(GetRobotRequest { robot_id = "r7" })` возвращает `Robot`.
- **Service base** — абстрактный класс `RobotService.RobotServiceBase`, который `Grpc.Tools` сгенерировал из `.proto`. В нём по виртуальному методу на каждый `rpc`. Ты наследуешься и переопределяешь нужные методы. Не переопределил — клиент получит `Unimplemented`.
- **`ServerCallContext`** — всё о текущем вызове на сервере: `Deadline` (до какого момента клиент готов ждать), `CancellationToken` (сработает, если клиент ушёл), `RequestHeaders` (metadata от клиента), `ResponseTrailers` (что добавить в конец ответа), `Peer` (адрес клиента), `GetHttpContext()` (доступ к обычному `HttpContext`).
- **Client stub (клиентская заглушка)** — сгенерированный класс `RobotService.RobotServiceClient`. Метод `GetRobotAsync(...)` возвращает `AsyncUnaryCall<Robot>` — его можно просто `await`. Есть и блокирующий `GetRobot(...)`, но в ASP.NET Core его использовать нельзя (см. Грабли).
- **Channel (канал)** — `GrpcChannel`, долгоживущий объект с соединениями к серверу. Аналог `HttpClient` + пула соединений из [[Resilient HTTP Communication в .NET — курс/02 — Connection Pooling|урока 2 курса Resilient HTTP]]. Создаётся один раз, а не на каждый вызов.
- **Status / StatusCode** — результат вызова: `OK` или один из 16 кодов ошибок (`NotFound`, `Unavailable`…). Приходит в trailers `grpc-status` и `grpc-message`.
- **`RpcException`** — исключение, в котором лежит `Status` (код + текст) и trailers. На сервере его бросают, чтобы вернуть ошибку; на клиенте его ловят.
- **Rich error model** — расширенная ошибка `google.rpc.Status` со списком `details`: `BadRequest` (ошибки по полям), `ErrorInfo` (машинный код причины), `RetryInfo` (через сколько повторить). Пакет `Grpc.StatusProto`. Аналог `ProblemDetails` с `errors`.
- **gRPC reflection** — служебный сервис, который рассказывает инструментам (`grpcurl`, Postman), какие сервисы и сообщения есть на сервере. Без него инструменту нужен `.proto`-файл.
- **`grpc.health.v1`** — стандартный протокол проверки здоровья gRPC-сервиса. Его понимают Kubernetes (урок 13), балансировщики и `grpcurl`.

## Теория

### 1. Карточка робота: что должно произойти

Оператор кликает на `r7`. Дашборд вызывает `GetRobot`. Возможны четыре исхода, и для каждого дашборд должен сделать своё:

1. **Робот найден** — показать карточку.
2. **Оператор ввёл в поиск «семь» вместо `r7`** — подсветить поле ввода: «ID должен выглядеть как r7».
3. **Робота `r42` нет в базе** — написать «робот не найден», не повторять запрос.
4. **`Fleet.Api` перезапускается после деплоя** — тихо повторить через секунду, оператор ничего не должен заметить.

Как дашборд различит эти случаи? В REST мы бы смотрели на HTTP-статус: 200, 400, 404, 503. В gRPC есть свой набор кодов — и о нём главная часть урока. Но сначала посмотрим, как вызов вообще доходит до нашего кода.

### 2. Как вызов проходит через ASP.NET Core

**Аналогия: окошко справочной.** Ты подходишь, задаёшь один вопрос, получаешь один ответ и уходишь. На входе охранник проверит пропуск (middleware аутентификации), администратор направит к нужному окну (routing), и только потом конкретный сотрудник (твой сервис) ответит. Каждого посетителя обслуживает «свежий» сотрудник — вот что значит «сервис создаётся на каждый вызов».

```mermaid
flowchart LR
    R[HTTP/2 request /fleet.v1.RobotService/GetRobot] --> MW[ASP.NET Core middleware: auth, routing]
    MW --> EP[gRPC endpoint]
    EP --> I[Interceptors — урок 8]
    I --> SVC[RobotApiService.GetRobot — новый экземпляр на вызов, scoped DI]
    SVC --> RESP[Robot → protobuf → DATA + trailers grpc-status 0]
    SVC -.throw RpcException.-> ERR[trailers grpc-status N, grpc-message]
```

Пройдём по стрелкам:

- **HTTP/2 request.** Из урока 2: путь запроса — это имя сервиса и метода, тело — protobuf-сообщение `GetRobotRequest` с 5-байтным префиксом.
- **Middleware.** Обычный конвейер ASP.NET Core: аутентификация, авторизация, CORS. gRPC здесь ничем не отличается от контроллеров — тот же `UseAuthentication()` работает и для него (урок 11).
- **gRPC endpoint.** `MapGrpcService<RobotApiService>()` зарегистрировал по маршруту на каждый метод. Endpoint десериализует тело в `GetRobotRequest`.
- **Interceptors.** Аналог фильтров MVC — общий код вокруг каждого вызова: логирование, метрики, перевод исключений в коды. Их подключим в уроке 8.
- **Сервис.** Экземпляр `RobotApiService` создаётся **на каждый вызов** в DI-scope запроса — как контроллер. Поэтому в него можно инжектить scoped-зависимости, например `DbContext`.
- **Ответ.** Если метод вернул `Robot`, он сериализуется в DATA-фрейм, а следом идут trailers с `grpc-status: 0`. Если метод бросил `RpcException`, тела нет — только trailers с кодом и текстом ошибки.

### 3. Почему ошибки — не HTTP-статусы

В REST результат пишется на «конверте» до текста письма: статус 404 идёт в первой строке ответа. В gRPC результат дописывают **после** текста — в trailers. Причина в стримах (уроки 4–6): сервер может отправить 50 сообщений, а на 51-м упасть. В момент отправки первого сообщения он ещё не знает, чем всё закончится, поэтому итог сообщается в самом конце.

Следствие, которое удивляет всех: **у ответа «робот не найден» HTTP-статус — 200**. Всё, что смотрит только на HTTP-статус (старый мониторинг, логи прокси), считает такой ответ успешным. Настоящий результат — в `grpc-status`.

На стороне .NET это выглядит так: сервер бросает `RpcException(new Status(StatusCode.NotFound, "..."))`, библиотека превращает его в trailers, а клиентская библиотека — обратно в `RpcException` с тем же кодом. Код — это контракт между сервером и клиентом, такой же важный, как поля сообщений.

### 4. Какой код возвращать

Вернёмся к четырём исходам из раздела 1 и подберём им коды:

1. Найден → `OK`.
2. «семь» вместо `r7` → `InvalidArgument`: запрос плохой **сам по себе**, его не исправит ни время, ни повтор.
3. `r42` нет → `NotFound`.
4. Сервер перезапускается → `Unavailable`: временная проблема, **повтор поможет**.

Добавим ещё два случая из жизни Fleet. Оператор шлёт роботу в состоянии `FAULT` команду «ехать». Запрос корректный, но **сейчас** система не может его выполнить → `FailedPrecondition`. Два диспетчера одновременно правят карточку робота, и второй сохраняет поверх первого → `Aborted`: конфликт, клиенту надо перечитать данные и попробовать снова.

Теперь полная таблица. Колонка «Клиенту ретраить?» — самая важная: именно по ней retry policy (урок 10) и код дашборда решают, повторять ли вызов.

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

Как читать спорные строки:

- **`Aborted` — «да, но не тем же запросом».** Повторять тот же вызов бессмысленно: данные устарели. Надо перечитать карточку и применить изменение заново. Это делает код приложения, а не retry policy.
- **`ResourceExhausted` — «да, но не сразу».** Сервер говорит «слишком много». Мгновенный повтор только добавит нагрузки — нужна пауза с ростом (backoff из [[Distributed Systems Resilience — курс/04 — Exponential Backoff и Jitter|урока 4 курса Resilience]]).
- **`DeadlineExceeded` — «осторожно».** Неизвестно, успел ли сервер выполнить работу. Для чтения (`GetRobot`) повтор безопасен, для «создать миссию» — только с ключом идемпотентности (урок 7).
- **`Unknown` — признак бага на сервере.** Его возвращает библиотека, когда метод бросил любое исключение, кроме `RpcException`. Клиент не может по нему принять решение — значит, сервер плохо описал свои ошибки.

> [!tip] Правило
> `InvalidArgument` vs `FailedPrecondition`: «запрос плохой сам по себе» vs «запрос нормальный, но сейчас нельзя». От этого зависит, покажет ли UI ошибку валидации или «попробуйте позже».

### 5. Ошибки по полям: rich error model

Код `InvalidArgument` говорит «запрос плохой», но не говорит, **какое поле**. В REST для этого есть `ValidationProblemDetails` со словарём `errors`. В gRPC — расширенная модель ошибок: в `google.rpc.Status` кладут список `details`, каждый элемент — упакованное protobuf-сообщение. Для валидации — `BadRequest` со списком `FieldViolation { field, description }`. Клиент распаковывает и подсвечивает конкретное поле. Это стандарт Google API, его понимают клиенты на всех языках.

### 6. Клиент: канал, фабрика, deadline

Клиентская сторона gRPC в .NET стоит на том же фундаменте, что и `HttpClient`: внутри `GrpcChannel` работает `SocketsHttpHandler` с пулом соединений. Поэтому все правила [[Resilient HTTP Communication в .NET — курс/03 — Socket Exhaustion|курса Resilient HTTP]] действуют и здесь: канал — долгоживущий, «новый канал на каждый вызов» даёт ту же утечку сокетов, что и `new HttpClient()` в `using`.

Самый удобный способ — `AddGrpcClient<T>()` из `Grpc.Net.ClientFactory`. Он регистрирует клиента в DI и использует `IHttpClientFactory` под капотом: правильное время жизни handler'ов, логирование, возможность добавить interceptors. Для команды, знакомой с typed `HttpClient`, это выглядит родным.

И одно правило, которое мы закрепим в уроке 7: **у каждого вызова есть deadline**. По умолчанию его нет — вызов может висеть бесконечно, как `HttpClient` с таймаутом в 100 секунд из [[Distributed Systems Resilience — курс/01 — Модель отказов и Cascading Failures|урока 1 курса Resilience]], только хуже. Для карточки робота в Fleet deadline — **1 секунда**: оператор не должен ждать дольше, а откуда именно эта цифра и как она делится между сервисами, разберём в уроке 7.

### 7. Инструменты: reflection и health

Для REST есть Swagger и curl. Для gRPC — `grpcurl`, Postman, `grpcui`. Чтобы инструмент знал, какие методы и поля есть на сервере, сервер может включить **reflection**: служебный сервис, отдающий описание контракта. Удобно в разработке, но в проде раскрывает весь контракт любому, кто достучался до порта, — поэтому его включают только в dev или за аутентификацией.

**Health checks** по протоколу `grpc.health.v1` — стандартный способ спросить «ты жив и готов принимать вызовы?». Их понимает Kubernetes (урок 13), а пакет `Grpc.AspNetCore.HealthChecks` связывает их с обычными ASP.NET Core health checks: если проверка базы упала, gRPC-health отвечает `NOT_SERVING`.

## Практика

Соберём `GetRobot` по шагам: сервер → ошибки → клиент → инструменты.

### Шаг 1. Пакеты и `Program.cs` сервера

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

**Что заметить:**

- `EnableDetailedErrors` привязан к окружению. В dev удобно видеть текст исключения на клиенте, в проде это утечка внутренностей (SQL, пути к файлам).
- `MaxReceiveMessageSize = 4 MB` — дефолт, записанный явно, чтобы было видно, где он живёт. Если ответ не влезает, правильный ответ — стрим (урок 4), а не поднятие лимита.
- Reflection подключён только в Development. Health-сервис — всегда: он нужен оркестратору в проде.
- Проверка `db` пока заглушка. В реальном сервисе это проверка подключения к базе — и gRPC-health станет `NOT_SERVING`, когда база недоступна ⚠️ (поведение статуса сверь с документацией своей версии `Grpc.AspNetCore.HealthChecks`).

### Шаг 2. Сервис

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

**Что заметить:**

- **Primary constructor с DI.** Сервис — обычный класс, зависимости приходят через конструктор. Экземпляр живёт один вызов.
- **`context.CancellationToken` уходит в репозиторий.** Если оператор закрыл карточку или истёк deadline, запрос к базе тоже отменится — не тратим соединение впустую.
- **`Name = entity.Name ?? ""`.** Строковые поля protobuf не принимают `null`: присвоение `null` бросит `ArgumentNullException`. «Нет значения» для строки в proto3 — это пустая строка.
- **`MaxSpeedCmS = entity.MaxSpeed`.** Поле объявлено как `google.protobuf.Int32Value` (урок 1), поэтому в C# оно `int?` и может честно быть «не задано».
- **`Tags = { entity.Tags }`.** У `RepeatedField` нет сеттера, только `Add`. Collection initializer вызывает перегрузку `Add(IEnumerable<string>)` и добавляет все теги.
- **Trailer `x-served-by`.** Можно добавлять свои trailers — например, чтобы видеть, какой экземпляр ответил. Пригодится в уроке 10, когда будем проверять балансировку.

### Шаг 3. Ошибки по полям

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

**Что заметить:**

- `Google.Rpc.Status` и `Code` — типы из пакета `Grpc.StatusProto` (через `Google.Api.CommonProtos`), не путай с `Grpc.Core.Status` и `StatusCode` из шага 2.
- `Any.Pack(...)` упаковывает любое protobuf-сообщение вместе с его типом. Клиент достаёт нужное через `GetDetail<BadRequest>()` и спокойно игнорирует незнакомые детали.
- `ToRpcException()` кладёт расширенную ошибку в бинарный trailer `grpc-status-details-bin`. Код и текст при этом дублируются в обычные `grpc-status` / `grpc-message`, так что клиент без поддержки rich model всё равно увидит `InvalidArgument`.

### Шаг 4. Клиент через DI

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
                deadline: DateTime.UtcNow.AddSeconds(1),   // урок 7: всегда!
                cancellationToken: ct);
        }
        catch (RpcException ex) when (ex.StatusCode == StatusCode.NotFound)
        {
            return null;
        }
    }
}
```

**Что заметить:**

- **`MaxRetryAttempts = 3` сам по себе ничего не повторяет.** Это только **верхний предел** для retry policy. Пока в конфигурации канала нет `ServiceConfig` с `RetryPolicy`, повторов нет вообще. Саму политику (какие коды и сколько раз) настроим в уроке 10 ⚠️.
- **`EnableMultipleHttp2Connections = true`.** Из урока 2: Kestrel по умолчанию разрешает 100 одновременных stream'ов на соединение. Когда подписок и вызовов больше, клиент откроет второе соединение вместо того, чтобы ставить вызовы в очередь.
- **Deadline в UTC.** `DateTime.UtcNow.AddSeconds(1)`, а не `DateTime.Now`: локальное время даст сдвиг на часовой пояс (урок 7).
- **`NotFound` → `null`.** Для карточки «робота нет» — нормальный исход, а не авария. Остальные коды (`Unavailable`, `Internal`) пролетают выше, и их обработает общий код дашборда.

Получить заголовки и trailers ответа:

```csharp
using var call = client.GetRobotAsync(req);
var headers = await call.ResponseHeadersAsync;
var robot = await call.ResponseAsync;
var servedBy = call.GetTrailers().GetValue("x-served-by");
```

**Что заметить:** `GetTrailers()` можно вызвать только **после** завершения вызова — когда `ResponseAsync` уже дождались. Раньше trailers ещё не пришли, и метод бросит исключение. `using` здесь важен: dispose вызова освобождает stream, если ответ не дочитан.

### Шаг 5. Инструменты

```bash
grpcurl -plaintext localhost:5000 list
grpcurl -plaintext localhost:5000 describe fleet.v1.Robot
grpcurl -plaintext -d '{"robotId":"r7"}' localhost:5000 fleet.v1.RobotService/GetRobot
grpcurl -plaintext localhost:5000 grpc.health.v1.Health/Check
```

Также: Postman (gRPC request), `grpcui`, `dotnet-grpc` (`dotnet grpc add-file`, `add-url` — добавляет `<Protobuf>` в csproj).

**Что заметить:**

- `-plaintext` — HTTP/2 без TLS (h2c из урока 2). Для этого в Kestrel должен быть endpoint с `Protocols = Http2` без TLS; иначе используй https-порт без `-plaintext`.
- `-d '{"robotId":"r7"}'` — JSON. `grpcurl` сам переводит его в protobuf по описанию из reflection. Поле в JSON называется `robotId` (lowerCamelCase), хотя в `.proto` оно `robot_id`.
- `list` и `describe` работают только благодаря reflection. В проде, где reflection выключен, `grpcurl` понадобится `-proto fleet.proto`.

## Грабли

> [!warning] `EnableDetailedErrors = true` в проде
> Текст исключения (SQL, пути, stack) уходит клиенту в `grpc-message`. Только для Development; в проде — маппинг исключений в interceptor (урок 8).

> [!warning] Необработанное исключение = `Unknown`
> Клиент получает `StatusCode.Unknown` без деталей и не может принять решение. Доменные ошибки → явные `RpcException`; остальное — interceptor → `Internal` + correlation id в trailers.

> [!warning] `new GrpcChannel` на каждый запрос
> Утечка сокетов и handshake на каждый вызов. Только `AddGrpcClient` или singleton channel. Это тот же сценарий, что `new HttpClient()` в `using` из [[Resilient HTTP Communication в .NET — курс/03 — Socket Exhaustion|урока 3 курса Resilient HTTP]]: под нагрузкой кончаются порты, а каждый вызов платит за TCP- и TLS-handshake.

> [!warning] Синхронный `client.GetRobot(...)`
> Блокирующая версия в ASP.NET Core = thread pool starvation. Всегда `...Async`. **Симптом:** под нагрузкой дашборд «замерзает», хотя CPU почти свободен — потоки пула стоят и ждут ответа сети.

> [!warning] 4 MB лимит
> Большой ответ → `ResourceExhausted: Received message exceeds the maximum configured message size`. Не поднимать лимит до 100 MB, а стримить или делить (урок 4). Сообщение целиком держится в памяти и на сервере, и на клиенте, так что гигантский лимит — это приглашение к OOM.

> [!warning] HTTP-мониторинг видит одни «200»
> **Симптом:** дашборд ошибок в мониторинге прокси или старом APM пустой, хотя операторы жалуются на «робот не найден». **Почему:** HTTP-статус у gRPC-ошибок — 200, код лежит в trailers. **Что делать:** метрики по `grpc-status` (их отдаёт встроенная телеметрия ASP.NET Core / OpenTelemetry), а не по HTTP-статусу.

> [!warning] «Всё — `Internal`»
> **Симптом:** любая доменная ошибка возвращается как `Internal` или `Unknown`. **Почему плохо:** клиент не отличит «робота нет» от «сервер сломан», retry policy либо повторяет всё подряд, либо ничего. **Что делать:** таблица «доменная ошибка → StatusCode» из задания 4 и interceptor, который ей следует (урок 8).

> [!tip] .NET-аналогия
> `RobotServiceBase` ≈ контроллер, `MapGrpcService` ≈ `MapControllers`, `AddGrpcClient` ≈ typed `HttpClient` из `IHttpClientFactory`, `RpcException(StatusCode.NotFound)` ≈ `Results.NotFound()`, `BadRequest` detail ≈ `ValidationProblemDetails`.

## 💡 Архитектор-угол

- Зафиксируйте в гайдлайне **таблицу маппинга доменных ошибок → StatusCode**. Без неё каждый сервис изобретает свою, и retry-политики на клиентах становятся лотереей. Это такой же контракт, как `.proto`: его обсуждают на ревью и версионируют.
- Reflection в проде — компромисс: удобно для отладки, но раскрывает контракт. Обычно включают за auth или только во внутренних окружениях.
- Для внешних партнёров unary-gRPC почти всегда хуже REST (инструменты, кеширование, браузеры) — см. урок 17. Внутри Fleet, между `Fleet.Dashboard` и `Fleet.Api`, unary оправдан: общий контракт, бинарный формат и тот же канал, по которому позже пойдут стримы.
- Deadline на каждом вызове — требование платформы, а не пожелание. Проверяется interceptor'ом и метриками (урок 7), а не устной договорённостью.

## Самопроверка

> [!question]- Робот в состоянии FAULT, оператор шлёт команду «ехать». Какой код?
> `FailedPrecondition` — запрос корректный, но система не в нужном состоянии; ретраить без изменения состояния бессмысленно.

> [!question]- Какой HTTP-статус у ответа с `grpc-status: 5 (NotFound)`?
> 200. Статус gRPC — в trailers, потому что в стримах сервер узнаёт итог только в конце, уже после отправки сообщений.

> [!question]- Почему сервис можно инжектить со scoped `DbContext`?
> Экземпляр gRPC-сервиса создаётся на каждый вызов в DI scope запроса, как контроллер.

> [!question]- Чем `Unavailable` отличается от `Internal` для клиента?
> `Unavailable` — временная проблема, безопасно ретраить (если метод идемпотентен). `Internal` — баг/инвариант нарушен, повтор обычно не поможет.

> [!question]- Метод сервера бросил `NullReferenceException`. Что получит клиент и почему это плохо?
> `StatusCode.Unknown` (текст исключения — только при `EnableDetailedErrors`). Плохо, потому что клиент не может решить, повторять ли вызов и что показать пользователю. Исправление — явные `RpcException` для доменных ошибок и interceptor, который превращает остальное в `Internal` с correlation id (урок 8).

> [!question]- В клиенте стоит `ConfigureChannel(c => c.MaxRetryAttempts = 3)`. Сколько раз повторится вызов при `Unavailable`?
> Ни разу. `MaxRetryAttempts` — только верхний предел. Повторы появятся, когда в `ServiceConfig` канала будет `RetryPolicy` с `RetryableStatusCodes` (урок 10).

> [!question]- Зачем rich error model, если есть текст в `grpc-message`?
> Текст — для человека, его нельзя надёжно разобрать кодом. `BadRequest` с `FieldViolation` даёт машинно-читаемый список полей и причин, и клиент на любом языке может подсветить конкретное поле.

> [!question]- Почему нельзя создавать `GrpcChannel` на каждый вызов?
> Канал держит HTTP/2-соединения через `SocketsHttpHandler`. Новый канал = новое соединение с TCP- и TLS-handshake на каждый вызов и утечка сокетов под нагрузкой — та же проблема, что `new HttpClient()` на запрос. Нужен `AddGrpcClient` или один долгоживущий канал.

## Задание

- [ ] **1.** Поднять `Fleet.Api` с `GetRobot` на in-memory репозитории (3 робота), reflection и health.

> [!info] Как делать задание 1
> **Зачем.** Это фундамент всей лабы: в этот же сервис уроки 4–6 добавят стримы, урок 8 — interceptors, урок 13 — probes. Важно с первого дня сделать его «как в проде»: health, reflection только в dev, deadline на клиенте.
>
> **Как это выглядит на реальных проектах.** gRPC-сервис — отдельный ASP.NET Core проект. Контракты лежат в отдельном проекте (`Fleet.Contracts`), который подключают и сервер, и клиенты. Репозиторий — за интерфейсом, чтобы in-memory версию потом заменить базой без изменения сервиса.
>
> **Как делать.**
> 1. Подключи `Fleet.Contracts` к `Fleet.Api` (в `.csproj` контрактов `<Protobuf Include="..." GrpcServices="Both" />` или отдельно Server/Client).
> 2. Добавь пакеты и `Program.cs` из шага 1.
> 3. Напиши `InMemoryRobotRepository` с тремя роботами: `r1` (Idle), `r2` (Fault), `r3` (без `MaxSpeed` — проверишь `Int32Value`).
> 4. Реализуй `RobotApiService.GetRobot` из шага 2.
> 5. Запусти и проверь `grpcurl ... list` и `Health/Check`.
>
> **Начало репозитория:**
>
> ```csharp
> public sealed class InMemoryRobotRepository : IRobotRepository
> {
>     private readonly Dictionary<string, RobotEntity> _robots = new()
>     {
>         ["r1"] = new("r1", "Patrol-1", IsFaulted: false, MaxSpeed: 120, Tags: ["patrol", "zone-a"]),
>         // r2 — в FAULT, r3 — без MaxSpeed
>     };
>
>     public Task<RobotEntity?> FindAsync(string id, CancellationToken ct) =>
>         Task.FromResult(_robots.GetValueOrDefault(id));
> }
> ```
>
> **Готово, когда:** `grpcurl list` показывает `fleet.v1.RobotService`, `grpc.health.v1.Health` и reflection; `Health/Check` отвечает `SERVING`; `GetRobot r3` возвращает ответ без поля `maxSpeedCmS`; в Production-окружении reflection не отвечает.
>
> **Время:** 45–60 мин.

- [ ] **2.** Вызвать через grpcurl: успех, `NotFound`, `InvalidArgument` с `BadRequest` detail.

> [!info] Как делать задание 2
> **Зачем.** Увидеть своими глазами, что ошибки gRPC — это коды в trailers, а не HTTP-статусы, и что rich error model доходит до клиента как структура.
>
> **Как это выглядит на реальных проектах.** Перед тем как отдать сервис другой команде, разработчик прогоняет «контрактные» вызовы руками или в тестах: каждый задокументированный код ошибки должен реально возвращаться в описанном случае.
>
> **Как делать.**
> 1. Добавь в `GetRobot` проверку формата ID (`r` + цифры) с ответом через rich error model из шага 3.
> 2. Вызови `grpcurl` для `r1`, `r42` и `seven`.
> 3. Добавь флаг `-v` и найди в выводе trailers `grpc-status`, `grpc-message` и `x-served-by`.
> 4. Запиши результаты в `lab/03-unary.md`.
>
> **Шаблон заметки:**
>
> ```markdown
> | Запрос | grpc-status | grpc-message | details |
> |---|---|---|---|
> | r1 | 0 OK | — | — |
> | r42 | ... | ... | ... |
> | seven | ... | ... | BadRequest: robot_id ... |
> ```
>
> **Готово, когда:** три вызова дают три разных кода; для `seven` в выводе видна деталь `BadRequest` с полем `robot_id`; ты можешь показать в `-v`-выводе, где лежит `grpc-status`.
>
> **Время:** 20–30 мин.

- [ ] **3.** Написать клиент-консоль через `AddGrpcClient` (Generic Host) и вывести trailer `x-served-by`.

> [!info] Как делать задание 3
> **Зачем.** Это прообраз `Fleet.Dashboard`: тот же способ регистрации клиента, тот же deadline. Здесь же ты проверишь на практике, что `MaxRetryAttempts` без политики ничего не повторяет.
>
> **Как это выглядит на реальных проектах.** gRPC-клиент регистрируется в DI один раз, а в бизнес-код приходит как зависимость (`RobotCardQuery`). Адрес — из конфигурации, не захардкожен. Каждый вызов — с deadline и `CancellationToken`.
>
> **Как делать.**
> 1. Создай консольный проект на Generic Host (`Host.CreateApplicationBuilder`).
> 2. Зарегистрируй клиент как в шаге 4, адрес возьми из `appsettings.json`.
> 3. Напиши `RobotCardQuery` и вызови его для `r1` и `r42`.
> 4. Выведи trailer `x-served-by` (вариант с `GetRobotAsync(req)` + `GetTrailers()`).
> 5. Останови `Fleet.Api` и вызови ещё раз: какой код ты получил? Повторился ли вызов (посмотри логи сервера после его запуска)?
>
> **Готово, когда:** для `r1` печатается карточка и имя машины из `x-served-by`; для `r42` — «не найден» без исключения; при остановленном сервере — `Unavailable`, и ты можешь объяснить, почему повтора не было.
>
> **Время:** 30–45 мин.

- [ ] **4.** Записать в заметку свою таблицу «доменная ошибка → StatusCode» для Fleet.

> [!info] Как делать задание 4
> **Зачем.** Это главный архитектурный артефакт урока. По этой таблице урок 8 напишет interceptor, а урок 10 — retry policy. Без неё каждый метод придумывает коды сам.
>
> **Как это выглядит на реальных проектах.** Таблица лежит в гайдлайнах платформы (`docs/grpc-guidelines.md` или ADR) и применяется ко всем сервисам. Доменные исключения (`RobotNotFoundException`, `RobotFaultedException`) маппятся на коды в одном месте.
>
> **Как делать.**
> 1. Выпиши все доменные ошибки Fleet, которые придумаешь: робота нет, робот в FAULT, нет прав на телеуправление, батарея ниже порога для миссии, конфликт при правке карточки, сервис карт недоступен…
> 2. Для каждой выбери код и ответь на два вопроса: «запрос плохой сам по себе или сейчас нельзя?» и «поможет ли повтор?».
> 3. Отметь, какие коды будут в `RetryableStatusCodes` урока 10.
>
> **Начало таблицы:**
>
> ```markdown
> | Доменная ситуация | Исключение | StatusCode | Повтор? | Что видит оператор |
> |---|---|---|---|---|
> | Робота нет | RobotNotFoundException | NotFound | Нет | «Робот не найден» |
> | Робот в FAULT | RobotFaultedException | FailedPrecondition | Нет | «Робот в аварии, команда недоступна» |
> | ... | | | | |
> ```
>
> **Готово, когда:** в таблице не меньше 8 ситуаций; ни одна не маппится на `Unknown`; для каждой «повтор: да» есть обоснование, почему повтор безопасен; таблица лежит в `lab/03-error-mapping.md` или в гайдлайнах.
>
> **Время:** 30 мин.
