[[02 — Память без аллокаций — Span, пулы, строки|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Sylvan.Data.Csv — основы]]

# Урок 3 — Потоковый I/O: Stream, Pipelines, IAsyncEnumerable

> [!summary] Коротко
> **Streaming** = данные идут через процесс порциями, память не зависит от размера входа. В .NET это `Stream` (+ правильные `FileStreamOptions`), `System.IO.Pipelines` для разбора бинарных/текстовых протоколов с пулом буферов, `IAsyncEnumerable<T>` для потоковой выдачи записей и сквозная потоковость: **HTTP/Blob → GZip → парсер → БД** без промежуточных файлов и `byte[]` на весь объём.

## Цель

Уметь прочитать файл/поток любого размера при константной памяти, правильно настроить буферы и выбрать между `StreamReader`, `PipeReader`, `RandomAccess` и memory-mapped files.

## Термины

- **`Stream`** — базовая абстракция последовательности байт. Композиция: `FileStream` → `GZipStream` → `StreamReader`.
- **`FileStreamOptions`** (.NET 6) — `BufferSize`, `Options` (`SequentialScan`, `Asynchronous`), `PreallocationSize`.
- **`System.IO.Pipelines`** — `PipeReader`/`PipeWriter`: буферы из пула, разбор без копирования, явный учёт `consumed`/`examined`.
- **`ReadOnlySequence<T>`** — данные, которые могут лежать в нескольких несмежных сегментах.
- **`SequenceReader<T>`** — удобный разбор `ReadOnlySequence<T>` (`TryReadTo`, `TryRead`).
- **`IAsyncEnumerable<T>`** — асинхронный поток элементов (`await foreach`), естественный стрим записей из метода.
- **`RandomAccess`** (.NET 6) — чтение/запись по смещению без позиции потока, удобно для параллельного чтения кусков файла.
- **Memory-mapped file** — файл, отображённый в адресное пространство; ОС подгружает страницы по требованию.
- **`HttpCompletionOption.ResponseHeadersRead`** — не буферизовать ответ HTTP целиком.

## Теория

### Сквозной поток без промежуточных копий

```mermaid
flowchart LR
    S3[Blob / S3 / HTTP<br/>OpenReadAsync] --> GZ[GZipStream /<br/>ZstdStream]
    GZ --> TR[StreamReader<br/>UTF-8 → char]
    TR --> CSV[CsvDataReader<br/>Sylvan]
    CSV --> DB[SqlBulkCopy<br/>WriteToServerAsync]
    style S3 fill:#eef
    style DB fill:#efe
```

Ни на одном шаге нет «весь файл в памяти». Память ≈ сумма буферов (десятки–сотни KB).

### Что выбрать

| Сценарий | Инструмент |
|---|---|
| Текст/CSV/JSON Lines, нужен готовый парсер | `StreamReader` → парсер (Sylvan, `JsonSerializer.DeserializeAsyncEnumerable`) |
| Свой бинарный или текстовый протокол, максимум скорости | `PipeReader` + `SequenceReader<byte>` |
| Отдать записи наружу лениво | `IAsyncEnumerable<T>` |
| Параллельно читать разные части огромного файла | `RandomAccess.ReadAsync(handle, buffer, offset)` |
| Случайный доступ к огромному бинарному файлу (индексы) | `MemoryMappedFile` |
| Скачать большой файл по HTTP | `GetAsync(url, HttpCompletionOption.ResponseHeadersRead)` + `ReadAsStreamAsync` |

### Буферы: какой размер

- `FileStream` по умолчанию буферизует 4 KB. Для последовательного чтения больших файлов разумно **64–256 KB** (или `BufferSize = 0/1`, если поверх стоит свой буферизующий читатель — двойная буферизация бессмысленна).
- `FileOptions.SequentialScan` — подсказка ОС читать вперёд.
- Буфер ≥ 85 000 байт → LOH. Создавай его **один раз** на поток, а не на каждую операцию.

### Pipelines: как это устроено

```mermaid
sequenceDiagram
    participant R as Твой код
    participant P as PipeReader
    participant S as Stream
    R->>P: ReadAsync()
    P->>S: чтение в сегмент из пула
    P-->>R: ReadResult.Buffer (ReadOnlySequence)
    R->>R: разобрать целые строки
    R->>P: AdvanceTo(consumed, examined)
    Note over R,P: Остаток (неполная строка)<br/>останется в буфере до следующего ReadAsync
```

Главное правило: `consumed` — что обработано и можно выбросить; `examined` — что просмотрено. Если вернуть `examined = buffer.End`, следующий `ReadAsync` не вернётся, пока не придут **новые** данные (нет бесконечного цикла на неполной строке).

## Практика (C#)

Правильное открытие файла:

```csharp
var options = new FileStreamOptions
{
    Mode = FileMode.Open,
    Access = FileAccess.Read,
    Share = FileShare.Read,
    Options = FileOptions.SequentialScan | FileOptions.Asynchronous,
    BufferSize = 0 // буферизует StreamReader/парсер выше; FileStream — без своего буфера
};
await using var fs = new FileStream("orders.csv", options);
using var reader = new StreamReader(fs, Encoding.UTF8, detectEncodingFromByteOrderMarks: true, bufferSize: 1 << 16);
```

Подсчёт строк и суммы через `PipeReader` прямо по UTF-8 байтам:

```csharp
using System.Buffers;
using System.Buffers.Text;
using System.IO.Pipelines;

static async Task<(long Lines, long Bytes)> CountLinesAsync(Stream stream, CancellationToken ct)
{
    var reader = PipeReader.Create(stream, new StreamPipeReaderOptions(bufferSize: 1 << 16));
    long lines = 0, bytes = 0;
    while (true)
    {
        ReadResult result = await reader.ReadAsync(ct);
        ReadOnlySequence<byte> buffer = result.Buffer;
        var seq = new SequenceReader<byte>(buffer);

        while (seq.TryReadTo(out ReadOnlySequence<byte> line, (byte)'\n'))
        {
            lines++;
            bytes += line.Length;
            // line.IsSingleSegment → line.FirstSpan: парсим int/decimal прямо из байт (Utf8Parser)
        }

        reader.AdvanceTo(seq.Position, buffer.End);   // consumed = до последней целой строки
        if (result.IsCompleted) break;
    }
    await reader.CompleteAsync();
    return (lines, bytes);
}
```

Потоковая выдача записей через `IAsyncEnumerable` (с поддержкой отмены):

```csharp
public static async IAsyncEnumerable<OrderRow> ReadOrdersAsync(
    string path, [EnumeratorCancellation] CancellationToken ct = default)
{
    using var reader = new StreamReader(path, Encoding.UTF8, true, new FileStreamOptions
    {
        Options = FileOptions.SequentialScan | FileOptions.Asynchronous, BufferSize = 0
    });
    var pool = new SimpleStringPool();
    await reader.ReadLineAsync(ct); // header
    while (await reader.ReadLineAsync(ct) is { } line)
    {
        if (OrderLineParser.TryParse(line, pool, out var row))
            yield return row;
    }
}
```

Сквозной поток: gzip-файл из Azure Blob сразу в парсер (без скачивания на диск):

```csharp
BlobClient blob = container.GetBlobClient("exports/orders-2026-12-18.csv.gz");
await using Stream raw = await blob.OpenReadAsync(new BlobOpenReadOptions(allowModifications: false)
{
    BufferSize = 4 * 1024 * 1024 // сетевые чанки побольше — меньше round-trip
}, ct);
await using var gz = new GZipStream(raw, CompressionMode.Decompress);
using var text = new StreamReader(gz, Encoding.UTF8);
// → CsvDataReader.Create(text, ...) — урок 4
```

То же для HTTP:

```csharp
using var response = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct);
response.EnsureSuccessStatusCode();
await using var body = await response.Content.ReadAsStreamAsync(ct);
```

## Грабли

> [!warning] `File.ReadAllText`, `ReadAllLines`, `ReadAllBytes`, `MemoryStream` «для удобства»
> Весь файл в памяти; для UTF-16 строка ещё и **вдвое больше** файла. Для 2 GB файла — гарантированный OOM (и лимит размера массива/строки).

> [!warning] `HttpClient.GetStringAsync` / `GetByteArrayAsync` / дефолтный `GetAsync`
> По умолчанию `GetAsync` буферизует весь ответ. Для больших загрузок — только `ResponseHeadersRead` + стрим.

> [!warning] Забытый `AdvanceTo` или `AdvanceTo(buffer.Start)` без `examined`
> Бесконечный цикл с 100 % CPU на неполной последней строке. Всегда указывай `examined`.

> [!warning] Последняя строка без `\n`
> Когда `result.IsCompleted`, остаток в буфере — последняя строка без перевода. Его надо обработать, а не потерять. (Готовые парсеры делают это сами.)

> [!warning] BOM и кодировка
> Файлы из Excel бывают UTF-8 with BOM, UTF-16 или Windows-1251. `StreamReader` с `detectEncodingFromByteOrderMarks` распознаёт BOM, но не 1251 — кодировку без BOM нужно знать из контракта (для 1251 в .NET Core: `CodePagesEncodingProvider`).

## Самопроверка

> [!question]- Почему `BufferSize = 0` у `FileStream` — не ошибка, а оптимизация?
> Сверху стоит `StreamReader`/парсер со своим большим буфером. Второй буфер в `FileStream` лишь добавляет копирование. 0 (или 1) отключает буферизацию `FileStream`.

> [!question]- Чем `ReadOnlySequence<byte>` отличается от `ReadOnlySpan<byte>`?
> Sequence может состоять из нескольких несмежных сегментов (строка разорвана между двумя буферами пула). Span — всегда непрерывный кусок. `SequenceReader` скрывает эту разницу.

> [!question]- Как прочитать 50 GB лог-файл в 8 потоков?
> Разбить по смещениям, через `RandomAccess.ReadAsync` читать каждый кусок; каждый поток сдвигает начало до первого `\n` после своей границы, а конец — до первого `\n` после конца. Для CSV с переносами внутри кавычек это небезопасно (нельзя найти границу записи без чтения с начала).

> [!question]- Что не так с `await foreach (var row in ReadOrdersAsync(path))` без токена?
> Импорт невозможно отменить (shutdown хоста, таймаут). Передавай `ct` через `.WithCancellation(ct)` или параметр с `[EnumeratorCancellation]`.

## Задание

- [ ] Сжать `orders.csv` в `orders.csv.gz` и написать подсчёт строк через `GZipStream` → `PipeReader`. Проверить, что пиковая память не зависит от размера файла.
- [ ] Сравнить `StreamReader.ReadLineAsync` и `PipeReader`-версию по времени и аллокациям.
- [ ] Переписать любую загрузку файла по HTTP в своём проекте на `ResponseHeadersRead`, если там буферизация.
