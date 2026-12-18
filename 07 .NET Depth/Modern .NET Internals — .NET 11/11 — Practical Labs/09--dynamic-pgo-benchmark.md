---
title: "09 — Dynamic PGO Benchmark"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 09: Dynamic PGO Benchmark

> [!summary] Цель
> Увидеть **guarded devirtualization (GDV)** — главный выигрыш Dynamic PGO — в трёх местах: в цифрах BenchmarkDotNet (PGO on/off), в JIT-листинге (`DOTNET_JitDisasm`: Tier0 → instrumented → Tier1 с проверкой MethodTable) и в том, что для **полиморфного** call site выигрыш пропадает. Dynamic PGO включён по умолчанию с .NET 8; в .NET 11 он тоже включён.

## Условия

- .NET 11 SDK (`dotnet --info` → записать SDK, runtime, RID, OS, CPU).
- Release, без отладчика, ноутбук на питании от сети, фоновые задачи закрыты.
- BenchmarkDotNet из nuget.org. Стабильная **0.15.8 не умеет `net11.0` out-of-process** (`NotImplementedException: GetRuntimeVersion not implemented for NotRecognized`, проверено 2026-12-18), а `--inProcess` здесь не подходит — in-process Job не может выставить `DOTNET_TieredPGO`. Поэтому `0.16.0-preview.2`: с ней Job'ы с env-переменными и `DisassemblyDiagnoser` на SDK 11.0.101 работают (проверено). Когда выйдет стабильная 0.16 — переходи на неё.
- Ассемблерный листинг ниже — x64; на arm64 форма другая (`ldr`/`cmp`/`b.ne`), смысл тот же.

## Код

`PgoLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <Optimize>true</Optimize>
    <!-- TieredPGO по умолчанию true; не трогаем, переключаем через env в Job -->
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />
  </ItemGroup>
</Project>
```

`Program.cs`:

```csharp
using System.Runtime.CompilerServices;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Configs;
using BenchmarkDotNet.Jobs;
using BenchmarkDotNet.Running;

if (args.Length > 0 && args[0] == "jit")
{
    // Режим для DOTNET_JitDisasm: крутим call site ~2 с, чтобы метод прошёл
    // Tier0 -> Tier0 instrumented -> Tier1 (call counting + задержка tiering ~100 мс).
    IOp[] ops = Workload.Create(polymorphic: args.Length > 1 && args[1] == "poly");
    var sw = System.Diagnostics.Stopwatch.StartNew();
    long sum = 0;
    while (sw.ElapsedMilliseconds < 2000)
        sum += Workload.CallSite(ops, 1);
    Console.WriteLine(sum);
    return;
}

BenchmarkRunner.Run<PgoBench>(args: args);

public interface IOp { int Run(int x); }
public sealed class Add : IOp { public int Run(int x) => x + 1; }
public sealed class Mul : IOp { public int Run(int x) => x * 3; }
public sealed class Xor : IOp { public int Run(int x) => x ^ 0x5A; }
public sealed class Neg : IOp { public int Run(int x) => -x; }

public static class Workload
{
    public static IOp[] Create(bool polymorphic)
    {
        var ops = new IOp[1024];
        for (int i = 0; i < ops.Length; i++)
            ops[i] = !polymorphic ? new Add() : (i % 4) switch
            {
                0 => new Add(), 1 => new Mul(), 2 => new Xor(), _ => new Neg()
            };
        return ops;
    }

    // Интересующий нас call site: интерфейсный вызов, тип receiver'а статически неизвестен.
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int CallSite(IOp[] ops, int seed)
    {
        int acc = seed;
        foreach (var op in ops)
            acc = op.Run(acc);
        return acc;
    }

    // Делегатный call site: с .NET 8 JIT умеет GDV и для делегатов.
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static int DelegateSite(Func<int, int>[] fs, int seed)
    {
        int acc = seed;
        foreach (var f in fs) acc = f(acc);
        return acc;
    }
}

[Config(typeof(PgoConfig))]
[MemoryDiagnoser]
[DisassemblyDiagnoser(maxDepth: 2, printSource: true)]
public class PgoBench
{
    private IOp[] _mono = null!, _poly = null!;
    private Func<int, int>[] _delegates = null!;

    [GlobalSetup]
    public void Setup()
    {
        _mono = Workload.Create(polymorphic: false);
        _poly = Workload.Create(polymorphic: true);
        Func<int, int> inc = static x => x + 1;
        _delegates = Enumerable.Repeat(inc, 1024).ToArray();
    }

    [Benchmark(Baseline = true)] public int Monomorphic() => Workload.CallSite(_mono, 1);
    [Benchmark] public int Polymorphic() => Workload.CallSite(_poly, 1);
    [Benchmark] public int Delegate() => Workload.DelegateSite(_delegates, 1);
}

public class PgoConfig : ManualConfig
{
    public PgoConfig()
    {
        AddJob(Job.Default.WithId("PGO-on"));
        AddJob(Job.Default.WithId("PGO-off")
            .WithEnvironmentVariables(new EnvironmentVariable("DOTNET_TieredPGO", "0")));
        AddJob(Job.Default.WithId("TC-off")   // сразу FullOpts, без Tier0 и без профиля
            .WithEnvironmentVariables(new EnvironmentVariable("DOTNET_TieredCompilation", "0")));
    }
}
```

## Команды

**Windows PowerShell:**

```powershell
mkdir PgoLab; cd PgoLab
dotnet new console -f net11.0
dotnet add package BenchmarkDotNet --version 0.16.0-preview.2
# заменить Program.cs и .csproj кодом выше

# 1. Бенчмарк: три Job'а × три метода
dotnet run -c Release -- --filter "*PgoBench*"

# 2. JIT-листинг call site, мономорфный случай
$env:DOTNET_JitDisasm = "CallSite"
$env:DOTNET_JitStdOutFile = "$PWD\jit-mono.txt"
dotnet run -c Release -- jit
# 3. Полиморфный случай
$env:DOTNET_JitStdOutFile = "$PWD\jit-poly.txt"
dotnet run -c Release -- jit poly
# 4. Без PGO
$env:DOTNET_TieredPGO = "0"; $env:DOTNET_JitStdOutFile = "$PWD\jit-nopgo.txt"
dotnet run -c Release -- jit
Remove-Item Env:DOTNET_JitDisasm, Env:DOTNET_JitStdOutFile, Env:DOTNET_TieredPGO

# Обзор: какие методы на каком tier'е JIT-ились
$env:DOTNET_JitDisasmSummary = "1"; dotnet run -c Release -- jit | Select-String "CallSite"
Remove-Item Env:DOTNET_JitDisasmSummary
```

**Linux (bash):**

```bash
dotnet run -c Release -- --filter '*PgoBench*'
DOTNET_JitDisasm=CallSite DOTNET_JitStdOutFile=$PWD/jit-mono.txt dotnet run -c Release -- jit
DOTNET_JitDisasm=CallSite DOTNET_JitStdOutFile=$PWD/jit-poly.txt dotnet run -c Release -- jit poly
DOTNET_TieredPGO=0 DOTNET_JitDisasm=CallSite DOTNET_JitStdOutFile=$PWD/jit-nopgo.txt dotnet run -c Release -- jit
DOTNET_JitDisasmSummary=1 dotnet run -c Release -- jit | grep CallSite
```

> [!note] `dotnet run` сам по себе JIT-ит MSBuild — переменные `DOTNET_*`, выставленные в shell, влияют и на него. Если листинг засоряется, сначала `dotnet build -c Release`, затем запускай `bin/Release/net11.0/PgoLab(.exe) jit` напрямую.

## Ход эксперимента

1. **Гипотеза.** Запиши до запуска: «Monomorphic с PGO быстрее, чем без PGO, потому что интерфейсный вызов превращается в проверку типа + inlined тело; Polymorphic почти не выигрывает».
2. **Бенчмарк.** Дождись таблицы BDN. Смотри колонки `Job`, `EnvironmentVariables`, `Method`, `Mean`, `Code Size`, `Allocated`. Т.к. Job'ы различаются env-переменными, BDN считает `Ratio` **внутри** каждого Job'а — сравнивай `Mean` между Job'ами сам. Пробный прогон (SDK 11.0.101, x64, один запуск): `Monomorphic` в PGO-on оказался в разы быстрее, чем в PGO-off и TC-off, а `Code Size` — чуть больше (guard + fallback); масштаб у тебя будет другим. `Allocated` должен быть `-` везде (это не про аллокации — если не ноль, ты что-то боксируешь).
3. **Листинг: цепочка tier'ов.** В `jit-mono.txt` будет **несколько** листингов `CallSite` (проверено на SDK 11.0.101, win-x64). Заголовки:
   ```text
   ; Assembly listing for method Workload:CallSite(IOp[],int):int (Instrumented Tier0)
   ; Instrumented Tier0 code            <- в теле: call CORINFO_HELP_CLASSPROFILE32 перед interface call
   ; Assembly listing for method Workload:CallSite(IOp[],int):int (Tier1-OSR)
   ; optimized using Synthesized PGO    <- OSR-версия цикла, профиль ещё синтетический
   ; Assembly listing for method Workload:CallSite(IOp[],int):int (Tier1)
   ; optimized using Dynamic PGO
   ; with Dynamic PGO: fgCalledCount is 18
   ```
   `CORINFO_HELP_CLASSPROFILE32` в Instrumented Tier0 — это и есть сбор class profile на call site; `CORINFO_HELP_PATCHPOINT` — точка входа для OSR. ⚠️ Формулировки комментариев меняются между версиями — ищи по смыслу.
4. **Найди GDV в Tier1.** Реальный листинг (x64, SDK 11.0.101; адреса у тебя другие):
   ```asm
   G_M000_IG03:
          mov      rsi, 0x7FFD717AF498        ; MethodTable* класса Add (константа)
          lea      rdi, bword ptr [rcx+0x10]  ; начало элементов массива
   G_M000_IG04:
          mov      rcx, gword ptr [rdi]       ; ops[i]
          cmp      qword ptr [rcx], rsi       ; guard: MethodTable == Add?
          jne      SHORT G_M000_IG08          ; нет -> fallback
          inc      edx                        ; инлайненное Add.Run: x + 1
   G_M000_IG05:
          add      rdi, 8
          dec      ebx
          jne      SHORT G_M000_IG04
   ...
   G_M000_IG08:                               ; холодный путь
          mov      r11, 0x7FFD715B0038
          call     [r11]IOp:Run(int):int:this ; interface dispatch через stub
          mov      edx, eax
          jmp      SHORT G_M000_IG05
   ```
   Главная строка — `cmp qword ptr [rcx], rsi` с константой-MethodTable: это «guard». Заметь, что JIT ещё и убрал bounds check и вынес загрузку константы из цикла. В `jit-nopgo.txt` первым идёт обычный `(Tier0)` (не Instrumented), а в `(Tier1)` нет ни guard'а, ни `inc` — только `call [r11]IOp:Run`.
5. **Полиморфный случай.** В `jit-poly.txt` (на той же сборке) Tier1 по-прежнему содержит guard на `Add` + `inc`, но 75% итераций уходят в fallback `call`. ⚠️ Сколько типов JIT готов проверять за один call site и когда он отказывается от GDV, зависит от версии и распределения профиля — не утверждай число без листинга.
6. **TC-off.** Сравни Job `TC-off`: код сразу оптимизированный, но **без профиля** — guard'а нет. Это объясняет, почему «выключить tiered compilation ради скорости» в современных .NET обычно ухудшает steady state.
7. **DisassemblyDiagnoser.** BDN кладёт `*-asm.md` в `BenchmarkDotNet.Artifacts/results/` — сверь с JitDisasm.

### Подробное задание (вариации)

- **Delegate GDV:** листинг `DelegateSite` — guard сравнивает target method pointer делегата, тело лямбды инлайнится.
- **`DOTNET_ReadyToRun=0`:** BCL будет JIT-иться с Tier0 → её call sites тоже получают профиль. Сравни общий startup (`Measure-Command`) и steady state.
- **Смена «доминирующего» типа на ходу:** после 1 с работы подмени массив на `Mul`. Профиль уже собран, guard проверяет `Add` → постоянно fallback. Подумай, что это значит для сервисов с фазовым поведением (warm-up трафик ≠ боевой).
- **`sealed` и статически известный тип:** если `CallSite` принимает `Add[]`, JIT девиртуализирует без всякого PGO — сравни.

## Ожидаемый разбор

*Пример заполнения (качественный; твои числа зависят от CPU/версии):*

> **Наблюдение.** `Monomorphic` в `PGO-on` заметно быстрее `PGO-off` и `TC-off` (Ratio ощутимо < 1 относительно PGO-off). `Polymorphic` во всех Job'ах примерно одинаков и медленнее мономорфного. `Delegate` с PGO близок к `Monomorphic`. Allocated = 0 везде.
> **Механизм.** Tier0-instrumented код записал в class profile, какой MethodTable встречается на call site. Tier1 построил guarded devirtualization: `cmp [obj], MT_Add` → инлайненный `x + 1`; fallback — interface dispatch через virtual stub dispatch (resolve stub + cache). При 4 равновероятных типах guard срабатывает в ~25% и только добавляет проверку → выигрыша нет.
> **Альтернативные объяснения.** Разница могла бы быть из-за loop alignment / branch predictor — проверено листингом: в PGO-off нет guard'а и inlining'а, значит разница не случайна.
> **Дополнительная проверка.** Вариация со сменой доминирующего типа: Monomorphic деградирует до уровня PGO-off → подтверждает, что выигрыш — именно от профиля.

## Troubleshooting

- **Листинга нет:** метод не дошёл до Tier1 (мало времени) или имя фильтра неверное — используй `DOTNET_JitDisasm="*CallSite*"`, проверь `DOTNET_JitDisasmSummary=1`.
- **Видишь `(Tier1-OSR)`** — это нормально: цикл по 1024 элементам в Tier0-методе быстро набирает back-edge счётчик, и runtime делает On-Stack Replacement. Полноценный `(Tier1)` появляется позже, когда `CallSite` наберёт вызовы; если его нет — увеличь время работы в режиме `jit`.
- **BDN: «No Release build» / антивирус** — запускай из Release, исключи папку из Defender на время замера.
- **DisassemblyDiagnoser падает на новой версии** — пользуйся только JitDisasm, а BDN без диагностера.
- **Большой разброс (`StdDev`)** — турбобуст/термо-троттлинг; повтори, закрой браузер, зафиксируй план питания.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/on-stack-replacement|On-Stack Replacement]] · [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]] · [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]]
- Глава: [[04 — JIT Compiler/00 — JIT Compiler]] · предыдущая лаба [[11 — Practical Labs/08--jit-assembly|08 — JIT Assembly]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]] (Job'ы, env-переменные, DisassemblyDiagnoser)

## Критерии завершения

- [ ] Таблица BDN для трёх Job'ов сохранена вместе с `dotnet --info`.
- [ ] В Tier1-листинге найден guard (`cmp` с MethodTable) и инлайненное тело; в PGO-off его нет.
- [ ] Объяснено, почему полиморфный call site не выигрывает.
- [ ] Выполнена минимум одна вариация и записан вывод для production (warm-up, фазовое поведение, TC-off).
