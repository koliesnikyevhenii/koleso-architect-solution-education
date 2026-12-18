---
title: "14 — Native AOT vs JIT"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 14: Native AOT vs JIT

> [!summary] Цель
> Опубликовать **одно** приложение пятью способами — framework-dependent (JIT), self-contained, self-contained + ReadyToRun, self-contained + trimmed, **Native AOT** — и сравнить: размер publish, startup (time-to-Main и полное время процесса), peak working set, steady-state (tier-up у JIT vs «плоский» AOT), а также поведение кода, которому нужна reflection / dynamic code (`JsonSerializer` без source generator, `Expression.Compile`). Итог — таблица trade-off'ов для решения «AOT или нет» в конкретном сервисе.

## Условия

- .NET 11 SDK; одна машина, один RID (`win-x64` / `linux-x64` / `linux-arm64`), ноутбук на сети.
- **Native AOT prerequisites** (иначе publish падает):
  - Windows: Visual Studio 2022+ или Build Tools с workload **Desktop development with C++** (компонент `VC.Tools.x86.x64`).
  - Linux (Ubuntu/Debian): `sudo apt-get install -y clang zlib1g-dev`; (Alpine: `clang build-base zlib-dev`).
  - Кросс-ОС компиляция Native AOT не поддерживается: Linux-бинарь собирай на Linux (или в контейнере).
- Startup на Linux удобно мерить `hyperfine` (`sudo apt install hyperfine`); на Windows — `Measure-Command` в цикле.
- Код скомпилирован и запущен в JIT/R2R/trimmed вариантах 2026-12-18 (SDK 11.0.101, win-x64). **Native AOT publish на машине проверки не выполнен** — не было C++ workload (получена ошибка из «Troubleshooting»); AOT-шаги — по документации, отмечены ⚠️ там, где поведение не проверено руками.

## Код

`AotLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <InvariantGlobalization>true</InvariantGlobalization>
    <!-- анализаторы trim/AOT включены всегда: предупреждения видны уже при dotnet build -->
    <IsAotCompatible>true</IsAotCompatible>
  </PropertyGroup>
</Project>
```

`Program.cs`:

```csharp
using System.Diagnostics;
using System.Linq.Expressions;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Serialization;

var toMain = DateTime.Now - Process.GetCurrentProcess().StartTime;
string mode = args.Length > 0 ? args[0] : "startup";

Console.WriteLine($"{RuntimeInformation.FrameworkDescription} | {RuntimeInformation.RuntimeIdentifier} | " +
                  $"DynamicCode={RuntimeFeature.IsDynamicCodeSupported} | time-to-Main={toMain.TotalMilliseconds:F0} ms");

var orders = Enumerable.Range(1, 3).Select(i => new Order(i, $"SKU-{i}", i * 9.99m)).ToArray();

switch (mode)
{
    case "startup":
        Console.WriteLine(JsonSerializer.Serialize(orders, AppJsonContext.Default.OrderArray));
        break;

    case "reflection-json":   // в Native AOT: IL2026/IL3050 при publish и исключение в runtime
        try { Console.WriteLine(JsonSerializer.Serialize(orders)); }
        catch (Exception ex) { Console.WriteLine($"{ex.GetType().Name}: {ex.Message}"); }
        break;

    case "expression":        // в Native AOT Compile() откатывается на интерпретатор
        Expression<Func<int, int>> e = x => x * 2 + 1;
        var f = e.Compile();
        var sw = Stopwatch.StartNew();
        long acc = 0;
        for (int i = 0; i < 20_000_000; i++) acc += f(i);
        Console.WriteLine($"expression delegate: {sw.ElapsedMilliseconds} ms (acc={acc})");
        break;

    case "steady":            // steady-state: несколько раундов одной и той же работы
        IShape[] shapes = Enumerable.Range(0, 4096)
            .Select(i => i % 10 == 0 ? (IShape)new Square(i) : new Circle(i)).ToArray();
        for (int round = 1; round <= 6; round++)
        {
            var r = Stopwatch.StartNew();
            double total = 0;
            for (int k = 0; k < 2_000; k++)
                foreach (var s in shapes) total += s.Area();
            Console.WriteLine($"round {round}: {r.ElapsedMilliseconds,5} ms (total={total:E3})");
        }
        break;
}

Console.WriteLine($"PeakWorkingSet={Process.GetCurrentProcess().PeakWorkingSet64 / 1024 / 1024} MB");

public record Order(int Id, string Sku, decimal Price);

[JsonSerializable(typeof(Order[]))]
internal partial class AppJsonContext : JsonSerializerContext { }

public interface IShape { double Area(); }
public sealed class Circle(double r) : IShape { public double Area() => Math.PI * r * r; }
public sealed class Square(double a) : IShape { public double Area() => a * a; }
```

## Команды

**Windows PowerShell:**

```powershell
mkdir AotLab; cd AotLab; dotnet new console -f net11.0   # вставить файлы
dotnet build -c Release                                  # уже здесь: IL2026 + IL3050 на строке reflection-json

dotnet publish -c Release -o out/fdd                                                     # JIT, нужен shared runtime
dotnet publish -c Release -r win-x64 --self-contained -o out/sc                          # JIT + runtime рядом
dotnet publish -c Release -r win-x64 --self-contained -p:PublishReadyToRun=true -o out/r2r
dotnet publish -c Release -r win-x64 --self-contained -p:PublishTrimmed=true -o out/trim
dotnet publish -c Release -r win-x64 -p:PublishAot=true -o out/aot                       # Native AOT

# размер (без .pdb)
foreach ($d in 'fdd','sc','r2r','trim','aot') {
  $s = (Get-ChildItem "out/$d" -Recurse -File -Exclude *.pdb | Measure-Object Length -Sum).Sum
  '{0,-5} {1,8:N1} MB  {2} files' -f $d, ($s/1MB), (Get-ChildItem "out/$d" -File).Count }

# startup: 20 запусков, среднее и минимум
function Measure-Start($cmd) { 1..20 | % { (Measure-Command { & $cmd[0] $cmd[1..9] | Out-Null }).TotalMilliseconds } |
  Measure-Object -Average -Minimum }
Measure-Start @('dotnet', 'out/fdd/AotLab.dll', 'startup')
Measure-Start @('out/r2r/AotLab.exe', 'startup')
Measure-Start @('out/aot/AotLab.exe', 'startup')

# функциональные различия и steady state
out/aot/AotLab.exe reflection-json; out/aot/AotLab.exe expression; out/aot/AotLab.exe steady
dotnet out/fdd/AotLab.dll steady
```

**Linux (bash):**

```bash
RID=linux-x64   # или linux-arm64
dotnet publish -c Release -o out/fdd
dotnet publish -c Release -r $RID --self-contained -p:PublishReadyToRun=true -o out/r2r
dotnet publish -c Release -r $RID --self-contained -p:PublishTrimmed=true -o out/trim
dotnet publish -c Release -r $RID -p:PublishAot=true -o out/aot
du -sh --exclude='*.dbg' --exclude='*.pdb' out/*
hyperfine -w 3 -N 'dotnet out/fdd/AotLab.dll startup' './out/r2r/AotLab startup' './out/aot/AotLab startup'
/usr/bin/time -v ./out/aot/AotLab startup 2>&1 | grep 'Maximum resident'
./out/aot/AotLab reflection-json; ./out/aot/AotLab expression; ./out/aot/AotLab steady
```

## Ход эксперимента

1. **Build-time предупреждения.** `dotnet build` уже выдаёт `IL2026` (RequiresUnreferencedCode) и `IL3050` (RequiresDynamicCode) на `JsonSerializer.Serialize(orders)` — благодаря `IsAotCompatible`. Это главный навык: AOT-совместимость проверяется **анализатором до publish**. Строка с source-generated `AppJsonContext.Default.OrderArray` предупреждений не даёт.
2. **Размер.** Пробный прогон (win-x64): fdd ≈ 0.1 МБ / 5 файлов (только твоя сборка + json-конфиги), self-contained R2R ≈ 84 МБ / ~200 файлов, trimmed ≈ 22 МБ / ~40 файлов. Native AOT — один исполняемый файл; по документации и опыту он обычно меньше trimmed self-contained (порядка единиц МБ для console + STJ), ⚠️ размер на машине проверки не измерен. Отдельно лежат символы (`.pdb` на Windows, `.dbg` на Linux) — их не считай, но **храни** для разбора крэшей.
3. **Первая строка вывода** каждого варианта: `FrameworkDescription | RID | DynamicCode=… | time-to-Main=… ms`. JIT/R2R/trimmed — `DynamicCode=True`; Native AOT — `DynamicCode=False`. `time-to-Main` у AOT должен быть самым маленьким (нет загрузки CoreCLR, JIT и сборок). Между fdd и R2R на таком маленьком приложении разницы почти нет (пробный прогон: обе ≈ 100 мс полного времени процесса) — BCL в shared runtime уже R2R-скомпилирована; R2R собственного кода начинает выигрывать на больших приложениях (ASP.NET Core, Umbraco) с тысячами методов на старте. Первый запуск после publish всегда медленнее (холодный диск) — его отбрасывай; у trimmed в пробном прогоне первый запуск дал ~0.5 с против ~60–70 мс у последующих JIT-запусков.
4. **`reflection-json`.** Trimmed (проверено) и Native AOT: `InvalidOperationException: Reflection-based serialization has been disabled for this application. Either use the source generator APIs or explicitly configure the 'JsonSerializerOptions.TypeInfoResolver' property.` — при `PublishTrimmed`/`PublishAot` SDK выключает reflection-сериализацию STJ по умолчанию (`JsonSerializerIsReflectionEnabledByDefault=false`). В fdd тот же код работает. Мораль: предупреждение IL2026/IL3050 = будущий runtime-баг.
5. **`expression`.** В JIT `Expression.Compile()` генерирует IL → JIT → быстрый делегат. В Native AOT dynamic code нет: `Compile()` откатывается на **интерпретатор** выражений — код работает, но заметно медленнее (сравни ms; ⚠️ на AOT не измерено, масштаб зависит от выражения).
6. **`steady`.** JIT (fdd/sc): первые раунды медленнее, потом время падает (Tier0 → OSR/Tier1 + Dynamic PGO: GDV для `IShape.Area`). В пробном прогоне fdd: ~40 → ~16–20 ms к 4-му раунду. R2R: стартует с предкомпилированного кода, но горячие методы всё равно уходят в Tier1 — похожая кривая. Native AOT: время **ровное** с первого раунда, но без Dynamic PGO; на коде с интерфейсными вызовами steady state может оказаться хуже JIT — это и надо увидеть.
7. **Peak working set** (последняя строка) — сравни fdd/r2r/aot: AOT обычно заметно меньше (нет JIT, метаданных для reflection, загруженных IL-сборок).

### Подробное задание (вариации)

- **`<OptimizationPreference>Speed</OptimizationPreference>` vs `Size`** для AOT — размер и `steady`.
- **`<StackTraceSupport>false</StackTraceSupport>`**, `<UseSystemResourceKeys>true</UseSystemResourceKeys>` — сколько ещё «срезается» и что теряешь (тексты исключений, стеки).
- **ASP.NET Core Minimal API в AOT:** `dotnet new webapiaot -f net11.0` → publish AOT → сравни startup и RSS с JIT-вариантом; обрати внимание на `CreateSlimBuilder` и `JsonSerializerContext` в шаблоне.
- **Диагностика AOT-процесса:** `dotnet-counters monitor -n AotLab` (⚠️ EventPipe в Native AOT поддерживается частично и может требовать `<EventSourceSupport>true</EventSourceSupport>`; проверь на своей версии). `dotnet-dump`/SOS для AOT не работают — нужен native debugger (WinDbg/lldb) и `.pdb`/`.dbg`.
- **Runtime Async + AOT:** собери лабу 12 с `PublishAot=true` — Learn заявляет поддержку.

## Ожидаемый разбор

*Пример заполнения (качественный; JIT/R2R/trimmed-строки — из пробного прогона, AOT — ожидание по документации):*

> | Вариант | Размер | Startup | Peak WS | Steady state | Reflection/dynamic code |
> |---|---|---|---|---|---|
> | fdd (JIT) | ~0.1 МБ + shared runtime | ~100 мс (пробный прогон, 5 запусков) | средний | лучший после warm-up (PGO) | всё работает |
> | sc + R2R | самый большой (~83 МБ) | ~100 мс — на крошечном приложении R2R не выигрывает: BCL в shared runtime и так R2R | средний | как JIT после tier-up | всё работает |
> | sc + trimmed | средний | как sc | ниже | как JIT | STJ-reflection выключен, IL2026 |
> | Native AOT | малый, 1 файл | лучший | минимальный | ровный, без PGO | нет dynamic code; Expression → интерпретатор |
>
> **Механизм.** Native AOT = ILC (ILCompiler) компилирует всю программу заранее с whole-program анализом и trimming'ом; в процессе нет JIT и нет tiered compilation, поэтому нет Dynamic PGO; вместо полного CoreCLR — облегчённый runtime (NativeAOT runtime, тот же GC). R2R — заранее скомпилированный код **внутри** IL-сборок + JIT остаётся для tier-up. Trimming удаляет неиспользуемый IL по статическому анализу, отсюда ограничения reflection.
> **Решение для проекта.** AOT оправдан там, где важны cold start и память: serverless/Lambda, CLI-утилиты, sidecar'ы, scale-to-zero контейнеры. Для долгоживущего ASP.NET Core сервиса с тяжёлыми reflection-библиотеками (EF Core с динамическими запросами, AutoMapper, Umbraco) — JIT (+ R2R для старта) обычно практичнее.

## Troubleshooting

- **`vswhere.exe failed to locate Visual Studio with Microsoft.VisualStudio.Component.VC.Tools.x86.x64`** (получено на машине проверки) — установи workload *Desktop development with C++* (или Build Tools) и перезапусти терминал; см. https://aka.ms/nativeaot-prerequisites.
- **Linux: `clang: not found` / `cannot find -lz`** — `sudo apt-get install clang zlib1g-dev`.
- **AOT-бинарь падает на старте с `MissingMetadataException`/`NotSupportedException`** — ты проигнорировал IL-предупреждение; вернись к `dotnet build` и исправь все `IL2xxx/IL3xxx`.
- **Startup «прыгает»** — антивирус сканирует новый exe (Windows Defender): первые запуски отбрасывай, или добавь папку в исключения на время замера.
- **R2R publish без `-r`** — ReadyToRun требует RID.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]] · [[07 — Compilation and Deployment/Topics/jit-vs-aot|JIT vs AOT]] · [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]] · [[07 — Compilation and Deployment/Topics/crossgen2|Crossgen2]] · [[07 — Compilation and Deployment/Topics/trimming|Trimming]] · [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent|Self-contained vs Framework-dependent]] · [[07 — Compilation and Deployment/Topics/single-file-deployment|Single-file Deployment]] · [[07 — Compilation and Deployment/Topics/source-generators|Source Generators]] · [[07 — Compilation and Deployment/Topics/reflection-internals|Reflection Internals]] · [[07 — Compilation and Deployment/Topics/expression-trees|Expression Trees]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- Глава: [[07 — Compilation and Deployment/00 — Compilation and Deployment]] · лабы [[11 — Practical Labs/09--dynamic-pgo-benchmark|09 — Dynamic PGO]] (почему AOT без PGO), [[11 — Practical Labs/12--traditional-async-vs-runtime-async|12 — Runtime Async]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Метапрограммирование 10 — Native AOT и trimming]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|Source Generators]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/07 — Expression Trees и Expression.Compile|Expression Trees и Expression.Compile]]

## Критерии завершения

- [ ] Пять publish-вариантов собраны; таблица «размер / startup / peak WS / steady» заполнена своими числами + `dotnet --info`.
- [ ] Показаны IL2026/IL3050 при `build` и исключение `reflection-json` в trimmed/AOT.
- [ ] Кривая `steady` для JIT и AOT сохранена и объяснена (tier-up/PGO vs фиксированный код).
- [ ] Записан вывод «AOT для сервиса X: да/нет, потому что…».
