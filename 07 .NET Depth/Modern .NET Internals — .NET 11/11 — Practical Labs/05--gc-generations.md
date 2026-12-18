---
title: "05 — GC Generations"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 5
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 05: GC Generations

> [!summary] Цель
> Пронаблюдать поколенческую гипотезу «в цифрах»: (1) детерминированно — как объект продвигается gen0 → gen1 → gen2 и что LOH сразу «gen2»; (2) под нагрузкой — как время жизни объектов определяет соотношение gen0/gen1/gen2 сборок и паузы. Ключевой эксперимент — **mid-life crisis**: одно изменение (сколько живут «средние» объекты) превращает дешёвые gen0-сборки в дорогие gen1/gen2 и умножает паузы на порядок. Инструменты: `GC.*` API, `dotnet-counters`, `dotnet-gcdump`, `dotnet-trace`.

## Условия

- .NET 11 SDK, Release; Workstation GC (по умолчанию для console app) с background GC (`LatencyMode=Interactive`).
- Tools: `dotnet tool install -g dotnet-counters`, `dotnet-gcdump`, `dotnet-trace` (проверено с 10.0.750501 на runtime 11.0.1). Для разбора `.nettrace` на Windows — PerfView.
- Числа сборок и пауз зависят от CPU, размера L3 (от него зависит gen0 budget) и числа ядер — сравнивай **соотношения** и порядок величин, а не абсолюты.

## Код

`GcLab.csproj` — стандартный console `net11.0` без пакетов.

`Program.cs`:

```csharp
using System.Diagnostics;
using System.Runtime;

var mode = args.Length > 0 ? args[0] : "observe";
Console.WriteLine($"Mode={mode}  ServerGC={GCSettings.IsServerGC}  LatencyMode={GCSettings.LatencyMode}  PID={Environment.ProcessId}");

if (mode == "observe") Observe();
else Load(TimeSpan.FromMinutes(args.Length > 1 ? int.Parse(args[1]) : 3),
          window: args.Length > 2 ? int.Parse(args[2]) : 1_000);

// --- Режим 1: детерминированно видим promotion 0 -> 1 -> 2 ---------------------
static void Observe()
{
    var tracked = new byte[1024];
    var weak = MakeUnreachable();                               // недостижимый объект для контраста
    Print("allocated", tracked, weak);

    GC.Collect(0);   Print("after GC.Collect(0)", tracked, weak);
    GC.Collect(1);   Print("after GC.Collect(1)", tracked, weak);
    GC.Collect(2);   Print("after GC.Collect(2)", tracked, weak);

    var lohArray = new byte[100_000];
    Console.WriteLine($"LOH array gen = {GC.GetGeneration(lohArray)} (LOH логически часть gen2)");

    var info = GC.GetGCMemoryInfo(GCKind.Any);
    Console.WriteLine($"Last GC: index={info.Index} gen={info.Generation} compacted={info.Compacted} concurrent={info.Concurrent}");
    string[] names = ["gen0", "gen1", "gen2", "LOH", "POH"];
    for (int g = 0; g < info.GenerationInfo.Length; g++)
    {
        var gi = info.GenerationInfo[g];
        Console.WriteLine($"  {names[g],-4} before={gi.SizeBeforeBytes,10:N0}  after={gi.SizeAfterBytes,10:N0}  frag_after={gi.FragmentationAfterBytes,8:N0}");
    }
    GC.KeepAlive(tracked); GC.KeepAlive(lohArray);

    // NoInlining: иначе Tier0-код может держать временный объект в stack slot до конца метода
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static WeakReference MakeUnreachable() => new(new byte[1024]);

    static void Print(string stage, object o, WeakReference w) =>
        Console.WriteLine($"{stage,-22} tracked gen={GC.GetGeneration(o)}  weak alive={w.IsAlive}  " +
                          $"collections: g0={GC.CollectionCount(0)} g1={GC.CollectionCount(1)} g2={GC.CollectionCount(2)}");
}

// --- Режим 2: длительная нагрузка для dotnet-counters / trace / gcdump ----------
static void Load(TimeSpan duration, int window)
{
    var cache = new Queue<byte[]>();                            // "средне-живущие" объекты: sliding window
    var forever = new List<byte[]>();                           // долгоживущие: растут до лимита и остаются
    var sw = Stopwatch.StartNew();
    long iter = 0;
    while (sw.Elapsed < duration)
    {
        var temp = new byte[256];                               // 1) краткоживущие: умирают в gen0
        temp[0] = (byte)iter;

        cache.Enqueue(new byte[512]);                           // 2) живут `window` итераций -> переживают gen0, иногда gen1
        if (cache.Count > window) cache.Dequeue();

        if (iter % 10_000 == 0 && forever.Count < 2_000)        // 3) долгоживущие -> оседают в gen2
            forever.Add(new byte[16 * 1024]);

        if (iter % 2_000_000 == 0)
            Console.WriteLine($"{sw.Elapsed:mm\\:ss} g0={GC.CollectionCount(0)} g1={GC.CollectionCount(1)} g2={GC.CollectionCount(2)} " +
                              $"heap={GC.GetTotalMemory(false) / 1024 / 1024} MB  pause={GC.GetTotalPauseDuration().TotalMilliseconds:N0} ms");
        iter++;
    }
    GC.KeepAlive(forever);
}
```

## Команды

**Windows PowerShell:**

```powershell
dotnet new console -n GcLab -f net11.0; cd GcLab; dotnet build -c Release
# Часть 1
dotnet run -c Release --no-build
# Часть 2: окно 1 — нагрузка на 3 минуты, window = 1000
dotnet run -c Release --no-build -- load 3 1000
# окно 2 — живой мониторинг (PID из первой строки)
dotnet-counters monitor -p <PID> --counters System.Runtime
# или запись в CSV на 15 секунд
dotnet-counters collect -p <PID> --counters System.Runtime --format csv -o counters.csv --duration 00:00:00:15
# снимок live-графа объектов (вызывает gen2 GC в целевом процессе!)
dotnet-gcdump collect -p <PID> -o load.gcdump
dotnet-gcdump report load.gcdump
# трасса GC-событий для PerfView (GCStats)
dotnet-trace collect -p <PID> --profile gc-collect --duration 00:00:00:15 -o gc.nettrace
```

**Linux (bash):** те же команды; `dotnet run -c Release --no-build -- load 3 1000 &`, PID — из вывода или `dotnet-counters ps`. `.nettrace` открывается в PerfView на Windows или через TraceEvent.

## Ход эксперимента

1. **observe.** Ожидаемая форма:
   ```
   allocated              tracked gen=0  weak alive=True   collections: g0=0 g1=0 g2=0
   after GC.Collect(0)    tracked gen=1  weak alive=False  collections: g0=1 g1=0 g2=0
   after GC.Collect(1)    tracked gen=2  weak alive=False  collections: g0=2 g1=1 g2=0
   after GC.Collect(2)    tracked gen=2  weak alive=False  collections: g0=3 g1=2 g2=1
   LOH array gen = 2
   ```
   Выжившие объекты продвигаются на одно поколение за сборку; недостижимый умер в первой же gen0. `GC.CollectionCount(0)` растёт при **любой** сборке: сборка поколения N собирает и все младшие. Таблица `GenerationInfo` показывает размеры до/после последней (gen2) сборки и фрагментацию — gen0/gen1 после полной сборки пусты.
2. **load, window = 1000.** Строки в консоли: `g0` растёт быстро, `g1` — в несколько раз медленнее, `g2` — единицы; `heap` десятки MB; `pause` — десятки мс за весь прогон. Это «здоровый» профиль: почти всё умирает в gen0, сборка gen0 стоит пропорционально числу **выживших**, а не аллоцированных.
3. **dotnet-counters.** В .NET 9+ `System.Runtime` публикует метрики в OTel-стиле (имена с точками). Смотри:
   - `dotnet.gc.collections ({collection} / 1 sec)` с тегом `gc.heap.generation=gen0|gen1|gen2` — **счётчик по старшему собранному поколению** (gen1-сборка не увеличивает gen0-строку, в отличие от `GC.CollectionCount(0)`);
   - `dotnet.gc.heap.total_allocated (By / 1 sec)` — allocation rate (может быть ГБ/с — это нормально для такой нагрузки);
   - `dotnet.gc.pause.time (s / 1 sec)` — доля секунды, проведённая в паузах GC;
   - `dotnet.gc.last_collection.heap.size (By)` по поколениям и `…fragmentation.size`.
4. **dotnet-gcdump report.** Таблица `Object Bytes / Count / Type`: `System.Byte[] (Bytes > 10K)` ≈ 2000 штук — это `forever`, `System.Byte[]` с count ≈ window — `cache`. Краткоживущих `byte[256]` в снимке почти нет — снимок делает полную сборку перед обходом.
5. **load, window = 20000 (mid-life crisis).** Перезапусти с `load 1 20000`, затем с `load 1 200000`. Ожидаемо: `g1` ≈ `g0` (почти каждая сборка — gen1), `g2` заметно растёт, `pause` за те же секунды — на порядок больше; в counters — `dotnet.gc.pause.time` в десятки процентов. Объекты живут дольше одной gen0-сборки, выживают, копируются в gen1, переполняют его бюджет и затем gen2.
6. **gc-collect trace.** Открой `gc.nettrace` в PerfView → *Memory → GCStats*: таблица по каждой сборке (Gen, Reason, Pause MSec, Promoted MB). У window=1000 — короткие gen0 с маленьким Promoted; у window=20000 — gen1 с Promoted в мегабайты.

### Вариации (меняй один фактор)

- **A. Без `NoInlining`.** Инлайни `MakeUnreachable` (`var weak = new WeakReference(new byte[1024]);`) — `weak alive` может остаться `True` после `GC.Collect(0)`: метод `Observe` выполняется один раз в Tier0 (неоптимизированный код), JIT не отслеживает liveness временных stack slots и GC считает их корнями до конца метода. Наглядно, почему «объект должен был умереть» в Debug/Tier0 не умирает.
- **B. Server GC.** `$env:DOTNET_gcServer=1` (bash: `DOTNET_gcServer=1 dotnet run …`) для `load 1 1000`: первая строка покажет `ServerGC=True`; сборок меньше (бюджеты больше, куча на ядро), heap больше. Детально — [[07--server-vs-workstation-gc|Лаба 07]].
- **C. Без background GC.** `$env:DOTNET_gcConcurrent=0` — gen2 становятся blocking; на window=20000 сравни `pause` и max паузу в GCStats.
- **D. Ограничение gen0.** `$env:DOTNET_GCgen0size=0x200000` (2 MB, hex) — gen0-сборок станет больше, но каждая дешевле. ⚠️ Параметр диагностический; его поддержка и семантика при regions (.NET 7+) могут отличаться — проверь `GC.GetConfigurationVariables()`.

### Troubleshooting

- **`dotnet-counters: Unable to connect`** — процесс не того пользователя, или (Linux/контейнер) недоступен `/tmp` с diagnostic socket; задай общий `TMPDIR` или используй `DOTNET_DiagnosticPorts`.
- **Видишь старые имена (`gen-0-gc-count`, `alloc-rate`)** — старая версия dotnet-counters или runtime < 9. Новые имена — метрики `System.Runtime` meter; старые EventCounters можно запросить явно, но в лабе используем новые.
- **gcdump «тормозит» процесс** — он запускает полную блокирующую сборку и обход кучи: не снимай его в проде в пик нагрузки.
- **`pause` огромный уже на window=1000** — проверь, что запущен Release и нет `DOTNET_gcServer`/`DOTNET_GCgen0size` из прошлых вариаций (`Get-ChildItem env:DOTNET_*`).

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, Windows x64, 22 логических CPU):*

**Наблюдение.** observe: promotion 0→1→2 за три сборки, LOH-массив сразу gen2. load window=1000: за первые ~4 млн итераций — ~260 gen0, ~47 gen1, 5 gen2, суммарная пауза ~50 мс. window=20000: за те же итерации ~390 сборок, **почти все gen1** (g1 ≈ g0), 127 gen2, пауза ~900 мс. window=200000: heap ~120 MB, пауза ~1.4 с. (Числа одной машины — у тебя будут другие, сравнивай соотношения.)

**Механизм.** Gen0-сборка — копирующая (compacting) сборка только эфемерной части; её стоимость ∝ объёму *выживших* + сканированию корней и card table (ссылки старых поколений на молодые). Пока объекты умирают в пределах одного gen0 budget, сборки почти бесплатны. Когда время жизни объектов чуть больше интервала между gen0-сборками, каждая сборка копирует их в gen1, бюджет gen1 исчерпывается сразу → gen1-сборка на каждом цикле; часть доживает до gen2 → дорогие полные сборки и рост heap. Это и есть *mid-life crisis* — классическая причина высоких пауз в кэшах с TTL секунды–минуты.

**Альтернативные объяснения.** Рост пауз на window=200000 частично из-за большего heap (больше card-scanning), а не только из-за поколений; раздели, сравнив `Promoted` в GCStats.

**Выводы для дизайна.** Объект должен быть либо очень коротким (запрос), либо по-настоящему долгим (singleton/пул). Кэши «на несколько секунд» с аллокацией на запись — худший случай; лечится пулами, хранением в struct-массивах, off-heap/Redis, или переходом на Server GC + DATAS там, где важен throughput.

## Связи

- [[03 — Garbage Collector/Topics/generational-gc|Generational GC]] · [[03 — Garbage Collector/Topics/generation-0-1-2|Generation 0/1/2]] · [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]] · [[03 — Garbage Collector/Topics/small-object-heap|SOH]] · [[03 — Garbage Collector/Topics/large-object-heap|LOH]]
- [[03 — Garbage Collector/Topics/background-gc|Background GC]] · [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/weak-references|Weak References]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]]
- [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] (вариация A)
- [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/perfview|PerfView]]
- Прикладное: [[High-Performance Data Processing в .NET — курс/01 — Модель производительности обработки данных|Модель производительности обработки данных]] · [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|Память без аллокаций]]
- Соседние лабы: [[04--array-span-arraypool|04 — ArrayPool]] · [[06--diagnose-memory-leak|06 — Memory Leak]] · [[07--server-vs-workstation-gc|07 — Server vs Workstation GC]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Таблица window = 1000 / 20000 / 200000: g0, g1, g2, pause, heap.
- [ ] В dotnet-counters найдены `dotnet.gc.collections` по поколениям и `dotnet.gc.pause.time`; объяснено отличие от `GC.CollectionCount`.
- [ ] Выполнена вариация A (Tier0 liveness) или C (без background GC).
