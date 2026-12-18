[[06 — SIMD и векторизация|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Массовый импорт в БД]]

# Урок 7 — Конвейеры, параллелизм и backpressure

> [!summary] Коротко
> Чтение, преобразование и запись — разные по природе стадии (I/O, CPU, I/O). **Конвейер** (pipeline) запускает их одновременно, соединяя **ограниченными очередями** — `System.Threading.Channels` или TPL Dataflow. Ограничение очереди даёт **backpressure**: если БД не успевает, парсер притормаживает, а память не растёт. Параллелизм добавляют только в узкую стадию и только если она CPU-bound или масштабируется (несколько соединений к БД).

## Цель

Уметь построить producer–consumer конвейер с батчами, ограниченной памятью, отменой и корректной обработкой ошибок; знать, когда хватит `Parallel.ForEachAsync`, когда нужны Channels, а когда Dataflow.

## Термины

- **Producer / Consumer** — кто кладёт данные в очередь / кто забирает.
- **`Channel<T>`** — асинхронная потокобезопасная очередь (`System.Threading.Channels`).
- **Bounded channel** — очередь с ёмкостью; `BoundedChannelFullMode.Wait` = writer ждёт → backpressure.
- **Backpressure** — механизм, при котором медленный потребитель замедляет быстрого производителя.
- **Batching** — объединение записей в порции (например, по 10 000) для эффективной записи.
- **Degree of parallelism (DOP)** — сколько потребителей работают одновременно.
- **TPL Dataflow** — библиотека блоков (`TransformBlock`, `BatchBlock`, `ActionBlock`) с ограничениями и связями.
- **Ordering** — сохраняется ли порядок записей; параллелизм обычно его ломает.
- **Poison message / poison record** — запись, на которой стадия стабильно падает.

## Теория

### Последовательно vs конвейер

```mermaid
gantt
    dateFormat X
    axisFormat %s
    section Последовательно
    Read+Parse батч 1 :a1, 0, 2
    Write батч 1      :a2, after a1, 3
    Read+Parse батч 2 :a3, after a2, 2
    Write батч 2      :a4, after a3, 3
    section Конвейер
    Read+Parse 1 :b1, 0, 2
    Read+Parse 2 :b2, after b1, 2
    Read+Parse 3 :b3, after b2, 2
    Write 1      :c1, after b1, 3
    Write 2      :c2, after c1, 3
```

Общее время конвейера ≈ время самой медленной стадии × число батчей, а не сумма всех стадий.

### Схема конвейера с backpressure

```mermaid
flowchart LR
    P["Producer<br/>CsvDataReader → батчи"] -->|"Bounded(4)<br/>Wait"| C1["Transform/Validate<br/>DOP = ядра"]
    C1 -->|"Bounded(4)"| W1["Writer 1<br/>SqlBulkCopy"]
    C1 -->|"Bounded(4)"| W2["Writer 2<br/>SqlBulkCopy"]
    C1 -.->|"bad rows"| E[Error sink<br/>файл/таблица ошибок]
```

Максимум памяти = (ёмкость очередей × размер батча) — **заранее известная величина**.

### Что выбрать

| Инструмент | Когда |
|---|---|
| Ничего (одна петля `Read → Write`) | Узкое место — одна стадия, которая уже потоковая (`SqlBulkCopy` из `DbDataReader`). **Часто это лучший вариант.** |
| `Parallel.ForEachAsync(items, opts, …)` | Есть набор независимых единиц (файлы, партиции, API-запросы) — параллелим по ним |
| `Channel<T>` | Свой конвейер из 2–3 стадий, нужен контроль, минимум зависимостей |
| TPL Dataflow | Много стадий, ветвления, батчинг из коробки (`BatchBlock`), декларативная сборка |
| `IAsyncEnumerable` + `System.Linq.Async` | Простые ленивые преобразования без параллелизма |

> [!tip] Параллелим по файлам, а не по строкам
> Если файлов много — `Parallel.ForEachAsync` по файлам с DOP 2–8 проще и эффективнее любого внутрифайлового параллелизма. CSV с переносами строк в кавычках вообще нельзя безопасно резать на куски без разбора сначала.

## Практика (C#)

Конвейер на Channels: парсинг → батчи → N писателей в БД.

```csharp
using System.Threading.Channels;

public sealed class OrderImportPipeline(Func<IReadOnlyList<OrderRow>, CancellationToken, Task> writeBatch)
{
    public async Task RunAsync(DbDataReader source, int batchSize, int writers, CancellationToken ct)
    {
        var channel = Channel.CreateBounded<List<OrderRow>>(new BoundedChannelOptions(capacity: writers * 2)
        {
            FullMode = BoundedChannelFullMode.Wait,   // backpressure
            SingleWriter = true,
            SingleReader = false
        });

        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);

        Task producer = Task.Run(async () =>
        {
            try
            {
                var batch = new List<OrderRow>(batchSize);
                while (await source.ReadAsync(cts.Token))
                {
                    batch.Add(new OrderRow(source.GetInt64(0), source.GetInt32(1),
                        source.GetDateTime(2), source.GetDecimal(3), source.GetString(4)));
                    if (batch.Count == batchSize)
                    {
                        await channel.Writer.WriteAsync(batch, cts.Token); // ждёт, если писатели не успевают
                        batch = new List<OrderRow>(batchSize);
                    }
                }
                if (batch.Count > 0) await channel.Writer.WriteAsync(batch, cts.Token);
                channel.Writer.Complete();
            }
            catch (Exception ex)
            {
                channel.Writer.Complete(ex);   // сообщить потребителям об ошибке
                throw;
            }
        }, cts.Token);

        Task[] consumers = Enumerable.Range(0, writers).Select(_ => Task.Run(async () =>
        {
            try
            {
                await foreach (var batch in channel.Reader.ReadAllAsync(cts.Token))
                    await writeBatch(batch, cts.Token);
            }
            catch
            {
                cts.Cancel();                  // одна стадия упала — останавливаем всё
                throw;
            }
        }, cts.Token)).ToArray();

        await Task.WhenAll(consumers.Append(producer));
    }
}
```

Параллельная обработка набора файлов:

```csharp
var files = Directory.EnumerateFiles(@"D:\inbox", "*.csv");

await Parallel.ForEachAsync(files, new ParallelOptions
{
    MaxDegreeOfParallelism = 4,        // ограничено не ядрами, а тем, сколько выдержит БД
    CancellationToken = ct
}, async (file, token) =>
{
    await ImportFileAsync(file, token);  // внутри: Sylvan → SqlBulkCopy, одна петля
});
```

Тот же конвейер на TPL Dataflow (батчинг из коробки):

```csharp
using System.Threading.Tasks.Dataflow;

var opts = new ExecutionDataflowBlockOptions { BoundedCapacity = 10_000, CancellationToken = ct };
var link = new DataflowLinkOptions { PropagateCompletion = true };

var validate = new TransformBlock<OrderRow, OrderRow>(Validate,
    new ExecutionDataflowBlockOptions { BoundedCapacity = 10_000, MaxDegreeOfParallelism = Environment.ProcessorCount, CancellationToken = ct });
var batch = new BatchBlock<OrderRow>(10_000, new GroupingDataflowBlockOptions { BoundedCapacity = 30_000 });
var write = new ActionBlock<OrderRow[]>(rows => WriteBatchAsync(rows, ct),
    new ExecutionDataflowBlockOptions { BoundedCapacity = 2, MaxDegreeOfParallelism = 2, CancellationToken = ct });

validate.LinkTo(batch, link);
batch.LinkTo(write, link);

await foreach (var row in ReadOrdersAsync("orders.csv", ct))
    await validate.SendAsync(row, ct);      // SendAsync ждёт при заполненном буфере = backpressure

validate.Complete();
await write.Completion;
```

## Грабли

> [!warning] Unbounded channel / `BlockingCollection` без лимита
> Парсер в 10 раз быстрее БД → очередь растёт до OOM. Всегда `CreateBounded` и `BoundedCapacity`.

> [!warning] `Post` вместо `SendAsync` в Dataflow
> `Post` при заполненном блоке возвращает `false` — запись молча теряется. Используй `SendAsync`.

> [!warning] Ошибка в потребителе, а производитель висит
> Писатель упал, никто не читает, `WriteAsync` производителя ждёт вечно. Нужны общий `CancellationTokenSource` и `Writer.Complete(ex)`.

> [!warning] DOP = число ядер для I/O-стадии
> 32 параллельных `SqlBulkCopy` в одну таблицу → блокировки, переполнение лога, всё медленнее. Для записи в одну таблицу обычно 1–4 потока; подбирай замером.

> [!warning] Порядок записей
> Параллельные писатели нарушают порядок. Если порядок важен (события, «последнее значение побеждает») — партиционируй по ключу (один ключ → один писатель) или пиши в staging и упорядочивай в SQL.

> [!warning] Переиспользование батча после отправки
> Отправил `List<T>` в канал и сделал `batch.Clear()` — потребитель видит пустой или изменяющийся список. Создавай новый батч или используй пул с явным владением.

## Самопроверка

> [!question]- Что такое backpressure и как его получить в Channels?
> Медленный потребитель замедляет производителя. `Channel.CreateBounded` + `FullMode = Wait`: `WriteAsync` не завершается, пока в очереди нет места.

> [!question]- Как посчитать максимальную память конвейера?
> Сумма: ёмкость каждой очереди × размер элемента (батча) + батчи в работе у потребителей + буферы парсера. Пример: 2 очереди × 4 батча × 10 000 строк × ~200 байт ≈ 16 MB.

> [!question]- Когда конвейер не нужен вовсе?
> Когда `SqlBulkCopy.WriteToServerAsync(csvReader)` уже стримит данные, а узкое место — сама БД. Конвейер добавит сложность без выигрыша.

> [!question]- 200 файлов по 500 MB. Как параллелить?
> `Parallel.ForEachAsync` по файлам с ограниченным DOP (по возможностям БД), внутри — простая однопоточная петля Sylvan → bulk. Плюс учёт обработанных файлов для повторного запуска (урок 10).

## Задание

- [ ] Собрать `OrderImportPipeline` на Channels и записывать батчи в «фейковый» медленный writer (`Task.Delay`). Убедиться через `dotnet-counters`, что память не растёт.
- [ ] Сравнить общее время: последовательная петля vs конвейер с 1, 2, 4 писателями.
- [ ] Специально бросить исключение в writer и проверить, что весь конвейер корректно останавливается.
