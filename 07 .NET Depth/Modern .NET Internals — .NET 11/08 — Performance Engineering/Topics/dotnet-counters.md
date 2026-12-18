---
title: "dotnet-counters"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# dotnet-counters

> [!summary] Коротко
> dotnet-counters — первый инструмент из [[08 — Performance Engineering/00 — Performance Engineering]]: живой «пульс» процесса (CPU, GC, ThreadPool, locks, исключения, RPS) за секунды и почти без overhead. Он не говорит **где** в коде проблема — он говорит **какого класса** проблема и куда идти дальше (trace, dump, gcdump).

## 1. Что это такое

CLI-клиент diagnostic port, который открывает EventPipe-сессию с провайдером метрик и раз в `--refresh-interval` (по умолчанию 1 s) печатает агрегаты. Читает два API:
- **`System.Diagnostics.Metrics.Meter`** (современный, OTel-совместимый): `System.Runtime` (.NET 9+), `Microsoft.AspNetCore.Hosting`, `Microsoft.AspNetCore.Server.Kestrel`, `Microsoft.AspNetCore.Routing`, `System.Net.Http`, `Microsoft.EntityFrameworkCore`, ваши Meter-ы;
- **`EventCounter`** (legacy, .NET Core 3.0+): старый `System.Runtime` для приложений на .NET ≤ 8.

Команды: `ps`, `monitor` (TUI), `collect` (в `csv`/`json`). Указание: `--counters Provider[:counter]` или `System.Runtime[dotnet.gc.collections,dotnet.gc.heap.total_allocated]`.

## 2. Зачем это нужно

Первые 2 минуты инцидента: отличить CPU-bound от wait-bound, GC-давление от утечки, starvation от медленной БД. Особенно важен в контейнере, где нет perfmon/top по managed-показателям. Симптомы, которые он объясняет напрямую:
- `dotnet.thread_pool.queue.length` > 0 устойчиво + низкий CPU → starvation;
- `dotnet.gc.pause.time` быстро растёт, `gen2` collections часто → давление/LOH;
- `dotnet.monitor.lock_contentions` скачет → contention на `lock`;
- `dotnet.exceptions` (⚠️ имя метрики исключений сверить в built-in-metrics) растёт → exception storm (исключения дороги, см. [[Стоимость исключений в коде]]).

## 3. Как работает под капотом

1. Тул находит процесс (`-p`/`-n`) и подключается к IPC (тот же пользователь или root; на Linux — общий `$TMPDIR`).
2. Отправляет `CollectTracing` с провайдером `System.Diagnostics.Metrics` (для Meter) и/или `EventCounters` с аргументом `EventCounterIntervalSec`.
3. Внутри процесса `MetricsEventSource` создаёт `MeterListener`, подписывается на инструменты, **агрегирует в процессе** (Counter → сумма/rate, Histogram → перцентили, ObservableGauge → callback раз в интервал) и шлёт по одному событию на интервал.
4. Стоимость: колбэки observable-инструментов + одно событие/сек на инструмент. Пренебрежимо — поэтому это безопасно запускать в prod.

Observable-инструменты runtime читают внутренние счётчики: `GC.GetGCMemoryInfo()`, `GC.CollectionCount`, `ThreadPool.PendingWorkItemCount`, `Monitor.LockContentionCount`, `Environment.CpuUsage` (.NET 9).

## 4. История и сравнение платформ

- **.NET Framework:** Windows Performance Counters (`.NET CLR Memory`, `% Time in GC`) через perfmon — машинно-глобальные, требуют регистрацию.
- **.NET Core 3.0:** EventCounters + `dotnet-counters`, кросс-платформенно.
- **.NET 6:** Meter API; **.NET 8:** встроенные метрики ASP.NET Core/Kestrel/HttpClient на Meter.
- **.NET 9:** Meter `System.Runtime` с именами по OTel semantic conventions (`dotnet.gc.collections`, `dotnet.process.cpu.time`, `dotnet.thread_pool.queue.length` …); для ≤ .NET 8 тул автоматически показывает старые EventCounters (`% Time in GC`, `Allocation Rate`).
- **.NET 10:** `dnx dotnet-counters monitor -p 1234` — одноразовый запуск без установки.
- **.NET 11:** ⚠️ новых runtime-метрик не подтверждено — сверить с [built-in metrics](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime).

## 5. Пример C# / IL

Собственная бизнес-метрика, которую видит и `dotnet-counters`, и OTel:

```csharp
using System.Diagnostics.Metrics;

public sealed class CheckoutMetrics
{
    public static readonly Meter Meter = new("Shop.Checkout", "1.0");
    private static readonly Counter<long> Orders =
        Meter.CreateCounter<long>("shop.orders.created", unit: "{order}");
    private static readonly Histogram<double> PaymentLatency =
        Meter.CreateHistogram<double>("shop.payment.duration", unit: "s");

    public static void OrderCreated(string channel) =>
        Orders.Add(1, new KeyValuePair<string, object?>("channel", channel)); // низкая кардинальность!

    public static void Payment(TimeSpan t) => PaymentLatency.Record(t.TotalSeconds);
}
```

```bash
dotnet-counters monitor -n Shop.Api --counters Shop.Checkout,System.Runtime[dotnet.gc.pause.time,dotnet.thread_pool.queue.length]
dotnet-counters collect -p 4242 --format csv -o baseline.csv --refresh-interval 5 \
  --counters System.Runtime,Microsoft.AspNetCore.Hosting
```

Ожидаемое наблюдение: при отсутствии слушателя `Orders.Add` — почти no-op (проверка `Enabled`); при подключённом тулe — агрегат раз в интервал.

## 6. Схема

```mermaid
sequenceDiagram
    participant T as dotnet-counters
    participant IPC as Diagnostic port
    participant ES as MetricsEventSource
    participant ML as MeterListener
    participant I as Instruments (Counter/Histogram/Observable)
    T->>IPC: CollectTracing(System.Diagnostics.Metrics, interval=1s)
    IPC->>ES: enable
    ES->>ML: subscribe to Meters
    I-->>ML: Add/Record (aggregate in-proc)
    loop every interval
        ML->>ES: snapshot aggregates
        ES-->>T: EventPipe event
    end
```

## 7. Частые ошибки

- Ожидать «где в коде» — это не профайлер.
- Высокая кардинальность тегов в своих метриках (userId, URL с id) → память и экспорт взрываются.
- Сравнивать `working_set` с GC heap: разница = native, JIT, стеки потоков, mapped files.
- Путать `dotnet.gc.heap.total_allocated` (накопительный, нужен rate) с размером кучи.
- Нет доступа к процессу в контейнере: разный `TMPDIR`, другой user, `DOTNET_EnableDiagnostics=0`.
- Не сохранять baseline — без «нормы» нельзя сказать, что значение аномальное.

## 8. Применение в проектах

- **ASP.NET Core:** `Microsoft.AspNetCore.Hosting` (`http.server.request.duration`, `http.server.active_requests`), `Microsoft.AspNetCore.Server.Kestrel` (`kestrel.active_connections`, `kestrel.queued_connections`, `kestrel.tls_handshake.duration`), `Microsoft.AspNetCore.RateLimiting`.
- **Микросервисы:** `dotnet-counters collect` в CI нагрузочного теста → CSV как артефакт и regression gate; в prod те же метрики экспортирует OTel (см. [[08 — Performance Engineering/Topics/opentelemetry|OpenTelemetry]]).
- **Umbraco:** снимать baseline во время publish больших веток и Examine rebuild: gen2/LOH и ThreadPool queue показывают, мешает ли фоновая работа фронтовым запросам.

> [!tip] Архитектору
> Набор «golden runtime metrics» (CPU, GC pause, ThreadPool queue, lock contention, active requests, p99) должен быть одинаков для всех сервисов и уже быть в OTel-дашборде — `dotnet-counters` нужен, когда дашборда нет или нужна секундная детализация.

## 9. Практическое задание

1. `dotnet tool install -g dotnet-counters` (или `dnx dotnet-counters`), `dotnet-counters ps`.
2. Запусти API из [[08 — Performance Engineering/Topics/production-performance-troubleshooting|runbook]] и `dotnet-counters monitor -p <PID> --counters System.Runtime,Microsoft.AspNetCore.Hosting`.
3. Нагрузка на `/starve`, затем на `/cpu`, затем на `/leak`. Для каждого режима запиши 3 метрики, которые однозначно его выдают.
4. Добавь `CheckoutMetrics` и посмотри её в `monitor`; затем добавь тег `userId` и посмотри на память процесса — объясни.
5. `collect --format json` за 60 s, построй график rate `total_allocated` (байт/с).

## 10. Senior/Lead вопросы

- Какие 5 counters ты смотришь первыми и что значит каждая комбинация?
- Почему `ThreadPool queue length` растёт раньше, чем `thread count`?
- Чем Meter отличается от EventCounter и почему в .NET 9 сменили имена?
- Какой overhead у `monitor` в prod и чем он ограничен?

## 11. Официальные источники

- [dotnet-counters](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-counters) (проверено 2026-12-18)
- [Built-in metrics: runtime](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime) · [ASP.NET Core metrics](https://learn.microsoft.com/en-us/aspnet/core/log-mon/metrics/built-in)
- [Metrics instrumentation](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/metrics-instrumentation)
- [Microsoft Learn for .NET](https://learn.microsoft.com/ru-ru/dotnet/)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]] · [[08 — Performance Engineering/Topics/eventpipe|EventPipe]]
- [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation GC]]
- [[Observability]] · [[13 — Observability и OpenTelemetry для отказов]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить путь метрики от `Add()` до экрана тула.
- [ ] Различаю три поломки (starvation / CPU / leak) только по counters.
- [ ] Сохранил baseline своего сервиса в CSV.
- [ ] Написал свою Meter-метрику с осмысленными тегами.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
