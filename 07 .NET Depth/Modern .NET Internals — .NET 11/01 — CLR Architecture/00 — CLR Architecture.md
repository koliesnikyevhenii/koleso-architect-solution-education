---
title: "CLR Architecture"
status: not-started
difficulty: senior
estimated_hours: 18
week: 1
tags: [dotnet-internals, clr-architecture]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 1. CLR Architecture

> [!summary] Фокус недели
> Построить сквозную модель «исходник → IL + metadata → загрузка сборки → type loader (MethodTable/MethodDesc) → JIT/precode → вызовы и dispatch → исключения и stack walking» и научиться проверять каждое звено инструментом (SharpLab, `DOTNET_JitDisasm`, SOS/`dotnet-dump`, `dotnet-trace`, BenchmarkDotNet). Эта глава — фундамент для Memory, GC, JIT и Async.

## Результат недели

К концу недели ты без конспекта:
- рисуешь путь от `newobj`/`callvirt` в IL до машинного кода и runtime-структур;
- объясняешь, чем контракт ECMA-335/C# отличается от деталей CoreCLR (MethodTable, header, VSD, precode — **детали**);
- читаешь `dumpheap -stat`, `dumpmt`, `dumpobj`, `clrstack` и `DOTNET_JitDisasm`;
- принимаешь архитектурные решения: JIT vs R2R vs NativeAOT, ALC vs процесс для плагинов, `sealed`/generics в hot path, политика исключений, стратегия прогрева.

> [!warning] Уровень утверждений
> Следи за границей между спецификацией CLI/ECMA и конкретной реализацией CoreCLR. MethodTable и MethodDesc — полезные имена из CoreCLR, а не переносимая гарантия языка. Размеры (24 байта на объект, 8 байт header) — x64 CoreCLR; на x86, Mono и NativeAOT иначе. Всё, что помечено ⚠️ в заметках, — проверь на своей версии.

## Модель раздела

```mermaid
flowchart TB
    SRC["C# (Roslyn)"] -->|lowering + emit| PE["Сборка: IL + metadata + PDB"]
    PE -->|hostfxr: runtimeconfig + deps.json → TPA| LD["Assembly loading<br/>Default ALC / custom ALC"]
    LD -->|первое обращение к типу| TL["Type loader<br/>MethodTable · EEClass · MethodDesc"]
    TL -->|первый вызов: precode → prestub| JIT["JIT Tier0 → Tier1 (PGO)<br/>или R2R / NativeAOT код"]
    JIT --> EXE["Исполнение"]
    EXE --> DISP["Вызовы: direct · vtable · VSD · GDV"]
    EXE --> OBJ["Объекты: header + MT* + поля"]
    EXE --> EH["Исключения: 2 прохода"]
    EH --> SW["Stack walking"]
    GC["GC"] -.корни через stack walk.-> SW
    GC -.размер/ссылки из MT.-> OBJ
```

| Угол анализа | Что записать |
|---|---|
| Контракт | Что гарантирует язык/API и что нет |
| Реализация | Где это находится в CoreCLR (`src/coreclr/vm`, `jit`), CoreLib или Roslyn |
| Наблюдение | Как проверить: IL (SharpLab/ILSpy), `DOTNET_JitDisasm`, SOS-команда, counter, trace, dump |
| Production | Какую метрику и симптом искать в ASP.NET Core/Umbraco |

## Учебные темы (порядок чтения)

Порядок построен по «пути кода»: от компилятора к загрузке, затем к структурам типа, затем к вызовам и ошибкам.

**Блок A — откуда берётся код (≈4.25 ч)**
- [ ] [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono|CLR vs CoreCLR vs Mono]] — 0.75 ч
- [ ] [[01 — CLR Architecture/Topics/roslyn-compiler|Roslyn Compiler]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/cil-il-msil|CIL, IL, MSIL]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/metadata|Metadata]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/cts-and-cls|CTS and CLS]] — 0.5 ч (можно прочитать сразу после CIL)

**Блок B — как код попадает в процесс (≈2.25 ч)**
- [ ] [[01 — CLR Architecture/Topics/assembly-loading|Assembly Loading]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/assemblyloadcontext|AssemblyLoadContext]] — 1.25 ч

**Блок C — runtime-структуры типа (≈4.25 ч)**
- [ ] [[01 — CLR Architecture/Topics/type-system|Type System]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/methodtable|MethodTable]] — 1.25 ч
- [ ] [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]] — 1 ч
- [ ] [[01 — CLR Architecture/Topics/object-header|Object Header]] — 1 ч

**Блок D — вызовы, generics, ошибки (≈4.75 ч)**
- [ ] [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]] — 1.25 ч
- [ ] [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]] — 1.25 ч
- [ ] [[01 — CLR Architecture/Topics/exception-handling|Exception Handling]] — 1.25 ч
- [ ] [[01 — CLR Architecture/Topics/stack-walking|Stack Walking]] — 1 ч

**Итого:** темы ≈ 16 ч + лабораторные ≈ 2–3 ч → **≈ 18 ч** (при 10–12 ч/нед — полторы-две недели, а не одна; планируй неделю 1 как «блоки A–B + Lab 01», неделю 1½ — «C–D + Lab 02/03/08»).

## Ключевые числа и значения по умолчанию

| Что | Значение | Где проверить |
|---|---|---|
| Object header + MT* (x64) | 8 + 8 = 16 байт; min объект 24 байта (x86: 12) | `dumpobj`, `dumpmt` |
| Порог tier-up | ~30 вызовов + задержка ~100 мс ⚠️ | `DOTNET_TC_CallCountThreshold`, docs runtime-config |
| Dynamic PGO | включён по умолчанию с .NET 8 | `DOTNET_TieredPGO` |
| Tiered compilation | по умолчанию с .NET Core 3.0 | `DOTNET_TieredCompilation` |
| Новый managed EH | по умолчанию с .NET 9, throw/catch в 2–4 раза быстрее | release notes .NET 9 |
| `System.Threading.Lock` | .NET 9 / C# 13, без header/SyncBlock | API docs |
| Минимальный CPU (.NET 11) | x86-64-v2; Arm64 Windows — + LSE; R2R-таргет x86-64-v3 (Win/Linux) | .NET 11 runtime what's new |
| Runtime по умолчанию для MAUI mobile (.NET 11) | CoreCLR (Mono удалён для MAUI; WASM — Mono) | MAUI devblogs |
| .NET 11 | GA 2026-11-10, STS; .NET 10 — LTS; C# 15 по умолчанию | COURSE_BUILD_STATUS |

## Что архитектор должен знать vs глубокое погружение

| Архитектору обязательно (решения) | Deep dive (для диагностики и интервью) |
|---|---|
| Профили runtime: JIT / R2R / NativeAOT / WASM и их последствия для reflection, плагинов, startup | Раскладка полей MT, vtable chunks, `GCDesc` |
| Модель загрузки: TPA, roll-forward, ALC как изоляция зависимостей, не отказов | Порядок разрешения в ALC, `EnterContextualReflection` |
| Стоимость объекта (16 байт overhead), boxing, closures — для sizing кешей и моделей | Биты header'а, thin lock → SyncBlock |
| Tiering/PGO → стратегия прогрева и p99 после деплоя | Precode, prestub, backpatching, OSR |
| `sealed` по умолчанию, generics + struct-стратегии в hot path, цена интерфейсов с PGO | VSD stubs, GDV, GVM lookup, generic dictionaries |
| Политика ошибок: исключения vs Result, метрика `exception-count` | Двухпроходная модель, funclets, filters |
| Runbook диагностики: `dotnet-counters`, `dotnet-stack`, `dotnet-dump` | Safe points, hijacking, explicit Frames |

## Практика (лабораторные главы)

- [[11 — Practical Labs/01--decompile-c-to-il|Lab 01 — Decompile C# to IL]] — после Roslyn/CIL (≈1 ч).
- [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02 — Object Header and MethodTable]] — после Блока C (≈1 ч).
- [[11 — Practical Labs/03--boxing-cost|Lab 03 — Boxing Cost]] — после CTS/Generics (опционально, пересекается с главой 02).
- [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]] — после MethodDesc/Dispatch (опционально, основная — в главе 04).

Общий индекс: [[11 — Practical Labs/00 — Practical Labs]]. Фиксируй версии SDK, runtime, ОС, архитектуру CPU, конфигурацию и команду запуска. Не превращай один замер в универсальное утверждение.

**Набор инструментов главы** (поставь заранее): `dotnet tool install -g dotnet-dump dotnet-trace dotnet-counters dotnet-stack ilspycmd`, BenchmarkDotNet, [SharpLab](https://sharplab.io), PerfView (Windows).

## Ошибки и анти-паттерны

- Принимать деталь CoreCLR за гарантию C# (layout, размер header'а, порядок static ctor с `beforefieldinit`).
- Объяснять performance без контролируемого эксперимента (Tier0 vs Tier1, PGO, R2R).
- Переносить вывод между .NET Framework, разными версиями .NET, NativeAOT и архитектурами CPU без проверки.
- Оптимизировать до определения горячего пути (убирать интерфейсы «на всякий случай»).
- Использовать ALC как защиту от падения недоверенного кода.

## Применение

- **ASP.NET Core:** cold start (загрузка сборок, type loading, JIT) vs steady state (PGO, девиртуализация); исключения как метрика; `System.Threading.Lock`/lock-free для shared-состояния.
- **Микросервисы:** выбор runtime-профиля в ADR, стратегия прогрева и CPU requests в Kubernetes, контроль roll-forward базового образа, analyzers как архитектурные правила.
- **Umbraco:** NativeAOT неприменим (reflection, runtime-компиляция, сканирование типов); первый запрос после рестарта = JIT + type loading + кеши; ModelsBuilder и пакеты влияют на число типов и время старта.

## Вопросы Senior/Lead

- Опиши путь вызова виртуального метода от IL до машинного кода в CoreCLR, включая tiering.
- Почему NativeAOT быстрее стартует, но может проигрывать JIT в steady state?
- Как спроектировать систему плагинов на .NET 11: ALC, процесс или WASM? Критерии.
- Где граница между публичным контрактом и implementation detail для объектов и вызовов?
- Какое production-измерение подтвердит, что механизм (исключения, JIT, lock contention) влияет на пользовательскую задержку?

## Источники

- [Book of the Runtime (BOTR)](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr) — intro-to-clr, type-system, type-loader, method-descriptor, virtual-stub-dispatch, shared-generics, exceptions, stackwalking, threading
- [ECMA-335 (CLI)](https://ecma-international.org/publications-and-standards/standards/ecma-335/) + [ECMA-335 augments](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Ecma-335-Augments.md)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Stephen Toub — Performance Improvements in .NET N](https://devblogs.microsoft.com/dotnet/author/toub/)
- [runtime](https://github.com/dotnet/runtime) · [roslyn](https://github.com/dotnet/roslyn) · [source.dot.net](https://source.dot.net/) · [learn](https://learn.microsoft.com/ru-ru/dotnet/)
- [SOS debugging extension](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/sos-debugging-extension)

## Связанные заметки

- [[00 — Dashboard]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]
- Дальше по курсу: [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]]
- Прикладные курсы: [[Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление|Метапрограммирование и Zero-Allocation]] (reflection, IL Emit, source generators — практика) · [[High-Performance Data Processing в .NET — курс/00 — Оглавление|High-Performance Data Processing]]
- В vault: [[How .Net Actually Works]] · [[Стоимость исключений в коде]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторную и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET.
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
