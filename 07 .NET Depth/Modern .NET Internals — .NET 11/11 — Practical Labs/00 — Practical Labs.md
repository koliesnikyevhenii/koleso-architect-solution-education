---
title: "Practical Labs"
status: not-started
difficulty: hands-on
estimated_hours: 32
week: null
tags: [dotnet-internals, practical-labs]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Практические лабораторные

> [!summary] Зачем этот раздел
> 15 воспроизводимых экспериментов, каждый закрепляет механизм runtime из своей главы: **увидеть** его в IL / asm / счётчиках / trace / дампе, а не прочитать о нём. Каждая лаба — готовый проект (`.csproj` + `Program.cs`, `net11.0`), команды для Windows PowerShell и Linux, что искать в выводе, вариации, пример разбора и troubleshooting. Карта курса: [[00 — Dashboard]].

Все эксперименты фиксируют OS, CPU/архитектуру, SDK/runtime, configuration, warm-up и команду запуска. Для сравнений собирать результаты в одинаковых условиях; не публиковать неподтверждённые цифры.

## Каталог

| # | Лабораторная | Глава | Что тренирует | Часы | Инструменты / prerequisites |
|---:|---|---|---|---:|---|
| 1 | [[01--decompile-c-to-il\|01 — Decompile C# to IL]] | [[01 — CLR Architecture/00 — CLR Architecture\|01 CLR]] | source ↔ IL, lowering, metadata | 1.5 | ilspycmd / SharpLab |
| 2 | [[02--object-header-and-methodtable\|02 — Object Header and MethodTable]] | [[01 — CLR Architecture/00 — CLR Architecture\|01 CLR]] | object header, MethodTable, layout в памяти | ≈2 | dotnet-dump + SOS / ClrMD |
| 3 | [[03--boxing-cost\|03 — Boxing Cost]] | [[02 — Memory Management/00 — Memory Management\|02 Memory]] | boxing, скрытые аллокации | ≈1.5 | BenchmarkDotNet (MemoryDiagnoser) |
| 4 | [[04--array-span-arraypool\|04 — Array Span ArrayPool]] | [[02 — Memory Management/00 — Memory Management\|02 Memory]] | `Span<T>`, `ArrayPool<T>`, ownership | ≈2 | BenchmarkDotNet |
| 5 | [[05--gc-generations\|05 — GC Generations]] | [[03 — Garbage Collector/00 — Garbage Collector\|03 GC]] | поколения, promotion, LOH | ≈1.5 | dotnet-counters, `GC.*` API |
| 6 | [[06--diagnose-memory-leak\|06 — Diagnose Memory Leak]] | [[03 — Garbage Collector/00 — Garbage Collector\|03 GC]] | GC roots, event-handler leak | ≈2 | dotnet-dump (`dumpheap`, `gcroot`), dotnet-gcdump |
| 7 | [[07--server-vs-workstation-gc\|07 — Server vs Workstation GC]] | [[03 — Garbage Collector/00 — Garbage Collector\|03 GC]] | GC modes, DATAS, паузы vs throughput | ≈2 | dotnet-counters, dotnet-trace / PerfView GCStats |
| 8 | [[08--jit-assembly\|08 — JIT Assembly]] | [[04 — JIT Compiler/00 — JIT Compiler\|04 JIT]] | чтение asm, inlining, bounds checks | ≈2 | `DOTNET_JitDisasm`, DisassemblyDiagnoser |
| 9 | [[09--dynamic-pgo-benchmark\|09 — Dynamic PGO Benchmark]] | [[04 — JIT Compiler/00 — JIT Compiler\|04 JIT]] | tiering, instrumented Tier0, guarded devirtualization, OSR | 2 | BDN 0.16 preview (env-Job'ы), `DOTNET_JitDisasm`, `DOTNET_TieredPGO` |
| 10 | [[10--threadpool-starvation\|10 — ThreadPool Starvation]] | [[05 — Threading and Concurrency/00 — Threading and Concurrency\|05 Threading]] | sync-over-async, hill climbing / starvation injection | 2.5 | ASP.NET Core, LoadGen, dotnet-counters, dotnet-stack, dotnet-dump, dotnet-trace |
| 11 | [[11--manual-async-state-machine\|11 — Manual Async State Machine]] | [[06 — Async Internals/00 — Async Internals\|06 Async]] | `IAsyncStateMachine`, builder, boxing на suspension | 2.5 | ilspycmd/SharpLab, BDN |
| 12 | [[12--traditional-async-vs-runtime-async\|12 — Traditional Async vs Runtime Async]] | [[06 — Async Internals/00 — Async Internals\|06 Async]] | Runtime Async (.NET 11 preview): IL, стеки, аллокации | 2.5 | `<Features>runtime-async=on</Features>`, BDN, ilspycmd |
| 13 | [[13--task-vs-valuetask-benchmark\|13 — Task vs ValueTask Benchmark]] | [[06 — Async Internals/00 — Async Internals\|06 Async]] | sync/async пути, кэш Task, pooling builder, CA2012 | 1.5 | BDN, analyzers |
| 14 | [[14--native-aot-vs-jit\|14 — Native AOT vs JIT]] | [[07 — Compilation and Deployment/00 — Compilation and Deployment\|07 Compilation]] | fdd / sc / R2R / trimmed / Native AOT, IL2026/IL3050 | 2.5 | C++ build tools (Win) или clang+zlib (Linux), hyperfine |
| 15 | [[15--profile-asp-net-core-api\|15 — Profile ASP.NET Core API]] | [[08 — Performance Engineering/00 — Performance Engineering\|08 Perf]] | полный perf-workflow: CPU, alloc/LOH, leak, starvation, exceptions | 4 | все dotnet-* tools, PerfView/Speedscope, LoadGen из лабы 10 |

**Итого ≈ 32 ч.** Часы с «≈» — ориентир; точное значение — во frontmatter лабы (лабы 01–08 дорабатываются отдельно).

## Рекомендуемый порядок

```mermaid
flowchart LR
    L01[01 IL] --> L02[02 Header/MT] --> L03[03 Boxing] --> L04[04 Span/Pool]
    L04 --> L05[05 GC gens] --> L06[06 Leak] --> L07[07 Server/WS GC]
    L01 --> L08[08 JIT asm] --> L09[09 Dynamic PGO]
    L09 --> L14[14 Native AOT]
    L07 --> L10[10 Starvation]
    L01 --> L11[11 Manual SM] --> L12[12 Runtime Async] --> L13[13 Task vs ValueTask]
    L06 --> L15[15 Profile API]
    L10 --> L15
    L13 --> L15
```

1. **Фундамент (неделя 1–3):** 01 → 02 → 03 → 04 — инструменты чтения IL/памяти, без которых остальные лабы непрозрачны.
2. **GC (неделя 5–7):** 05 → 06 → 07.
3. **JIT (неделя 8):** 08 → 09; 14 — после 09 (чтобы понимать, что теряет AOT без PGO).
4. **Потоки и async:** 10, затем 11 → 12 → 13 (12 опирается на 11, 13 — на обе).
5. **Capstone:** 15 — последней; переиспользует LoadGen из 10 и навыки из 06/07/10.

## Окружение (один раз)

```powershell
dotnet --info                                     # .NET 11 SDK (проверено на 11.0.101)
dotnet tool install -g dotnet-counters
dotnet tool install -g dotnet-trace
dotnet tool install -g dotnet-dump
dotnet tool install -g dotnet-gcdump
dotnet tool install -g dotnet-stack
dotnet tool install -g ilspycmd
```

- **BenchmarkDotNet:** стабильная 0.15.8 не поддерживает `net11.0` при out-of-process запуске (`NotImplementedException: GetRuntimeVersion not implemented for NotRecognized`, проверено 2026-12-18). Лабы используют `0.16.0-preview.2`; альтернатива — `--inProcess` (не подходит для Job'ов с env-переменными, лаба 09). Перейти на стабильную 0.16, когда выйдет.
- **dotnet-trace:** профиль `cpu-sampling` удалён — используй `--profile dotnet-sampled-thread-time,dotnet-common` (default для `collect`); `dotnet-trace list-profiles`.
- **Native AOT (лаба 14):** Windows — VS/Build Tools с *Desktop development with C++*; Linux — `clang zlib1g-dev`.
- **Просмотр trace:** PerfView (Windows), Visual Studio, speedscope.app.
- Код лаб 09–15 скомпилирован и запущен на SDK 11.0.101 / win-x64 2026-12-18 (кроме Native AOT publish и самих dotnet-* tools — см. ⚠️ в лабах).

## Прогресс

- [ ] [[01--decompile-c-to-il|01 — Decompile C# to IL]]
- [ ] [[02--object-header-and-methodtable|02 — Object Header and MethodTable]]
- [ ] [[03--boxing-cost|03 — Boxing Cost]]
- [ ] [[04--array-span-arraypool|04 — Array Span ArrayPool]]
- [ ] [[05--gc-generations|05 — GC Generations]]
- [ ] [[06--diagnose-memory-leak|06 — Diagnose Memory Leak]]
- [ ] [[07--server-vs-workstation-gc|07 — Server vs Workstation GC]]
- [ ] [[08--jit-assembly|08 — JIT Assembly]]
- [ ] [[09--dynamic-pgo-benchmark|09 — Dynamic PGO Benchmark]]
- [ ] [[10--threadpool-starvation|10 — ThreadPool Starvation]]
- [ ] [[11--manual-async-state-machine|11 — Manual Async State Machine]]
- [ ] [[12--traditional-async-vs-runtime-async|12 — Traditional Async vs Runtime Async]]
- [ ] [[13--task-vs-valuetask-benchmark|13 — Task vs ValueTask Benchmark]]
- [ ] [[14--native-aot-vs-jit|14 — Native AOT vs JIT]]
- [ ] [[15--profile-asp-net-core-api|15 — Profile ASP.NET Core API]]

## Общие критерии

- [ ] Исходный код и команды сохранены.
- [ ] Варианты отличаются одним фактором.
- [ ] Результат включает ограничения и не превращён в универсальную цифру.
- [ ] Артефакты профиля не содержат секретов/PII.

## Связи с прикладными курсами

- [[Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление|Метапрограммирование и Zero-Allocation]] — BenchmarkDotNet (лабы 03, 04, 09, 11–13), Native AOT/trimming (14), Source Generators/Expression Trees (14).
- [[High-Performance Data Processing в .NET — курс/00 — Оглавление|High-Performance Data Processing]] — пулы и аллокации (04, 15), Pipelines/потоковый I/O (13, 15), backpressure вместо блокировок (10).
