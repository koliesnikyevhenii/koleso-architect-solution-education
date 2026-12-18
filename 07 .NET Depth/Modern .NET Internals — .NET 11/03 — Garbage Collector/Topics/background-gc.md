---
title: "Background GC"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Background GC

> [!summary] Коротко
> Background GC (BGC) — режим **gen2**-сборки, при котором основная работа (mark и sweep) идёт на отдельном потоке параллельно с приложением, а приложение может аллоцировать и даже переживать **foreground** gen0/gen1 сборки. Паузы короткие, но BGC **не сжимает** — фрагментация копится. Включён по умолчанию. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- Применяется только к **gen2** (full GC). gen0/gen1 всегда blocking («foreground»).
- Включается `System.GC.Concurrent` / `<ConcurrentGarbageCollection>` / `DOTNET_gcConcurrent` (по умолчанию `true`).
- В Workstation — один BGC-поток; в Server — BGC-поток на каждый heap.
- Альтернатива — **blocking gen2** (non-concurrent): весь mark+plan+compact/sweep в паузе.
- GC сам решает, делать ли gen2 как BGC или blocking: например, при высокой memory load, hard limit, `GCCollectionMode.Forced`, `LatencyMode.Batch` или когда нужен compact — blocking.

## 2. Зачем это нужно

Без BGC full GC на 4 ГБ живых данных — пауза сотни мс. С BGC — две короткие паузы (начальная и финальная, обычно единицы мс) плюс фоновая работа, которая ест CPU, но не останавливает запросы. Для веб-сервисов с SLO на p99 это ключевой механизм.

Обратная сторона: если в trace видно много **blocking gen2** («NonConcurrentGC» в GCStats) — значит, BGC не справился (фрагментация, нехватка памяти), и это повод для расследования.

## 3. Как работает под капотом

1. **Initial suspension**: короткая пауза — пометка корней стеков, снапшот состояния, включение **software write watch** (отслеживание страниц, изменённых приложением во время concurrent mark; на Windows возможен hardware write watch `GetWriteWatch` ⚠️).
2. **Concurrent mark**: BGC-поток обходит граф, используя отдельный **mark array** (не бит в MethodTable — приложение работает с объектами одновременно).
3. Во время concurrent mark могут происходить **foreground ephemeral GC** (gen0/gen1). Именно это отличает *background* GC (.NET 4.0+) от старого *concurrent* GC, при котором аллокации блокировались, когда ephemeral-область заполнялась.
4. **Final suspension**: перемечивание объектов на страницах, изменённых приложением (revisit dirty pages), завершение mark.
5. **Concurrent sweep**: gen2 и UOH выметаются в фоне, дыры → free list. Compact нет.
6. Аллокации в LOH во время BGC возможны, но с ограничениями (LOH alloc может ждать определённые фазы) ⚠️.

**Latency modes** (`GCSettings.LatencyMode`):
- `Interactive` — дефолт при включённом BGC;
- `Batch` — отключает BGC (как `gcConcurrent=false`);
- `SustainedLowLatency` — GC избегает blocking gen2, пока может (полезно для торговых/игровых пиков);
- `LowLatency` — только Workstation, подавляет gen2 вообще (кратковременно!);
- `NoGCRegion` — `GC.TryStartNoGCRegion(size)`: зарезервировать бюджет и не делать GC вообще, пока не исчерпан (+ `GC.RegisterNoGCRegionCallback`, .NET 8).

## 4. История и сравнение платформ

- **.NET Framework 1.0–3.5**: concurrent GC (Workstation) — ephemeral GC во время concurrent mark невозможен.
- **.NET 4.0**: background GC для Workstation; **.NET 4.5**: для Server.
- **.NET Core**: тот же BGC; с regions (.NET 7) sweep и decommit работают по регионам.
- **.NET 8**: `GC.RegisterNoGCRegionCallback`.
- **JVM G1/ZGC**: concurrent mark + (в ZGC) concurrent relocate; у CoreCLR relocate только в паузе — поэтому фрагментация после серии BGC в .NET лечится отдельным blocking compacting GC.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime;
Console.WriteLine($"Concurrent enabled: {GCSettings.LatencyMode}");

var live = new List<byte[]>();
for (int i = 0; i < 300_000; i++) live.Add(new byte[1024]);  // ~300 МБ живых в gen2

var sw = System.Diagnostics.Stopwatch.StartNew();
for (int i = 0; i < 5_000_000; i++)
{
    _ = new byte[256];                       // ephemeral-нагрузка параллельно
    if (i % 50_000 == 0) live[i % live.Count] = new byte[1024];
}
var bg = GC.GetGCMemoryInfo(GCKind.Background);
var fb = GC.GetGCMemoryInfo(GCKind.FullBlocking);
Console.WriteLine($"Last BGC: index={bg.Index} pauses={string.Join(",", bg.PauseDurations.ToArray().Select(p => p.TotalMilliseconds.ToString("F2")))} ms");
Console.WriteLine($"Last blocking gen2: index={fb.Index}");
Console.WriteLine($"Total pause: {GC.GetTotalPauseDuration().TotalMilliseconds:F0} ms of {sw.ElapsedMilliseconds} ms");

// Критичная секция без GC (пример — не в веб-запросе!)
if (GC.TryStartNoGCRegion(16 * 1024 * 1024))
{
    try { /* latency-critical work, аллокаций < 16 МБ */ }
    finally { if (GCSettings.LatencyMode == GCLatencyMode.NoGCRegion) GC.EndNoGCRegion(); }
}
```

У BGC `PauseDurations` содержит **две** паузы (начальную и финальную).

## 6. Схема

```mermaid
gantt
    title Background gen2 GC (упрощённо)
    dateFormat X
    axisFormat %L
    section App threads
    работают            :a1, 0, 100
    pause initial       :crit, p1, 10, 12
    pause gen0 (FGC)    :crit, p2, 40, 43
    pause final         :crit, p3, 70, 73
    section BGC thread
    concurrent mark     :b1, 12, 70
    concurrent sweep    :b2, 73, 95
```

## 7. Частые ошибки

- Отключать BGC «потому что он ест CPU» — получишь длинные blocking-паузы.
- Не замечать, что BGC не сжимает: после недель uptime фрагментация gen2/LOH растёт, а затем случается редкая, но длинная blocking compacting сборка.
- Включать `LowLatency`/`NoGCRegion` в веб-сервисе на неопределённое время — память растёт без ограничений, затем OOM или огромная сборка.
- Мерить «время GC» только паузами — фоновая работа BGC отнимает CPU у запросов (видно как `% time in GC` и CPU профиль `gc_heap::background_mark_phase` ⚠️).

## 8. Применение в проектах

- **ASP.NET Core**: держи BGC включённым; алерт на долю blocking gen2. Если их много — смотри memory load (близко к лимиту контейнера?) и фрагментацию.
- **Микросервисы с жёстким SLO** (gateway, real-time телеметрия роботов): `SustainedLowLatency` на время пиков допустим, но с мониторингом памяти.
- **Umbraco**: массовая публикация/импорт создаёт gen2-давление — BGC справляется, если есть запас памяти; в маленьком App Service плане с 1.75 ГБ получишь blocking gen2. Учитывай при sizing.

> [!tip] Архитектору
> Запас памяти (headroom 25–40% над стабильным heap) — то, что позволяет GC выбирать BGC вместо blocking. Экономия на памяти пода оборачивается latency.

## 9. Практическое задание

1. Запусти пример с `DOTNET_gcConcurrent=1` и `=0`; сравни `GC.GetTotalPauseDuration()` и максимальную паузу.
2. `dotnet-trace collect --profile gc-verbose` → PerfView GCStats: колонка «Type» (BackgroundGC / ForegroundGC / NonConcurrentGC). Посчитай долю каждого.
3. Уменьши лимит памяти контейнера до ~1.2× живого набора — как изменится тип gen2-сборок?

## 10. Senior/Lead вопросы

- Чем background GC отличается от старого concurrent GC?
- Почему BGC не может сжимать и к чему это ведёт на долгоживущем процессе?
- Когда GC выбирает blocking gen2 вместо BGC?
- Какие latency modes есть и где они уместны?

## 11. Официальные источники

- [Background garbage collection](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/background-gc)
- [Latency modes](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/latency)
- [GC.TryStartNoGCRegion](https://learn.microsoft.com/en-us/dotnet/api/system.gc.trystartnogcregion)
- [BOTR — Garbage Collection Design (Background GC)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/mark-sweep-compact|Mark, Sweep, Compact]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]]
- [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc|Server vs Workstation]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Описываю фазы BGC и где паузы.
- [ ] Различаю BGC, FGC, NonConcurrent в GCStats.
- [ ] Знаю latency modes и NoGCRegion с ограничениями.
- [ ] Связываю headroom памяти с типом gen2.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
