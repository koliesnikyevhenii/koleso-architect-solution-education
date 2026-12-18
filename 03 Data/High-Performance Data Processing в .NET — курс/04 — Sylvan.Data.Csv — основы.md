[[03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Sylvan — схема, биндинг, запись и сравнение]]

# Урок 4 — Sylvan.Data.Csv: основы

> [!summary] Коротко
> **Sylvan.Data.Csv** (Mark Pflug, MIT) — CSV-парсер, который реализует **`DbDataReader`**: читаешь CSV так же, как результат SQL-запроса (`Read()`, `GetInt32(i)`, `GetDecimal(i)`). Он читает в один фиксированный буфер (по умолчанию 64 KB), не создаёт строку на поле, пока ты сам не попросишь `GetString`, и поэтому стабильно входит в число самых быстрых CSV-библиотек .NET. Главный бонус для архитектора — `DbDataReader` можно **напрямую** отдать в `SqlBulkCopy`, `CsvDataWriter`, `DataTable.Load` или биндер объектов.
> Проверено: Sylvan.Data.Csv **1.4.4** (апрель 2026), TFM netstandard2.0/2.1, net6.0, без зависимостей.

## Цель

Понять модель работы Sylvan (буфер, ordinal-доступ, ленивое создание строк), уметь читать CSV синхронно и асинхронно, настраивать опции и знать ограничения.

## Термины

- **`CsvDataReader`** — основной класс, наследник `System.Data.Common.DbDataReader`.
- **`CsvDataReaderOptions`** — настройки: разделитель, заголовки, буфер, культура, форматы дат, схема, фабрика строк.
- **Ordinal** — индекс колонки (`0, 1, 2…`). Доступ по ordinal быстрее, чем по имени.
- **`GetOrdinal("Amount")`** — получить индекс по имени заголовка один раз, до цикла.
- **RFC 4180** — «стандарт» CSV: поля в кавычках, `""` внутри кавычек = `"`, разделители и переводы строк внутри кавычек.
- **`StringFactory`** — делегат, который решает, как превращать кусок буфера в `string` (сюда подключается пул).
- **`Style`** — режим разбора: `Standard` (RFC 4180), `Escaped` (экранирование символом escape, без кавычек), `Lax` (терпимо к кривым кавычкам).

## Теория

### Как Sylvan читает

```mermaid
flowchart LR
    TR[TextReader] -->|"Read(char[])"| BUF["Фиксированный буфер<br/>BufferSize = 64 KB"]
    BUF --> SCAN["Сканер:<br/>ищет , &quot; \r \n"]
    SCAN --> IDX["Таблица позиций полей<br/>текущей записи (start, length)"]
    IDX -->|"GetInt32(0)"| P1["int.Parse по куску буфера<br/>0 аллокаций"]
    IDX -->|"GetString(5)"| P2["new string — только по запросу<br/>или из StringPool"]
```

- `Read()` находит границы полей **одной записи** и запоминает позиции. Ничего не конвертирует.
- `GetInt32`, `GetDecimal`, `GetDateTime`, `GetBoolean`, `GetGuid` парсят прямо из буфера — **строка не создаётся**.
- `GetString` создаёт строку (или берёт из пула через `StringFactory`).
- Запись должна **целиком помещаться в буфер**. Это главный ограничитель (см. грабли).

### Чем это лучше `Split` и чем отличается от CsvHelper

| | `Split(',')` | CsvHelper | Sylvan |
|---|---|---|---|
| RFC 4180 (кавычки, переносы в полях) | ❌ | ✅ | ✅ |
| Аллокации на поле | `string` всегда | `string` на поле (при маппинге в класс) | 0 для типизированных `Get*` |
| Модель API | массив строк | маппинг в классы (`GetRecords<T>`, `ClassMap`) | `DbDataReader` (+ биндер в Sylvan.Data) |
| Прямо в `SqlBulkCopy` | ❌ | через `CsvDataReader` CsvHelper (медленнее) | ✅ нативно |
| Скорость | низкая | средняя | очень высокая |

Подробное сравнение (с **Sep** и другими) — в [[05 — Sylvan — схема, биндинг, запись и сравнение#Sylvan vs CsvHelper vs Sep]].

### Ключевые опции `CsvDataReaderOptions`

| Опция | По умолчанию | Зачем |
|---|---|---|
| `HasHeaders` | `true` | Первая строка — заголовки |
| `Delimiter` | `null` → **автоопределение** по первой строке среди `,` `\t` `;` `\|` | Задай явно, если формат известен |
| `Quote` / `Escape` | `"` / `"` | Символы кавычки и экранирования |
| `Style` | `Standard` | `Escaped`, `Lax` |
| `BufferSize` | 64 KB (фиксированный, не растёт) | Увеличь, если есть длинные записи |
| `Culture` | `InvariantCulture` | Числа/даты в локальном формате (`1 234,56`) |
| `DateTimeFormat`, `DateOnlyFormat`, `TimeOnlyFormat`, `DateTimeOffsetFormat`, `TimeSpanFormat` | `null` (по культуре) | Точный формат, например `yyyyMMdd` |
| `TrueString` / `FalseString` | `null` | Своя логика булевых (`Y`/`N`) |
| `BinaryEncoding` | Base64 | Или Hexadecimal для `GetBytes` |
| `HeaderComparer` | `Ordinal` | Например, `StringComparer.OrdinalIgnoreCase` |
| `StringFactory` | `null` | Пул строк |
| `Schema` | `null` (все колонки — `string`, не nullable) | Типы колонок, урок 5 |
| `OwnsReader` | `true` | Закрывать ли переданный `TextReader` |

Поведение по умолчанию, которое надо знать:

- Нет схемы → все колонки `string`, `IsDBNull` всегда `false`, пустое поле → `""`.
- Не хватает полей в строке → считаются пустыми. Лишние поля игнорируются, но доступны по ordinal.
- Строки, начинающиеся с `#`, считаются **комментариями и пропускаются** (префикс настраивается).
- Переводы строк `\n` и `\r\n`, можно вперемешку.
- Разделитель — один ASCII-символ (не буква/цифра); многосимвольные разделители не поддерживаются.

## Практика (C#)

```bash
dotnet add package Sylvan.Data.Csv
dotnet add package Sylvan.Common   # StringPool
```

Базовое чтение, доступ по ordinal:

```csharp
using Sylvan.Data.Csv;

using var csv = CsvDataReader.Create("orders.csv");

int idIdx = csv.GetOrdinal("OrderId");
int amountIdx = csv.GetOrdinal("Amount");
int currencyIdx = csv.GetOrdinal("Currency");

decimal total = 0;
long rows = 0;
while (csv.Read())
{
    rows++;
    total += csv.GetDecimal(amountIdx);      // парсинг из буфера, без строки
}
Console.WriteLine($"{rows:N0} rows, total {total:N2}");
```

Асинхронно, с явными опциями и пулом строк — production-вариант:

```csharp
using Sylvan;              // StringPool (пакет Sylvan.Common)
using Sylvan.Data.Csv;

var pool = new StringPool(32);          // пулит строки до 32 символов; можно переиспользовать между файлами
var options = new CsvDataReaderOptions
{
    Delimiter = ',',                    // не полагаемся на автоопределение
    HasHeaders = true,
    BufferSize = 1 << 20,               // 1M chars — с запасом для длинных комментариев
    Culture = CultureInfo.InvariantCulture,
    DateTimeFormat = "O",
    StringFactory = pool.GetString,
    HeaderComparer = StringComparer.OrdinalIgnoreCase
};

await using var fs = new FileStream("orders.csv", new FileStreamOptions
{
    Options = FileOptions.SequentialScan | FileOptions.Asynchronous, BufferSize = 0
});
using var text = new StreamReader(fs, Encoding.UTF8);
await using var csv = CsvDataReader.Create(text, options);

var byCurrency = new Dictionary<string, decimal>();
int amount = csv.GetOrdinal("Amount"), currency = csv.GetOrdinal("Currency");

while (await csv.ReadAsync(ct))
{
    string cur = csv.GetString(currency);   // из пула — "USD"/"EUR" создаются один раз
    byCurrency[cur] = byCurrency.GetValueOrDefault(cur) + csv.GetDecimal(amount);
}
```

Обработка «грязной» строки без падения всего импорта:

```csharp
long line = 0;
var errors = new List<(long Line, string Raw, string Error)>();

while (await csv.ReadAsync(ct))
{
    line++;
    // TryParse по строке вместо Get* + catch: исключения на каждую плохую строку дороги
    var raw = csv.GetString(amount);
    if (!decimal.TryParse(raw, NumberStyles.Number, CultureInfo.InvariantCulture, out var value))
    {
        errors.Add((line, raw, "Amount is not a number"));
        continue;
    }
    // ...
}
```

> [!tip] Быстрый путь vs безопасный путь
> Если данные из доверенной системы и формат стабилен — `GetDecimal(i)` (максимальная скорость, исключение = «битый файл, останавливаемся»). Если данные от людей/партнёров — проверяй через `TryParse` или схему + отдельный поток ошибок (урок 5, урок 10). Почему исключения дороги — [[Стоимость исключений в коде]].

## Грабли

> [!warning] Запись больше буфера
> Буфер фиксированный (64 KB по умолчанию) и **не растёт**. Строка с длинным JSON/HTML/base64 в одном поле → исключение разбора посреди файла. Если в данных бывают большие поля — подними `BufferSize` (например, до 1–4 M символов) и зафиксируй это в контракте формата.

> [!warning] Строки с `#` пропадают
> Строки, начинающиеся с `#`, по умолчанию считаются комментариями. Если в первой колонке бывают значения вроде `#123` — данные молча потеряются. Проверь/отключи префикс комментария в опциях.

> [!warning] Автоопределение разделителя
> Анализируется только первая строка. Заголовок `Name;Price,EUR` выберет не тот разделитель. В продакшне всегда задавай `Delimiter` явно.

> [!warning] Пустое ≠ NULL без схемы
> Без схемы `IsDBNull` всегда `false`, а `GetString` вернёт `""`. При загрузке в БД это даст пустые строки вместо `NULL` и ошибки конверсии для чисел. Нужна схема с nullable-колонками (урок 5).

> [!warning] Кривые кавычки → `FormatException` без восстановления
> `a,"b"c,d` в режиме `Standard` — исключение, продолжить чтение того же файла нельзя. Варианты: `Style = Lax` (поле разбирается как без кавычек), предварительная валидация, карантин файла целиком.

> [!warning] `StringPool` не вытесняет строки
> Пул растёт и живёт, пока жив объект. Для одного импорта — отлично; для долгоживущего сервиса держи пул на время файла, а не статическим полем на весь процесс.

> [!warning] Доступ по имени в цикле
> `csv.GetDecimal(csv.GetOrdinal("Amount"))` в каждой строке — лишний поиск. Получи ordinals до цикла.

## Самопроверка

> [!question]- Почему `CsvDataReader`, реализующий `DbDataReader`, — архитектурно важное решение?
> `DbDataReader` — стандартный контракт ADO.NET. Его понимают `SqlBulkCopy`, `DataTable.Load`, писатели (CSV, Excel), биндеры, Sylvan-трансформации. Парсер встраивается в конвейер без промежуточных объектов и без кода-клея.

> [!question]- Сколько строк создаст `while (csv.Read()) sum += csv.GetDecimal(3);` на 10 млн записей?
> Ноль строк для полей: `GetDecimal` парсит прямо из буфера.

> [!question]- В файле поле `Description` иногда 200 KB. Что случится с настройками по умолчанию и как исправить?
> Запись не влезет в буфер 64 KB → исключение разбора. Увеличить `BufferSize` до размера с запасом (например, 1 M символов).

> [!question]- Чем `Style = Lax` опасен?
> Кривое поле не вызывает ошибку, но разбирается «как получится» — можно молча получить сдвинутые колонки. Использовать вместе с валидацией количества полей и типов.

> [!question]- Почему пул строк ограничен длиной (32 символа по умолчанию)?
> Длинные строки обычно уникальны (комментарии, адреса) — пулить их бессмысленно и дорого по памяти. Повторяются короткие коды: валюта, страна, статус.

## Задание

- [ ] Прочитать `orders.csv` из урока 1 через Sylvan: сумма `Amount` по `Currency`. Замерить через `Measure.RunAsync` и сравнить с наивной версией и версией из урока 2.
- [ ] Прогнать тот же код с `StringFactory = pool.GetString` и без — сравнить аллокации.
- [ ] Добавить в файл строку с `"многострочным\nкомментарием, и запятой"` и строку, начинающуюся с `#` — проверить поведение.
- [ ] Сгенерировать поле на 100 KB и поймать ошибку буфера; исправить через `BufferSize`.
