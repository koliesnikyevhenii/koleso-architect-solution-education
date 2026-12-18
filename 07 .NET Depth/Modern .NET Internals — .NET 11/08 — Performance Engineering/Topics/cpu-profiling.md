---
title: "CPU Profiling"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CPU Profiling

> [!summary] Коротко
> CPU profiling отвечает «какой код сжигает процессор». Ключевое различие: **on-CPU sampling** (ядро/PMU прерывает CPU и записывает стек — честное процессорное время) vs **thread-time sampling** (EventPipe sampler снимает стеки всех managed-потоков, включая ждущие — это wall-clock). Неправильно выбранная модель даёт неправильный вывод. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Типы профилирования:

| Метод | Как | Плюсы / минусы |
|---|---|---|
| Sampling on-CPU | ETW kernel profile (Windows, ~1 kHz), `perf` / `collect-linux` (Linux) | честный CPU, низкий overhead; нужен admin/root |
| Thread-time sampling | EventPipe `Microsoft-DotNETCore-SampleProfiler` (~1 ms) | без прав, кросс-платформенно; показывает и ожидание |
| Instrumentation | вставка хуков на вход/выход (VS Instrumentation, dotTrace Tracing) | точные счётчики вызовов; искажает короткие методы |
| Context-switch (thread time) | ETW CSwitch / `sched_switch` | off-CPU анализ: где и почему поток ждал |

Визуализации: call tree (inclusive/exclusive), **flame graph** (ширина = доля семплов), butterfly/caller-callee.

## 2. Зачем это нужно

CPU = деньги (vCPU в облаке) и latency (при насыщении растёт очередь). Типовые прод-находки: сериализация/десериализация, regex с backtracking, LINQ в hot path, логирование с интерполяцией строк при выключенном уровне, исключения как control flow, хэширование/криптография, GC (`% time in GC` — это тоже CPU), spin-wait в contention.

## 3. Как работает под капотом

- **On-CPU sampler:** таймер/PMU-прерывание на каждом ядре → снимок регистров + раскрутка стека. Для JIT-кода нужен маппинг адрес → метод: на Windows — ETW rundown событий `MethodLoadVerbose`, на Linux — perf map (`DOTNET_PerfMapEnabled=1` пишет `/tmp/perf-<pid>.map`) или его автоматическое включение в `collect-linux`.
- **EventPipe sampler:** поток sampler-а раз в `DOTNET_EventPipeThreadSamplingRate` (по умолчанию ~1 ms) suspends managed-потоки (как для GC) и снимает managed-стек. Поток в `Monitor.Wait`/`Socket` тоже даёт семпл → это **thread time**. В `.nettrace` нет kernel-событий context switch, поэтому PerfView не может разметить `BLOCKED_TIME` — CPU-подобную картину получают, исключая (`ExcPats`) кадры ожидания: `Monitor.Wait`, `WaitHandle`, `LowLevelLifoSemaphore`, `Thread.Sleep`.
- **Tiering:** первые вызовы идут в Tier-0 (медленный код), затем OSR/Tier-1 + Dynamic PGO. Профиль первых секунд не отражает steady state ([[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]], [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]).
- **Inlining:** заинлайненный метод не появится в стеке — его время уходит в вызывающего.

## 4. История и сравнение платформ

- **.NET Framework:** ETW + PerfView/WPA, VS Profiler, dotTrace, ANTS — Windows only.
- **.NET Core 2.x Linux:** `perfcollect` (perf + LTTng) — сложно, но честный on-CPU.
- **.NET Core 3.0+:** EventPipe sampler в `dotnet-trace` — просто, но thread-time.
- **.NET 10 (тул 10.x):** `dotnet-trace collect-linux` — perf_events + user_events (kernel ≥ 6.4, root, glibc ≥ 2.27): profile `cpu-sampling` = настоящий kernel CPU sampling, нативные кадры; у обычного `collect` профиль `cpu-sampling` убран, вместо него `dotnet-sampled-thread-time`.
- Сторонние: **Ultra** (ETW, Firefox Profiler UI, Windows) ⚠️ проверить актуальность; JetBrains dotTrace; VS Profiler «CPU Usage» (ETW on-CPU на Windows).

## 5. Пример C# / IL

Скрытый CPU-хог: логирование с интерполяцией и regex без кэша.

```csharp
public sealed class OrderValidator(ILogger<OrderValidator> log)
{
    public bool IsValid(string sku)
    {
        log.LogDebug($"Validating {sku} at {DateTime.UtcNow:O}");      // строка строится всегда!
        return Regex.IsMatch(sku, @"^([A-Z]+-?)+\d{3}$");              // backtracking-риск
    }
}

// Исправление
public sealed partial class OrderValidatorFixed(ILogger<OrderValidatorFixed> log)
{
    [GeneratedRegex(@"^[A-Z]+(?:-[A-Z]+)*\d{3}$", RegexOptions.None, matchTimeoutMilliseconds: 50)]
    private static partial Regex Sku();
    [LoggerMessage(Level = LogLevel.Debug, Message = "Validating {Sku}")]
    private partial void LogValidating(string sku);

    public bool IsValid(string sku) { LogValidating(sku); return Sku().IsMatch(sku); }
}
```

```bash
dotnet-trace collect -p <PID> --duration 00:00:00:30                 # thread time (по умолчанию)
dotnet-trace report trace.nettrace topN -n 15                          # exclusive
sudo dotnet-trace collect-linux -p <PID> --duration 00:00:00:30       # on-CPU (Linux, kernel ≥ 6.4)
# Windows: PerfView /ThreadTime collect  или  VS → Performance Profiler → CPU Usage
```

Ожидаемое наблюдение: в flame graph широкая «полка» `RegexInterpreter`/`DefaultInterpolatedStringHandler`; после фикса — исчезает, CPU на запрос падает.

## 6. Схема

```mermaid
flowchart LR
    S["CPU высокий"] --> W{"Windows?"}
    W -->|да| E["PerfView / VS CPU Usage<br/>(ETW on-CPU)"]
    W -->|Linux, kernel ≥ 6.4, root| L["dotnet-trace collect-linux<br/>(perf_events)"]
    W -->|нет прав / контейнер| P["dotnet-trace collect<br/>(thread time, фильтруй ожидания)"]
    E & L & P --> F["Flame graph → exclusive top → гипотеза"]
    F --> B["BenchmarkDotNet на изолированном методе"]
    B --> V["Повторный профиль под нагрузкой"]
```

## 7. Частые ошибки

- Читать thread-time как CPU и «оптимизировать» `Task.Delay`.
- Профилировать прогрев (Tier-0) или Debug-сборку.
- Смотреть только inclusive: `Main` = 100 % всегда. Нужен exclusive top + разворачивание вниз.
- Не учитывать inlining и tail calls — «пропавшие» методы.
- Сравнивать профили при разной нагрузке (RPS) — нормируй на запрос.
- Оптимизировать 2 % семплов вместо 40 %.

## 8. Применение в проектах

- **ASP.NET Core:** топ-кандидаты — JSON (используй source-generated `JsonSerializerContext`), routing/endpoint filters, логирование, `HttpClient` + TLS handshake (нет pooling), EF Core query compilation (compiled queries), auth (валидация JWT на каждом запросе — кэш ключей).
- **Микросервисы:** CPU limit в k8s + CFS throttling: профиль покажет «ничего», а latency плохая — смотри `container_cpu_cfs_throttled_seconds_total`. `DOTNET_ProcessorCount`/лимиты влияют на число GC heaps и ThreadPool.
- **Umbraco:** Razor-рендер с тяжёлыми `Descendants()`/`Children` в циклах, property value converters (Block List/Grid) на каждой странице, Examine-запросы без кэша; отдельный профиль back-office API vs frontend.

> [!tip] Архитектору
> Если CPU-профиль показывает сериализацию/логирование/regex в топе — это решение уровня стандартов платформы (source-gen JSON, `LoggerMessage`, `GeneratedRegex` как обязательные правила + анализаторы), а не точечный фикс.

## 9. Практическое задание

1. Подними оба варианта `OrderValidator` за флагом; нагрузи 60 s.
2. Сними thread-time профиль и (если доступно) on-CPU профиль — сравни топы.
3. Найди в flame graph (speedscope: `dotnet-trace convert --format Speedscope`) интерпретатор regex.
4. Изолируй метод в BenchmarkDotNet ([[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]]), подтверди выигрыш.
5. Нормируй: CPU-ms на 1000 запросов до/после.

## 10. Senior/Lead вопросы

- Почему EventPipe sampler показывает ожидающие потоки и как это учитывать?
- Как JIT-код резолвится в имена методов на Windows и на Linux?
- Как CFS throttling маскируется в CPU-профиле?
- Когда нужен instrumentation-профилировщик вместо sampling?

## 11. Официальные источники

- [Debug high CPU usage](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-highcpu)
- [dotnet-trace (collect-linux)](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-trace) (проверено 2026-12-18)
- [PerfView](https://github.com/microsoft/perfview) · [Brendan Gregg — Flame Graphs](https://www.brendangregg.com/flamegraphs.html)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/perfview|PerfView]] · [[08 — Performance Engineering/Topics/eventpipe|EventPipe]]
- [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/on-stack-replacement|OSR]]
- [[11 — Practical Labs/15--profile-asp-net-core-api]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Различаю on-CPU и thread-time и выбираю правильно.
- [ ] Читаю flame graph: exclusive top, caller/callee.
- [ ] Нашёл и подтвердил бенчмарком CPU-хог.
- [ ] Знаю, как профилировать в контейнере без root.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
