[[01 — Span и ReadOnlySpan изнутри|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Zero-allocation parsing]]

# Урок 2 — Memory, владение буферами и ReadOnlySequence

> [!summary] Коротко
> `Memory<T>` — «span, который можно хранить»: обычная структура (объект + смещение + длина), живёт в полях, коллекциях и переживает `await`; когда нужно работать — берёшь `.Span`. Главная проблема с пулом буферов — **владение**: кто и когда возвращает буфер. Её решают `IMemoryOwner<T>` (`Dispose` = вернуть) и чёткие правила контракта API. Данные из нескольких буферов представлены `ReadOnlySequence<T>`.

## Цель

Уметь выбирать между `Span<T>`, `Memory<T>`, `ArraySegment<T>`, `IMemoryOwner<T>`; проектировать API с понятным владением буфером; работать с `ReadOnlySequence<T>`; знать, когда писать свой `MemoryManager<T>`.

## Термины

- **`Memory<T>` / `ReadOnlyMemory<T>`** — хранимое окно на память ([[memory-t]]).
- **`IMemoryOwner<T>`** — владелец буфера; `Dispose()` возвращает его в пул ([[memorypool-t]]).
- **`MemoryPool<T>`** — пул, выдающий `IMemoryOwner<T>`.
- **`MemoryManager<T>`** — базовый класс, позволяющий обернуть в `Memory<T>` нестандартную память (native, memory-mapped).
- **`ReadOnlySequence<T>`** — связный список сегментов (`ReadOnlySequenceSegment<T>`), один логический буфер.
- **`SequencePosition`** — позиция внутри последовательности.
- **Ownership / lease** — правило «кто вернёт буфер»: владелец, арендатор, потребитель.
- **`IBufferWriter<T>`** — контракт «дай мне место для записи» (`GetSpan`/`Advance`); его реализуют `ArrayBufferWriter<T>`, `PipeWriter`.

## Теория

### Что выбрать

| Тип | Где живёт | Переживает `await` | Когда |
|---|---|---|---|
| `Span<T>` | Только стек | ❌ | Синхронная обработка, hot path |
| `Memory<T>` | Где угодно | ✅ | Async API, поля, очереди |
| `ArraySegment<T>` | Где угодно | ✅ | Legacy API (сокеты в .NET Framework) |
| `IMemoryOwner<T>` | Где угодно | ✅ | Нужно передать **ответственность за возврат** |
| `ReadOnlySequence<T>` | Где угодно | ✅ | Данные в нескольких буферах (Pipelines, сеть) |

### Правила владения (из гайдлайнов .NET)

```mermaid
flowchart LR
    A["Метод принимает Span/Memory"] -->|"заимствует на время вызова"| B["Не хранит после возврата<br/>(для Memory — до завершения Task)"]
    C["Метод принимает IMemoryOwner"] -->|"передача владения"| D["Теперь ОН обязан Dispose"]
    E["Метод возвращает IMemoryOwner"] -->|"вызывающий — владелец"| F["using var owner = ..."]
```

1. Получил `Span<T>`/`Memory<T>` в параметре — **не сохраняй** его после окончания метода (или Task).
2. Получил `IMemoryOwner<T>` — ты владелец и обязан вызвать `Dispose` ровно один раз.
3. Отдал `IMemoryOwner<T>` — больше не трогай буфер.
4. Не используй `Memory<T>` после `Dispose` владельца — use-after-free без исключения.

### Как устроен `ReadOnlySequence<T>`

```mermaid
flowchart LR
    S1["Segment 1<br/>'1,42,99.5\n2,1'"] --> S2["Segment 2<br/>'7,12.0\n3,4'"] --> S3["Segment 3<br/>'2,50.25\n'"]
```

Строка `2,17,12.0` разорвана между сегментами — `SequenceReader<T>` прозрачно склеивает чтение, а `IsSingleSegment`/`FirstSpan` дают быстрый путь, когда всё в одном куске.

## Практика (C#)

Async API на `Memory<T>`:

```csharp
public interface IChunkProcessor
{
    // Контракт: реализация НЕ хранит chunk после завершения ValueTask
    ValueTask ProcessAsync(ReadOnlyMemory<byte> chunk, CancellationToken ct);
}

public sealed class HashingProcessor : IChunkProcessor
{
    private readonly IncrementalHash _hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);

    public ValueTask ProcessAsync(ReadOnlyMemory<byte> chunk, CancellationToken ct)
    {
        _hash.AppendData(chunk.Span);   // .Span — только в синхронной части
        return ValueTask.CompletedTask;
    }
}
```

Передача владения через очередь — буфер возвращается тем, кто его обработал:

```csharp
var channel = Channel.CreateBounded<(IMemoryOwner<byte> Owner, int Length)>(8);

// producer
IMemoryOwner<byte> owner = MemoryPool<byte>.Shared.Rent(64 * 1024);
int read = await stream.ReadAsync(owner.Memory, ct);
await channel.Writer.WriteAsync((owner, read), ct);       // владение передано — больше не трогаем

// consumer
await foreach (var (o, len) in channel.Reader.ReadAllAsync(ct))
{
    using (o)                                              // возврат в пул ровно один раз
    {
        Process(o.Memory.Span[..len]);
    }
}
```

`IBufferWriter<T>` — запись без промежуточных массивов:

```csharp
static void WriteCsvRow(IBufferWriter<byte> writer, long id, decimal amount)
{
    Span<byte> span = writer.GetSpan(64);                   // «дай минимум 64 байта»
    int written = 0;
    id.TryFormat(span, out int w, provider: CultureInfo.InvariantCulture); written += w;
    span[written++] = (byte)',';
    amount.TryFormat(span[written..], out w, "F2", CultureInfo.InvariantCulture); written += w;
    span[written++] = (byte)'\n';
    writer.Advance(written);                                 // «я записал столько»
}

var buffer = new ArrayBufferWriter<byte>();
WriteCsvRow(buffer, 1, 99.5m);
// buffer.WrittenSpan → в файл/сокет; или PipeWriter — то же API для сети
```

Разбор `ReadOnlySequence<byte>` с быстрым путём:

```csharp
static long SumLine(ReadOnlySequence<byte> line)
{
    if (line.IsSingleSegment)
        return SumSpan(line.FirstSpan);                      // 99 % случаев

    Span<byte> tmp = line.Length <= 256 ? stackalloc byte[(int)line.Length] : new byte[line.Length];
    line.CopyTo(tmp);                                        // редкий разрыв — склеиваем
    return SumSpan(tmp);
}
```

## Грабли

> [!warning] Двойной `Dispose` / `Return`
> Буфер вернули дважды — пул выдаст его **двум** арендаторам одновременно. Никакой ошибки, только порча данных. Возврат — в одном месте, обычно `using`.

> [!warning] `Memory<T>.Span` в цикле
> `.Span` у `Memory<T>` не бесплатный (проверка типа владельца). В hot path получи span один раз до цикла.

> [!warning] `MemoryPool<T>.Shared.Rent` возвращает буфер **не меньше**
> Как и `ArrayPool`, длина может быть больше запрошенной. Храни реальную длину данных.

> [!warning] Хранение `Memory<T>` из параметра в поле
> Компилятор разрешит (это обычная структура), но вызывающий может вернуть буфер в пул сразу после вызова. Нужна явная копия (`ToArray()`) или передача `IMemoryOwner<T>`.

## Самопроверка

> [!question]- Когда принимать `IMemoryOwner<T>`, а когда `Memory<T>`?
> `Memory<T>` — метод только заимствует буфер на время работы. `IMemoryOwner<T>` — метод (или его фоновая задача) будет использовать буфер дольше и сам отвечает за возврат.

> [!question]- Что такое `IBufferWriter<T>` и где его используют в BCL?
> Абстракция «выдай мне место, я запишу и сообщу сколько». `Utf8JsonWriter`, `PipeWriter`, `ArrayBufferWriter<T>`, сериализаторы Protobuf/MessagePack — пишут без промежуточных массивов.

> [!question]- Почему у `ReadOnlySequence<T>` есть `IsSingleSegment` и `FirstSpan`?
> Быстрый путь: в большинстве случаев данные в одном сегменте, и можно работать с одним `ReadOnlySpan<T>` без накладных расходов на обход сегментов.

## Задание

- [ ] Спроектировать интерфейс компонента, который принимает буфер и обрабатывает его в фоне; явно описать владение в XML-doc.
- [ ] Написать CSV-writer на `IBufferWriter<byte>` и сравнить через BenchmarkDotNet со `StreamWriter.WriteLine($"…")`.
- [ ] Специально вызвать двойной возврат буфера в пул и увидеть порчу данных в тесте.
