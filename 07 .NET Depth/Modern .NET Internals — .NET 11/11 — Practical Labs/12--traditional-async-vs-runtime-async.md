---
title: "12 — Traditional Async vs Runtime Async"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 12: Traditional Async vs Runtime Async

> [!summary] Цель
> Собрать **один и тот же** исходник двумя способами — compiler-generated async (default) и **Runtime Async** (`<Features>runtime-async=on</Features>`) — и сравнить по пяти осям: (1) что лежит в metadata/IL, (2) live stack trace, (3) exception stack trace и семантика `AsyncLocal`, (4) аллокации и время на sync- и suspension-путях в цепочках разной глубины, (5) размер сборки и поведение инструментов. Runtime Async в .NET 11 GA — **preview** (статус проверен 2026-12-18 по Learn «Runtime async», обновлено 2026-12-10).

> [!warning] Статус фичи (.NET 11, проверено 2026-12-18)
> - Opt-in для своего кода: `<Features>runtime-async=on</Features>` в `.csproj`; `EnablePreviewFeatures` **не** нужен.
> - Opt-out: `<UseRuntimeAsync>false</UseRuntimeAsync>`.
> - Переменные `DOTNET_RuntimeAsync` / `UNSUPPORTED_RuntimeAsync` из прототипов **удалены** — не используй.
> - Runtime и BCL .NET 11 **уже собраны** с Runtime Async — даже «классическое» приложение вызывает runtime-async код фреймворка.
> - Поддерживаются Native AOT и ReadyToRun (crossgen2).
> - Метод помечается `MethodImplOptions.Async` (флаг `0x2000`), `await` компилируется в `AsyncHelpers.Await(...)` / `AwaitAwaiter` / `UnsafeAwaitAwaiter` (spec: `dotnet/runtime/docs/design/specs/runtime-async.md`).

## Условия

- .NET 11 SDK (проверено на SDK 11.0.101 / runtime 11.0.1, win-x64). Записать `dotnet --info`.
- Release для обеих сборок, одинаковые настройки, одна машина.
- **BenchmarkDotNet:** стабильная 0.15.8 при out-of-process запуске на `net11.0` падает с `NotImplementedException: GetRuntimeVersion not implemented for NotRecognized` (проверено 2026-12-18). Поэтому в `.csproj` ниже стоит `0.16.0-preview.2` (с ней out-of-process на `net11.0` работает, проверено); альтернатива — 0.15.x + флаг `--inProcess` (так снята таблица в «Ожидаемом разборе»). Когда выйдет стабильная 0.16 — бери её.
- `ilspycmd` (`dotnet tool install -g ilspycmd`) или GUI ILSpy.

## Код

Структура: общий исходник + два проекта, отличающиеся **одной** строкой.

```text
RuntimeAsyncLab/
  Shared/Program.cs
  Classic/Classic.csproj
  RuntimeAsync/RuntimeAsync.csproj
```

`Classic/Classic.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>Classic</AssemblyName>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="../Shared/*.cs" />
    <RuntimeHostConfigurationOption Include="LabFlavor" Value="classic" />
    <PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />
  </ItemGroup>
</Project>
```

`RuntimeAsync/RuntimeAsync.csproj` — то же самое, но `AssemblyName`, `LabFlavor` и **одна** новая строка:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>RuntimeAsync</AssemblyName>
    <Features>runtime-async=on</Features>   <!-- единственное содержательное отличие -->
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="../Shared/*.cs" />
    <RuntimeHostConfigurationOption Include="LabFlavor" Value="runtime-async" />
    <PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />
  </ItemGroup>
</Project>
```

`Shared/Program.cs` (скомпилирован и запущен в обеих сборках 2026-12-18):

```csharp
using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

string mode = args.Length > 0 ? args[0] : "all";
if (mode == "bench") { BenchmarkRunner.Run<ChainBench>(args: args[1..]); return; }

Console.WriteLine($"Runtime {Environment.Version}, build = {AppContext.GetData("LabFlavor") ?? "?"}");
Detector.Print();

// 1. live stack trace на синхронном пути и после реальной suspension
await Chain.Level1Async(yieldFirst: false, printStack: true);
await Chain.Level1Async(yieldFirst: true, printStack: true);

// 2. exception stack trace
try { await Chain.ThrowingAsync(); }
catch (InvalidOperationException ex) { Console.WriteLine("--- exception stack ---\n" + ex.StackTrace); }

// 3. AsyncLocal / ExecutionContext семантика
await Chain.AsyncLocalCheckAsync();

public static class Chain
{
    private static readonly AsyncLocal<string?> Ambient = new();

    public static async Task<int> Level1Async(bool yieldFirst, bool printStack) => await Level2Async(yieldFirst, printStack) + 1;
    public static async Task<int> Level2Async(bool yieldFirst, bool printStack) => await Level3Async(yieldFirst, printStack) + 1;
    public static async Task<int> Level3Async(bool yieldFirst, bool printStack)
    {
        if (yieldFirst) await Task.Yield();
        if (printStack)
            Console.WriteLine($"--- live stack (yieldFirst={yieldFirst}) ---\n{new StackTrace(fNeedFileInfo: false)}");
        return 1;
    }

    public static async Task<int> ThrowingAsync()
    {
        await Task.Yield();
        return await InnerThrowAsync();
    }
    private static async Task<int> InnerThrowAsync()
    {
        await Task.Delay(1);
        throw new InvalidOperationException("boom");
    }

    public static async Task AsyncLocalCheckAsync()
    {
        Ambient.Value = "outer";
        await ChildSetsAsync();
        Console.WriteLine($"AsyncLocal after child: {Ambient.Value} (ожидается outer)");
    }
    private static async Task ChildSetsAsync()
    {
        Ambient.Value = "child";          // изменение внутри async-метода НЕ должно утечь наружу
        await Task.Yield();
        Console.WriteLine($"AsyncLocal in child after await: {Ambient.Value} (ожидается child)");
    }

    // для бенчмарка: цепочка глубины N без печати
    public static async Task<int> DepthAsync(int depth, bool yieldAtBottom)
    {
        if (depth == 0)
        {
            if (yieldAtBottom) await Task.Yield();
            return 1;
        }
        return await DepthAsync(depth - 1, yieldAtBottom) + 1;
    }
}

public static class Detector
{
    public static void Print()
    {
        var m = typeof(Chain).GetMethod(nameof(Chain.Level2Async))!;
        var impl = m.MethodImplementationFlags;
        bool asyncFlag = ((int)impl & 0x2000) != 0;              // MethodImplOptions.Async
        var sm = m.GetCustomAttribute<AsyncStateMachineAttribute>();
        int smTypes = typeof(Chain).GetNestedTypes(BindingFlags.NonPublic)
                                   .Count(t => typeof(IAsyncStateMachine).IsAssignableFrom(t));
        Console.WriteLine($"Level2Async: MethodImpl=0x{(int)impl:X} asyncFlag={asyncFlag}; " +
                          $"[AsyncStateMachine]={(sm is null ? "none" : sm.StateMachineType.Name)}; " +
                          $"state machine types in Chain: {smTypes}");
    }
}

[MemoryDiagnoser]
public class ChainBench
{
    [Params(1, 5, 20)] public int Depth;

    [Benchmark] public Task<int> SyncCompletion() => Chain.DepthAsync(Depth, yieldAtBottom: false);
    [Benchmark] public Task<int> RealSuspension() => Chain.DepthAsync(Depth, yieldAtBottom: true);
}
```

## Команды

**Windows PowerShell:**

```powershell
mkdir RuntimeAsyncLab; cd RuntimeAsyncLab; mkdir Shared, Classic, RuntimeAsync
# разложить файлы
dotnet build Classic -c Release
dotnet build RuntimeAsync -c Release

# 1-3: metadata, стеки, семантика
dotnet Classic/bin/Release/net11.0/Classic.dll
dotnet RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll

# 4: бенчмарки (in-process — см. «Условия»)
dotnet RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll bench --inProcess --filter "*"
dotnet Classic/bin/Release/net11.0/Classic.dll bench --inProcess --filter "*"

# 5: IL и размер
ilspycmd -il Classic/bin/Release/net11.0/Classic.dll -o il-classic
ilspycmd -il RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll -o il-ra
Select-String -Path il-ra/*.il -Pattern "AsyncHelpers::Await|d__" | Select-Object -First 10
Get-Item Classic/bin/Release/net11.0/Classic.dll, RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll |
  Select-Object Name, Length
```

**Linux (bash):**

```bash
mkdir -p RuntimeAsyncLab/{Shared,Classic,RuntimeAsync} && cd RuntimeAsyncLab
dotnet build Classic -c Release && dotnet build RuntimeAsync -c Release
dotnet Classic/bin/Release/net11.0/Classic.dll
dotnet RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll
dotnet RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll bench --inProcess --filter '*'
ilspycmd -il RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll -o il-ra
grep -nE "AsyncHelpers::Await|d__" il-ra/*.il | head
ls -l Classic/bin/Release/net11.0/Classic.dll RuntimeAsync/bin/Release/net11.0/RuntimeAsync.dll
```

## Ход эксперимента

1. **Детектор — фича реально включилась?** Первая строка вывода (`Detector.Print`). Наблюдённое на SDK 11.0.101:
   ```text
   Classic:      Level2Async: MethodImpl=0x0    asyncFlag=False; [AsyncStateMachine]=<Level2Async>d__2; state machine types in Chain: 8
   RuntimeAsync: Level2Async: MethodImpl=0x2000 asyncFlag=True;  [AsyncStateMachine]=none;              state machine types in Chain: 0
   ```
   Если в RuntimeAsync-сборке `asyncFlag=False` — флаг не применился (опечатка в `Features`, старый SDK, кэш `obj/`): дальнейшие сравнения бессмысленны.
2. **Live stack на синхронном пути (`yieldFirst=False`).** Classic: между каждым уровнем — пара frames `AsyncMethodBuilderCore.Start[TStateMachine]` + повтор имени метода (stub + `MoveNext`). Runtime Async: ровно `Level3Async → Level2Async → Level1Async → <Main>$ → <Main>`. Это и есть главный документированный выигрыш для профилировщиков и `StackTrace`.
3. **Live stack после реальной suspension (`yieldFirst=True`).** Важное наблюдение: **ни в одной** сборке live-стек не показывает `Level2Async`/`Level1Async` — после `Task.Yield` метод продолжается из ThreadPool, физического стека вызывающих нет. Classic добавляет frames `AsyncStateMachineBox.MoveNext` / `ExecutionContext.RunFromThreadPoolDispatchLoop`; Runtime Async — сразу `ThreadPoolWorkQueue.Dispatch`. «Логическую» async-цепочку после suspension показывают только инструменты, умеющие async causality (Visual Studio Parallel Stacks/Tasks, `dumpasync` в SOS).
4. **Exception stack.** Одинаков в обеих сборках (`InnerThrowAsync → ThrowingAsync → <Main>$`): форматирование исключений чистило async-frames и раньше. Семантика `AsyncLocal`: в обеих сборках `child` внутри дочернего метода и `outer` после возврата — изменение `ExecutionContext` в async-методе не утекает к вызывающему. Если увидишь расхождение — это баг preview, фиксируй версию и репорть.
5. **Бенчмарк.** Сравни колонки `Allocated` (детерминирована) и `Mean` (шумная) для `SyncCompletion` и `RealSuspension` при Depth 1/5/20. На что смотреть:
   - `SyncCompletion`, Depth 20: в Classic каждый уровень возвращает материализованный `Task<int>` (результаты > 8 не берутся из кэша) — аллокация растёт с глубиной; в Runtime Async промежуточные Task между runtime-async методами не создаются — остаётся только внешний Task.
   - `RealSuspension`: в Classic по box'у на каждый уровень, в Runtime Async — runtime-continuation'ы; разница растёт с глубиной. На малой глубине Runtime Async может аллоцировать **не меньше** — не обобщай.
6. **IL и размер.** В `il-ra` методы `Level*Async` содержат `call !!0 [System.Runtime]System.Runtime.CompilerServices.AsyncHelpers::Await<int32>(...)` (⚠️ точная запись зависит от версии ILSpy) и нет nested `<…>d__N`. DLL RuntimeAsync меньше (нет struct'ов и `MoveNext`).

### Подробное задание (вариации)

- **Смешанная граница:** вынеси `Level3Async` в class library **без** флага, а приложение собери с флагом. Проверь стек и аллокации: на границе runtime формирует thunk/Task, выигрыш промежуточных Task пропадает на этом ребре.
- **`ConfigureAwait(false)` и `ValueTask`:** добавь в цепочку `await x.ConfigureAwait(false)` и метод `async ValueTask<int>` — в IL увидишь другие перегрузки `AsyncHelpers.Await`.
- **Native AOT:** `dotnet publish RuntimeAsync -c Release -r win-x64 -p:PublishAot=true` (prereqs — лаба 14) — сравни размер native-бинаря с Classic.
- **Твой APM/профайлер:** запусти RuntimeAsync под dotnet-trace (`--profile dotnet-sampled-thread-time,dotnet-common`; старый профиль `cpu-sampling` удалён из инструмента) и открой в PerfView/Speedscope: стеки должны быть без builder-frames. Если используешь Application Insights/Datadog/OpenTelemetry auto-instrumentation или IL-weaver'ы (Fody, Metalama) — проверь, что они не завязаны на `[AsyncStateMachine]`/`IAsyncStateMachine`.

## Ожидаемый разбор

*Пример заполнения — один прогон, SDK 11.0.101, win-x64, BDN `ShortRun --inProcess` (Mean шумный, Allocated детерминирован; на твоём железе цифры будут другими):*

> | Метод | Depth | Classic Allocated | RuntimeAsync Allocated |
> |---|---|---|---|
> | SyncCompletion | 1 / 5 | 0 | 0 |
> | SyncCompletion | 20 | 936 B | 72 B |
> | RealSuspension | 1 | 222 B | 256 B |
> | RealSuspension | 5 | 648 B | 512 B |
> | RealSuspension | 20 | 2218 B | 1472 B |
>
> **Наблюдение.** Флаг `0x2000` есть, state machine types нет. Live stack на синхронном пути без builder-frames. Exception stack и `AsyncLocal` одинаковы. На глубокой синхронной цепочке Runtime Async оставляет одну аллокацию (внешний `Task<int>`) вместо Task на каждом уровне; на реальной suspension выигрыш растёт с глубиной, на Depth 1 его нет.
> **Механизм.** Classic: каждый уровень — отдельный builder, `Task<int>` как контракт между уровнями, box на suspension. Runtime Async: вызов runtime-async метода из runtime-async метода идёт по «async calling convention», значение `T` возвращается напрямую, Task материализуется только на границе с не-runtime-async кодом (здесь — у BDN, который ждёт `Task<int>`). Suspension сохраняет живые locals в runtime continuation; Learn описывает переиспользование continuation-объектов и элиминацию лишних capture/restore `ExecutionContext`.
> **Ограничения вывода.** Preview; один прогон; synthetic workload. Для сервиса решение принимается по профилю реального трафика и проверке инструментов, а не по этой таблице.

## Troubleshooting

- **BDN: `GetRuntimeVersion not implemented for NotRecognized`** — BDN 0.15.x не знает `net11.0`; `--inProcess` или BDN 0.16 preview.
- **`asyncFlag=False` в RuntimeAsync-сборке** — `dotnet build-server shutdown`, удали `obj/`/`bin/`, проверь `dotnet --version` ≥ 11.0.100 и написание `runtime-async=on`.
- **Ошибка компиляции на `await` внутри `lock`/с `ref`-local через await** — те же ограничения C#, что и раньше; runtime async не снимает языковые запреты.
- **Используешь `DOTNET_RuntimeAsync=1`** — не работает в .NET 11, удалено.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]] · [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler-generated Async vs Runtime Async]] · [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/asynclocal-t|AsyncLocal<T>]] · [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[06 — Async Internals/Topics/async-performance|Async Performance]] · [[12 — Whats New in .NET 11/00 — Whats New in .NET 11|What's New in .NET 11]]
- Лабы: [[11 — Practical Labs/11--manual-async-state-machine|11 — Manual Async State Machine]] (что именно исчезает) · [[11 — Practical Labs/13--task-vs-valuetask-benchmark|13 — Task vs ValueTask]] · [[11 — Practical Labs/14--native-aot-vs-jit|14 — Native AOT vs JIT]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]]

## Критерии завершения

- [ ] Детектор подтверждает флаг `0x2000` в одной сборке и state machine — в другой.
- [ ] Сохранены четыре live-стека (2 сборки × sync/suspension) и объяснено, почему после suspension вызывающих не видно ни там, ни там.
- [ ] Таблица Allocated/Mean для Depth 1/5/20 в обеих сборках + `dotnet --info`.
- [ ] Записан вывод «включать ли в сервисе X» с чек-листом инструментов (APM, профайлер, weaver'ы) — с пометкой preview.
