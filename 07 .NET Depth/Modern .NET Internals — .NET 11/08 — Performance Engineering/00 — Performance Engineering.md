---
title: "Performance Engineering"
status: not-started
difficulty: senior
estimated_hours: 22
week: 8
tags: [dotnet-internals, performance-engineering]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 8. Performance Engineering

> [!summary] Фокус недели
> Превратить знания о CLR, GC, JIT, ThreadPool и async из глав 01–07 в **рабочий процесс**: измерить → локализовать → доказать механизм → исправить → подтвердить тем же измерением. Главный результат — личный runbook «симптом → инструмент → команда → на что смотреть» для ASP.NET Core / Umbraco сервисов в Kubernetes и на IIS.

## Результат недели

К концу недели ты без конспекта: (1) по 5–6 runtime-метрикам классифицируешь инцидент (CPU / wait / GC / leak / crash); (2) снимаешь и читаешь trace, gcdump и dump; (3) пишешь BenchmarkDotNet-бенчмарк и объясняешь результат через asm и allocations; (4) формулируешь требования к diagnosability платформы (OTel, dotnet-monitor, политика дампов) как ADR.

> [!warning] Уровень утверждений
> Оптимизация начинается с проверяемой гипотезы и профиля. Микробенчмарк отвечает на узкий вопрос, нагрузочный тест — на поведение системы. Команды и профили тулов проверены по learn.microsoft.com 2026-12-18 (dotnet-trace 10.x, dotnet-counters 9.x+); места, не подтверждённые источником, помечены ⚠️.

## Учебные темы

- [ ] [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]]
- [ ] [[08 — Performance Engineering/Topics/microbenchmarking|Microbenchmarking]]
- [ ] [[08 — Performance Engineering/Topics/memory-diagnoser|Memory Diagnoser]]
- [ ] [[08 — Performance Engineering/Topics/disassembly-diagnoser|Disassembly Diagnoser]]
- [ ] [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]]
- [ ] [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]]
- [ ] [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]]
- [ ] [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]]
- [ ] [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]]
- [ ] [[08 — Performance Engineering/Topics/perfview|PerfView]]
- [ ] [[08 — Performance Engineering/Topics/eventpipe|EventPipe]]
- [ ] [[08 — Performance Engineering/Topics/opentelemetry|OpenTelemetry]]
- [ ] [[08 — Performance Engineering/Topics/cpu-profiling|CPU Profiling]]
- [ ] [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]]
- [ ] [[08 — Performance Engineering/Topics/asp-net-core-performance|ASP.NET Core Performance]]
- [ ] [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]]

## Модель раздела

Вся диагностика .NET строится на трёх слоях с возрастающей ценой и детальностью и на одном «порте управления» процесса:

```mermaid
flowchart TB
    subgraph Proc["Процесс .NET (CoreCLR)"]
        RT["Runtime: GC · JIT · ThreadPool · Loader"]
        APP["Код: ASP.NET Core · EF Core · Umbraco · ваш код"]
        MET["Meters / EventSources / ActivitySources"]
        EP["EventPipe (сессии, буферы)"]
        IPC["Diagnostic port (UDS / named pipe)"]
        RT --> MET
        APP --> MET
        MET --> EP
        EP --> IPC
    end
    MET -->|"OTel SDK, всегда"| OTEL["OTLP → Collector → дашборды/алерты"]
    IPC -->|"секунды, ~0 overhead"| C["dotnet-counters"]
    IPC -->|"минуты, единицы %"| T["dotnet-trace · PerfView · BDN EventPipeProfiler"]
    IPC -->|"пауза gen2 GC"| G["dotnet-gcdump"]
    IPC -->|"заморозка, секреты"| D["dotnet-dump → SOS / ClrMD"]
    IPC --> MON["dotnet-monitor (HTTP API + триггеры, k8s sidecar)"]
    BDN["BenchmarkDotNet: Memory/Disassembly diagnosers"] -.->|"лаборатория, не prod"| APP
```

| Угол анализа | Что записать |
|---|---|
| Контракт | Что гарантирует инструмент/API (метрика, событие, формат), а что — деталь реализации (набор событий, layout) |
| Реализация | EventPipe, diagnostic IPC, createdump + DAC, MeterListener, ActivityListener, ClrMD |
| Наблюдение | counters → trace → gcdump/dump; BDN + asm для локального механизма |
| Production | Стоимость инструмента (overhead, пауза, размер, PII), доступ в контейнере, runbook |

### Дерево решений (короткая версия runbook)

| Симптом | Первый инструмент | Команда | На что смотреть |
|---|---|---|---|
| CPU высокий | dotnet-trace | `dotnet-trace collect -p <PID> --duration 00:00:00:30` | exclusive top, flame graph |
| Latency ↑, CPU низкий | dotnet-counters → dump | `--counters System.Runtime` → `dotnet-dump collect --type Mini` | `thread_pool.queue.length`, `pstacks`, `syncblk` |
| Память растёт | dotnet-gcdump ×2 | `dotnet-gcdump collect -p <PID>` | diff, путь к корню |
| Много GC / паузы | dotnet-trace | `--profile gc-verbose` | типы и стеки аллокаций, GCStats |
| Краш / OOM | env + dump | `DOTNET_DbgEnableMiniDump=1` | `pe -lines`, `analyzeoom` |
| Медленный SQL | dotnet-trace | `--profile database` | длительность команд, N+1 |

Полная версия — [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]].

## Порядок чтения

1. **Измерение в лаборатории (≈ 4 ч):** BenchmarkDotNet (механика) → Microbenchmarking (что искажает) → Memory Diagnoser → Disassembly Diagnoser. Перед этим пройди практический [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|урок 4 Метапрограммирования]] — здесь его не повторяем.
2. **Фундамент диагностики (≈ 1 ч):** EventPipe — на нём построено всё дальнейшее.
3. **Инструменты prod (≈ 6,5 ч):** dotnet-counters → dotnet-trace → dotnet-gcdump → dotnet-dump → SOS → PerfView.
4. **Методики (≈ 2,5 ч):** CPU Profiling → Memory Profiling.
5. **Система (≈ 5 ч):** OpenTelemetry → ASP.NET Core Performance → **Production Performance Troubleshooting** (итог главы).

Итого темы ≈ 19 ч + лабораторные ≈ 3 ч.

## Ключевые числа и дефолты (проверяй на своей версии)

| Что | Значение | Источник / статус |
|---|---|---|
| `dotnet-trace` профиль по умолчанию | `dotnet-common` + `dotnet-sampled-thread-time` | learn.microsoft.com, 2026-12-18 |
| EventPipe буфер dotnet-trace | 256 MB, режим `Drop`; `Block` — runtime .NET 11+ | там же |
| Частота sampler-а стеков | ~1 kHz (`DOTNET_EventPipeThreadSamplingRate`) | там же |
| `collect-linux` | Linux kernel ≥ 6.4, root, .NET 10+, glibc ≥ 2.27 | там же |
| Runtime-метрики | Meter `System.Runtime` (.NET 9+), иначе EventCounters | learn.microsoft.com |
| LOH порог | 85 000 байт | GC docs |
| Allocation tick | ~100 KB на поток | runtime events ⚠️ |
| GC heap hard limit в контейнере | 75 % memory limit по умолчанию | GC config docs |
| Server GC + DATAS | по умолчанию для ASP.NET Core с .NET 9 | .NET 9 release notes |
| Типы дампов | Full / Heap / Mini / Triage (`DOTNET_DbgMiniDumpType` 4/2/1/3) | dotnet-dump docs |
| BDN unroll / iteration time | 16 / ~500 ms | BDN docs ⚠️ |

## Архитектору обязательно vs deep-dive

| Must know (архитектор / лид) | Deep-dive (по необходимости) |
|---|---|
| Дерево решений и стоимость каждого инструмента в prod | Формат nettrace, IPC-протокол |
| Golden runtime metrics + OTel-стандарт (имена, sampling, кардинальность) | Внутренности TraceEvent, GroupPats-магия PerfView |
| Diagnosability как NFR: dotnet-monitor, diagnostic port в k8s, политика дампов (PII) | 50+ SOS-команд, ClrMD-автоматизация |
| ThreadPool starvation, GC-давление, LOH, утечки — как распознать по метрикам | Чтение asm, bounds checks, PGO-эффекты |
| BDN-артефакт как требование к PR/ADR «оптимизация» | Статистика микробенчмарков, alignment, кэши |
| ASP.NET Core: async end-to-end, streaming, кэширование, пулы, AOT trade-offs | Kestrel/Pipelines internals |

## Практика

Лабораторные из [[11 — Practical Labs/00 — Practical Labs]], относящиеся к главе:
- [[11 — Practical Labs/15--profile-asp-net-core-api]] — основная лаба недели (counters + trace + gcdump на API).
- [[11 — Practical Labs/10--threadpool-starvation]] — starvation: counters → dump → `pstacks`.
- [[11 — Practical Labs/06--diagnose-memory-leak]] — утечка: gcdump diff → `gcroot`.
- Повтор с инструментами этой главы: [[11 — Practical Labs/08--jit-assembly]], [[11 — Practical Labs/09--dynamic-pgo-benchmark]], [[11 — Practical Labs/13--task-vs-valuetask-benchmark]].

Сквозной стенд недели — мини-API из [[08 — Performance Engineering/Topics/production-performance-troubleshooting|runbook]] с эндпоинтами `/starve`, `/cpu`, `/leak`, `/deadlock`. Фиксируй версии SDK, runtime, тулов (`dotnet-trace --version`), ОС, CPU, лимиты контейнера и команду запуска. Не превращай один замер в универсальное утверждение.

## Ошибки и анти-паттерны

- Оптимизировать до определения горячего пути (без профиля).
- Путать thread time и CPU time; allocation и retention; GC heap и working set.
- Снимать full dump в prod без учёта заморозки, memory limit и PII.
- Микробенчмарк как доказательство системного эффекта.
- «Hardening», выключающий всю диагностику (`DOTNET_EnableDiagnostics=0`), без альтернативы.
- Метрики с высокой кардинальностью тегов.

## Применение

- **ASP.NET Core:** baseline-метрики и бюджеты latency per endpoint; async end-to-end; streaming вместо буферизации; source-gen JSON и `LoggerMessage`; BDN-бенчмарки hot path в CI.
- **Микросервисы:** OTel везде (Collector, tail sampling), dotnet-monitor sidecar с collection rules, дампы на volume с RBAC, учёт CPU throttling и memory limits ↔ GC.
- **Umbraco:** профиль отдельно для фронта и back-office; output cache/CDN; HybridCache content cache (15+); Examine вместо обходов дерева; фоновые задачи под наблюдением. Общий чеклист масштабирования — [[dotnet-performance-tips-1m-users]].

## Вопросы Senior/Lead

- p99 вырос в 5 раз, CPU 20 %: последовательность действий и команд за 10 минут?
- Какие требования к diagnosability ты внесёшь в ADR новой платформы на k8s?
- Чем gcdump отличается от heap dump и когда какой выбрать в prod?
- Как доказать, что оптимизация дала эффект в системе, а не только в бенчмарке?
- Как OTel-метрики и `dotnet-trace` дополняют друг друга в инциденте?

## Источники

- [.NET diagnostics overview](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/) · [dotnet-trace](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-trace) · [dotnet-counters](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-counters) · [dotnet-dump](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)
- [dotnet-monitor](https://github.com/dotnet/dotnet-monitor) · [dotnet/diagnostics](https://github.com/dotnet/diagnostics) · [PerfView](https://github.com/microsoft/perfview)
- [benchmark](https://benchmarkdotnet.org/) · [dotnet/performance guidelines](https://github.com/dotnet/performance/blob/main/docs/microbenchmark-design-guidelines.md)
- [OpenTelemetry .NET](https://opentelemetry.io/docs/languages/dotnet/) · [ASP.NET Core best practices](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/best-practices)
- [runtime](https://github.com/dotnet/runtime) · [learn](https://learn.microsoft.com/ru-ru/dotnet/) · [dotnetos](https://dotnetos.org/) · [toub](https://devblogs.microsoft.com/dotnet/author/toub/)
- Книги: Konrad Kokosa — *Pro .NET Memory Management*; Andrey Akinshin — *Pro .NET Benchmarking*.

## Связанные заметки

- [[00 — Dashboard]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]
- [[Observability]] · [[13 — Observability и OpenTelemetry для отказов]] · [[dotnet-performance-tips-1m-users]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование: урок 4 — BenchmarkDotNet]]
- [[High-Performance Data Processing в .NET — курс/01 — Модель производительности обработки данных|HPDP: модель производительности]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторные 06, 10, 15 и сохранил условия эксперимента.
- [ ] Диагностировал 4 поломки сквозного стенда и написал runbook.
- [ ] Сопоставил с .NET Framework (ETW, perfmon, WinDbg) и современным .NET.
- [ ] Сформулировал diagnosability-требования для своей платформы (ADR-черновик).
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
