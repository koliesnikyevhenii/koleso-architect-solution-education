---
title: "OpenTelemetry"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# OpenTelemetry

> [!summary] Коротко
> OpenTelemetry (OTel) в .NET — это не отдельная библиотека трассировки, а SDK поверх **встроенных** API рантайма: `System.Diagnostics.Activity`/`ActivitySource` (traces), `System.Diagnostics.Metrics.Meter` (metrics), `ILogger` (logs). Эта заметка — про **механику и цену** телеметрии в hot path и про то, как OTel становится постоянным «production-профайлером» верхнего уровня. Концепции сигналов — в [[Observability]], сигналы отказов и алерты — в [[13 — Observability и OpenTelemetry для отказов]]. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

| OTel понятие | .NET API | Где живёт |
|---|---|---|
| Tracer / Span | `ActivitySource` / `Activity` | `System.Diagnostics.DiagnosticSource` (в BCL) |
| Meter / Instrument | `Meter`, `Counter<T>`, `Histogram<T>`, `UpDownCounter<T>`, `Observable*`, `Gauge<T>` (.NET 9) | BCL |
| Logger | `ILogger` + `OpenTelemetryLoggerProvider` | `Microsoft.Extensions.Logging` |
| Context propagation | W3C `traceparent`/`tracestate`, `baggage` через `DistributedContextPropagator` | BCL |
| SDK / Exporter | `OpenTelemetry.Extensions.Hosting`, `UseOtlpExporter()` | NuGet `OpenTelemetry.*` |

Встроенная инструментация: ASP.NET Core (`Microsoft.AspNetCore` activity + метрики `http.server.request.duration`), `HttpClient` (`System.Net.Http`), Kestrel, SignalR, EF Core, runtime (`System.Runtime` Meter, .NET 9+).

## 2. Зачем это нужно

Профайлеры отвечают «что внутри процесса», OTel — «где в **распределённой** системе теряется время» и «как это распределено по запросам во времени». Для performance: p99 по route, вклад каждой зависимости (span-ы БД/HTTP/очереди), корреляция деградации с GC/ThreadPool-метриками на том же дашборде, exemplars (переход от точки на гистограмме к конкретному трейсу). Без этого `dotnet-trace` запускается вслепую.

## 3. Как работает под капотом

**Traces:**
1. `ActivitySource.StartActivity(name)` сначала проверяет `HasListeners()`. Нет `ActivityListener` (SDK не подключён или источник не добавлен через `AddSource`) → возвращает `null`, почти ноль стоимости.
2. Есть listener → вызывается `Sample` callback (OTel Sampler, напр. `ParentBased(TraceIdRatioBased(0.1))`) → `ActivitySamplingResult`: `None` (null), `PropagationData` (Activity без тегов, только для контекста), `AllData`, `AllDataAndRecorded`. Отсюда `activity.IsAllDataRequested` — проверяй перед дорогими `SetTag`.
3. `Activity.Current` хранится в `AsyncLocal<Activity>` → течёт через `await` вместе с `ExecutionContext` ([[06 — Async Internals/Topics/asynclocal-t|AsyncLocal<T>]]). Каждая установка = копирование ExecutionContext — это реальная, хоть и малая, цена.
4. `Stop()` → `ActivityListener.ActivityStopped` → SDK кладёт span в **BatchActivityExportProcessor** (bounded queue, по умолчанию 2048 ⚠️, экспорт пачками по 512 ⚠️ раз в 5 s) → OTLP exporter (gRPC/HTTP-protobuf) в фоне. Переполнение очереди = drop, а не блокировка запроса.
5. Propagation: `HttpClient` DiagnosticsHandler пишет `traceparent`; Kestrel/ASP.NET Core читает его и создаёт дочернюю Activity.

**Metrics:** инструмент проверяет `Enabled` (есть ли `MeterListener`). SDK агрегирует **в процессе** (sum, last value, explicit-bucket/exponential histogram) — по одной точке на уникальный набор тегов → **кардинальность = память**. Экспорт периодический (по умолчанию 60 s ⚠️ для OTLP periodic reader).

**Logs:** `ILogger` → OTel provider → batch → OTLP; `TraceId/SpanId` берутся из `Activity.Current`.

## 4. История и сравнение платформ

- **.NET Framework:** `System.Diagnostics.Trace`, perf counters, App Insights SDK, корреляция через `CallContext`; `Activity` появилась в DiagnosticSource 4.x (NuGet).
- **.NET Core 3.0:** W3C trace context по умолчанию в ASP.NET Core ⚠️ (стал дефолтом в .NET 5).
- **.NET 5:** `ActivitySource`/`ActivityListener` — API, совместимый с OTel-моделью.
- **.NET 6:** `Meter` API; OTel .NET traces/metrics GA (2021–2022).
- **.NET 8:** встроенные метрики ASP.NET Core/Kestrel/HttpClient с semconv-именами; `UseOtlpExporter()`; Aspire Dashboard.
- **.NET 9:** runtime-метрики Meter `System.Runtime`; `Gauge<T>`.
- **.NET 10–11:** ⚠️ сверить release notes на новые встроенные инструменты и изменения semconv.

## 5. Пример C# / IL

Инструментирование hot path без лишней цены:

```csharp
public sealed class PricingService(HttpClient http)
{
    private static readonly ActivitySource Source = new("Shop.Pricing");
    private static readonly Meter Meter = new("Shop.Pricing");
    private static readonly Histogram<double> CalcTime =
        Meter.CreateHistogram<double>("shop.pricing.calc.duration", "s",
            advice: new InstrumentAdvice<double> { HistogramBucketBoundaries = [0.001, 0.005, 0.01, 0.05, 0.1, 0.5] });

    public async Task<decimal> PriceAsync(Cart cart, CancellationToken ct)
    {
        using var activity = Source.StartActivity("pricing.calculate");    // null, если нет слушателя/не сэмплирован
        if (activity is { IsAllDataRequested: true })
        {
            activity.SetTag("cart.items", cart.Items.Count);               // низкая кардинальность
        }
        var start = Stopwatch.GetTimestamp();
        var rates = await http.GetFromJsonAsync<Rates>("rates", ct);       // child span + traceparent автоматически
        var total = Calculate(cart, rates!);
        CalcTime.Record(Stopwatch.GetElapsedTime(start).TotalSeconds,
                        new KeyValuePair<string, object?>("currency", cart.Currency));
        return total;
    }
}

// Program.cs (подробная настройка — в уроке 13 курса Resilience)
builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("shop-api"))
    .WithTracing(t => t.AddSource("Shop.Pricing").AddAspNetCoreInstrumentation().AddHttpClientInstrumentation()
                       .SetSampler(new ParentBasedSampler(new TraceIdRatioBasedSampler(0.1))))
    .WithMetrics(m => m.AddMeter("Shop.Pricing", "System.Runtime", "Microsoft.AspNetCore.Hosting",
                                 "Microsoft.AspNetCore.Server.Kestrel", "System.Net.Http"))
    .UseOtlpExporter();
```

Ожидаемое наблюдение (BenchmarkDotNet): `StartActivity` без слушателя — единицы ns, 0 B; со слушателем `AllDataAndRecorded` — сотни ns и аллокация `Activity` (~ сотни байт ⚠️ замерить на своей версии).

## 6. Схема

```mermaid
sequenceDiagram
    participant C as Client
    participant K as Kestrel / ASP.NET Core
    participant A as Activity (AsyncLocal)
    participant S as OTel SDK (Sampler, Processor)
    participant H as HttpClient
    participant E as OTLP Exporter → Collector
    C->>K: GET /price (traceparent)
    K->>S: StartActivity → Sample()
    S-->>K: RecordAndSample
    K->>A: Activity.Current = server span
    K->>H: call rates (child span, inject traceparent)
    H-->>K: response
    K->>S: Stop spans
    S->>E: batch export (async, bounded queue)
```

## 7. Частые ошибки

- Забыли `AddSource("Shop.Pricing")` → все `StartActivity` возвращают `null`, трейсов нет.
- Высокая кардинальность тегов метрик (userId, полный URL, SQL) → рост памяти SDK и счёт за backend.
- 100 % sampling на высоком RPS → CPU/сеть на экспорт; используй head sampling + tail sampling в Collector для ошибок/медленных.
- Дорогие теги без проверки `IsAllDataRequested`.
- Логи с `$"..."` интерполяцией вместо structured logging — аллокации и потеря атрибутов.
- Синхронный exporter (`SimpleExportProcessor`) в prod.
- Нет `Resource` (service.name, version, deployment.environment) → нельзя сравнить релизы.

## 8. Применение в проектах

- **ASP.NET Core:** RED-метрики по route из `http.server.request.duration`, runtime-метрики на том же дашборде; exemplars для перехода к трейсу медленного запроса. Чеклист «наблюдаемость до масштабирования» — [[dotnet-performance-tips-1m-users]].
- **Микросервисы:** OTel Collector как агент/gateway (batch, memory_limiter, tail_sampling, PII-фильтрация), propagation через брокеры (headers `traceparent` в сообщениях RabbitMQ/Kafka), span links для batch-консьюмеров.
- **Umbraco:** Umbraco использует `ILogger`/Serilog; добавь OTel tracing для ASP.NET Core + свои `ActivitySource` вокруг content-операций, Examine-запросов, внешних интеграций; метрики фоновых задач (длительность publish, rebuild).

> [!tip] Архитектору
> Стандарт телеметрии (имена по semconv, обязательные resource-атрибуты, политика sampling, лимиты кардинальности, Collector как единая точка) — это платформенное решение уровня ADR. OTel — постоянный слой; `dotnet-trace`/dump — точечные инструменты, которые он должен «наводить».

## 9. Практическое задание

1. Подними Aspire Dashboard (см. урок 13 Resilience) и сервис с `PricingService`.
2. Найди в трейсе server span → client span к `rates`; проверь, что `traceparent` дошёл до второго сервиса.
3. BenchmarkDotNet: `StartActivity` без слушателя vs с `ActivityListener` (`Sample = AllDataAndRecorded`) + `[MemoryDiagnoser]`.
4. Добавь тег `userId` к метрике, нагрузи 10 000 уникальных пользователей — сравни память процесса (`dotnet-counters`) до/после.
5. Поставь sampler 10 % и проверь, что у дочернего сервиса решение о сэмплировании следует родителю.

## 10. Senior/Lead вопросы

- Что произойдёт со `StartActivity`, если никто не слушает источник?
- Head vs tail sampling: trade-offs по стоимости и полноте?
- Почему кардинальность метрик — это проблема памяти процесса, а не только backend-а?
- Как телеметрия течёт через `await` и через очередь сообщений?

## 11. Официальные источники

- [.NET distributed tracing](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/distributed-tracing) · [.NET metrics](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/metrics)
- [OpenTelemetry .NET](https://opentelemetry.io/docs/languages/dotnet/) · [opentelemetry-dotnet](https://github.com/open-telemetry/opentelemetry-dotnet)
- [Semantic conventions: HTTP](https://opentelemetry.io/docs/specs/semconv/http/) · [ASP.NET Core built-in metrics](https://learn.microsoft.com/en-us/aspnet/core/log-mon/metrics/built-in)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[Observability]] · [[13 — Observability и OpenTelemetry для отказов]] · [[dotnet-performance-tips-1m-users]]
- [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]]
- [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю путь span-а от `StartActivity` до Collector и его цену.
- [ ] Замерил overhead инструментации бенчмарком.
- [ ] Настроил sampling и проверил propagation между сервисами.
- [ ] Сформулировал правила кардинальности для команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
