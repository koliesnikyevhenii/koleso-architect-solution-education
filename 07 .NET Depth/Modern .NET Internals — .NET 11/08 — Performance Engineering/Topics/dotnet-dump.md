---
title: "dotnet-dump"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# dotnet-dump

> [!summary] Коротко
> dotnet-dump снимает снимок памяти процесса и открывает его SOS-командами без нативного отладчика — на Windows, Linux (включая Alpine) и macOS. Это инструмент для **зависаний, deadlock-ов, starvation, крашей и утечек**, когда нужен ответ «что сейчас делает каждый поток и кто держит этот объект». Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Две роли: `collect` (через diagnostic IPC просит runtime запустить `createdump`) и `analyze` (REPL поверх ClrMD/SOS по файлу дампа). Плюс `ps`.

Типы дампа (`--type`, по умолчанию `Full`):

| Тип | Содержимое | Для чего |
|---|---|---|
| `Full` | вся память + образы модулей | всё, но огромный |
| `Heap` | потоки, стеки, исключения, **вся память кроме mapped images** | утечки, `dumpheap`, `gcroot` — обычно лучший выбор |
| `Mini` | модули, потоки, стеки, исключения | hang/deadlock: только стеки |
| `Triage` | как Mini, но **PII удалены** | можно отправить наружу |

## 2. Зачем это нужно

Trace показывает, где время тратилось **в течение** окна; дамп — **точное состояние** в момент: все стеки (`clrstack -all`), владельцы lock-ов (`syncblk`), очередь ThreadPool (`threadpoolqueue`), незавершённые async state machines (`dumpasync`), объекты на куче и их корни (`dumpheap -stat`, `gcroot`), последний OOM (`analyzeoom`), исключение, убившее процесс (`pe`). Для зависшего сервиса это часто единственный способ получить доказательство.

## 3. Как работает под капотом

- `collect` → IPC-команда `WriteDump` → runtime запускает **out-of-proc `createdump`** (рядом с `libcoreclr`), тот через `ptrace`/`process_vm_readv` (Linux) или `MiniDumpWriteDump` (Windows) приостанавливает процесс и пишет регионы памяти. Для `Heap` дампа runtime через DAC перечисляет нужные регионы (GC heap, стеки, структуры EE).
- Процесс **заморожен** на время записи: для Full/Heap дампа на многогигабайтной куче — секунды и больше. Чтение памяти может вызвать page-in и превысить memory limit контейнера → OOMKill.
- `analyze` загружает **DAC** (`libmscordaccore`/`mscordaccore.dll`) **той же версии runtime**, что в дампе (подтягивает с symbol server), и через ClrMD интерпретирует структуры: `MethodTable`, GC segments/regions, `Thread`, `SyncBlock`.
- Дамп при краше: `DOTNET_DbgEnableMiniDump=1`, `DOTNET_DbgMiniDumpType=1..4` (Mini, Heap, Triage, Full), `DOTNET_DbgMiniDumpName=/dumps/%e.%p.%t.dmp`, `DOTNET_CreateDumpDiagnostics=1`, `DOTNET_EnableCrashReport=1` (JSON-отчёт). Для OOMKilled (SIGKILL от ядра) runtime ничего не успеет — нужен триггер **до** лимита (dotnet-monitor rule по памяти).

## 4. История и сравнение платформ

- **.NET Framework:** ProcDump/Task Manager → WinDbg + SOS (`.loadby sos clr`); только Windows.
- **.NET Core 2.x Linux:** `createdump` + lldb + SOS — на Alpine lldb не работал.
- **.NET Core 3.0:** `dotnet-dump` — анализ без нативного отладчика (но без нативных кадров).
- **.NET 5:** macOS поддержка; **.NET 6+:** `Triage`, `--crashreport`, команды `parallelstacks`, `dumpasync` улучшен, `threadpoolqueue`, `timerinfo` (⚠️ точная версия появления каждой команды не проверена).
- **.NET 8–11:** форматы стабильны; ⚠️ можно ли анализировать Linux-дамп на Windows — зависит от версии тула (см. [Dumps FAQ](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/faq-dumps)); надёжнее анализировать на той же ОС.

## 5. Пример C# / IL

Классический deadlock + sync-over-async для разбора:

```csharp
static readonly object A = new(), B = new();

app.MapGet("/deadlock", () =>
{
    var t1 = Task.Run(() => { lock (A) { Thread.Sleep(100); lock (B) { } } });
    var t2 = Task.Run(() => { lock (B) { Thread.Sleep(100); lock (A) { } } });
    Task.WaitAll(t1, t2);                     // запрос висит навсегда
    return "never";
});
```

```bash
dotnet-dump collect -p <PID> --type Heap -o hang.dmp
dotnet-dump analyze hang.dmp -c "syncblk" -c "clrstack -all" -c "pstacks" -c "exit"
# интерактивно:
> threadpool            # загрузка, очередь, число потоков
> threadpoolqueue       # что стоит в очереди
> dumpasync     # висящие async-цепочки
> dumpheap -stat -min 85000   # крупные (LOH) объекты
> gcroot <addr>         # кто держит
> analyzeoom            # последний OutOfMemory
```

Ожидаемое наблюдение: `syncblk` покажет два `System.Object` с `MonitorHeld` > 1 и владельцев-потоков; в `clrstack` у каждого из них `Monitor.Enter` на объекте, который держит другой.

## 6. Схема

```mermaid
flowchart LR
    P["Процесс (замораживается)"] -->|IPC WriteDump| C["createdump (out-of-proc)"]
    C --> F[".dmp / core"]
    F --> A["dotnet-dump analyze"]
    A --> DAC["DAC той же версии runtime"]
    DAC --> S["SOS: clrstack, syncblk, dumpheap, gcroot, dumpasync"]
    F -. "или" .-> W["WinDbg / VS / lldb + SOS"]
```

## 7. Частые ошибки

- Full dump на pod с лимитом памяти и liveness probe → pod убит, дампа нет. Используй `Heap`/`Mini`, временно ослабь probe, или dotnet-monitor с egress.
- Дамп содержит секреты (connection strings, JWT, PII): хранить как sensitive-артефакт, удалять по политике; наружу — только `Triage`.
- Один дамп для утечки — нельзя отличить «большое» от «растущего». Нужны два с интервалом и сравнение `dumpheap -stat`.
- Нет `SYS_PTRACE`/seccomp запрещает `ptrace` в контейнере → `collect` падает.
- Разные `TMPDIR` у приложения и тула → таймаут.
- Ожидать нативные кадры — для них нужен lldb/WinDbg.

## 8. Применение в проектах

- **ASP.NET Core:** «всё висит» → `Mini`/`Heap` дамп → `pstacks`: сотни потоков в `Task.Wait`/`.Result` = sync-over-async starvation; потоки в `SemaphoreSlim.Wait` = исчерпанный пул (DbContext pool, HttpClient max connections).
- **Микросервисы:** `DOTNET_DbgEnableMiniDump` + volume для дампов в каждом deployment; `dotnet-monitor` collection rule «ThreadPool queue > N 30 s → dump» и egress в blob storage с RBAC.
- **Umbraco:** зависания back-office при publish/sort большой ветки — `syncblk` и `clrstack` покажут lock-и кэша/scope-ов; рост памяти — `dumpheap -stat` часто указывает на content cache, Examine/Lucene buffers, `IMemoryCache` без size limit.

> [!tip] Архитектору
> Политика дампов (кто снимает, где хранятся, сколько живут, кто имеет доступ, как маскируются PII) — часть security/compliance-архитектуры, а не только ops. Зафиксируй её в ADR вместе с diagnostic-доступом к k8s.

## 9. Практическое задание

1. Добавь `/deadlock` и `/starve` к сервису из [[08 — Performance Engineering/Topics/production-performance-troubleshooting|runbook]].
2. Вызови `/deadlock`, сними `dotnet-dump collect --type Mini`, найди цикл через `syncblk` + `clrstack -all`.
3. Нагрузи `/starve`, сними `Heap` дамп: `threadpool`, `threadpoolqueue`, `pstacks` — посчитай потоки в `Task.Result`.
4. Включи `DOTNET_DbgEnableMiniDump=1`, `DOTNET_DbgMiniDumpType=2`, брось unhandled exception в фоне → открой дамп, `pe -lines`.
5. Сравни размеры Full / Heap / Mini / Triage на одном процессе и время заморозки.

## 10. Senior/Lead вопросы

- Какой тип дампа для deadlock, для утечки, для отправки вендору — и почему?
- Почему для анализа нужен DAC точной версии runtime?
- Как получить дамп при OOMKilled?
- Как `dumpasync` помогает, если в `clrstack` нет висящих потоков?

## 11. Официальные источники

- [dotnet-dump](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump) (проверено 2026-12-18)
- [Collect dumps on crash](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/collect-dumps-crash) · [Dumps FAQ](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/faq-dumps)
- [Debug a deadlock](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-deadlock) · [BOTR: xplat minidump generation](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/xplat-minidump-generation.md)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]] · [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]]
- [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]] · [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]]
- [[11 — Practical Labs/06--diagnose-memory-leak]] · [[11 — Practical Labs/10--threadpool-starvation]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Нашёл deadlock и starvation по дампу без исходников под рукой.
- [ ] Знаю 10 базовых SOS-команд и что они отвечают.
- [ ] Настроил дамп-при-краше в контейнере.
- [ ] Сформулировал политику хранения дампов.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
