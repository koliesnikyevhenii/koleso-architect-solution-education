---
title: "Memory<T>"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory<T>

> [!summary] Коротко
> `Memory<T>` — обычный (не ref) `readonly struct` из **`object? _object` + `int _index` + `int _length`**. Вместо byref он хранит ссылку на *владельца* памяти (массив, строку или `MemoryManager<T>`) и смещение, поэтому может жить в heap, в полях и переживать `await`. За это платим: `.Span` — не бесплатное свойство, а диспетчеризация по типу владельца. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!note] Разделение с курсом «Метапрограммирование»
> Правила владения (`IMemoryOwner<T>`, кто вызывает `Dispose`), `ReadOnlySequence<T>`, `IBufferWriter<T>` разобраны в [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Мета-курс, урок 2]]; потоковый I/O — в [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP, урок 3]]. Здесь — внутреннее устройство и цена.

> [!tip] Архитектору
> `Memory<T>` — тип **границ асинхронных API** (`Stream.ReadAsync(Memory<byte>)`, `PipeWriter`, сокеты). Но сам по себе он не говорит, *кто владеет* буфером. В публичных контрактах фиксируйте ownership явно: `IMemoryOwner<T>` при передаче владения, `ReadOnlyMemory<T>` + документированный lifetime при заимствовании.

## 1. Что это такое

```csharp
public readonly struct Memory<T>
{
    private readonly object? _object; // T[] | string (для ReadOnlyMemory<char>) | MemoryManager<T>
    private readonly int _index;      // смещение; старший бит — служебный флаг ⚠️ (pre-pinned)
    private readonly int _length;
}
```

16 байт на x64. Операции: `Slice` (новые index/length, без копии), `Span` (получить окно для синхронной работы), `Pin()` → `MemoryHandle` (закрепить и получить `void*`), `ToArray()`, `TryCopyTo`. `ReadOnlyMemory<T>` — та же структура, `MemoryMarshal.AsMemory` снимает readonly.

## 2. Зачем это нужно

`Span<T>` нельзя передать через `await` (byref в state machine попал бы в heap). `Memory<T>` хранит не указатель, а **ссылку на объект** + смещение — GC отслеживает её как обычную ссылку, компактификация безопасна. Поэтому асинхронный I/O построен на `Memory<T>`, а внутри каждого синхронного шага берётся `.Span`.

## 3. Как работает под капотом

**`.Span` getter** (упрощённо по `Memory.cs`):
1. `_object == null` → `default`.
2. Сначала быстрые точные проверки `_object.GetType() == typeof(string)` / `T[]`; иначе `_object` — наследник абстрактного `MemoryManager<T>` → `manager.GetSpan().Slice(_index, _length)` — **виртуальный вызов** ⚠️ порядок проверок зависит от версии.
3. Для `T[]` или `string`: `ref Unsafe.Add(ref MemoryMarshal.GetArrayDataReference(...), _index)` + длина.
Плюс проверка диапазона. Итого — несколько ns и ветвление; в горячем цикле берите `.Span` **один раз** до цикла.

**`MemoryManager<T>`** — абстрактный класс для «чужой» памяти: native буферы, memory-mapped files, пулы. Методы: `GetSpan()`, `Pin(int)`, `Unpin()`, `Dispose(bool)`. Реализует `IMemoryOwner<T>`. `Memory` поверх manager'а — единственный способ отдать native-память в async API.

**`Pin()`.** Для массива — `GCHandle.Alloc(array, GCHandleType.Pinned)` (если массив не из POH) и указатель на элемент `_index`; `MemoryHandle.Dispose()` освобождает handle. Для manager'а — `manager.Pin()`. Pinned handle мешает compact (фрагментация) — держать коротко. Если массив создан `GC.AllocateArray<T>(n, pinned: true)` (POH, .NET 5+), закрепление фактически бесплатно.

**`ReadOnlyMemory<char>` над строкой**: `string.AsMemory()` хранит саму строку в `_object` — подстрока без аллокации, которая может жить в полях (в отличие от `ReadOnlySpan<char>`).

**`MemoryMarshal.TryGetArray(memory, out ArraySegment<T>)`** — обратная дорога к legacy API, принимающим `byte[]`+offset (работает только для array-backed памяти).

## 4. История и сравнение платформ

- **.NET Core 2.1** — `Memory<T>`, `IMemoryOwner<T>`, `MemoryPool<T>`, `MemoryManager<T>` вместе со Span; netstandard2.0 — через пакет `System.Memory`.
- **.NET Core 3.0** — `System.IO.Pipelines` и Kestrel целиком на `Memory<byte>`/`ReadOnlySequence<byte>`.
- **.NET 5** — POH и `GC.AllocateArray(pinned: true)`: дешёвый `Pin()` для пулов Kestrel.
- **.NET 11 (libraries)** — новые адаптеры поверх Memory: `ReadOnlyMemoryStream`, `WritableMemoryStream`, `ReadOnlySequenceStream`, `StringStream` (по официальному what's-new libraries) — меньше копирования `ToArray()` → `MemoryStream`.
- Java: `ByteBuffer` (heap/direct) объединяет span+memory+position; в .NET роли разделены и типобезопасны.

## 5. Пример C# / IL

```csharp
using System.Buffers;
using System.Runtime.InteropServices;

// Native-память в async API через MemoryManager
sealed unsafe class NativeMemoryManager : MemoryManager<byte>
{
    private byte* _ptr; private readonly int _length;
    public NativeMemoryManager(int length) { _length = length; _ptr = (byte*)NativeMemory.Alloc((nuint)length); }
    public override Span<byte> GetSpan() => new(_ptr, _length);
    public override MemoryHandle Pin(int elementIndex = 0) => new(_ptr + elementIndex); // уже не двигается
    public override void Unpin() { }
    protected override void Dispose(bool disposing)
    {
        if (_ptr != null) { NativeMemory.Free(_ptr); _ptr = null; }
    }
}

static async Task<int> ReadHeaderAsync(Stream s, Memory<byte> buffer, CancellationToken ct)
{
    int read = await s.ReadAsync(buffer[..16], ct);  // Memory переживает await
    Span<byte> span = buffer.Span;                    // один раз, после await
    return span[0] | (span[1] << 8);
}

using var owner = new NativeMemoryManager(4096);
await ReadHeaderAsync(File.OpenRead("data.bin"), owner.Memory, default);
```

В IL `buffer.Span` — `call instance valuetype Span<!0> Memory<!0>::get_Span()`; в asm видны сравнение `_object` с null, проверка типа (`MemoryManager`), ветка с `callvirt GetSpan`.

## 6. Схема

```mermaid
flowchart TB
    M["Memory<T>: _object | _index | _length"]
    M -->|"T[]"| A["array → ref data + index"]
    M -->|"string"| S["string → ref _firstChar + index (только ReadOnlyMemory<char>)"]
    M -->|"MemoryManager<T>"| MM["virtual GetSpan() → native / MMF / custom"]
    A --> SP["Span<T> (на стеке, синхронно)"]
    S --> SP
    MM --> SP
    M -->|"Pin()"| H["MemoryHandle: GCHandle pinned / manager.Pin"]
```

## 7. Частые ошибки

- `.Span` внутри цикла → лишние проверки типа на каждой итерации.
- Хранить `Memory<T>` из `ArrayPool`/`MemoryPool` после возврата буфера — use-after-return: данные другого запроса (утечка PII между запросами!).
- `Pin()` без `Dispose` у `MemoryHandle` → вечный pinned handle, фрагментация Gen0/Gen1.
- Считать, что `ReadOnlyMemory<T>` иммутабелен — это только запрет записи через *этот* view.
- `MemoryMarshal.TryGetArray` — ожидать успеха для native-памяти (вернёт false).

## 8. Применение в проектах

- **ASP.NET Core:** `HttpRequest.BodyReader` (`PipeReader`) отдаёт `ReadOnlySequence<byte>` из сегментов `Memory<byte>` пула Kestrel; `HttpResponse.BodyWriter.GetMemory()` → записываете и `Advance`. Буфер принадлежит Kestrel до `AdvanceTo` — нельзя сохранять.
- **Микросервисы:** клиенты RabbitMQ.Client 7 (`ReadOnlyMemory<byte> Body` в `BasicDeliverEventArgs`) — тело валидно **только внутри обработчика**; при асинхронной обработке копируйте (`ToArray()` или в пул).
- **Umbraco:** загрузка медиа/импорт CSV — `Stream.ReadAsync(Memory<byte>)` с арендованным буфером вместо `ReadAllBytes`.

## 9. Практическое задание

1. BenchmarkDotNet: сумма байт 1 МБ: `memory.Span` в цикле vs один раз до цикла vs `byte[]` напрямую. `[DisassemblyDiagnoser]` — увидеть проверку типа.
2. Реализуй `NativeMemoryManager` выше, передай в `FileStream.ReadAsync`, проверь утечки через `dotnet-counters` (`working-set`) при забытом `Dispose`.
3. `string.AsMemory()` в поле класса и `Slice` — подтверди 0 B Allocated против `Substring`.
4. Запусти `Pin()` без `Dispose` в цикле на 100k итераций, `dotnet-counters monitor --counters System.Runtime` — смотри `gc-pinned-object-count`/фрагментацию ⚠️ имя счётчика в .NET 9+ (`dotnet.gc.pinned_objects`?) проверь.

## 10. Senior/Lead вопросы

- Почему `Memory<T>` может пережить `await`, а `Span<T>` нет — на уровне GC?
- Сколько стоит `.Span` и из чего это складывается?
- Как отдать native-буфер в `Stream.WriteAsync` без копирования?
- Кто владеет `ReadOnlyMemory<byte>` в обработчике брокера сообщений и что будет при асинхронной обработке?

## 11. Официальные источники

- [Memory<T> and Span<T> usage guidelines](https://learn.microsoft.com/en-us/dotnet/standard/memory-and-spans/memory-t-usage-guidelines)
- [MemoryManager<T>](https://learn.microsoft.com/en-us/dotnet/api/system.buffers.memorymanager-1)
- [Memory<T> source (source.dot.net)](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Memory.cs)
- [What's new in .NET 11 libraries](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/libraries)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/memorypool-t|MemoryPool<T>]] · [[02 — Memory Management/Topics/native-memory|Native Memory]]
- [[03 — Garbage Collector/Topics/pinned-object-heap|Pinned Object Heap]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую три варианта `_object` и путь `.Span`.
- [ ] Реализовал `MemoryManager<T>` над native-памятью.
- [ ] Понимаю, почему pinning через `Memory.Pin` опасен для GC.
- [ ] Формулирую правила ownership для API команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
