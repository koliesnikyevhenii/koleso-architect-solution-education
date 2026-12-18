---
title: "On-Stack Replacement"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# On-Stack Replacement

> [!summary] Коротко
> OSR позволяет методу, который **уже выполняется** в Tier0 и застрял в долгом цикле, «перепрыгнуть» в оптимизированный код посередине выполнения. JIT вставляет в Tier0-код **patchpoints** у заголовков циклов; когда счётчик patchpoint'а исчерпан, runtime компилирует специальный OSR-метод, начинающийся с IL offset этого цикла, и переводит управление в него, сохраняя Tier0-фрейм. Включено по умолчанию на x64 и Arm64 с .NET 7. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Проблема:** tiering основан на счётчике *вызовов*. `Main` с циклом на 10⁹ итераций вызывается один раз → навсегда остаётся в Tier0. До .NET 7 это решалось грубо: методы с циклами (`QuickJitForLoops=false`) сразу компилировались FullOpts — и теряли быстрый старт и PGO.

**OSR** — механизм перехода из Tier0-фрейма в оптимизированный код *без возврата из метода*. Аналоги: OSR в HotSpot, V8.

**Контракт:** публичный — только `TieredCompilationQuickJitForLoops` (включён по умолчанию). Сами переменные `DOTNET_OSR_*`, `DOTNET_TC_OnStackReplacement_InitialCounter` — диагностические, ⚠️ не контракт.

## 2. Зачем это нужно

- Сохранить быстрый Tier0 для **всех** методов, включая методы с циклами (а их в startup-коде много: парсинг конфигурации, DI-регистрации, сканирование сборок).
- Не застревать в медленном коде в долгих циклах: batch-обработчики, `BackgroundService.ExecuteAsync` с `while (!ct.IsCancellationRequested)`, консольные утилиты, бенчмарки «на коленке».
- Дать Tier0-методам с циклами шанс пройти через instrumentation → PGO.

Симптом без OSR (.NET 6 с включённым QuickJitForLoops): worker, крутящий цикл весь день в Tier0, работает в 3–10 раз медленнее оптимизированного.

## 3. Как работает под капотом

1. **Tier0 с patchpoints.** Для метода с циклами JIT в Tier0 выделяет в фрейме счётчик и вставляет у каждой цели обратного ребра (loop head) **patchpoint**: декремент счётчика; при нуле — вызов `CORINFO_HELP_PATCHPOINT` с IL offset.
2. **Helper.** `JIT_Patchpoint` считает срабатывания для данного patchpoint; после порога (⚠️ по умолчанию `OSR_HitLimit`≈10, начальный счётчик `TC_OnStackReplacement_InitialCounter`≈1000 итераций) запускает **синхронную** компиляцию OSR-версии (поток, крутящий цикл, ждёт; другие потоки, дошедшие до того же patchpoint, продолжают в Tier0).
3. **OSR-метод.** JIT компилирует метод с FullOpts, но с точкой входа = IL offset patchpoint'а. Он **не имеет собственного пролога как обычный метод**: он наследует Tier0-фрейм (аргументы, locals, callee-saved registers лежат там) и расширяет его своим. Значения locals читаются из Tier0-фрейма при входе (`OSR_Info`, «patchpoint info» описывает смещения).
4. **Переход.** Helper не возвращается в Tier0-код: он корректирует контекст (SP/FP/IP) и прыгает в OSR-код. При `return` OSR-метод снимает оба фрейма и возвращает управление вызывающему исходного метода.
5. **Дальше.** OSR-код используется только для текущей (и последующих в Tier0) активаций, дошедших до patchpoint. Сам метод продолжает обычный путь call counting → Tier1.
6. **PGO.** С .NET 8 OSR-методы компилируются с использованием собранного профиля, если метод был instrumented.
7. **Ограничения** ⚠️: методы с `localloc` (`stackalloc` с не-константным размером), некоторые EH-формы и reverse P/Invoke исторически не получали patchpoints и шли сразу в FullOpts; список сокращается от версии к версии — проверяй `DOTNET_JitDisasmSummary`.

В `JitDisasmSummary` OSR видно как `Tier1-OSR @0x2a` (IL offset patchpoint'а).

## 4. История и сравнение платформ

- **.NET Framework:** нет tiering → нет OSR; все методы FullOpts.
- **.NET Core 3.0–5:** методы с циклами обходят Tier0 (`QuickJitForLoops=false` по умолчанию).
- **.NET 6:** OSR реализован для x64/Arm64 как preview (`DOTNET_TC_OnStackReplacement=1`).
- **.NET 7:** OSR + `QuickJitForLoops` включены по умолчанию на x64/Arm64 → ощутимое улучшение startup; OSR-методы используют PGO.
- **.NET 8–11:** OSR остаётся частью стандартного pipeline; улучшения касаются качества кода OSR (PGO, меньше ограничений) ⚠️ детали по версиям — в Toub posts.
- **x86 (32-bit), Arm32:** ⚠️ OSR не реализован — там `QuickJitForLoops` для методов с циклами ведёт себя консервативно.
- **HotSpot:** OSR из интерпретатора в C1/C2 существует с начала 2000-х; плюс деоптимизация в обратную сторону, которой у .NET нет.

## 5. Пример C# / IL

```csharp
// Program.cs — Main вызывается один раз, вся работа в цикле
long sum = 0;
var data = new int[10_000];
for (int round = 0; round < 50_000; round++)        // IL: br.s → loop head = patchpoint
    for (int i = 0; i < data.Length; i++)
        sum += data[i] + round;
Console.WriteLine(sum);
```

```bash
DOTNET_JitDisasmSummary=1 DOTNET_JitStdOutFile=osr.txt dotnet run -c Release
grep -i "Main" osr.txt
# ожидаемо две строки: "...<Main>$ ... Tier0" и "...<Main>$ ... Tier1-OSR @0x.."

DOTNET_TC_OnStackReplacement=0 dotnet run -c Release   # ⚠️ выключить OSR (diag): метод с циклом пойдёт в FullOpts сразу
DOTNET_TC_QuickJitForLoops=0 dotnet run -c Release     # публичный рычаг: методы с циклами сразу FullOpts
```

`time` всех трёх вариантов: OSR ≈ FullOpts по пропускной способности, Tier0 без OSR (если принудить) — в разы медленнее.

## 6. Схема

```mermaid
sequenceDiagram
    participant T0 as Tier0 frame (Main)
    participant PP as Patchpoint helper
    participant J as JIT
    participant O as OSR method
    loop every back-edge
        T0->>T0: counter--
    end
    T0->>PP: counter == 0 (IL offset)
    PP->>PP: hits++ < limit → reset counter
    PP->>J: hits == limit → compile OSR @ILoffset
    J-->>PP: OSR code (reuses Tier0 frame layout)
    PP->>O: transition: jump into OSR code
    O-->>T0: (no return to Tier0 code)
    O->>O: optimized loop to completion
    O-->>Caller: return, pop both frames
```

## 7. Частые ошибки

- Думать, что OSR перекомпилирует метод «целиком» — нет, только продолжение с конкретного цикла; новый вызов метода начнётся в Tier0 (пока не случится Tier1).
- Микробенчмарк «в Main с циклом» без BenchmarkDotNet: первые N мс — Tier0, затем OSR-код, который может отличаться от Tier1 (другая entry-форма, нет loop cloning до точки входа) → выводы о «скорости метода» искажены.
- Отладка: точки останова и stack trace в OSR-методе выглядят как обычный метод; в профилировщике могут появиться **две версии** одного метода.
- На x86/Arm32 ожидать то же поведение.

## 8. Применение в проектах

- **ASP.NET Core / Worker Services:** `BackgroundService` с бесконечным циклом обработки очереди (`while (await reader.WaitToReadAsync())`) — OSR переводит его в оптимизированный код через доли секунды. Но async-цикл = `MoveNext` вызывается многократно → чаще работает обычный call counting, а не OSR.
- **Микросервисы:** batch-импорт (CSV → DB) одним вызовом метода — OSR критичен; без него долгий импорт работал бы на Tier0. См. [[High-Performance Data Processing в .NET — курс/01 — Модель производительности обработки данных|HPDP 01 — модель производительности]].
- **Umbraco:** реиндекс Examine/Lucene, миграции контента, uSync import — долгие циклы внутри одного вызова; в профиле CPU (dotnet-trace) метод виден в двух версиях — Tier0 и OSR.

> [!tip] Архитектору
> OSR — причина, по которой в .NET 7+ не нужно жертвовать startup ради долгих циклов. На уровне решений это значит: не ставить `AggressiveOptimization` и не отключать QuickJit «на всякий случай» для batch-джобов — runtime справится сам.

## 9. Практическое задание

1. Запусти пример с `JitDisasmSummary`, найди строку `Tier1-OSR @0x..` и сопоставь offset с IL (`ildasm`/ILSpy) — это `br`-цель внешнего или внутреннего цикла?
2. Замерь `time` для: default, `DOTNET_TC_QuickJitForLoops=0`, `DOTNET_TC_OnStackReplacement=0` ⚠️ (если переменная поддерживается в твоём runtime).
3. `DOTNET_JitDisasm="<Main>$"` — сравни листинги Tier0 и OSR: найди вызов `CORINFO_HELP_PATCHPOINT` в Tier0 и отсутствие пролога сохранения аргументов в OSR.
4. Добавь в цикл `stackalloc byte[n]` с переменным `n` → проверь, получает ли метод patchpoints в .NET 11.

## 10. Senior/Lead вопросы

- Почему OSR-метод не может просто иметь свой обычный пролог?
- Что произойдёт, если два потока одновременно дойдут до patchpoint одного метода?
- Почему после включения OSR в .NET 7 улучшился startup, хотя OSR касается «долгих» циклов?
- Чем OSR в .NET отличается от HotSpot, где есть деоптимизация?

## 11. Официальные источники

- [OSR design document](https://github.com/dotnet/runtime/blob/main/docs/design/features/OnStackReplacement.md)
- [Runtime config — QuickJitForLoops](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/compilation#quick-jit-for-loops)
- [Performance Improvements in .NET 7 — OSR](https://devblogs.microsoft.com/dotnet/performance_improvements_in_net_7/)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/loop-optimizations|Loop Optimizations]]
- [[01 — CLR Architecture/Topics/stack-walking|Stack Walking]] · [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю patchpoint → helper → OSR compile → transition.
- [ ] Нашёл `Tier1-OSR @offset` в summary и сопоставил с IL.
- [ ] Измерил разницу default / QuickJitForLoops=0.
- [ ] Знаю ограничения OSR (архитектуры, localloc).
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
