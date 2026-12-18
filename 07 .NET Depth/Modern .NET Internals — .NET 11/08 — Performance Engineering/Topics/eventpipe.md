---
title: "EventPipe"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# EventPipe

> [!summary] Коротко
> EventPipe — встроенная в CoreCLR кросс-платформенная подсистема трассировки: провайдеры (runtime, `EventSource`, Meter-ы) пишут события в per-thread буферы сессии, а сессия стримит их в файл `.nettrace`, в IPC-поток для внешнего тула или в in-process `EventListener`. На ней построены `dotnet-trace`, `dotnet-counters`, `dotnet-gcdump`, `dotnet-monitor` и BenchmarkDotNet `EventPipeProfiler`. Фундамент главы [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Компоненты:
- **Provider** — источник событий: `Microsoft-Windows-DotNETRuntime` (GC, JIT, loader, exceptions, contention, threadpool), `Microsoft-DotNETCore-SampleProfiler` (стеки), `Microsoft-Windows-DotNETRuntimeRundown`, любые `EventSource` (`Microsoft-AspNetCore-Hosting`, `System.Net.Http`, ваши), `System.Diagnostics.Metrics` (мост к Meter), `Microsoft-Diagnostics-DiagnosticSource` (мост к `DiagnosticSource`/`Activity`).
- **Session** — конфигурация (провайдеры: keywords bitmask + level + args), буфер, формат вывода. Одновременно до 64 сессий ⚠️.
- **Транспорт:** файл (`DOTNET_EnableEventPipe=1`, `DOTNET_EventPipeOutputPath`, `DOTNET_EventPipeConfig`), IPC-стрим (diagnostic port), in-proc `EventListener`.
- **Формат:** `nettrace` (`Nettrace` magic + блоки событий, metadata, stack-блоки) — читается библиотекой TraceEvent.

## 2. Зачем это нужно

ETW есть только на Windows и требует admin; LTTng на Linux тяжело ставить и не умел стеки managed-кода. EventPipe даёт **одинаковые** события на всех ОС, без прав (тот же пользователь), без нативного профайлера, и динамически включается/выключается в работающем процессе. Для архитектора это значит: диагностика контейнера не зависит от привилегий хоста.

## 3. Как работает под капотом

1. Тул по IPC шлёт `CollectTracing` → runtime создаёт сессию, вычисляет итоговую маску для каждого провайдера (OR по всем сессиям) и «включает» события: проверка `IsEnabled(level, keywords)` в местах эмиссии становится true.
2. Эмиссия: поток сериализует payload в свой **thread-local буфер** сессии (lock-free fast path); если нужен стек — делает managed stack walk (дорого!) и пишет stack-блок. Заполненные буферы уходят в очередь.
3. **Поток-flusher** (или поток IPC-стриминга) забирает буферы, сортирует по timestamp, пишет блоки в файл/сокет. Общий лимит памяти сессии = `--buffersize` (256 MB по умолчанию в dotnet-trace); при переполнении — `Drop` (события теряются, в трассе метка lost events) или `Block` (.NET 11+: поток-эмиттер ждёт).
4. SampleProfiler — отдельный поток, раз в ~1 ms suspends managed-потоки и пишет семпл стека.
5. При остановке — rundown: перечисление всех загруженных методов/модулей, чтобы адреса JIT-кода резолвились.

Стоимость: выключенное событие ≈ проверка флага; включённое — сериализация payload; со стеком — stack walk (микросекунды). Поэтому high-volume keywords (allocation tick, `GCSampledObjectAllocationHigh`, `Contention` с verbose) дороги, а `gc-collect` — почти бесплатен.

## 4. История и сравнение платформ

- **.NET Framework:** ETW (`EventSource` → ETW), WPR/PerfView, Windows only.
- **.NET Core 2.x:** на Linux — LTTng (`perfcollect`), без managed-стеков в событиях; EventPipe был внутренним и файловым.
- **.NET Core 3.0:** EventPipe + diagnostic IPC + `dotnet-trace`/`counters`; nettrace v4.
- **.NET 5:** diagnostic ports (connect/listen, старт трассировки до `Main`), `DOTNET_DiagnosticPorts`.
- **.NET 8:** `DOTNET_EnableDiagnostics_IPC/_Debugger/_Profiler` для гранулярного отключения.
- **.NET 10:** user_events-интеграция для `dotnet-trace collect-linux` (события runtime в perf-трассе ядра) ⚠️ детали механизма сверить.
- **.NET 11:** режим буферизации `Block` (без потерь).

## 5. Пример C# / IL

In-process подписка (`EventListener`) на runtime-события — например, логировать каждую GC дольше 50 ms:

```csharp
using System.Diagnostics.Tracing;

sealed class GcPauseListener : EventListener
{
    private const EventKeywords GC = (EventKeywords)0x1;
    private long _start;

    protected override void OnEventSourceCreated(EventSource source)
    {
        if (source.Name == "Microsoft-Windows-DotNETRuntime")
            EnableEvents(source, EventLevel.Informational, GC);
    }

    protected override void OnEventWritten(EventWrittenEventArgs e)
    {
        if (e.EventName == "GCSuspendEEBegin_V1") _start = e.TimeStamp.Ticks;
        else if (e.EventName == "GCRestartEEEnd_V1")
        {
            var ms = (e.TimeStamp.Ticks - _start) / TimeSpan.TicksPerMillisecond;
            if (ms > 50) Console.WriteLine($"Long GC pause: {ms} ms");
        }
    }
}
// static readonly GcPauseListener _l = new();  — держать ссылку всё время жизни
```

Трассировка с первой инструкции без тула (файловый режим):

```bash
DOTNET_EnableEventPipe=1 \
DOTNET_EventPipeOutputPath=/tmp/startup.nettrace \
DOTNET_EventPipeConfig='Microsoft-Windows-DotNETRuntime:0x18:5' \
dotnet MyApp.dll
```

Ожидаемое наблюдение: `startup.nettrace` с событиями Loader (0x8) + JIT (0x10) — время загрузки сборок и JIT старта.

## 6. Схема

```mermaid
flowchart LR
    subgraph Process["Процесс .NET"]
        P1["Runtime provider<br/>(GC/JIT/Loader)"] --> B["Per-thread buffers сессии"]
        P2["EventSource / Meter / DiagnosticSource"] --> B
        SP["SampleProfiler thread"] --> B
        B --> FL["Flush / stream thread"]
        P2 --> EL["EventListener (in-proc)"]
    end
    FL -->|"IPC: UDS / named pipe"| T["dotnet-trace / counters / gcdump / monitor"]
    FL -->|"DOTNET_EnableEventPipe"| F[".nettrace file"]
    T --> V["TraceEvent → PerfView / VS / speedscope"]
```

## 7. Частые ошибки

- Включать verbose-уровень всех keywords в prod — lost events и заметный overhead.
- `EventListener` в приложении, который делает тяжёлую работу в `OnEventWritten` — тормозит эмитирующие потоки (вызывается синхронно ⚠️ для in-proc).
- Оставить `DOTNET_EnableEventPipe=1` в prod-конфиге — файл растёт бесконечно.
- Hardening-гайд выключил `DOTNET_EnableDiagnostics=0` — и диагностика больше невозможна; лучше точечные `_Debugger=0`, `_Profiler=0`, оставив IPC.
- Ждать нативных стеков — EventPipe видит только managed-кадры (для нативных — `collect-linux`/ETW).

## 8. Применение в проектах

- **ASP.NET Core:** `Microsoft-AspNetCore-Hosting` + `Microsoft-Diagnostics-DiagnosticSource` дают границы запросов в трассе; OTel-экспорт метрик тоже читает Meter-ы через `MeterListener`, не через EventPipe — это разные пути одного API.
- **Микросервисы:** `dotnet-monitor` = HTTP-фасад над EventPipe + collection rules; в k8s — sidecar + shared volume для socket (`DOTNET_DiagnosticPorts=/diag/dotnet-monitor.sock`), `DOTNET_DiagnosticPorts` в режиме connect, чтобы monitor видел pod с самого старта.
- **Umbraco:** свой `EventSource` для длительных операций (импорт контента, rebuild индекса) → их видно в любой трассе и в `dotnet-counters` (через EventCounters/Meter).

> [!tip] Архитектору
> EventPipe + diagnostic port — это «порт управления» каждого .NET-сервиса. Решение о его доступности (sidecar, RBAC, network policy, `DOTNET_EnableDiagnostics_*`) — часть security- и operability-архитектуры платформы.

## 9. Практическое задание

1. Запусти приложение с файловым EventPipe (§5) и открой `startup.nettrace` в PerfView → Events: найди `AssemblyLoad` и `MethodJittingStarted`.
2. Подключи `GcPauseListener`, сделай нагрузку с аллокациями, сравни найденные паузы с `dotnet-counters` `dotnet.gc.pause.time`.
3. `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x4000:5` (contention) на коде с `lock` под нагрузкой — найди `ContentionStart/Stop`.
4. Сравни размер трассы и overhead (RPS) с `--profile gc-collect` и `--profile gc-verbose`.
5. Опционально: `DOTNET_DiagnosticPorts` + `dotnet-trace collect --diagnostic-port` для трассы старта.

## 10. Senior/Lead вопросы

- Чем EventPipe отличается от ETW и LTTng по модели и правам?
- Откуда берётся overhead и как его минимизировать?
- Что такое rundown и lost events?
- Как безопасно открыть diagnostic port в Kubernetes?

## 11. Официальные источники

- [EventPipe](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/eventpipe) · [Diagnostic port](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/diagnostic-port)
- [Well-known event providers](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/well-known-event-providers)
- [dotnet/diagnostics — IPC protocol](https://github.com/dotnet/diagnostics/blob/main/documentation/design-docs/ipc-protocol.md)
- [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/perfview|PerfView]]
- [[01 — CLR Architecture/Topics/stack-walking|Stack Walking]] · [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую путь события от провайдера до файла/тула.
- [ ] Включил трассировку старта без внешнего тула.
- [ ] Написал `EventListener` на runtime-события.
- [ ] Знаю, какие keywords дорогие.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
