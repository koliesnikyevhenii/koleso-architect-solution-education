---
title: "10 — ThreadPool Starvation"
status: not-started
difficulty: hands-on
estimated_hours: 2.5
week: 8
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 10: ThreadPool Starvation

> [!summary] Цель
> Воспроизвести **ThreadPool starvation** в ASP.NET Core (sync-over-async и `Thread.Sleep`), увидеть его симптомы снаружи (latency даже «лёгкого» `/health`) и изнутри (`dotnet-counters`: thread count растёт ступеньками, queue length > 0; `dotnet-stack`/`dotnet-dump`: десятки потоков в `Task.Wait`), найти в trace причину thread injection, затем починить кодом и сравнить с «пластырем» `MinThreads`.

## Условия

- .NET 11 SDK; глобальные инструменты: `dotnet tool install -g dotnet-counters`, `dotnet-stack`, `dotnet-dump`, `dotnet-trace` (версии записать: `dotnet-counters --version`).
- Нагрузка — **только на localhost**, собственным LoadGen'ом ниже (или `bombardier`/`k6`, если привычнее).
- Release. Число ядер записать (`[Environment]::ProcessorCount`) — от него зависит min worker threads и, значит, порог starvation.
- Windows PowerShell и Linux — команды ниже для обоих.

## Код

Два проекта в одной папке: `StarveApi` (web) и `LoadGen` (console).

`StarveApi/StarveApi.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <!-- Вариация C: раскомментировать как «пластырь» -->
    <!-- <ThreadPoolMinThreads>200</ThreadPoolMinThreads> -->
  </PropertyGroup>
</Project>
```

`StarveApi/Program.cs`:

```csharp
var app = WebApplication.CreateBuilder(args).Build();

app.MapGet("/health", () => "ok");                       // «канарейка»: ничего не ждёт

app.MapGet("/async", async () =>                         // правильный путь
{
    await Task.Delay(200);
    return Results.Ok("async");
});

app.MapGet("/sync-over-async", () =>                     // блокирует worker thread на 200 мс
{
    Task.Delay(200).GetAwaiter().GetResult();
    return Results.Ok("blocked");
});

app.MapGet("/sleep", () =>                               // блокировка, о которой пул не знает
{
    Thread.Sleep(200);
    return Results.Ok("sleep");
});

app.MapGet("/tp", () =>
{
    ThreadPool.GetMinThreads(out var minW, out _);
    ThreadPool.GetAvailableThreads(out var availW, out _);
    ThreadPool.GetMaxThreads(out var maxW, out _);
    return new
    {
        ThreadPool.ThreadCount,
        ThreadPool.PendingWorkItemCount,
        BusyWorkers = maxW - availW,
        MinWorkers = minW,
        Environment.ProcessorCount
    };
});

Console.WriteLine($"PID {Environment.ProcessId}");
app.Run("http://localhost:5080");
```

`LoadGen/LoadGen.csproj` — обычный `console`, `net11.0`. `LoadGen/Program.cs`:

```csharp
using System.Collections.Concurrent;
using System.Diagnostics;

// LoadGen <url> <concurrency> <seconds> [probeUrl]
string url = args[0];
int concurrency = int.Parse(args[1]);
int seconds = int.Parse(args[2]);
string? probe = args.Length > 3 ? args[3] : null;

using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(60) };
var deadline = Stopwatch.StartNew();
var latencies = new ConcurrentBag<double>();
long ok = 0, failed = 0;

async Task Worker()
{
    while (deadline.Elapsed.TotalSeconds < seconds)
    {
        var sw = Stopwatch.StartNew();
        try
        {
            using var resp = await http.GetAsync(url);
            if (resp.IsSuccessStatusCode) Interlocked.Increment(ref ok);
            else Interlocked.Increment(ref failed);
        }
        catch { Interlocked.Increment(ref failed); }
        latencies.Add(sw.Elapsed.TotalMilliseconds);
    }
}

async Task Probe()
{
    while (probe is not null && deadline.Elapsed.TotalSeconds < seconds)
    {
        var sw = Stopwatch.StartNew();
        try { await http.GetStringAsync(probe); } catch { }
        Console.WriteLine($"[{deadline.Elapsed.TotalSeconds,5:F1}s] probe {probe} = {sw.ElapsedMilliseconds} ms");
        await Task.Delay(500);
    }
}

var tasks = Enumerable.Range(0, concurrency).Select(_ => Task.Run(Worker)).Append(Probe());
await Task.WhenAll(tasks);

var sorted = latencies.OrderBy(x => x).ToArray();
double P(double q) => sorted.Length == 0 ? 0 : sorted[(int)Math.Min(sorted.Length - 1, q * sorted.Length)];
Console.WriteLine($"ok={ok} failed={failed} rps={ok / (double)seconds:F1} " +
                  $"p50={P(0.50):F0}ms p95={P(0.95):F0}ms p99={P(0.99):F0}ms max={sorted.LastOrDefault():F0}ms");
```

## Команды

**Подготовка (оба OS):**

```powershell
mkdir StarveLab; cd StarveLab
dotnet new web -n StarveApi -f net11.0
dotnet new console -n LoadGen -f net11.0
# вставить код; затем в отдельных терминалах:
dotnet run -c Release --project StarveApi          # терминал 1, запомнить PID
```

**Терминал 2 — счётчики:**

```powershell
dotnet-counters monitor -n StarveApi --counters System.Runtime,Microsoft.AspNetCore.Hosting
```

Смотри: `dotnet.thread_pool.thread.count`, `dotnet.thread_pool.queue.length`, `dotnet.thread_pool.work_item.count`, `http.server.active_requests`. ⚠️ На .NET 9+ `System.Runtime` публикуется как Meter с такими именами; старый dotnet-counters / старый runtime показывает EventCounter-имена `ThreadPool Thread Count`, `ThreadPool Queue Length`, `ThreadPool Completed Work Item Count` — смысл тот же.

**Терминал 3 — нагрузка:**

```powershell
# baseline: правильный async
dotnet run -c Release --project LoadGen -- http://localhost:5080/async 200 30 http://localhost:5080/health
# starvation через sync-over-async
dotnet run -c Release --project LoadGen -- http://localhost:5080/sync-over-async 200 30 http://localhost:5080/health
# starvation через Thread.Sleep
dotnet run -c Release --project LoadGen -- http://localhost:5080/sleep 200 30 http://localhost:5080/health
```

(Linux — те же команды в bash; кавычки не нужны.)

**Во время starvation-прогона (терминал 4):**

```powershell
curl.exe http://localhost:5080/tp                      # Linux: curl http://localhost:5080/tp
dotnet-stack report -n StarveApi > stacks.txt          # managed стеки всех потоков, без остановки процесса
dotnet-dump collect -n StarveApi -o starve.dmp         # Linux: -o ./starve.dmp
dotnet-trace collect -n StarveApi --duration 00:00:00:15 `
  --providers "Microsoft-Windows-DotNETRuntime:0x10000:4" -o tp.nettrace
# Linux: та же команда, перенос строки через \
```

**Анализ дампа:**

```text
dotnet-dump analyze starve.dmp
> threadpool                 # workers total/running/idle, длина очереди, CPU utilization
> clrstack -all              # стеки всех managed потоков (в старых SOS: ~*e !clrstack)
> parallelstacks             # (если есть в твоей версии; ⚠️) свёртка одинаковых стеков
> exit
```

## Ход эксперимента

1. **Baseline `/async`.** RPS ≈ concurrency / 0.2 c (порядок, не точная цифра), p99 чуть выше 200 мс, `/health` probe — единицы миллисекунд. `thread.count` в счётчиках невелик (порядка числа ядер) и стабилен, `queue.length` ≈ 0. Ключевой вывод: 200 одновременных запросов обслуживаются малым числом потоков, потому что во время `await Task.Delay` поток свободен.
2. **`/sync-over-async`.** Наблюдай в dotnet-counters: `thread.count` **растёт ступеньками**, `queue.length` > 0 и не уходит в ноль в начале прогона. Probe `/health` из LoadGen показывает сотни миллисекунд — секунды, хотя handler тривиален: его work item стоит в той же очереди. Со временем пул «догоняет» нагрузку (потоков становится примерно столько, сколько одновременно заблокировано), latency выравнивается — но ценой сотен потоков (стек ~1.5 МБ reserved каждый на Windows x64 по умолчанию, context switches).
3. **`/sleep`.** Сравни скорость роста `thread.count` со шагом 2. С .NET 6 пул распознаёт блокировку на `Task.Wait`/`GetResult` (cooperative blocking) и добавляет потоки быстрее; о `Thread.Sleep` он не знает, поэтому полагается только на starvation detection (gate thread, ⚠️ порядка 1–2 потоков в секунду — интервалы внутренние и версия-зависимы). Ожидание: `/sleep` деградирует сильнее и дольше.
4. **`stacks.txt` / `clrstack -all`.** Многие потоки со стеком вида:
   ```text
   System.Threading.ManualResetEventSlim.Wait(...)
   System.Threading.Tasks.Task.SpinThenBlockingWait(...)
   System.Threading.Tasks.Task.InternalWaitCore(...)
   System.Runtime.CompilerServices.TaskAwaiter.HandleNonSuccessAndDebuggerNotification(...)
   Program+<>c.<<Main>$>b__0_2()          <- наш handler
   Microsoft.AspNetCore.Http.RequestDelegateFactory...
   ```
   Для `/sleep` — `System.Threading.Thread.Sleep` вверху. Главная строка — **наш frame под блокирующим wait'ом**: она указывает, что чинить.
5. **`threadpool` в SOS.** Workers: running ≈ total, idle ≈ 0, очередь непустая — это определение starvation.
6. **Trace.** Открой `tp.nettrace` в PerfView (Events view) или Visual Studio. Найди события `ThreadPoolWorkerThreadAdjustment/Adjustment` — поле `Reason`: при этой нагрузке будут `Starvation` (и, для `Task.Wait`, ⚠️ отдельная причина cooperative blocking на новых runtime). Это прямое доказательство, что потоки добавлены «от голода», а не hill climbing'ом ради throughput.
7. **Починка.** Убери `/sync-over-async`, оставь только `/async` — повтори шаг 2 с тем же URL заменённым на `/async`: метрики как в baseline.

### Подробное задание (вариации)

- **A. Burst вместо плавной нагрузки:** `LoadGen ... 500 10` сразу после старта процесса (холодный пул). Starvation самый болезненный именно на холодном старте/после простоя — так выглядят инциденты «после деплоя первые минуты всё таймаутит».
- **B. Async-over-sync в библиотеке:** handler `async` вызывает метод, внутри которого `.Result` у `HttpClient.GetAsync`. Стек покажет блокировку глубже — потренируйся находить первый «свой» frame.
- **C. Пластырь:** раскомментируй `<ThreadPoolMinThreads>200</ThreadPoolMinThreads>` (или `ThreadPool.SetMinThreads` в коде / `System.Threading.ThreadPool.MinThreads` в `runtimeconfig.template.json`). Latency на `/sync-over-async` улучшится сразу, но ты заплатил потоками и памятью и спрятал баг. Запиши, когда это оправдано (legacy-библиотека без async API, временно, с метрикой).
- **D. Лимит параллелизма:** оберни блокирующий вызов в `SemaphoreSlim(16)` с `await WaitAsync()` — блокировка остаётся, но не съедает весь пул.

## Ожидаемый разбор

*Пример заполнения (без чисел — у тебя будут свои, зависят от ядер и версии):*

> **Наблюдение.** На `/async` пул держит мало потоков, `/health` отвечает мгновенно. На `/sync-over-async` в первые секунды `/health` отвечает на порядки медленнее, `queue.length` > 0, `thread.count` растёт ступеньками до сотни-другой; trace содержит `Adjustment` с `Reason=Starvation`. `/sleep` выходит из ямы медленнее.
> **Механизм.** Kestrel ставит обработку запроса в ThreadPool (global queue). Блокирующий handler занимает worker на всё время ожидания; когда все workers заняты, новые work items (включая `/health` и continuation'ы таймеров `Task.Delay`) ждут. Hill climbing не помогает — throughput не растёт от добавления потоков; спасает только starvation-ветка gate thread'а и (для `Task.Wait`) cooperative-blocking инжекция. Sync-over-async ещё и самоусиливается: continuation, который разблокировал бы `GetResult`, сам ждёт свободного worker'а.
> **Альтернативные объяснения.** CPU saturation (проверено: CPU низкий), лимиты Kestrel (`http.server.active_requests` ≈ concurrency, соединения принимаются), GC паузы (в счётчиках GC редкие).
> **Вывод для проекта.** Метрика `dotnet.thread_pool.queue.length` + рост `thread.count` при низком CPU = алерт на starvation. Фикс — async до конца; MinThreads — только как временная мера.

## Troubleshooting

- **Starvation не воспроизводится:** много ядер → высокий min. Подними concurrency (500–1000) или ограничь число процессоров, которое видит runtime: `$env:DOTNET_PROCESSOR_COUNT=2` (Linux: `export DOTNET_PROCESSOR_COUNT=2`) перед запуском API — min worker threads станет 2.
- **LoadGen сам тормозит / «connection refused»:** запусти LoadGen в Release, проверь порт 5080; на Windows возможны ephemeral port limits при очень высокой нагрузке — снижай concurrency.
- **`dotnet-counters` не видит процесс:** другой пользователь/контейнер; на Linux проверь `TMPDIR` (diagnostic IPC сокет `dotnet-diagnostic-*` в `/tmp`).
- **`dotnet-dump collect` на Linux падает с ptrace:** нужен тот же пользователь или `sudo`; в контейнере — `SYS_PTRACE`.

## Связи

- [[00 — Dashboard]]
- [[06 — Async Internals/00 — Async Internals]]
- [[08 — Performance Engineering/00 — Performance Engineering]]
- Темы: [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] · [[05 — Threading and Concurrency/Topics/work-stealing|Work Stealing]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]] · [[06 — Async Internals/Topics/configureawait|ConfigureAwait]] · [[06 — Async Internals/Topics/async-performance|Async Performance]] · [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]] · [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Performance Troubleshooting]]
- Глава: [[05 — Threading and Concurrency/00 — Threading and Concurrency]] · следующий шаг — [[11 — Practical Labs/15--profile-asp-net-core-api|15 — Profile ASP.NET Core API]]
- Прикладное: [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07 — Конвейеры, параллелизм и backpressure]] (ограничение параллелизма вместо блокировок)

## Критерии завершения

- [ ] Три прогона (`/async`, `/sync-over-async`, `/sleep`) с выводом LoadGen и скриншотом/копией dotnet-counters сохранены.
- [ ] В стеках найден собственный frame под `Task.Wait`/`Thread.Sleep`.
- [ ] В trace найдено `ThreadPoolWorkerThreadAdjustment` с причиной Starvation.
- [ ] Объяснено, почему `/health` тормозит, и почему MinThreads — не фикс.
- [ ] Блокирующие endpoints удалены после эксперимента.
