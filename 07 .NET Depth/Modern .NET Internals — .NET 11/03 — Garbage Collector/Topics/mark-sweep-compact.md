---
title: "Mark, Sweep, Compact"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Mark, Sweep, Compact

> [!summary] Коротко
> Сборка в CoreCLR — это **mark** (найти живое от корней) → **plan** (сгруппировать живое в plugs и решить, что выгоднее) → либо **sweep** (превратить дыры в free list), либо **relocate + compact** (сдвинуть plugs и обновить все ссылки). Стоимость mark ∝ живым объектам, compact ∝ байтам выживших, sweep ∝ числу дыр. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- **Mark**: транзитивный обход от корней; у каждого достигнутого объекта ставится mark-бит (младший бит указателя на MethodTable — объекты выровнены по 8 байт, бит свободен). Для pinned объектов — бит в object header.
- **Plan**: линейный проход по condemned-поколениям: смежные живые объекты объединяются в **plug**, промежутки мусора — **gap**. Для каждого plug вычисляется новый адрес «как если бы сжимали». Затем GC оценивает эффективность: сколько освободит compact vs sweep.
- **Sweep**: gaps становятся **free objects** (фиктивные объекты с MethodTable `Free`), их цепочка — free list. Объекты не двигаются, ссылки не меняются.
- **Relocate**: все ссылки (в корнях, в объектах, в handles, в card-окнах) переписываются на новые адреса.
- **Compact**: `memmove` plug'ов на новые места; освобождённые регионы возвращаются в free region list.

## 2. Зачем это нужно

Понимание фаз объясняет форму пауз:
- большой **живой** граф (кеш 3 ГБ) → дорогой mark при gen2;
- много выживших в gen0 → дорогой compact/promotion при gen0;
- много pinned объектов → сложный plan, меньше выгоды от compact;
- sweep быстрый, но оставляет фрагментацию → со временем снова нужен compact.

## 3. Как работает под капотом

**Mark stack и mark list.** Обход в глубину через явный mark stack (с overflow-обработкой: при переполнении GC запоминает диапазон и пересканирует). При ephemeral GC адреса помеченных объектов складываются в **mark list**; если список не переполнился, plan проходит только по ним (отсортированным), а не по всему поколению. Сортировка mark list — **vxsort** (векторизованная, AVX2/AVX-512 на x64; в .NET 11 перенесена на Arm64 — dotnet/runtime#110692).

**Server GC** выполняет mark параллельно: каждый GC-поток метит свой heap, с work stealing между heap'ами. Join-барьеры (`gc_t_join`) синхронизируют фазы.

**Brick table**: для каждого окна (~2–4 КБ ⚠️) хранится смещение до начала дерева plugs — так relocate быстро находит новый адрес по старому указателю (в том числе для interior pointers).

**Решение compact vs sweep** (в BOTR — *decide_on_compacting*): compact, если фрагментация после sweep будет выше порога, если не хватает места для аллокаций, при высокой memory load / hard limit, при `GCSettings.LatencyMode` и `GCCollectionMode.Forced` с `compacting: true`; иначе sweep. Background GC **всегда** sweep.

**Ephemeral GC** обычно compacting (дёшево: мало выживших), gen2 — по ситуации.

**Стоимость**:

| Фаза | Пропорциональна |
|---|---|
| Mark | числу живых объектов и ссылок + числу корней + грязным картам |
| Plan | размеру condemned-области (или mark list) |
| Relocate | числу ссылок на перемещаемые объекты |
| Compact | байтам перемещаемых выживших |
| Sweep | числу gaps |

## 4. История и сравнение платформ

- Алгоритм mark/plan/relocate/compact/sweep — тот же «дедушка» из .NET Framework (Patrick Dussud, затем Maoni Stephens).
- **Regions (.NET 7)** упростили compact: пустой регион просто возвращается в пул, можно «повышать» регионы целиком, проще decommit.
- **vxsort**: x64 с .NET 5–6 ⚠️, Arm64 — .NET 11.
- **JVM ZGC/Shenandoah** перемещают объекты **конкурентно** (load/read barriers) — паузы < 1 мс при любом heap. CoreCLR конкурентно только метит (BGC), сжатие всегда в паузе — архитектурное отличие, о котором полезно знать при выборе платформы под жёсткий latency SLO.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
var keep = new List<byte[]>();
var rnd = new Random(42);
for (int i = 0; i < 200_000; i++)
{
    var b = new byte[rnd.Next(32, 2048)];
    if (i % 3 == 0) keep.Add(b);              // каждый третий живёт → шахматная доска
}

GC.Collect(2, GCCollectionMode.Forced, blocking: true, compacting: false);   // sweep
var s = GC.GetGCMemoryInfo(GCKind.FullBlocking);
Console.WriteLine($"sweep:   compacted={s.Compacted} frag={s.FragmentedBytes:N0} pause={s.PauseDurations[0].TotalMilliseconds:F1}ms");

GC.Collect(2, GCCollectionMode.Forced, blocking: true, compacting: true);    // compact
var c = GC.GetGCMemoryInfo(GCKind.FullBlocking);
Console.WriteLine($"compact: compacted={c.Compacted} frag={c.FragmentedBytes:N0} pause={c.PauseDurations[0].TotalMilliseconds:F1}ms");
GC.KeepAlive(keep);
```

Ожидание: после sweep фрагментация высокая, пауза короче; после compact фрагментация близка к нулю, пауза длиннее (копирование ~ сотен МБ живых данных). Цифры зависят от CPU, режима GC и версии.

## 6. Схема

```mermaid
sequenceDiagram
    participant App as App threads
    participant GC as GC thread(s)
    App->>GC: trigger (budget exhausted)
    GC->>App: SuspendEE
    GC->>GC: Mark (roots, cards, handles)
    GC->>GC: Plan (plugs / gaps, decide)
    alt compact
        GC->>GC: Relocate references
        GC->>GC: Compact (memmove plugs)
    else sweep
        GC->>GC: Sweep (gaps → free list)
    end
    GC->>App: RestartEE
    GC-->>App: Finalizer thread wakes (if f-reachable)
```

## 7. Частые ошибки

- Считать, что GC «удаляет мёртвые объекты» и это дорого. Мёртвые объекты почти бесплатны — платишь за **живые**.
- Думать, что GC пауза ∝ размеру heap. Для gen0 — ∝ выжившим; для gen2 — ∝ живому графу.
- Вызывать compacting `GC.Collect` для «дефрагментации» в рантайме сервиса — пауза на весь живой граф.
- Делать огромные графы из мелких объектов (миллионы узлов `LinkedList`, деревья) там, где подошли бы массивы структур — mark обходит каждую ссылку.

## 8. Применение в проектах

- **ASP.NET Core**: если gen2 пауза велика — сначала уменьшай **живой граф** (кеши, singleton-коллекции), а не allocation rate.
- **Микросервисы**: in-memory кеш на 2–5 ГБ в каждом поде → дорогой mark при full GC; вынеси в Redis или используй struct-массивы/`FrozenDictionary`, меньше ссылок.
- **Umbraco**: published content cache — большой граф мелких объектов; Umbraco 15+ использует HybridCache и ленивую загрузку контента ⚠️ — проверь объём gen2 на своём сайте и оцени mark time в GCStats.

> [!tip] Архитектору
> Для latency-критичных сервисов модель данных «меньше объектов, меньше ссылок» (struct-массивы, frozen collections, off-heap кеш) снижает mark time сильнее любого флага GC.

## 9. Практическое задание

1. Запусти пример, запиши pause/fragmentation для sweep и compact.
2. Увеличь число удерживаемых объектов в 10 раз — как растёт pause compact (линейно по байтам выживших?).
3. `dotnet-trace collect --profile gc-verbose -- dotnet App.dll` → PerfView GCStats: колонки «Pause MSec», «Promoted MB», «Gen», «Type» (NonConcurrentGC/BackgroundGC), «Compacting» ⚠️ имя колонки может отличаться.
4. Server vs Workstation: сравни pause одной и той же gen2 (параллельный mark).

## 10. Senior/Lead вопросы

- От чего зависит стоимость каждой фазы?
- Почему background GC не сжимает и чем это грозит?
- Что такое plug, gap, brick table, mark list?
- Чем подход CoreCLR отличается от concurrent compaction в ZGC и когда это важно для выбора платформы?

## 11. Официальные источники

- [BOTR — Garbage Collection Design (Physical architecture, phases)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [Fundamentals of GC](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [Performance Improvements in .NET 11 — Write Barriers and GC](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Maoni Stephens — mem-doc](https://github.com/Maoni0/mem-doc)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]] · [[03 — Garbage Collector/Topics/background-gc|Background GC]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рассказываю фазы и их стоимость без заметки.
- [ ] Измерил pause sweep vs compact.
- [ ] Читаю GCStats: promoted MB, pause, тип GC.
- [ ] Могу предложить изменение модели данных, снижающее mark time.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
