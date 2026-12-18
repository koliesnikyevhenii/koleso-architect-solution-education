---
title: "Loop Optimizations"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Loop Optimizations

> [!summary] Коротко
> RyuJIT распознаёт natural loops во flowgraph и применяет: **loop inversion** (while → if + do-while), **LICM** (вынос инвариантов), **loop cloning** (fast-копия без проверок), **unrolling** (только маленькие циклы с константным числом итераций), **IV widening / strength reduction / downward counting** (.NET 9), **loop alignment** (.NET 6). Автовекторизации нет — это ручная работа через `Vector<T>`. .NET 10 перевёл inversion на графовое распознавание циклов. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт:** никакого; семантика циклов C# сохраняется, включая исключения в правильной итерации и порядок побочных эффектов.

**Implementation:** `optFindLoops` / `FlowGraphNaturalLoops` (с .NET 8–9 — новое представление циклов на DFS-дереве), затем фазы: `optInvertLoops` → `optCloneLoops` → `optUnrollLoops` → `optHoistLoopCode` (LICM) → `optInductionVariables` (.NET 9) → `optAlignLoops` (в emitter). Порядок ⚠️ меняется.

## 2. Зачем это нужно

Горячий код почти всегда в циклах: сериализация, хэширование, сжатие, LINQ-агрегаты, парсеры. Оптимизации циклов:
- убирают повторные вычисления (загрузка `array.Length`, адрес поля, константные выражения);
- уменьшают число переходов (inversion: одна условная ветка на итерацию вместо двух);
- позволяют удалить bounds checks (cloning);
- уменьшают давление на регистры и число инструкций (strength reduction: `base + i*4` → указатель `+= 4`);
- стабилизируют бенчмарки (alignment: цикл не пересекает 32-байтную границу → предсказуемая работа DSB/uop cache на x64).

## 3. Как работает под капотом

1. **Loop inversion.** `while (cond) body;` → `if (cond) { do body; while (cond); }`. Условие проверяется внизу — одна ветка на итерацию; плюс нужная форма для остальных фаз. .NET 10: распознавание по графу (все natural loops), а не лексически → больше циклов попадает под оптимизации.
2. **LICM (hoisting).** Выражения, чьи операнды не меняются в цикле (по VN), и без побочных эффектов выносятся в preheader. Ограничения: не выносятся вызовы, загрузки полей, если в цикле есть store в память, которую нельзя разграничить (alias analysis в JIT слабый).
3. **Loop cloning.** Если цикл индексирует массив с неизвестными границами — генерируются две копии под runtime-условием (`a != null && 0 <= start && end <= a.Length`). Также клонирование по типу для GDV в цикле (.NET 8+) ⚠️.
4. **Unrolling.** Только циклы с **константным** небольшим числом итераций (типично после inlining `for (i = 0; i < 4; i++)` или `Vector128<T>.Count`). Общего unrolling «на 4» нет.
5. **Induction variables (.NET 9):**
   - **IV widening:** `int i`, используемый как индекс на x64, расширяется до 64-бит один раз вместо `movsxd` на каждой итерации;
   - **strength reduction:** `a[i]` → указатель, сдвигаемый на размер элемента;
   - **downward counting:** цикл, где `i` нужен только как счётчик, переписывается на `dec reg; jne` (сравнение с нулём бесплатно);
   - Arm64: post-indexed addressing (`ldr w0, [x1], #4`).
6. **Loop alignment (.NET 6):** emitter выравнивает начало горячего inner loop (через PGO/веса) NOP-паддингом до 32 байт, если цикл маленький.

**Нет:** автовекторизации (кроме того, что делают библиотеки), loop fusion/fission, interchange, полного unroll больших циклов, polyhedral-оптимизаций. Для этого — `Vector<T>`/`Vector128` вручную (см. [[04 — JIT Compiler/Topics/simd|SIMD]]).

## 4. История и сравнение платформ

- **.NET Framework JIT64:** inversion, базовый LICM, cloning для простых массивных циклов.
- **.NET Core 3.0:** методы с циклами пропускали Tier0 (до OSR).
- **.NET 6:** loop alignment; улучшенный LICM.
- **.NET 7:** OSR; cloning для большего числа форм.
- **.NET 8:** новый каркас представления циклов; cloning по типу (GDV); physical promotion помогает struct-heavy циклам.
- **.NET 9:** IV widening, strength reduction, downward counting, Arm64 post-indexed addressing; удаление избыточных проверок в циклах.
- **.NET 10:** graph-based loop recognition для inversion → больше циклов оптимизируются (cloning, unrolling, IV opts зависят от inversion); array enumeration de-abstraction (foreach по `IEnumerable<T>`-массиву → обычный цикл).
- **.NET 11:** `i + cns < len` BCE, redundant branch elimination, folding `switch`-выражений с несколькими константами в branchless-проверку — косвенно улучшают тела циклов.
- **GCC/LLVM:** делают всё вышеперечисленное + автовекторизацию и interchange; JIT ограничен бюджетом времени компиляции.

## 5. Пример C# / IL

```csharp
static long SumScaled(int[] a, int factor, int offset)
{
    long s = 0;
    for (int i = 0; i < a.Length; i++)
        s += a[i] * (factor * 3 + offset);   // (factor*3+offset) — инвариант → LICM
    return s;
}

static int CountDown(int n)                // i используется только как счётчик → downward counting
{
    int x = 0;
    for (int i = 0; i < n; i++) x ^= 0x5bd1e995;
    return x;
}

static int Sum4(ReadOnlySpan<int> v)        // константные 4 итерации → полный unroll
{
    int s = 0;
    for (int i = 0; i < 4; i++) s += v[i];
    return s;
}
```

```bash
DOTNET_JitDisasm="SumScaled CountDown Sum4" DOTNET_JitStdOutFile=loops.asm dotnet run -c Release
```

Ожидаемо (x64, .NET 9+): в `SumScaled` — `imul`/`lea` для инварианта **до** цикла; в цикле `movsxd` нет (IV widening), индекс в 64-бит регистре; в `CountDown` — `dec reg; jne`; в `Sum4` — нет цикла, 4 `add` после одной проверки длины (bounds check `v.Length >= 4` объединён ⚠️ зависит от версии).

## 6. Схема

```mermaid
flowchart LR
    R["Natural loop recognition (graph-based, .NET 10)"] --> INV["Inversion: while → if + do-while"]
    INV --> CL["Cloning: fast path без bounds checks"]
    CL --> UN["Unroll (const small trip count)"]
    UN --> LICM["LICM: hoist invariants в preheader"]
    LICM --> IV["IV widening, strength reduction, down-counting (.NET 9)"]
    IV --> AL["Emitter: loop alignment (32B)"]
```

## 7. Частые ошибки

- Ждать автовекторизации «как в C++». Её нет — `for` по `float[]` с `+=` будет скалярным.
- Вызов метода (не заинлайненного) внутри цикла → LICM почти ничего не выносит (вызов может изменить любую память).
- Чтение поля `this._count` в условии цикла и запись в другое поле внутри → JIT перечитывает поле каждую итерацию. Копируй в local.
- Микробенчмарк, где результат цикла не используется → JIT может удалить цикл целиком (dead code). Возвращай результат (BenchmarkDotNet делает `Consumer`).
- Делать выводы по разнице 5–10% между двумя «одинаковыми» вариантами цикла — это может быть alignment. BDN: `[DisassemblyDiagnoser]`, повторить на другом CPU.

## 8. Применение в проектах

- **ASP.NET Core:** циклы в собственных форматтерах, фильтрах, маппинге больших коллекций. Типичный выигрыш — вынести инварианты (`options.Value`, `CultureInfo`, regex) за цикл вручную, не полагаясь на LICM через вызовы.
- **Микросервисы / batch:** обработка пакетов сообщений (Kafka/RabbitMQ batch), CSV-импорт — циклы по `Span` с каноническими формами получают IV opts и BCE. Практика конвейеров — [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07]].
- **Umbraco:** обход дерева контента (`Descendants()`) — узкое место не в цикле, а в итераторах/LINQ и аллокациях; оптимизации циклов здесь вторичны.

> [!tip] Архитектору
> Знание пределов loop optimizer'а (нет автовекторизации, слабый alias analysis) — аргумент выносить вычислительные ядра в специализированные библиотеки (`TensorPrimitives`, `System.Numerics.Tensors`, `SearchValues`) и не писать их в бизнес-коде.

## 9. Практическое задание

1. Сними asm трёх методов, отметь: где инвариант, есть ли `movsxd`, есть ли `dec/jne`, развёрнут ли `Sum4`.
2. Multi-target `net8.0;net9.0;net11.0` для `CountDown` и `SumScaled` — увидь появление IV-оптимизаций в .NET 9.
3. Добавь в `SumScaled` вызов `[NoInlining] static void Touch()` внутри цикла — проверь, остался ли инвариант вынесенным.
4. BenchmarkDotNet: `SumScaled` vs вариант с вручную вынесенным инвариантом — ожидаемо равны (LICM сработал); с `Touch()` — нет.
5. Включи `[DisassemblyDiagnoser(printSource: true)]` и найди выравнивающие NOP перед inner loop (`align [N bytes]`).

## 10. Senior/Lead вопросы

- Почему loop inversion — «фундамент» для остальных loop opts?
- Почему JIT не делает автовекторизацию, а C++-компиляторы делают?
- Как alignment может «создать» или «спрятать» 10% в бенчмарке?
- Что дал переход на graph-based loop recognition в .NET 10?

## 11. Официальные источники

- [What's new in .NET 9 runtime — Loop optimizations](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime#loop-optimizations)
- [What's new in .NET 10 runtime — Improved loop inversion](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#improved-loop-inversion)
- [Loop alignment in .NET 6 (devblogs)](https://devblogs.microsoft.com/dotnet/loop-alignment-in-net-6/)
- [JIT source — optimizer.cpp, inductionvariableopts.cpp](https://github.com/dotnet/runtime/tree/main/src/coreclr/jit)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]] · [[04 — JIT Compiler/Topics/on-stack-replacement|OSR]] · [[04 — JIT Compiler/Topics/simd|SIMD]]
- [[08 — Performance Engineering/Topics/microbenchmarking|Microbenchmarking]] · [[11 — Practical Labs/08--jit-assembly|Lab 08]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Называю 6 loop-оптимизаций RyuJIT и 3 отсутствующих.
- [ ] Нашёл в asm LICM, IV widening и down-counting.
- [ ] Показал, как не заинлайненный вызов ломает LICM.
- [ ] Понимаю влияние alignment на бенчмарки.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
