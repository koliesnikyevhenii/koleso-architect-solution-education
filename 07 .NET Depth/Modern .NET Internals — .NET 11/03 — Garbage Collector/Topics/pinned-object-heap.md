---
title: "Pinned Object Heap"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Pinned Object Heap

> [!summary] Коротко
> POH (.NET 5+) — отдельная куча для объектов, которые **с рождения запинены**: GC их никогда не перемещает, поэтому они не мешают сжатию SOH. Используется через `GC.AllocateArray<T>(n, pinned: true)` для долгоживущих буферов I/O и interop. Логически gen2. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

**Pinning** — запрет GC перемещать объект, потому что на его адрес смотрит native-код (DMA, socket I/O, `WSARecv`, `io_uring` ⚠️, P/Invoke). Способы:
1. `fixed` / `Memory<T>.Pin()` / `GCHandle.Alloc(obj, GCHandleType.Pinned)` — пиннинг **обычного** объекта на время;
2. **POH** — объект аллоцируется в куче, которая никогда не сжимается.

API (.NET 5+):
```csharp
byte[] a = GC.AllocateArray<byte>(64 * 1024, pinned: true);
byte[] b = GC.AllocateUninitializedArray<byte>(64 * 1024, pinned: true); // без обнуления
```
Ограничение: при `pinned: true` тип `T` не должен содержать ссылок (иначе `ArgumentException`) — GC не нужно сканировать содержимое ради указателей.

## 2. Зачем это нужно

Запиненный объект в gen0 = «камень» посреди региона: GC не может сдвинуть его и всё, что за ним, поэтому:
- регион не освобождается/не сжимается полностью → **фрагментация**;
- GC может делать **demotion** (оставлять объекты в младшем поколении) и тратить время на сложное планирование.
Долгий pin (буфер сокета, ожидающий данных минуты в WebSocket/long polling) в SOH особенно плох. POH убирает эти камни из SOH.

## 3. Как работает под капотом

- POH — один из **UOH** (user old heap) вместе с LOH; физически — UOH-регионы (.NET 7+).
- Аллокация в POH идёт под lock'ом UOH (как LOH) — **дороже**, чем SOH. POH не для частых мелких временных объектов, а для долгоживущих пулов.
- Собирается только при gen2; сжатия нет; освобождённые места → free list.
- Отдельный лимит: `GCHeapHardLimitPOH` / `GCHeapHardLimitPOHPercent` (.NET 5+).
- **`fixed`** против **GCHandle Pinned**: `fixed` помечает локал как pinned в GC info метода — почти бесплатен, действует только пока поток внутри блока. `GCHandle.Alloc(Pinned)` создаёт handle в handle table (стоимость аллокации handle + сканирование при каждом GC), живёт до `Free()`.
- **Kestrel и Sockets** используют пул блоков (`PinnedBlockMemoryPool`), выделяемых через `GC.AllocateUninitializedArray<byte>(…, pinned: true)` ⚠️ (детали пула — internal, проверь source.dot.net для своей версии). Поэтому в ASP.NET Core POH обычно ненулевой и это нормально.

## 4. История и сравнение платформ

- **.NET Framework / .NET Core ≤ 3.1**: только `fixed`/`GCHandle`; классическая проблема — фрагментация gen0 от pinned буферов async-сокетов (`OverlappedData`, async pinned handles).
- **.NET 5**: POH + `GC.AllocateArray`/`AllocateUninitializedArray` с `pinned`; `GCGenerationInfo` для POH в `GC.GetGCMemoryInfo` (индекс 4).
- **.NET 7**: UOH-регионы. **.NET 10**: возраст-ориентированный decommit свободных UOH-регионов.
- **Java**: аналога нет — используют off-heap `DirectByteBuffer`. В .NET эквивалент off-heap — `NativeMemory.Alloc` (не GC вообще).

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime.InteropServices;

var pooled = GC.AllocateUninitializedArray<byte>(16 * 1024, pinned: true);
Console.WriteLine($"gen={GC.GetGeneration(pooled)}");          // 2

// Короткий pin обычного массива — fixed (в unsafe-контексте) или Memory.Pin
var temp = new byte[4096];
using (var h = temp.AsMemory().Pin())                          // MemoryHandle
{
    unsafe { NativeCall((byte*)h.Pointer, temp.Length); }
}

// Плохой паттерн: долгий pinned GCHandle на SOH-объект
var bad = GCHandle.Alloc(new byte[4096], GCHandleType.Pinned);
// ... забыли bad.Free() → и фрагментация, и утечка handle

var info = GC.GetGCMemoryInfo();
Console.WriteLine($"POH size after: {info.GenerationInfo[4].SizeAfterBytes:N0}");
Console.WriteLine($"Pinned objects in last GC: {info.PinnedObjectsCount}");

static unsafe void NativeCall(byte* p, int len) { p[0] = 1; }
```

`fixed` в IL — локал с модификатором `pinned` (`.locals init (uint8& pinned V_0)`), это видно в ILSpy/SharpLab. В JIT GC info такой слот репортится как pinned.

## 6. Схема

```mermaid
flowchart LR
    subgraph SOH["SOH gen0 region"]
        A["obj"] --- P["pinned buffer<br/>(GCHandle)"] --- B["obj"]
    end
    P -. "не двигается → дыра,<br/>demotion, фрагментация" .-> F["Fragmentation"]
    subgraph POH["POH (UOH region)"]
        Q1["pinned:true buffer"] --- Q2["pinned:true buffer"]
    end
    Q1 -. "gen2 only, no compact" .-> OK["SOH сжимается свободно"]
```

## 7. Частые ошибки

- Аллоцировать в POH короткоживущие буферы на каждый запрос — дорогая аллокация + рост gen2 + free list фрагментация POH. POH = пулы.
- Держать `GCHandle.Alloc(Pinned)` без `Free()` (утечка handle + постоянный камень).
- Pin'ить объекты со ссылками ради interop — используй blittable-структуры или `NativeMemory`.
- Путать POH и NonGC (frozen) heap: последний — для неизменяемых объектов runtime (литералы), туда нельзя аллоцировать вручную.

## 8. Применение в проектах

- **ASP.NET Core**: POH обычно 1–20 МБ из-за пулов Kestrel/Sockets; растущий POH без роста соединений — подозрение на утечку буферов или собственный пул.
- **Микросервисы**: высоконагруженный TCP/UDP-сервис (gateway, телеметрия от роботов/IoT) — заведи пул pinned буферов на POH вместо `GCHandle` на SOH.
- **Interop** (ESP32/робототехника через serial/USB, нативные SDK): буферы, передаваемые в native на долгое время, — POH или `NativeMemory`.
- **Umbraco**: напрямую почти не затрагивает; косвенно — через Kestrel.

> [!tip] Архитектору
> Если сервис активно работает с native I/O и в trace видно `PinnedObjectsCount` > 0 в каждом gen0 GC, — это аргумент за переход на пулы в POH или `System.IO.Pipelines`.

## 9. Практическое задание

1. Эксперимент: 1000 буферов 4 КБ, запиненных через `GCHandle` и удерживаемых 10 с, плюс поток коротких аллокаций. Измерь `FragmentedBytes` и `PinnedObjectsCount` из `GC.GetGCMemoryInfo()`.
2. Повтори с буферами из `GC.AllocateArray(…, pinned: true)`. Сравни фрагментацию gen0.
3. `dotnet-dump analyze` → `gchandles` (статистика handle'ов по типам) и `dumpheap -stat` в процессе ASP.NET Core под нагрузкой — найди POH-объекты Kestrel.

## 10. Senior/Lead вопросы

- Чем pinning вредит GC, если объект «просто не двигается»?
- `fixed` vs `GCHandle.Alloc(Pinned)` vs POH vs `NativeMemory` — когда что?
- Почему у POH нет поддержки типов со ссылками?
- Как диагностировать фрагментацию из-за pinning?

## 11. Официальные источники

- [GC.AllocateArray](https://learn.microsoft.com/en-us/dotnet/api/system.gc.allocatearray)
- [GC config — per-object-heap hard limits](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Maoni Stephens — Pinned Object Heap (blog/mem-doc)](https://github.com/Maoni0/mem-doc)
- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]]
- [[02 — Memory Management/Topics/native-memory|Native memory]] · [[02 — Memory Management/Topics/memory-t|Memory<T>]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Zero-Allocation — Memory и владение буферами]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю, зачем появился POH и как pinning фрагментирует SOH.
- [ ] Использую правильный способ pinning под задачу.
- [ ] Измерил фрагментацию с GCHandle vs POH.
- [ ] Видел POH-буферы Kestrel в дампе.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
