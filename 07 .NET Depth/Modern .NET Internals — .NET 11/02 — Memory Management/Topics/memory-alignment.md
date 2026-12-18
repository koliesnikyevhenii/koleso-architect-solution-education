---
title: "Memory Alignment"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Alignment

> [!summary] Коротко
> Значение *выровнено*, если его адрес кратен его размеру (или требуемому выравниванию). CPU читает память блоками (кеш-линии 64 байта, на Apple M — 128), атомарные операции и многие SIMD-инструкции требуют выравнивания. CLR гарантирует: объекты в GC heap выровнены на 8 байт (x64), поля — на натуральный размер, `double`/`long` на x86 — только 4 ⚠️. Всё, что сверх этого (16/32/64 для SIMD, cache line для false sharing), — ваша ответственность. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Alignment становится архитектурным вопросом в трёх местах: **interop/бинарные протоколы** (раскладка должна совпасть с C/сетевым форматом), **конкурентные счётчики** (false sharing съедает масштабируемость на многоядерных серверах) и **SIMD/AI-инференс** (выровненные native-буферы для тензоров). В обычном бизнес-коде — доверяйте runtime.

## 1. Что это такое

- **Natural alignment**: `int` по адресу % 4 == 0, `long`/`double`/ссылка — % 8 == 0 (на x64).
- **Padding**: байты, вставленные компилятором/runtime между полями и в конце структуры, чтобы каждое поле было выровнено, а массив таких struct — тоже.
- **Pack**: `[StructLayout(LayoutKind.Sequential, Pack = 1)]` уменьшает максимальное выравнивание полей (упаковка без padding).
- **Cache line**: минимальная единица обмена между кешем и памятью (64 B на x86/большинстве Arm, 128 B на Apple M-series — точнее, prefetch пары линий ⚠️).

## 2. Зачем это нужно

- **Корректность атомарности**: чтение/запись `long` атомарны только если выровнены и платформа 64-битная; `Interlocked` на невыровненном адресе на Arm64 — исключение/ошибка выравнивания, на x86 — split lock (медленно, может блокировать шину).
- **Производительность**: невыровненное чтение, пересекающее cache line, — две загрузки; SIMD `LoadAligned` на невыровненном адресе → `AccessViolation`/fault.
- **Масштабируемость**: false sharing — разные потоки пишут в разные переменные одной cache line, линия «пинг-понгует» между ядрами (протокол MESI) → падение throughput в разы.

## 3. Как работает под капотом

**GC heap.** Allocator выдаёт объекты с выравниванием 8 байт на 64-bit (`DATA_ALIGNMENT`). Поскольку header лежит по смещению −8, а данные полей начинаются с +8, **первое поле выровнено на 8, но не на 16/32** — для `Vector256<T>` полей alignment 32 не гарантирован. Исключение на x86: массивы `double[]` ≥ 1000 элементов кладутся в LOH ради 8-байтного выравнивания (исторический хак для FPU) ⚠️ актуально только для 32-bit.

**Поля.** Runtime выравнивает каждое поле по его натуральному размеру (≤ 8), struct — по максимальному выравниванию поля; размер struct округляется до кратного выравнивания (иначе второй элемент массива был бы невыровнен).

**Stack.** ABI требует выравнивания `rsp` на 16 байт в точке вызова (Windows x64 и SysV). `stackalloc` и локалы-struct JIT выравнивает соответственно; для `Vector256`-локалов JIT может выравнивать frame на 32 ⚠️.

**Native memory.** `NativeMemory.Alloc` даёт выравнивание `malloc` (обычно 16 байт на 64-bit). Для произвольного — `NativeMemory.AlignedAlloc(size, alignment)` + `AlignedFree` (.NET 6+). POH (`GC.AllocateArray<T>(n, pinned: true)`) даёт фиксированный адрес, но не произвольное выравнивание.

**SIMD.** `Vector128/256/512.Load` (невыровненный) на современном железе почти так же быстр, как выровненный, если не пересекает cache line/page. `LoadAligned`/`LoadAlignedNonTemporal` требуют выравнивания. Типичный приём векторизованных BCL-алгоритмов (`IndexOf`, `SequenceEqual`) — обработать «голову» невыровненно, затем идти выровненными блоками.

## 4. История и сравнение платформ

- **.NET Framework x86**: `long`/`double` поля выровнены лишь на 4 — неатомарные чтения 64-битных значений; отсюда `Interlocked.Read` для `long` на 32-bit.
- **.NET Core 3.0**: hardware intrinsics с `LoadAligned`. **.NET 6**: `NativeMemory.AlignedAlloc`. **.NET 8**: `Vector512`, `[InlineArray]`. BCL сама борется с false sharing ручным padding: например, сегмент `ConcurrentQueue<T>` хранит head/tail в struct `PaddedHeadAndTail` с `[StructLayout(Explicit, Size = 3 * CACHE_LINE_SIZE)]` ⚠️ точные константы зависят от версии.
- **.NET 11**: на Arm64 минимальная планка Windows включает LSE-атомики — атомарные операции короче и быстрее; x64 baseline поднят до x86-64-v2 (официальный what's-new).
- **C/C++**: `alignas`, `#pragma pack`; **Java**: `@Contended` (JDK 8+) для борьбы с false sharing — в .NET аналога-атрибута нет, только ручной padding.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;

// False sharing: два счётчика в одной cache line
class Shared { public long A; public long B; }

// Лечение: разносим по разным линиям (128 байт — с запасом для Apple M / adjacent-line prefetch)
[StructLayout(LayoutKind.Explicit, Size = 256)]
struct Padded { [FieldOffset(128)] public long Value; }

// Pack = 1 для бинарного заголовка протокола
[StructLayout(LayoutKind.Sequential, Pack = 1)]
struct PacketHeader { public byte Version; public uint Length; public ushort Type; } // 7 байт, без padding

unsafe static void AlignedSimd()
{
    nuint size = 1024 * sizeof(float);
    float* p = (float*)NativeMemory.AlignedAlloc(size, 64);
    try
    {
        var v = System.Runtime.Intrinsics.Vector256.LoadAligned(p); // безопасно: адрес % 32 == 0
    }
    finally { NativeMemory.AlignedFree(p); }
}

Console.WriteLine(Marshal.SizeOf<PacketHeader>());              // 7
Console.WriteLine(System.Runtime.CompilerServices.Unsafe.SizeOf<PacketHeader>()); // 7
```

Бенчмарк false sharing: два потока делают `Interlocked.Increment(ref shared.A)` и `(ref shared.B)` vs по отдельным `Padded` — на 8+ ядрах разница часто 3–10× ⚠️ зависит от CPU.

## 6. Схема

```mermaid
flowchart TB
    subgraph L1["Cache line 64 B (Shared)"]
        A["A (ядро 1 пишет)"]
        B["B (ядро 2 пишет)"]
    end
    C1["Core 1 L1"] <-- "invalidate / RFO" --> L1
    C2["Core 2 L1"] <-- "invalidate / RFO" --> L1
    subgraph OK["Padded: разные линии"]
        PA["A в линии N"]
        PB["B в линии N+2"]
    end
```

## 7. Частые ошибки

- `Pack = 1` «для экономии памяти» в managed-коде — невыровненный доступ к полям, медленнее и неатомарно.
- `LoadAligned` на указателе из `fixed (float* p = array)` — массив в heap выровнен лишь на 8.
- Борьба с false sharing на счётчиках, которые и так не горячие (измеряйте!).
- Предположение, что `long`-поле всегда атомарно читается — на 32-bit процессе нет.
- Невыровненный `Unsafe.Read<T>` на Arm32/старых Arm — `DataMisalignedException`; используйте `Unsafe.ReadUnaligned<T>` / `BinaryPrimitives`.

## 8. Применение в проектах

- **ASP.NET Core:** парсинг бинарных протоколов (gRPC frames, custom TCP в Kestrel connection middleware) — `BinaryPrimitives.ReadUInt32BigEndian(span)` вместо cast-ов указателей: корректно при любом выравнивании и endianness.
- **Микросервисы:** счётчики rate limiting / метрик в высоконагруженном сервисе — per-core/striped счётчики с padding (как в `System.Threading.RateLimiting` и `Meter` внутренностях) вместо одного `Interlocked` поля.
- **Umbraco:** почти не встречается; актуально лишь в кастомных медиа-обработчиках (ресайз изображений, SIMD) и interop с native-библиотеками (libvips, ImageSharp уже делает это сам).
- **Edge AI / робототехника:** буферы кадров и тензоров для native-инференса (ONNX Runtime, Hailo SDK) — `AlignedAlloc(…, 64)`.

## 9. Практическое задание

1. BenchmarkDotNet: 2/4/8 потоков, `Interlocked.Increment` по полям `Shared` vs `Padded[]`. Запиши throughput и количество ядер.
2. Напечатай `Unsafe.SizeOf` и `Marshal.SizeOf` для `PacketHeader` с `Pack = 1/2/4/8`.
3. `fixed (float* p = new float[1024])` — выведи `(nuint)p % 32` много раз: увидишь, что 32-байтное выравнивание не гарантировано.
4. Linux: `perf c2c record`/`report` на бенчмарке false sharing (опционально) — увидеть HITM-события.

## 10. Senior/Lead вопросы

- Почему поля объекта в .NET не выровнены на 16/32 и как получить такой буфер?
- Как false sharing проявляется в метриках (CPU 100 %, throughput не растёт с ядрами)?
- Когда `Pack = 1` оправдан?
- Чем `ReadUnaligned` безопаснее `*(int*)p`?

## 11. Официальные источники

- [StructLayoutAttribute.Pack](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.structlayoutattribute.pack)
- [NativeMemory.AlignedAlloc](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.nativememory.alignedalloc)
- [What's new in .NET 11 runtime — minimum hardware requirements](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Intel® 64 and IA-32 Optimization Reference Manual — alignment, split loads](https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[02 — Memory Management/Topics/native-memory|Native Memory]]
- [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]] · [[04 — JIT Compiler/Topics/simd|SIMD]] · [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP — SIMD и векторизация]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю natural alignment, padding и Pack.
- [ ] Воспроизвёл false sharing и устранил его.
- [ ] Знаю гарантии выравнивания GC heap и как получить выровненный native-буфер.
- [ ] Использую `BinaryPrimitives`/`ReadUnaligned` для протоколов.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
