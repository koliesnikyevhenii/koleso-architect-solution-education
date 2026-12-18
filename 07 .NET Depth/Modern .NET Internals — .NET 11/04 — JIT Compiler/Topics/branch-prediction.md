---
title: "Branch Prediction"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Branch Prediction

> [!summary] Коротко
> Out-of-order CPU угадывает направление условного перехода до вычисления условия и спекулятивно выполняет код дальше. Угадал — ветка почти бесплатна; промах — сброс конвейера, ~15–20 тактов (~5 ns). JIT помогает тремя способами: **раскладка блоков** (горячий путь — fall-through, холодный и throw — в конец; PGO + 3-opt layout в .NET 10), **if-conversion** в `cmov`/`csel` (.NET 8+) и **удаление избыточных ветвлений** (.NET 11: redundant branch/test elimination, branchless `x is 0 or 1 or 2`). Остальное — дизайн данных. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Branch predictor** — аппаратная структура (TAGE-подобные предикторы на современных Intel/AMD/Arm), которая по адресу инструкции и **истории** последних переходов предсказывает: условный переход taken/not taken; цель косвенного перехода (`call [rax]` — BTB / indirect predictor); адрес возврата (RSB).

**Стоимость:**
- верно предсказанная ветка: ~0–1 такт (поглощается конвейером);
- промах: ~15–20 тактов на современных x64 (~5 ns при 4 GHz), до ~13–16 на Arm Neoverse ⚠️;
- случайные данные (50/50) → ~50% промахов → цикл может стать в 3–6× медленнее.

**Контракт .NET:** никакого. Нет `[Likely]`/`__builtin_expect`; подсказки JIT — только через профиль (PGO), «холодность» throw-блоков и структуру кода.

## 2. Зачем это нужно

- Объясняет «необъяснимые» различия: тот же код в 4× быстрее на отсортированных данных.
- Объясняет пользу PGO не только для девиртуализации, но и для раскладки (меньше taken-переходов на горячем пути, плотнее I-cache).
- Учит, когда branchless-код (`Math.Max`, `cmov`, маски SIMD) лучше, а когда хуже (предсказуемые ветки дешевле `cmov`, который всегда ждёт обе зависимости).
- Косвенные переходы (virtual/interface/delegate) тоже предсказываются: **мономорфный** call site предсказуем, мегаморфный — нет. Ещё одна причина ценности GDV.

## 3. Как работает под капотом

**Что делает JIT:**
1. **Block layout.** После оптимизаций JIT упорядочивает basic blocks: горячий путь — подряд, условные переходы — на холодные блоки. Источники весов: PGO (instrumented counts), эвристики (блоки с `throw` — run rarely; `catch`-обработчики — отдельно/в «funclets» на x64/Arm64). В **.NET 10** — новый алгоритм: начальный RPO + **3-opt** (как приближённое решение asymmetric TSP) для минимизации taken-переходов и плотности горячего кода.
2. **Throw helpers.** Bounds check fail и `throw` уводятся в общие блоки в конце метода (`CORINFO_HELP_RNGCHKFAIL`) → на горячем пути только not-taken `jae`.
3. **If-conversion (.NET 8):** простые `if (c) x = a; else x = b;` / тернарники с дешёвыми операндами превращаются в `cmp` + `cmovcc` (x64) / `csel` (Arm64). Не применяется, если в ветке есть side effects, загрузки из памяти, которые могут упасть, или если PGO говорит, что ветка сильно смещена (тогда предсказуемый jump дешевле) ⚠️ эвристика по версиям.
4. **Optimizations removing branches:** `(uint)i < (uint)len` (одна проверка вместо двух), redundant branch opts (assertion/VN доказали исход), **.NET 11**: удаление внешней проверки, подразумеваемой внутренней (`if (x > 0) { if (x > 1) ...}`), удаление теста после условного присваивания (`y = c ? 1 : 2; if (y == 1)`), сворачивание `x is 0 or 1 or 2 or 3 or 4` в branchless range/bit-test, folding `SELECT(cond, cns, cns)` → константа.
5. **Switch:** плотный `switch` → jump table (косвенный переход — предсказуем при повторяющемся паттерне); разреженный → дерево сравнений; маленький набор констант → bit test (`bt`).

**Что делает CPU и важно знать:** предсказатель учится на истории (паттерн «T,T,N,T,T,N» предсказуем), имеет ограниченную ёмкость (огромный горячий код с тысячами веток → aliasing). Спекулятивное выполнение — причина Spectre; .NET не вставляет speculation barriers в обычный код (⚠️ есть mitigations в runtime для отдельных мест).

## 4. История и сравнение платформ

- **.NET Framework JIT64:** базовый layout, `cmov` использовался редко.
- **.NET Core 2.x–5:** throw helpers в BCL (`ThrowHelper`), холодные блоки в конце.
- **.NET 6:** PGO-driven block layout (opt-in), loop alignment.
- **.NET 7:** улучшения layout по профилю.
- **.NET 8:** **if-conversion** (x64 `cmov`, Arm64 `csel`/`csinc`/`csneg`), PGO по умолчанию → layout по реальным весам.
- **.NET 9:** больше форм if-conversion и redundant branch opts ⚠️.
- **.NET 10:** **3-opt block layout**; loop inversion по графу.
- **.NET 11:** redundant branch/test elimination после inlining, branchless folding для multi-constant `switch`/patterns, `SELECT(cond, cns, cns)` folding.
- **C/C++/Rust:** `[[likely]]`/`__builtin_expect`/`#[cold]`, PGO через отдельную сборку; .NET даёт PGO автоматически, но не даёт явных хинтов.

## 5. Пример C# / IL

```csharp
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;
BenchmarkRunner.Run<BranchBench>();

[DisassemblyDiagnoser(maxDepth: 1)]
public class BranchBench
{
    int[] _sorted = null!, _random = null!;

    [GlobalSetup]
    public void Setup()
    {
        _random = Enumerable.Range(0, 100_000).Select(_ => Random.Shared.Next(256)).ToArray();
        _sorted = _random.Order().ToArray();
    }

    [Benchmark(Baseline = true)] public long Sorted() => SumIfBig(_sorted);
    [Benchmark] public long Random() => SumIfBig(_random);
    [Benchmark] public long RandomBranchless() => SumIfBigBranchless(_random);

    static long SumIfBig(int[] a)
    {
        long s = 0;
        foreach (var v in a)
            if (v >= 128) s += v;          // может стать cmov (if-conversion) — тогда Sorted ≈ Random!
        return s;
    }

    static long SumIfBigBranchless(int[] a)
    {
        long s = 0;
        foreach (var v in a)
            s += v & -(v >= 128 ? 1 : 0);  // явная маска; ternary с константами → setcc / csetm
        return s;
    }
}

static bool IsSmall(int x) => x is 0 or 1 or 2 or 3 or 4;   // .NET 11: (uint)x <= 4 без цепочки ветвлений
```

Ожидаемое наблюдение: если JIT **не** сделал if-conversion (`jl`/`jge` в asm) — `Random` в 3–6× медленнее `Sorted`. Если сделал (`cmovge`) — все три близки. Это и есть урок: смотри asm, прежде чем «оптимизировать» ветки.

```bash
dotnet run -c Release   # BenchmarkDotNet покажет asm в BenchmarkDotNet.Artifacts/results/*-asm.md
```

## 6. Схема

```mermaid
flowchart TD
    SRC["if / ternary / switch / pattern"] --> RB["Redundant branch opts (VN, assertions; .NET 11 implied/test elimination)"]
    RB --> IC{"Простое присваивание без side effects?"}
    IC -- да --> CMOV["If-conversion: cmov / csel (.NET 8+)"]
    IC -- нет --> BR["Условный переход"]
    BR --> LAY["Block layout: PGO weights, 3-opt (.NET 10), cold/throw в конец"]
    LAY --> CPU{"CPU predictor угадал?"}
    CPU -- да --> FAST["~0–1 такт"]
    CPU -- нет --> FLUSH["pipeline flush ~15–20 тактов"]
```

## 7. Частые ошибки

- Переписывать код в «branchless» вслепую: если ветка предсказуема (99/1), `cmov` медленнее — создаёт зависимость по данным.
- Делать выводы по бенчмарку на отсортированных/однородных тестовых данных — на проде данные случайнее.
- Логирование `if (logger.IsEnabled(...))` — не проблема (предсказуемо); проблема — мегаморфные интерфейсные вызовы в цикле.
- Большие `switch` по строкам: Roslyn генерирует хэш + сравнения (или length-based switch в C# 12+ ⚠️) — проверь IL, прежде чем менять на `Dictionary`.
- Считать, что JIT всегда сделает if-conversion — эвристики консервативны, особенно внутри циклов ⚠️.

## 8. Применение в проектах

- **ASP.NET Core:** routing и middleware — ветвления по предсказуемым паттернам (один и тот же маршрут подряд) → предсказатель справляется. Хуже — валидация/маппинг гетерогенных данных; там помогает сортировка/группировка по типу перед обработкой.
- **Микросервисы:** обработка батчей сообщений разных типов: **группируй по типу** (сначала все `OrderCreated`, потом `OrderPaid`) → мономорфные call sites и предсказуемые ветки.
- **Umbraco:** рендер блоков (Block List/Grid) с `switch` по content type alias — разнородный контент; эффект мал по сравнению с I/O и кэшем, не оптимизировать без профиля.
- Фильтрация данных на SIMD-масках вместо ветвлений — [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP 06]].

> [!tip] Архитектору
> Предсказуемость — свойство **данных и порядка обработки**, а не кода. Решения уровня системы (батчинг по типу сообщения, разделение очередей по виду работы, sharding по tenant) дают предсказуемые ветки и мономорфные вызовы бесплатно.

## 9. Практическое задание

1. Запусти `BranchBench`, открой `*-asm.md`: есть ли `cmov` в `SumIfBig`? Запиши ratio Random/Sorted.
2. Сделай тело ветки «тяжелее» (`s += v * v % 7`), чтобы JIT отказался от if-conversion, и повтори.
3. Linux/WSL: `perf stat -e branches,branch-misses dotnet bin/Release/net11.0/app.dll` для варианта Sorted vs Random в обычной консоли.
4. Сравни asm `IsSmall` на `net10.0` и `net11.0`.
5. Сформулируй правило для code review: когда branchless-переписывание допустимо.

## 10. Senior/Lead вопросы

- Почему `cmov` может быть медленнее предсказуемого перехода?
- Как PGO и 3-opt layout уменьшают число taken-переходов?
- Почему GDV помогает и indirect branch predictor'у?
- Как Spectre связан с branch prediction и что это означает для managed-кода?

## 11. Официальные источники

- [What's new in .NET 10 runtime — Improved code layout (3-opt)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#improved-code-layout)
- [What's new in .NET 11 runtime — Redundant branch and test elimination, switch folding](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Performance Improvements in .NET 8 — if-conversion](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [Agner Fog — microarchitecture guide (branch prediction)](https://www.agner.org/optimize/microarchitecture.pdf)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]]
- [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]] · [[08 — Performance Engineering/Topics/cpu-profiling|CPU Profiling]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Знаю стоимость промаха и что такое direct/indirect/return prediction.
- [ ] Воспроизвёл sorted vs random и нашёл (или не нашёл) `cmov` в asm.
- [ ] Измерил `branch-misses` через perf/hardware counters.
- [ ] Могу связать предсказуемость с архитектурой обработки (батчинг по типу).
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
