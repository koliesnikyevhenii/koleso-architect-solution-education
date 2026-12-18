---
title: "Large Object Heap"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Large Object Heap

> [!summary] Коротко
> Объекты ≥ 85 000 байт попадают в LOH: логически gen2, собираются только full GC, по умолчанию **не сжимаются** (sweep + free list), их память обнуляется при выделении. Главная опасность — не размер LOH, а то, что **LOH-аллокации тратят LOH-бюджет и запускают gen2 GC**. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- **Порог**: `System.GC.LOHThreshold` (по умолчанию 85 000 байт, можно только увеличить; `DOTNET_GCLOHThreshold` в hex). Сравнивается полный размер объекта: `new byte[84_976]` уже ≥ 85 000 с заголовком (24 байта у массива на x64) ⚠️ посчитай сам через `GC.GetGeneration`.
- Типичные жители: `byte[]`/`char[]` буферы, большие `string` (≥ ~42 500 символов), внутренние массивы `List<T>`/`Dictionary<,>` на десятки тысяч элементов, `MemoryStream` после роста.
- Логически — часть gen2 (`GC.GetGeneration` = 2). Физически (.NET 7+) — UOH-регионы по 32 МБ; объект больше региона получает собственный регион.
- Сборка: только при gen2. Освобождённые места → free list; новые LOH-объекты пытаются поместиться в free list.

## 2. Зачем это нужно

Классический инцидент: API отдаёт отчёт → `JsonSerializer.Serialize(obj)` в строку на 2 МБ → `Encoding.UTF8.GetBytes` → ещё 2 МБ. На 200 RPS это 800 МБ/с в LOH → **full GC каждые несколько секунд**, высокий CPU в GC и рост p99. При этом SOH-аллокации могли быть почти нулевыми.

## 3. Как работает под капотом

1. **Аллокация**: LOH не использует per-thread allocation context. Вызов идёт в `allocate_uoh` под lock'ом LOH (more_space_lock для UOH) — дороже, чем SOH.
2. **Обнуление**: GC обязан отдать обнулённую память; для мегабайтных массивов это `memset` мегабайт — заметная CPU-цена. `GC.AllocateUninitializedArray<T>(n)` (.NET 5+) пропускает обнуление для массивов без ссылок.
3. **Бюджет**: у LOH свой allocation budget. Его исчерпание → **gen2 GC** (в PerfView Trigger Reason = `AllocLarge`).
4. **Сборка**: при background gen2 LOH помечается конкурентно и **выметается** (sweep). Сжатие LOH — только blocking GC при:
   - `GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce` (+ следующий blocking gen2);
   - `GCConserveMemory` ≠ 0 и высокая фрагментация LOH (авто-сжатие, .NET 6+);
   - нехватке памяти при hard limit (GC может решить сжать) ⚠️.
5. **Decommit**: пустые UOH-регионы возвращаются в free region list и со временем decommit'ятся (с .NET 10 — по возрасту, а не по бюджету, что сделало поведение стабильнее).

## 4. История и сравнение платформ

- **.NET Framework**: LOH никогда не сжимался до 4.5.1 (`LargeObjectHeapCompactionMode`); на x86 `double[]` ≥ 1000 элементов попадал в LOH ради выравнивания 8 байт (только 32-bit Framework).
- **.NET Core 3.0**: `GCLOHThreshold` (и в .NET Framework 4.8).
- **.NET 5**: POH отделил pinned-буферы от LOH; per-heap hard limits (`GCHeapHardLimitLOH`).
- **.NET 6**: `GCConserveMemory` с автоматическим сжатием LOH.
- **.NET 7**: UOH-регионы; **.NET 10**: age-based decommit свободных UOH-регионов (Maoni, «Preparing for the .NET 10 GC»).

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
Console.WriteLine(GC.GetGeneration(new byte[84_900]));  // 0 (SOH)
Console.WriteLine(GC.GetGeneration(new byte[85_000]));  // 2 (LOH)

int gen2Before = GC.CollectionCount(2);
for (int i = 0; i < 2_000; i++)
{
    var buf = new byte[1_000_000];          // 1 МБ в LOH, сразу мусор
    buf[0] = 1;
}
Console.WriteLine($"gen2 GCs: {GC.CollectionCount(2) - gen2Before}");   // заметно > 0

// Исправление 1: пул
gen2Before = GC.CollectionCount(2);
for (int i = 0; i < 2_000; i++)
{
    var buf = System.Buffers.ArrayPool<byte>.Shared.Rent(1_000_000);
    try { buf[0] = 1; } finally { System.Buffers.ArrayPool<byte>.Shared.Return(buf); }
}
Console.WriteLine($"gen2 GCs with pool: {GC.CollectionCount(2) - gen2Before}");   // ~0

// Принудительное сжатие LOH (один раз, осознанно — например, после загрузки)
System.Runtime.GCSettings.LargeObjectHeapCompactionMode =
    System.Runtime.GCLargeObjectHeapCompactionMode.CompactOnce;
GC.Collect();
```

## 6. Схема

```mermaid
flowchart TB
    A["new byte[1 MB]"] --> B{">= LOHThreshold?"}
    B -- нет --> SOH["SOH gen0"]
    B -- да --> L["LOH (UOH region)<br/>lock + memset"]
    L --> BUD{"LOH budget<br/>исчерпан?"}
    BUD -- да --> G2["gen2 GC<br/>(Trigger: AllocLarge)"]
    G2 --> SW["sweep → free list"]
    G2 -. "CompactOnce / ConserveMemory" .-> CP["compact LOH (blocking)"]
```

## 7. Частые ошибки

- `MemoryStream` без capacity + `ToArray()` — удвоение буфера: 128 КБ → 256 КБ → … каждый шаг в LOH, плюс копия в `ToArray`. Используй `RecyclableMemoryStream` или пиши напрямую в `PipeWriter`/`Stream`.
- `File.ReadAllBytes`/`ReadAllText` больших файлов в request path вместо стриминга.
- `ArrayPool<T>.Shared.Rent` очень больших размеров: Shared pool хранит ограниченное число массивов на bucket и, начиная с некоторого размера, просто аллоцирует ⚠️ (поведение менялось в .NET 6+); для таких — `ArrayPool<T>.Create(maxArrayLength, maxArraysPerBucket)`.
- Повышать `GCLOHThreshold` «чтобы не было LOH» — переносит проблему в SOH (копирование больших объектов при compact).
- Включать `CompactOnce` на каждом запросе.

## 8. Применение в проектах

- **ASP.NET Core**: сериализуй прямо в response stream (`JsonSerializer.SerializeAsync(Response.Body, …)`, `Results.Json`), не в string; включай response buffering только осознанно; для загрузки файлов — `MultipartReader` со стримингом.
- **Микросервисы**: большие сообщения RabbitMQ/Kafka (≥ 85 КБ) при десериализации → LOH; ставь лимит размера сообщения и Claim-Check pattern для больших payload'ов.
- **Umbraco**: генерация sitemap/экспорт контента в одну строку, большие JSON property values (Block List/Grid), Examine-индексация — кандидаты на LOH. Профилируй публикацию большого дерева.

> [!tip] Архитектору
> Ограничение размера payload'ов и стриминг вместо буферизации — архитектурные решения (контракты API и сообщений), которые убирают LOH-давление навсегда; тюнинг GC — только пластырь.

## 9. Практическое задание

1. Запусти пример; запиши gen2 до и после `ArrayPool`.
2. Minimal API с эндпоинтами `/string` (`JsonSerializer.Serialize` 2 МБ объекта → `Results.Text`) и `/stream` (`Results.Json`). Нагрузи `bombardier -c 50 -d 30s`; `dotnet-counters monitor System.Runtime` — сравни `dotnet.gc.collections{gen2}`, LOH size (`loh-size` в старых EventCounters) и p99.
3. `dotnet-trace collect --profile gc-verbose` → PerfView → GCStats: найди Trigger Reason `AllocLarge`; в «GC Heap Alloc Ignore Free (Coarse Sampling)» — стек LOH-аллокаций.

## 10. Senior/Lead вопросы

- Почему LOH-аллокации вызывают gen2 GC, даже если SOH почти пуст?
- Когда и как сжимается LOH в .NET 11?
- Какие API в ASP.NET Core незаметно создают LOH-объекты?
- Чем опасно повышение `GCLOHThreshold`?

## 11. Официальные источники

- [The large object heap on Windows systems (применимо к CoreCLR)](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/large-object-heap)
- [GC config — LOH threshold, ConserveMemory](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Preparing for the .NET 10 GC (DATAS, UOH trimming)](https://devblogs.microsoft.com/dotnet/preparing-for-dotnet-10-gc/)
- [Microsoft.IO.RecyclableMemoryStream](https://github.com/microsoft/Microsoft.IO.RecyclableMemoryStream)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/pinned-object-heap|Pinned Object Heap]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]]
- [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]] · [[11 — Practical Labs/04--array-span-arraypool|Лаба 04 — Array/Span/ArrayPool]]
- [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP — потоковый I/O]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Знаю порог, физическое устройство и политику сборки/сжатия LOH.
- [ ] Воспроизвёл gen2-шторм от LOH-аллокаций и убрал его пулом/стримингом.
- [ ] Нашёл Trigger Reason `AllocLarge` в trace.
- [ ] Могу перечислить источники LOH в своём сервисе.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
