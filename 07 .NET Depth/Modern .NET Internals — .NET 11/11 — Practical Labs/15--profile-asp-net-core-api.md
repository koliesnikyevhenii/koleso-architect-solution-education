---
title: "15 — Profile ASP.NET Core API"
status: not-started
difficulty: hands-on
estimated_hours: 4.0
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 15: Profile ASP.NET Core API

> [!summary] Цель
> Capstone курса: пройти **полный perf-workflow** на маленьком ASP.NET Core API с пятью заложенными проблемами — CPU hotspot, аллокации/LOH, утечка памяти, ThreadPool starvation, исключения как control flow. Для каждой: симптом в `dotnet-counters` → гипотеза → правильный инструмент (`dotnet-trace` + PerfView/Speedscope, `dotnet-gcdump`, `dotnet-dump`/`dotnet-stack`) → корень в коде → фикс → повторный замер. Цель — не «найти пять багов» (они видны в коде), а научиться **доказывать** каждый по данным, не читая код.

> [!tip] Правило лабы
> Сначала не смотри в handler'ы. Запусти нагрузку по endpoint'у, найди проблему инструментами, и только потом сверься с кодом. Профилируй **одну** проблему за раз.

## Условия

- .NET 11 SDK, Release, без отладчика. API скомпилирован и все endpoints проверены curl'ом 2026-12-18 (SDK 11.0.101, win-x64); сами diagnostic tools на машине проверки не запускались — команды по документации (dotnet-trace — Learn, обновлено 2026-10-21).
- Инструменты: `dotnet tool install -g dotnet-counters dotnet-trace dotnet-gcdump dotnet-dump dotnet-stack` (записать версии).
- Просмотр: **PerfView** (Windows, github.com/microsoft/perfview), **Visual Studio** (открывает `.nettrace`/`.gcdump`), **speedscope.app** (браузер, любая OS).
- Нагрузка: `LoadGen` из [[11 — Practical Labs/10--threadpool-starvation|лабы 10]] (скопируй проект) — только localhost.
- ⚠️ `dotnet-trace`: профиль `cpu-sampling` **удалён** из актуальных версий инструмента; вместо него `--profile dotnet-sampled-thread-time,dotnet-common` (по умолчанию `collect` включает именно их). Профиль сэмплирует **все** потоки, включая ждущие — это wall-clock, а не чистый CPU.

## Код

`OrdersApi/OrdersApi.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <ServerGarbageCollection>true</ServerGarbageCollection>  <!-- default для Web SDK, явно для наглядности -->
  </PropertyGroup>
</Project>
```

`OrdersApi/Program.cs` (пять проблем помечены; при «слепом» прохождении не читай комментарии):

```csharp
using System.Collections.Concurrent;
using System.Text.RegularExpressions;

var builder = WebApplication.CreateBuilder(args);
builder.Logging.SetMinimumLevel(LogLevel.Warning);       // логи не должны доминировать в профиле
var app = builder.Build();

var orders = Data.Seed(50_000);

app.MapGet("/health", () => "ok");

// Проблема 1 (CPU): Regex строится и интерпретируется на каждый запрос, полная сортировка всего набора.
app.MapGet("/orders/search", (string q) =>
{
    var rx = new Regex(Regex.Escape(q), RegexOptions.IgnoreCase);
    var hits = orders.Where(o => rx.IsMatch(o.Customer))
                     .OrderByDescending(o => o.Total)
                     .Take(20)
                     .Select(o => $"{o.Id}:{o.Customer}:{o.Total}")
                     .ToList();
    return Results.Ok(hits);
});

// Проблема 2 (аллокации/LOH): CSV через string += — квадратичные копии, строки уходят в LOH.
app.MapGet("/orders/export", (int take) =>
{
    string csv = "id,customer,total\n";
    foreach (var o in orders.Take(take))
        csv += $"{o.Id},{o.Customer},{o.Total}\n";
    return Results.Text(csv, "text/csv");
});

// Проблема 3 (утечка): «кэш» с ключом, уникальным на каждый запрос, без вытеснения.
app.MapGet("/orders/{id:int}/details", (int id) =>
{
    var key = $"{id}:{Guid.NewGuid()}";
    var payload = Leaky.Cache.GetOrAdd(key, _ => new byte[16 * 1024]);
    return Results.Ok(new { id, cached = Leaky.Cache.Count, size = payload.Length });
});

// Проблема 4 (ThreadPool): sync-over-async «запрос к БД».
app.MapGet("/orders/{id:int}/price", (int id) =>
{
    var price = Data.LoadPriceAsync(id).Result;
    return Results.Ok(new { id, price });
});

// Проблема 5 (исключения как control flow).
app.MapGet("/orders/parse", (string value) =>
{
    int parsed;
    try { parsed = int.Parse(value); }
    catch (FormatException) { parsed = -1; }
    return Results.Ok(parsed);
});

Console.WriteLine($"PID {Environment.ProcessId}");
app.Run("http://localhost:5090");

public record Order(int Id, string Customer, decimal Total);

public static class Data
{
    public static List<Order> Seed(int n)
    {
        var rnd = new Random(42);
        string[] names = ["Contoso", "Fabrikam", "Northwind", "Tailspin", "Wingtip", "Adventure Works"];
        return Enumerable.Range(1, n)
            .Select(i => new Order(i, $"{names[rnd.Next(names.Length)]} #{rnd.Next(1000)}", rnd.Next(1, 100_000) / 100m))
            .ToList();
    }

    public static async Task<decimal> LoadPriceAsync(int id)
    {
        await Task.Delay(50);                 // имитация I/O
        return id * 1.5m;
    }
}

public static class Leaky
{
    public static readonly ConcurrentDictionary<string, byte[]> Cache = new();
}
```

## Команды

**Терминал 1 — API:**

```powershell
mkdir ProfLab; cd ProfLab
dotnet new web -n OrdersApi -f net11.0          # вставить файлы
# LoadGen скопировать из лабы 10
dotnet build OrdersApi -c Release
dotnet OrdersApi/bin/Release/net11.0/OrdersApi.dll   # PID печатается в консоль
```

**Терминал 2 — triage счётчиками (держи открытым всю лабу):**

```powershell
dotnet-counters monitor -n OrdersApi --counters System.Runtime,Microsoft.AspNetCore.Hosting,Microsoft.AspNetCore.Server.Kestrel
```

**Терминал 3 — нагрузка, по одному сценарию (≈60 с каждый):**

```powershell
dotnet run -c Release --project LoadGen -- "http://localhost:5090/orders/search?q=north" 64 60
dotnet run -c Release --project LoadGen -- "http://localhost:5090/orders/export?take=3000" 16 60
dotnet run -c Release --project LoadGen -- "http://localhost:5090/orders/5/details" 64 60
dotnet run -c Release --project LoadGen -- "http://localhost:5090/orders/5/price" 300 60 http://localhost:5090/health
dotnet run -c Release --project LoadGen -- "http://localhost:5090/orders/parse?value=abc" 64 60
```

**Терминал 4 — сбор данных во время нагрузки:**

```powershell
# CPU / wall-clock стеки -> Speedscope + .nettrace для PerfView
dotnet-trace collect -n OrdersApi --profile dotnet-sampled-thread-time,dotnet-common `
  --duration 00:00:00:20 --format Speedscope -o search.nettrace
dotnet-trace report search.nettrace topN -n 15            # топ методов прямо в консоли

# аллокации (сэмплирование) + GC события
dotnet-trace collect -n OrdersApi --profile gc-verbose --duration 00:00:00:20 -o export.nettrace

# утечка: два снимка managed heap с интервалом
dotnet-gcdump collect -n OrdersApi -o before.gcdump
Start-Sleep 30
dotnet-gcdump collect -n OrdersApi -o after.gcdump
dotnet-gcdump report after.gcdump | Select-Object -First 25

# потоки
dotnet-stack report -n OrdersApi > stacks.txt
dotnet-dump collect -n OrdersApi -o api.dmp
```

**Linux** — те же команды; перенос строки `\` вместо `` ` ``, `sleep 30`, `| head -25`. Для `-n` инструмент и процесс должны видеть один `TMPDIR`. На kernel ≥ 6.4 доступен `sudo dotnet-trace collect-linux -p <PID>` с native-фреймами и kernel CPU sampling (требует root и .NET 10+).

## Ход эксперимента

**0. Baseline.** Нагрузка на `/health` 64×30 с. Запиши из dotnet-counters: `dotnet.process.cpu.time` (или CPU %), `dotnet.gc.heap.total_allocated` (скорость), `dotnet.gc.collections` по поколениям, `dotnet.gc.last_collection.heap.size`, `dotnet.exceptions`, `dotnet.thread_pool.thread.count`/`queue.length`, `http.server.request.duration`. ⚠️ Имена — Meter-based (`System.Runtime` в .NET 9+); старые сборки инструмента показывают EventCounter-имена (`CPU Usage`, `Allocation Rate`, `Gen 2 GC Count`, `Exception Count`, `ThreadPool Queue Length`).

**1. `/orders/search` — CPU.** Симптом: CPU высокий, аллокации умеренные, GC умеренный, ThreadPool спокоен → это compute. Собери `dotnet-sampled-thread-time`, открой `search.speedscope.json` на speedscope.app → вид **Left Heavy**. Широкие блоки под handler'ом: `System.Text.RegularExpressions.Regex..ctor` / `RegexParser`/`RegexWriter` (построение) и `Regex.IsMatch` → `RegexInterpreter`, плюс `Enumerable.OrderByDescending` → `EnumerableSorter` (сортировка тысяч совпадений ради 20). В PerfView: `search.nettrace` → *Thread Time (with StartStop Activities)* или *CPU Stacks* → By Name, отсортировать по Inclusive. ⚠️ В speedscope потоки показаны раздельно — выбери worker с наибольшим весом.
**Фикс:** `string.Contains(q, StringComparison.OrdinalIgnoreCase)` (или кэш `Regex` с `RegexOptions.Compiled`/source-generated `[GeneratedRegex]` для фиксированных шаблонов) + частичная сортировка (`PriorityQueue` на 20 элементов) или предвычисленный индекс.

**2. `/orders/export` — аллокации и LOH.** Симптом: `total_allocated` растёт в разы быстрее baseline, частые **Gen2** (LOH-аллокации запускают Gen2), `heap.size` пилой, latency растёт нелинейно с `take` (на машине проверки один запрос: take=1000 — ~15 мс, 5000 — ~0.6 с, 20000 — ~7.7 с: квадратичная сложность). PerfView → `export.nettrace` → *GC Heap Alloc Ignore Free (Coarse Sampling) Stacks*: верх — `System.String` из `String.Concat` под handler'ом. *GCStats*: доля Gen2, `Pause Time`, `% Time paused for GC`, крупные аллокации (LOH).
**Фикс:** писать в ответ потоково (`StringBuilder` с ёмкостью или прямо в `HttpResponse.BodyWriter`/`PipeWriter` через UTF-8) — см. HPDP 03.

**3. `/orders/5/details` — утечка.** Симптом: `last_collection.heap.size` растёт **монотонно** и не падает после Gen2; `gc.collections` gen2 растут, а память не освобождается. `dotnet-gcdump report after.gcdump` → верх по размеру: `System.Byte[]` и `String`. Открой **оба** `.gcdump` в PerfView (*Heap Snapshot*) → *Diff → with baseline* (или в Visual Studio: *Compare with baseline*) → рост `Byte[]` → *Referred-From*: `ConcurrentDictionary<String, Byte[]>+Node` ← `Leaky.Cache` (static root). Альтернатива через дамп: `dotnet-dump analyze api.dmp` → `dumpheap -stat` → `dumpheap -mt <MT Byte[]> -min 16000` → `gcroot <addr>` покажет цепочку до static-поля.
**Фикс:** настоящий кэш с ключом без уникального мусора, ограничением размера и вытеснением (`IMemoryCache` с `SizeLimit`/expiration или `HybridCache`).

**4. `/orders/5/price` — starvation.** Симптом (как в лабе 10): CPU низкий, `thread_pool.thread.count` растёт ступеньками, `queue.length` > 0, probe `/health` — сотни мс и больше. `stacks.txt`: десятки потоков в `Task.Wait`/`TaskAwaiter...GetResult` под лямбдой `/price`. SOS: `threadpool`, `clrstack -all`. В `dotnet-sampled-thread-time` trace эти потоки видны как широкие блоки «ожидания» — поэтому отличай thread time от CPU.
**Фикс:** `async (int id) => Results.Ok(new { id, price = await Data.LoadPriceAsync(id) })`.

**5. `/orders/parse?value=abc` — исключения.** Симптом: `dotnet.exceptions` (Exception Count) — сотни/тысячи в секунду при нормальных 2xx-ответах; CPU выше, чем должен быть для такого handler'а. Подтверждение: `dotnet-trace ... --profile dotnet-common` (включает Exceptions) → PerfView *Events* → `Exception/Start` со стеком, или в *Exceptions Stacks*. В дампе: `dumpheap -stat -type FormatException`.
**Фикс:** `int.TryParse`. Исключение — это stack walk + два прохода EH + аллокация; на горячем пути это заметно.

**6. Повторный замер.** Примени все фиксы, повтори сценарии 1–5 с теми же параметрами, сравни LoadGen (rps, p95/p99) и счётчики «до/после» в одной таблице.

### Подробное задание (вариации)

- **Workstation vs Server GC:** `<ServerGarbageCollection>false</ServerGarbageCollection>` и сценарий 2 — сравни паузы и heap size (связь с лабой 07). Попробуй `DOTNET_GCDynamicAdaptationMode` (DATAS, default для Server GC с .NET 9) — ⚠️ проверь значение по умолчанию для своей версии.
- **Без инструментов в контейнере:** запусти API в Docker, а `dotnet-monitor` — sidecar'ом; сними trace/gcdump через его HTTP API (как в production).
- **OpenTelemetry:** добавь `OpenTelemetry.Extensions.Hosting` + runtime/ASP.NET Core instrumentation, выгрузи метрики в Prometheus/Aspire Dashboard — повтори triage по дашборду вместо dotnet-counters.
- **Umbraco-сценарий:** тот же workflow на локальном Umbraco-сайте (Examine-поиск, рендер шаблона с N блоками): часто горячие точки — `IPublishedContent`-обход, сериализация, логирование.

## Ожидаемый разбор

*Пример заполнения (качественно, без чисел-обещаний):*

> | # | Симптом (counters) | Инструмент | Корень | Фикс | После |
> |---|---|---|---|---|---|
> | 1 | CPU ↑, GC норма | sampled-thread-time → Speedscope | `Regex..ctor` + `RegexInterpreter` + полная сортировка | `Contains(OrdinalIgnoreCase)` + top-K | CPU ↓, p99 ↓ |
> | 2 | alloc rate ↑↑, Gen2 частые | gc-verbose → PerfView GC Heap Alloc / GCStats | `String.Concat` в цикле → O(n²), LOH | потоковая запись | alloc ↓ на порядки, Gen2 редкие |
> | 3 | heap size монотонно ↑ | 2× gcdump → diff → Referred-From | static `ConcurrentDictionary` без вытеснения | bounded cache | heap стабилен |
> | 4 | thread count ↑, queue > 0, CPU низкий | dotnet-stack / SOS threadpool | `.Result` на async I/O | `await` | /health мгновенный |
> | 5 | exceptions/sec ↑ | dotnet-common → Exception events | `int.Parse` + catch | `TryParse` | exceptions ≈ 0 |
>
> **Методология.** USE/RED: сначала Rate/Errors/Duration (LoadGen, `http.server.request.duration`), затем ресурсы (CPU, память, потоки) → выбор инструмента по ресурсу. CPU → сэмплирование стеков; память-рост → снимки heap и roots; аллокации → allocation sampling; потоки → стеки потоков. Каждый вывод подтверждён **двумя** независимыми источниками (counter + trace/dump).
> **Что бы не увидел без инструментов.** Квадратичность export'а видна только при росте `take`; утечка — только во времени; starvation — только под конкурентной нагрузкой.

## Troubleshooting

- **dotnet-trace не принимает `--profile cpu-sampling`** (старые инструкции из интернета) — профиль удалён; `--profile dotnet-sampled-thread-time,dotnet-common` (`dotnet-trace list-profiles`).
- **Стеки в Speedscope/PerfView без имён методов** — trace остановлен аварийно (нет rundown); останавливай по `--duration` или Enter, не убивай процесс. PerfView: `/ContinueOnError`.
- **`dotnet-gcdump` вызывает паузу** — он делает полную Gen2 GC; в production это заметно на больших heap'ах.
- **`-n OrdersApi` не находит процесс** — используй `-p <PID>` из консоли API; на Linux — общий `TMPDIR`.
- **LoadGen упирается сам в себя** — запусти его тоже в Release и следи, чтобы CPU машины не был 100% из-за генератора.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[08 — Performance Engineering/Topics/asp-net-core-performance|ASP.NET Core Performance]] · [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]] · [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]] · [[08 — Performance Engineering/Topics/perfview|PerfView]] · [[08 — Performance Engineering/Topics/cpu-profiling|CPU Profiling]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]] · [[08 — Performance Engineering/Topics/eventpipe|EventPipe]] · [[08 — Performance Engineering/Topics/opentelemetry|OpenTelemetry]] · [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[01 — CLR Architecture/Topics/exception-handling|Exception Handling]]
- Лабы-предшественники: [[11 — Practical Labs/06--diagnose-memory-leak|06 — Diagnose Memory Leak]] · [[11 — Practical Labs/07--server-vs-workstation-gc|07 — Server vs Workstation GC]] · [[11 — Practical Labs/10--threadpool-starvation|10 — ThreadPool Starvation]]
- Прикладное: [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP 02 — Память без аллокаций]] · [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP 03 — Потоковый I/O]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/03 — Zero-allocation parsing|Zero-allocation parsing]] · [[Стоимость исключений в коде]]

## Критерии завершения

- [ ] Для каждой из 5 проблем: скрин/копия счётчиков, артефакт инструмента (`.nettrace`/`.speedscope.json`/`.gcdump`/stacks) и найденный frame/root — **до** чтения кода.
- [ ] Таблица «до/после» (rps, p95/p99, CPU, alloc rate, Gen2, heap size, exceptions/sec) с теми же параметрами нагрузки.
- [ ] Записан свой «runbook»: симптом → инструмент → куда смотреть (переиспользуемый на работе).
- [ ] Артефакты не содержат секретов/PII (в этой лабе — синтетические данные; в реальном сервисе дампы содержат всё содержимое памяти).
