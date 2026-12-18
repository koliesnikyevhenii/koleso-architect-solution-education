---
title: "11 — Manual Async State Machine"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 11: Manual Async State Machine

> [!summary] Цель
> Написать **руками** то, что Roslyn генерирует для `async Task<int>`: struct, реализующий `IAsyncStateMachine`, поле `_state`, `AsyncTaskMethodBuilder<int>`, `AwaitUnsafeOnCompleted`, `SetResult`/`SetException` — с двумя await'ами, исключением и отменой. Затем сравнить со сгенерированным кодом (ILSpy/SharpLab), измерить аллокации и понять, где именно struct «боксится» в heap. Это compiler-generated модель; в .NET 11 есть ещё Runtime Async (лаба 12) — здесь он **выключен** (default).

## Условия

- .NET 11 SDK, Release (в Debug Roslyn генерирует **class**, а не struct — сравнение исказится).
- Инструмент декомпиляции: `dotnet tool install -g ilspycmd` или GUI ILSpy / SharpLab.io (режим «C#» с выключенным decompile async, либо «IL»).
- BenchmarkDotNet для шага с аллокациями: `0.16.0-preview.2` — стабильная 0.15.8 падает на `net11.0` при out-of-process запуске (проверено 2026-12-18; см. лабу 12).
- В проекте **не** включать `<Features>runtime-async=on</Features>`.

## Код

`AsmLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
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
using BenchmarkDotNet.Running;

if (args.Length > 0 && args[0] == "bench") { BenchmarkRunner.Run<SmBench>(); return; }

Console.WriteLine($"manual  : {await Manual.SumAsync(10, delayMs: 50, CancellationToken.None)}");
Console.WriteLine($"compiler: {await Compiler.SumAsync(10, delayMs: 50, CancellationToken.None)}");

try { await Manual.SumAsync(-1, 50, CancellationToken.None); }
catch (InvalidOperationException ex) { Console.WriteLine($"manual threw: {ex.Message}\n{ex.StackTrace}"); }

using var cts = new CancellationTokenSource(10);
try { await Manual.SumAsync(10, 1000, cts.Token); }
catch (OperationCanceledException) { Console.WriteLine("manual canceled"); }

var t = Manual.SumAsync(10, 0, CancellationToken.None);   // синхронный путь: оба awaiter'а уже завершены
Console.WriteLine($"sync path completed before await: {t.IsCompleted}");

// ---------- эталон: то, что пишет человек ----------
public static class Compiler
{
    public static async Task<int> SumAsync(int a, int delayMs, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        int first = await GetValueAsync(a);
        await Task.Delay(delayMs, ct);
        if (first < 0) throw new InvalidOperationException("negative input");
        return first * 2;
    }

    internal static Task<int> GetValueAsync(int a) => Task.FromResult(a * 1000);
}

// ---------- ручной lowering ----------
public static class Manual
{
    public static Task<int> SumAsync(int a, int delayMs, CancellationToken ct)
    {
        var sm = new SumStateMachine
        {
            _builder = AsyncTaskMethodBuilder<int>.Create(),
            _state = -1,
            _a = a, _delayMs = delayMs, _ct = ct
        };
        sm._builder.Start(ref sm);          // синхронно вызывает MoveNext() на этом struct'е
        return sm._builder.Task;
    }

    private struct SumStateMachine : IAsyncStateMachine
    {
        public int _state;                      // -1 = running, 0/1 = ждём await N, -2 = done
        public AsyncTaskMethodBuilder<int> _builder;
        public int _a, _delayMs;                // параметры → поля
        public CancellationToken _ct;
        private int _first;                     // local, живущий через await → hoisted в поле
        private TaskAwaiter<int> _awaiter0;
        private TaskAwaiter _awaiter1;

        public void MoveNext()
        {
            int result;
            try
            {
                if (_state == 0) goto Resume0;
                if (_state == 1) goto Resume1;

                _ct.ThrowIfCancellationRequested();
                _awaiter0 = Compiler.GetValueAsync(_a).GetAwaiter();
                if (!_awaiter0.IsCompleted)
                {
                    _state = 0;
                    _builder.AwaitUnsafeOnCompleted(ref _awaiter0, ref this);  // здесь struct копируется в heap-box
                    return;
                }
            Resume0:
                _state = -1;
                _first = _awaiter0.GetResult();
                _awaiter0 = default;

                _awaiter1 = Task.Delay(_delayMs, _ct).GetAwaiter();
                if (!_awaiter1.IsCompleted)
                {
                    _state = 1;
                    _builder.AwaitUnsafeOnCompleted(ref _awaiter1, ref this);
                    return;
                }
            Resume1:
                _state = -1;
                _awaiter1.GetResult();                // пробросит OperationCanceledException
                _awaiter1 = default;

                if (_first < 0) throw new InvalidOperationException("negative input");
                result = _first * 2;
            }
            catch (Exception ex)
            {
                _state = -2;
                _builder.SetException(ex);            // OCE → Task в состоянии Canceled
                return;
            }
            _state = -2;
            _builder.SetResult(result);
        }

        public void SetStateMachine(IAsyncStateMachine stateMachine) => _builder.SetStateMachine(stateMachine);
    }
}

[MemoryDiagnoser]
public class SmBench
{
    [Benchmark(Baseline = true)] public Task<int> CompilerSync() => Compiler.SumAsync(10, 0, default);
    [Benchmark] public Task<int> ManualSync() => Manual.SumAsync(10, 0, default);
    [Benchmark] public async Task<int> CompilerYield() { await Task.Yield(); return await Compiler.SumAsync(10, 0, default); }
}
```

## Команды

**Windows PowerShell** (Linux — те же команды в bash):

```powershell
mkdir AsmLab; cd AsmLab
dotnet new console -f net11.0
dotnet add package BenchmarkDotNet --version 0.16.0-preview.2
# вставить код
dotnet run -c Release                     # функциональная проверка
dotnet run -c Release -- bench            # аллокации

# сгенерированный Roslyn'ом код
dotnet build -c Release
ilspycmd -il bin/Release/net11.0/AsmLab.dll -o il-out
Select-String -Path il-out/*.il -Pattern "d__|IAsyncStateMachine|AsyncStateMachineAttribute"
# Linux: grep -E "d__|IAsyncStateMachine|AsyncStateMachineAttribute" il-out/*.il

# Debug-вариант для сравнения формы (class vs struct)
dotnet build -c Debug
ilspycmd -il bin/Debug/net11.0/AsmLab.dll -o il-debug
```

SharpLab: вставь класс `Compiler`, выбери Release и вывод «C#» — увидишь `<SumAsync>d__0` с полями `<>1__state`, `<>t__builder`, `<first>5__2`, `<>u__1`.

## Ход эксперимента

1. **Запуск.** Ожидаемый вывод: `manual : 20000`, `compiler: 20000`, затем `manual threw: negative input` со стеком, `manual canceled`, `sync path completed before await: True`.
2. **Стек исключения.** В stack trace ручной версии будет frame `at Manual.SumStateMachine.MoveNext() in Program.cs:line N` (проверено); у compiler-версии — `Compiler.SumAsync(...)`: runtime при форматировании переименовывает `<SumAsync>d__0.MoveNext` по атрибуту `[AsyncStateMachine]` и скрывает builder-frames. Твой struct этого атрибута не имеет — отсюда «некрасивый» стек. Это одна из «бесплатных» вещей компилятора.
3. **Сопоставление с IL.** В `il-out` найди nested type `<SumAsync>d__0`. На SDK 11.0.101 (Release) он выглядит так — сравни со своим struct'ом:
   ```text
   .class nested private auto ansi sealed beforefieldinit '<SumAsync>d__0'
       extends [System.Runtime]System.ValueType
       .field public int32 '<>1__state'
       .field public valuetype ...AsyncTaskMethodBuilder`1<int32> '<>t__builder'
       .field public valuetype ...CancellationToken ct
       .field public int32 a
       .field public int32 delayMs
       .field private int32 '<first>5__2'
       .field private valuetype ...TaskAwaiter`1<int32> '<>u__1'
       .field private valuetype ...TaskAwaiter '<>u__2'
   ```
   Заметь: top-level `Main` тоже стал state machine (`<<Main>$>d__0`), а `cts` хранится как hoisted `<cts>5__2`. Сверь поштучно: поля (`<>1__state`, `<>t__builder`, `<first>5__2`, `<>u__1`/`<>u__2` — awaiter'ы), `switch` по состоянию в начале `MoveNext`, `AwaitUnsafeOnCompleted`, `SetException`/`SetResult`. Отметь отличия: Roslyn **переиспользует** awaiter-поля одного типа, ставит `[AsyncStateMachine(typeof(...))]` и `[DebuggerStepThrough]` на метод-stub, а в Debug делает class (для Edit-and-Continue).
4. **Аллокации.** В BDN: `CompilerSync` и `ManualSync` — синхронное завершение, struct **не** уходит в heap; аллоцируются только два `Task<int>`: от `Task.FromResult(10000)` внутри `GetValueAsync` и результирующий (20000) — оба вне кэша маленьких `Task<int>` (⚠️ runtime кэширует лишь небольшой диапазон, порядка -1..8). Пробный прогон (SDK 11.0.101, x64): `CompilerSync` и `ManualSync` — по 144 B (= 2 × 72 B), `CompilerYield` — 248 B. `CompilerYield` — реальная suspension: + `AsyncStateMachineBox<T>` (содержит копию struct'а, он же и есть Task). Сравни колонку `Allocated`; точные байты зависят от разрядности и версии.
5. **Где происходит boxing.** Поставь breakpoint в `MoveNext` на `Resume1` и запусти с `delayMs: 50`. При первой suspension builder вызывает `GetStateMachineBox`: создаёт box, **сначала** записывает его в `m_task` builder'а, **потом** копирует struct (уже с `_state = 1` и awaiter'ом) внутрь box. Продолжение вызывает `MoveNext` на копии в box. Отсюда правило: всё, что нужно после await, должно быть записано в поля **до** `AwaitUnsafeOnCompleted`.
6. **ExecutionContext.** `AwaitUnsafeOnCompleted` — «unsafe» только для awaiter'а: EC захватывает сам box builder'а. Проверь: `AsyncLocal<int>` выставленный до вызова, виден в коде после `Resume1`.

### Подробное задание (вариации)

- **class вместо struct:** сделай `SumStateMachine` классом — аллокация появится даже на синхронном пути (как в Debug-сборке).
- **Забудь `_state = -1` после Resume:** при следующем исключении поведение `MoveNext` станет неверным — объясни.
- **Свой awaitable:** напиши `YieldAwaitable`-подобный тип с `IsCompleted = false` и `UnsafeOnCompleted(Action)` через `ThreadPool.UnsafeQueueUserWorkItem` — проверь, что pattern-based await работает без `Task`.
- **ValueTask-версия:** замени builder на `AsyncValueTaskMethodBuilder<int>` и сигнатуру на `ValueTask<int>` — синхронный путь перестанет аллоцировать вовсе (мостик к лабе 13).

## Ожидаемый разбор

*Пример заполнения:*

> **Наблюдение.** Ручная и compiler-версии дают одинаковые результаты, отмену и исключения (Task → Faulted/Canceled). На синхронном пути у обеих одинаковые 144 B — только два `Task<int>`, сам struct в heap не попал; при реальной suspension добавляется один box. Стек ручной версии показывает `SumStateMachine.MoveNext`.
> **Механизм.** Метод-stub создаёт struct, `Start` вызывает `MoveNext` синхронно (с сохранением/восстановлением EC и SynchronizationContext потока). Если awaiter не завершён — `AwaitUnsafeOnCompleted` превращает struct в `AsyncStateMachineBox<TStateMachine>` (это и Task, и `IAsyncStateMachineBox` с `MoveNextAction`), регистрирует continuation у awaiter'а и возвращает управление. По завершении `Task.Delay` continuation вызывает `MoveNext` на box'е, `switch` по `_state` прыгает к `Resume1`.
> **Что компилятор даёт бесплатно, а ты нет.** `[AsyncStateMachine]` для стеков и отладчика, корректный lowering `await` внутри `try/finally`/`catch`, `using`/`await using`, hoisting только живых переменных, переиспользование awaiter-полей, `[DebuggerStepThrough]`, Edit-and-Continue-совместимость в Debug.
> **Альтернатива.** Runtime Async (.NET 11, preview) убирает всю эту конструкцию из IL — см. лабу 12.

## Troubleshooting

- **CS8156/CS1605 про `ref this`:** struct не должен быть `readonly`; `ref this` в методе обычного struct разрешён.
- **Метод «висит»:** забыл `return` после `AwaitUnsafeOnCompleted` — выполнение продолжилось и вызвало `GetResult` на незавершённом awaiter'е (у `TaskAwaiter` это блокирующее ожидание).
- **`ilspycmd` выводит декомпилированный async вместо state machine:** используй `-il` или в GUI ILSpy сними галочку *Decompile async methods* (View → Options → Decompiler).
- **BDN показывает Allocated = 0 для `CompilerSync`:** значит результат попал в кэш `Task<int>` — проверь, что результат не маленькое число.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/movenext|MoveNext]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/awaiter-pattern|Awaiter Pattern]] · [[06 — Async Internals/Topics/continuations|Continuations]] · [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[06 — Async Internals/Topics/task-internals|Task Internals]] · [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]] · [[06 — Async Internals/Topics/cancellationtoken|CancellationToken]]
- Лабы: [[11 — Practical Labs/01--decompile-c-to-il|01 — Decompile C# to IL]] (инструменты) → эта → [[11 — Practical Labs/12--traditional-async-vs-runtime-async|12 — Runtime Async]] → [[11 — Practical Labs/13--task-vs-valuetask-benchmark|13 — Task vs ValueTask]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]] (MemoryDiagnoser)

## Критерии завершения

- [ ] Ручная state machine собирается и проходит 4 сценария (result, exception, cancel, sync path).
- [ ] Таблица соответствия «моё поле/ветка ↔ поле/ветка Roslyn» по IL заполнена.
- [ ] BDN-таблица с `Allocated` для sync и suspension путей; объяснено, откуда каждая аллокация.
- [ ] Перечислено ≥ 4 вещей, которые компилятор делает, а ручная версия — нет.
