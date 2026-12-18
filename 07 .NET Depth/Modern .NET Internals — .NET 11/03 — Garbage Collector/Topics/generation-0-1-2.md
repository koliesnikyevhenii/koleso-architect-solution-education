---
title: "Generation 0, 1, 2"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Generation 0, 1, 2

> [!summary] Коротко
> gen0 — новые объекты, собирается чаще всего; gen1 — буфер между молодыми и старыми; gen2 — долгоживущие объекты плюс логически LOH и POH. Каждое поколение имеет **allocation budget**; исчерпание бюджета запускает сборку этого поколения и всех младших. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

| Поколение | Что содержит | Когда собирается | Типичная пауза |
|---|---|---|---|
| **gen0** | объекты, созданные после последнего GC | бюджет gen0 исчерпан | сотни мкс – единицы мс |
| **gen1** | пережившие одну сборку | бюджет gen1 исчерпан (или решение GC при gen0 GC) | единицы мс |
| **gen2** | пережившие gen1; + LOH/POH логически | бюджет gen2/LOH, memory load, hard limit, `GC.Collect()` | от мс (background) до сотен мс (blocking compacting) |

Правило: **сборка поколения N собирает и все поколения < N**. gen0 и gen1 = **ephemeral** generations, их сборки всегда blocking (не background). Сборка gen2 = **full GC**.

`GC.GetGeneration(obj)` возвращает 0/1/2; для LOH/POH-объекта — 2. `GC.MaxGeneration` = 2.

## 2. Зачем это нужно

Конфигурация бюджетов определяет компромисс throughput ↔ memory ↔ latency. Когда в инциденте видно «gen2 GC каждые 5 секунд», это уже диагноз: кто-то заполняет LOH, или объекты переживают gen1 (mid-life crisis), или процесс упирается в лимит памяти.

## 3. Как работает под капотом

**Allocation budget** (в BOTR — *desired allocation*): сколько байт можно аллоцировать в поколение до следующей сборки.
- Для gen0 начальный бюджет зависит от размера L3-кеша CPU (идея: молодые объекты должны помещаться в кеш) и режима GC: Workstation — единицы МБ, Server — значительно больше на каждый heap. `DOTNET_GCgen0size` позволяет задать явно (редко нужно ⚠️ поведение зависит от версии).
- Бюджеты **динамические**: после каждой сборки GC смотрит **survival rate**. Высокая выживаемость → бюджет растёт (сборка неэффективна, делаем реже); низкая → бюджет может уменьшиться.
- DATAS (Server GC, .NET 9+) дополнительно ограничивает суммарный бюджет gen0 функцией от размера долгоживущих данных — см. [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes|DATAS]].

**Promotion.** Выжившие в gen0 становятся gen1, выжившие в gen1 → gen2. С regions (.NET 7+) GC может «переназначить» целый регион в старшее поколение без копирования, если он достаточно заполнен живыми объектами; иначе живые объекты копируются при compact ⚠️ точная политика внутренняя. Возможна и **demotion** — оставить объекты в младшем поколении (например, из-за pinning), чтобы не продвигать фрагментированный регион.

**Решение о поколении** (`generation_to_condemn`): GC стартует с поколения, чей бюджет исчерпан, и может **поднять** его — например, gen1 → gen2 при высокой memory load, фрагментации, при `GCHeapHardLimit` или при исчерпании LOH-бюджета (LOH-бюджет всегда ведёт к gen2).

**Наблюдение**: `GC.CollectionCount(gen)` растёт для всех поколений ≤ N при сборке N, т.е. `CollectionCount(0)` включает gen1 и gen2 сборки.

## 4. История и сравнение платформ

- Три поколения неизменны со времён .NET Framework 1.0.
- .NET Framework: ephemeral segment ограничивал gen0+gen1 одним сегментом; при его заполнении — частые gen1 и «ephemeral segment expansion». С regions (.NET 7) gen0/gen1 могут занимать несколько регионов.
- .NET 7: `GC.GetTotalPauseDuration()`; .NET 5+: `GCGenerationInfo` в `GC.GetGCMemoryInfo()` (размер и фрагментация по поколениям до/после).
- .NET 9+: встроенные метрики `dotnet.gc.collections` с атрибутом `gc.heap.generation` (`gen0`/`gen1`/`gen2`) ⚠️ имя атрибута сверь с docs.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime;

var a = new object();
Report("new", a);                       // gen0
GC.Collect(0);  Report("after GC0", a); // gen1 (пережил)
GC.Collect(1);  Report("after GC1", a); // gen2
var big = new byte[100_000];
Report("LOH", big);                     // 2 сразу

var info = GC.GetGCMemoryInfo(GCKind.Any);
for (int g = 0; g < info.GenerationInfo.Length; g++)          // 0,1,2,LOH,POH
    Console.WriteLine($"[{g}] size after={info.GenerationInfo[g].SizeAfterBytes:N0} " +
                      $"frag after={info.GenerationInfo[g].FragmentationAfterBytes:N0}");
Console.WriteLine($"Index={info.Index} Gen={info.Generation} Compacted={info.Compacted} " +
                  $"Concurrent={info.Concurrent} Pause={info.PauseDurations[0].TotalMilliseconds:F2}ms");

static void Report(string s, object o) => Console.WriteLine($"{s}: gen{GC.GetGeneration(o)}");
```

`GC.Collect(n)` здесь — инструмент наблюдения. В production такие вызовы запрещай analyzer'ом/code review.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> Gen0: new (< 85 000 B)
    [*] --> LOH: new (>= 85 000 B)
    Gen0 --> Gen1: пережил gen0 GC
    Gen0 --> [*]: умер (99%)
    Gen1 --> Gen2: пережил gen1 GC
    Gen1 --> [*]: умер
    Gen2 --> [*]: умер, собран full GC
    LOH --> [*]: собран только full GC
```

## 7. Частые ошибки

- Читать `CollectionCount(0)` как «число только gen0 сборок» — оно включает все.
- Гнаться за «нулём gen2». Background gen2 GC раз в минуты — нормально; плохо — blocking gen2 с compact в горячем пути.
- Вызывать `GC.Collect(2, GCCollectionMode.Forced, blocking: true, compacting: true)` в health-check'ах «чтобы снизить память» — платишь паузой и сбиваешь тюнинг бюджетов.
- Ожидать, что объект в gen2 освободится быстро — он ждёт full GC, который может быть редким.

## 8. Применение в проектах

- **ASP.NET Core**: алерт на `gen2 rate` и на `pause time` p99, а не на `heap size`. Резкий рост gen2 после релиза — кандидат на регрессию аллокаций LOH или кеша.
- **Микросервисы**: в контейнере с малым лимитом GC чаще эскалирует до gen2 (memory load высокая относительно лимита) — это ожидаемо; закладывай запас в limit.
- **Umbraco**: после старта Umbraco загружает content cache — серия gen2 при warm-up нормальна; смотри устойчивое состояние после прогрева.

> [!tip] Архитектору
> Бюджет latency (SLO p99) напрямую связан с тем, какие GC допустимы в горячем пути. Для SLO < 10 мс проверяй, что blocking gen2 не случаются под нагрузкой (PerfView GCStats).

## 9. Практическое задание

1. Запусти пример; убедись в переходах gen0 → gen1 → gen2 и что LOH сразу gen2.
2. Нагрузочный цикл (1 КБ аллокаций, 1% удерживается в `List`) + `dotnet-counters monitor System.Runtime` — посчитай соотношение gen0:gen1:gen2.
3. `dotnet-trace collect --profile gc-collect -n App` (лёгкий профиль только GC-событий) → PerfView GCStats: найди «Gen» и «Trigger Reason» (AllocSmall, AllocLarge, Induced, LowMemory).
4. Объясни в заметке, почему GC выбрал gen2 в найденных случаях.

## 10. Senior/Lead вопросы

- Что такое allocation budget и как он адаптируется к survival rate?
- По каким причинам GC эскалирует сборку в gen2?
- Почему LOH-аллокации влияют на частоту full GC?
- Как отличить «нормальные» gen2 от проблемных по trace?

## 11. Официальные источники

- [Fundamentals of GC — Generations / Survival and promotions](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [GC.GetGCMemoryInfo](https://learn.microsoft.com/en-us/dotnet/api/system.gc.getgcmemoryinfo)
- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [.NET runtime metrics](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/generational-gc|Generational GC]] · [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]]
- [[11 — Practical Labs/05--gc-generations|Лаба 05 — GC Generations]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю бюджеты, promotion, demotion и эскалацию поколения.
- [ ] Читаю Trigger Reason и Gen в PerfView GCStats.
- [ ] Использую `GC.GetGCMemoryInfo` для фрагментации по поколениям.
- [ ] Знаю, какие gen2 нормальны, а какие — инцидент.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
