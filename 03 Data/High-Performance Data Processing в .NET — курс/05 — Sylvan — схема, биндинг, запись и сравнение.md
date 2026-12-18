[[04 — Sylvan.Data.Csv — основы|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — SIMD и векторизация]]

# Урок 5 — Sylvan: схема, биндинг, запись и сравнение

> [!summary] Коротко
> **Схема** превращает «все колонки — строки» в типизированный `DbDataReader` с nullable-колонками — тогда `GetFieldType`, `IsDBNull` и `GetValue` ведут себя как у настоящей таблицы, и `SqlBulkCopy` получает правильные типы. **Sylvan.Data** добавляет биндер в объекты (`GetRecords<T>`), обратное превращение `IEnumerable<T>` → `DbDataReader` (`AsDataReader`) и LINQ-подобные трансформации прямо над ридером (`Select`, `Where`, `Take`, `WithColumns`). **`CsvDataWriter`** пишет любой `DbDataReader` в CSV. В конце — когда брать Sylvan, CsvHelper или Sep.
> Проверено: Sylvan.Data.Csv 1.4.4, Sylvan.Data 0.2.17 (апрель 2026; Sylvan.Data ещё 0.x — API может меняться).

## Цель

Описывать формат файла схемой, превращать CSV в объекты и обратно, строить трансформации без промежуточных коллекций и осознанно выбирать CSV-библиотеку.

## Термины

- **`Schema`** (пакет Sylvan.Data) — описание колонок; создаётся `Schema.Parse("…")` или из `GetColumnSchema()` другого ридера.
- **`CsvSchema`** — обёртка, которую принимает `CsvDataReaderOptions.Schema` (реализует `ICsvSchemaProvider`).
- **`CsvSchema.Nullable`** — готовая схема: все колонки — nullable `string` (пустое/пробельное поле → `DBNull`).
- **`ICsvSchemaProvider`** — свой провайдер: `DbColumn? GetColumn(string? name, int ordinal)`.
- **Data binder** — `GetRecords<T>()`: `DbDataReader` → `IEnumerable<T>` по именам колонок/свойств.
- **`AsDataReader()`** — `IEnumerable<T>` → `DbDataReader` (обратное направление, например для `SqlBulkCopy`).
- **`CsvDataWriter`** — запись `DbDataReader` в CSV.
- **Sep** — CSV-библиотека (nietras), построенная на SIMD, .NET 8+.
- **CsvHelper** — самая популярная CSV-библиотека .NET, удобный маппинг классов, медленнее.

## Теория

### Синтаксис схемы

```
BaseName>MappedName:Type[Size]?{Format}
```

| Фрагмент | Пример | Смысл |
|---|---|---|
| `Name` | `Comment` | Колонка-строка (тип по умолчанию) |
| `:Type` | `Amount:decimal` | Тип колонки |
| `[Size]` | `Currency:string[3]` | Размер (полезно для генерации DDL/`SqlBulkCopy`) |
| `?` | `ShippedAt:DateTime?` | Nullable: пустое поле → `DBNull` |
| `{Format}` | `CreateDate:DateTime{yyyyMMdd}` | Формат разбора |
| `Base>Mapped` | `cust_id>CustomerId:int` | Переименование заголовка |

### Конвейер на `DbDataReader`

```mermaid
flowchart LR
    CSV[CsvDataReader<br/>+ CsvSchema] --> W[Where<br/>фильтр строк]
    W --> SEL[Select<br/>нужные колонки]
    SEL --> WC[WithColumns<br/>вычисляемые колонки]
    WC --> OUT1[SqlBulkCopy]
    WC --> OUT2[CsvDataWriter]
    WC --> OUT3["GetRecords&lt;T&gt;<br/>объекты для бизнес-логики"]
```

Каждый шаг — обёртка-ридер: ничего не накапливается, строки идут по одной.

### Sylvan vs CsvHelper vs Sep

| Критерий | **Sylvan.Data.Csv** | **CsvHelper** | **Sep** |
|---|---|---|---|
| Модель | `DbDataReader` | Маппинг в классы, `ClassMap` | Свой `SepReader.Row`, `Span`-API |
| Скорость | Очень высокая | Средняя | Самая высокая в большинстве бенчмарков (SIMD) |
| Аллокации | Минимальные | Заметные | Минимальные |
| Прямо в `SqlBulkCopy` | ✅ нативно | Через свой `CsvDataReader` | ❌ нужна обёртка |
| Целевые платформы | netstandard2.0+ (в т.ч. .NET Framework) | netstandard2.0+ | .NET 8+ |
| Параллельный разбор | ❌ | ❌ | ✅ `ParallelEnumerate` |
| Удобство маппинга сложных классов | Среднее (Sylvan.Data) | Лучшее | Ручное |
| Excel | Sylvan.Data.Excel — тот же `DbDataReader` | ❌ | ❌ |

> [!tip] Рекомендация
> - **Импорт в БД, ETL, единый конвейер `DbDataReader`, поддержка .NET Framework** → Sylvan.
> - **Максимальная скорость разбора на .NET 8+, своя обработка в памяти, многоядерный парсинг** → Sep.
> - **Небольшие файлы, сложный маппинг, команда уже знает** → CsvHelper (не переписывай то, что не болит).
> - Цифры «кто быстрее» меняются от версии к версии: мерь на **своих** данных (BenchmarkDotNet, урок 1).

## Практика (C#)

Типизированное чтение со схемой:

```csharp
using Sylvan.Data;
using Sylvan.Data.Csv;

var schema = Schema.Parse(
    "OrderId:long," +
    "CustomerId:int," +
    "CreatedAt:DateTime," +
    "Amount:decimal," +
    "Currency:string[3]," +
    "Comment:string?");

var options = new CsvDataReaderOptions
{
    Delimiter = ',',
    Schema = new CsvSchema(schema),
    StringFactory = new StringPool(32).GetString
};

await using var csv = CsvDataReader.Create("orders.csv", options);

Console.WriteLine(csv.GetFieldType(3));          // System.Decimal
while (await csv.ReadAsync())
{
    object amount = csv.GetValue(3);             // decimal, а не string
    string? comment = csv.IsDBNull(5) ? null : csv.GetString(5);
}
```

Биндинг в объекты (только когда объекты действительно нужны бизнес-логике):

```csharp
public sealed record Order(long OrderId, int CustomerId, DateTime CreatedAt, decimal Amount, string Currency, string? Comment);

foreach (Order o in csv.GetRecords<Order>())     // ленивый IEnumerable, привязка по именам
{
    // правило/валидация/обогащение
}
```

Трансформации над ридером — без промежуточных списков:

```csharp
using Sylvan.Data;

DbDataReader pipeline = csv
    .Where(r => r.GetDecimal(3) > 0)                               // отбросить нулевые суммы
    .Select("OrderId", "CustomerId", "CreatedAt", "Amount", "Currency")
    .WithColumns(
        new CustomDataColumn<decimal>("AmountUsd",
            r => r.GetString(4) == "EUR" ? r.GetDecimal(3) * 1.05m : r.GetDecimal(3)));

// дальше pipeline → SqlBulkCopy (урок 8) или в CSV:
await using var writer = CsvDataWriter.Create("orders-clean.csv");
await writer.WriteAsync(pipeline);
```

Обратное направление — объекты как `DbDataReader` (например, результат API → bulk insert):

```csharp
IEnumerable<Order> fromApi = await GetOrdersFromPartnerAsync();
DbDataReader reader = fromApi.AsDataReader();   // без DataTable, без копирования в память целиком
```

Конвертация Excel → CSV через тот же контракт (Sylvan.Data.Excel):

```csharp
using Sylvan.Data.Excel;

await using var xlsx = ExcelDataReader.Create("prices.xlsx");
await using var outCsv = CsvDataWriter.Create("prices.csv");
await outCsv.WriteAsync(xlsx);
```

Тот же разбор на Sep — для сравнения API:

```csharp
using nietras.SeparatedValues;

using var reader = Sep.Reader().FromFile("orders.csv");
decimal total = 0;
foreach (var row in reader)
{
    total += row["Amount"].Parse<decimal>();   // Span-based, без строк
}
```

## Грабли

> [!warning] Схема не совпала с заголовками
> Колонка в схеме называется `Amount`, в файле — `amount` или `Amount ` (с пробелом). Используй `HeaderComparer = StringComparer.OrdinalIgnoreCase`, переименование `amount>Amount` и проверку заголовков **до** чтения данных (fail fast).

> [!warning] `GetRecords<T>` возвращает ленивую последовательность
> `.ToList()` на 10 млн строк — тот же OOM, что и `ReadAllLines`. Потребляй поток; если нужен батч — бери фиксированные порции.

> [!warning] Нестабильность Sylvan.Data 0.x
> Биндер и трансформации — в пакете с версией 0.x. Зафиксируй версию, покрой маппинг тестами, читай release notes при обновлении.

> [!warning] Схема строже, чем данные
> `Amount:decimal` при значении `N/A` → исключение при `GetDecimal`/`GetValue`. Для «грязных» источников читай проблемные колонки как `string?` и валидируй сам, отправляя плохие строки в отдельный поток (урок 10).

> [!warning] Писатель и культура
> При записи CSV для другой системы (или Excel с `ru-RU`) уточни разделитель, формат дат и десятичный разделитель. Excel с русской локалью по умолчанию ждёт `;`.

## Самопроверка

> [!question]- Что изменится для `SqlBulkCopy`, если CSV прочитан со схемой, а не без неё?
> Без схемы все значения — `string`, SQL Server сам конвертирует (медленнее, ошибки культуры, пустые строки вместо `NULL`). Со схемой ридер отдаёт `decimal`, `DateTime`, `DBNull` — типы совпадают с таблицей.

> [!question]- Как отфильтровать строки и добавить вычисляемую колонку, не создавая объектов?
> Обёртки Sylvan.Data над ридером: `Where(...)`, `Select(...)`, `WithColumns(new CustomDataColumn<T>(...))`. Результат — снова `DbDataReader`.

> [!question]- Проект на .NET Framework 4.8 должен грузить 2 GB CSV в SQL Server. Sylvan или Sep?
> Sylvan: поддерживает netstandard2.0 (Sep — только .NET 8+) и нативно отдаётся в `SqlBulkCopy`.

> [!question]- Когда CsvHelper всё ещё нормальный выбор?
> Файлы небольшие, маппинг сложный (вложенные объекты, конвертеры), производительность не узкое место, команда уже его использует.

## Задание

- [ ] Описать схему для `orders.csv` с nullable `Comment` и проверить `GetFieldType`/`IsDBNull`.
- [ ] Построить цепочку `Where → Select → WithColumns → CsvDataWriter` и записать «очищенный» файл.
- [ ] BenchmarkDotNet: Sylvan vs CsvHelper vs Sep на 1 млн строк — сумма `Amount`. Записать результаты в заметку.
