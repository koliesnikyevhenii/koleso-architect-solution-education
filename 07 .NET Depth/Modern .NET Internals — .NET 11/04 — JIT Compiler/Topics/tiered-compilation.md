---
title: "Tiered Compilation"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Tiered Compilation

> [!summary] Коротко
> Tiered compilation даёт методу несколько версий кода: сначала быстро скомпилированный **Tier0** (MinOpts) или готовый R2R-код, а после ~30 вызовов (и 100 мс «тишины» без новых Tier0-компиляций) — оптимизированный **Tier1**, собранный фоновым потоком. С .NET 8 между ними вставляется **instrumented** tier для Dynamic PGO, а для методов с циклами — **OSR**. Это компромисс «быстрый старт + высокая пиковая скорость». Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт:** поведение программы не зависит от tier (кроме таймингов и, теоретически, наблюдаемых эффектов data races). Что *гарантировано*: настройки `TieredCompilation`, `TieredPGO`, `TieredCompilationQuickJit`, `TieredCompilationQuickJitForLoops` в csproj/runtimeconfig. Пороги и эвристики — implementation detail.

Tier'ы в .NET 8–11 (x64/Arm64):

| Tier | Как получен | Оптимизации | Назначение |
|---|---|---|---|
| R2R | crossgen2 заранее | FullOpts без PGO, baseline ISA | старт без JIT |
| Tier0 | JIT MinOpts | почти нет | быстрый старт |
| Tier0 instrumented / Tier1 instrumented | JIT + probes | MinOpts/FullOpts + счётчики | сбор PGO |
| Tier1 | JIT FullOpts + PGO | все | steady state |
| OSR | JIT FullOpts для середины метода | все | выход из долгого цикла Tier0 |

## 2. Зачем это нужно

Без tiering приходится выбирать: либо всё компилировать с оптимизациями (медленный старт — так было в .NET Framework), либо жить с плохим кодом. Tiering:
- снижает startup ASP.NET Core на десятки процентов;
- позволяет Tier1 использовать **runtime-знания**: `static readonly` поля уже инициализированы → JIT подставляет их как константы и выкидывает мёртвые ветки (`if (s_featureEnabled)`), cctor-проверки не нужны;
- создаёт окно для сбора PGO.

Производственный симптом: «p99 первые N секунд после деплоя в 3–5 раз выше» — это Tier0-код + фоновая компиляция под CPU limit.

## 3. Как работает под капотом

1. **Call counting.** Метод сначала вызывается через precode без счётчика. После того как в процессе в течение `TC_CallCountingDelayMs` (по умолчанию **100 мс**) не появлялось новых Tier0-активаций, VM устанавливает **call counting stubs** (`CallCountingManager`). Каждый вызов декрементирует счётчик; на пороге `TC_CallCountThreshold` (по умолчанию **30**) метод ставится в очередь на promotion. Задержка повторно продлевается, пока идёт активный старт (много новых Tier0) — чтобы не конкурировать с ним.
2. **Background worker.** `TieredCompilationManager` в фоновом потоке компилирует очередь в следующий tier, затем делает backpatch: precode/vtable slots переключаются на новый код (`CodeVersionManager` + `MethodDescBackpatchInfoTracker`). Старый код не освобождается (вызовы могут ещё выполняться в нём).
3. **Стратегия с PGO (.NET 8+):**
   - метод без R2R: Tier0 → (горячий) **Tier0 instrumented** → (снова 30 вызовов) → Tier1;
   - метод с R2R-кодом: R2R → (горячий) **Tier1 instrumented** → Tier1. Так инструментируется только горячий код, а не весь старт.
4. **Циклы.** Метод с циклом в Tier0 может крутить цикл миллионы раз без новых вызовов → счётчик вызовов не поможет. Решение — `QuickJitForLoops` + **OSR** (включено по умолчанию на x64/Arm64 с .NET 7), см. [[04 — JIT Compiler/Topics/on-stack-replacement|OSR]].
5. **Исключения из tiering:** `[MethodImpl(MethodImplOptions.AggressiveOptimization)]` — сразу FullOpts, **без PGO** и без инструментирования (часто ухудшает код в .NET 8+!); методы в динамических/collectible сборках — особые правила ⚠️; Debug-режим (отладчик) — всегда MinOpts.

Переменные (env с префиксом `DOTNET_`): `TieredCompilation=0`, `TC_QuickJit=0`, `TC_QuickJitForLoops=0`, `TieredPGO=0`, `TC_CallCountThreshold`, `TC_CallCountingDelayMs`, `TC_BackgroundWorkerTimeoutMs`. Последние три — не публичный контракт ⚠️.

## 4. История и сравнение платформ

- **.NET Framework:** нет tiering; JIT всегда FullOpts (или NGen-образ навсегда).
- **.NET Core 2.1:** tiering как opt-in.
- **.NET Core 3.0:** включён по умолчанию; методы с циклами шли сразу в FullOpts (`QuickJitForLoops=false`).
- **.NET 5:** `QuickJitForLoops` можно включить; ⚠️ без OSR это было рискованно для долгих циклов.
- **.NET 6:** Dynamic PGO opt-in (`TieredPGO`), OSR экспериментально.
- **.NET 7:** OSR + `QuickJitForLoops=true` по умолчанию (x64/Arm64).
- **.NET 8:** Dynamic PGO включён по умолчанию; новая схема instrumented tiers.
- **.NET 11:** async-версии методов (Runtime Async) тоже проходят tiering — горячие async-методы получают Tier1 после прогрева (What's new .NET 11).
- **Java HotSpot** — аналог: interpreter → C1 → C2 с профилированием; .NET не имеет интерпретатора для CoreCLR (Tier0 = очень быстрый JIT).

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

static class Feature { public static readonly bool Enabled = Environment.GetEnvironmentVariable("FEAT") == "1"; }

for (int round = 0; round < 5; round++)
{
    for (int i = 0; i < 50; i++) Work(i);
    Thread.Sleep(200); // даём background worker перекомпилировать
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Work(int x)
{
    if (Feature.Enabled)          // в Tier1 — константа, ветка удаляется
        return x * 2;
    return x + 1;
}
```

```bash
DOTNET_JitDisasm="Work" DOTNET_JitStdOutFile=work.asm dotnet run -c Release
```

Ожидаемо в `work.asm` три листинга: `Tier0`, `Instrumented Tier0`, `Tier1`. В Tier1 (без `FEAT=1`) — нет загрузки статического поля и нет проверки cctor, тело ≈ `lea eax, [rcx+1]; ret`. В Tier0 — вызов helper для static base и сравнение.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> R2R: есть precompiled code
    [*] --> Tier0: нет R2R
    Tier0 --> Tier0Instr: 30 calls после 100ms delay
    R2R --> Tier1Instr: 30 calls
    Tier0Instr --> Tier1: 30 calls, PGO data собрана
    Tier1Instr --> Tier1: 30 calls
    Tier0 --> OSR: горячий цикл (patchpoint)
    Tier0Instr --> OSR: горячий цикл
    Tier1 --> [*]
```

## 7. Частые ошибки

- **`AggressiveOptimization` «для скорости».** В .NET 8+ отключает PGO и static-readonly folding через tiering → код часто медленнее. Использовать только для методов, вызываемых один раз с огромным циклом (и то OSR решает это лучше).
- Отключать tiering в проде (`TieredCompilation=false`) «чтобы сразу был быстрый код» — проигрываешь PGO и startup.
- Бенчмаркать без прогрева. BenchmarkDotNet прогревает, но ручной `Stopwatch` по 10 вызовам меряет Tier0.
- Сравнивать asm с SharpLab как «истину»: SharpLab показывает FullOpts без PGO.
- Ставить CPU limit < 1 ядра и удивляться долгому прогреву: background worker конкурирует с запросами.

## 8. Применение в проектах

- **ASP.NET Core:** warm-up перед `readiness` (вызвать горячие эндпойнты 50–100 раз), иначе первые реальные пользователи едят Tier0. Проверка: `dotnet-counters` `methods-jitted-count` растёт долго после старта → promotion ещё идёт.
- **Микросервисы:** rolling update в k8s с `maxSurge` — новые поды на Tier0 получают полный трафик; используй `startupProbe` + warm-up job или slow start на балансировщике.
- **Umbraco:** первые запросы к backoffice/front после рестарта App Service — R2R для Umbraco-сборок уже есть частично; добавь warm-up (`applicationInitialization` в IIS или `/umbraco/api/...` ping).

> [!tip] Архитектору
> Tiering превращает производительность в функцию времени жизни процесса. Для архитектуры это значит: частые рестарты, scale-to-zero и короткоживущие процессы (jobs, functions) никогда не достигают steady state → для них выбирают R2R/Native AOT, а для долгоживущих API — JIT + PGO.

## 9. Практическое задание

1. Запусти пример, сравни три листинга `Work`. Затем `FEAT=1` — ветка инвертируется.
2. Повтори с `DOTNET_TieredCompilation=0` — останется один FullOpts листинг, но `Feature.Enabled` может читаться из памяти (cctor ещё не выполнен на момент JIT).
3. BenchmarkDotNet: `[SimpleJob(RuntimeMoniker.Net11)]` с `[EnvironmentVariables("DOTNET_TieredPGO", "0")]` vs default — для метода с интерфейсным вызовом (см. [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]]).
4. ASP.NET Core minimal API: `bombardier`/`k6` 60 с сразу после старта; построй p99 по 5-секундным окнам. Ожидаемо: p99 падает в первые 5–30 с.

## 10. Senior/Lead вопросы

- Почему call counting начинается не сразу, а после задержки?
- Почему R2R-методы идут в Tier1-instrumented, а не Tier0-instrumented?
- Когда `AggressiveOptimization` вредит и почему?
- Как ты организуешь warm-up так, чтобы он не исказил PGO-профиль (нетипичные данные → неправильный GDV)?

## 11. Официальные источники

- [Tiered compilation runtime config](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/compilation)
- [Design doc — Tiered Compilation](https://github.com/dotnet/runtime/blob/main/docs/design/features/tiered-compilation.md)
- [Call counting design](https://github.com/dotnet/runtime/blob/main/docs/design/features/TieredCompilation-call-counting.md) ⚠️ путь может отличаться
- [Performance Improvements in .NET 8 — PGO/tiering](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/on-stack-replacement|On-Stack Replacement]]
- [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]] · [[07 — Compilation and Deployment/Topics/jit-vs-aot|JIT vs AOT]]
- [[11 — Practical Labs/09--dynamic-pgo-benchmark|Lab 09 — Dynamic PGO benchmark]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую state diagram tier'ов по памяти, включая R2R и OSR.
- [ ] Увидел три листинга одного метода и static readonly folding в Tier1.
- [ ] Измерил прогрев p99 у ASP.NET Core API.
- [ ] Могу объяснить вред `AggressiveOptimization` в .NET 8+.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
