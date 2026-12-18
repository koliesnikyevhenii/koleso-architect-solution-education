---
title: "MemoryPool<T>"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# MemoryPool<T>

> [!summary] Коротко
> `MemoryPool<T>` — абстракция пула, которая выдаёт не массив, а **`IMemoryOwner<T>`**: объект-владелец с `Memory<T>` и `Dispose()` для возврата. `MemoryPool<T>.Shared` — тонкая обёртка над `ArrayPool<T>.Shared` (`ArrayMemoryPool<T>`). Главная реализация в реальном мире — **Kestrel `PinnedBlockMemoryPool`**: блоки по 4 КБ из Pinned Object Heap, а с .NET 10 — с автоматическим вытеснением простаивающей памяти. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Выбор между `ArrayPool` и `MemoryPool` — это выбор **модели владения**: `MemoryPool` делает владение объектом (`IMemoryOwner` можно передать, сохранить, вернуть через `using`), ценой одной маленькой аллокации owner'а на аренду. Для транспортов и pipelines (где буфер уходит в native I/O и должен быть закреплён) нужен пул pinned-блоков — как в Kestrel.

## 1. Что это такое

```csharp
public abstract class MemoryPool<T> : IDisposable
{
    public static MemoryPool<T> Shared { get; }       // ArrayMemoryPool<T>
    public abstract int MaxBufferSize { get; }
    public abstract IMemoryOwner<T> Rent(int minBufferSize = -1);
}
public interface IMemoryOwner<T> : IDisposable { Memory<T> Memory { get; } }
```

Контракт владения (из гайдлайнов .NET): у буфера в каждый момент **один владелец**; владелец обязан вызвать `Dispose`; после передачи владения прежний владелец не трогает `Memory`.

## 2. Зачем это нужно

- Передать арендованный буфер через асинхронные границы и между компонентами, не теряя ответственность за возврат (`ArrayPool` возвращает «голый» массив — кто вернёт?).
- Абстрагировать **происхождение** памяти: массив, pinned-блок, native-память (через `MemoryManager<T>`), slab'ы.
- Строить `System.IO.Pipelines`: `Pipe` арендует сегменты у `MemoryPool<byte>` (`PipeOptions.Pool`).

## 3. Как работает под капотом

**`ArrayMemoryPool<T>` (`MemoryPool<T>.Shared`).**
- `Rent(-1)` → размер по умолчанию ≈ 4096 байт (`1 + 4095 / sizeof(T)` элементов) ⚠️ сверить с source.
- Создаёт `ArrayMemoryPoolBuffer` (класс — **аллокация ~32 байт на каждый Rent**), внутри — массив из `ArrayPool<T>.Shared.Rent`.
- `Memory` — весь массив (может быть больше запрошенного!). `Dispose` → `ArrayPool.Return`, повторный `Dispose` безопасен, доступ к `Memory` после — `ObjectDisposedException`.
- `MaxBufferSize` = `Array.MaxLength`.

**Kestrel `PinnedBlockMemoryPool`** (`src/Shared/Buffers.MemoryPool` в aspnetcore):
- Фиксированный размер блока **4096 байт**; `Rent(n > 4096)` → `ArgumentOutOfRangeException` — Pipelines всегда работает 4К-сегментами.
- Блоки — срезы массивов, выделенных через `GC.AllocateUninitializedArray<byte>(…, pinned: true)` в **POH** (.NET 5+): буфер можно отдавать в сокет/`WSASend`/io_uring без `GCHandle` и без фрагментации SOH.
- Возвращённые блоки — в `ConcurrentQueue<MemoryPoolBlock>`; `MemoryPoolBlock` сам является `IMemoryOwner<byte>` и переиспользуется (owner тоже пулится — нет аллокации на аренду).
- **.NET 10: eviction.** Kestrel, IIS и HTTP.sys периодически (по heartbeat) освобождают простаивающие блоки: по исходникам — после ~10 с простоя, за проход ≈5 % блоков (минимум 10) ⚠️ детали реализации, могут меняться. До .NET 10 пул только рос — после пика нагрузки working set не возвращался.
- `IMemoryPoolFactory<byte>` (.NET 10) — фабрика пулов в DI, позволяющая своим компонентам получить такой же пул ⚠️ проверь публичность API; метрики пула (`aspnetcore.memory_pool.*`) — ⚠️ имена проверить.

**Pipelines.** `Pipe` держит связный список `BufferSegment` поверх `IMemoryOwner<byte>` из пула; `PipeWriter.GetMemory(sizeHint)` → сегмент; `PipeReader.AdvanceTo(consumed)` возвращает полностью прочитанные сегменты в пул. Отсюда правило: данные из `ReadResult.Buffer` валидны **только до** `AdvanceTo`.

## 4. История и сравнение платформ

- **.NET Core 2.1** — `MemoryPool<T>`, `IMemoryOwner<T>`, Kestrel `SlabMemoryPool` (slab'ы 128 КБ, закреплённые `GCHandle`).
- **.NET 5** — POH, Kestrel переходит на `PinnedBlockMemoryPool` поверх POH.
- **.NET 10** — eviction простаивающей памяти в Kestrel/IIS/HTTP.sys.
- **.NET 11** — изменений в what's-new не отмечено ⚠️.
- Netty (Java) — `PooledByteBufAllocator` с arena/chunk/page; идея та же: пул direct (неперемещаемых) буферов для I/O.

## 5. Пример C# / IL

```csharp
using System.Buffers;
using System.IO.Pipelines;

// Передача владения через границу компонентов
sealed class OutboundMessage(IMemoryOwner<byte> owner, int length) : IDisposable
{
    public ReadOnlyMemory<byte> Payload => owner.Memory[..length];
    public void Dispose() => owner.Dispose();           // единственный владелец
}

static OutboundMessage Serialize<T>(T value)
{
    var owner = MemoryPool<byte>.Shared.Rent(16 * 1024);
    try
    {
        var writer = new System.Text.Json.Utf8JsonWriter(new FixedBufferWriter(owner.Memory));
        System.Text.Json.JsonSerializer.Serialize(writer, value);
        writer.Flush();
        return new OutboundMessage(owner, (int)writer.BytesCommitted); // владение передано
    }
    catch { owner.Dispose(); throw; }
}

// Pipe со своим пулом
var pipe = new Pipe(new PipeOptions(pool: MemoryPool<byte>.Shared, minimumSegmentSize: 4096));

sealed class FixedBufferWriter(Memory<byte> mem) : IBufferWriter<byte>
{
    private int _written;
    public void Advance(int count) => _written += count;
    public Memory<byte> GetMemory(int sizeHint = 0) => mem[_written..];
    public Span<byte> GetSpan(int sizeHint = 0) => mem.Span[_written..];
}
```

## 6. Схема

```mermaid
flowchart LR
    subgraph Shared["MemoryPool<T>.Shared"]
        AMP["ArrayMemoryPool"] --> AP["ArrayPool<T>.Shared"]
        AMP --> OWN["new ArrayMemoryPoolBuffer (owner, аллокация)"]
    end
    subgraph Kestrel["Kestrel"]
        PB["PinnedBlockMemoryPool"] --> POH["POH slabs → блоки 4 KB"]
        PB --> Q["ConcurrentQueue<MemoryPoolBlock>"]
        HB["Heartbeat (.NET 10)"] -- "evict idle blocks" --> Q
    end
    PIPE["Pipe / PipeReader / PipeWriter"] --> PB
    SOCK["Socket I/O"] --> PIPE
```

## 7. Частые ошибки

- Забыть `Dispose` у `IMemoryOwner` — буфер не вернётся в пул (не утечка памяти, но промахи пула).
- Сохранять `owner.Memory` после `Dispose` или после передачи владения.
- Использовать `owner.Memory.Length` как длину данных — она ≥ запрошенной.
- Пытаться арендовать > 4 КБ у Kestrel-пула (`ArgumentOutOfRangeException`) — используйте `ArrayPool`.
- Хранить `ReadResult.Buffer` после `AdvanceTo` — сегменты уже в пуле и перезаписываются другими соединениями.

## 8. Применение в проектах

- **ASP.NET Core:** понимание PinnedBlockMemoryPool объясняет «необъяснимый» рост `working set` после всплеска соединений на .NET 8/9 и его возврат на .NET 10+. Свой код на `BodyReader`/`BodyWriter` работает с блоками этого пула.
- **Микросервисы:** кастомные TCP/WebSocket-шлюзы (телеметрия устройств, ESP32 → .NET сервер) на `System.IO.Pipelines` + `SocketConnectionContextFactory` — переиспользуют Kestrel-транспорт и его пул.
- **Umbraco:** напрямую почти не используется; важно при оценке памяти хостинга (пул Kestrel + кеш контента) и при переходе Umbraco 13 (.NET 8) → 17 (.NET 10) — eviction меняет профиль памяти.

## 9. Практическое задание

1. BenchmarkDotNet: `MemoryPool<byte>.Shared.Rent(4096)` + `Dispose` vs `ArrayPool<byte>.Shared.Rent/Return` — увидеть ~32 B Allocated у первого.
2. Минимальный API на .NET 9 и .NET 10/11: нагрузка 10 000 соединений `bombardier -c 10000 -d 60s`, затем простой 2 минуты; снимать `dotnet-counters monitor -n App --counters System.Runtime,Microsoft.AspNetCore.Server.Kestrel` — сравнить возврат working set / POH size.
3. `dotnet-gcdump collect` во время пика — найти `MemoryPoolBlock` и массивы POH.
4. Напиши `OutboundMessage` и тест, который ловит двойной `Dispose`/use-after-dispose.

## 10. Senior/Lead вопросы

- Чем `IMemoryOwner<T>` лучше голого массива из `ArrayPool` для API между компонентами?
- Почему Kestrel пулит pinned 4K-блоки в POH, а не использует `ArrayPool`?
- Что изменилось в .NET 10 для памяти Kestrel и как это проверить?
- Как связано правило «не держать `ReadResult.Buffer` после `AdvanceTo`» с пулом?

## 11. Официальные источники

- [MemoryPool<T> — API](https://learn.microsoft.com/en-us/dotnet/api/system.buffers.memorypool-1)
- [Memory<T> and Span<T> usage guidelines (ownership rules)](https://learn.microsoft.com/en-us/dotnet/standard/memory-and-spans/memory-t-usage-guidelines)
- [System.IO.Pipelines](https://learn.microsoft.com/en-us/dotnet/standard/io/pipelines)
- [PinnedBlockMemoryPool.cs (source.dot.net)](https://source.dot.net/Microsoft.AspNetCore.Server.Kestrel.Transport.Quic/src/aspnetcore/src/Shared/Buffers.MemoryPool/PinnedBlockMemoryPool.cs.html)
- [What's new in ASP.NET Core 10 — memory pool eviction](https://learn.microsoft.com/en-us/aspnet/core/release-notes/aspnetcore-10.0)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]] · [[02 — Memory Management/Topics/memory-t|Memory<T>]]
- [[03 — Garbage Collector/Topics/pinned-object-heap|Pinned Object Heap]]
- [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP, урок 3 — Pipelines на практике]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю разницу ArrayPool vs MemoryPool через ownership.
- [ ] Знаю устройство PinnedBlockMemoryPool и eviction в .NET 10.
- [ ] Измерил профиль памяти Kestrel после пика.
- [ ] Реализовал передачу владения через `IMemoryOwner`.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
