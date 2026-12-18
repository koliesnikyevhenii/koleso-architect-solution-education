[[03 — Zero-allocation parsing|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Reflection — устройство и цена]]

# Урок 4 — BenchmarkDotNet как инженерный инструмент

> [!summary] Коротко
> **BenchmarkDotNet (BDN)** решает то, что `Stopwatch` не умеет: прогрев и tiered JIT, многократные итерации, статистику (mean, error, stddev), отдельный процесс на каждый job, аллокации (`[MemoryDiagnoser]`), ассемблер (`[DisassemblyDiagnoser]`), сравнение рантаймов. Но BDN тоже можно обмануть: dead code elimination, константы, неправильный baseline, слишком маленькие данные. Бенчмарк — это **эксперимент с гипотезой**, а не «запустил и посмотрел».

## Цель

Уметь писать корректные микробенчмарки, читать результаты, сравнивать версии .NET и реализации, и встроить BDN в процесс команды (PR с оптимизацией = PR с бенчмарком).

## Термины

- **Job** — конфигурация запуска (runtime, JIT, GC, platform). Каждый job — отдельный процесс.
- **Pilot / Warmup / Actual** — стадии: подбор числа вызовов на итерацию, прогрев, измерение.
- **Baseline** — эталон, относительно которого считается `Ratio`.
- **`[Params]` / `[Arguments]` / `[ArgumentsSource]`** — параметризация (размер данных, вариант входа).
- **`[GlobalSetup]` / `[IterationSetup]`** — подготовка один раз / перед каждой итерацией.
- **`[MemoryDiagnoser]`** — колонки `Allocated`, `Gen0/1/2` ([[memory-diagnoser]]).
- **`[DisassemblyDiagnoser]`** — ассемблер, который сгенерировал JIT ([[disassembly-diagnoser]]).
- **Dead code elimination (DCE)** — JIT выкидывает вычисление, результат которого не используется.
- **Error / StdDev / Median** — погрешность (99.9 % CI), разброс, медиана.

## Теория

### Как BDN проводит измерение

```mermaid
flowchart LR
    B[Сборка в Release<br/>отдельный проект] --> P[Отдельный процесс<br/>на каждый Job]
    P --> PI[Pilot:<br/>сколько вызовов в итерации]
    PI --> W[Warmup:<br/>tiered JIT → Tier1, PGO]
    W --> A[Actual iterations]
    A --> S[Статистика<br/>outliers, CI]
    S --> R[Отчёт: md, csv, html]
```

### Как читать результат

| Колонка | Что значит | На что смотреть |
|---|---|---|
| `Mean` | Среднее время операции | Главная метрика |
| `Error` | Половина 99.9 % доверительного интервала | Если `Error` ~ разница между методами — разницы нет |
| `StdDev` | Разброс | Большой → шумная машина или нестабильный код |
| `Ratio` | Относительно baseline | Удобно для отчётов |
| `Allocated` | Байт на операцию | Для zero-alloc кода — `-` или `0 B` |
| `Gen0` | Сборок на 1000 операций | > 0 → есть аллокации |

### Типичные ошибки бенчмарков

| Ошибка | Последствие | Как правильно |
|---|---|---|
| Результат не возвращается | DCE — меряем пустоту | `return` результата из метода (BDN «потребит» его) |
| Константные входы | JIT свернёт константы | Данные в поля, `[GlobalSetup]` |
| Слишком маленькие данные | Всё в L1-кэше, нереалистично | `[Params(100, 10_000, 1_000_000)]` |
| Данные одинаковые/идеальные | Branch predictor «угадывает» всё | Реалистичные, случайные с фиксированным seed |
| Debug-сборка, запущен под отладчиком | Неверные цифры | BDN сам откажется; запускать `dotnet run -c Release` |
| `[IterationSetup]` для наносекундных методов | Накладные расходы больше метода | Только `[GlobalSetup]` для микрооперации |
| Ноутбук на батарее, открыт браузер | Шум | Питание от сети, режим «производительность», закрыть лишнее |

## Практика (C#)

Проект бенчмарков:

```bash
dotnet new console -n Mapper.Bench
cd Mapper.Bench
dotnet add package BenchmarkDotNet
```

```csharp
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

BenchmarkSwitcher.FromAssembly(typeof(Program).Assembly).Run(args);   // выбор бенчмарков фильтром

[MemoryDiagnoser]
[RankColumn]
[HideColumns("Error", "StdDev", "Median", "RatioSD")]
public class ParseBench
{
    private byte[][] _lines = null!;

    [Params(1_000, 100_000)]
    public int Rows;

    [GlobalSetup]
    public void Setup()
    {
        var rnd = new Random(42);
        _lines = Enumerable.Range(0, Rows)
            .Select(i => Encoding.UTF8.GetBytes($"{i},{rnd.Next(1, 1_000_000) / 100m},USD"))
            .ToArray();
    }

    [Benchmark(Baseline = true)]
    public decimal StringSplit()
    {
        decimal sum = 0;
        foreach (var line in _lines)
            sum += decimal.Parse(Encoding.UTF8.GetString(line).Split(',')[1], CultureInfo.InvariantCulture);
        return sum;                               // возвращаем → нет DCE
    }

    [Benchmark]
    public decimal Utf8Span()
    {
        decimal sum = 0;
        foreach (var line in _lines)
            if (TryParseOrder(line, out _, out var amount, out _)) sum += amount;
        return sum;
    }
}
```

Запуск и полезные ключи CLI:

```bash
dotnet run -c Release -- --filter "*ParseBench*"
dotnet run -c Release -- --filter "*ParseBench*" --runtimes net8.0 net10.0   # сравнить рантаймы
dotnet run -c Release -- --filter "*" --job short                            # быстрый прогон для проверки
dotnet run -c Release -- --list flat                                         # список бенчмарков
dotnet run -c Release -- --filter "*Utf8Span*" --disasm                      # ассемблер
dotnet run -c Release -- --filter "*" --exporters json markdown              # отчёты для PR/CI
```

Пример вывода (форма; цифры у тебя будут свои):

```
| Method      | Rows   | Mean        | Ratio | Rank | Gen0     | Allocated   |
|------------ |------- |------------:|------:|-----:|---------:|------------:|
| StringSplit | 100000 | 12,345.6 us |  1.00 |    2 | 3000.000 | 18750.05 KB |
| Utf8Span    | 100000 |  2,100.3 us |  0.17 |    1 |        - |           - |
```

Свой конфиг — например, Server GC и сравнение с выключенным Dynamic PGO:

```csharp
public class Config : ManualConfig
{
    public Config()
    {
        AddJob(Job.Default.WithGcServer(true).WithId("ServerGC"));
        AddJob(Job.Default.WithEnvironmentVariable("DOTNET_TieredPGO", "0").WithId("NoPGO"));
        AddDiagnoser(MemoryDiagnoser.Default);
    }
}

[Config(typeof(Config))]
public class MapperBench { /* ... */ }
```

## Как встроить в процесс команды

- Отдельный проект `*.Bench` в решении; бенчмарки — рядом с hot path.
- **Правило ревью**: PR «оптимизация» содержит таблицу «до/после» BDN, иначе не принимается. PR «рефакторинг hot path» — тоже.
- Бенчмарки в CI — только как smoke (`--job short`, проверка, что запускаются); стабильные цифры — на выделенной машине, не на shared runners.
- Для регрессий на уровне системы — нагрузочные тесты и метрики в проде, BDN их не заменяет ([[microbenchmarking]]).

## Грабли

> [!warning] «Быстрее на 5 %» при Error 4 %
> Это шум. Смотри на доверительные интервалы и повторяй на другой машине.

> [!warning] Микробенчмарк ≠ система
> Метод стал в 3 раза быстрее, а API — на 0.5 %, потому что метод занимал 1 % времени запроса. Сначала профилировщик ([[cpu-profiling]]), потом BDN для найденного hot path.

> [!warning] Бенчмарк меряет первый вызов (холодный старт)
> BDN по умолчанию меряет **прогретый** код (Tier1 + PGO). Для стартапа/serverless нужен `[SimpleJob(RunStrategy.ColdStart)]` — это другая задача.

> [!warning] Общее состояние между вызовами
> Кэш внутри тестируемого объекта (например, словарь маппера) заполняется на первом вызове — дальше меряется только попадание в кэш. Это может быть именно то, что нужно (steady state), а может скрыть стоимость построения — меряй оба сценария отдельно.

## Самопроверка

> [!question]- Почему метод бенчмарка должен возвращать результат?
> Иначе JIT может удалить вычисление как неиспользуемое (dead code elimination) — и бенчмарк покажет почти ноль.

> [!question]- Что значит `Gen0 = 3000` в строке результата?
> 3000 сборок поколения 0 на 1000 вызовов метода — т.е. в среднем 3 Gen0 GC на вызов: метод активно аллоцирует.

> [!question]- Чем `[GlobalSetup]` отличается от `[IterationSetup]` и почему второй опасен для микрометодов?
> `GlobalSetup` — один раз на бенчмарк; `IterationSetup` — перед каждой итерацией, при этом BDN вынужден вызывать метод один раз на итерацию, и накладные расходы искажают наносекундные измерения.

> [!question]- Как сравнить один и тот же код на .NET 8 и .NET 10?
> `--runtimes net8.0 net10.0` (проект должен таргетить оба TFM) или несколько `Job` с разными runtime в конфиге.

## Задание

- [ ] Создать `*.Bench` проект и перенести туда все бенчмарки из уроков 1–3.
- [ ] Специально написать бенчмарк с DCE (без `return`) и увидеть «нереальный» результат.
- [ ] Сравнить `Utf8Span` на `net8.0` и `net10.0`.
- [ ] Предложить команде правило «оптимизация = таблица BDN в PR» (текст для CONTRIBUTING/CLAUDE.md проекта).
