---
title: "GC improvements in .NET 6–11"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# GC improvements in .NET 6–11

> [!summary] Коротко
> Главные вехи: **.NET 7 — regions**, **.NET 8 — DATAS (opt-in), NonGC heap, `RefreshMemoryLimit`**, **.NET 9 — DATAS по умолчанию**, **.NET 10 (LTS) — тюнинг DATAS, Arm64 write barriers, стек-аллокации малых массивов/делегатов**, **.NET 11 — точнее write barriers, vxsort на Arm64, aging dependent handles, > 1024 CPU, исправления cgroup v2 и CPU groups**. Для апгрейда LTS → LTS (.NET 8 → 10) поведенческое изменение №1 — DATAS. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

Хронология изменений, видимых архитектору (проверено по docs/devblogs на 2026-12-18; что не удалось подтвердить — ⚠️):

| Версия | Изменение | Что это значит |
|---|---|---|
| **.NET 5** | POH, `GC.AllocateArray(pinned)`, per-object-heap hard limits, расширенный `GCMemoryInfo` | pinned буферы вне SOH |
| **.NET 6** | `GCConserveMemory`; префикс `DOTNET_`; `DOTNET_PROCESSOR_COUNT`; public `DependentHandle`; regions в разработке | контроль памяти в контейнере |
| **.NET 7** | **Regions** по умолчанию (64-bit Windows/Linux), `GCRegionRange`/`GCRegionSize` (env); `GC.GetTotalPauseDuration()`; все CPU groups на Win11/Server 2022; `GC.GetConfigurationVariables()` | лучше decommit и баланс памяти |
| **.NET 8** | **DATAS opt-in**; **NonGC (frozen) heap** для литералов/`RuntimeType`; `GC.RefreshMemoryLimit()`; `GC.RegisterNoGCRegionCallback` | плотность в k8s, меньше работы mark |
| **.NET 9** | **DATAS по умолчанию** (Server GC), `GCDTargetTCP`; `System.GC.Path` для standalone GC; JIT: стек-аллокация boxes | ↓ память Server GC на многоядерных узлах |
| **.NET 10 (LTS)** | knobs `GCDGen0GrowthPercent/MaxFactor/MinFactor`; `System.GC.RegionRange/RegionSize` в runtimeconfig; age-based decommit UOH; Arm64 dynamic write barriers (GC pause −8…−20%); JIT: стек-аллокация малых массивов (вкл. ссылочных), делегатов, escape analysis для struct fields | меньше аллокаций и пауз без изменений кода |
| **.NET 11 (STS)** | heap-destination analysis для struct copies → дешевле write barriers (#128238), expand array-store helper (#126547); vxsort на Arm64 (#110692); dependent handles стареют с referent'ами (#78746); делегат на 8 байт меньше (#99200); больше escape analysis (nullable boxing, enumerators); старт на > 1024 CPU (лимит GC 1024 heap'а сохранён); фиксы: cgroup v2 limit на корне иерархии, GC на Windows с несколькими CPU groups | меньше аллокаций/барьеров; надёжность в контейнерах |

## 2. Зачем это нужно

- Планирование апгрейдов: какие метрики изменятся (gen0 count вырастет с DATAS, working set упадёт).
- Ответ на вопрос «зачем переходить с .NET 8 на 10/11» в терминах денег (плотность подов) и latency (паузы на Arm64 — Graviton/Cobalt/Ampere).
- Понимать, какие настройки из старых runbook'ов стали вредными (`GCHeapCount` выключает DATAS; `GCgen0size` ⚠️).

## 3. Как работает под капотом

- **Regions (.NET 7)**: вместо больших сегментов — регионы 4 МБ (SOH) / 32 МБ (UOH), каждый принадлежит поколению; пустой регион возвращается в free list и decommit'ится; поколения растут/сжимаются гибко. Сегментный GC оставлен как fallback через standalone `clrgc` ⚠️ (имя/наличие библиотеки проверь в своей версии runtime-пакета).
- **NonGC heap (.NET 8)**: объекты, которые никогда не умирают (строковые литералы, `typeof(T)`), размещаются в отдельной не-сканируемой области; JIT может встраивать их адреса как константы — меньше корней и барьеров.
- **DATAS (.NET 8/9/10)**: heap count по TCP, бюджет gen0 по LDS — см. [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]].
- **Write barriers**: на x64 runtime давно переключает реализации барьера по конфигурации GC; .NET 10 добавил это на Arm64 с более точной обработкой регионов; .NET 11 — JIT лучше доказывает, что запись идёт не в heap, и выбирает более дешёвый барьер для целых struct copy.
- **Escape analysis (JIT, .NET 9–11)**: не GC-фича, но напрямую снижает allocation rate → меньше gen0 GC.

## 4. История и сравнение платформ

- Тренд 6 → 11: от «выбери режим и надейся» к **адаптивному** GC, который сам подстраивается под контейнер (DATAS) + JIT, убирающий аллокации.
- **JVM** шла похожим путём: G1 по умолчанию (JDK 9), ZGC generational (JDK 21) с паузами < 1 мс, `-XX:+UseContainerSupport`. **Go**: `GOMEMLIMIT` (1.19). .NET остаётся с compacting-паузами, но компенсирует меньшим числом аллокаций и DATAS.
- **Native AOT** использует тот же GC — все улучшения применимы (DATAS настройки — через runtimeconfig/env).

## 5. Пример C# / IL

```csharp
// Один и тот же бенчмарк на трёх рантаймах:
// dotnet run -c Release -f net11.0 -- --runtimes net8.0 net10.0 net11.0 --filter *Upgrade*
using BenchmarkDotNet.Attributes;

[MemoryDiagnoser]
public class UpgradeBench
{
    private readonly int?[] _vals = Enumerable.Range(0, 100).Select(i => (int?)i).ToArray();

    [Benchmark] public int ArrayInterface()
    { IEnumerable<int> e = new[] { 1, 2, 3 }; int s = 0; foreach (var x in e) s += x; return s; } // .NET 10: devirt + stack alloc

    [Benchmark] public string NullableFormat() => $"{_vals[7]}";       // .NET 11: nullable boxing убран ⚠️ зависит от формы

    [Benchmark] public int Delegate()
    { int local = 1; Func<int, int> f = x => x + local; return f(41); }  // .NET 10: Func на стеке, closure — ещё в heap
}
```

Ожидание: колонка `Allocated` уменьшается от net8.0 к net11.0 для части методов. Конкретные байты — только по своему замеру.

## 6. Схема

```mermaid
timeline
    title CoreCLR GC и смежный JIT, .NET 5–11
    .NET 5 : POH : per-heap hard limits
    .NET 6 : GCConserveMemory : DOTNET_ prefix
    .NET 7 : Regions : GetTotalPauseDuration
    .NET 8 : DATAS opt-in : NonGC heap : RefreshMemoryLimit
    .NET 9 : DATAS default : stack-alloc boxes
    .NET 10 LTS : DATAS knobs : Arm64 write barriers : stack-alloc arrays/delegates
    .NET 11 : cheaper barriers : vxsort Arm64 : dependent handle aging : >1024 CPUs
```

## 7. Частые ошибки

- Переносить GC-настройки из runbook'ов .NET Core 3.1/6 в .NET 10/11 без проверки (особенно `GCHeapCount`, `GCgen0size`, `gcConcurrent=0`).
- Сравнивать память «до/после апгрейда» без учёта DATAS (и наоборот — списывать на DATAS регрессию кода).
- Ожидать, что .NET 11 (STS, поддержка короче LTS) — обязательная цель для всех сервисов; для GC выгоды .NET 11 инкрементальные, основная масса — в .NET 10 LTS ⚠️ сроки поддержки сверяй с политикой .NET.
- Полагаться на JIT escape analysis в дизайне API — это оптимизация, а не контракт.

## 8. Применение в проектах

- **ASP.NET Core**: при апгрейде .NET 8 → 10 — нагрузочный тест с метриками GC до/после; пересчёт memory requests (часто можно уменьшить).
- **Микросервисы на Arm64** (AWS Graviton, Azure Cobalt): .NET 10+ даёт заметно меньшие паузы — аргумент в пользу перехода на Arm-ноды (цена/производительность).
- **Umbraco**: Umbraco 17 — LTS на .NET 10 ⚠️ (сверь с umbraco.com release calendar); значит, DATAS и стек-аллокации придут в Umbraco-проекты вместе с апгрейдом CMS — заложи нагрузочный тест в план миграции.

> [!tip] Архитектору
> Апгрейд runtime — это изменение поведения памяти. Включи в шаблон upgrade-плана: baseline метрик GC, нагрузочный прогон, пересмотр requests/limits, ревизию env-переменных GC.

## 9. Практическое задание

1. Прогони `UpgradeBench` на net8.0/net10.0/net11.0; таблица `Mean/Allocated`.
2. Возьми свой сервис: Docker-образы на .NET 8 и .NET 10/11, одинаковые limits; нагрузка 10 минут; сравни working set, `% time in GC`, gen0/gen2 count, p99.
3. Проверь `GC.GetConfigurationVariables()` в обоих — какие ключи появились (DATAS, RegionRange…).
4. Пройди env/runtimeconfig своих сервисов и составь список устаревших GC-настроек.

## 10. Senior/Lead вопросы

- Какие три изменения GC с .NET 6 сильнее всего влияют на сервисы в Kubernetes?
- Что поменяется в метриках при переходе .NET 8 LTS → .NET 10 LTS и почему?
- Почему улучшения JIT (escape analysis) — это тоже «улучшения GC»?
- Какие старые GC-настройки стоит удалить при апгрейде?

## 11. Официальные источники

- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [What's new in .NET 10 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime)
- [What's new in .NET 9 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)
- [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Preparing for the .NET 10 GC](https://devblogs.microsoft.com/dotnet/preparing-for-dotnet-10-gc/)
- [GC config settings](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)

## 12. Связанные заметки

- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11|What's New in .NET 11]]
- [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]] · [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Называю ключевые GC-изменения по версиям с 5 по 11.
- [ ] Прогнал бенчмарк на трёх рантаймах.
- [ ] Сравнил свой сервис на .NET 8 и 10/11.
- [ ] Составил чеклист GC для upgrade-плана.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
