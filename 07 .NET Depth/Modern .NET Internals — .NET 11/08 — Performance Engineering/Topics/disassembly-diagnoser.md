---
title: "Disassembly Diagnoser"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Disassembly Diagnoser

> [!summary] Коротко
> `[DisassemblyDiagnoser]` показывает **нативный код, который реально исполнялся** в бенчмарке (после прогрева — Tier-1 с PGO), а не «как, по-моему, это скомпилируется». Это мост между главой [[04 — JIT Compiler/Topics/ryujit-architecture|JIT]] и замерами: bounds checks, inlining, devirtualization, SIMD, branchless-код. Альтернативы без BDN — `DOTNET_JitDisasm`, SharpLab, Disasmo. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Диагност BenchmarkDotNet. Параметры (основные): `maxDepth` (глубина рекурсивного дизассемблирования вызываемых методов, по умолчанию 1), `printSource`, `printInstructionAddresses`, `exportGithubMarkdown`, `exportHtml`, `exportCombinedDisassemblyReport`, `exportDiff` (diff asm между бенчмарками/рантаймами), `filters` ⚠️ (имена параметров сверить с версией BDN 0.15.x).

Результат: `BenchmarkDotNet.Artifacts/results/*-asm.md` — asm каждого бенчмарка и вызываемых методов + размер кода в байтах (колонка `Code Size`).

## 2. Зачем это нужно

Бенчмарк говорит «на 40 % быстрее», asm объясняет **почему** — и защищает от неверных обобщений: может, выигрыш от того, что JIT выкинул вашу работу (DCE), а не от «лучшего алгоритма». Типичные вопросы: остался ли bounds check в цикле? заинлайнился ли метод? девиртуализирован ли интерфейсный вызов (guarded devirtualization от PGO)? использует ли код AVX2/AVX-512? есть ли boxing / вызов helper-а (`CORINFO_HELP_*`)?

## 3. Как работает под капотом

- После основных итераций BDN запускает процесс бенчмарка ещё раз (или в конце прогона), и **ClrMD** (`Microsoft.Diagnostics.Runtime`) подключается к живому процессу (attach/snapshot), находит `MethodDesc` бенчмарка, получает адрес **текущего** native-кода (после tiering это Tier-1/OSR-версия) и его размер.
- Байты кода дизассемблируются библиотекой **Iced** (x86/x64) или Capstone-подобным решением для Arm64 ⚠️; адреса вызовов резолвятся в имена методов через ClrMD (`call System.Linq.Enumerable.Sum(...)`) или в helper-ы JIT.
- Рекурсия по `call`-ам до `maxDepth` — так видно, что вызывается и не заинлайнилось.
- Поддержка: Windows/Linux/macOS, x64 и Arm64 ⚠️; для NativeAOT toolchain — отдельный механизм ⚠️.

Альтернативы:
- `DOTNET_JitDisasm="Calculate"` (Release runtime, .NET 7+) — JIT печатает asm **каждой** компиляции метода (Tier-0, OSR, Tier-1 — смотри заголовок `; Tier0`/`; Tier1`/`; with Dynamic PGO`). `DOTNET_JitDisasmSummary=1` — список всех скомпилированных методов и их tier; `DOTNET_JitStdOutFile=jit.txt` — в файл; `DOTNET_JitDisasmDiffable=1` — без адресов для diff.
- **SharpLab.io** — быстрый взгляд (обычно без tiering/PGO, т.е. «как full-opts») — не равно реальному Tier-1 с PGO.
- **Disasmo** (VS-расширение, EgorBo) — asm метода по клику из IDE.

## 4. История и сравнение платформ

- **.NET Framework:** asm смотрели в VS Disassembly window под отладчиком (с отключённой «Suppress JIT optimization» — иначе Debug-код) или WinDbg `!u`.
- **.NET Core 2.x–6:** `COMPlus_JitDisasm` работал только с Checked/Debug сборкой JIT; BDN-диагност стал главным способом в Release.
- **.NET 7:** `DOTNET_JitDisasm` работает в Release runtime — революция для простых экспериментов.
- **.NET 8:** Dynamic PGO по умолчанию → asm Tier-1 содержит guarded devirtualization / hot-cold splitting ⚠️; asm в SharpLab и в бенчмарке может отличаться.
- **.NET 9–11:** AVX-512 / Arm64 SVE пути, расширенный escape analysis ⚠️ — asm сильнее зависит от железа и версии.

## 5. Пример C# / IL

Bounds check elimination:

```csharp
[DisassemblyDiagnoser(maxDepth: 1, printSource: true, exportDiff: true)]
public class BoundsBench
{
    private int[] _a = Enumerable.Range(0, 1024).ToArray();
    private int _n = 1024;

    [Benchmark(Baseline = true)]
    public int Canonical() { var s = 0; for (var i = 0; i < _a.Length; i++) s += _a[i]; return s; }   // check снят

    [Benchmark]
    public int ExternalBound() { var s = 0; var a = _a; for (var i = 0; i < _n; i++) s += a[i]; return s; } // check остаётся

    [Benchmark]
    public int Span() { var s = 0; foreach (var x in _a.AsSpan()) s += x; return s; }
}
```

Форма x64-asm (упрощённо; регистры, развёртка и векторизация зависят от версии/CPU):

```asm
; ExternalBound — проверка на каждой итерации
M00_L00:
       cmp       ecx, r8d            ; i < a.Length ?
       jae       short M00_L01       ; → CORINFO_HELP_RNGCHKFAIL
       add       eax, [rdx+rcx*4+10h]
       inc       ecx
       cmp       ecx, r9d            ; i < _n
       jl        short M00_L00
M00_L01:
       call      CORINFO_HELP_RNGCHKFAIL
```

В `Canonical` пары `cmp/jae` внутри цикла нет — JIT доказал `i < a.Length` ([[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]]). Быстрый эквивалент без BDN:

```bash
DOTNET_JitDisasm="ExternalBound" DOTNET_JitStdOutFile=jit.txt dotnet run -c Release
# PowerShell: $env:DOTNET_JitDisasm="ExternalBound"; dotnet run -c Release
```

## 6. Схема

```mermaid
flowchart LR
    B["Бенчмарк прогрет (Tier-1 + PGO)"] --> C["ClrMD: MethodDesc → native code addr/size"]
    C --> I["Disassembler (Iced / Arm64)"]
    I --> R["Резолв call → методы / JIT helpers"]
    R --> M["maxDepth рекурсия"]
    M --> O["*-asm.md / html / diff"]
    J["DOTNET_JitDisasm (все tiers)"] -.-> O2["stdout / jit.txt"]
    S["SharpLab (full opts, без PGO)"] -.-> O3["быстрый взгляд"]
```

## 7. Частые ошибки

- Смотреть asm Tier-0 (первая компиляция в `DOTNET_JitDisasm`) и делать выводы о steady state.
- Считать SharpLab = прод: там нет Dynamic PGO и реального CPU-набора инструкций.
- Сравнивать asm с разных CPU (AVX2 vs AVX-512 vs Arm64) без указания железа.
- Игнорировать `call CORINFO_HELP_*` — это и есть «скрытая» стоимость (boxing, cast, write barrier, static base).
- Ожидать, что asm объяснит I/O- или GC-время — это про CPU-код метода.

## 8. Применение в проектах

- **ASP.NET Core:** проверить, что горячий парсер/сериализатор не содержит bounds checks и интерфейсных вызовов в цикле; что `Span`-код векторизуется.
- **Микросервисы / общие библиотеки:** `exportDiff` между `net10.0` и `net11.0` при обновлении runtime — увидеть, что изменилось в hot path.
- **Umbraco:** редко нужно напрямую; полезно при оптимизации собственного хеширования/парсинга URL/кэш-ключей.

> [!tip] Архитектору
> Asm — уровень доказательства для спорных low-level решений («переписываем на unsafe/SIMD»). Если asm безопасной версии уже оптимален, unsafe-код не нужен — это аргумент за поддерживаемость.

## 9. Практическое задание

1. Запусти `BoundsBench`; в `*-asm.md` найди `cmp/jae` + `CORINFO_HELP_RNGCHKFAIL` в `ExternalBound` и их отсутствие в `Canonical`.
2. Тот же метод через `DOTNET_JitDisasm` — найди все версии (Tier0, OSR?, Tier1) и сравни размер кода.
3. Открой его в SharpLab — чем отличается от Tier-1 с PGO?
4. Бенчмарк интерфейсного вызова в цикле (`IShape.Area()` с одной реализацией): найди guarded devirtualization в asm (.NET 8+) и сравни с `DOTNET_TieredPGO=0`.
5. Повтори [[11 — Practical Labs/08--jit-assembly]].

## 10. Senior/Lead вопросы

- Почему asm в SharpLab может отличаться от asm в бенчмарке?
- Как увидеть, что bounds check снят, и при каких формах цикла он остаётся?
- Что такое `CORINFO_HELP_*` и почему они важны?
- Как проверить, что код векторизован на целевом железе прод-кластера?

## 11. Официальные источники

- [BenchmarkDotNet — diagnosers](https://benchmarkdotnet.org/articles/configs/diagnosers.html) · [DisassemblyDiagnoser sample](https://benchmarkdotnet.org/articles/samples/IntroDisassembly.html)
- [JIT: viewing disassembly (dotnet/runtime docs)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/viewing-jit-dumps.md)
- [SharpLab](https://sharplab.io/) · [Disasmo](https://github.com/EgorBo/Disasmo) · [ClrMD](https://github.com/microsoft/clrmd)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]] · [[08 — Performance Engineering/Topics/microbenchmarking|Microbenchmarking]]
- [[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/simd|SIMD]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование: урок 4]]
- [[11 — Practical Labs/08--jit-assembly]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Читаю базовый x64-asm цикла: загрузка, сравнение, переход, helper-вызов.
- [ ] Нашёл снятый и неснятый bounds check.
- [ ] Видел разницу Tier-0 / Tier-1 / PGO в asm.
- [ ] Сделал asm-diff между двумя рантаймами.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
