[[04 — Sylvan.Data.Csv — основы|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — SIMD и векторизация]]

# Урок 5 — Sylvan: схема, биндинг, запись и сравнение

> [!summary] Коротко
> В уроке 4 Sylvan научился быстро читать ночной прайс поставщика. Но все колонки он отдаёт **строками**: `"12.50"` вместо числа 12,50, пустая строка вместо «значения нет». База данных так не работает: ей нужны числа, даты и `NULL`.
>
> **Схема** — это описание файла: в какой колонке какой тип, где разрешено «пусто», как колонка называется в коде. Со схемой `CsvDataReader` ведёт себя как настоящая таблица из базы, и загрузчик (урок 8) получает правильные типы без единой строчки преобразований.
>
> Пакет **Sylvan.Data** добавляет к ридеру три вещи:
> 1. **Трансформации прямо над ридером**: отфильтровать строки (`Where`), оставить нужные колонки (`Select`), добавить вычисляемые (`WithColumns`). Получается конвейер, в котором строки идут по одной и ничего не копится в памяти.
> 2. **Биндинг в объекты** (`GetRecords<T>`), когда бизнес-логике действительно нужны объекты, и обратное превращение — **список объектов в ридер** (`AsDataReader`).
> 3. **Запись**: `CsvDataWriter` пишет любой ридер в CSV. Пригодится для отчёта поставщику о забракованных строках.
>
> Отдельная тема — **грязные данные**. Строгая схема на «плохой» строке бросает исключение посреди 10-миллионного файла. Поэтому сомнительные колонки читаем как текст, проверяем сами, а брак отправляем в **карантин**.
>
> В конце урока сравним Sylvan, CsvHelper и Sep и выберем библиотеку для Shop B2B осознанно, по замерам.
> Проверено: Sylvan.Data.Csv 1.4.4, Sylvan.Data 0.2.17 (апрель 2026; Sylvan.Data ещё 0.x — API может меняться ⚠️).

## Цель

После урока ты сможешь:

1. Описать формат файла поставщика схемой Sylvan: типы, nullable-колонки, переименования, форматы.
2. Проверить заголовки файла **до** чтения данных и остановить импорт сразу, если формат не тот.
3. Разделить колонки на «доверенные» (строгая схема) и «грязные» (текст + своя проверка) и отправлять брак в карантин, не роняя импорт.
4. Собрать конвейер `Where → Select → WithColumns` над `DbDataReader` без промежуточных коллекций.
5. Решить, когда нужны объекты (`GetRecords<T>`), а когда достаточно ридера; превратить список объектов в ридер (`AsDataReader`).
6. Записать любой ридер в CSV для людей и других систем, не сломав им разделитель и формат чисел.
7. Выбрать между Sylvan, CsvHelper и Sep по бенчмарку на своих данных и записать выбор в ADR.

## Где мы в курсе и зачем этот урок

Что уже есть:

- **Урок 1** показал, где теряется время в импорте: наивный `PriceImport` v0 (`File.ReadAllLines` + `Split` + EF Core `AddRange`) идёт около 3 часов и съедает около 9 ГБ памяти. Мы научились мерить, а не гадать.
- **Урок 2** убрал лишние аллокации: `Span<T>`, пулы буферов, пул строк.
- **Урок 3** сделал чтение потоковым: память не растёт вместе с размером файла, поэтому 1,2 ГБ прайса проходят в контейнере на 512 МБ.
- **Урок 4** поставил Sylvan: `CsvDataReader` читает прайс в фиксированный буфер, `GetDecimal` разбирает число прямо из буфера, без строки.

Что осталось нерешённым. Вот как выглядит самый большой ночной фид — 10 млн строк, ≈ 1,2 ГБ:

```text
sku;supplier_id;price;currency;stock;updated_at;title
DRL-500-BLK;17;89.90;EUR;40;2026-12-27T23:15:00Z;"Дрель ударная, 500 Вт"
SCR-12-SET;17;N/A;EUR;;2026-12-27T23:15:00Z;"Набор отвёрток; 12 шт."
ANC-8X60;17;0.35;CHF;12000;2026-12-27T23:15:00Z;
```

У ридера из урока 4 три проблемы:

1. **Всё — строки.** `GetValue(2)` вернёт `"89.90"`. Загрузчик в PostgreSQL (урок 8) получит текст, и базе придётся конвертировать каждое значение самой — медленнее и с риском ошибок культуры (`89,90` против `89.90`).
2. **Пусто — не NULL.** У `SCR-12-SET` пустой `stock`. Без схемы это `""`, а в таблице нужен `NULL` («остаток неизвестен»), а не ошибка «пустая строка — не число».
3. **Грязь.** `N/A` в цене. Если просто объявить цену числом, импорт упадёт на этой строке — возможно, на 6-миллионной, через минуту работы. А таких строк в ночном фиде около 0,1 % — примерно 10 000.

Этот урок решает все три и готовит «чистый» поток строк для конвейера (урок 7) и массовой загрузки (урок 8).

| Результат урока | Где используется |
|---|---|
| Схема фида `PriceFeed` и проверка заголовков | Стадия чтения в конвейере — урок 7; типы колонок для `COPY`/`SqlBulkCopy` — урок 8; практикум — урок 11 |
| `PriceRowGate`: проверка строк, карантин, порог брака 1 % | Повторный запуск и poison-записи — урок 10; оценка числа строк для порога — урок 6 (`FeedPrescan`) |
| Ридер `clean` (конвейер `Where → Select → WithColumns`) | Батчи и backpressure — урок 7; загрузка в staging — урок 8 |
| `AsDataReader` для объектов из API партнёра | Тот же загрузчик для JSON-фидов — уроки 8 и 9 |
| Бенчмарк Sylvan / CsvHelper / Sep и ADR выбора | Почему Sep быстрее — урок 6 (SIMD); раздел «Технологии» в архитектуре импорта — урок 10 |

## Термины

- **Схема (`Schema`, пакет Sylvan.Data)** — описание колонок: имя, тип, можно ли «пусто», размер, формат. Создаётся из строки (`Schema.Parse("…")`) или из описания колонок другого ридера (`GetColumnSchema()`). *В Shop B2B:* «`price` — число `decimal`, `stock` — целое или пусто, `title` — текст или пусто».
- **`CsvSchema`** — обёртка над `Schema`, которую понимает `CsvDataReaderOptions.Schema` (реализует `ICsvSchemaProvider`).
- **`CsvSchema.Nullable`** — готовая схема «все колонки — текст, пустое поле = `NULL`». Удобна, когда типы неизвестны, но пустоту нужно отличать от значения.
- **`ICsvSchemaProvider`** — свой поставщик схемы: метод `DbColumn? GetColumn(string? name, int ordinal)` решает, какой тип у колонки по её имени и номеру. *В Shop B2B:* у 40 поставщиков заголовки называются по-разному (`price`, `Preis`, `unit_price`) — провайдер сводит их к одному контракту.
- **Nullable-колонка** — колонка, где «значения нет» — допустимое состояние. Ридер отвечает `IsDBNull(i) == true`, загрузчик пишет в базу `NULL`.
- **Контракт фида** — договорённость с поставщиком о формате файла: колонки, типы, разделитель, кодировка. Схема — машинная запись этого контракта.
- **Fail fast** — «падай сразу»: проверить то, что можно проверить до основной работы (заголовки, кодировку), и остановиться в первую секунду, а не на середине файла, когда часть строк уже ушла в базу.
- **Карантин (quarantine)** — отдельный файл для забракованных строк: номер записи, сырое значение, причина. Импорт продолжается, а поставщик получает отчёт.
- **Data binder** — `GetRecords<T>()`: превращает строки ридера в объекты `T`, сопоставляя колонки и свойства по именам. Последовательность ленивая: объект создаётся, когда ты до него дошёл.
- **`AsDataReader()`** — обратное направление: `IEnumerable<T>` → `DbDataReader`. Объекты из API выглядят для загрузчика так же, как строки CSV.
- **`CsvDataWriter`** — пишет любой `DbDataReader` в CSV: строку за строкой, без накопления.
- **CsvHelper** — самая популярная CSV-библиотека .NET. Удобный маппинг классов (`ClassMap`, конвертеры), но больше аллокаций и ниже скорость.
- **Sep** — CSV-библиотека (автор nietras) на SIMD для .NET 8+. Обычно самая быстрая в бенчмарках, API на `Span`.

## Теория

### 1. «Всё — строки»: почему это проблема

Представь, что склад принимает накладные от поставщиков. Кладовщик получил бланк, где в графе «Количество» написано «сорок», в другой накладной — «40», в третьей — пусто, в четвёртой — «нет». Каждый раз он должен сам решать, что это значит. Сорок раз за вечер — терпимо. Десять миллионов раз за ночь — нет.

Ридер без схемы — именно такой кладовщик. Он честно отдаёт текст, а решать «что это значит» приходится коду дальше по цепочке. В PriceImport это значит три вещи:

- **Конвертация в каждом месте.** Валидатор вызывает `decimal.Parse`, отчёт вызывает `decimal.Parse`, загрузчик снова конвертирует. Три разбора одного числа.
- **Пусто превращается в мусор.** Пустой `stock` уходит в базу как `""`. Колонка `stock integer` такую строку не примет, и загрузка 10 млн строк падает на первой же пустой ячейке.
- **Нет единого места, где записан формат.** Где-то в коде `Split(';')[4]`, где-то `GetString(4)`. Поставщик переставил колонки — и программа молча читает остаток в поле цены.

Решение — записать договорённость о формате **один раз**, в одном месте, и пусть ридер сам отдаёт числа, даты и `NULL`. Это и есть схема.

### 2. Схема: бланк с подписанными графами

Схема — как типографский бланк накладной: у каждой графы подпись и формат («Количество, целое число», «Дата, ДД.ММ.ГГГГ», «Примечание, можно не заполнять»). Заполнить такой бланк неправильно трудно, а проверить — легко.

Схема Sylvan записывается одной строкой, колонки через запятую. У каждой колонки до шести частей:

```
BaseName>MappedName:Type[Size]?{Format}
```

Разберём на колонках прайса:

- `price>Price:decimal` — в файле колонка `price`, в коде будет называться `Price`, тип `decimal`.
- `stock>Stock:int?` — целое число; `?` значит «может быть пусто», пустое поле станет `DBNull`.
- `currency>Currency:string[3]` — строка длиной до 3 символов. Размер Sylvan не проверяет при чтении, но его видят те, кто строит по схеме таблицу или настраивает загрузку.
- `title>Title:string?` — строка, может быть пустой.

Теперь сводка — столбец «Фрагмент» показывает часть записи, «Пример» — как она выглядит, «Смысл» — что она меняет:

| Фрагмент | Пример | Смысл |
|---|---|---|
| `Name` | `Comment` | Колонка-строка (тип по умолчанию) |
| `:Type` | `Amount:decimal` | Тип колонки |
| `[Size]` | `Currency:string[3]` | Размер (полезно для генерации DDL/`SqlBulkCopy`) |
| `?` | `ShippedAt:DateTime?` | Nullable: пустое поле → `DBNull` |
| `{Format}` | `CreateDate:DateTime{yyyyMMdd}` | Формат разбора |
| `Base>Mapped` | `cust_id>CustomerId:int` | Переименование заголовка |

Что меняется в поведении ридера, когда схема есть:

- `GetFieldType(2)` отвечает `System.Decimal`, а не `System.String`. Загрузчик (урок 8) смотрит именно сюда, когда решает, как передать колонку в базу.
- `GetValue(2)` возвращает упакованный `decimal`, `GetDecimal(2)` — сам `decimal`, без строки.
- `IsDBNull(4)` для пустого `stock` отвечает `true`. В базу уйдёт `NULL`.
- `GetColumnSchema()` возвращает описание колонок — его можно сравнить с таблицей в базе и упасть сразу, если они разошлись.

Откуда брать схему:

1. **Из строки в коде** (`Schema.Parse`). Подходит, когда формат один и стабильный.
2. **Из таблицы в базе.** Открываешь `SELECT * FROM staging.prices WHERE false`, берёшь `reader.GetColumnSchema()` и строишь `new Schema.Builder(columns).Build()` ⚠️ (проверь имя билдера в своей версии Sylvan.Data). Тогда контракт файла буквально равен контракту таблицы.
3. **Из конфигурации поставщика** через свой `ICsvSchemaProvider`. У Shop B2B 40 поставщиков. Большинство присылает одинаковый формат, но у двух колонка цены называется `unit_price`, а у одного даты в формате `dd.MM.yyyy`. Вместо 40 веток `if` — по файлу настроек на поставщика (`feeds/supplier-23.json`) и провайдер, который по имени колонки находит нужный тип и формат.

> [!tip] Схема — это контракт, а у контракта есть версии
> Когда поставщик добавляет колонку или меняет формат даты, это то же самое, что изменение схемы события в брокере. Правила те же: добавлять — можно, если новая колонка необязательная; переименовывать и менять тип — только с новой версией контракта и периодом, когда принимаются обе. Подробно про эволюцию контрактов — в [[Event-Driven Architecture и брокеры — курс/08 — Schema evolution и contracts|уроке 8 курса EDA]].

### 3. Строгая схема против грязных данных

Тут начинается главное противоречие урока.

Строгая схема прекрасна, пока данные честные. Объявили `price>Price:decimal` — и на строке `SCR-12-SET;17;N/A;…` ридер бросит исключение при `GetDecimal` или `GetValue`. В 10-миллионном файле это значит: 40 секунд работы, исключение, импорт остановлен, полмиллиона строк уже ушли в staging-таблицу, и завтра утром менеджеры смотрят на вчерашние цены.

Можно сделать наоборот: все колонки читать текстом и проверять всё самим. Тогда мы теряем то, ради чего брали схему: типы, `NULL`, единое место формата.

Рабочий компромисс — **разделить колонки на две зоны**:

- **Доверенные** колонки — те, которые поставщик формирует автоматически и которые ни разу не ломались: `supplier_id`, `updated_at`. Для них строгая схема. Если такая колонка сломалась — это уже не «грязная строка», а сломанный файл, и правильно остановиться.
- **Граничные** колонки — те, куда попадает ручной ввод или «особые значения»: `price` (`N/A`, `по запросу`, `12,50` с запятой), `sku` (пробелы, кириллические буквы-двойники). Их читаем как `string?`, проверяем своим кодом, а плохие строки отправляем в карантин.

Аналогия: на таможне паспорт проверяет автомат — он либо читается, либо нет, и тогда человек идёт к инспектору. А декларацию с рукописными пометками всегда смотрит инспектор, потому что там бывает что угодно.

Ещё одно правило — **порог брака**. 0,1 % плохих строк (≈ 10 000 из 10 млн) — обычная ночь: грузим хорошие, плохие в карантин, поставщику отчёт. Но если брака стало 30 %, это не «грязные строки», а сломанный файл: поставщик сдвинул колонки или прислал не ту выгрузку. Грузить 70 % «хороших» строк такого файла опасно — скорее всего, они тоже неправильные, просто прошли проверку случайно. Поэтому в PriceImport порог: **больше 1 % брака — весь файл в карантин, ничего не загружаем**.

Сводка решений — колонка «Ситуация» описывает, что случилось, «Что делаем» — реакцию импорта:

| Ситуация | Что делаем | Почему |
|---|---|---|
| Сломана доверенная колонка (`supplier_id` не число) | Останавливаем импорт файла | Файл сломан целиком, строке-за-строкой это не исправить |
| Плохое значение в граничной колонке, брака ≤ 1 % | Строку в карантин, импорт продолжается | Обычная грязь; поставщик исправит по отчёту |
| Брака > 1 % | Весь файл в карантин, ничего не грузим | Скорее всего, формат сломан, «хорошие» строки тоже под подозрением |
| Заголовки не совпали с контрактом | Останавливаемся до чтения данных (fail fast) | Секунда вместо минуты работы впустую; данные не тронуты |

> [!note] Почему не `try/catch` вокруг `GetDecimal`
> Исключение в .NET — дорогая операция: сбор стека, раскрутка. 10 000 исключений за ночь — это заметные секунды, а если брака станет 30 % — минуты. `TryParse` по куску буфера стоит наносекунды. Подробнее — [[Стоимость исключений в коде]].

### 4. Конвейер на `DbDataReader`: станции на ленте

Теперь — как соединить чтение, проверку и вычисления, не собирая 10 млн строк в список.

Представь ленту на складе. Посылки едут по одной. На первой станции контролёр снимает с ленты повреждённые (фильтр). На второй — упаковщик выбрасывает лишние вкладыши (оставляет нужные колонки). На третьей — наклеивают ярлык с ценой в евро (вычисляемая колонка). Ни одна станция не складывает посылки в кучу: каждая берёт одну, обрабатывает и передаёт дальше.

Так устроены трансформации Sylvan.Data. Каждая из них — **обёртка над ридером**, которая сама является `DbDataReader`:

```mermaid
flowchart LR
    CSV[CsvDataReader<br/>+ CsvSchema] --> W[Where<br/>фильтр строк]
    W --> SEL[Select<br/>нужные колонки]
    SEL --> WC[WithColumns<br/>вычисляемые колонки]
    WC --> OUT1[SqlBulkCopy / COPY]
    WC --> OUT2[CsvDataWriter]
    WC --> OUT3["GetRecords&lt;T&gt;<br/>объекты для бизнес-логики"]
```

Что происходит, когда загрузчик в конце цепочки вызывает `Read()`:

1. `WithColumns.Read()` вызывает `Select.Read()`, тот — `Where.Read()`.
2. `Where.Read()` вызывает `CsvDataReader.Read()` и проверяет условие. Не подошла строка — читает следующую, пока не найдёт подходящую.
3. Строка «поднимается» обратно. Загрузчик читает колонки: обычные берутся из CSV-буфера, вычисляемые считаются в момент обращения.

Ничего не накапливается: в памяти всегда одна текущая строка и буфер Sylvan. 1,2 ГБ или 120 ГБ — память та же. Это продолжение идеи урока 3 («конвейер вместо разгрузки всего грузовика»), только на уровне строк, а не байтов.

Два следствия, которые важно запомнить:

- **Всё ленивое.** Условие `Where` выполняется, только когда кто-то читает дальше. Пока загрузчик не дочитал ридер до конца, счётчик брака неполный. Решение «брака больше 1 %?» можно принимать только **после** полного прохода.
- **После `Select` номера колонок другие.** Было семь колонок, оставили шесть в другом порядке — `GetDecimal(2)` теперь читает не то. Номера (`ordinal`) получай заново через `GetOrdinal` у того ридера, который читаешь.

### 5. Объекты: когда они нужны и когда нет

Привычный путь в .NET — «прочитать в объекты, а потом работать с ними». Для 10 млн строк это 10 млн объектов `NormalizedPrice` и ещё больше строк внутри них — то, от чего мы уходили в уроке 2.

Правило простое: **объекты нужны тогда, когда с данными работает бизнес-логика, а не просто перекладывание**. В PriceImport перекладывание — это «прочитать → проверить формат → посчитать цену в евро → загрузить». Ему объекты не нужны: ридер прямо отдаётся в загрузчик.

А вот правило «цена выросла больше чем на 30 % к вчерашней — пометить как подозрительную и не публиковать» — это бизнес-логика. Ей нужен `NormalizedPrice`, справочник вчерашних цен, сравнение. Здесь `GetRecords<NormalizedPrice>()` уместен — но порциями (например, по 10 000), чтобы в памяти одновременно жила одна порция.

Есть и обратное направление. Мелкий поставщик не присылает CSV, а отдаёт цены через API в JSON — около 50 000 позиций. Мы получаем `List<NormalizedPrice>`. Писать второй загрузчик «для объектов»? Нет: `AsDataReader()` превращает список в `DbDataReader`, и тот же загрузчик из урока 8 грузит его так же, как CSV.

```mermaid
flowchart LR
    CSV[CSV фид] --> R1[DbDataReader]
    API[JSON из API партнёра] --> OBJ["List&lt;NormalizedPrice&gt;"] -->|AsDataReader| R2[DbDataReader]
    XLSX[Excel мелкого поставщика] --> R3[ExcelDataReader]
    R1 --> L[Один загрузчик<br/>урок 8]
    R2 --> L
    R3 --> L
    R1 -.->|"GetRecords&lt;T&gt; порциями"| BL[Правила цен<br/>бизнес-логика]
```

Что заметить: `DbDataReader` работает как **общий разъём** — как USB для данных. Любой источник, который умеет «быть ридером», подключается к одному загрузчику. Sylvan.Data.Excel даёт такой же ридер для `.xlsx`, поэтому Excel от мелкого поставщика не требует отдельного кода.

### 6. Запись: CSV для людей и для других систем

Обратная задача — выгрузить данные в CSV. В PriceImport таких выгрузок две:

- **Отчёт о браке для поставщика.** Его откроет менеджер поставщика в Excel.
- **Очищенный файл** для отладки и повторной загрузки.

`CsvDataWriter` принимает любой `DbDataReader` и пишет строку за строкой. Тонкость в том, **кто будет читать файл**. Excel с русскими региональными настройками по умолчанию ждёт разделитель `;` и запятую в дробях. Отдай ему `,` и `89.90` — увидишь всё в одной колонке. Другой системе, наоборот, нужен `InvariantCulture`, ISO-даты и, возможно, `,`. Значит, у каждой выгрузки свой контракт, как и у входного фида. Записывай его так же явно: разделитель, культура, формат дат, кодировка (для Excel — UTF-8 с BOM, иначе кириллица превратится в «кракозябры» ⚠️ проверь на своей версии Excel).

### Sylvan vs CsvHelper vs Sep

Осталось выбрать библиотеку. Обычно этот выбор делают «по привычке», но у трёх библиотек разная модель, и это важнее, чем скорость.

- **CsvHelper** думает **классами**: «опиши, как колонка ложится в свойство, — получишь объекты». Удобно для сложного маппинга (вложенные объекты, конвертеры). Платишь объектом и строками на каждую запись.
- **Sylvan** думает **таблицей**: «вот ридер, как у результата SQL-запроса». Почти без аллокаций и прямо подключается к `SqlBulkCopy`, писателям и трансформациям. Работает даже на .NET Framework.
- **Sep** думает **байтами и Span**: «вот строка, вот поле как `ReadOnlySpan<char>`, разбирай сам». Самая быстрая модель (SIMD, урок 6), умеет разбирать на нескольких ядрах. Но к `SqlBulkCopy` её надо подключать своей обёрткой, и она только для .NET 8+.

Сводка — по строкам критерии, по столбцам библиотеки:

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

**Что выбираем для Shop B2B.** Главная работа PriceImport — довезти строки до PostgreSQL. Урок 1 показал, что основное время уходит на загрузку в базу, а не на разбор: чтение и разбор 1,2 ГБ занимают ≈ 25 с, а загрузка через `COPY` — ≈ 60 с, и потом ещё `MERGE` (порядок величин, на твоей машине будет иначе). Значит, решает не «кто быстрее разбирает», а «кто проще подключается к загрузчику и Excel-фидам». Выбор — **Sylvan**. Sep держим в запасе: если когда-нибудь появится обработка в памяти, где разбор станет узким местом, — перемерим.

## Практика

Продолжаем проект `PriceImport` (.NET 10). Все шаги — на прайсе поставщика из начала урока.

```bash
dotnet add package Sylvan.Data.Csv
dotnet add package Sylvan.Data          # схема, трансформации, биндер (0.x!)
dotnet add package Sylvan.Data.Excel    # шаг 7
dotnet add package Sylvan.Common        # StringPool
```

### Шаг 1. Контракт фида в одном месте

```csharp
// PriceImport/Feed/PriceFeed.cs
using System.Globalization;
using Sylvan;
using Sylvan.Data;
using Sylvan.Data.Csv;

public static class PriceFeed
{
    public static readonly string[] RequiredHeaders =
        ["sku", "supplier_id", "price", "currency", "stock", "updated_at", "title"];

    // Для доверенного поставщика: всё строго типизировано.
    public static readonly Schema Strict = Schema.Parse(
        "sku>Sku:string[64]," +
        "supplier_id>SupplierId:int," +
        "price>Price:decimal," +
        "currency>Currency:string[3]," +
        "stock>Stock:int?," +
        "updated_at>UpdatedAt:DateTimeOffset," +
        "title>Title:string?");

    // Для обычного поставщика: граничные колонки (sku, price) — текстом, проверяем сами.
    public static readonly Schema Lenient = Schema.Parse(
        "sku>Sku:string?," +
        "supplier_id>SupplierId:int," +
        "price>PriceRaw:string?," +
        "currency>Currency:string[3]," +
        "stock>Stock:int?," +
        "updated_at>UpdatedAt:DateTimeOffset," +
        "title>Title:string?");

    public static CsvDataReaderOptions Options(Schema schema, StringPool pool) => new()
    {
        Delimiter = ';',                       // контракт: явно, без автоопределения
        HasHeaders = true,
        Schema = new CsvSchema(schema),
        HeaderComparer = StringComparer.OrdinalIgnoreCase,
        Culture = CultureInfo.InvariantCulture,
        StringFactory = pool.GetString,        // "EUR", "CHF" создаются один раз
        BufferSize = 1 << 20,                  // длинные title с переносами строк
    };

    // Fail fast: читаем только заголовок, без схемы, и сверяем с контрактом.
    public static void EnsureHeaders(string path)
    {
        using var probe = CsvDataReader.Create(path, new CsvDataReaderOptions { Delimiter = ';' });
        var actual = Enumerable.Range(0, probe.FieldCount)
            .Select(i => probe.GetName(i).Trim())
            .ToHashSet(StringComparer.OrdinalIgnoreCase);

        var missing = RequiredHeaders.Where(h => !actual.Contains(h)).ToArray();
        if (missing.Length > 0)
            throw new FeedFormatException(
                $"{Path.GetFileName(path)}: нет колонок {string.Join(", ", missing)}; " +
                $"есть: {string.Join(", ", actual)}");
    }
}

public sealed class FeedFormatException(string message) : Exception(message);
```

**Что заметить.**

- Две схемы — это две зоны из теории. `Strict` — для поставщика, который годами присылает идеальные файлы. `Lenient` читает `sku` и `price` текстом: проверять их будем сами.
- `price>PriceRaw` — переименование подсказывает читателю кода, что это **сырое** значение, а не готовая цена.
- `updated_at` — `DateTimeOffset`, а не `DateTime`. Значение `2026-12-27T23:15:00Z` с `DateTime` по умолчанию превращается в **местное** время сервера (грабли ниже). `DateTimeOffset` сохраняет смещение ⚠️ (проверь, что твоя версия Sylvan разбирает `DateTimeOffset` из схемы; есть опция `DateTimeOffsetFormat`).
- `EnsureHeaders` открывает файл второй раз, но читает только первую строку — это миллисекунды. Зато поставщик, приславший `prise` вместо `price`, получит понятную ошибку в первую секунду.

### Шаг 2. Что видит потребитель со строгой схемой

```csharp
var pool = new StringPool(32);
PriceFeed.EnsureHeaders("feeds/supplier-17/2026-12-28.csv");

await using var csv = CsvDataReader.Create(
    "feeds/supplier-17/2026-12-28.csv", PriceFeed.Options(PriceFeed.Strict, pool));

int price = csv.GetOrdinal("Price"), stock = csv.GetOrdinal("Stock");
Console.WriteLine(csv.GetFieldType(price));          // System.Decimal

foreach (var col in csv.GetColumnSchema())
    Console.WriteLine($"{col.ColumnName,-12} {col.DataType?.Name,-15} null={col.AllowDBNull}");

while (await csv.ReadAsync())
{
    decimal p = csv.GetDecimal(price);               // из буфера, без строки
    int? s = csv.IsDBNull(stock) ? null : csv.GetInt32(stock);
}
```

**Что заметить.**

- `GetOrdinal("Price")` — по **новому** имени из схемы. Ordinals получаем один раз до цикла (урок 4).
- `GetColumnSchema()` печатает контракт так, как его видит загрузчик. Это полезно положить в лог в начале импорта: при разборе инцидента сразу видно, с какой схемой читали.
- На строке с `N/A` этот код упадёт. Для поставщика 17 это правильно, если мы договорились, что он присылает только числа. Для остальных — шаг 3.

### Шаг 3. Граничные колонки и карантин

```csharp
// PriceImport/Feed/PriceRowGate.cs
using System.Data.Common;
using System.Globalization;
using Sylvan.Data.Csv;

public sealed record RejectedRow(long Record, string? Sku, string Column, string? RawValue, string Reason);

public sealed class PriceRowGate
{
    private readonly CsvDataReader _csv;
    private readonly IReadOnlyDictionary<string, decimal> _toEur;
    private readonly int _sku, _price, _currency, _stock;
    private readonly int _hardCap;
    private readonly List<RejectedRow> _rejected = new();

    public PriceRowGate(CsvDataReader csv, IReadOnlyDictionary<string, decimal> toEur, int hardCap)
    {
        _csv = csv; _toEur = toEur; _hardCap = hardCap;
        _sku = csv.GetOrdinal("Sku");
        _price = csv.GetOrdinal("PriceRaw");
        _currency = csv.GetOrdinal("Currency");
        _stock = csv.GetOrdinal("Stock");
    }

    public long Records { get; private set; }
    public long Accepted { get; private set; }
    public decimal CurrentPriceEur { get; private set; }     // цена текущей принятой строки
    public IReadOnlyList<RejectedRow> Rejected => _rejected;

    // Сигнатура подходит для Where(Func<DbDataReader, bool>)
    public bool Accept(DbDataReader _)
    {
        Records++;

        ReadOnlySpan<char> sku = _csv.GetFieldSpan(_sku);             // ⚠️ Sylvan 1.2+
        if (sku.IsEmpty || sku.Length > 64)
            return Reject("sku", sku, "SKU пустой или длиннее 64 символов");

        ReadOnlySpan<char> raw = _csv.GetFieldSpan(_price);
        if (!decimal.TryParse(raw, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var price)
            || price <= 0)
            return Reject("price", raw, "цена не положительное число");

        string currency = _csv.GetString(_currency);                 // из StringPool, без аллокации
        if (!_toEur.TryGetValue(currency, out var rate))
            return Reject("currency", currency, "неизвестная валюта");

        if (!_csv.IsDBNull(_stock) && _csv.GetInt32(_stock) < 0)
            return Reject("stock", _csv.GetString(_stock), "отрицательный остаток");

        CurrentPriceEur = Math.Round(price * rate, 2, MidpointRounding.ToEven);
        Accepted++;
        return true;
    }

    private bool Reject(string column, ReadOnlySpan<char> raw, string reason)
    {
        if (_rejected.Count >= _hardCap)
            throw new FeedRejectedException($"брака больше {_hardCap:N0} строк — файл в карантин целиком");

        _rejected.Add(new RejectedRow(Records, _csv.GetString(_sku), column, raw.ToString(), reason));
        return false;
    }
}

public sealed class FeedRejectedException(string message) : Exception(message);
```

**Что заметить.**

- `GetFieldSpan` отдаёт кусок буфера как `ReadOnlySpan<char>` — без строки. `decimal.TryParse` умеет разбирать span. На 10 млн строк это 10 млн строк-цен, которых **не будет** ⚠️ (метод есть в Sylvan.Data.Csv 1.2+; если в твоей версии его нет — `GetString` с `StringPool` нельзя: цен миллионы разных, пул раздуется, см. грабли).
- `NumberStyles.AllowDecimalPoint` без `AllowThousands`: `1,250.00` и `12,50` уйдут в карантин, а не превратятся молча в 1250 или 1250,00. Лучше отчёт поставщику, чем неправильная цена в каталоге.
- Строки, которые мы создаём (`raw.ToString()`, `GetString(_sku)`), появляются только для брака — около 10 000 штук за ночь.
- `_hardCap` защищает память: если файл сломан целиком, мы не станем копить 10 млн записей о браке. Порог 1 % от реального числа строк проверяем после прохода (шаг 5). Заранее оценить число строк научимся в уроке 6 (`FeedPrescan`).
- `Records` — номер **записи**, а не строки файла. Название товара в кавычках может содержать перенос строки, и тогда одна запись занимает две строки файла. Поставщику в отчёте важно, какая запись; если нужен номер физической строки — у Sylvan есть `RowNumber` ⚠️.
- `stock` остался строгим (`int?`): поставщики формируют его автоматически. Если там окажется `abc`, `GetInt32` бросит исключение и файл остановится — по правилу «сломана доверенная колонка».

### Шаг 4. Конвейер: фильтр, колонки, вычисления

```csharp
using System.Data.Common;
using Sylvan;
using Sylvan.Data;
using Sylvan.Data.Csv;

var path = "feeds/supplier-23/2026-12-28.csv";
var pool = new StringPool(32);
var toEur = await fx.GetRatesToEurAsync(DateOnly.FromDateTime(DateTime.UtcNow), ct);  // загружаем один раз
var batchId = Guid.NewGuid();

PriceFeed.EnsureHeaders(path);
await using var csv = CsvDataReader.Create(path, PriceFeed.Options(PriceFeed.Lenient, pool));
var gate = new PriceRowGate(csv, toEur, hardCap: 100_000);

DbDataReader clean = csv
    .Where(gate.Accept)                                                // брак отсеивается
    .Select("Sku", "SupplierId", "Currency", "Stock", "UpdatedAt", "Title")  // PriceRaw выбросили
    .WithColumns(
        new CustomDataColumn<decimal>("PriceEur", _ => gate.CurrentPriceEur),
        new CustomDataColumn<Guid>("ImportBatchId", _ => batchId));
```

**Что заметить.**

- Ничего ещё не прочитано. `clean` — описание конвейера; работа начнётся, когда кто-то вызовет `clean.Read()`.
- `PriceEur` берётся из `gate.CurrentPriceEur`: цену уже разобрали в `Accept`, второй раз её не парсим. Это работает, потому что ридер **последовательный**: вычисляемая колонка читается для той же строки, которую только что принял `Where`. Если отдать `clean` нескольким потокам, этот приём сломается — параллелизм разберём в уроке 7.
- `ImportBatchId` — номер загрузки. В уроке 8 он позволит найти в staging-таблице строки именно этого запуска, а в уроке 10 — безопасно перезапустить импорт после сбоя.
- Курсы валют — словарь, загруженный один раз на импорт. В исходной версии урока курс был зашит в код (`* 1.05m`) — для учебного примера ладно, в реальном импорте курс меняется каждый день.
- Сигнатуры `Where`, `Select`, `WithColumns` и `CustomDataColumn<T>` — из Sylvan.Data 0.x ⚠️. Зафиксируй версию пакета.

### Шаг 5. Выход: чистый файл, карантин, решение по порогу

```csharp
// Чистый поток: пока в файл (для отладки), в уроке 8 — сразу в staging через COPY.
await using (var writer = CsvDataWriter.Create("out/supplier-23/prices-clean.csv"))
{
    await writer.WriteAsync(clean, ct);
}

// Только теперь gate видел все строки — можно решать.
double rejectedShare = gate.Records == 0 ? 0 : (double)gate.Rejected.Count / gate.Records;

// Отчёт поставщику: ';' и UTF-8 с BOM, чтобы Excel открыл с кириллицей ⚠️ опции писателя проверь в своей версии
await using (var report = CsvDataWriter.Create(
    "quarantine/supplier-23/2026-12-28-rejected.csv",
    new CsvDataWriterOptions { Delimiter = ';' }))
{
    await report.WriteAsync(gate.Rejected.AsDataReader(), ct);
}

if (rejectedShare > 0.01)
    throw new FeedRejectedException(
        $"брак {rejectedShare:P2} > 1 % — файл в карантин, staging не публикуем");

log.LogInformation("Принято {Accepted:N0} из {Records:N0}, брак {Share:P2}",
    gate.Accepted, gate.Records, rejectedShare);
```

**Что заметить.**

- Порядок важен: сначала **полный проход**, потом решение. Пока писатель не дочитал `clean`, счётчики неполные (ленивость из теории).
- «Файл в карантин» не означает «откатить уже загруженное вручную». В уроке 8 загрузка идёт во временную staging-таблицу, а в основную таблицу данные попадают через `MERGE` только после этой проверки. Здесь мы готовим это решение.
- Отчёт о браке пишется через тот же `CsvDataWriter`, а список `RejectedRow` превращается в ридер через `AsDataReader` — без отдельного кода записи.
- Около 10 000 записей брака в памяти — это порядка мегабайта. Ограничение `hardCap` не даёт этой цифре вырасти до гигабайт на сломанном файле.

### Шаг 6. Объекты для бизнес-логики — порциями

```csharp
// Не путать с PriceRow из урока 2: там «сырая» строка фида на одну итерацию,
// здесь — нормализованная запись (цена в EUR, номер партии импорта) для бизнес-правил.
public sealed record NormalizedPrice(
    string Sku, int SupplierId, string Currency, int? Stock,
    DateTimeOffset UpdatedAt, string? Title, decimal PriceEur, Guid ImportBatchId);

// Правило: цена выросла больше чем на 30 % к вчерашней — помечаем, не публикуем без проверки.
foreach (NormalizedPrice[] chunk in clean.GetRecords<NormalizedPrice>().Chunk(10_000))
{
    var yesterday = await prices.GetCurrentAsync(chunk.Select(r => r.Sku), supplierId: 23, ct);
    foreach (var row in chunk)
        if (yesterday.TryGetValue(row.Sku, out var old) && row.PriceEur > old * 1.30m)
            suspicious.Add(row.Sku);
}
```

**Что заметить.**

- `GetRecords<T>` — ленивая последовательность, привязка по именам колонок. `Chunk(10_000)` держит в памяти одну порцию, а не 10 млн объектов.
- Справочник вчерашних цен запрашивается **на порцию** (один запрос на 10 000 SKU), а не на каждую строку — иначе получится 10 млн запросов в базу.
- `clean` можно прочитать **один раз**. Нельзя сначала записать его в файл (шаг 5), а потом пройти ещё раз биндером — ридер уже в конце. В реальном PriceImport правило цен станет отдельной стадией конвейера (урок 7).
- Биндер Sylvan.Data для позиционного record ищет конструктор с параметрами по именам колонок ⚠️. Если в твоей версии он требует свойства с сеттерами — объяви `NormalizedPrice` с `{ get; init; }`.

### Шаг 7. Другие источники через тот же разъём

Объекты из API партнёра — как ридер:

```csharp
IReadOnlyList<NormalizedPrice> fromApi = await partnerApi.GetPricesAsync(supplierId: 31, ct);  // ≈ 50 000 позиций
DbDataReader apiReader = fromApi.AsDataReader();   // без DataTable, без копирования
// apiReader → тот же загрузчик, что и для CSV (урок 8)
```

Excel мелкого поставщика (≈ 2 000 строк) — через тот же контракт Sylvan.Data.Excel:

```csharp
using Sylvan.Data.Excel;

await using var xlsx = ExcelDataReader.Create("feeds/supplier-38/prices.xlsx");
await using var outCsv = CsvDataWriter.Create("feeds/supplier-38/prices.csv");
await outCsv.WriteAsync(xlsx);
```

**Что заметить.**

- 50 000 объектов из API в памяти — нормально: это мегабайты. Для API с миллионами записей нужен потоковый `IAsyncEnumerable<T>` (урок 3), а не список.
- Excel можно не конвертировать в CSV, а сразу отдать `ExcelDataReader` в конвейер со схемой. Конвертация полезна, когда хочется хранить «как пришло» в одном формате для повторной загрузки (урок 10).

### Шаг 8. Тот же разбор на Sep и бенчмарк трёх библиотек

API Sep — для сравнения:

```csharp
using nietras.SeparatedValues;

using var reader = Sep.New(';').Reader().FromFile("data/prices-1m.csv");   // ⚠️ сверить API с версией Sep
int priceCol = reader.Header.IndexOf("price");
decimal total = 0;
foreach (var row in reader)
{
    total += row[priceCol].Parse<decimal>();   // Span-based, без строк
}
```

Бенчмарк на 1 млн строк фида (первый миллион, без брака — сравниваем разбор, а не обработку ошибок):

```csharp
// PriceImport.Benchmarks/CsvLibBench.cs
using System.Globalization;
using BenchmarkDotNet.Attributes;
using CsvHelper;
using CsvHelper.Configuration;
using nietras.SeparatedValues;
using Sylvan.Data.Csv;

[MemoryDiagnoser]
public class CsvLibBench
{
    private const string File = "data/prices-1m.csv";

    [Benchmark(Baseline = true)]
    public decimal ReadWithSylvan()
    {
        using var csv = CsvDataReader.Create(File, new CsvDataReaderOptions { Delimiter = ';' });
        int price = csv.GetOrdinal("price");
        decimal total = 0;
        while (csv.Read()) total += csv.GetDecimal(price);
        return total;
    }

    [Benchmark]
    public decimal ReadWithCsvHelper()
    {
        using var text = new StreamReader(File);
        using var csv = new CsvReader(text, new CsvConfiguration(CultureInfo.InvariantCulture) { Delimiter = ";" });
        csv.Read(); csv.ReadHeader();
        int price = csv.GetFieldIndex("price");
        decimal total = 0;
        while (csv.Read()) total += csv.GetField<decimal>(price);
        return total;
    }

    [Benchmark]
    public decimal ReadWithSep()
    {
        using var reader = Sep.New(';').Reader().FromFile(File);
        int price = reader.Header.IndexOf("price");
        decimal total = 0;
        foreach (var row in reader) total += row[price].Parse<decimal>();
        return total;
    }
}
```

Как может выглядеть результат (**порядок величин, на твоей машине будет иначе**):

| Method | Mean | Ratio | Allocated |
|---|---|---|---|
| ReadWithSylvan | ~0,4 s | 1.00 | ~1 MB |
| ReadWithCsvHelper | ~1,5 s | ~3.5 | сотни MB |
| ReadWithSep | ~0,25 s | ~0.6 | ~1 MB |

**Что заметить.**

- Методы названы `ReadWith…`, а не `Sep`/`CsvHelper`: иначе имя метода конфликтует с классом `Sep` и пространством имён `CsvHelper`.
- Столбец `Allocated` важнее `Mean`. Разница во времени на 1 млн строк — секунда; разница в аллокациях — это нагрузка на GC, которая в контейнере на 512 МБ превращается в паузы и OOM (урок 2).
- Пересчитай на весь фид: 10 млн строк — это ×10. Даже CsvHelper разберёт его примерно за 15 секунд, а загрузка в базу идёт около минуты. Поэтому выбор библиотеки для PriceImport решает удобство подключения к загрузчику, а не 0,2 секунды.
- Разница Sep и Sylvan объясняется SIMD — как именно, разберём в уроке 6.

## Грабли

> [!warning] Схема не совпала с заголовками
> **Симптом:** колонка в схеме — `Amount`, в файле — `amount` или `Amount ` (с пробелом), и ридер не находит колонку или читает не ту. **Почему плохо:** ошибка всплывает в середине импорта или, хуже, тихо даёт пустые значения. **Что делать:** `HeaderComparer = StringComparer.OrdinalIgnoreCase`, переименование `amount>Amount` и проверка заголовков **до** чтения данных (fail fast, шаг 1).

> [!warning] `GetRecords<T>` возвращает ленивую последовательность
> **Симптом:** «добавил `.ToList()`, чтобы было удобнее» — и импорт снова падает с OOM. **Почему плохо:** `.ToList()` на 10 млн строк — тот же OOM, что и `ReadAllLines`. **Что делать:** потребляй поток; если нужен батч — бери фиксированные порции (`Chunk(10_000)`).

> [!warning] Нестабильность Sylvan.Data 0.x
> **Симптом:** после обновления пакета перестал компилироваться `WithColumns` или биндер стал иначе сопоставлять колонки. **Почему плохо:** биндер и трансформации — в пакете с версией 0.x, автор вправе менять API. **Что делать:** зафиксируй версию, покрой маппинг тестами (маленький CSV → ожидаемые объекты), читай release notes при обновлении.

> [!warning] Схема строже, чем данные
> **Симптом:** `Amount:decimal` при значении `N/A` → исключение при `GetDecimal`/`GetValue` на 6-миллионной строке. **Почему плохо:** импорт падает целиком из-за одной строки. **Что делать:** для «грязных» источников читай проблемные колонки как `string?` и валидируй сам, отправляя плохие строки в карантин (шаг 3) и разбирая их в уроке 10.

> [!warning] Писатель и культура
> **Симптом:** поставщик открыл отчёт о браке в Excel и увидел всё в одной колонке или «кракозябры». **Почему плохо:** отчёт бесполезен, поставщик ничего не исправит. **Что делать:** при записи CSV для другой системы (или Excel с `ru-RU`) уточни разделитель, формат дат и десятичный разделитель. Excel с русской локалью по умолчанию ждёт `;`; для кириллицы нужен UTF-8 с BOM ⚠️.

> [!warning] После `Select` номера колонок другие
> **Симптом:** после добавления `Select` в отчёте вместо цены оказался остаток. **Почему плохо:** ошибка тихая, типы иногда совпадают. **Что делать:** не переносить ordinals с одного ридера на другой; получать их `GetOrdinal("…")` у того ридера, который читаешь, после построения цепочки.

> [!warning] `StringPool` на колонке с миллионами разных значений
> **Симптом:** память импорта растёт до сотен мегабайт, хотя чтение потоковое. **Почему плохо:** пул не вытесняет строки. Цены (`"89.90"`, `"0.35"`) короткие и попадают под лимит 32 символа, но различных значений — миллионы, и все остаются в пуле. **Что делать:** пулить только колонки с малым числом разных значений (валюта, код поставщика, статус). Числа разбирать `GetDecimal` или `TryParse` по `GetFieldSpan`, без строк.

> [!warning] `DateTime` и буква `Z`
> **Симптом:** цены «обновлены» в 00:15 вместо 23:15, а на сервере в другом часовом поясе — в 18:15. **Почему плохо:** разбор `2026-12-27T23:15:00Z` в `DateTime` по умолчанию переводит время в **местный** часовой пояс сервера, и одна и та же строка даёт разные значения на разных машинах. **Что делать:** `DateTimeOffset` в схеме, или явный формат и `DateTimeStyles.AdjustToUniversal`; в базе — `timestamptz`.

> [!warning] Побочные эффекты в `Where` считаются только после полного чтения
> **Симптом:** сразу после построения конвейера `gate.Rejected.Count == 0`, и проверка порога «проходит». **Почему плохо:** конвейер ленивый, `Accept` ещё ни разу не вызывался — решение принято по пустым данным. **Что делать:** проверять порог только после того, как потребитель дочитал ридер до конца (шаг 5).

## 💡 Архитектор-угол

- **Схема — это контракт, а контракт должен жить в репозитории.** У Shop B2B 40 поставщиков, и формат каждого — это интеграционный контракт, такой же, как OpenAPI-спецификация. Храни их как файлы (`feeds/supplier-NN.json`), версионируй, обсуждай изменения с поставщиком заранее. Тогда «поставщик 23 сменил формат даты» — это pull request, а не ночной инцидент.
- **`DbDataReader` — интеграционный разъём.** Решение «все источники приводим к `DbDataReader`» отделяет источники (CSV, Excel, API) от загрузчика. Новый тип источника — новый адаптер, а загрузчик, проверки и отчёты не меняются. Это тот же принцип, что ports & adapters, только на уровне потока данных.
- **Политика брака — бизнес-решение, а не деталь кода.** Порог 1 %, что считается браком, кто получает отчёт и когда — это надо согласовать с владельцами каталога и записать (раздел «Качество данных» в архитектуре импорта, урок 10). Код только исполняет политику.
- **Выбор библиотеки — ADR, а не вкус.** Запиши: какие варианты сравнивали, на каких данных, какие цифры получили, почему выбрали Sylvan и при каком условии пересмотрим (например, «если разбор станет больше 20 % времени импорта»). Через год новый разработчик не будет переписывать на «самую быструю библиотеку из статьи», не зная причин.
- **Зависимость от пакета 0.x — осознанный риск.** Sylvan.Data экономит много кода, но API может меняться. Компромисс: зафиксированная версия, тонкая обёртка в своём проекте (`PriceImport.Feed`), тесты на маппинг. Если пакет станет неподдерживаемым — заменить придётся только обёртку.

## Самопроверка

> [!question]- Что изменится для `SqlBulkCopy`, если CSV прочитан со схемой, а не без неё?
> Без схемы все значения — `string`, SQL Server сам конвертирует (медленнее, ошибки культуры, пустые строки вместо `NULL`). Со схемой ридер отдаёт `decimal`, `DateTime`, `DBNull` — типы совпадают с таблицей. То же верно для PostgreSQL `COPY` в уроке 8: загрузчик выбирает способ передачи колонки по `GetFieldType`.

> [!question]- Как отфильтровать строки и добавить вычисляемую колонку, не создавая объектов?
> Обёртки Sylvan.Data над ридером: `Where(...)`, `Select(...)`, `WithColumns(new CustomDataColumn<T>(...))`. Результат — снова `DbDataReader`, строки идут по одной, в памяти только текущая строка и буфер.

> [!question]- Проект на .NET Framework 4.8 должен грузить 2 GB CSV в SQL Server. Sylvan или Sep?
> Sylvan: поддерживает netstandard2.0 (Sep — только .NET 8+) и нативно отдаётся в `SqlBulkCopy`.

> [!question]- Когда CsvHelper всё ещё нормальный выбор?
> Файлы небольшие, маппинг сложный (вложенные объекты, конвертеры), производительность не узкое место, команда уже его использует. Переписывать работающий импорт на 10 000 строк ради скорости разбора нет смысла.

> [!question]- Почему в PriceImport `price` читается как `string?`, а `supplier_id` — строго как `int`?
> `price` — граничная колонка: туда попадают «особые значения» (`N/A`, `по запросу`, запятая вместо точки). Такие строки — обычная грязь, их отправляем в карантин, импорт продолжается. `supplier_id` формируется автоматически; если он сломан, сломан весь файл, и правильно остановиться, а не грузить остальное.

> [!question]- Зачем порог «больше 1 % брака — весь файл в карантин», если хорошие строки можно загрузить?
> Большой процент брака почти всегда означает сломанный формат: сдвинутые колонки, не та выгрузка, другая кодировка. Тогда «хорошие» строки, скорее всего, тоже неправильные — просто случайно прошли проверку (например, остаток попал в колонку цены и оказался положительным числом). Загрузить их — испортить каталог. Безопаснее не грузить ничего и разобраться.

> [!question]- Почему решение по порогу нельзя принимать сразу после построения конвейера?
> Конвейер ленивый: `Where` вызывает проверку только тогда, когда кто-то читает следующую строку. Пока потребитель не дочитал ридер до конца, счётчики брака неполные (сразу после построения — нулевые).

> [!question]- Почему не стоит включать `StringPool` для колонки `price`?
> Пул хранит каждую уникальную строку до конца жизни пула и ничего не вытесняет. Цены короткие, поэтому попадают под лимит длины, но различных значений миллионы — пул вырастет до сотен мегабайт. Пулить стоит колонки с малым числом значений (валюта, статус), а числа разбирать без строк.

## Задание

- [ ] **1.** Описать схему фида PriceImport (строгую и мягкую) с nullable `stock` и `title`, проверить `GetFieldType`/`IsDBNull` и добавить проверку заголовков до чтения.

> [!info] Как делать задание 1
> **Зачем.** Схема — первое место, где формат файла записан явно. Без неё все следующие шаги (проверка, загрузка) будут гадать о типах.
>
> **Как это выглядит на реальных проектах.** Контракт каждого фида лежит в репозитории рядом с кодом импорта; при старте импорт пишет в лог, с какой схемой читает файл; изменение контракта проходит ревью вместе с поставщиком.
>
> **Как делать.**
> 1. Сгенерируй тестовый фид на 100 000 строк в формате из начала урока (генератор из урока 1). Добавь строки с пустым `stock`, пустым `title`, названием в кавычках с `;` и переносом строки.
> 2. Создай `PriceFeed.cs` из шага 1: две схемы, опции, `EnsureHeaders`.
> 3. Прочитай файл со схемой `Strict`, выведи `GetColumnSchema()` и проверь: `price` — `Decimal`, `IsDBNull(stock)` — `true` на пустых значениях.
> 4. Переименуй в файле заголовок `price` → `prise` и убедись, что импорт падает в первую секунду с понятным сообщением.
> 5. Запиши выводы в `lab/05-sylvan-schema.md`.
>
> **Шаблон** `lab/05-sylvan-schema.md`:
>
> ```markdown
> # Урок 5 — схема фида
> ## Контракт
> | Колонка в файле | Имя в коде | Тип | Пусто допустимо | Зона (доверенная/граничная) |
> |---|---|---|---|---|
> | price | PriceRaw | string? | да | граничная |
> ## Проверки
> - Пустой stock → IsDBNull = …
> - Неверный заголовок → ошибка через … мс, текст: …
> ```
>
> **Готово, когда:** обе схемы читают тестовый фид; `GetFieldType` и `IsDBNull` дают ожидаемые значения; файл с неверным заголовком отклоняется до чтения данных.
>
> **Время:** ~1 ч.

- [ ] **2.** Построить цепочку `Where → Select → WithColumns → CsvDataWriter` с `PriceRowGate`, записать «очищенный» файл и отчёт о браке, применить порог 1 %.

> [!info] Как делать задание 2
> **Зачем.** Это и есть рабочая середина PriceImport: проверить, отсеять, посчитать, отдать дальше — без накопления строк в памяти.
>
> **Как это выглядит на реальных проектах.** Поставщик утром получает файл «что не принято и почему», а в мониторинге импорта есть метрика «доля брака по поставщику». Резкий рост этой метрики — первый сигнал, что у поставщика что-то сломалось.
>
> **Как делать.**
> 1. Испорть в тестовом фиде около 0,1 % строк: `N/A` в цене, `12,50` с запятой, неизвестная валюта `XXX`, отрицательный остаток.
> 2. Реализуй `PriceRowGate` (шаг 3) и конвейер (шаг 4). Курсы валют — словарь из трёх значений (`EUR`, `USD`, `CHF`).
> 3. Запиши `clean` через `CsvDataWriter`, затем отчёт о браке через `AsDataReader` (шаг 5).
> 4. Проверь: число строк в чистом файле + число брака = числу записей в фиде.
> 5. Испорть 5 % строк и убедись, что срабатывает порог 1 %.
> 6. Запусти с `dotnet-counters monitor` и запиши пиковый working set — он не должен зависеть от размера файла.
>
> **Частичный пример** проверки:
>
> ```csharp
> var cleanRows = File.ReadLines("out/prices-clean.csv").Count() - 1;   // без заголовка; только для теста!
> Debug.Assert(cleanRows + gate.Rejected.Count == gate.Records);
> ```
>
> **Готово, когда:** чистый файл и отчёт о браке созданы; суммы сходятся; при 5 % брака импорт останавливается с понятным сообщением; память стабильна при 100 тыс. и 1 млн строк.
>
> **Время:** ~1,5–2 ч.

- [ ] **3.** BenchmarkDotNet: Sylvan vs CsvHelper vs Sep на 1 млн строк — сумма `price`. Записать результаты в заметку.

> [!info] Как делать задание 3
> **Зачем.** Чтобы выбор библиотеки опирался на твои данные и твою машину, а не на чужие статьи.
>
> **Как это выглядит на реальных проектах.** Бенчмарк живёт в отдельном проекте (`*.Benchmarks`) рядом с кодом и перезапускается при обновлении библиотек или .NET. Результаты прикладывают к ADR.
>
> **Как делать.**
> 1. Создай `PriceImport.Benchmarks`, добавь пакеты BenchmarkDotNet, Sylvan.Data.Csv, CsvHelper, Sep.
> 2. Возьми первый миллион строк фида без брака (`data/prices-1m.csv`).
> 3. Скопируй `CsvLibBench` из шага 8, запусти в Release: `dotnet run -c Release`.
> 4. Пересчитай результаты на полный фид (×10) и сравни со временем загрузки в базу из урока 1.
> 5. Запиши результат в `lab/05-csv-benchmark.md`.
>
> **Шаблон** `lab/05-csv-benchmark.md`:
>
> ```markdown
> # Урок 5 — бенчмарк CSV-библиотек
> Машина: … (CPU, ОЗУ, ОС), .NET …, версии пакетов: …
> | Библиотека | Mean (1 млн) | Allocated | Оценка на 10 млн |
> |---|---|---|---|
> | Sylvan | | | |
> | CsvHelper | | | |
> | Sep | | | |
> Доля разбора во времени всего импорта: …
> Вывод: …
> ```
>
> **Готово, когда:** таблица заполнена своими цифрами; есть вывод, какая доля общего времени импорта приходится на разбор.
>
> **Время:** ~1 ч.

- [ ] **4.** Записать ADR «Библиотека разбора CSV для PriceImport» по результатам заданий 2–3.

> [!info] Как делать задание 4
> **Зачем.** Через год кто-то предложит «переписать на самую быструю библиотеку». ADR отвечает, почему выбрали эту и при каком условии решение стоит пересмотреть.
>
> **Как это выглядит на реальных проектах.** ADR лежат в `docs/adr/` с номерами; в описании pull request, который меняет библиотеку, ссылаются на новый ADR, заменяющий старый.
>
> **Как делать.**
> 1. Создай `docs/adr/0002-csv-parser.md` (номер — следующий свободный в твоём репозитории).
> 2. Контекст: размер фида, лимит памяти 512 МБ, загрузка в PostgreSQL, Excel-поставщики, доля разбора во времени импорта.
> 3. Варианты: Sylvan, CsvHelper, Sep — с цифрами из задания 3.
> 4. Решение и последствия: что получаем, чем платим (Sylvan.Data 0.x, нет параллельного разбора).
> 5. Условие пересмотра.
>
> **Шаблон:**
>
> ```markdown
> # ADR-0002: Sylvan.Data.Csv для разбора фидов поставщиков
> Статус: принято · Дата: …
> ## Контекст
> ## Рассмотренные варианты
> ## Решение
> ## Последствия
> ## Когда пересмотреть
> ```
>
> **Готово, когда:** ADR ссылается на твои замеры, перечисляет риски и содержит измеримое условие пересмотра.
>
> **Время:** ~40 мин.
