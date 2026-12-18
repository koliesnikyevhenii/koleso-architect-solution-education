[[07 — Интеграция — SQS, SNS, EventBridge, Step Functions, Kinesis|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Observability — CloudWatch, X-Ray, OpenTelemetry]]

# Урок 8 — Serverless .NET: Lambda, Native AOT, API Gateway

> [!summary] Коротко
> .NET на Lambda — это три вопроса: **как писать** (Lambda Annotations — атрибуты и DI вместо ручного хендлера; или ASP.NET Core целиком через `AddAWSLambdaHosting`), **как стартовать быстро** (cold start: Native AOT, SnapStart, ARM64, размер пакета, память) и **что ставить спереди** (API Gateway HTTP API, REST API, Function URL или ALB). Lambda выигрывает на событийной и неравномерной нагрузке и проигрывает на постоянных 24/7 запросах — это надо уметь посчитать. С января 2026 есть managed runtime **`dotnet10`** (наряду с `dotnet8`).

**SAA-домены:** 3 (High-Performing), 4 (Cost), 2 (асинхронные вызовы и DLQ). **⏱️ 3.5 ч**

## Цель

- Писать .NET Lambda на Annotations и понимать, что генерирует source generator.
- Знать модель исполнения: init/invoke/shutdown, concurrency, reserved/provisioned concurrency, async invoke и destinations.
- Уменьшить cold start на порядок (Native AOT / SnapStart) и понимать цену каждого варианта.
- Выбрать фронт: HTTP API vs REST API vs Function URL vs ALB.

## Термины

- **Execution environment** — изолированная microVM (Firecracker); переиспользуется между вызовами (warm start).
- **Init phase** — загрузка рантайма и твой статический код/конструктор (до 10 с бесплатно на on-demand ⚠️).
- **Concurrency** — число одновременно обрабатываемых запросов = число окружений; лимит аккаунта на регион (по умолчанию 1 000, повышается).
- **Reserved concurrency** — гарантия и одновременно потолок для функции.
- **Provisioned concurrency** — заранее прогретые окружения (платно 24/7).
- **SnapStart** — снимок инициализированного окружения, восстановление вместо init; для .NET 8+ поддерживается ⚠️ (проверь для `dotnet10`).
- **Native AOT** — компиляция в нативный бинарник, без JIT; кастомный рантайм `provided.al2023` или managed ⚠️.
- **Event source mapping** — Lambda сама опрашивает SQS/Kinesis/DynamoDB Streams/MSK.
- **Destinations** — куда отправить результат асинхронного вызова (успех/ошибка) — лучше, чем DLQ функции.

## Теория

### Модель исполнения и цена

```mermaid
sequenceDiagram
    participant C as Клиент
    participant L as Lambda service
    participant E as Execution env
    C->>L: Invoke
    alt холодный старт
        L->>E: создать microVM, загрузить runtime
        E->>E: INIT: static ctor, DI, клиенты SDK
    end
    L->>E: INVOKE handler
    E-->>C: ответ
    Note over E: окружение живёт минуты–часы,<br/>переиспользуется (warm)
```

Цена = запросы + **GB-секунды** (память × длительность, округление до 1 мс). CPU выделяется пропорционально памяти (1 769 МБ ≈ 1 vCPU), поэтому **увеличение памяти часто уменьшает и время, и цену**. Инструмент — *AWS Lambda Power Tuning* (Step Functions-машина, которая прогоняет функцию на разных размерах). ARM64 (Graviton) — ~20 % дешевле за GB-с.

**Когда Lambda дороже контейнера:** постоянная нагрузка десятки rps 24/7. Грубая оценка: если функция занята > 30–40 % времени при равной мощности, Fargate/EC2 обычно дешевле ⚠️ — посчитай для своих цифр (урок 12).

### Способы вызова

| Тип | Примеры | Повторы при ошибке |
|---|---|---|
| Синхронный | API Gateway, ALB, Function URL, SDK `Invoke` | на стороне клиента |
| Асинхронный | S3, SNS, EventBridge | Lambda повторяет 2 раза, затем destination/DLQ; настраиваемый max event age |
| Poll-based (ESM) | SQS, Kinesis, DynamoDB Streams | SQS — по visibility timeout и redrive; потоки — блок шарда до успеха или bisect/skip |

### Cold start .NET — что реально помогает

| Приём | Эффект | Цена |
|---|---|---|
| Native AOT | init с ~1–2 с до ~200–400 мс ⚠️ | ограничения trimming: рефлексия, некоторые библиотеки (EF Core — частично), source-generated JSON обязательна |
| SnapStart | сопоставимо с AOT, без ограничений AOT | платно за кэш/восстановление ⚠️; уникальность (Random, соединения) после restore — через runtime hooks |
| Provisioned concurrency | холодных стартов нет для N окружений | платишь всё время |
| ARM64, больше памяти | быстрее init (больше CPU) | — |
| Ленивая инициализация, меньше зависимостей | меньше init | дисциплина |
| Не размещать в VPC без нужды | раньше было критично, теперь Hyperplane ENI почти убрал штраф | — |

### Фронт для HTTP

| | HTTP API | REST API | Function URL | ALB |
|---|---|---|---|---|
| Цена | дешевле (~ в 3 раза ⚠️) | дороже | бесплатно (только Lambda) | час ALB + LCU |
| Auth | JWT/OIDC, Lambda authorizer, IAM | + Cognito, API keys, usage plans | IAM или none | OIDC/Cognito на listener |
| Фичи | базовые | WAF, кэш, трансформации, private API, request validation | минимум | смешанные таргеты (ECS + Lambda) |
| Таймаут интеграции | 30 с | 29 с (можно увеличить по запросу ⚠️) | 15 мин | 15 мин |

Правило: публичный API с JWT и без «тяжёлых» фич — **HTTP API**; нужны WAF, usage plans/API keys для партнёров, private API — **REST API**; простейший webhook — **Function URL** (с IAM auth или проверкой подписи).

## Практика

Lambda Annotations: HTTP API + DI + SQS-хендлер:

```csharp
// dotnet new lambda.Annotations  (шаблоны: dotnet new install Amazon.Lambda.Templates)
// пакеты: Amazon.Lambda.Annotations, Amazon.Lambda.APIGatewayEvents, Amazon.Lambda.SQSEvents
using Amazon.Lambda.Annotations;
using Amazon.Lambda.Annotations.APIGateway;
using Amazon.Lambda.SQSEvents;
using Amazon.Lambda.Core;

[LambdaStartup]
public class Startup
{
    public void ConfigureServices(IServiceCollection services)
    {
        services.AddAWSService<Amazon.S3.IAmazonS3>();
        services.AddSingleton<InvoiceGenerator>();
    }
}

public class Functions(InvoiceGenerator generator)
{
    [LambdaFunction(MemorySize = 1024, Timeout = 30)]
    [HttpApi(LambdaHttpMethod.Get, "/invoices/{orderId}")]
    public async Task<IHttpResult> GetInvoice(string orderId, ILambdaContext ctx)
    {
        var url = await generator.GetUrlAsync(Guid.Parse(orderId));
        return url is null ? HttpResults.NotFound() : HttpResults.Redirect(url); // ⚠️ сверь имена HttpResults в текущей версии
    }

    [LambdaFunction(MemorySize = 1024, Timeout = 30)]
    public async Task<SQSBatchResponse> OnOrderPlaced(SQSEvent evt, ILambdaContext ctx)
    {
        var failures = new List<SQSBatchResponse.BatchItemFailure>();
        foreach (var record in evt.Records)
        {
            try { await generator.HandleAsync(record.Body); }
            catch (Exception ex)
            {
                ctx.Logger.LogError(ex, "Failed {MessageId}", record.MessageId);
                failures.Add(new() { ItemIdentifier = record.MessageId });
            }
        }
        return new SQSBatchResponse(failures); // требует ReportBatchItemFailures в event source mapping
    }
}
```

Source generator создаёт обёртки-хендлеры и `serverless.template` (CloudFormation); с Terraform используй сгенерированные имена хендлеров (`InvoiceWorker::InvoiceWorker.Functions_OnOrderPlaced_Generated::OnOrderPlaced` ⚠️ формат проверь в сгенерированном файле).

Существующий ASP.NET Core API целиком в Lambda — одна строка:

```csharp
// dotnet add package Amazon.Lambda.AspNetCoreServer.Hosting
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddAWSLambdaHosting(LambdaEventSource.HttpApi); // локально — обычный Kestrel
```

Удобно для миграции, но весь pipeline ASP.NET Core инициализируется на холодном старте — для горячих путей лучше отдельные функции.

Native AOT — ключевые настройки проекта:

```xml
<PropertyGroup>
  <OutputType>Exe</OutputType>
  <PublishAot>true</PublishAot>
  <AssemblyName>bootstrap</AssemblyName>
  <InvariantGlobalization>true</InvariantGlobalization>
  <StripSymbols>true</StripSymbols>
</PropertyGroup>
```

```csharp
// Executable-модель: свой Main и source-generated JSON
[JsonSerializable(typeof(SQSEvent))]
[JsonSerializable(typeof(SQSBatchResponse))]
public partial class LambdaJsonContext : JsonSerializerContext;

await LambdaBootstrapBuilder.Create<SQSEvent, SQSBatchResponse>(
        Handler, new SourceGeneratorLambdaJsonSerializer<LambdaJsonContext>())
    .Build().RunAsync();
```

Сборка AOT под Linux на Windows — только в контейнере (`dotnet lambda package` с образом сборки ⚠️ `Amazon.Lambda.Tools`) или в CI на Linux.

Event source mapping в Terraform:

```hcl
resource "aws_lambda_event_source_mapping" "orders_placed" {
  event_source_arn                   = aws_sqs_queue.orders_placed.arn
  function_name                      = aws_lambda_function.invoice_worker.arn
  batch_size                         = 10
  maximum_batching_window_in_seconds = 2
  function_response_types            = ["ReportBatchItemFailures"]
  scaling_config { maximum_concurrency = 20 } # защищает Aurora/внешний API от всплеска
}
```

## Грабли

> [!warning] Создание клиентов SDK внутри хендлера
> `new AmazonS3Client()` на каждый вызов — лишние сотни мс и соединения. Клиенты — в конструкторе/DI (живут весь срок окружения).

> [!warning] Рекурсивный вызов
> Lambda пишет в S3, S3-событие вызывает ту же Lambda → бесконечный цикл и счёт. Разные префиксы/бакеты; Lambda умеет детектировать часть рекурсивных петель ⚠️, но не полагайся.

> [!warning] Без ограничения concurrency
> Всплеск 10 000 сообщений → 1 000 конкурентных Lambda → падает Aurora или партнёрский API. `maximum_concurrency` на ESM или reserved concurrency.

> [!warning] Таймаут API Gateway 30 с
> Долгий отчёт синхронно через API Gateway не сделать. Асинхронный паттерн: 202 + job id + статус, или Function URL/ALB.

> [!warning] AOT и EF Core / рефлексия
> Не всё дружит с trimming. Проверяй предупреждения `IL2026/IL3050` при publish; для AOT-функций предпочитай Dapper/Npgsql напрямую или DynamoDB low-level.

## 💡 Архитектор-угол

Serverless — это модель **«платим за событие»**, и её сила — в асинхронных конвейерах: S3 → Lambda, SQS → Lambda, EventBridge → Lambda, Step Functions. Для синхронного API агентства (Umbraco, постоянный трафик) контейнер обычно дешевле и проще в отладке. Хороший стандарт: API на ECS, фоновые и событийные задачи на Lambda, общий код — в библиотеках. И всегда считай: (средняя длительность × память × вызовы/мес) против (min tasks Fargate × 730 ч). Такой расчёт в ADR закрывает спор «давайте всё на Lambda».

## Самопроверка

> [!question]- Функция .NET с cold start 2 с вызывается из публичного API; пользователи жалуются на редкие медленные ответы. Варианты по возрастанию цены?
> ARM64 + больше памяти + ленивые зависимости → Native AOT или SnapStart → provisioned concurrency на часы пик (с Application Auto Scaling по расписанию).

> [!question]- Lambda обрабатывает SQS, один «ядовитый» месседж в батче из 10 заставляет повторять все 10. Решение?
> `ReportBatchItemFailures` и возврат `batchItemFailures` только для упавших; плюс DLQ с `maxReceiveCount` на очереди.

> [!question]- Публичный REST-endpoint для партнёров с API-ключами и квотами. HTTP API или REST API?
> REST API — usage plans и API keys есть только там; плюс WAF.

> [!question]- Асинхронно вызываемая Lambda (из EventBridge) иногда падает. Как не потерять события?
> Настроить on-failure destination (SQS/SNS/EventBridge) — получит событие и контекст ошибки после исчерпания ретраев; плюс алерт.

> [!question]- Почему увеличение памяти Lambda может удешевить функцию?
> CPU пропорционален памяти; CPU-bound функция завершается быстрее, и GB-секунды (память × время) могут уменьшиться.

## Задание

- [ ] Сделать `InvoiceWorker` на Lambda Annotations (`dotnet10`, ARM64) с SQS-триггером и partial batch response.
- [ ] Замерить cold start (CloudWatch Logs `Init Duration`) в трёх вариантах: обычный, Native AOT, SnapStart (если доступен для рантайма). Таблицу — в `docs/perf/lambda-coldstart.md`.
- [ ] Прогнать Lambda Power Tuning на 512/1024/2048 МБ, выбрать память по цене.
- [ ] Посчитать стоимость `GET /orders/{id}` как Lambda + HTTP API при 5 rps 24/7 против уже работающего Fargate — вывод в ADR `0003-serverless-boundary.md`.
