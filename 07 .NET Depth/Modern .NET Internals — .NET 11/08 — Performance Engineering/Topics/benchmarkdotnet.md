---
title: "BenchmarkDotNet"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# BenchmarkDotNet

> [!summary] Коротко
> Здесь — **как BenchmarkDotNet устроен внутри**: генерация отдельного проекта, движок стадий (jitting → pilot → overhead → warmup → actual), вычитание overhead, unroll, toolchains, статистика. Практика написания и чтения бенчмарков, типичные ошибки и встраивание в процесс команды — в уроке [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование, урок 4 — BenchmarkDotNet]]; здесь их не повторяем. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Библиотека и harness для микробенчмарков .NET (используется в `dotnet/runtime` и `dotnet/performance`). Контракт для пользователя: метод с `[Benchmark]` вызывается многократно в изолированном процессе, результат — распределение времени одной операции с доверительным интервалом и диагностикой (память, asm, threading, exceptions, EventPipe-профиль). Версия на момент записи — линейка **0.15.x** ⚠️ (проверь `dotnet list package`; поддержка `RuntimeMoniker.Net11_0` зависит от версии ⚠️).

## 2. Зачем это нужно

`Stopwatch` в цикле измеряет смесь Tier-0 кода, JIT, GC, таймерной погрешности и dead-code elimination. BDN решает это **методологически**: отдельный процесс на job (чистый JIT/GC-state), прогрев до steady state (Tier-1 + PGO), вычитание стоимости пустого вызова, статистика с outlier-ами. Для архитектора это способ превратить спор «а что быстрее» в воспроизводимый артефакт.

## 3. Как работает под капотом

1. **Build:** `BenchmarkRunner.Run<T>()` (или `BenchmarkSwitcher` с `--filter`) для каждого Job генерирует **auto-generated проект** (`*.Benchmarks-<id>`) с `Program`, который ссылается на вашу сборку, и билдит его в Release (`CsProjCoreToolchain`). Альтернативы: `InProcessEmitToolchain` (без отдельного процесса — быстрее, но менее изолированно), `NativeAotToolchain`, `MonoToolchain`, `WasmToolchain`.
2. **Codegen делегата:** вокруг benchmark-метода генерируется `WorkloadActionUnroll` — цикл, в котором вызов повторён **UnrollFactor = 16** раз (снижает вклад инструкций цикла), и такая же `OverheadAction` с пустым методом той же сигнатуры. Возвращаемое значение потребляется `Consumer`-ом (volatile-запись) — против DCE.
3. **Engine stages** (видны в логе): `OverheadJitting`, `WorkloadJitting` → `WorkloadPilot` (подбор `InvocationCount`, чтобы итерация длилась ~`IterationTime` = 500 ms по умолчанию ⚠️) → `OverheadWarmup`/`OverheadActual` → `WorkloadWarmup` (до стабилизации, учитывает tiering) → `WorkloadActual` (обычно 15–100 итераций, автостоп по точности) → `WorkloadResult = Actual − median(Overhead)`.
4. **Статистика:** outliers удаляются (по умолчанию только верхние), `Error` = половина 99.9 % CI, `Median`, `Ratio` относительно `Baseline`. `RunStrategy.Throughput` (по умолчанию), `ColdStart` (без прогрева — для startup), `Monitoring` (для длинных операций).
5. **Диагносты** подключаются как дополнительные запуски/хуки: `MemoryDiagnoser` (отдельная итерация с подсчётом байт), `DisassemblyDiagnoser` (ClrMD-чтение JIT-кода после прогона), `ThreadingDiagnoser`, `ExceptionDiagnoser`, `EventPipeProfiler` (`.nettrace` на бенчмарк), `InliningDiagnoser`/`TailCallDiagnoser` (ETW, Windows).

## 4. История и сравнение платформ

- **2013–2016:** Андрей Акиньшин начинает BDN; становится проектом .NET Foundation.
- **.NET Framework:** работает (`net48` jobs), можно сравнивать Framework vs .NET в одном прогоне.
- **.NET Core 2.x+:** multi-runtime jobs (`--runtimes net48 net8.0 net10.0`), используется в репозитории `dotnet/performance` для отслеживания регрессий runtime.
- **2023–2025:** NativeAOT toolchain, Wasm, улучшения статистики; ⚠️ точные изменения 0.14 → 0.15 сверь в release notes.
- Альтернативы: `dotnet/performance` + `ResultsComparer`, NBench (устар.), Crank (макро-бенчмарки ASP.NET), NBomber/k6 (нагрузка).

## 5. Пример C# / IL

Кросс-рантайм сравнение — то, ради чего курс Internals нужен BDN:

```csharp
[MemoryDiagnoser, DisassemblyDiagnoser(maxDepth: 1, exportGithubMarkdown: true)]
[HideColumns("Error", "StdDev")]
public class SumBench
{
    private int[] _data = default!;
    [Params(1_000, 1_000_000)] public int N;
    [GlobalSetup] public void Setup() => _data = Enumerable.Range(0, N).ToArray();

    [Benchmark(Baseline = true)] public int Loop() { var s = 0; foreach (var x in _data) s += x; return s; }
    [Benchmark] public int Linq() => _data.Sum();                       // .NET 8+: векторизован
}
```

```bash
dotnet run -c Release -f net11.0 -- --filter '*SumBench*' --runtimes net10.0 net11.0
dotnet run -c Release -- --filter '*SumBench*' --envVars DOTNET_TieredPGO:0     # влияние PGO
dotnet run -c Release -- --filter '*SumBench*' --profiler EP                     # EventPipe trace на бенчмарк
dotnet run -c Release -- --list flat
```

Ожидаемое наблюдение: `Linq` (`Enumerable.Sum` для `int[]` векторизован в новых версиях) может обогнать ручной цикл; asm покажет SIMD-инструкции (`vpaddd`) — зависит от CPU (AVX2/AVX-512) и версии runtime.

## 6. Схема

```mermaid
flowchart TD
    R["BenchmarkRunner / Switcher"] --> G["Генерация проекта на Job"]
    G --> B["dotnet build -c Release"]
    B --> P["Отдельный процесс"]
    P --> J["Jitting: overhead + workload"]
    J --> PI["Pilot: InvocationCount"]
    PI --> OV["Overhead warmup/actual"]
    OV --> W["Workload warmup (tiering → Tier1/PGO)"]
    W --> A["Workload actual × N итераций"]
    A --> S["Result = Actual − Overhead → outliers → CI"]
    S --> D["Diagnosers: Memory / Disasm / EventPipe"]
    D --> X["Exporters: md / csv / html / json"]
```

## 7. Частые ошибки

(Методологические ошибки разобраны в уроке 4 Метапрограммирования; здесь — про механику.)
- `InProcess` toolchain для сравнения runtime-ов — невозможно, процесс один.
- Ожидать, что `[IterationSetup]` бесплатен: он ломает unroll и делает InvocationCount = 1 → наносекундные методы неизмеряемы.
- Сравнивать результаты из разных машин/прогонов без фиксации окружения (BDN печатает его в шапке — сохраняй).
- Глобальный `DOTNET_*` в окружении (например, `DOTNET_TieredCompilation=0` для другого эксперимента) тихо меняет все бенчмарки.
- Запуск в контейнере/VM с шумными соседями и турбобустом без оговорок.

## 8. Применение в проектах

- **ASP.NET Core:** бенчмарки сериализации (`JsonSerializerContext` vs reflection), маппинга, валидации, middleware-логики, выбора коллекций; макро-уровень — Crank/k6, не BDN.
- **Микросервисы:** BDN-проект в репо + nightly CI-прогон с экспортом JSON и сравнением (`ResultsComparer` из `dotnet/performance` ⚠️ или собственный скрипт) → регрессии ловятся до релиза. Порог — по `Error`, не «на глаз».
- **Umbraco:** бенчмарки property value converters, своих `IPublishedContent`-расширений, сериализации Block List — изолируй от БД (фейковые данные), иначе меряешь I/O.

> [!tip] Архитектору
> Требуй BDN-артефакт (таблица + окружение + asm/allocations) в PR, который заявляет оптимизацию, и в ADR о выборе библиотеки. Это дешёвая страховка от «оптимизаций», которые ухудшают код без выигрыша.

## 9. Практическое задание

1. Запусти `SumBench` с `--runtimes net10.0 net11.0`, сохрани `BenchmarkDotNet.Artifacts/results/*.md`.
2. Найди в логе стадии `WorkloadPilot`, `OverheadActual`, `WorkloadWarmup`; посчитай InvocationCount и объясни его.
3. Повтори с `--envVars DOTNET_TieredPGO:0` и `DOTNET_TieredCompilation:0`: как изменились warmup и результат?
4. `--profiler EP` → открой `.nettrace` в PerfView/speedscope.
5. Сравни `InProcessEmitToolchain` vs default по времени прогона и по результатам.

## 10. Senior/Lead вопросы

- Зачем BDN вычитает overhead и что такое unroll factor?
- Почему каждый job — отдельный процесс?
- Как tiered compilation и PGO влияют на warmup и что делает BDN, чтобы мерить steady state?
- Чем BDN не подходит для оценки производительности сервиса целиком?

## 11. Официальные источники

- [benchmarkdotnet.org — How it works](https://benchmarkdotnet.org/articles/guides/how-it-works.html)
- [BenchmarkDotNet GitHub](https://github.com/dotnet/BenchmarkDotNet) · [dotnet/performance](https://github.com/dotnet/performance)
- [Andrey Akinshin — Pro .NET Benchmarking](https://aakinshin.net/prodotnetbenchmarking/)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование: урок 4 — BenchmarkDotNet (практика)]]
- [[08 — Performance Engineering/Topics/microbenchmarking|Microbenchmarking]] · [[08 — Performance Engineering/Topics/memory-diagnoser|Memory Diagnoser]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser|Disassembly Diagnoser]]
- [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [[11 — Practical Labs/09--dynamic-pgo-benchmark]] · [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю стадии движка BDN и формулу результата.
- [ ] Запустил multi-runtime сравнение и сохранил окружение.
- [ ] Понимаю влияние toolchain и env vars на результат.
- [ ] Использовал EventPipe-профайлер внутри BDN.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
