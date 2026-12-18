---
title: "Memory Fragmentation"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Fragmentation

> [!summary] Коротко
> Фрагментация — свободное место **внутри** кучи (free objects между живыми), которое занято у ОС (committed), но не используется. Источники: sweep вместо compact (background GC, LOH), **pinning**, POH/LOH без сжатия, неравномерное время жизни. Метрика — `GCMemoryInfo.FragmentedBytes` и фрагментация по поколениям. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- **Внутренняя фрагментация GC heap**: free objects (MethodTable `Free`) в gen2/LOH/POH после sweep; дыры вокруг pinned объектов в gen0/gen1.
- **Внешняя (виртуальная)**: регионы/страницы, которые committed, но почти пусты; с regions решается возвратом пустых регионов и decommit.
- **Не путать** с native heap fragmentation (glibc malloc arenas на Linux, `MALLOC_ARENA_MAX`) — это другая история, видна как рост RSS при стабильном GC heap.

Формула для понимания: `HeapSizeBytes = live + fragmentation`; `TotalCommittedBytes ≥ HeapSizeBytes` (+ свободные регионы, bookkeeping).

## 2. Зачем это нужно

Симптом: «кучи 1.5 ГБ, а живых объектов (по дампу) 600 МБ». Под упирается в limit, GC делает всё больше blocking compacting gen2, latency растёт. Причина — фрагментация, а не утечка, и лечится иначе (не поиском корней, а изменением паттерна аллокаций/pinning).

## 3. Как работает под капотом

**Почему появляются дыры:**
1. **Sweep** (gen2 при background GC, LOH/POH всегда по умолчанию): мёртвые объекты становятся free objects; новые аллокации gen2/LOH пытаются вписаться в free list (best-fit по бакетам ⚠️), но мелкие дыры остаются.
2. **Pinning в эфемерных поколениях**: compact не может сдвинуть pinned plug → перед ним остаётся gap. GC может «демотировать» регион с pinned объектами (оставить в младшем поколении), чтобы не тащить фрагментацию в gen2. Дыры перед pinned объектами в gen0 GC использует как место для новых аллокаций.
3. **Смешанное время жизни**: долгоживущие объекты, раскиданные между умирающими (кеш, куда редко добавляют), → «шахматная доска» в gen2.

**Как GC борется:**
- решение compact vs sweep учитывает фрагментацию (если после sweep она превысит порог — compact);
- `GCConserveMemory` (0–9, .NET 6+; для DATAS по умолчанию эффективно 5) — GC готов чаще сжимать gen2 и **автоматически сжимает LOH** при высокой фрагментации;
- `GCSettings.LargeObjectHeapCompactionMode = CompactOnce` — разово;
- DATAS при необходимости делает full compacting GC;
- regions: пустой регион возвращается в free list целиком и decommit'ится; для UOH с .NET 10 — по возрасту.

**Измерение:**
```csharp
var mi = GC.GetGCMemoryInfo();
// mi.FragmentedBytes — общая фрагментация после последнего GC
// mi.GenerationInfo[g].FragmentationBeforeBytes / FragmentationAfterBytes, g = 0..4 (gen0,1,2,LOH,POH)
// mi.PinnedObjectsCount — pinned объектов в последнем GC
```
EventCounter `gc-fragmentation` (%), в PerfView GCStats — «Frag %» по поколениям ⚠️ колонки отличаются по версиям; в `dotnet-dump`: `dumpheap -stat` показывает строку `Free` (количество и суммарный размер free objects), `eeheap -gc` — размеры по регионам.

## 4. История и сравнение платформ

- **.NET Framework**: LOH-фрагментация — классическая причина `OutOfMemoryException` в 32-bit процессах (не было непрерывного блока VA). Решения: `LargeObjectHeapCompactionMode` (4.5.1), x64.
- **.NET Core 2.x–3.x**: фрагментация gen0 из-за pinned буферов сокетов; привела к POH в .NET 5.
- **.NET 6**: `GCConserveMemory`. **.NET 7**: regions — проще вернуть память. **.NET 9**: DATAS удерживает фрагментацию full compacting GC.
- **Go** (non-moving): фрагментация решается size-class аллокатором; **JVM**: compacting/regional коллекторы. В CoreCLR фрагментация — плата за background sweep и pinning.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime.InteropServices;

var handles = new List<GCHandle>();
var keep = new List<byte[]>();
for (int i = 0; i < 100_000; i++)
{
    var b = new byte[1000];
    if (i % 100 == 0) handles.Add(GCHandle.Alloc(b, GCHandleType.Pinned));   // «камни»
    else if (i % 10 == 0) keep.Add(b);
}
GC.Collect();
Print("pinned in SOH");

foreach (var h in handles) h.Free();
handles.Clear();
GC.Collect(2, GCCollectionMode.Forced, blocking: true, compacting: true);
Print("after unpin + compact");

static void Print(string label)
{
    var mi = GC.GetGCMemoryInfo();
    Console.WriteLine($"{label}: heap={mi.HeapSizeBytes / 1024:N0} KB frag={mi.FragmentedBytes / 1024:N0} KB " +
                      $"pinned={mi.PinnedObjectsCount} gen2 frag={mi.GenerationInfo[2].FragmentationAfterBytes / 1024:N0} KB");
}
GC.KeepAlive(keep);
```

## 6. Схема

```mermaid
flowchart LR
    subgraph Before["gen2 после sweep"]
        a["live"] --- f1["free 200B"] --- b["live"] --- f2["free 1KB"] --- p["PINNED"] --- f3["free 4KB"] --- c["live"]
    end
    Before -- "compact (blocking)" --> After
    subgraph After["после compact"]
        a2["live"] --- b2["live"] --- p2["PINNED (на месте)"] --- c2["live"] --- free["свободный хвост → регион освобождается"]
    end
```

## 7. Частые ошибки

- Принимать фрагментацию за утечку и искать корни — в дампе живых объектов мало, а `Free` — сотни МБ.
- Долгий pin (`GCHandle`, `fixed` вокруг `await` невозможен, но `Memory.Pin()` с долгой жизнью — возможен) буферов в SOH.
- Периодический `GC.Collect()` «для дефрагментации» в сервисе — пауза на весь живой набор.
- Буферы переменного размера (`new byte[len]` с len из запроса) в LOH → дыры разных размеров; используй пулы фиксированных размеров.
- Игнорировать native-фрагментацию на Linux (glibc arenas): RSS растёт, GC heap стабилен → попробуй `MALLOC_ARENA_MAX=2` ⚠️ (эффект зависит от нагрузки) и проверь native-аллокации.

## 8. Применение в проектах

- **ASP.NET Core**: при росте `FragmentedBytes` проверь pinned objects (`PinnedObjectsCount`), LOH-аллокации, собственные `GCHandle`. Kestrel использует POH — это не проблема.
- **Микросервисы в k8s**: фрагментация = память, за которую платишь лимитом. Для подов с малым лимитом — `GCConserveMemory=5..7` (рекомендация Microsoft — начинать с 5–7) или DATAS.
- **Umbraco**: долгоживущий content cache + регулярные публикации создают «шахматную доску» в gen2; после массового импорта разовый compacting GC (`CompactOnce` в maintenance-окне) может быть оправдан — но лучше измерить.

> [!tip] Архитектору
> Фрагментация — следствие смешения lifetimes и pinning в одной куче. Архитектурные лекарства: пулы фиксированного размера, POH для I/O, стриминг вместо больших буферов, вынос кешей из процесса.

## 9. Практическое задание

1. Запусти пример; запиши `frag` и `pinned` до и после.
2. Замени `GCHandle` на буферы из `GC.AllocateArray(…, pinned: true)` — как изменилась фрагментация gen0/gen1?
3. На своём сервисе под нагрузкой: `dotnet-dump collect`, `dumpheap -stat` → строка `Free`; `eeheap -gc`. Сравни live vs free.
4. Попробуй `DOTNET_GCConserveMemory=5` на тесте с LOH-аллокациями переменного размера — сравни committed и число gen2.

## 10. Senior/Lead вопросы

- Откуда берётся фрагментация в CoreCLR и почему BGC её не устраняет?
- Как отличить фрагментацию от утечки по метрикам и дампу?
- Что делает `GCConserveMemory` и какова цена?
- Как pinning влияет на эфемерные поколения?

## 11. Официальные источники

- [GC config — Conserve memory, High memory percent](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [GCMemoryInfo](https://learn.microsoft.com/en-us/dotnet/api/system.gcmemoryinfo)
- [The large object heap](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/large-object-heap)
- [Maoni Stephens — mem-doc (fragmentation, pinning)](https://github.com/Maoni0/mem-doc)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/pinned-object-heap|Pinned Object Heap]] · [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[03 — Garbage Collector/Topics/mark-sweep-compact|Mark, Sweep, Compact]]
- [[02 — Memory Management/Topics/native-memory|Native memory]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю источники фрагментации и механизмы борьбы с ней.
- [ ] Измерил фрагментацию API `GCMemoryInfo` и в дампе.
- [ ] Отличаю managed-фрагментацию от native.
- [ ] Предложил архитектурное изменение против фрагментации в своём сервисе.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
