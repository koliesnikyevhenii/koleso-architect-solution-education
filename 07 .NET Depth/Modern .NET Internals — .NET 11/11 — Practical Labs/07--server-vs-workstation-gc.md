---
title: "07 — Server vs Workstation GC"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 7
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 07: Server vs Workstation GC

> [!summary] Цель
> Запустить одну и ту же многопоточную allocation-нагрузку («мини веб-сервис»: временные объекты запроса + разделяемый кэш) в четырёх конфигурациях — **Workstation**, **Server + DATAS** (по умолчанию для Server GC с .NET 9), **Server без DATAS**, **Server на ограниченном числе CPU** — и сравнить throughput, хвостовую латентность, число сборок, паузы и память. Цель — понять компромисс «throughput ↔ память ↔ паузы» и почему в .NET 9+ Server GC перестал быть «прожорливым по умолчанию».

## Условия

- .NET 11 SDK, Release, машина с ≥ 4 логическими CPU (проверено на 22 CPU, Windows x64, runtime 11.0.1).
- Все прогоны — **одинаковой длительности, одинаковое число workers, одинаковые CPU-лимиты**, остальная нагрузка на машине минимальна. Повтори каждый прогон 2–3 раза: разброс между запусками заметный.
- Нагрузка синтетическая и экстремально allocation-bound (все потоки аллоцируют без пауз): доля времени в GC здесь в разы выше, чем в реальном сервисе. Переносить на прод можно **направление** эффекта, не числа.
- Опционально: `dotnet-counters`, `dotnet-trace` + PerfView (GCStats), Docker для варианта с `--cpus`.

## Код

`GcModeLab.csproj` — стандартный console `net11.0`. GC-режим **не** задаём в csproj, а переключаем переменными окружения, чтобы не пересобирать (эквивалент в csproj — вариация A).

`Program.cs`:

```csharp
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Runtime;

// Параметры: [seconds] [workers]
var seconds = args.Length > 0 ? int.Parse(args[0]) : 20;
var workers = args.Length > 1 ? int.Parse(args[1]) : Environment.ProcessorCount;

Console.WriteLine($"PID={Environment.ProcessId}  CPUs={Environment.ProcessorCount}  workers={workers}  duration={seconds}s");
Console.WriteLine($"IsServerGC={GCSettings.IsServerGC}  LatencyMode={GCSettings.LatencyMode}");
foreach (var (k, v) in GC.GetConfigurationVariables().OrderBy(kv => kv.Key))
    if (k is "ServerGC" or "ConcurrentGC" or "HeapCount" or "GCDynamicAdaptationMode" or "GCHeapHardLimit" or "GCHeapAffinitizeMask")
        Console.WriteLine($"  GC config {k} = {v}");

// Разделяемый "кэш сессий": средне-живущие объекты, как в веб-сервисе
var cache = new ConcurrentDictionary<int, byte[]>();
long totalOps = 0;
var latencies = new ConcurrentBag<double[]>();
var stopAt = Stopwatch.GetTimestamp() + Stopwatch.Frequency * seconds;
var pauseBefore = GC.GetTotalPauseDuration();
var sw = Stopwatch.StartNew();

var threads = Enumerable.Range(0, workers).Select(id => new Thread(() =>
{
    var rnd = new Random(id);
    var local = new List<double>(1 << 16);
    long ops = 0;
    while (Stopwatch.GetTimestamp() < stopAt)
    {
        var t0 = Stopwatch.GetTimestamp();
        // "запрос": несколько временных объектов (умирают в gen0)
        var request = new Dictionary<string, string>(8) { ["user"] = id.ToString(), ["path"] = "/api/items" };
        var body = new byte[rnd.Next(256, 4096)];
        var json = Convert.ToBase64String(body.AsSpan(0, 64));
        // каждый 10-й запрос кладёт ответ в кэш на время (вытесняя старый) -> средне-живущие объекты
        if (ops % 10 == 0) cache[rnd.Next(0, 50_000)] = new byte[2048];
        GC.KeepAlive(request); GC.KeepAlive(json);
        ops++;
        if ((ops & 0xFF) == 0) local.Add(Stopwatch.GetElapsedTime(t0).TotalMicroseconds); // сэмплируем латентность
    }
    Interlocked.Add(ref totalOps, ops);
    latencies.Add(local.ToArray());
}) { IsBackground = true }).ToList();

threads.ForEach(t => t.Start());
threads.ForEach(t => t.Join());
sw.Stop();

var all = latencies.SelectMany(x => x).Order().ToArray();
double P(double q) => all.Length == 0 ? 0 : all[(int)Math.Min(all.Length - 1, q * all.Length)];
var info = GC.GetGCMemoryInfo();
var pause = GC.GetTotalPauseDuration() - pauseBefore;

Console.WriteLine();
Console.WriteLine($"Throughput      : {totalOps / sw.Elapsed.TotalSeconds:N0} ops/s");
Console.WriteLine($"Latency sample  : p50={P(0.50):N1} us  p99={P(0.99):N1} us  p99.9={P(0.999):N1} us  max={all.LastOrDefault():N0} us");
Console.WriteLine($"GC count        : gen0={GC.CollectionCount(0)} gen1={GC.CollectionCount(1)} gen2={GC.CollectionCount(2)}");
Console.WriteLine($"GC pause total  : {pause.TotalMilliseconds:N0} ms ({pause.TotalMilliseconds / sw.Elapsed.TotalMilliseconds:P1} of wall time)");
Console.WriteLine($"Last GC pause % : {info.PauseTimePercentage:N2}% (GCMemoryInfo.PauseTimePercentage)");
Console.WriteLine($"Heap after last : {info.HeapSizeBytes / 1024 / 1024:N0} MB, committed {info.TotalCommittedBytes / 1024 / 1024:N0} MB");
Console.WriteLine($"Peak working set: {Process.GetCurrentProcess().PeakWorkingSet64 / 1024 / 1024:N0} MB");
var cfg = GC.GetConfigurationVariables();
Console.WriteLine($"HeapCount (end) : {(cfg.TryGetValue("HeapCount", out var hc) ? hc : "n/a")}");
```

## Команды

**Windows PowerShell** (переменные живут в сессии — сбрасывай между прогонами):

```powershell
dotnet new console -n GcModeLab -f net11.0; cd GcModeLab; dotnet build -c Release
$exe = "bin\Release\net11.0\GcModeLab.dll"

# 1. Workstation (default для console)
Remove-Item env:DOTNET_* -ErrorAction SilentlyContinue
dotnet $exe 20

# 2. Server + DATAS (default для Server GC в .NET 9+)
$env:DOTNET_gcServer = "1"; dotnet $exe 20

# 3. Server без DATAS (поведение «как в .NET 8»)
$env:DOTNET_GCDynamicAdaptationMode = "0"; dotnet $exe 20
Remove-Item env:DOTNET_GCDynamicAdaptationMode

# 4. Server, процесс «видит» 4 CPU
$env:DOTNET_PROCESSOR_COUNT = "4"; dotnet $exe 20
Remove-Item env:DOTNET_*

# Параллельно в другом окне — живые метрики
dotnet-counters monitor -p <PID> --counters System.Runtime
```

**Linux (bash)** — переменная только на одну команду:

```bash
dotnet build -c Release; exe=bin/Release/net11.0/GcModeLab.dll
dotnet $exe 20
DOTNET_gcServer=1 dotnet $exe 20
DOTNET_gcServer=1 DOTNET_GCDynamicAdaptationMode=0 dotnet $exe 20
DOTNET_gcServer=1 DOTNET_PROCESSOR_COUNT=4 dotnet $exe 20
# Честное ограничение CPU через cgroup:
docker run --rm --cpus=2 -m 1g -v "$PWD:/app" -w /app mcr.microsoft.com/dotnet/runtime:11.0 \
  sh -c 'DOTNET_gcServer=1 dotnet bin/Release/net11.0/GcModeLab.dll 20'
```

## Ход эксперимента

1. **Проверь, что режим реально включился.** Шапка каждого прогона: `IsServerGC=True/False`, `GC config HeapCount = 1` (Workstation) или `= N CPU` (Server), `GCDynamicAdaptationMode = 1` (DATAS включён — значение по умолчанию для Server GC в .NET 11) или `0`. Без этой проверки сравнение бессмысленно.
2. **Заполни таблицу** по строкам вывода: Throughput, p99 / p99.9 / max, GC count (gen0/1/2), GC pause total и % wall time, Heap after last / committed, Peak working set.
3. **Workstation vs Server + DATAS.** Ожидаемо (направление): Server — **в разы выше throughput** (на 22 CPU у автора ~3.5×), **в разы меньше сборок** (у каждого ядра своя куча и свой allocation budget, сборку выполняют N GC-потоков параллельно), p99 латентности ниже; цена — больший heap и working set.
4. **Server без DATAS.** Throughput такой же или чуть выше, сборок ещё меньше на порядок, но **committed / peak working set — кратно больше** (у автора ~3.7 GB против ~0.8 GB с DATAS) и max-пауза длиннее. Это «классический» Server GC: 22 кучи с большими gen0 budget'ами. DATAS (Dynamic Adaptation To Application Sizes) начинает с малого числа heap'ов и подстраивает их число и бюджеты под фактический live set и долю времени в GC.
5. **Server на 4 CPU.** `HeapCount = 4` в шапке; throughput и память — между Workstation и полным Server. `DOTNET_PROCESSOR_COUNT` меняет то, что видит runtime (число heap'ов, ThreadPool), но **не** ограничивает реальное CPU; для честного сравнения — Docker `--cpus`.
6. **dotnet-counters** во время прогонов: сравни `dotnet.gc.pause.time`, `dotnet.gc.collections` по поколениям и `dotnet.gc.last_collection.memory.committed_size` между режимами.

### Вариации (меняй один фактор)

- **A. Настройка через проект.** Вместо env: `<ServerGarbageCollection>true</ServerGarbageCollection>` (и `<ConcurrentGarbageCollection>false</ConcurrentGarbageCollection>` для blocking-only) в csproj → после сборки проверь `bin\Release\net11.0\GcModeLab.runtimeconfig.json`: там появится `"System.GC.Server": true`. ASP.NET Core проекты (`Microsoft.NET.Sdk.Web`) включают Server GC по умолчанию.
- **B. Меньше workers, чем CPU.** `dotnet $exe 20 2` в Workstation и Server: на 2 потоках преимущество Server GC резко уменьшается — он выигрывает за счёт параллельных аллокаторов и параллельной сборки, а не «магии».
- **C. Жёсткий лимит памяти.** `DOTNET_GCHeapHardLimit=0x20000000` (512 MB, **hex**) с Server без DATAS: GC вынужден собирать чаще; сравни с тем, как DATAS держит память без лимита. В контейнере с `-m` лимит heap выставляется автоматически (по умолчанию 75% от лимита памяти контейнера).
- **D. GCStats.** `dotnet-trace collect -p <PID> --profile gc-collect --duration 00:00:00:10`, открыть в PerfView → *GCStats*: паузы по каждой сборке и (для DATAS) изменения числа heap'ов. ⚠️ Текущее динамическое число heap'ов не доступно через `GC.GetConfigurationVariables()` — там `HeapCount` = настроенный максимум; смотреть его нужно в trace (точные имена DATAS-событий сверь с документацией GC).

### Troubleshooting

- **`IsServerGC=False`, хотя переменная задана** — в PowerShell `$env:` задан в другом окне/сессии; в bash переменная не экспортирована. Не смешивай настройку через env и через `runtimeconfig.json`/csproj в одном эксперименте ⚠️ (порядок приоритета источников проверь в docs «Runtime configuration options for garbage collection»).
- **Значения GC-переменных «не те»** — числовые `DOTNET_GC*` параметры читаются как **hex**: `DOTNET_GCHeapCount=10` — это 16 heap'ов.
- **Огромный разброс между запусками** — турбобуст/термальный троттлинг ноутбука, фоновая индексация, антивирус. Увеличь длительность до 30–60 с, повтори 3 раза, бери медиану.
- **OOM / swap в варианте 3** на машине с малым RAM — уменьши `workers` или используй вариацию C.
- **Latency sample не ловит паузы** — сэмплируется 1 операция из 256; паузы GC видны в `max` и p99.9 лишь частично. Источник правды по паузам — `GC pause total` и GCStats.
- **`dotnet-trace --profile cpu-sampling` не найден** — в dotnet-trace 10 профиль убран; для CPU используй `--profile dotnet-sampled-thread-time,dotnet-common` или профиль по умолчанию (`dotnet-trace list-profiles`).

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, Windows x64, 22 CPU, 8-секундные прогоны; числа одной машины):*

| Режим | Throughput | GC count (g0/g1/g2) | Pause % | Peak WS |
|---|---|---|---|---|
| Workstation | ~1.4 M ops/s | ~3200 / 840 / 70 | ~50% | ~250 MB |
| Server + DATAS | ~5 M ops/s | ~740 / 210 / 50 | ~55% | ~800 MB |
| Server, DATAS=0 | ~5.8 M ops/s | ~44 / 40 / 37 | ~43% | ~3.7 GB |

**Механизм.** Workstation GC — одна куча; сборку выполняет поток, который её вызвал (gen2 — фоновым потоком при concurrent). Все 22 потока аллоцируют в одну кучу и все останавливаются на каждой из тысяч сборок. Server GC — куча и выделенный GC-поток на каждый логический CPU, allocation contexts распределены по heap'ам, сборка параллельная; бюджеты больше → сборок меньше, throughput выше, но памяти больше. Без DATAS число heap'ов = числу CPU и бюджеты рассчитаны «на выделенный сервер», что на 22 ядрах даёт гигабайты. DATAS (.NET 8 opt-in, .NET 9+ default для Server GC) адаптирует число heap'ов к нагрузке и целевой доле времени в GC, удерживая память ближе к Workstation при throughput близком к Server.

**Альтернативные объяснения.** Высокий pause % у всех режимов — артефакт синтетики (100% времени — аллокации), а не свойство GC; в реальном сервисе с I/O доля будет единицы процентов. Разница throughput частично объясняется contention на одной куче, а не только паузами — проверь вариацией B.

**Решение архитектора.** ASP.NET Core на выделенных ядрах — Server GC (+DATAS по умолчанию). Много маленьких контейнеров на одном узле (sidecars, воркеры на 0.5 CPU) — Workstation или Server с DATAS и лимитами памяти. Перед изменением — замер на реальной нагрузке, а не на этой лабе.

## Связи

- [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server GC vs Workstation GC]] · [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]] · [[03 — Garbage Collector/Topics/background-gc|Background GC]] · [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11|GC Improvements .NET 6–11]] · [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] (`DOTNET_PROCESSOR_COUNT` влияет и на него)
- [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/perfview|PerfView]] · [[08 — Performance Engineering/Topics/asp-net-core-performance|ASP.NET Core Performance]]
- Прикладное: [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|Конвейеры, параллелизм и backpressure]] · [[High-Performance Data Processing в .NET — курс/10 — Архитектура систем обработки данных|Архитектура систем обработки данных]]
- Соседние лабы: [[05--gc-generations|05 — GC Generations]] · [[15--profile-asp-net-core-api|15 — Profile ASP.NET Core API]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Таблица 4 режимов × (throughput, p99, GC count, pause %, peak WS) заполнена медианами 2–3 прогонов.
- [ ] В шапке каждого прогона проверены `IsServerGC`, `HeapCount`, `GCDynamicAdaptationMode`.
- [ ] Сформулировано правило выбора GC-режима для своего сервиса (ASP.NET Core / воркер в контейнере).
