---
title: "RyuJIT Architecture"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# RyuJIT Architecture

> [!summary] Коротко
> RyuJIT — единственный JIT CoreCLR (x64, x86, Arm64, Arm32, LoongArch64, RISC-V). Он получает IL одного метода через JIT-EE interface, строит flowgraph из basic blocks с деревьями `GenTree`, прогоняет ~десятки фаз (importer → inlining → morph → SSA/VN → CSE/assertion prop/range check → loop opts → lowering → LSRA → codegen) и отдаёт VM машинный код + GC info + unwind info. Один и тот же JIT работает в трёх режимах: runtime JIT, crossgen2 (ReadyToRun) и ILC (Native AOT). Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт.** JIT — это библиотека (`clrjit.dll` / `libclrjit.so`), которую VM вызывает через `ICorJitCompiler::compileMethod`. Вход: `CORINFO_METHOD_INFO` (IL bytes, locals signature, max stack, EH clauses) + интерфейс `ICorJitInfo`, через который JIT *спрашивает* у VM всё остальное: layout типов, разрешение токенов, можно ли инлайнить метод X в Y, адреса helper-функций (`CORINFO_HELP_NEWSFAST`, write barrier, cast helpers). Выход: native code buffer, **GC info** (где в каждой точке лежат живые ссылки — для GC и stack walk), **unwind info** (для исключений и stack walking), debug info (IL offset ↔ native offset, где живут locals).

**Implementation detail:** всё, что внутри — набор фаз, представление IR, эвристики. Гарантии даёт только ECMA-335 и memory model .NET; JIT вправе переставлять, удалять, дублировать код, если наблюдаемое поведение однопоточной программы (и гарантии memory model для многопоточной) не меняется.

## 2. Зачем это нужно

- Понять, **почему один и тот же C# даёт разный asm** в Tier0 / Tier1 / R2R / Native AOT и на x64 vs Arm64.
- Объяснять производственные симптомы: высокий CPU при старте (JIT time), «первый запрос медленный», регрессии после смены версии runtime, разницу Graviton vs x64.
- Понимать, что *тот же JIT* оптимизирует и AOT-код, но без runtime-информации (нет PGO, нет точного CPU → R2R нацелен на baseline ISA).

## 3. Как работает под капотом

Pipeline (BOTR «RyuJIT Overview», упрощённо, порядок фаз меняется между версиями):

1. **Importer** — читает IL, строит `BasicBlock`-и и деревья `GenTree` (HIR). Стековая машина IL превращается в деревья выражений; spill во временные `lclVar` при необходимости.
2. **Inlining** — для каждого call site запускается observer/policy (`DefaultPolicy`, `ExtendedDefaultPolicy` с .NET 7, учитывает PGO); инлайни импортируются рекурсивно в тот же граф.
3. **Morph** — канонизация: раскрытие intrinsics, struct promotion (с .NET 8 добавлен *physical promotion*), упрощения, вставка helper calls, `GT_BOUNDS_CHECK`.
4. **Flowgraph opts** — удаление недостижимых блоков, compaction, profile-based layout (в .NET 10 — 3-opt layout как решение asymmetric TSP).
5. **SSA + Value Numbering** — liveness, SSA-форма для tracked locals, VN (liberal/conservative) — основа для:
6. **Global opts** — CSE, assertion propagation (null checks, ranges, типы), range check elimination, redundant branch opts, copy propagation, если-конверсия (если-конверсия в `cmov/csel` — с .NET 8).
7. **Loop opts** — распознавание natural loops, inversion, cloning, unrolling, LICM, IV opts/strength reduction (.NET 9).
8. **Rationalize → LIR** — деревья линеаризуются в Low-level IR (порядок выполнения явный).
9. **Lowering** — архитектурно-зависимые формы: адресные режимы `[base+index*scale+disp]`, contained operands, выбор инструкций для intrinsics.
10. **LSRA** — Linear Scan Register Allocator: интервалы жизни, spill/split, учёт calling convention (callee-saved/caller-saved).
11. **Codegen + Emitter** — генерация инструкций по instruction groups (IG), prolog/epilog, GC info encoder, unwind codes.

**Режимы оптимизации:** `MinOpts` (Tier0, debug: почти без оптимизаций, все locals на стеке), `FullOpts` (Tier1 / R2R / AOT). Методы > ~60 000 IL bytes или с огромным числом locals JIT может компилировать в MinOpts принудительно (⚠️ точные пороги — `DEFAULT_MIN_OPTS_*` в `compiler.h`, меняются).

**Затраты:** JIT time для типичного метода — десятки–сотни микросекунд; Tier1 дороже Tier0 в разы. Поэтому существуют tiering и R2R.

## 4. История и сравнение платформ

- **.NET Framework ≤ 4.5:** два разных JIT — JIT32 (x86) и JIT64 (x64, наследие компилятора Visual C++ — медленный по compile time).
- **.NET Framework 4.6 (2015):** RyuJIT заменил JIT64 на x64 (знаменитый баг с tail call в 4.6 RTM). x86 на Framework остался JIT32.
- **.NET Core 2.0+:** RyuJIT на всех архитектурах; open source в `dotnet/runtime/src/coreclr/jit`.
- **.NET Core 3.0:** tiered compilation по умолчанию, hardware intrinsics.
- **.NET 6–8:** PGO, OSR, physical promotion, AVX-512, если-конверсия (см. [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11|JIT improvements in .NET 6–11]]).
- **.NET 10:** graph-based loop recognition для loop inversion, 3-opt block layout, shared-register struct args.
- **.NET 11 (GA 2026-11-10):** baseline x64 поднят до `x86-64-v2`, R2R target на Windows/Linux x64 — `x86-64-v3` (AVX2/BMI/FMA); пролог больше не обязан помещаться в одну IG; JIT компилирует отдельные runtime-async версии методов.
- **Mono:** отдельный JIT (`mini`) + LLVM backend; на iOS/WASM — AOT/interpreter. Выводы RyuJIT на Mono не переносить.

## 5. Пример C# / IL

```csharp
// Program.cs — net11.0, Release
using System.Runtime.CompilerServices;

static int Run() { int s = 0; for (int i = 0; i < 1_000; i++) s += Add(i, 3); return s; }
Console.WriteLine(Run());

[MethodImpl(MethodImplOptions.NoInlining)]
static int Add(int a, int b) => a + b;
```

IL метода `Add`: `ldarg.0; ldarg.1; add; ret`.

```bash
# Увидеть все фазы и asm на Tier0 и Tier1
DOTNET_JitDisasm="Add" DOTNET_JitStdOutFile=add.asm dotnet run -c Release
DOTNET_JitDisasmSummary=1 dotnet run -c Release   # список всех скомпилированных методов + tier
```

Ожидаемый x64 (Tier1/FullOpts, Windows ABI; SysV — `edi/esi`):

```asm
; Assembly listing for method Program:<<Main>$>g__Add|0_1(int,int):int (Tier1)
       lea      eax, [rcx+rdx]
       ret
```

В Tier0 тот же метод: пролог с `push rbp`, аргументы сохраняются в стек (`mov dword ptr [rbp+10h], ecx`), затем загружаются обратно — так выглядит MinOpts. Полный дамп фаз (`DOTNET_JitDump`) доступен только в **Checked/Debug** сборке JIT.

## 6. Схема

```mermaid
flowchart TB
    VM["VM: MethodDesc, ICorJitInfo"] -->|"IL + EH + sig"| IMP["Importer: IL → HIR GenTree"]
    IMP --> INL["Inliner + PGO policy"]
    INL --> MOR["Morph, struct promotion"]
    MOR --> SSA["SSA + Value Numbering"]
    SSA --> OPT["CSE, assertion prop, range check, loop opts"]
    OPT --> LIR["Rationalize → LIR"]
    LIR --> LOW["Lowering (arch-specific)"]
    LOW --> LSRA["LSRA register allocation"]
    LSRA --> CG["Codegen + Emitter"]
    CG -->|"code + GC info + unwind"| VM
    VM -.->|"resolveToken, getClassAttribs, canInline"| IMP
```

## 7. Частые ошибки

- Смотреть asm в **Debug** или Tier0 и делать вывод о «плохом JIT». Всегда Release + Tier1 (или `DOTNET_TieredCompilation=0` для эксперимента, с оговоркой, что PGO тогда не работает).
- Думать, что JIT «видит всю программу». Он компилирует **один метод** (+ инлайни), межпроцедурного анализа почти нет.
- Считать, что R2R/AOT-код идентичен Tier1: нет PGO, другой target ISA, cross-module inlining ограничен.
- Путать `DOTNET_JitDisasm` (работает в release runtime с .NET 7) и `DOTNET_JitDump` (только checked JIT).

## 8. Применение в проектах

- **ASP.NET Core:** холодный старт = тысячи JIT-компиляций. Метрика `System.Runtime` → `methods-jitted-count`, `time-in-jit` (dotnet-counters). Если JIT time доминирует в первые секунды — R2R/composite R2R, Native AOT (для minimal API), прогрев перед readiness probe.
- **Микросервисы / k8s:** CPU limit 0.5–1 vCPU замедляет background Tier1-компиляцию → дольше работаете на Tier0-коде. Это реальная причина «сервис медленный первые 30–60 секунд после деплоя».
- **Umbraco:** большой граф DI + Razor views + uSync при старте → тысячи методов; сравнить `time-in-jit` на старте с ReadyToRun и без.

> [!tip] Архитектору
> Архитектура JIT определяет компромисс «время старта vs пиковая производительность vs размер». Выбор JIT+tiering / R2R / Native AOT — это архитектурное решение уровня сервиса (serverless, scale-to-zero, плотность подов), а не микрооптимизация.

## 9. Практическое задание

1. Создай консоль `net11.0`, вставь пример выше.
2. `DOTNET_JitDisasmSummary=1 DOTNET_JitStdOutFile=summary.txt dotnet run -c Release` — посчитай, сколько методов скомпилировано и в каких tier (`Tier0`, `Instrumented Tier0`, `Tier1`, `OSR`).
3. `DOTNET_JitDisasm="Add"` — сравни Tier0 vs Tier1 листинг: число инструкций, использование стека.
4. Повтори с `DOTNET_ReadyToRun=0` и с `DOTNET_TieredCompilation=0`; запиши, как меняется список.
5. Открой `src/coreclr/jit/compphases.h` в dotnet/runtime и сопоставь фазы с пунктами раздела 3.
Наблюдение: в Tier1 `Add` — 1–2 инструкции; в Tier0 — 6–10 со stack traffic.

## 10. Senior/Lead вопросы

- Что JIT получает от VM, а что вынужден спрашивать через `ICorJitInfo`? Почему это важно для R2R version bubble?
- Почему GC info обязателен и что будет, если JIT ошибётся в live ranges ссылок?
- Чем отличается оптимизация одного и того же метода в Tier1, crossgen2 и ILC?
- Почему поднятие baseline ISA в .NET 11 — архитектурное, а не только performance-изменение (железо в on-prem, старые VM)?

## 11. Официальные источники

- [BOTR — RyuJIT Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/ryujit-overview.md)
- [BOTR — JIT/EE interface, ryujit-tutorial](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/jit)
- [JIT source](https://github.com/dotnet/runtime/tree/main/src/coreclr/jit)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Viewing JIT disassembly](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/viewing-jit-dumps.md)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]]
- [[04 — JIT Compiler/Topics/il-to-native-code|IL to Native Code]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]
- [[07 — Compilation and Deployment/Topics/crossgen2|crossgen2]] · [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]]
- [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу по памяти нарисовать pipeline фаз и сказать, где живут inlining, CSE, range check, LSRA.
- [ ] Снял `JitDisasmSummary` и disasm одного метода в Tier0 и Tier1.
- [ ] Объясняю разницу JIT / crossgen2 / ILC использования одного и того же RyuJIT.
- [ ] Могу связать JIT time со startup-симптомом в k8s.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
