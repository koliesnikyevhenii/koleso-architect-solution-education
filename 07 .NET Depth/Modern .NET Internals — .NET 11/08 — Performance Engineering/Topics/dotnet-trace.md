---
title: "dotnet-trace"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# dotnet-trace

> [!summary] Коротко
> dotnet-trace — главный кросс-платформенный инструмент «**где** тратится время и аллокации» в [[08 — Performance Engineering/00 — Performance Engineering]]. Он включает провайдеры EventPipe в живом процессе (или с его старта), пишет `.nettrace` и даёт стеки, GC-события, JIT, исключения, contention, HTTP/DB-активности. Профили выбираются под вопрос: стек-семплы, GC, БД.

## 1. Что это такое

CLI поверх diagnostic IPC. Команды (тул 10.x): `collect`, `collect-linux`, `convert` (`NetTrace`/`Speedscope`/`Chromium`), `ps`, `list-profiles`, `report <file> topN`.

Профили `collect` (проверено на learn.microsoft.com, 2026-12-18):

| Профиль | Что даёт | Overhead |
|---|---|---|
| `dotnet-common` | GC, loader, JIT, exceptions, threading, IL→native map (`Microsoft-Windows-DotNETRuntime:0x100003801D:4`) | низкий |
| `dotnet-sampled-thread-time` | стеки всех managed-потоков ~1 kHz | средний |
| `gc-collect` | только GC start/stop | очень низкий |
| `gc-verbose` | GC + allocation sampling (~каждые 100 KB) | средний |
| `database` | ADO.NET + EF Core команды | низкий/средний |

Без параметров = `dotnet-common` + `dotnet-sampled-thread-time`. Старого `cpu-sampling` у `collect` больше нет: он вводил в заблуждение — семплировал все потоки, а не только на CPU.

## 2. Зачем это нужно

Counters сказали «CPU 90 %» или «gen0 GC 50/s» — trace показывает **какие методы** и **какие типы/стеки аллоцируют**. Также: медленный старт (JIT, assembly load), исключения-невидимки (first-chance), lock contention со стеком владельца, долгие SQL-команды.

## 3. Как работает под капотом

- Тул шлёт IPC-команду `CollectTracing*` (⚠️ номер версии команды зависит от тула/runtime) с конфигурацией провайдеров (имя : keywords : level : args). Runtime создаёт **EventPipe session** с буфером (`--buffersize`, по умолчанию 256 MB). Режим переполнения: `Drop` (по умолчанию) или `Block` (тул 10.0.750501+, нужен **runtime .NET 11+**: потоки ждут место в буфере — без потерь, но приложение замедляется).
- `Microsoft-DotNETCore-SampleProfiler`: отдельный поток раз в ~1 ms **приостанавливает** managed-потоки и снимает стеки (интервал: `DOTNET_EventPipeThreadSamplingRate`). Поэтому это «sampled thread time»: ожидающий поток тоже даёт семпл в `WaitHandle.Wait`/`Monitor.Enter`. Для чистого on-CPU нужен ETW (Windows, PerfView) или `collect-linux` (perf_events, kernel ≥ 6.4, root, .NET 10+, нативные кадры).
- В конце сессии runtime шлёт **rundown** (карту методов и модулей) — без него адреса JIT-кода не резолвятся. Поэтому остановка может занимать минуты, а `Ctrl+C`-убийство процесса даёт «битые» стеки.
- `-- <command>` или `--diagnostic-port` + `DOTNET_DiagnosticPorts` позволяют стартовать трассу **до** `Main` (startup, binder errors).

## 4. История и сравнение платформ

- **.NET Framework:** ETW only: PerfView/WPR/xperf, kernel-провайдеры, admin.
- **.NET Core 2.x на Linux:** `perfcollect` (perf + LTTng) — сложная установка.
- **.NET Core 3.0:** EventPipe + `dotnet-trace`, формат `nettrace`.
- **.NET 5:** запуск дочернего процесса `--`, diagnostic ports.
- **.NET 10 (тул 10.x):** `collect-linux`, профили `dotnet-common`/`dotnet-sampled-thread-time`, удалён `cpu-sampling` у `collect`.
- **.NET 11:** `--buffering-mode Block` поддерживается runtime 11+.

## 5. Пример C# / IL

Свой провайдер, чтобы размечать фазы в трассе:

```csharp
using System.Diagnostics.Tracing;

[EventSource(Name = "Shop-Import")]
public sealed class ImportEventSource : EventSource
{
    public static readonly ImportEventSource Log = new();
    [Event(1, Level = EventLevel.Informational)] public void BatchStart(int size) => WriteEvent(1, size);
    [Event(2, Level = EventLevel.Informational)] public void BatchStop(int size)  => WriteEvent(2, size);
}

// в коде импорта
ImportEventSource.Log.BatchStart(rows.Count);
Process(rows);
ImportEventSource.Log.BatchStop(rows.Count);
```

```bash
dotnet-trace collect -p 4242 --providers Shop-Import --profile dotnet-common,dotnet-sampled-thread-time --duration 00:00:00:30
dotnet-trace collect -p 4242 --profile gc-verbose -o alloc.nettrace          # кто аллоцирует
dotnet-trace collect -p 4242 --profile database                               # SQL-команды
dotnet-trace collect -- dotnet exec bin/Release/net11.0/Shop.Api.dll          # со старта
dotnet-trace report trace.nettrace topN -n 15 --inclusive
dotnet-trace convert trace.nettrace --format Speedscope
```

Ожидаемое наблюдение: в PerfView «Events» видны `Shop-Import/BatchStart|Stop`; в «Thread Time (with StartStop Activities)» время группируется по активностям.

## 6. Схема

```mermaid
flowchart LR
    Q{Вопрос} -->|где CPU/время| P1["dotnet-common + sampled-thread-time"]
    Q -->|кто аллоцирует| P2["gc-verbose"]
    Q -->|GC паузы| P3["gc-collect"]
    Q -->|SQL| P4["database"]
    Q -->|on-CPU + native, Linux| P5["sudo dotnet-trace collect-linux"]
    P1 & P2 & P3 & P4 & P5 --> N[".nettrace"]
    N --> V1["PerfView / VS (Windows)"]
    N --> V2["convert → speedscope / Chromium"]
    N --> V3["report topN / TraceEvent API"]
```

## 7. Частые ошибки

- Читать sampled-thread-time как CPU: «горячий» `Monitor.Wait` — это ожидание, а не работа. Смотри exclusive time и фильтруй wait-кадры.
- Трасса 10 минут с `gc-verbose` на нагруженном prod → гигабайты, дропы событий, overhead. Нужно 15–60 s под репрезентативной нагрузкой.
- Убить процесс до rundown → `?!` вместо имён методов.
- Профилировать Debug-сборку или первые секунды (Tier-0 JIT, не прогретый PGO).
- Конвертировать в speedscope и удалить `.nettrace` — конверсия необратима.
- На Linux — разный `TMPDIR` у тула и приложения → таймаут подключения.

## 8. Применение в проектах

- **ASP.NET Core:** провайдеры `Microsoft-AspNetCore-Hosting`, `Microsoft.AspNetCore` (DiagnosticSource) и `System.Net.Http` дают границы запросов; в PerfView — «Thread Time (with StartStop Activities)» показывает время внутри конкретного запроса, включая `await`.
- **Микросервисы:** в k8s — через `dotnet-monitor` `/trace?pid=…&durationSeconds=30&profile=Cpu` или collection rule; артефакт в blob storage.
- **Umbraco:** trace во время медленного рендера страницы: обычно видно `IPublishedContent`-обходы, ModelsBuilder-свойства в циклах, Examine-запросы, сериализацию Block List; профиль `database` ловит N+1 к `umbracoNode`/`cmsContentNu`.

> [!tip] Архитектору
> Trace — инструмент доказательства для ADR «оптимизируем X»: прикладывай flame graph «до/после». И закладывай в платформу возможность снять 30-секундную трассу в prod без shell (dotnet-monitor + RBAC).

## 9. Практическое задание

1. Возьми `/cpu` и `/starve` из [[08 — Performance Engineering/Topics/production-performance-troubleshooting|runbook]].
2. `dotnet-trace collect -p <PID> --duration 00:00:00:20` под нагрузкой `/cpu` → `report topN -n 10` → найди метод цикла (exclusive).
3. То же под `/starve`: сравни — топ будет `Thread.Sleep`/`Task.Wait`, CPU при этом низкий. Объясни, почему sampler всё равно их показывает.
4. `--profile gc-verbose` на `/leak` → PerfView «GC Heap Alloc Ignore Free (Coarse Sampling)» → тип `byte[]` и стек.
5. Добавь `ImportEventSource`, сними трассу с `--providers Shop-Import`, найди события.
6. Если есть Linux с kernel ≥ 6.4: `sudo dotnet-trace collect-linux -p <PID>` и сравни on-CPU картину с sampled thread time.

## 10. Senior/Lead вопросы

- Почему профиль `cpu-sampling` удалили и чем заменить?
- Что такое rundown и почему без него стеки нерезолвятся?
- Как снять трассу старта приложения в контейнере?
- Когда выбрать `Block` buffering и чем рискуешь?

## 11. Официальные источники

- [dotnet-trace](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-trace) (проверено 2026-12-18)
- [Well-known event providers](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/well-known-event-providers) · [Runtime events](https://learn.microsoft.com/en-us/dotnet/fundamentals/diagnostics/runtime-events)
- [EventPipe](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/eventpipe) · [PerfView](https://github.com/microsoft/perfview)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/eventpipe|EventPipe]] · [[08 — Performance Engineering/Topics/cpu-profiling|CPU Profiling]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]] · [[08 — Performance Engineering/Topics/perfview|PerfView]]
- [[11 — Practical Labs/15--profile-asp-net-core-api]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Подбираю профиль под вопрос без шпаргалки.
- [ ] Отличаю thread time от CPU time в трассе.
- [ ] Снял трассу со старта и с работающего процесса.
- [ ] Добавил свой EventSource и нашёл его события.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
