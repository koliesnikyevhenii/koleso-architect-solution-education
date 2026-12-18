---
title: "Server GC vs Workstation GC"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Server GC vs Workstation GC

> [!summary] Коротко
> **Workstation**: одна куча, GC выполняется на потоке, который его вызвал; мало памяти, меньше throughput. **Server**: куча и выделенный GC-поток **на каждый доступный CPU**, большие бюджеты, параллельные сборки; максимум throughput ценой памяти. С .NET 9 Server GC по умолчанию работает с **DATAS**, который начинает с одной кучи. В Kubernetes выбор режима и число heap'ов определяются **CPU limit** и **memory limit** пода. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

| | Workstation | Server (classic) | Server + DATAS (.NET 9+ default) |
|---|---|---|---|
| Кучи | 1 | = число CPU процесса | 1 → растёт/сжимается по нагрузке |
| Кто выполняет GC | поток-триггер (normal priority) | выделенные GC-потоки, `THREAD_PRIORITY_HIGHEST`, affinitized | то же, число активных = числу heap'ов |
| Бюджет gen0 | маленький (≈ L3) | большой на каждый heap | ограничен функцией от live data |
| Background GC | да (по умолчанию) | да, BGC-поток на heap | да |
| Цель | память, UI-отзывчивость | throughput | throughput в пределах размера приложения |

**Настройки** (только при старте процесса):
- `<ServerGarbageCollection>true</ServerGarbageCollection>` / `System.GC.Server` / `DOTNET_gcServer=1`;
- `<ConcurrentGarbageCollection>` / `System.GC.Concurrent` / `DOTNET_gcConcurrent` — background GC;
- `System.GC.HeapCount` / `DOTNET_GCHeapCount` (hex!) — фиксирует число heap'ов **и выключает DATAS**;
- `System.GC.NoAffinitize`, `System.GC.HeapAffinitizeMask`, `System.GC.HeapAffinitizeRanges`, `System.GC.CpuGroup`.

**Дефолты**: console/worker — Workstation; проекты на `Microsoft.NET.Sdk.Web` (ASP.NET Core) — `ServerGarbageCollection=true`. На машине/в контейнере с **одним** CPU Server GC не используется — runtime работает как Workstation.

## 2. Зачем это нужно

Это самый частый «GC-вопрос» архитектора в контейнерах:
- 30 подов по 1 ГБ на 64-ядерной ноде без CPU limit: каждый под с classic Server GC создаёт **64 heap'а** и 64 GC-потока, gen0-бюджеты на каждый → память улетает в лимит, OOMKilled, GC-потоки конкурируют за CPU.
- И наоборот: Workstation на 16-ядерном поде с 10k RPS — один поток делает всю сборку, throughput и p99 страдают.

## 3. Как работает под капотом

**Число CPU в контейнере.** `Environment.ProcessorCount` (и число heap'ов Server GC) учитывает cgroup **CPU quota** (`limits.cpu`), округляя вверх (limit 1.5 → 2), а также affinity (`cpuset`). **`requests.cpu` не учитывается** — под без limits видит все ядра ноды. Явная подмена: `DOTNET_PROCESSOR_COUNT` (.NET 6+).

**Память в контейнере.** Runtime читает cgroup v1/v2 memory limit и считает его «физической памятью»:
- `GCHeapHardLimit` по умолчанию = **max(20 МБ, 75% лимита)** (через `GCHeapHardLimitPercent`, default 75 в контейнере);
- `memory load` (для `GCHighMemPercent`, по умолчанию 90%) считается от лимита;
- превышение hard limit → GC агрессивнее сжимает, затем `OutOfMemoryException` **внутри** процесса — до того, как ядро убьёт под. Оставшиеся 25% — для native: стеки потоков, JIT-код, native-библиотеки, `NativeMemory`, mmap.
- .NET 8+: `GC.RefreshMemoryLimit()` — перечитать лимит (для in-place resize пода, k8s 1.27+ feature `InPlacePodVerticalScaling`); можно предварительно поменять `GCHeapHardLimit` через `AppContext.SetData`.
- .NET 11: исправлено чтение cgroup v2 memory limit, заданного на корне иерархии (reliability fix в release notes).

**Server GC mark/compact** идут параллельно — по потоку на heap, с балансировкой. Аллоцирующий поток привязан к «своему» heap'у (по CPU), при перекосе аллокации балансируются между heap'ами.

**Affinity**: по умолчанию GC-потоки Server GC жёстко привязаны к CPU. Если на одной VM несколько Server-GC процессов (несколько контейнеров без cpuset), разумно `GCNoAffinitize=true` + `GCHeapCount` (или DATAS).

## 4. История и сравнение платформ

- **.NET Framework**: ASP.NET на IIS — Server GC по умолчанию; «concurrent» для workstation; Server background GC — с 4.5.
- **.NET Core 3.0**: поддержка cgroup limits, `GCHeapHardLimit`, 75%-правило, `ProcessorCount` по CPU quota; Docker-образы стали «безопасными по умолчанию».
- **.NET 5**: per-object-heap hard limits; **.NET 6**: `DOTNET_PROCESSOR_COUNT`, `DOTNET_` префикс.
- **.NET 7**: GC по умолчанию использует все CPU groups на Windows 11/Server 2022.
- **.NET 8**: DATAS opt-in, `GC.RefreshMemoryLimit`.
- **.NET 9**: DATAS по умолчанию для Server GC.
- **.NET 11**: runtime стартует на машинах с > 1024 CPU (GC при этом оставляет лимит 1024 heap'а); исправлен GC на Windows с несколькими CPU groups.

## 5. Пример C# / IL

```csharp
// Program.cs — минимальный API, выводит реальную GC-конфигурацию
using System.Runtime;
var app = WebApplication.Create(args);
app.MapGet("/gc", () =>
{
    var cfg = GC.GetConfigurationVariables();
    var mi = GC.GetGCMemoryInfo();
    return new
    {
        GCSettings.IsServerGC,
        Environment.ProcessorCount,
        HeapCount = cfg.GetValueOrDefault("HeapCount"),
        Datas = cfg.GetValueOrDefault("GCDynamicAdaptationMode"),   // ⚠️ имя ключа сверь в выводе
        HardLimit = cfg.GetValueOrDefault("GCHeapHardLimit"),
        mi.TotalAvailableMemoryBytes,
        mi.HeapSizeBytes,
        mi.TotalCommittedBytes
    };
});
app.Run();
```

Kubernetes-манифест с осознанным выбором:

```yaml
resources:
  requests: { cpu: "1",   memory: "512Mi" }
  limits:   { cpu: "2",   memory: "1Gi" }      # ProcessorCount = 2, hard limit ≈ 768 MiB
env:
  - name: DOTNET_GCHeapHardLimitPercent        # hex! 0x46 = 70%
    value: "0x46"
  # - name: DOTNET_gcServer                     # 0 = Workstation для маленьких подов
  #   value: "0"
```

## 6. Схема

```mermaid
flowchart TB
    subgraph Node["k8s node: 64 cores"]
        subgraph PodA["Pod A: no CPU limit, 1Gi"]
            A1["ProcessorCount = 64"] --> A2["Classic Server GC:<br/>64 heaps, 64 GC threads"]
            A2 --> A3["⚠️ память и CPU-конкуренция"]
        end
        subgraph PodB["Pod B: limit 2 CPU, 1Gi"]
            B1["ProcessorCount = 2"] --> B2["Server GC + DATAS:<br/>1..2 heaps"]
            B2 --> B3["HardLimit ≈ 768Mi<br/>OOM внутри процесса, а не OOMKilled"]
        end
    end
```

## 7. Частые ошибки

- Нет `limits.cpu` → Server GC видит все ядра ноды. Либо ставь CPU limit, либо `DOTNET_PROCESSOR_COUNT`/`GCHeapCount`, либо полагайся на DATAS (.NET 9+), понимая, что он может вырасти до числа ядер.
- Задавать `DOTNET_GCHeapCount=16`, думая что это десятичное — это hex, т.е. 22 heap'а. И это **выключает DATAS**.
- Ставить memory limit впритык к «размеру кучи из Grafana» — забываешь 25% на native; OOMKilled при `heap < limit`.
- Переключать на Workstation «чтобы меньше памяти» на многоядерном поде — с .NET 9 сначала проверь Server+DATAS.
- Включать `gcServer` для CLI-инструментов и маленьких воркеров — лишние потоки и память.

## 8. Применение в проектах

- **ASP.NET Core API (≥ 2 CPU)**: Server GC + DATAS (дефолт .NET 9+), CPU limit задан, memory limit = пик heap × ~1.3–1.5 + native.
- **Маленькие воркеры/sidecar (≤ 1 CPU, ≤ 256 МБ)**: Workstation (`<ServerGarbageCollection>false</ServerGarbageCollection>`), возможно `GCConserveMemory`.
- **Много сервисов на одной VM (Umbraco + воркеры на одном IIS/App Service plan)**: Server GC на каждом с affinity даёт конкуренцию; используй DATAS или `GCNoAffinitize` + `GCHeapCount`.
- **Azure App Service / AWS ECS**: limits задаются планом/таск-дефиницией — сверь, что runtime видит (эндпоинт `/gc` выше полезно держать за auth в diagnostics).

> [!tip] Архитектору
> Зафиксируй в шаблоне Helm-чарта/ADR: CPU limit, memory limit, режим GC, `HeapHardLimitPercent`. Это контракт между командой сервиса и платформой; без него каждый инцидент OOM начинается с археологии.

## 9. Практическое задание

1. Docker: `docker run --cpus=2 --memory=1g` и `docker run --memory=1g` (без CPU limit) с API выше; сравни `/gc` (ProcessorCount, HeapCount, HardLimit).
2. Нагрузи оба `bombardier -c 100 -d 60s http://localhost:8080/work` (endpoint с аллокациями); `dotnet-counters monitor -n App System.Runtime` — сравни working set, `dotnet.gc.pause.time`, RPS.
3. Повтори с `DOTNET_gcServer=0` и с `DOTNET_GCDynamicAdaptationMode=0` (classic Server). Таблица: режим × RSS × RPS × p99.
4. Сделай вывод для своего сервиса и оформи как мини-ADR.

См. [[11 — Practical Labs/07--server-vs-workstation-gc|Лаба 07 — Server vs Workstation GC]].

## 10. Senior/Lead вопросы

- Сколько heap'ов создаст Server GC в поде с `requests.cpu=1` и без limits на 32-ядерной ноде? Как это исправить тремя способами?
- Как runtime определяет hard limit в контейнере и почему под может быть OOMKilled при heap ниже лимита?
- Когда Workstation GC лучше Server GC на сервере?
- Почему `GCHeapCount` выключает DATAS и когда это оправдано?

## 11. Официальные источники

- [Workstation and server garbage collection](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/workstation-server-gc)
- [GC config settings (heap count, affinity, hard limit, DATAS)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Preparing for the .NET 10 GC (DATAS) — Maoni Stephens](https://devblogs.microsoft.com/dotnet/preparing-for-dotnet-10-gc/)
- [What's new in .NET 11 runtime (>1024 CPUs, cgroup v2 fix)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Running .NET in containers — resource limits](https://learn.microsoft.com/en-us/dotnet/core/docker/introduction)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]] · [[03 — Garbage Collector/Topics/background-gc|Background GC]]
- [[11 — Practical Labs/07--server-vs-workstation-gc|Лаба 07]] · [[11 — Practical Labs/15--profile-asp-net-core-api|Лаба 15 — Profile ASP.NET Core API]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю различия режимов и дефолты (console vs Web SDK).
- [ ] Знаю, как CPU/memory limits превращаются в heap count и hard limit.
- [ ] Провёл эксперимент в Docker с/без CPU limit.
- [ ] Написал мини-ADR по GC для своего сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
