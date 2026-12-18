---
title: "Production Performance Troubleshooting"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Production Performance Troubleshooting

> [!summary] Коротко
> Production Performance Troubleshooting — итоговая тема главы [[08 — Performance Engineering/00 — Performance Engineering]]: **runbook «симптом → инструмент → команда → на что смотреть»**. Порядок всегда один: метрики (дёшево, постоянно) → trace (минуты, умеренная цена) → dump (секунды паузы, тяжёлый артефакт, секреты). Сначала сузить класс проблемы, потом доказать механизм, потом чинить и сравнить «до/после» тем же измерением.

## 1. Что это такое

Дисциплина диагностики **работающей** системы без отладчика в IDE и почти без права на перезапуск. Вход: жалоба/алерт (p99 latency вырос, CPU 100 %, OOMKilled, pod «висит»). Выход: подтверждённая причина (конкретный стек, тип объекта, lock, внешняя зависимость) и измеримый эффект фикса.

Контракт инструментов (то, на что можно опираться): **diagnostic port** (IPC: Unix domain socket `dotnet-diagnostic-{pid}-…-socket` в `$TMPDIR` / named pipe `dotnet-diagnostic-{pid}` на Windows), через который `dotnet-counters`, `dotnet-trace`, `dotnet-gcdump`, `dotnet-dump`, `dotnet-stack` и `dotnet-monitor` говорят с runtime. Всё, что «внутри» — формат событий, конкретные события GC — implementation detail, но стабильный на практике.

## 2. Зачем это нужно

Для архитектора это не «умение пользоваться тулом», а **требование к платформе**: если в контейнере нет доступа к diagnostic port, нет `dotnet-monitor`, дампы не пишутся при краше и нет OTel-метрик runtime — инцидент превращается в гадание. Типичные production-симптомы, которые объясняет эта модель:
- p99 растёт при **низком** CPU → ThreadPool starvation (sync-over-async), lock contention, медленная зависимость, исчерпание пула соединений.
- CPU 100 % → горячий цикл, regex backtracking, сериализация, GC (% time in GC), spin-wait.
- Рост памяти → утечка ссылок (static cache, события, `IMemoryCache` без лимита), фрагментация LOH, native leak.
- Pod перезапускается → OOMKilled (GC heap hard limit vs cgroup), crash (unhandled exception, StackOverflow).

## 3. Как работает под капотом

```text
Runtime (CoreCLR) ── EventPipe ──► сессии (circular buffer, по умолчанию 256 MB в dotnet-trace)
   │                     ▲
   │ diagnostic IPC ─────┘  команды: StartSession, CollectDump, AttachProfiler, ProcessInfo
   ├─ Meters (System.Runtime, Microsoft.AspNetCore.*) ─► dotnet-counters / OTel exporter
   └─ createdump (out-of-proc) ─► core/minidump ─► dotnet-dump analyze / WinDbg+SOS
```

- **Метрики** (.NET 9+: Meter `System.Runtime` — `dotnet.gc.pause.time`, `dotnet.thread_pool.queue.length`, `dotnet.monitor.lock_contentions`, `dotnet.process.cpu.time`…) агрегируются в процессе, стоимость ≈ 0.
- **Trace** включает провайдеры EventPipe; стоимость зависит от keywords: `gc-collect` почти бесплатен, `gc-verbose` (allocation sampling) и sampler стеков (~1 kHz) — заметны (единицы %).
- **gcdump** вызывает **blocking gen2 GC** с heap walk — пауза пропорциональна живой куче.
- **dump** — `createdump` замораживает процесс на время записи (full dump = весь RSS на диск).

## 4. История и сравнение платформ

- **.NET Framework:** ETW + PerfView/WPR, perfmon counters, ProcDump, WinDbg + SOS. Только Windows, нужен admin.
- **.NET Core 3.0:** EventPipe + diagnostic IPC + первые `dotnet-counters/trace/dump` — кросс-платформенно и без root (тот же пользователь).
- **.NET 5:** `DOTNET_DiagnosticPorts` (подключение с старта, режим listen/connect); **.NET 6–8:** `dotnet-monitor` GA, collection rules (триггеры), `DOTNET_EnableDiagnostics_IPC/_Debugger/_Profiler` (.NET 8) для точечного отключения.
- **.NET 9:** runtime-метрики переехали на Meter `System.Runtime` с OTel-именами; `dotnet-counters` для приложений ≤ 8 показывает старые EventCounters.
- **.NET 10:** `dnx dotnet-counters …` — запуск тулов без установки; `dotnet-trace collect-linux` (perf_events + user_events, kernel ≥ 6.4, root) — нативные кадры и kernel-события; профиль по умолчанию `dotnet-common` + `dotnet-sampled-thread-time` вместо старого `cpu-sampling`.
- **.NET 11:** `--buffering-mode Block` в `dotnet-trace` требует runtime 11+ (без потерь событий ценой замедления). ⚠️ прочие изменения тулинга .NET 11 проверить в release notes.

## 5. Пример C# / IL

Мини-сервис с тремя «поломками» для тренировки runbook:

```csharp
var app = WebApplication.CreateBuilder(args).Build();
var leak = new List<byte[]>();                    // static-like root

app.MapGet("/starve", () =>                         // sync-over-async → starvation
{
    Thread.Sleep(10);
    return Task.Delay(200).Result;                  // блокирует worker thread
});
app.MapGet("/cpu", () =>                            // CPU hot path
{
    var s = 0L; for (var i = 0; i < 50_000_000; i++) s += i % 7; return s;
});
app.MapGet("/leak", () => { leak.Add(new byte[100_000]); return leak.Count; }); // LOH growth
app.Run();
```

Нагрузка: `bombardier -c 200 -d 60s http://localhost:5000/starve` (или `k6`). Ожидаемое наблюдение: `/starve` — CPU низкий, `dotnet.thread_pool.queue.length` растёт, `thread.count` медленно ползёт вверх (starvation injection добавляет потоки порциями, а не сразу); `/cpu` — `cpu.time` user ↑, стеки в trace; `/leak` — `gc.last_collection.heap.size{loh}` монотонно растёт, gen2 не помогает.

## 6. Схема

```mermaid
flowchart TD
    S[Алерт / жалоба] --> M["dotnet-counters / OTel dashboard<br/>CPU, GC, ThreadPool, RPS, p99"]
    M -->|CPU высокий| T1["dotnet-trace collect<br/>(sampled thread time) → flame graph"]
    M -->|CPU низкий, latency высокий| T2["dotnet-stack report / dotnet-dump<br/>clrstack -all, threadpool, syncblk"]
    M -->|память растёт| G["dotnet-gcdump ×2 → diff<br/>или dump: dumpheap -stat, gcroot"]
    M -->|% time in GC высокий| T3["dotnet-trace --profile gc-verbose<br/>allocation sampling"]
    M -->|краш / OOMKilled| D["DOTNET_DbgEnableMiniDump=1<br/>+ GCHeapHardLimit / limits"]
    T1 & T2 & G & T3 & D --> F[Гипотеза → фикс → тот же замер до/после]
```

## 7. Частые ошибки

- Снимать full dump «первым делом» с pod-а под нагрузкой: заморозка на секунды → liveness probe убивает pod → артефакт потерян, а пользователи получили 5xx.
- Смотреть только средние: проблема в p99/p999 и в хвосте очереди ThreadPool.
- `dotnet-trace` с профилем `cpu-sampling` из старых статей: в 10.x его нет у `collect`; и sampler EventPipe семплирует **все** managed-потоки, включая ждущие — «время на стеке» ≠ CPU.
- Ни у кого нет доступа к diagnostic socket в контейнере (другой `TMPDIR`, read-only fs, `DOTNET_EnableDiagnostics=0` из hardening-гайда).
- Дампы прод-процесса уходят в тикет/Slack: в них connection strings, токены, PII.
- Фикс без повторного измерения той же метрикой — «стало лучше» без доказательства.

## 8. Применение в проектах

- **ASP.NET Core:** базовый дашборд = `http.server.request.duration` (p50/p95/p99 по route), `http.server.active_requests`, `kestrel.queued_connections`, `dotnet.thread_pool.queue.length`, `dotnet.gc.pause.time`, `dotnet.process.cpu.time`. Алерт на очередь ThreadPool > 0 устойчиво — ранний индикатор starvation. Связь с логикой отказов — [[13 — Observability и OpenTelemetry для отказов]], общие сигналы — [[Observability]].
- **Микросервисы / Kubernetes:** `dotnet-monitor` как sidecar с общим `emptyDir` для diagnostic socket (`DOTNET_DiagnosticPorts=/diag/port.sock`), collection rules «CPU > 80 % 1 мин → trace 30 s», «ThreadPool queue > 100 → dump»; `DOTNET_DbgEnableMiniDump=1`, `DOTNET_DbgMiniDumpType=2`/`4`, `DOTNET_DbgMiniDumpName=/dumps/%e.%p.dmp` на volume. Memory limit ↔ GC: Server GC по умолчанию в ASP.NET Core, с .NET 9 DATAS по умолчанию; heap hard limit = 75 % лимита контейнера.
- **Umbraco:** частые находки — published cache / HybridCache (Umbraco 15+) и Examine/Lucene индексы в памяти, синхронные вызовы в `INotificationHandler`, тяжёлые `Descendants()` по дереву в Razor-вьюхах, фоновые задачи (`IRecurringBackgroundJob`) конкурируют с запросами. Сначала counters на back-office операции (publish, rebuild index), потом trace.
- Чеклист масштаба 1M пользователей — [[dotnet-performance-tips-1m-users]].

> [!tip] Архитектору
> Diagnosability закладывается в дизайн: доступ к diagnostic port, sidecar `dotnet-monitor`, дампы на persistent volume с политикой доступа, runtime-метрики в OTel и runbook в репо. Это нефункциональное требование уровня ADR, а не «потом разберёмся».

## 9. Практическое задание

1. Запусти сервис из §5 в Release: `dotnet run -c Release`. Узнай PID: `dotnet-counters ps`.
2. `dotnet-counters monitor -p <PID> --counters System.Runtime,Microsoft.AspNetCore.Hosting,Microsoft.AspNetCore.Server.Kestrel` — дай нагрузку на `/starve`; запиши `thread_pool.queue.length`, `thread.count`, CPU.
3. `dotnet-stack report -p <PID>` и `dotnet-dump collect -p <PID>` → `dotnet-dump analyze <file>` → `threadpool`, `clrstack -all`, `pstacks` — найди `Task.Result` / `Thread.Sleep`.
4. Нагрузка на `/cpu`: `dotnet-trace collect -p <PID> --duration 00:00:00:20` → открой в PerfView/VS или `--format Speedscope` → speedscope.app; найди цикл. `dotnet-trace report <file> topN -n 10`.
5. `/leak`: `dotnet-gcdump collect -p <PID>` дважды с паузой 60 s → `dotnet-gcdump report` / diff в PerfView: `List<byte[]>` и корень.
6. Оформи runbook (markdown в репо проекта): симптом → команда → критерий → эскалация. Сохрани версии SDK/runtime/тулов (`dotnet --info`, `dotnet-trace --version`).

## 10. Senior/Lead вопросы

- Latency x5, CPU 15 %: в каком порядке и какими командами ты сузишь причину за 10 минут?
- Чем `dotnet-gcdump` отличается от full dump по стоимости, содержимому и риску утечки данных?
- Как получить дамп при OOMKilled, если процесс убивает ядро, а не runtime?
- Почему алерт на `dotnet.thread_pool.queue.length` полезнее алерта на `thread.count`?
- Как дать разработчикам диагностику в prod без shell-доступа в pod?

## 11. Официальные источники

- [Diagnostics overview — learn.microsoft.com](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/)
- [dotnet-trace](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-trace), [dotnet-counters](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-counters) (проверено 2026-12-18)
- [Debug ThreadPool starvation](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-threadpool-starvation)
- [dotnet-monitor](https://github.com/dotnet/dotnet-monitor) · [Collect dumps on crash](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/collect-dumps-crash)
- [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/opentelemetry|OpenTelemetry]]
- [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]]
- [[11 — Practical Labs/06--diagnose-memory-leak]] · [[11 — Practical Labs/10--threadpool-starvation]] · [[11 — Practical Labs/15--profile-asp-net-core-api]]
- [[Observability]] · [[13 — Observability и OpenTelemetry для отказов]] · [[dotnet-performance-tips-1m-users]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу по памяти воспроизвести дерево решений «симптом → инструмент».
- [ ] Диагностировал три поломки из §5 и сохранил артефакты + выводы.
- [ ] Знаю стоимость и риски каждого инструмента в prod (пауза, overhead, секреты).
- [ ] Написал runbook для своего сервиса и согласовал доступ к диагностике в k8s.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
