---
title: "Native Memory"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Native Memory

> [!summary] Коротко
> Процесс .NET потребляет не только GC heap: **native memory** — это память runtime (JIT-код, метаданные типов, стеки потоков, GC bookkeeping), нативных библиотек (SQL-клиенты, SkiaSharp, ONNX Runtime, OpenSSL, gRPC/HTTP-3 msquic) и явные аллокации из C# (`NativeMemory.Alloc`, `Marshal.AllocHGlobal`). GC её **не видит и не собирает**; освобождать — вам (обычно через `SafeHandle`). В контейнере вся она входит в cgroup-лимит, поэтому `OOMKilled` при «маленьком» GC heap — классический симптом. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> При sizing контейнера считайте **working set = GC heap + native + код + стеки**, а не только `GCHeapHardLimit`. Для сервисов с нативными зависимостями (image processing, ML-инференс, Kafka librdkafka) закладывайте отдельный бюджет и метрику «working set минус GC heap» (в .NET 9+ System.Runtime meter: `dotnet.process.memory.working_set` и `dotnet.gc.last_collection.heap.size` ⚠️ сверь имена), иначе лимиты и автоскейлинг будут врать.

## 1. Что это такое

| API | Что вызывает | Комментарий |
|---|---|---|
| `NativeMemory.Alloc/AllocZeroed/Realloc/Free` (.NET 6) | C runtime `malloc`/`calloc`/`realloc`/`free` | рекомендуемый современный API |
| `NativeMemory.AlignedAlloc/AlignedFree` (.NET 6) | `_aligned_malloc` / `aligned_alloc` | выравнивание для SIMD/DMA |
| `NativeMemory.Clear/Copy/Fill` (.NET 7) | `memset`/`memmove` | |
| `Marshal.AllocHGlobal/FreeHGlobal` | Windows: `LocalAlloc`; Unix: `malloc` | legacy, для interop-контрактов |
| `Marshal.AllocCoTaskMem` | `CoTaskMemAlloc` (COM) | когда native-сторона освобождает через COM |
| `MemoryMappedFile` | `mmap`/`MapViewOfFile` | файлы и shared memory между процессами |
| `GC.AddMemoryPressure(bytes)` | подсказка GC | ускоряет сборку объектов-обёрток |

## 2. Зачем это нужно

- Буферы, которые не должны двигаться и не должны нагружать GC (большие кольцевые буферы, тензоры, кадры камеры).
- Interop: native-библиотека ожидает память, выделенную определённым аллокатором.
- Диагностика: понимать, почему `working set` 1.5 ГБ при `gc-heap-size` 300 МБ.

## 3. Как работает под капотом

**Состав native-памяти процесса .NET:**
1. **GC bookkeeping** — card table, brick table, mark array, regions metadata (единицы % от heap).
2. **Loader heaps** — MethodTable, EEClass, MethodDesc, стабы; растут с числом загруженных типов/generic-инстанций (Umbraco + сотни пакетов = десятки МБ).
3. **Code heap** — JIT-код (Tier0 + Tier1 версии одного метода сосуществуют) и R2R-образы (memory-mapped).
4. **Стеки потоков** — reserve 1–1.5 МБ на поток, commit по мере роста.
5. **Native-библиотеки** и их аллокаторы.
6. **Явные аллокации** из C#.

**Почему GC о ней не знает.** GC оценивает «давление» только по своему heap. Маленький managed-объект-обёртка (16–40 байт) может держать сотни МБ native-памяти — GC не торопится его собирать. Решения:
- детерминированное освобождение (`Dispose`/`SafeHandle`) — основное;
- `GC.AddMemoryPressure(size)` / `RemoveMemoryPressure` — runtime увеличивает частоту Gen2 при большом «внешнем» давлении (используется в `System.Drawing.Bitmap`, некоторых обёртках) ⚠️ эвристика внутренняя.

**glibc malloc и контейнеры.** На Linux `malloc` создаёт **арены** (до 8×число ядер для 64-bit), каждый поток может получить свою; фрагментация арен даёт рост RSS без утечек. Известная мера — `MALLOC_ARENA_MAX=2..4` в Docker-образе или замена аллокатора (jemalloc/mimalloc через `LD_PRELOAD`) — измеряйте.

**GC hard limit.** `DOTNET_GCHeapHardLimit`/`GCHeapHardLimitPercent` (по умолчанию 75 % cgroup-лимита в контейнере) ограничивает **только GC heap**. Остальные 25 % — на всё native из списка выше.

## 4. История и сравнение платформ

- **.NET Framework** — `Marshal.AllocHGlobal` (Windows `LocalAlloc`), `SafeHandle` с .NET 2.0, `GC.AddMemoryPressure` с 2.0.
- **.NET Core 3.0** — корректная работа с cgroup-лимитами (heap hard limit), что сделало проблему native-памяти в контейнерах заметной.
- **.NET 6** — `NativeMemory` с явной семантикой C-аллокатора; **.NET 7** — `Clear/Copy/Fill`.
- **.NET 11** — runtime корректно обходит cgroup v2 limits в корне иерархии (reliability fix в official what's-new); C# 15 preview разрешает объявление указателей и `&` без `unsafe` (разыменование — только в `unsafe`).
- Java: off-heap через `ByteBuffer.allocateDirect` (с лимитом `-XX:MaxDirectMemorySize`) и Panama `Arena`/`MemorySegment` (JDK 22) — с явными lifetime-областями; в .NET аналог arena — `SafeHandle` + `using`.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;

// Native-буфер с детерминированным освобождением и подсказкой GC
public sealed unsafe class NativeBuffer : SafeHandle
{
    public readonly nuint Length;
    public NativeBuffer(nuint length) : base(IntPtr.Zero, ownsHandle: true)
    {
        Length = length;
        SetHandle((IntPtr)NativeMemory.AllocZeroed(length));
        if (handle == IntPtr.Zero) throw new OutOfMemoryException();
        GC.AddMemoryPressure((long)length);
    }
    public override bool IsInvalid => handle == IntPtr.Zero;
    public Span<byte> AsSpan() => new((void*)handle, checked((int)Length));
    protected override bool ReleaseHandle()
    {
        NativeMemory.Free((void*)handle);
        GC.RemoveMemoryPressure((long)Length);
        return true;
    }
}

using var buf = new NativeBuffer(64 * 1024 * 1024);   // 64 МБ вне GC heap
buf.AsSpan().Fill(0xFF);
Console.WriteLine(GC.GetGCMemoryInfo().HeapSizeBytes);           // почти не изменился
Console.WriteLine(Environment.WorkingSet);                       // вырос на ~64 МБ
```

`SafeHandle` гарантирует освобождение даже при пропущенном `Dispose` (критический финализатор) и защищает от гонки «handle закрыт во время P/Invoke» (ref counting `DangerousAddRef/Release`).

## 6. Схема

```mermaid
flowchart TB
    WS["Process working set / cgroup memory"]
    WS --> GCH["GC heap (SOH/LOH/POH) ← GCHeapHardLimit"]
    WS --> NAT["Native"]
    NAT --> RT["Runtime: loader heaps, code heap, GC bookkeeping"]
    NAT --> ST["Thread stacks"]
    NAT --> LIB["Native libs: SkiaSharp, ONNX, OpenSSL, msquic"]
    NAT --> EXP["NativeMemory.Alloc / AllocHGlobal"]
    EXP --> SH["SafeHandle.ReleaseHandle → Free"]
    GCH -. "маленькая обёртка держит большой native-буфер" .-> EXP
```

## 7. Частые ошибки

- Освобождать не тем аллокатором (`AllocHGlobal` → `NativeMemory.Free` на Windows — несовместимо; память от native-библиотеки — только её функцией free).
- `IntPtr` вместо `SafeHandle` → утечка при исключении, use-after-free при гонке с финализатором.
- `AddMemoryPressure` без парного `RemoveMemoryPressure` — GC всё время думает, что давление высокое → лишние Gen2.
- Диагностировать OOMKilled по `gc-heap-size` — native не видно.
- Тысячи потоков (sync-over-async, блокирующие вызовы) — стеки съедают сотни МБ.
- Динамическая генерация кода (Expression.Compile, Razor runtime compilation) без кеширования — рост code/loader heap, который не освобождается (кроме collectible ALC).

## 8. Применение в проектах

- **ASP.NET Core:** `System.Drawing`/SkiaSharp/ImageSharp-native, `Microsoft.Data.SqlClient` (SNI на Windows), HTTP/3 (msquic) — источники native-памяти; включайте их в нагрузочные тесты на память.
- **Микросервисы:** в Kubernetes ставьте `resources.limits.memory` с запасом над GC heap; мониторьте `container_memory_working_set_bytes` vs GC-метрики; для glibc-фрагментации — эксперимент с `MALLOC_ARENA_MAX`.
- **Umbraco:** ImageSharp (`ImageSharp.Web`) обработка медиа — пулы и буферы (managed, но большие); Examine/Lucene.NET — memory-mapped индексы (`MMapDirectory`), растут в RSS, но это page cache, а не утечка.
- **Edge AI:** ONNX Runtime/Hailo — тензоры в native; держите их в `SafeHandle`-обёртках с явным lifetime на кадр.

## 9. Практическое задание

1. Запусти пример, снимай `dotnet-counters monitor -n App --counters System.Runtime` — сравни `dotnet.gc.heap...`/`gc-heap-size` и `working-set` ⚠️ имена счётчиков отличаются в .NET 8 (EventCounters) и .NET 9+ (System.Runtime Meter).
2. Утечка: создавай `NativeBuffer` без `Dispose` в цикле — наблюдай, как финализатор SafeHandle и `AddMemoryPressure` сдерживают рост; убери `AddMemoryPressure` и сравни.
3. Linux-контейнер с `--memory=512m`: аллоцируй 200 МБ managed + 300 МБ native → поймай OOMKilled при маленьком GC heap (`docker inspect` → `OOMKilled: true`).
4. `dotnet-dump analyze` → `eeheap -loader`, `eeheap -gc`, `maddress -summary` (новые SOS ⚠️) — разложи память процесса по категориям.

## 10. Senior/Lead вопросы

- Из чего состоит working set .NET-процесса помимо GC heap?
- Почему `GCHeapHardLimit` не спасает от OOMKilled?
- Зачем `SafeHandle`, если есть `IDisposable` + `IntPtr`?
- Что делает `GC.AddMemoryPressure` и когда он вреден?

## 11. Официальные источники

- [NativeMemory class](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.nativememory)
- [SafeHandle](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.safehandle)
- [Runtime configuration options for GC (heap hard limit)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
- [Debug a memory leak tutorial](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-memory-leak)
- [What's new in .NET 11 runtime — reliability fixes](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime#reliability-fixes)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/managed-and-unmanaged-resources|Managed and Unmanaged Resources]] · [[02 — Memory Management/Topics/unsafe-api|Unsafe API]] · [[02 — Memory Management/Topics/memory-t|Memory<T> (MemoryManager)]]
- [[07 — Compilation and Deployment/Topics/native-interop|Native Interop]] · [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[11 — Practical Labs/06--diagnose-memory-leak|Lab 06]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Раскладываю память процесса по категориям.
- [ ] Реализовал native-буфер на `SafeHandle`.
- [ ] Воспроизвёл OOMKilled с маленьким GC heap.
- [ ] Знаю, как мониторить native-память в Kubernetes.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
