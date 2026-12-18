[[01 — Модель производительности обработки данных|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable]]

# Урок 2 — Память без аллокаций: Span, пулы, строки

> [!summary] Коротко
> Быстрый код обработки данных **смотрит** на данные, а не копирует их: `Span<T>`/`ReadOnlySpan<T>` указывают на кусок буфера, числа парсятся прямо из span, буферы берутся из `ArrayPool<T>`, повторяющиеся строки (`"USD"`, `"EUR"`) дедуплицируются пулом. Цель — **O(1) аллокаций на файл**, а не O(строк × колонок).

## Цель

Знать набор приёмов zero-allocation обработки в современном .NET и уметь переписать «парсинг через `Split`» в версию без аллокаций в hot path.

## Термины

- **`Span<T>` / `ReadOnlySpan<T>`** — `ref struct`-окно на непрерывную память (массив, `stackalloc`, native). Живёт только на стеке ([[span-t]]).
- **`Memory<T>` / `ReadOnlyMemory<T>`** — то же окно, но может храниться в полях и переживать `await` ([[memory-t]]).
- **`ArrayPool<T>`** — пул массивов: `Rent` / `Return` ([[arraypool-t]]).
- **`MemoryPool<T>` / `IMemoryOwner<T>`** — пул с явным владельцем буфера ([[memorypool-t]]).
- **`stackalloc`** — буфер на стеке для маленьких временных данных ([[stackalloc]]).
- **String interning / pooling** — одна копия строки для повторяющихся значений.
- **`ISpanParsable<T>` / `IUtf8SpanParsable<T>`** (.NET 7/8) — парсинг из `ReadOnlySpan<char>` / `ReadOnlySpan<byte>`.
- **`ISpanFormattable` / `IUtf8SpanFormattable`** — форматирование прямо в буфер (`TryFormat`).
- **Alternate lookup** (.NET 9) — поиск в `Dictionary<string,…>`/`HashSet<string>` по `ReadOnlySpan<char>` без создания строки.

## Теория

### Где рождаются аллокации в типичном импорте

| Код | Аллокации на строку файла (6 колонок) |
|---|---|
| `reader.ReadLine()` | 1 `string` |
| `line.Split(',')` | 1 массив + 6 `string` |
| `decimal.Parse(parts[3])` | 0 (но строка уже создана) |
| `new Order { … }` | 1 объект + строки внутри |
| LINQ `Select/Where` | итераторы и делегаты-замыкания |
| `$"{a},{b}"` при записи | 1 `string` |

10 млн строк × ~9 аллокаций = **90 млн объектов**.

### Span вместо Substring

```mermaid
flowchart LR
    subgraph Buffer["char[] буфер (из пула)"]
        direction LR
        A["1,42,2026-12-01,99.50,USD,ok"]
    end
    S1["Span: '42'"] -.-> A
    S2["Span: '99.50'"] -.-> A
    S3["Span: 'USD'"] -.-> A
    S2 --> P["decimal.Parse(span)<br/>0 аллокаций"]
    S3 --> SP["StringPool → один 'USD' на весь файл"]
```

### Набор инструментов

| Задача | Инструмент | Версия |
|---|---|---|
| Разбить строку по разделителю | `span.Split(Span<Range>, ',')` | .NET 8 |
| Перебор частей без буфера | `foreach (Range r in span.Split(','))` | .NET 9 |
| Число из текста | `int.Parse(ReadOnlySpan<char>, provider)` | .NET Core 2.1+ |
| Число из UTF-8 байт | `int.TryParse(ReadOnlySpan<byte>, provider, out v)`, `Utf8Parser` | .NET 8 / Core 2.1 |
| Временный буфер | `ArrayPool<T>.Shared.Rent(n)` + `try/finally Return` | — |
| Маленький буфер | `Span<char> buf = stackalloc char[64]` (≤ ~1 KB) | — |
| Форматирование в буфер | `value.TryFormat(span, out written, format, provider)` | — |
| Справочник по span | `dict.GetAlternateLookup<ReadOnlySpan<char>>()` | .NET 9 |
| Неизменяемый быстрый справочник | `FrozenDictionary` / `FrozenSet` | .NET 8 |
| Строка «за один проход» | `string.Create(len, state, (span, st) => …)` | — |

### Строки: дедупликация

В реальных данных колонки `Currency`, `Country`, `Status`, `Category` имеют 2–200 уникальных значений на миллионы строк. Пул строк превращает миллионы аллокаций в сотни. В Sylvan это встроено (`StringFactory`, урок 4); вручную — через alternate lookup:

```csharp
public sealed class SimpleStringPool
{
    private readonly HashSet<string> _set = new(StringComparer.Ordinal);
    private readonly HashSet<string>.AlternateLookup<ReadOnlySpan<char>> _lookup;

    public SimpleStringPool() => _lookup = _set.GetAlternateLookup<ReadOnlySpan<char>>();

    public string Get(ReadOnlySpan<char> value)
    {
        if (_lookup.TryGetValue(value, out var existing)) return existing; // 0 аллокаций
        var s = value.ToString();
        _set.Add(s);
        return s;
    }
}
```

> [!tip] Пул — только для низкой кардинальности
> Для `OrderId` или `Comment` (все значения уникальны) пул только добавит расходов на хеширование и удержит память. Ограничивай размер пула или длину строк (Sylvan по умолчанию пулит короткие строки).

### struct vs class для записей

- Запись, которая живёт **одну итерацию** (прочитали → записали в БД), можно сделать `readonly record struct` — без кучи.
- Запись, которая уходит в очередь/батч/канал, — всё равно будет скопирована или упакована; часто лучше **вообще не материализовывать объект**, а передавать дальше `DbDataReader` (урок 8).

## Практика (C#)

Парсинг строки без аллокаций (кроме пула для валюты):

```csharp
using System.Globalization;

public readonly record struct OrderRow(long OrderId, int CustomerId, DateTime CreatedAt, decimal Amount, string Currency);

public static class OrderLineParser
{
    private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    public static bool TryParse(ReadOnlySpan<char> line, SimpleStringPool pool, out OrderRow row)
    {
        Span<Range> parts = stackalloc Range[8];
        int count = line.Split(parts, ',');      // .NET 8: без аллокаций, кавычки НЕ поддерживаются
        if (count < 5) { row = default; return false; }

        bool ok =
            long.TryParse(line[parts[0]], NumberStyles.None, Inv, out var id) &
            int.TryParse(line[parts[1]], NumberStyles.None, Inv, out var customer) &
            DateTime.TryParse(line[parts[2]], Inv, DateTimeStyles.RoundtripKind, out var created) &
            decimal.TryParse(line[parts[3]], NumberStyles.Number, Inv, out var amount);

        row = ok ? new OrderRow(id, customer, created, amount, pool.Get(line[parts[4]])) : default;
        return ok;
    }
}
```

Аренда буфера с гарантированным возвратом:

```csharp
char[] buffer = ArrayPool<char>.Shared.Rent(64 * 1024);
try
{
    int read;
    while ((read = await reader.ReadAsync(buffer.AsMemory())) > 0)
    {
        Process(buffer.AsSpan(0, read)); // работаем только с прочитанной частью!
    }
}
finally
{
    ArrayPool<char>.Shared.Return(buffer);
}
```

Бенчмарк «Split vs Span» (запусти сам, цифры зависят от железа):

```csharp
[MemoryDiagnoser]
public class SplitBench
{
    private const string Line = "123456,4242,2026-12-01T10:00:00Z,99.50,USD,ok";
    private readonly SimpleStringPool _pool = new();

    [Benchmark(Baseline = true)]
    public decimal StringSplit() => decimal.Parse(Line.Split(',')[3], CultureInfo.InvariantCulture);

    [Benchmark]
    public decimal SpanSplit() => OrderLineParser.TryParse(Line, _pool, out var r) ? r.Amount : 0;
}
```

## Грабли

> [!warning] `Rent` возвращает массив **не меньше** запрошенного
> `Rent(1000)` может вернуть массив на 1024. Всегда храни реальную длину данных отдельно, не используй `buffer.Length`.

> [!warning] Использование буфера после `Return`
> Вернул массив в пул — другой поток уже пишет в него. Классический баг: вернуть буфер, но оставить на него `Memory<T>` в очереди. Для явного владения используй `IMemoryOwner<T>` и `Dispose`.

> [!warning] `stackalloc` в цикле и большой размер
> `stackalloc` в цикле не освобождается до выхода из метода → `StackOverflowException`. Размер > ~1 KB — бери пул.

> [!warning] Культура при парсинге
> `decimal.Parse("99.50")` на машине с `ru-RU` даст ошибку или 9950. В данных всегда `CultureInfo.InvariantCulture` (или культура файла явно).

> [!warning] `Split` по запятой ≠ CSV
> `"with, comma"` в кавычках сломает наивный split. Для настоящего CSV (RFC 4180: кавычки, экранирование `""`, переносы строк внутри поля) используй парсер — урок 4.

## Самопроверка

> [!question]- Почему `Span<T>` нельзя хранить в поле класса или использовать после `await`?
> Это `ref struct`: может указывать на стек (`stackalloc`). Если бы он попал в кучу или пережил `await` (машина состояний — объект в куче), указатель стал бы невалидным. Для таких случаев — `Memory<T>`.

> [!question]- Колонка `Country` имеет 30 значений на 20 млн строк. Сколько строк создаст пул?
> 30 (плюс служебные структуры пула). Без пула — 20 млн.

> [!question]- Чем `int.TryParse(ReadOnlySpan<byte>, …)` полезен по сравнению с вариантом для `char`?
> Позволяет парсить прямо из UTF-8 байт файла, пропуская стадию декодирования в `char` (урок 3, Pipelines).

> [!question]- Когда `readonly record struct` для записи — плохая идея?
> Когда запись большая (много полей → дорогое копирование) или уходит в коллекцию/канал/интерфейс (копирование или boxing). Тогда класс или вообще потоковая передача без объектов.

## Задание

- [ ] Переписать наивный парсер из урока 1 на `ReadLine` + `span.Split` + `TryParse(span)` + пул строк. Сравнить аллокации.
- [ ] Написать BenchmarkDotNet-тест `StringSplit` vs `SpanSplit`, посмотреть столбец `Allocated`.
- [ ] Найти в своём рабочем проекте одно место с `Split`/`Substring` в цикле по данным и оценить, сколько аллокаций оно делает.
