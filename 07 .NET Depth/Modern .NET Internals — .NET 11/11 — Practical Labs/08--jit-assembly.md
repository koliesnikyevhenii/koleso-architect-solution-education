---
title: "08 — JIT Assembly"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 08: JIT Assembly

> [!summary] Цель
> Научиться снимать и читать машинный код, который RyuJIT генерирует для твоих методов, на **release-runtime без отладчика** (`DOTNET_JitDisasm`, `DOTNET_JitDisasmSummary`, `DOTNET_JitStdOutFile`, BenchmarkDotNet `DisassemblyDiagnoser`). На пяти методах увидеть: путь tiered compilation (Tier0 → Instrumented Tier0 → OSR → Tier1), удаление bounds check, **loop cloning**, guarded devirtualization (PGO) и прямой вызов/inlining для `sealed`.

## Условия

- .NET 11 SDK, x64 (проверено: Windows x64, runtime 11.0.1, CPU с AVX2 → в листинге `x64 + VEX`). На arm64 листинг будет в A64-ассемблере — механизмы те же, инструкции другие.
- `DOTNET_JitDisasm` работает в обычном (release) runtime начиная с .NET 7; раньше требовался checked JIT.
- BenchmarkDotNet **0.16.0-preview.2+** для режима `bench` (0.15.x падает на `net11.0` out-of-process, обход — `--inProcess`).
- Последовательность tier'ов, размеры кода и выбор оптимизаций зависят от версии runtime, CPU (ISA) и тайминга фонового tiering — сверяй **форму** листинга, а не байты.

## Код

`JitLab.csproj` — console `net11.0` + `<PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />`.

`Program.cs`:

```csharp
using System.Runtime.CompilerServices;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

if (args.Length > 0 && args[0] == "bench") { BenchmarkRunner.Run<KernelBenchmarks>(args: args[1..]); return; }

// Прогрев: вызываем методы много раз, чтобы tiered compilation дошла до Tier1
var data = Enumerable.Range(0, 1_000).ToArray();
Shape shape = new Circle(2);
long total = 0;
for (int iter = 0; iter < 200; iter++)
{
    total += Kernels.SumArray(data);
    total += Kernels.SumFirstN(data, data.Length);
    total += Kernels.SumSpan(data);
    total += (long)Kernels.AreaVirtual(shape);
    total += (long)Kernels.AreaSealed(new Circle(1));
    Thread.Sleep(1);                                   // даём фоновому tiering-потоку время перекомпилировать
}
Console.WriteLine(total);

public static class Kernels
{
    // 1. Канонический цикл: i < a.Length -> JIT доказывает 0 <= i < Length, bounds check убран
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int SumArray(int[] a)
    {
        int sum = 0;
        for (int i = 0; i < a.Length; i++) sum += a[i];
        return sum;
    }

    // 2. Граница из параметра: JIT не знает связи n и a.Length -> проверка остаётся (или клонирование цикла)
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int SumFirstN(int[] a, int n)
    {
        int sum = 0;
        for (int i = 0; i < n; i++) sum += a[i];
        return sum;
    }

    // 3. Span + foreach: тот же код, что и для массива
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int SumSpan(ReadOnlySpan<int> s)
    {
        int sum = 0;
        foreach (var x in s) sum += x;
        return sum;
    }

    // 4. Virtual call через базовый тип: guarded devirtualization (PGO) или indirect call
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static double AreaVirtual(Shape s) => s.Area();

    // 5. sealed тип: точный тип известен статически -> прямой вызов/inlining
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static double AreaSealed(Circle c) => c.Area();
}

public abstract class Shape { public abstract double Area(); }
public sealed class Circle(double r) : Shape { public override double Area() => Math.PI * r * r; }

[DisassemblyDiagnoser(maxDepth: 1, printSource: true)]
public class KernelBenchmarks
{
    private readonly int[] _data = Enumerable.Range(0, 1_000).ToArray();
    [Benchmark(Baseline = true)] public int SumArray() => Kernels.SumArray(_data);
    [Benchmark] public int SumFirstN() => Kernels.SumFirstN(_data, _data.Length);
    [Benchmark] public int SumSpan() => Kernels.SumSpan(_data);
}
```

Методы вынесены в именованный static class `Kernels`, чтобы фильтр `DOTNET_JitDisasm` был простым: локальные функции top-level программы получают mangled-имена вида `Program:<<Main>$>g__Sum|0_0`.

## Команды

**Windows PowerShell:**

```powershell
dotnet new console -n JitLab -f net11.0; cd JitLab
dotnet add package BenchmarkDotNet --prerelease
dotnet build -c Release
$exe = "bin\Release\net11.0\JitLab.dll"

# 1. Сводка: какие методы и в каких tier'ах компилировались
$env:DOTNET_JitDisasmSummary = "1"; $env:DOTNET_JitStdOutFile = "summary.txt"
dotnet $exe; Select-String -Path summary.txt -Pattern Kernels
Remove-Item env:DOTNET_JitDisasmSummary

# 2. Листинги конкретных методов (несколько имён — через пробел; поддерживается '*')
$env:DOTNET_JitDisasm = "Kernels:SumArray Kernels:SumFirstN Kernels:AreaVirtual"
$env:DOTNET_JitStdOutFile = "asm.txt"; dotnet $exe
Remove-Item env:DOTNET_JitDisasm, env:DOTNET_JitStdOutFile

# 3. Без tiering — сразу полностью оптимизированный код (FullOpts)
$env:DOTNET_TieredCompilation = "0"; $env:DOTNET_JitDisasm = "Kernels:*"; dotnet $exe
Remove-Item env:DOTNET_*

# 4. BenchmarkDotNet + DisassemblyDiagnoser
dotnet $exe bench --job short      # -> .\BenchmarkDotNet.Artifacts\results\KernelBenchmarks-asm.md
```

**Linux (bash):**

```bash
dotnet build -c Release; exe=bin/Release/net11.0/JitLab.dll
DOTNET_JitDisasmSummary=1 DOTNET_JitStdOutFile=summary.txt dotnet $exe; grep Kernels summary.txt
DOTNET_JitDisasm='Kernels:SumArray Kernels:SumFirstN Kernels:AreaVirtual' DOTNET_JitStdOutFile=asm.txt dotnet $exe
DOTNET_TieredCompilation=0 DOTNET_JitDisasm='Kernels:*' dotnet $exe
dotnet $exe bench --job short
```

Без `DOTNET_JitStdOutFile` листинг печатается в stdout вперемешку с выводом программы. SharpLab (режим *JIT Asm*) — быстрый способ для одного метода, но показывает FullOpts без PGO и может работать на другой версии runtime.

## Ход эксперимента

1. **Сводка tier'ов.** В `summary.txt` для каждого метода — несколько строк. Ожидаемая форма:
   ```
   JIT compiled Kernels:SumArray(int[]) [Instrumented Tier0, IL size=24, code size=163]
   JIT compiled Kernels:SumArray(int[]) [Tier1-OSR @0x10 with Synthesized PGO, IL size=24, code size=65]
   JIT compiled Kernels:SumArray(int[]) [Tier1 with Dynamic PGO, IL size=24, code size=24]
   JIT compiled Kernels:AreaVirtual(Shape) [Tier0, IL size=7, code size=39]
   JIT compiled Kernels:AreaVirtual(Shape) [Instrumented Tier0, IL size=7, code size=72]
   JIT compiled Kernels:AreaVirtual(Shape) [Tier1 with Dynamic PGO, IL size=7, code size=53]
   ```
   Методы с циклом сразу получают **Instrumented Tier0** с patchpoint'ом; горячий цикл в первом же вызове переходит в **Tier1-OSR** (On-Stack Replacement, `@0x10` — IL-offset цикла). После ~30 вызовов + задержки tiering метод перекомпилируется в **Tier1 with Dynamic PGO** — код в 5–7 раз компактнее Tier0. Методы без цикла: Tier0 → Instrumented Tier0 → Tier1. Точная последовательность (и повторные строки) — деталь версии runtime.
2. **Tier0 SumArray.** В `asm.txt` первый листинг помечен `(Instrumented Tier0)`: переменные живут на стеке (`[rbp-0x44]`), есть `call CORINFO_HELP_COUNTPROFILE32` (сбор профиля), `call CORINFO_HELP_PATCHPOINT` (счётчик для OSR) и проверка границ `cmp ecx, dword ptr [rax+0x08]` / `jae` → `CORINFO_HELP_RNGCHKFAIL`. Tier0 не оптимизирует ничего — цель: быстро скомпилировать.
3. **Tier1 SumArray.** Заголовок `; Tier1 code`, `; optimized using Dynamic PGO`. Тело — ~6 инструкций: `mov edx, dword ptr [rcx+0x08]` (Length), цикл `add eax, dword ptr [rcx]` / `add rcx, 4` / `dec edx` / `jne`. **Нет `RNGCHKFAIL`** — bounds check устранён, т.к. условие `i < a.Length` доказывает допустимость индекса. Заметь: JIT **не** векторизовал цикл — автовекторизации в RyuJIT нет, SIMD надо писать явно (`Vector<T>`, `Vector256`) или звать `Enumerable.Sum`/`TensorPrimitives`.
4. **Tier1 SumFirstN — loop cloning.** Листинг длиннее (~80 байт): сначала проверки `test rcx, rcx` (null) и `cmp r10d, edx` / `jl` (`a.Length >= n`?). Если да — **быстрая копия цикла без bounds check** (та же 4-инструкционная петля), иначе — **медленная копия** с `cmp r8d, r10d` / `jae` → `CORINFO_HELP_RNGCHKFAIL` в каждой итерации. JIT не может доказать `n <= a.Length` статически, поэтому клонирует цикл и выбирает версию по проверке перед входом.
5. **SumSpan.** Tier1 — та же петля, что у массива (`mov rdx, bword ptr [rcx]` — ссылка, `mov ecx, dword ptr [rcx+0x08]` — длина); `foreach` по Span = индексный цикл без проверок.
6. **AreaVirtual — guarded devirtualization.** Tier1: `mov rax, 0x7FF…` (адрес MethodTable `Circle`) → `cmp qword ptr [rcx], rax` → `jne` на fallback. Быстрый путь — **заинлайненный** `Circle.Area` (`vmulsd` × 2 и константа `3.14159265` в `RWD00`); fallback — `mov rax, [rcx]` / `mov rax, [rax+0x40]` / `call [rax+0x20]Shape:Area()` — обычный виртуальный вызов через vtable. Профиль Instrumented Tier0 сказал «здесь всегда Circle» — JIT сделал ставку с проверкой.
7. **AreaSealed.** Tier1 ~18 байт, без `call` и без проверки типа: `Circle` sealed → точный тип известен статически → прямой вызов → inlining.
8. **BenchmarkDotNet.** В `KernelBenchmarks-asm.md` — листинги с исходником (`printSource`), колонка `Code Size` в таблице. `SumArray` / `SumFirstN` / `SumSpan` близки по Mean: быстрый клон цикла работает так же, как версия без проверок.

### Вариации (меняй один фактор)

- **A. Без tiering.** `DOTNET_TieredCompilation=0`: в сводке только `[FullOpts]`, по одной строке на метод. `AreaVirtual` = 20 байт с обычным `call [rax+0x20]Shape:Area()` — **без GDV**: нет Tier0 → нет инструментирования → нет профиля → нет ставки на `Circle`. Наглядно, почему Dynamic PGO (default с .NET 8) — это ощутимая оптимизация.
- **B. Без PGO.** `DOTNET_TieredPGO=0` (tiering включён): Tier1 `AreaVirtual` снова без проверки MethodTable — индиректный вызов. Сравни Mean в `bench` для бенчмарка на `AreaVirtual` (добавь его сам).
- **C. Сломай доказательство.** В `SumArray` замени условие на `i <= a.Length - 1` или индекс на `a[i + 1]` с `i < a.Length - 1` — посмотри, остаётся ли `RNGCHKFAIL`/появляется ли клонирование. Затем вернись к канонической форме или используй `Span` + `foreach`.
- **D. Мегаморфный call site.** Добавь ещё 3 наследника `Shape` и в прогреве чередуй их: GDV либо пропадёт, либо проверит только самый частый тип (⚠️ число проверяемых типов и порог зависят от версии — в новых runtime бывает несколько guarded-кандидатов).

### Troubleshooting

- **Листинга нет** — неверное имя: формат `Class:Method` без namespace и сигнатуры (для generic/nested — используй `*`: `DOTNET_JitDisasm="*SumArray*"`). Проверь имя в `DOTNET_JitDisasmSummary`.
- **Есть только Tier0** — программа закончилась раньше, чем фоновый поток перекомпилировал метод (tiering delay ~100 мс, call count 30). Увеличь число итераций/`Sleep` или используй `DOTNET_TieredCompilation=0`.
- **Метод «не компилируется»** — он заинлайнен в вызывающий метод; для лабы стоит `[MethodImpl(NoInlining)]`. Методы BCL могут быть уже **ReadyToRun**-скомпилированы — для них листинг появится только при rejit в Tier1 (или поставь `DOTNET_ReadyToRun=0`).
- **Переменные «прилипли»** — в PowerShell `$env:` живёт до закрытия окна; после лабы `Remove-Item env:DOTNET_*`, иначе следующие `dotnet build`/тесты тоже начнут печатать ассемблер или работать без tiering.
- **`DisassemblyDiagnoser` пустой** — на Linux/macOS могут понадобиться права на чтение памяти дочернего процесса; используй `DOTNET_JitDisasm` как основной способ.

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, Windows x64, AVX2):*

**Наблюдение.** Каждый метод компилировался 3–4 раза. `SumArray`: Instrumented Tier0 163 байта → OSR 65 → Tier1 24 байта без bounds check. `SumFirstN`: Tier1 82 байта с двумя копиями цикла. `AreaVirtual`: Tier1 53 байта с проверкой MT `Circle` и заинлайненной формулой; при `TieredCompilation=0` — 20 байт с виртуальным вызовом. `AreaSealed`: 18 байт без вызовов.

**Механизм.** RyuJIT компилирует IL → IR → оптимизации → регистровая аллокация → кодогенерация. Tiered compilation разделяет «быстро запуститься» (Tier0, без оптимизаций, + инструментирование для PGO) и «быстро работать» (Tier1, с полным набором оптимизаций и профилем). OSR позволяет методу с долгим циклом перейти на оптимизированный код **посреди выполнения**, не дожидаясь следующего вызова. Range check elimination работает на доказательствах: `0 <= i < a.Length` из условия цикла; если доказательства нет — loop cloning: проверить инвариант один раз перед циклом и выбрать быструю копию. Devirtualization: точный тип известен (sealed, `new`, после inlining) → прямой вызов; не известен, но профиль показывает доминирующий тип → GDV (проверка MT + inline fast path + fallback).

**Альтернативные объяснения.** Разница размеров Tier1 между запусками — тайминг tiering (с каким профилем успел перекомпилироваться метод), а не случайность JIT. Повтори с одинаковым числом итераций.

**Практический вывод.** Пиши «доказуемые» циклы (`i < span.Length`, `foreach` по массиву/Span), делай классы `sealed` по умолчанию, не отключай Tiered PGO в проде; для микрооптимизаций смотри asm, а не догадывайся по C#.

## Связи

- [[04 — JIT Compiler/Topics/ryujit-architecture|RyuJIT Architecture]] · [[04 — JIT Compiler/Topics/il-to-native-code|IL to Native Code]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/on-stack-replacement|On-Stack Replacement]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [[04 — JIT Compiler/Topics/bounds-check-elimination|Bounds Check Elimination]] · [[04 — JIT Compiler/Topics/loop-optimizations|Loop Optimizations]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/simd|SIMD]] · [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11|JIT Improvements .NET 6–11]]
- [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]] · [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]]
- [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]] · [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]]
- Прикладное: [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|SIMD и векторизация]] (то, чего JIT сам не делает) · [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]]
- Соседние лабы: [[01--decompile-c-to-il|01 — IL]] · [[03--boxing-cost|03 — Boxing]] · [[09--dynamic-pgo-benchmark|09 — Dynamic PGO Benchmark]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] По `JitDisasmSummary` записана цепочка tier'ов для `SumArray` и `AreaVirtual`.
- [ ] В Tier1 найдены: отсутствие `RNGCHKFAIL` в `SumArray`, две копии цикла в `SumFirstN`, проверка MethodTable в `AreaVirtual`.
- [ ] Выполнена вариация A (без tiering → нет GDV) и одна из B/C/D.
