[[02 — Memory, владение буферами и ReadOnlySequence|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — BenchmarkDotNet как инженерный инструмент]]

# Урок 3 — Zero-allocation parsing

> [!summary] Коротко
> Zero-allocation парсер **не создаёт объектов на входные данные**: читает байты из переиспользуемого буфера, находит границы токенов векторизованным поиском, превращает токены в значения через `TryParse(ReadOnlySpan<…>)`, сравнивает с известными словами через `"USD"u8`, а строки создаёт только когда без них нельзя (и то через пул). Так устроены `Utf8JsonReader`, Sylvan, Sep, Kestrel. Паттерн: **`ref struct` reader + `TryXxx` без исключений + состояние, которое продолжается со следующим буфером**.

## Цель

Написать собственный корректный парсер (CSV-строка с кавычками по RFC 4180 на UTF-8 байтах) без аллокаций в hot path, сделать свой тип `IUtf8SpanParsable<T>` и разобрать, как устроен `Utf8JsonReader`.

## Термины

- **Tokenizer / lexer** — разбивает вход на токены (поля, разделители, кавычки).
- **UTF-8 literal** `"USD"u8` (C# 11) — `ReadOnlySpan<byte>` из данных сборки, без аллокации.
- **`IUtf8SpanParsable<TSelf>`** (.NET 8) — статический абстрактный интерфейс: `TryParse(ReadOnlySpan<byte>, IFormatProvider?, out TSelf)`.
- **`Utf8Parser` / `Utf8Formatter`** (System.Buffers.Text) — быстрый парсинг/форматирование примитивов из/в UTF-8 (стандартные форматы).
- **Try-pattern** — `bool TryParse(…, out T)` вместо исключений ([[Стоимость исключений в коде]]).
- **Resumable parser** — парсер, который может остановиться на неполных данных и продолжить с новым буфером (`Utf8JsonReader` + `JsonReaderState`).
- **Unescape** — обработка `""` внутри кавычек; единственное место, где иногда нужна копия.

## Теория

### Где обычно аллоцируют парсеры и как этого избежать

| Шаг | Типичная аллокация | Zero-alloc замена |
|---|---|---|
| Декодирование UTF-8 → `string` | Строка на строку файла | Парсить прямо байты (`ReadOnlySpan<byte>`) |
| Разбиение на поля | `string[]` + строки | Позиции/срезы, `ref struct`-токенайзер |
| Числа и даты | — (если есть строка) | `int.TryParse(ReadOnlySpan<byte>, …)`, `Utf8Parser` |
| Справочные значения (`USD`, `Active`) | Строка | Сравнение с `"USD"u8`, `switch` по span, enum |
| Поле в кавычках с `""` | Новая строка | Unescape в арендованный буфер; копия только при наличии `""` |
| Ошибки | `throw new FormatException` | `TryXxx` + код ошибки/позиция |

### Конечный автомат CSV-поля (RFC 4180)

```mermaid
stateDiagram-v2
    [*] --> FieldStart
    FieldStart --> Unquoted: любой символ
    FieldStart --> Quoted: "
    Unquoted --> FieldStart: , (конец поля)
    Unquoted --> [*]: конец строки
    Quoted --> QuoteInQuoted: "
    QuoteInQuoted --> Quoted: " (это экранированная кавычка)
    QuoteInQuoted --> FieldStart: ,
    QuoteInQuoted --> [*]: конец строки
```

### Как устроен `Utf8JsonReader`

- `ref struct` над `ReadOnlySpan<byte>` или `ReadOnlySequence<byte>`.
- `Read()` двигается к следующему токену, `TokenType`/`ValueSpan` дают тип и сырые байты без копии.
- `GetInt32()`, `TryGetDecimal()`, `ValueTextEquals("name"u8)` — без строк.
- `isFinalBlock: false` + `CurrentState` → продолжить разбор со следующим буфером.

## Практика (C#)

Парсер CSV-строки на UTF-8 с кавычками, без аллокаций:

```csharp
public ref struct Utf8CsvLineReader
{
    private readonly ReadOnlySpan<byte> _line;
    private int _pos;
    private bool _done;

    public Utf8CsvLineReader(ReadOnlySpan<byte> line) { _line = line; _pos = 0; _done = false; }

    /// <summary>Возвращает следующее поле. needsUnescape = поле содержит "" внутри кавычек.</summary>
    public bool TryReadField(out ReadOnlySpan<byte> field, out bool needsUnescape)
    {
        needsUnescape = false;
        if (_done) { field = default; return false; }

        ReadOnlySpan<byte> rest = _line[_pos..];
        if (!rest.IsEmpty && rest[0] == (byte)'"')
        {
            int i = 1;
            while (true)
            {
                int q = rest[i..].IndexOf((byte)'"');
                if (q < 0) { field = default; _done = true; return false; }     // незакрытая кавычка
                i += q;
                if (i + 1 < rest.Length && rest[i + 1] == (byte)'"') { needsUnescape = true; i += 2; continue; }
                break;
            }
            field = rest[1..i];                                    // без внешних кавычек
            int after = i + 1;
            if (after >= rest.Length) _done = true;
            else _pos += after + 1;                                // пропускаем запятую
            return true;
        }

        int comma = rest.IndexOf((byte)',');
        if (comma < 0) { field = rest; _done = true; return true; }
        field = rest[..comma];
        _pos += comma + 1;
        return true;
    }

    /// <summary>"" → " в переданный буфер (вызывать только если needsUnescape).</summary>
    public static int Unescape(ReadOnlySpan<byte> src, Span<byte> dst)
    {
        int w = 0;
        for (int i = 0; i < src.Length; i++)
        {
            dst[w++] = src[i];
            if (src[i] == (byte)'"') i++;                          // пропустить вторую кавычку
        }
        return w;
    }
}
```

Использование — разбор записи без строк:

```csharp
static bool TryParseOrder(ReadOnlySpan<byte> line, out long id, out decimal amount, out Currency currency)
{
    var r = new Utf8CsvLineReader(line);
    id = 0; amount = 0; currency = default;

    return r.TryReadField(out var f0, out _) && long.TryParse(f0, CultureInfo.InvariantCulture, out id)
        && r.TryReadField(out var f1, out _) && decimal.TryParse(f1, NumberStyles.Number, CultureInfo.InvariantCulture, out amount)
        && r.TryReadField(out var f2, out _) && CurrencyParser.TryParse(f2, out currency);
}

public enum Currency : byte { Unknown, USD, EUR, ILS, UAH }

public static class CurrencyParser
{
    public static bool TryParse(ReadOnlySpan<byte> s, out Currency c)
    {
        c = s switch   // сравнение со статическими данными сборки, 0 аллокаций
        {
            _ when s.SequenceEqual("USD"u8) => Currency.USD,
            _ when s.SequenceEqual("EUR"u8) => Currency.EUR,
            _ when s.SequenceEqual("ILS"u8) => Currency.ILS,
            _ when s.SequenceEqual("UAH"u8) => Currency.UAH,
            _ => Currency.Unknown
        };
        return c != Currency.Unknown;
    }
}
```

Свой тип, который BCL-подобно парсится из UTF-8 и `char` (.NET 8):

```csharp
public readonly record struct Money(decimal Amount, Currency Currency)
    : IUtf8SpanParsable<Money>, ISpanParsable<Money>
{
    // Формат: "99.50 USD"
    public static bool TryParse(ReadOnlySpan<byte> utf8, IFormatProvider? provider, out Money result)
    {
        result = default;
        int space = utf8.IndexOf((byte)' ');
        if (space <= 0) return false;
        if (!decimal.TryParse(utf8[..space], NumberStyles.Number, provider ?? CultureInfo.InvariantCulture, out var amount)) return false;
        if (!CurrencyParser.TryParse(utf8[(space + 1)..], out var cur)) return false;
        result = new Money(amount, cur);
        return true;
    }

    public static Money Parse(ReadOnlySpan<byte> utf8, IFormatProvider? provider)
        => TryParse(utf8, provider, out var m) ? m : throw new FormatException("Invalid money");

    public static bool TryParse(ReadOnlySpan<char> s, IFormatProvider? provider, out Money result)
    {
        Span<byte> tmp = stackalloc byte[64];
        if (System.Text.Unicode.Utf8.FromUtf16(s, tmp, out _, out int written) != OperationStatus.Done)
        { result = default; return false; }   // в т.ч. DestinationTooSmall для слишком длинного ввода
        return TryParse(tmp[..written], provider, out result);
    }

    public static Money Parse(ReadOnlySpan<char> s, IFormatProvider? provider)
        => TryParse(s, provider, out var m) ? m : throw new FormatException("Invalid money");

    public static Money Parse(string s, IFormatProvider? provider) => Parse(s.AsSpan(), provider);
    public static bool TryParse(string? s, IFormatProvider? provider, out Money result)
    { result = default; return s is not null && TryParse(s.AsSpan(), provider, out result); }
}

// Обобщённый код теперь работает с любым IUtf8SpanParsable<T>:
static T ParseField<T>(ReadOnlySpan<byte> f) where T : IUtf8SpanParsable<T> => T.Parse(f, CultureInfo.InvariantCulture);
```

`Utf8JsonReader` — суммирование поля без десериализации в объекты:

```csharp
static decimal SumAmounts(ReadOnlySpan<byte> json)
{
    var reader = new Utf8JsonReader(json);
    decimal sum = 0;
    while (reader.Read())
    {
        if (reader.TokenType == JsonTokenType.PropertyName && reader.ValueTextEquals("amount"u8))
        {
            reader.Read();
            sum += reader.GetDecimal();
        }
    }
    return sum;
}
```

## Грабли

> [!warning] Возврат `ReadOnlySpan<byte>` из парсера наружу
> Поле указывает в буфер, который будет перезаписан следующим чтением. Если значение нужно сохранить — копия (`ToArray`, строка из пула) **в момент** чтения.

> [!warning] Unescape «на месте» в чужом буфере
> Изменять входной буфер (переписывать `""` → `"`) можно только если ты им владеешь и больше никто его не читает. Иначе — в арендованный буфер.

> [!warning] Незакрытые кавычки и многострочные поля
> Поле в кавычках может содержать `\n` — значит, «строка файла» ≠ «запись». Парсер записей должен работать поверх потока, а не поверх `ReadLine`. Это одна из причин брать готовый парсер (Sylvan, Sep).

> [!warning] Культура и формат чисел в UTF-8 парсинге
> `Utf8Parser` поддерживает только стандартные инвариантные форматы. Для локальных форматов (`1 234,56`) — `decimal.TryParse(ReadOnlySpan<byte>, NumberStyles, CultureInfo, …)` (.NET 8).

> [!warning] Unicode в `stackalloc` при транскодинге
> Один `char` может занять до 3 байт UTF-8. Буфер для `Utf8.FromUtf16` — `s.Length * 3` (с ограничением сверху и fallback на пул).

## Самопроверка

> [!question]- Почему `s.SequenceEqual("USD"u8)` не аллоцирует?
> UTF-8 литерал компилируется в данные сборки, `"USD"u8` — это `ReadOnlySpan<byte>` на эти данные. Сравнение векторизовано и не создаёт объектов.

> [!question]- Зачем `IUtf8SpanParsable<T>` в собственном типе?
> Обобщённые компоненты (сериализаторы, биндеры, ваш `ParseField<T>`) могут парсить тип прямо из UTF-8 через статический абстрактный метод — без строк и без reflection.

> [!question]- Как `Utf8JsonReader` справляется с JSON, который пришёл в двух сетевых пакетах?
> Читает первый с `isFinalBlock: false`; на неполном токене `Read()` возвращает `false`; сохраняем `CurrentState` и непрочитанный хвост, создаём новый reader над (хвост + новые данные) с этим состоянием.

> [!question]- Почему парсер возвращает `bool`, а не бросает исключение?
> На больших объёмах плохие данные — норма, а не исключение. `throw` стоит микросекунды и создаёт объекты; `TryXxx` — наносекунды.

## Задание

- [ ] Покрыть `Utf8CsvLineReader` тестами: пустые поля, `""` внутри кавычек, поле `""`, запятая в кавычках, незакрытая кавычка.
- [ ] Реализовать `IUtf8SpanParsable<IsoDate>` для формата `yyyyMMdd`.
- [ ] Бенчмарк: `Encoding.UTF8.GetString` + `Split` + `decimal.Parse` vs `Utf8CsvLineReader` + `decimal.TryParse(ReadOnlySpan<byte>)`.
