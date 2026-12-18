---
title: "13 — Task vs ValueTask Benchmark"
status: not-started
difficulty: hands-on
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 13: Task vs ValueTask Benchmark

> [!summary] Цель
> Честно сравнить `Task<int>` и `ValueTask<int>` на типичном сценарии «async-кэш»: **hit** (синхронное завершение) и **miss** (реальная suspension). Увидеть три вещи: (1) `ValueTask` убирает аллокацию только на синхронном пути, (2) у `Task<int>` есть свои бесплатные пути — кэш маленьких значений runtime и кэширование готовых `Task`, (3) `ValueTask` — single-consumption контракт, и его нарушение ловится analyzer'ом CA2012 и `InvalidOperationException`.

## Условия

- .NET 11 SDK, Release. Код скомпилирован и запущен 2026-12-18 (SDK 11.0.101, win-x64).
- BenchmarkDotNet **0.16.0-preview.2** — стабильная 0.15.8 падает на `net11.0` при out-of-process запуске (альтернатива: 0.15.x + `--inProcess`).
- `<AnalysisModeReliability>Recommended</AnalysisModeReliability>` включает CA2012 как warning (по умолчанию правило не срабатывает как warning).
- Сравниваем **одинаковую семантику**: все варианты возвращают одно и то же значение по одному и тому же ключу.

## Код

`VtLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <!-- включает CA2012 «Use ValueTasks correctly» как warning -->
    <AnalysisModeReliability>Recommended</AnalysisModeReliability>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />
  </ItemGroup>
</Project>
```

`Program.cs`:

```csharp
using System.Runtime.CompilerServices;
using System.Threading.Channels;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

if (args.Length > 0 && args[0] == "misuse") { await Misuse.RunAsync(); return; }
BenchmarkRunner.Run<CacheBench>(args: args);

public sealed class Repo
{
    private readonly Dictionary<int, int> _cache = new() { [1] = 1, [42] = 4200 };
    private readonly Dictionary<int, Task<int>> _taskCache = new() { [42] = Task.FromResult(4200) };

    // Вариант 1: обычный async Task<int>
    public async Task<int> GetTaskAsync(int key)
    {
        if (_cache.TryGetValue(key, out var v)) return v;      // hit: синхронное завершение
        return await LoadAsync(key);                           // miss: реальная suspension
    }

    // Вариант 2: кэшируем сами Task<int> (работает, когда множество ключей конечно)
    public Task<int> GetCachedTaskAsync(int key) =>
        _taskCache.TryGetValue(key, out var t) ? t : LoadAsync(key);

    // Вариант 3: async ValueTask<int>
    public async ValueTask<int> GetValueTaskAsync(int key)
    {
        if (_cache.TryGetValue(key, out var v)) return v;
        return await LoadAsync(key);
    }

    // Вариант 4: не-async ValueTask: hit без state machine вовсе
    public ValueTask<int> GetValueTaskNoAsync(int key) =>
        _cache.TryGetValue(key, out var v) ? new ValueTask<int>(v) : new ValueTask<int>(LoadAsync(key));

    // Вариант 5: pooling builder (.NET 6+): переиспользует box на miss
    [AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder<>))]
    public async ValueTask<int> GetPooledValueTaskAsync(int key)
    {
        if (_cache.TryGetValue(key, out var v)) return v;
        return await LoadAsync(key);
    }

    private static async Task<int> LoadAsync(int key)
    {
        await Task.Yield();                                    // имитация I/O: продолжение на ThreadPool
        return key * 100;
    }
}

[MemoryDiagnoser]
public class CacheBench
{
    private readonly Repo _repo = new();
    private const int Hit = 42, SmallHit = 1, Miss = 7;

    [Benchmark(Baseline = true)] public Task<int> Task_Hit() => _repo.GetTaskAsync(Hit);
    [Benchmark] public Task<int> Task_Hit_SmallValue() => _repo.GetTaskAsync(SmallHit);
    [Benchmark] public Task<int> CachedTask_Hit() => _repo.GetCachedTaskAsync(Hit);
    [Benchmark] public ValueTask<int> ValueTask_Hit() => _repo.GetValueTaskAsync(Hit);
    [Benchmark] public ValueTask<int> ValueTaskNoAsync_Hit() => _repo.GetValueTaskNoAsync(Hit);

    [Benchmark] public Task<int> Task_Miss() => _repo.GetTaskAsync(Miss);
    [Benchmark] public ValueTask<int> ValueTask_Miss() => _repo.GetValueTaskAsync(Miss);
    [Benchmark] public ValueTask<int> PooledValueTask_Miss() => _repo.GetPooledValueTaskAsync(Miss);
}

public static class Misuse
{
    public static async Task RunAsync()
    {
        // ValueTask, обёрнутый вокруг результата: повторный await «работает» — и этим опасен.
        ValueTask<int> fromResult = new(5);
        Console.WriteLine($"result-backed: {await fromResult} / again {await fromResult}");

        // ValueTask поверх pooled IValueTaskSource (Channel reader): второй await нарушает контракт.
        var channel = Channel.CreateUnbounded<int>();
        ValueTask<int> pending = channel.Reader.ReadAsync();
        channel.Writer.TryWrite(1);
        Console.WriteLine($"first await: {await pending}");
        _ = channel.Reader.ReadAsync();     // reader переиспользует тот же source для следующей операции
        try
        {
            Console.WriteLine($"second await: {await pending}");
        }
        catch (Exception ex)
        {
            Console.WriteLine($"second await threw {ex.GetType().Name}: {ex.Message}");
        }

        // Правильно: если нужно больше одного потребителя — один раз .AsTask()
        Task<int> safe = new ValueTask<int>(7).AsTask();
        Console.WriteLine($"AsTask: {await safe} / {await safe}");
    }
}
```

## Команды

**Windows PowerShell** (Linux — те же команды; фильтры в одинарных кавычках):

```powershell
mkdir VtLab; cd VtLab
dotnet new console -f net11.0
dotnet add package BenchmarkDotNet --version 0.16.0-preview.2
# вставить файлы
dotnet build -c Release                         # смотри предупреждения CA2012
dotnet run -c Release -- misuse                 # нарушение контракта ValueTask
dotnet run -c Release -- --filter "*Hit*"       # синхронные пути
dotnet run -c Release -- --filter "*Miss*"      # suspension-пути
# быстрый, но грубый прогон: добавь --job short
```

## Ход эксперимента

1. **Сборка.** Ожидаются 4 предупреждения `CA2012` в `Misuse`: «ValueTask instances should only be consumed once…» (повторный `await`) и «ValueTask instances returned from method calls should always be used…» (`_ = channel.Reader.ReadAsync()`). Это и есть статическая защита — в реальном проекте сделай её error'ом (`<WarningsAsErrors>CA2012</WarningsAsErrors>`).
2. **`misuse`.** Вывод (проверено):
   ```text
   result-backed: 5 / again 5
   first await: 1
   second await threw InvalidOperationException: The result of the operation was already consumed and may not be used again.
   AsTask: 7 / 7
   ```
   Главная строка — третья: `ValueTask` поверх pooled `IValueTaskSource` (Channel reader переиспользует объект между операциями) после первого `GetResult` принадлежит уже следующей операции. Первая строка показывает, почему баг коварен: result-backed `ValueTask` «прощает» повторный await, и тесты проходят.
3. **Hit-бенчмарки.** Колонки `Mean`, `Allocated`, `Alloc Ratio`. Что ожидать (качественно):
   - `Task_Hit` (`async Task<int>`, значение 4200) — аллоцирует один `Task<int>` (72 B на x64 в пробном прогоне).
   - `Task_Hit_SmallValue` — **0 B**: результат 1 попадает в кэш готовых `Task<int>` runtime (⚠️ диапазон кэша — небольшие int порядка -1..8, деталь реализации). Классическая ловушка: бенчмарк на `return 1` «доказывает», что Task не аллоцирует.
   - `CachedTask_Hit` — 0 B и самый быстрый: не-async метод возвращает уже существующий `Task<int>`. Когда множество значений конечно (конфиг, feature flags), это лучше `ValueTask`.
   - `ValueTask_Hit` (`async ValueTask<int>`) — 0 B, но по времени близко к `Task_Hit`: state machine и builder всё равно отработали.
   - `ValueTaskNoAsync_Hit` — 0 B и быстрее: на hit нет ни state machine, ни builder.
4. **Miss-бенчмарки.** На реальной suspension `Task_Miss` и `ValueTask_Miss` аллоцируют примерно одинаково (box state machine + внутренний `Task` из `LoadAsync`); `ValueTask` здесь ничего не экономит. `PooledValueTask_Miss` (`PoolingAsyncValueTaskMethodBuilder`, .NET 6+) аллоцирует заметно меньше — box берётся из пула. Цена: пул на поток/ядро, сложнее рассуждать о памяти, и только для `ValueTask`-методов.
5. **Сформулируй правило** по своим цифрам (см. «Ожидаемый разбор»).

### Подробное задание (вариации)

- **Hit ratio:** добавь `[Params(0.0, 0.9, 0.99)]` HitRatio и случайный выбор ключа — найди точку, где `ValueTask` перестаёт давать заметный выигрыш.
- **Потребитель:** оберни вызов в `async Task<int> Caller() => await _repo.GetValueTaskAsync(...)` — аллокация «переедет» к вызывающему, если он сам `async Task<T>` и завершится синхронно с большим значением.
- **Runtime Async:** добавь `<Features>runtime-async=on</Features>` (лаба 12) и повтори hit-бенчмарки: по Learn JIT распознаёт `Task.FromResult` как intrinsic; проверь, меняется ли картина для `Task_Hit`.
- **`IValueTaskSource` своими руками:** реализуй reusable source на `ManualResetValueTaskSourceCore<T>` (как в `Socket`/`Channel`) — и воспроизведи шаг 2 на своём типе.

## Ожидаемый разбор

*Пример заполнения — пробный прогон SDK 11.0.101, x64, BDN `--job short` (Allocated детерминирован, Mean — шумный и CPU-зависимый):*

> | Benchmark | Allocated |
> |---|---|
> | Task_Hit (4200) | 72 B |
> | Task_Hit_SmallValue (1) | 0 |
> | CachedTask_Hit | 0 |
> | ValueTask_Hit | 0 |
> | ValueTaskNoAsync_Hit | 0 |
> | Task_Miss | ~200 B |
> | ValueTask_Miss | ~200 B |
> | PooledValueTask_Miss | ~100 B |
>
> **Наблюдение.** ValueTask экономит ровно одну аллокацию `Task<T>` на синхронном пути и ничего — на асинхронном; по времени выигрыш async-ValueTask на hit невелик, не-async «fast path» — существеннее. Кэш готовых Task даёт тот же 0 B без нового контракта.
> **Механизм.** `AsyncTaskMethodBuilder<T>.SetResult` на синхронном пути должен вернуть `Task<T>` → `new Task<T>(result)` (кроме кэшированных значений). `AsyncValueTaskMethodBuilder<T>` на синхронном пути кладёт результат прямо в struct `ValueTask<T>`. При suspension оба builder'а создают `AsyncStateMachineBox` — ValueTask оборачивает его (`ValueTask` поверх `Task`/`IValueTaskSource`), отсюда равенство на miss; pooling builder переиспользует box'ы.
> **Правило.** `ValueTask<T>` — для горячих API с высокой долей синхронного завершения (кэш, буферизованный I/O, `Channel`) и единственного потребителя. Публичные API, которые будут хранить/комбинировать задачи (`WhenAll`, повторный await) — `Task<T>`. Перед выбором — профиль аллокаций, а не догма.

## Troubleshooting

- **Все варианты показывают 0 B** — проверь ключи: результат попал в кэш маленьких `Task<int>`, либо JIT выбросил вызов (возвращай значение из бенчмарка, как в коде).
- **`Task_Miss` нестабилен по времени** — это ThreadPool hop из `Task.Yield`; смотри в первую очередь на `Allocated`.
- **CA2012 не появляется** — нет `<AnalysisModeReliability>`/`<AnalysisMode>`, или analyzers отключены (`<EnableNETAnalyzers>false`).
- **BDN: `GetRuntimeVersion not implemented for NotRecognized`** — версия BDN без поддержки `net11.0`, см. «Условия».

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]] · [[06 — Async Internals/Topics/task-internals|Task Internals]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/async-performance|Async Performance]] · [[05 — Threading and Concurrency/Topics/system-threading-channels|System.Threading.Channels]] · [[08 — Performance Engineering/Topics/memory-diagnoser|MemoryDiagnoser]] · [[08 — Performance Engineering/Topics/microbenchmarking|Microbenchmarking]]
- Лабы: [[11 — Practical Labs/11--manual-async-state-machine|11 — Manual Async State Machine]] · [[11 — Practical Labs/12--traditional-async-vs-runtime-async|12 — Runtime Async]] · [[11 — Practical Labs/03--boxing-cost|03 — Boxing Cost]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]] · [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP 03 — Потоковый I/O]] (где `ValueTask` реально живёт: `Stream.ReadAsync(Memory<byte>)`, `PipeReader`)

## Критерии завершения

- [ ] Hit- и Miss-таблицы BDN сохранены с `dotnet --info`.
- [ ] Объяснено, почему `Task_Hit_SmallValue` = 0 B и почему `ValueTask_Miss` ≈ `Task_Miss`.
- [ ] Воспроизведено `InvalidOperationException` при повторном await и показан CA2012.
- [ ] Записано правило выбора Task/ValueTask/кэша Task для своего проекта.
