---
title: "Dynamic PGO"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Dynamic PGO

> [!summary] Коротко
> Dynamic Profile-Guided Optimization: горячий метод временно перекомпилируется с **probes** (счётчики блоков/рёбер, гистограммы типов у виртуальных/интерфейсных вызовов и делегатов, значения длин для `memmove`/`memset`), а Tier1 использует собранный профиль для **guarded devirtualization**, раскладки горячих блоков, решений инлайнинга и разворота копирования. Включён по умолчанию с .NET 8 и даёт ~15% медианного выигрыша на бенчмарках runtime (по данным команды .NET 8 ⚠️ цифра агрегатная). Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

PGO = оптимизация по реальному профилю исполнения. В .NET три вида:
- **Dynamic PGO** — профиль собирается *в текущем процессе* на instrumented tier и сразу используется Tier1 (тема этой заметки).
- **Static PGO** — профиль (`.mibc`) собран заранее (тренировочные прогоны) и подаётся crossgen2; так оптимизированы сборки самого .NET.
- **Sampling/R2R-based** — R2R-код не содержит probes; поэтому горячие R2R-методы проходят Tier1-instrumented (.NET 8+).

**Контракт:** только переключатель `<TieredPGO>true|false</TieredPGO>` / `DOTNET_TieredPGO`. Вид probes, размер reservoir, пороги — implementation details.

## 2. Зачем это нужно

Статический компилятор не знает, что в `IEnumerable<T> items` на самом деле всегда `List<T>`, что `ILogger.IsEnabled` почти всегда `false`, а `if (cache.TryGet…)` выполняется в 99% случаев. PGO даёт:
- **Guarded Devirtualization (GDV):** `if (obj.GetType() == typeof(List<int>)) { /* inlined List<int>.GetEnumerator */ } else { callvirt }`.
- **Hot/cold layout:** редкие ветки (throw, логирование) уходят в конец метода → лучше I-cache и branch prediction.
- **Profile-driven inlining:** горячие call sites получают больший бюджет инлайнинга (.NET 10 расширил).
- **Value probes:** `Buffer.Memmove(dst, src, len)` с типичной `len = 16` → JIT генерирует проверку и развёрнутую копию.
- **Cast profiling** (.NET 9): `isinst`/`castclass` с типичным типом → быстрая проверка MethodTable до helper.

## 3. Как работает под капотом

1. Метод стал горячим (см. [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]) → JIT компилирует **instrumented** версию: вставляет
   - **count probes** на рёбра остовного дерева flowgraph (spanning-tree instrumentation: счётчики только на рёбрах вне дерева, остальное восстанавливается — меньше overhead);
   - **class probes** у `callvirt`/интерфейсных вызовов/вызовов делегатов: helper записывает `MethodTable*` в маленькую таблицу с **reservoir sampling** (фиксированный размер, ⚠️ 8 записей);
   - **value probes** для длины у некоторых intrinsics (memmove/memset/SequenceEqual).
2. Счётчики живут в `PgoManager` (по `MethodDesc`), в многопоточном коде возможны гонки — данные приблизительные, это допустимо. С .NET 8 есть «scalable» счётчики для снижения contention ⚠️.
3. После очередных 30 вызовов → Tier1: JIT читает схему профиля (`getPgoInstrumentationResults`), восстанавливает веса блоков (**profile synthesis/repair**, .NET 9 доработал синтез для методов без данных), и принимает решения:
   - GDV, если один класс доминирует (порог ⚠️ ~30–50%); с .NET 8 возможен **multi-guess GDV** (до 2–3 кандидатов, ⚠️ по умолчанию 1 для интерфейсов);
   - inline guarded target → дальше обычные оптимизации (escape analysis, constant folding внутри);
   - block layout по весам (в .NET 10 — 3-opt layout).
4. Если профиль «стал неправильным» (поменялся тип нагрузки) — код **не перекомпилируется**. Fallback-ветка просто медленнее. Это ключевое ограничение.

## 4. История и сравнение платформ

- **.NET Framework:** только static PGO для самого фреймворка (MPGO для NGen-образов).
- **.NET Core 3.x–5:** static PGO (IBC → MIBC) для System.Private.CoreLib.
- **.NET 6:** Dynamic PGO opt-in; GDV для virtual/interface.
- **.NET 7:** GDV для делегатов, OSR-методы тоже используют профиль; рекомендация Microsoft — включить.
- **.NET 8:** **включено по умолчанию**; instrumented tiers только для горячих методов; value probes; multi-guess GDV.
- **.NET 9:** профилирование casts; улучшенный profile synthesis.
- **.NET 10:** инлайнер сильнее опирается на профиль (больший size budget для горячих вызовов; профиль caller-а используется для inlinee без своих данных; неудачные кандидаты больше не помечаются `NoInlining` навсегда).
- **.NET 11:** явных новых PGO-фич в What's new нет ⚠️; выигрывает косвенно через новую devirtualization (generic virtual methods, `Activator.CreateInstance<T>()` с exact type).
- **JVM HotSpot C2** делает то же самое, но умеет **деоптимизацию** (выбросить код при нарушении профиля); .NET вместо деоптимизации держит fallback-ветку.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

IShape[] shapes = Enumerable.Range(0, 1000).Select(_ => (IShape)new Circle(2)).ToArray();
for (int r = 0; r < 200; r++) Total(shapes);
Console.WriteLine(Total(shapes));

[MethodImpl(MethodImplOptions.NoInlining)]
static double Total(IShape[] items)
{
    double sum = 0;
    foreach (var s in items) sum += s.Area();   // IL: callvirt instance float64 IShape::Area()
    return sum;
}

interface IShape { double Area(); }
sealed class Circle(double r) : IShape { public double Area() => Math.PI * r * r; }
sealed class Square(double a) : IShape { public double Area() => a * a; }
```

```bash
DOTNET_JitDisasm="Total" DOTNET_JitStdOutFile=pgo.asm dotnet run -c Release
DOTNET_TieredPGO=0 DOTNET_JitDisasm="Total" DOTNET_JitStdOutFile=nopgo.asm dotnet run -c Release
```

Ожидаемая форма Tier1 с PGO (x64, схематично):

```asm
; Tier1, PGO data available
       mov      rcx, [rbx+rsi*8+10h]
       mov      rax, 0x7FFB...        ; MethodTable Circle
       cmp      [rcx], rax            ; guard: GetType()==Circle ?
       jne      SHORT G_FALLBACK
       vmovsd   xmm1, [rcx+08h]       ; inlined Circle.Area: PI*r*r
       vmulsd   xmm1, xmm1, xmm1
       vmulsd   xmm1, xmm1, [PI]
       ...
G_FALLBACK:
       call     [IShape:Area():double:this]   ; обычный interface dispatch
```

В `nopgo.asm` — только interface dispatch через virtual stub dispatch cell на каждой итерации.

## 6. Схема

```mermaid
flowchart LR
    T0["Tier0 / R2R"] -->|"hot: 30 calls"| I["Instrumented tier: count + class + value probes"]
    I -->|"run real traffic"| P[("PGO data per MethodDesc")]
    P --> T1["Tier1 JIT"]
    T1 --> G["GDV: type guard + inlined body"]
    T1 --> L["hot/cold block layout"]
    T1 --> IN["profile-driven inlining"]
    T1 --> V["memmove unroll by typical length"]
    G -.->|"guard fails"| F["fallback virtual call (no deopt)"]
```

## 7. Частые ошибки

- **Нерепрезентативный warm-up.** Прогрел сервис запросами одного типа (`Circle`) → в проде `Square` → GDV-guard всегда промахивается, лишний compare + branch misprediction. Прогрев должен иметь «продовый» микс.
- Сравнивать бенчмарки .NET 6/7 vs 8+ без учёта того, что PGO включился по умолчанию.
- `[AggressiveOptimization]` или `TieredCompilation=false` → PGO выключен для этого метода/процесса.
- Ожидать PGO в Native AOT — его нет (можно подать static `.mibc` через ILC ⚠️ ограниченно).
- Делать `sealed` «ради скорости» и думать, что PGO это делает ненужным: `sealed` даёт **безусловную** девиртуализацию без guard, на всех tier'ах и в AOT.

## 8. Применение в проектах

- **ASP.NET Core:** DI-абстракции (`IRepository`, `IMediator`, `ILogger<T>`), middleware через `RequestDelegate` — классический кейс для GDV и delegate GDV. Обычно в сервисе одна реализация интерфейса → PGO почти устраняет «налог абстракций».
- **Микросервисы:** короткоживущие поды (HPA, spot instances) могут не дожить до Tier1 + PGO. Измеряй время до steady state и решай: R2R + PGO (JIT) или Native AOT без PGO.
- **Umbraco:** published content cache, `IPublishedContent` с несколькими реализациями (разные доктайпы — один класс модели, но разные ModelsBuilder-типы) → полиморфные вызовы; multi-guess GDV помогает частично. Профилируй горячий рендер с PGO on/off.

> [!tip] Архитектору
> PGO делает «чистые» абстракции почти бесплатными в долгоживущих процессах — аргумент в пользу DI/интерфейсов в доменной архитектуре. Но выигрыш зависит от прогрева и стабильности нагрузки: учитывай это, выбирая между JIT и Native AOT.

## 9. Практическое задание

1. Сравни `pgo.asm` и `nopgo.asm`. Найди guard и fallback.
2. Измени массив на 50/50 `Circle`/`Square` — проверь, появился ли второй guess или GDV исчез.
3. BenchmarkDotNet с `[DisassemblyDiagnoser]` и двумя `Job`-ами (`DOTNET_TieredPGO` 0/1); ожидаемо — PGO выигрывает для мономорфного массива и ~равен для смешанного.
4. Выполни [[11 — Practical Labs/09--dynamic-pgo-benchmark|Lab 09 — Dynamic PGO benchmark]].
5. Эксперимент с «неправильным прогревом»: 200 раундов только `Circle`, затем только `Square` → замерь время второй фазы против варианта, где сразу `Square`.

## 10. Senior/Lead вопросы

- Почему .NET не деоптимизирует код при нарушении профиля и чем за это платит?
- Чем GDV отличается от девиртуализации по `sealed`/exact type?
- Как PGO влияет на воспроизводимость бенчмарков и performance-регрессий между релизами?
- Почему R2R-методы инструментируются в Tier1-instrumented, а не Tier0?

## 11. Официальные источники

- [Runtime config — TieredPGO](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/compilation#profile-guided-optimization)
- [Dynamic PGO design notes](https://github.com/dotnet/runtime/blob/main/docs/design/features/DynamicPgo.md) ⚠️ путь
- [Performance Improvements in .NET 8 — PGO](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [What's new in .NET 10 runtime — inlining & profile data](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]
- [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]] · [[11 — Practical Labs/09--dynamic-pgo-benchmark|Lab 09]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю виды probes и что каждая даёт Tier1.
- [ ] Нашёл GDV guard в asm и сравнил с `TieredPGO=0`.
- [ ] Воспроизвёл эффект неправильного прогрева.
- [ ] Могу аргументировать JIT+PGO vs Native AOT для конкретного сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
