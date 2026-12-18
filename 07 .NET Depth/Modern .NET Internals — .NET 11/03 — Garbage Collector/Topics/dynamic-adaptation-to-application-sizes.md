---
title: "Dynamic Adaptation to Application Sizes"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Dynamic Adaptation to Application Sizes (DATAS)

> [!summary] Коротко
> DATAS — режим **Server GC**, при котором размер кучи пропорционален **долгоживущим данным** (LDS), а не числу ядер: стартует с **одного heap**, добавляет/убирает heap'ы по нагрузке, ограничивает бюджет gen0 функцией от LDS и держит цену GC около **2% throughput (TCP)**. Opt-in в .NET 8, **включён по умолчанию с .NET 9** (значит, на LTS .NET 10 и на .NET 11 — тоже). Для Kubernetes это главное изменение GC за годы. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

Классический Server GC оптимизирует throughput и считает процесс «хозяином машины»: heap на каждое ядро, большие бюджеты, неохотно отдаёт память. На 48 ядрах тот же сервис занимает в разы больше памяти, чем на 8.

DATAS (по документации Microsoft):
- задаёт **верхнюю границу** бюджета gen0 по размеру долгоживущих данных (**BCD** — Budget Computed via DATAS);
- задаёт **фактический** бюджет по throughput-цене;
- **меняет число heap'ов**: от 1 (как Workstation) до числа ядер (как Server);
- при необходимости делает full compacting GC, чтобы удерживать фрагментацию.

На бенчмарках TechEmpower (48 ядер, Linux) — working set −80%+ при −2…3% максимального RPS. Gen0/gen1 сборок заметно больше — это ожидаемо.

## 2. Зачем это нужно

- **Bursty нагрузка**: днём пик, ночью простой. Classic Server GC не отдаёт память ночью; DATAS — отдаёт, и HPA/bin-packing подов работает.
- **Capacity planning**: размер кучи предсказуем и почти не зависит от размера ноды → memory requests/limits можно ставить по LDS.
- **Плотность**: больше подов на ноду.

## 3. Как работает под капотом

**TCP (Throughput Cost Percentage)** — оценка доли времени, которое приложение теряет на GC: паузы + ожидание аллоцирующих потоков (когда heap'ов мало, потоки ждут). Цель по умолчанию **2%** (`System.GC.DTargetTCP` / `DOTNET_GCDTargetTCP`, .NET 9+). Если TCP выше цели — DATAS добавляет heap'ы (больше параллелизма, больше бюджет); если ниже и памяти тратится много — убирает.

**Бюджет gen0 (BCD)**. Множитель:

$$ m = \frac{20 - \text{conserve\_memory}}{\sqrt{\text{LDS}_{MB}}} $$

`conserve_memory` = `GCConserveMemory`, для DATAS по умолчанию **5**; `m` ограничен [0.1, 10]. Бюджет gen0 = `m × LDS`. Пример: LDS = 1 ГБ → m = 15/√1000 ≈ 0.474 → суммарный gen0 budget ≈ 474 МБ. LDS = 1 МБ → m = 15 → клэмп до 10 → 10 МБ.

**Тонкие настройки (.NET 10+)**:
- `System.GC.DGen0GrowthPercent` / `DOTNET_GCDGen0GrowthPercent` — множитель к `m` в процентах (200 = ×2);
- `System.GC.DGen0GrowthMaxFactor` / `...MinFactor` — границы клэмпа в промилле (20000 = 20; 300 = 0.3).

**Наблюдение**: событие `SizeAdaptationTuning` (поля `TotalSOHStableSize` = LDS, `TcpToConsider` = TCP) приходит раз в несколько GC; в PerfView — как `GC/DynamicTraceEvent`. Приближения: «% Pause Time» ≈ TCP, «Gen0 Alloc (MB)» ≈ бюджет.

**Включение/выключение**:

| Где | Настройка |
|---|---|
| csproj | `<GarbageCollectionAdaptationMode>0</GarbageCollectionAdaptationMode>` (0 — выкл, 1 — вкл) |
| runtimeconfig | `"System.GC.DynamicAdaptationMode": 0` |
| env | `DOTNET_GCDynamicAdaptationMode=0` |

DATAS действует только при Server GC. **Явный `GCHeapCount` выключает DATAS.**

## 4. История и сравнение платформ

- **.NET 8**: DATAS opt-in, первая реализация «в основном функциональна».
- **.NET 9**: по умолчанию для Server GC; основная доводка: TCP-модель, `GCDTargetTCP`.
- **.NET 10 (LTS)**: knobs `GCDGen0Growth*`, decommit свободных UOH-регионов по возрасту; многие команды впервые получают DATAS именно при переходе с .NET 8 LTS на .NET 10 LTS — это **поведенческое изменение при апгрейде**.
- **.NET 11**: новых публичных DATAS-настроек в release notes нет ⚠️ (проверено по «What's new in .NET 11 runtime» на 2026-12-18).
- **JVM**: аналог идеи — G1 `-XX:MaxGCPauseMillis` + uncommit, ZGC `ZUncommit`; у Go — `GOMEMLIMIT`.

## 5. Пример C# / IL

```xml
<!-- Сравнение режимов: собери три варианта -->
<PropertyGroup>
  <ServerGarbageCollection>true</ServerGarbageCollection>
  <!-- A: DATAS (дефолт .NET 9+) -->
  <!-- B: classic Server: -->
  <!-- <GarbageCollectionAdaptationMode>0</GarbageCollectionAdaptationMode> -->
</PropertyGroup>
```

```csharp
// Bursty-нагрузка: 30 с пик, 30 с тишина; смотрим heap и число heap'ов
var cache = new List<byte[]>();
for (int cycle = 0; cycle < 6; cycle++)
{
    var until = DateTime.UtcNow.AddSeconds(30);
    if (cycle % 2 == 0)
        Parallel.For(0, Environment.ProcessorCount, _ =>
        {
            while (DateTime.UtcNow < until) { var tmp = new byte[4096]; tmp[0] = 1; }
        });
    else Thread.Sleep(30_000);

    var mi = GC.GetGCMemoryInfo();
    Console.WriteLine($"{(cycle % 2 == 0 ? "PEAK" : "IDLE")}: heap={mi.HeapSizeBytes / 1_048_576} MB " +
                      $"committed={mi.TotalCommittedBytes / 1_048_576} MB " +
                      $"heaps={GC.GetConfigurationVariables().GetValueOrDefault("HeapCount")}");  // ⚠️ отражает max, не текущее
}
```

Текущее число heap'ов надёжнее брать из trace (`SizeAdaptationTuning`/GCStats «Heaps»), а не из конфигурации.

## 6. Схема

```mermaid
flowchart TB
    A["GC завершён"] --> B["Оценить LDS<br/>(TotalSOHStableSize)"]
    B --> C["BCD = m(LDS) × LDS<br/>m = (20 − conserve)/√LDS, clamp [0.1;10]"]
    A --> D["Оценить TCP<br/>(паузы + ожидание аллокаций)"]
    D --> E{"TCP vs target 2%"}
    E -- "выше" --> F["+ heaps / больше budget"]
    E -- "ниже" --> G["− heaps / меньше budget"]
    C --> H["gen0 budget ≤ BCD"]
    F --> H
    G --> H
    H --> I["Следующий GC"]
```

## 7. Частые ошибки

- Апгрейд .NET 8 → 10 и «внезапно» больше gen0 GC и чуть ниже пиковый RPS — это DATAS, а не регрессия кода. Решение — измерить и, при необходимости, тюнить, а не откатываться вслепую.
- Оставить старый `DOTNET_GCHeapCount` из эпохи .NET 6 — тихо выключает DATAS.
- Ожидать, что DATAS «экономит X%» всегда — экономия зависит от того, насколько classic Server раздувал кучу (много ядер → большой эффект; 2 ядра → малый).
- **Когда DATAS выключать** (по Maoni Stephens): освободившаяся память никому не нужна (выделенная VM); критичен startup (DATAS начинает с 1 heap); недопустима даже малая потеря throughput (сначала попробуй `GCDTargetTCP=1`); нагрузка в основном из gen2 GC (большие временные объекты).

## 8. Применение в проектах

- **Kubernetes**: с DATAS memory request ≈ стабильный heap после прогрева × 1.2 + native; limit — пиковое + запас. HPA по CPU/RPS работает лучше, потому что в простое поды реально отдают память.
- **ASP.NET Core на больших VM** (одиночный сервис на 32+ ядрах, память не важна): classic Server может дать +2–3% RPS — сравни.
- **Umbraco на App Service**: несколько сайтов на одном плане → DATAS снижает соперничество за память.
- **Batch/ETL воркеры** (большие временные массивы → gen2): кандидаты на `DynamicAdaptationMode=0` или Workstation — меряй.

> [!tip] Архитектору
> DATAS меняет экономику плотности: пересчитай requests/limits при переходе на .NET 10/11 и зафиксируй решение «DATAS on/off + target TCP» в ADR платформы.

## 9. Практическое задание

1. Собери пример в вариантах A (DATAS) и B (classic Server); запусти в `docker run --cpus=8 --memory=2g`.
2. Сними `dotnet-counters monitor -n App System.Runtime` → working set, `dotnet.gc.heap.total_allocated` rate, `dotnet.gc.pause.time`, число GC по поколениям в PEAK и IDLE.
3. `dotnet-trace collect --profile gc-verbose` → PerfView GCStats: число heap'ов по ходу времени, «% Pause Time».
4. Попробуй `DOTNET_GCDTargetTCP=1` (hex = 1) и `DOTNET_GCDGen0GrowthPercent=0xC8` (200%). Таблица: режим × RSS IDLE × RSS PEAK × throughput.

## 10. Senior/Lead вопросы

- Как DATAS решает, сколько heap'ов нужно, и что такое TCP?
- Что такое BCD и как `GCConserveMemory` на него влияет?
- В каких сценариях DATAS стоит выключить?
- Как DATAS меняет подход к requests/limits и HPA?

## 11. Официальные источники

- [DATAS — Microsoft Learn](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/datas)
- [GC config — DATAS, Target TCP, Gen0 max budget](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector#dynamic-adaptation-to-application-sizes-datas)
- [Preparing for the .NET 10 GC (DATAS) — Maoni Stephens](https://devblogs.microsoft.com/dotnet/preparing-for-dotnet-10-gc/)
- [What's new in .NET 9 runtime — Garbage collection](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation (контейнеры)]] · [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11|GC improvements 6–11]]
- [[11 — Practical Labs/07--server-vs-workstation-gc|Лаба 07]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю цель DATAS, TCP, BCD и формулу бюджета.
- [ ] Знаю три способа выключить DATAS и что `GCHeapCount` его выключает.
- [ ] Сравнил DATAS и classic Server на bursty-нагрузке в контейнере.
- [ ] Обновил sizing своих подов с учётом DATAS.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
