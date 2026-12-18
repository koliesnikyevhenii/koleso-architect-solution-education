---
title: "Resources"
status: not-started
difficulty: reference
estimated_hours: 2
week: null
tags: [dotnet-internals, resources]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Ресурсы — что читать, смотреть и ставить

> [!summary] Как пользоваться
> Курированный список под главы курса. Внизу — карта **«что читать когда»**: на каждую неделю 1–2 обязательных источника (≤ 2 ч) и «если есть время». Правило: blog post объясняет, а статус API/фичи подтверждает официальная документация и код конкретного тега.
> Список файлов BOTR проверен по `dotnet/runtime` main 2026-12-18; остальные ссылки — по памяти, ⚠️ где не открывал.

## Официальные и первичные источники (было в заметке — сохранено)

| Источник | Для чего |
|---|---|
| [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr) | Архитектура CoreCLR; исторические design docs сверять с актуальным кодом |
| [.NET Runtime](https://github.com/dotnet/runtime) | Исходники и issue/PR |
| [.NET Source Browser](https://source.dot.net/) | Поиск реализации библиотек |
| [Roslyn](https://github.com/dotnet/roslyn) | Компилятор C# и lowering |
| [.NET Designs](https://github.com/dotnet/designs) | Предложения и дизайн |
| [Microsoft Learn RU](https://learn.microsoft.com/ru-ru/dotnet/) | API и платформенная документация |
| [Stephen Toub](https://devblogs.microsoft.com/dotnet/author/toub/) | Глубокие публикации команды .NET |
| [Stephen Cleary](https://blog.stephencleary.com/) | Async/concurrency объяснения; сопоставлять с текущим API |
| [Kevin Gosse](https://minidump.net/) | Runtime, debugging, dumps |
| [Pro .NET Memory Management](https://prodotnetmemory.com/) | GC/memory книга и материалы |
| [SharpLab](https://sharplab.io/) | Compiler output / IL / JIT asm; указать версию compiler/runtime |
| [BenchmarkDotNet](https://benchmarkdotnet.org/) | Дизайн и tooling benchmark |
| [Dotnetos](https://dotnetos.org/) | Обучающие материалы и конференции; проверять версии |

---

## 1. Book of the Runtime (BOTR) — по главам

Корень: `https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/<file>`. Читать на ветке `release/11.0`, если нужен точный срез .NET 11.

| Глава курса | BOTR-документ | Зачем |
|---|---|---|
| 01 CLR | `intro-to-clr.md` | философия CLR, с чего начать; 30 мин |
| 01 CLR | `type-system.md`, `type-loader.md`, `managed-type-system.md` | MethodTable/EEClass/TypeHandle, уровни загрузки, type system ILC |
| 01 CLR | `method-descriptor.md` | MethodDesc, precode, слоты |
| 01 CLR | `virtual-stub-dispatch.md` | interface dispatch (VSD) |
| 01 CLR | `shared-generics.md` | `__Canon`, generic dictionaries |
| 01 CLR | `exceptions.md`, `stackwalking.md`, `clr-abi.md` | two-pass EH, funclets, unwinding, calling convention |
| 01 CLR | `corelib.md` | как устроена System.Private.CoreLib и FCalls/QCalls |
| 02–03 Memory/GC | `garbage-collection.md` | дизайн GC: поколения, фазы, card table, background GC |
| 03 GC | [Maoni Stephens — mem-doc](https://github.com/Maoni0/mem-doc) ⚠️ | лучшее «практическое» руководство по GC-анализу от архитектора GC |
| 04 JIT | [`docs/design/coreclr/jit/ryujit-overview.md`](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/ryujit-overview.md) | фазы RyuJIT (не в папке botr) |
| 04 JIT | `vectors-and-intrinsics.md` | правила `Vector<T>`/intrinsics в JIT и R2R |
| 05 Threading | `threading.md` | managed vs native threads, suspension, GC modes |
| 06 Async | `runtime-async-codegen.md` | **Runtime Async**: как JIT генерирует suspension/resumption — ключевой документ недели 6 |
| 07 Deploy | `readytorun-overview.md`, `readytorun-format.md`, `r2r-perfmap-format.md` | R2R: версионирование, fixups, формат |
| 07 Deploy | `ilc-architecture.md` | архитектура компилятора Native AOT |
| 08 Perf | `profiling.md`, `profilability.md`, `xplat-minidump-generation.md`, `dac-notes.md`, `logging.md` | Profiling API, дампы на Linux, DAC (как работает SOS) |
| — | `botr-faq.md`, `guide-for-porting.md`, `mixed-mode.md` | справочно |

Также в `docs/design/`: [features](https://github.com/dotnet/runtime/tree/main/docs/design/features) (tiered compilation, OSR, DATAS, PGO — ⚠️ точные имена файлов не проверял), [specs/Memory-model.md](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md) — официальная модель памяти .NET (глава 05).

---

## 2. Stephen Toub — «Performance Improvements in .NET N»

Каждый пост — 100–300 страниц; читать **разделы по главе курса**, а не целиком. Даты — месяц публикации (обычно перед GA).

| Версия | Ссылка | Что в нём для курса |
|---|---|---|
| .NET 5 | [performance-improvements-in-net-5](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-5/) | POH, первые vectorized helpers, ARM64 |
| .NET 6 | [performance-improvements-in-net-6](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-6/) | Dynamic PGO (opt-in), OSR, managed ThreadPool, FileStream rewrite |
| .NET 7 | [performance-improvements-in-net-7](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-7/) | OSR default, regions в GC, Native AOT, `DOTNET_JitDisasm` |
| .NET 8 | [performance-improvements-in-net-8](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/) | Dynamic PGO по умолчанию, frozen segments, AVX-512, SearchValues |
| .NET 9 | [performance-improvements-in-net-9](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-9/) | DATAS default, object stack allocation, `Lock`, loop opts |
| .NET 10 | [performance-improvements-in-net-10](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-10/) | escape analysis/stack allocation расширение, devirtualization массивов, AVX10 |
| .NET 11 | [performance-improvements-in-net-11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/) (2026-09-15) | **deabstraction**, Runtime Async mechanics, BCE, GVM devirtualization |

⚠️ Содержание столбца «что в нём» для 5–10 — по памяти; цифры брать только из самих постов. Плюс: Toub — [How Async/Await Really Works in C#](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/) (2023) — обязательное чтение к главе 06; [ConfigureAwait FAQ](https://devblogs.microsoft.com/dotnet/configureawait-faq/).

Родственные серии на devblogs: «What's new in .NET N» на Learn (официальные статусы), посты Maoni Stephens по GC, «ARM64 Performance in .NET N» ⚠️.

---

## 3. Книги — что ещё актуально, а что устарело

| Книга | Актуально | Устарело / читать с поправкой |
|---|---|---|
| Jeffrey Richter — *CLR via C#* (4th ed., 2012) | модель типов, boxing, метаданные, assembly identity, базовая EH-модель, generics, делегаты, сериализация как идея, общая модель потоков | AppDomains, CAS/security, GAC, .NET Framework host, старый ThreadPool, APM/EAP как «основные» паттерны, `async` описан до зрелости; ни слова о Span, ValueTask, tiered JIT, PGO, regions, Native AOT |
| Konrad Kokosa — *Pro .NET Memory Management* (2018; 2-е изд. ⚠️ анонсировалось — проверить) | фундамент GC: поколения, card tables, фазы, LOH, pinning, финализация, диагностика WinDbg/PerfView | segments вместо regions (.NET 7+), POH (.NET 5), DATAS (.NET 9), frozen segments; Span-глава по .NET Core 2.1 |
| Ben Watson — *Writing High-Performance .NET Code* (2nd ed., 2018) | методология измерений, GC-осознанный дизайн, ETW/PerfView, JIT-цены, «measure first» | примеры на .NET Framework 4.7/Core 2.x, нет tiered/PGO, нет современного BDN-стека; советы по `struct`/`unsafe` проверять на текущем JIT |
| Joseph Albahari — *C# 12 in a Nutshell* ⚠️ (последнее издание не проверял) | справочник языка и BCL | фичи C# 13–15 |
| Stephen Cleary — *Concurrency in C# Cookbook* (2nd ed., 2019) | рецепты async/Channels/Dataflow/cancellation | нет `Parallel.ForEachAsync`, `Lock`, Runtime Async |
| Sasha Goldshtein et al. — *Pro .NET Performance* (2012) | хорошее объяснение железа (кэши, branch prediction) | всё .NET-специфичное устарело |
| *Under the Hood of .NET Memory Management* (Red Gate) | быстрый вход в GC | очень старое; только как введение |

---

## 4. Talks и каналы

| Ресурс | Что смотреть |
|---|---|
| [dotnet YouTube](https://www.youtube.com/@dotnet) — .NET Conf 2026 (10–13 ноября) | сессии по runtime/perf .NET 11 |
| «Deep .NET» (Scott Hanselman + Stephen Toub) — серия на канале dotnet | async/await, Span, LINQ, ThreadPool изнутри — **прямо по главам 02, 05, 06** |
| On .NET / .NET Community Standups (Runtime, ASP.NET) | статусы фич из первых рук |
| Dotnetos — [dotnetos.org](https://dotnetos.org/), «Async Expert», конференции | Kokosa, Kalapos; материалы по GC/async |
| Adam Sitnik — blog [adamsitnik.com](https://adamsitnik.com/) | BenchmarkDotNet, Span, perf |
| Egor Bogatov (@EgorBo) | JIT-оптимизации, короткие разборы asm |
| Andrey Akinshin — [aakinshin.net](https://aakinshin.net/), книга *Pro .NET Benchmarking* | статистика бенчмарков (глава 08) |
| Maoni Stephens — [devblogs/author/maoni](https://devblogs.microsoft.com/dotnet/author/maoni/) ⚠️ | GC из первых рук |
| Kevin Gosse — [minidump.net](https://minidump.net/), Christophe Nasarre — [chnasarre.medium.com](https://chnasarre.medium.com/) ⚠️ | дампы, ClrMD, profiling API |
| Matt Warren — [mattwarren.org](https://mattwarren.org/) | исторические, но отличные разборы CLR internals |

---

## 5. Инструменты (с командами установки)

```bash
# Глобальные diagnostic tools (.NET SDK)
dotnet tool install -g dotnet-counters
dotnet tool install -g dotnet-trace
dotnet tool install -g dotnet-dump
dotnet tool install -g dotnet-gcdump
dotnet tool install -g dotnet-stack        # снимок стеков живого процесса
dotnet tool install -g dotnet-sos && dotnet-sos install   # SOS для WinDbg/lldb
dotnet tool install -g dotnet-symbol       # загрузка символов для дампов
dotnet tool install -g ilspycmd            # декомпиляция из CLI

# BenchmarkDotNet — в проект бенчмарков
dotnet new console -n Bench && cd Bench
dotnet add package BenchmarkDotNet
# опционально, ETW/EventPipe профайлер для BDN:
dotnet add package BenchmarkDotNet.Diagnostics.Windows   # Windows-only

# Windows GUI-инструменты
winget install Microsoft.WinDbg
winget install icsharpcode.ILSpy
# PerfView — скачать PerfView.exe с github.com/microsoft/perfview/releases (portable)
```

| Инструмент | Глава | Для чего |
|---|---|---|
| `DOTNET_JitDisasm="Method"` (+ `DOTNET_JitStdOutFile`, `DOTNET_TieredCompilation=0` для чистого Tier1) | 04 | asm без отладчика, .NET 7+ ⚠️ `JitStdOutFile` проверить |
| `DOTNET_JitDisasmSummary=1` | 04 | список всех JIT-компиляций с tier'ом |
| BenchmarkDotNet `[MemoryDiagnoser]`, `[DisassemblyDiagnoser]`, `[EventPipeProfiler]` | 08 | микробенчмарки + allocations + asm + трейс |
| ILSpy / dotPeek / `ildasm` | 01, 06 | IL, lowering async/lambda |
| WinDbg + SOS, `dotnet-dump analyze` | 01, 03, 08 | `!dumpobj`, `!dumpmt`, `!gcroot`, `!eeheap`, `!threadpool` |
| PerfView | 03, 08 | GCStats, CPU stacks, heap snapshots |
| [ClrMD](https://github.com/microsoft/clrmd) (`Microsoft.Diagnostics.Runtime`) | 08 | программный анализ дампов |
| ObjectLayoutInspector (NuGet) ⚠️ | 02 | печать layout полей типов |
| Visual Studio Diagnostic Tools / dotMemory / dotTrace | 08 | GUI-профилирование |
| `perf` + `perfcollect` (Linux) | 08 | нативные + managed стеки в контейнере |

---

## 6. SharpLab и просмотр исходников

- **[SharpLab](https://sharplab.io/)** — C# → lowered C# / IL / **JIT Asm** (x64) / syntax tree. Выбирать ветку Roslyn («Default», «main», feature branches) и режим Release. Asm показывается для **runtime, на котором запущен SharpLab** — версия видна в выводе; это Tier1 без PGO, а не то, что будет у вас после Dynamic PGO.
- **[source.dot.net](https://source.dot.net/)** — индекс BCL текущего релиза с навигацией «Find all references»; для конкретной версии — ссылку на GitHub с тегом `v11.0.0`.
- **[grep.app](https://grep.app/)** / GitHub code search по `dotnet/runtime` — поиск по native-коду VM/GC/JIT (на source.dot.net его нет).
- Ключевые пути в `dotnet/runtime`: `src/coreclr/vm/` (VM: `methodtable.h`, `syncblk.cpp`, `threads.cpp`), `src/coreclr/gc/` (`gc.cpp`), `src/coreclr/jit/` (RyuJIT), `src/libraries/System.Private.CoreLib/` (Task, ThreadPool, Span), `src/coreclr/nativeaot/`.
- **[Roslyn Language Feature Status](https://github.com/dotnet/roslyn/blob/main/docs/Language%20Feature%20Status.md)** — какие фичи C# в каком состоянии.
- **[csharplang](https://github.com/dotnet/csharplang)** — спецификации proposals (unions, closed hierarchies, memory safety).

---

## 7. Что читать когда (по неделям)

| Неделя / глава | Обязательно (≤ 2 ч) | Если есть время | Applied-курс для практики |
|---|---|---|---|
| 1 — [[01 — CLR Architecture/00 — CLR Architecture]] | BOTR `intro-to-clr.md`, `type-system.md` | `method-descriptor.md`, `virtual-stub-dispatch.md`, Richter гл. 4–6 | — |
| 2 — [[02 — Memory Management/00 — Memory Management]] | Toub «Deep .NET: Span» (видео), Learn «Memory<T> and Span<T> usage guidelines» | Kokosa гл. 13–14 (с поправкой на версию) | [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри\|Мета — 01 Span]] · [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки\|HPDP — 02]] |
| 3 — [[03 — Garbage Collector/00 — Garbage Collector]] | BOTR `garbage-collection.md`, Learn «Fundamentals of garbage collection» | Maoni mem-doc, Kokosa гл. 5–11, Toub .NET 9 «GC» (DATAS) | — |
| 4 — [[04 — JIT Compiler/00 — JIT Compiler]] | `ryujit-overview.md`, Toub .NET 8 раздел «JIT» (PGO) | Toub .NET 10/11 «JIT», `vectors-and-intrinsics.md` | [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация\|HPDP — 06 SIMD]] |
| 5 — [[05 — Threading and Concurrency/00 — Threading and Concurrency]] | BOTR `threading.md`, `specs/Memory-model.md` | Cleary Cookbook гл. 12–13, Toub «Deep .NET: ThreadPool» | [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure\|HPDP — 07 Channels]] |
| 6 — [[06 — Async Internals/00 — Async Internals]] | Toub «How Async/Await Really Works», Learn «Runtime async», BOTR `runtime-async-codegen.md` | ConfigureAwait FAQ, Toub .NET 11 раздел «Async» | — |
| 7 — [[07 — Compilation and Deployment/00 — Compilation and Deployment]] | Learn «Native AOT deployment», «ReadyToRun», BOTR `readytorun-overview.md` | `ilc-architecture.md`, Learn «Prepare libraries for trimming» | [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming\|Мета — 10 AOT]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators\|Мета — 09 SG]] |
| 8 — [[08 — Performance Engineering/00 — Performance Engineering]] | Learn «.NET diagnostic tools» (counters/trace/dump), BDN docs «Good practices» | Akinshin *Pro .NET Benchmarking*, Watson гл. 1–2, `xplat-minidump-generation.md` | [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент\|Мета — 04 BDN]] |
| После — [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]] | Learn «What's new in .NET 11» (overview + runtime) | «Breaking changes in .NET 11» | — |

---

## Правило проверки (было в заметке — сохранено)

1. Для новой возможности — release notes + design/issue + официальный Learn.
2. Для реализации — привязать исходный файл к tag/commit и версии.
3. Для результата измерений — воспроизводимый проект, исходные данные и среда.
4. Blog post — объяснение, но публичный API/status проверять в официальной документации.

## Связанные заметки

[[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]] · [[09 — Interview Questions/00 — Interview Questions]] · [[11 — Practical Labs/00 — Practical Labs]]
