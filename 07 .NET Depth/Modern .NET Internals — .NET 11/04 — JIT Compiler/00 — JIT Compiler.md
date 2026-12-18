---
title: "JIT Compiler"
status: not-started
difficulty: senior
estimated_hours: 23
week: 4
tags: [dotnet-internals, jit-compiler]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 4. JIT Compiler

> [!summary] Фокус недели
> Понять, **как IL становится машинным кодом** и почему один и тот же C# работает с разной скоростью в зависимости от tier, профиля, версии runtime и CPU. Ментальная модель: *JIT — это компилятор одного метода с бюджетом времени, который получает подсказки от runtime (tiering, PGO, CPUID) и чьи главные рычаги — inlining и devirtualization; всё остальное (BCE, escape analysis, loop opts) работает только после них.* Время: ~17 ч тем + ~6 ч лабораторных.

## Результат недели

К концу недели ты:
- рисуешь pipeline RyuJIT и жизненный цикл метода (prestub → Tier0 → instrumented → Tier1 / OSR / R2R) без конспекта;
- снимаешь и читаешь JIT disassembly (`DOTNET_JitDisasm`, BenchmarkDotNet `DisassemblyDiagnoser`) и находишь в нём bounds checks, GDV-guard'ы, аллокации, `cmov`, векторные инструкции;
- объясняешь, что изменилось в JIT в .NET 6–11 и что из этого получает сервис при апгрейде;
- принимаешь архитектурные решения: JIT+PGO vs R2R vs Native AOT, warm-up, ISA-требования к железу, политика `sealed`/абстракций.

> [!warning] Уровень утверждений
> JIT оптимизирует наблюдаемую программу при заданной версии runtime, архитектуре, tier и профиле. Не переносить выводы из одного disassembly на все платформы. Цифры порогов (30 вызовов, 100 мс, 16/100 байт IL) — implementation details текущих версий, не контракт.

## Учебные темы

- [ ] [[04 — JIT Compiler/Topics/ryujit-architecture|RyuJIT Architecture]]
- [ ] [[04 — JIT Compiler/Topics/il-to-native-code|IL to Native Code]]
- [ ] [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]
- [ ] [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [ ] [[04 — JIT Compiler/Topics/on-stack-replacement|On-Stack Replacement]]
- [ ] [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]]
- [ ] [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]]
- [ ] [[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]]
- [ ] [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]]
- [ ] [[04 — JIT Compiler/Topics/loop-optimizations|Loop Optimizations]]
- [ ] [[04 — JIT Compiler/Topics/simd|SIMD]]
- [ ] [[04 — JIT Compiler/Topics/hardware-intrinsics|Hardware Intrinsics]]
- [ ] [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]]
- [ ] [[04 — JIT Compiler/Topics/branch-prediction|Branch Prediction]]
- [ ] [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11|JIT improvements in .NET 6–11]]

## Модель раздела

```mermaid
flowchart TB
    subgraph Lifecycle["Жизненный цикл метода (VM)"]
        PS["Precode → ThePreStub"] --> R2R{"R2R code?"}
        R2R -- да --> RC["R2R (baseline ISA, no PGO)"]
        R2R -- нет --> T0["Tier0 (MinOpts)"]
        T0 -->|"30 calls"| T0I["Tier0 instrumented"]
        RC -->|"30 calls"| T1I["Tier1 instrumented"]
        T0I --> T1["Tier1 + PGO"]
        T1I --> T1
        T0 -->|"hot loop"| OSR["OSR method"]
    end
    subgraph JIT["RyuJIT pipeline (один метод)"]
        IMP["Importer"] --> INL["Inlining + Devirt (GDV)"]
        INL --> EA["Escape analysis / promotion"]
        EA --> OPT["SSA/VN → CSE, assertion prop, BCE, branch opts"]
        OPT --> LOOP["Loop opts: inversion, cloning, LICM, IV"]
        LOOP --> LOW["Lowering: intrinsics/SIMD по ISA"]
        LOW --> RA["LSRA → codegen, block layout"]
    end
    CPU["CPU: caches, branch predictor, SIMD units"]
    T0 & T1 & OSR -.-> IMP
    RA --> CPU
```

| Угол анализа | Что записать |
|---|---|
| Контракт | Что гарантирует язык/API (bounds checks, семантика, `NoInlining`, `IsSupported` → PNSE) и что нет (inlining, stack allocation, пороги tiering) |
| Реализация | Фаза JIT (`importer`, `fgInline`, `objectalloc`, `rangecheck`, `optimizer`, `lsra`) или компонент VM (prestub, `CallCountingManager`, `PgoManager`) |
| Наблюдение | `DOTNET_JitDisasm`, `DOTNET_JitDisasmSummary`, `DOTNET_JitStdOutFile`, BDN `DisassemblyDiagnoser`/`MemoryDiagnoser`, ETW `MethodJitInliningFailed`, `dotnet-counters` (`time-in-jit`, `methods-jitted-count`, `alloc-rate`), `perf stat` |
| Production | Прогрев p99 после деплоя, CPU в первые секунды, alloc rate, регрессии после апгрейда runtime/смены инстанса (x64 ↔ Arm64) |

## Порядок изучения (≈17 ч тем)

1. **Каркас (≈3.5 ч):** RyuJIT Architecture (1.25) → IL to Native Code (1.0) → Tiered Compilation (1.25). Без них остальное не складывается.
2. **Runtime-обратная связь (≈2.25 ч):** Dynamic PGO (1.25) → On-Stack Replacement (1.0).
3. **Главные рычаги (≈2.5 ч):** Method Inlining (1.25) → Devirtualization (1.25).
4. **Оптимизации, которые они разблокируют (≈3.25 ч):** Escape Analysis (1.25) → Bounds Check Elimination (1.0) → Loop Optimizations (1.0).
5. **Железо (≈4.25 ч):** SIMD (1.25) → Hardware Intrinsics (1.0) → CPU Cache (1.0) → Branch Prediction (1.0).
6. **Синтез (≈1.5 ч):** JIT improvements in .NET 6–11 — читать последним, как карту всего раздела.

## Ключевые числа и дефолты (.NET 8–11, x64/Arm64)

| Что | Значение | Комментарий |
|---|---|---|
| Порог promotion | 30 вызовов (`TC_CallCountThreshold`) | после задержки 100 мс без новых Tier0 (`TC_CallCountingDelayMs`) |
| Dynamic PGO | включён с .NET 8 | `<TieredPGO>false</TieredPGO>` выключает |
| OSR + QuickJitForLoops | включены с .NET 7 (x64/Arm64) | нет на x86/Arm32 ⚠️ |
| Always-inline | IL ≤ 16 байт | кандидаты до ~100 байт IL; больше — `AggressiveInlining`/горячий PGO |
| Промах branch predictor | ~15–20 тактов | ~5 ns |
| Cache line / латентности | 64 B; L1 ~1 ns, L2 ~4 ns, L3 ~15–20 ns, DRAM ~80–120 ns | CPU-зависимо |
| `Vector<T>` | 32 B на x64 AVX2 (и по умолчанию на AVX-512), 16 B на Arm64 | `Vector128/256/512` — фиксированные |
| .NET 11 baseline | x64: `x86-64-v2`; R2R target Win/Linux x64: `x86-64-v3` | Windows Arm64: требуется LSE |
| `AggressiveOptimization` | пропускает tiering **и PGO** | в .NET 8+ обычно вредит |

## Что архитектор должен знать vs deep-dive

| Должен знать (решения) | Deep-dive (по необходимости) |
|---|---|
| Tiering + PGO = производительность зависит от времени жизни процесса и прогрева → warm-up, R2R/AOT для cold-start сценариев | Устройство call counting stubs, backpatching vtable slots |
| Inlining и devirtualization — источник «бесплатных абстракций»; полиморфные call sites — нет → `sealed`, мономорфные интерфейсы, source generators вместо рефлексии | Политики инлайнера, observer'ы IL, бюджет JIT |
| Escape analysis/BCE — недетерминированные оптимизации; для SLO-путей нужны языковые гарантии (`Span`, `ref struct`, пулы) | `objectalloc.cpp`, range check analysis, loop cloning |
| SIMD/ISA делают производительность функцией железа → NFR по ISA, multi-arch CI, бенчмарки на целевых инстансах | Encoding VEX/EVEX, SVE predicates, `[ConstantExpected]` |
| Апгрейд runtime — дешёвый performance-проект; LTS vs STS стратегия | Changelog каждого PR в `src/coreclr/jit` |
| Данные и порядок обработки определяют кэш и branch prediction → data-oriented структуры, батчинг по типу | Микроархитектура конкретных CPU |

## Практика

Лабораторные раздела (≈6 ч) из [[11 — Practical Labs/00 — Practical Labs]]:

- [ ] [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]] (≈1.5 ч) — tiers, bounds checks, inlining в asm. Расширь: сними `JitDisasmSummary` и найди `Tier1-OSR`.
- [ ] [[11 — Practical Labs/09--dynamic-pgo-benchmark|Lab 09 — Dynamic PGO benchmark]] (≈1.5 ч) — GDV и эффект неправильного прогрева.
- [ ] [[11 — Practical Labs/14--native-aot-vs-jit|Lab 14 — Native AOT vs JIT]] (≈1.5 ч) — startup vs steady state, отсутствие PGO в AOT.
- [ ] [[11 — Practical Labs/03--boxing-cost|Lab 03 — Boxing cost]] (≈0.75 ч) — проверь, какие боксы исчезают в .NET 9+ (escape analysis).
- [ ] Мини-лаб главы (≈0.75 ч): бенчмарк `Evolution` из [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11|JIT improvements in .NET 6–11]] на 3–4 runtime.

Фиксируй версии SDK, runtime, ОС, архитектуру CPU (`lscpu` / `Get-CimInstance Win32_Processor`), конфигурацию и команду запуска. Не превращай один замер в универсальное утверждение.

Смежные практические курсы (не дублировать, а применять): [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]], [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Span изнутри]], [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Native AOT и trimming]], [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP — SIMD и векторизация]].

## Ошибки и анти-паттерны

- Смотреть asm в Debug/Tier0 или в SharpLab (FullOpts без PGO) и делать выводы о проде.
- `[AggressiveOptimization]`, `TieredCompilation=false` «для скорости» — отключают PGO.
- `AggressiveInlining` на всё подряд; `unsafe` ради удаления bounds checks без asm-доказательства.
- Писать platform-specific интринсики без fallback и без CI на второй архитектуре.
- Микробенчмарк без BenchmarkDotNet (без прогрева, dead code elimination, alignment-шум).
- Принимать деталь CoreCLR за гарантию C#; переносить вывод между .NET Framework, версиями .NET и CPU без проверки.

## Применение

- **ASP.NET Core:** прогрев до readiness, R2R для крупных API, Native AOT для маленьких; `sealed` для сервисов; `Span`/UTF-8 API на горячих путях; апгрейд на .NET 10 LTS как performance-инициатива.
- **Микросервисы:** CPU limits замедляют Tier1-компиляцию → дольше «холодный» p99; multi-arch (amd64/arm64) образы → разное SIMD-поведение; короткоживущие поды не достигают PGO steady state.
- **Umbraco:** cold start после рестарта App Service (JIT + кэши) → warm-up; полиморфизм content models и notification handlers — не бороться с ним, а кэшировать результаты; .NET-версия определяется матрицей совместимости Umbraco.

## Вопросы Senior/Lead

- Как проверить утверждение о JIT в конкретном runtime и что будет опровергающим результатом?
- Почему inlining называют enabling optimization и какие 3 оптимизации без него не работают?
- Когда выбрать JIT+PGO, R2R, Native AOT для сервиса — по каким метрикам?
- Как бы ты доказал, что медленные первые запросы после деплоя вызваны JIT, а не кэшами/DI?
- Что изменил .NET 11 для железа on-prem клиентов?

## Источники

- [BOTR — RyuJIT overview и JIT docs](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/jit)
- [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [.NET 10](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime) · [.NET 9](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)
- [Runtime config — compilation (tiering, PGO, QuickJit)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/compilation)
- [Stephen Toub — Performance Improvements in .NET N](https://devblogs.microsoft.com/dotnet/author/toub/)
- [runtime](https://github.com/dotnet/runtime) · [source](https://source.dot.net/) · [learn](https://learn.microsoft.com/ru-ru/dotnet/) · [sharplab](https://sharplab.io/)

## Связанные заметки

- [[00 — Dashboard]]
- [[01 — CLR Architecture/00 — CLR Architecture]] · [[02 — Memory Management/00 — Memory Management]] · [[07 — Compilation and Deployment/00 — Compilation and Deployment]] · [[08 — Performance Engineering/00 — Performance Engineering]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторные 08, 09, 14 и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET (таблица 6–11).
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
