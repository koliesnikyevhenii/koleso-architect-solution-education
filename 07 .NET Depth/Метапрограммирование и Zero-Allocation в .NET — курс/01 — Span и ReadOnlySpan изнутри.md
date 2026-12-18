[[00 — Оглавление|Оглавление]] · Следующий: [[02 — Memory, владение буферами и ReadOnlySequence]]

# Урок 1 — Span и ReadOnlySpan изнутри

> [!summary] Коротко
> `Span<T>` — это `ref struct` из двух полей: **`ref T` на первый элемент** и **длина**. Он одинаково указывает на массив, строку, `stackalloc` или native-память, а JIT для него убирает проверки границ и инлайнит доступ. Цена этой скорости — правила компилятора: span нельзя положить в кучу, захватить в лямбду, пронести через `await` или вернуть ссылку на стековую память. Понимание этих правил (`ref struct`, `ref` fields, `scoped`, escape analysis) — ключ к API вроде `Utf8JsonReader` и `SequenceReader<T>`.

## Цель

Понимать устройство `Span<T>`, правила безопасности времени жизни, уметь писать собственные `ref struct`-типы и API, принимающие span, и знать «острые» инструменты (`MemoryMarshal`, `CollectionsMarshal`, `Unsafe`).

## Термины

- **`ref struct`** — значимый тип, который никогда не попадает в managed heap ([[ref-struct]]).
- **`ref` field** (C# 11) — поле-ссылка в `ref struct`. В .NET 7+ `Span<T>` объявлен как `ref T _reference; int _length;`.
- **Safe-to-escape / ref-safe-to-escape** — правила компилятора: куда может «утечь» значение/ссылка.
- **`scoped`** (C# 11) — параметр/локаль не может покинуть метод ([[ref-in-out-scoped]]).
- **`allows ref struct`** (C# 13, .NET 9) — anti-constraint: generic-параметр может быть `ref struct`.
- **`params ReadOnlySpan<T>`** (C# 13) — `params` без аллокации массива.
- **Bounds-check elimination** — JIT убирает проверку индекса, если доказал, что он в пределах ([[bounds-check-elimination]]).
- **`MemoryMarshal`** — низкоуровневые операции над span: `Cast`, `AsBytes`, `GetReference`, `CreateSpan`.
- **`CollectionsMarshal`** — доступ к внутренностям коллекций: `AsSpan(List<T>)`, `GetValueRefOrAddDefault`.

## Теория

### Что внутри

```mermaid
flowchart LR
    subgraph SpanVal["Span&lt;int&gt; (16 байт на x64, на стеке)"]
        REF["ref int _reference"]
        LEN["int _length = 3"]
    end
    REF --> ARR["int[] в куче: [ 10 | 20 | 30 | 40 | 50 ]<br/>(указывает на элемент [1])"]
    REF -.или.-> STK["stackalloc int[3] — стек"]
    REF -.или.-> NAT["NativeMemory.Alloc — native"]
```

- `ref T` — это **interior pointer**, который GC умеет отслеживать (managed pointer). Поэтому span на середину массива не мешает GC перемещать массив.
- Именно поэтому span не может жить в куче: GC не поддерживает interior pointers в полях объектов кучи.

### Правила, которые защищает компилятор

| Нельзя | Почему | Что вместо |
|---|---|---|
| Поле `Span<T>` в `class` или обычной `struct` | Попадёт в кучу | `Memory<T>` или поле в `ref struct` |
| Боксинг, `object o = span` | Куча | — |
| Захват в лямбду/локальную функцию-замыкание | Замыкание — объект в куче | Передать параметром |
| `Span<T>` через `await` / в итераторе `yield` | Состояние метода в куче | `Memory<T>`; в C# 13 можно в async-методе, если span не пересекает `await` |
| Вернуть span на `stackalloc` | Память стека умрёт | `scoped`, вернуть данные, а не ссылку |
| Generic-аргумент (до C# 13) | `T` мог быть упакован | `allows ref struct` в C# 13 |

### Почему span быстрый

1. **Нет аллокаций** при срезе: `span[2..5]` — новая структура из 2 полей.
2. **Bounds-check elimination**: в `for (int i = 0; i < span.Length; i++) span[i]` JIT доказывает границы и убирает проверку.
3. **Векторизованные расширения** `MemoryExtensions` (`IndexOf`, `SequenceEqual`, `Count`…).
4. **Один код для всех источников** — массив, строка, стек, native.

## Практика (C#)

Один API — любые источники:

```csharp
static int SumDigits(ReadOnlySpan<char> text)
{
    int sum = 0;
    foreach (char c in text)
        if (char.IsAsciiDigit(c)) sum += c - '0';
    return sum;
}

SumDigits("a1b2c3");                          // string → ReadOnlySpan<char> неявно
SumDigits(new[] { '9', 'x' });                // массив
Span<char> buf = stackalloc char[3] { '1', '2', '3' };
SumDigits(buf);                               // стек
```

Свой `ref struct`-токенайзер (так устроены `Utf8JsonReader` и `SequenceReader<T>`):

```csharp
public ref struct CsvLineTokenizer
{
    private ReadOnlySpan<char> _remaining;
    private readonly char _separator;
    private bool _done;

    public CsvLineTokenizer(ReadOnlySpan<char> line, char separator = ',')
    {
        _remaining = line;
        _separator = separator;
        _done = false;
        Current = default;
    }

    public ReadOnlySpan<char> Current { get; private set; }

    public bool MoveNext()
    {
        if (_done) return false;
        int idx = _remaining.IndexOf(_separator);   // векторизованный поиск
        if (idx < 0)
        {
            Current = _remaining;                    // последнее поле (может быть пустым)
            _done = true;
            return true;
        }
        Current = _remaining[..idx];
        _remaining = _remaining[(idx + 1)..];
        return true;
    }

    public CsvLineTokenizer GetEnumerator() => this;   // позволяет foreach
}

foreach (ReadOnlySpan<char> field in new CsvLineTokenizer("1,USD,99.50"))
    Console.WriteLine(field.ToString());
```

> [!note] Упрощение
> Токенайзер выше учебный: не поддерживает кавычки и экранирование. Полноценный разбор — урок 3.

`scoped` — гарантия вызывающему, что ссылка не сохранится:

```csharp
static int Parse(scoped ReadOnlySpan<char> s) => int.Parse(s);

Span<char> tmp = stackalloc char[16];
// компилятор разрешает передать stackalloc-span, потому что параметр scoped
```

`params ReadOnlySpan<T>` (C# 13) — без аллокации массива:

```csharp
static int Max(params ReadOnlySpan<int> values) { int m = int.MinValue; foreach (var v in values) m = Math.Max(m, v); return m; }
Max(1, 5, 3);   // аргументы на стеке, без new int[]
```

«Острые» инструменты — только в hot path и после бенчмарка:

```csharp
// Работать с List<T> как со span без копирования (нельзя менять размер списка во время работы!)
Span<Order> orders = CollectionsMarshal.AsSpan(list);

// Добавить/обновить значение в словаре одним поиском
ref int counter = ref CollectionsMarshal.GetValueRefOrAddDefault(counts, key, out bool existed);
counter++;

// Переинтерпретировать байты как структуры (без копирования)
ReadOnlySpan<byte> bytes = File.ReadAllBytes("points.bin");
ReadOnlySpan<Point3> points = MemoryMarshal.Cast<byte, Point3>(bytes);
```

## Грабли

> [!warning] `CollectionsMarshal.AsSpan` и изменение списка
> После `Add`, который вызвал рост внутреннего массива, span указывает на **старый** массив. Изменения теряются, ошибки нет.

> [!warning] `MemoryMarshal.Cast` и endianness/выравнивание
> Переинтерпретация байт зависит от порядка байт платформы и раскладки структуры (`[StructLayout]`). Для файловых форматов используй `BinaryPrimitives.ReadInt32LittleEndian`.

> [!warning] Span на строку — read-only
> `string` неизменяема. Запись через `MemoryMarshal.AsMemory`/`Unsafe` в строку ломает интернированные литералы во всём процессе.

> [!warning] Копирование `ref struct` с состоянием
> `var copy = tokenizer;` — две независимые копии позиции. Передавай по `ref`, если метод должен продвигать позицию (так делают с `Utf8JsonReader`).

## Самопроверка

> [!question]- Почему `Span<T>` нельзя сделать полем класса, а `Memory<T>` — можно?
> `Span<T>` содержит managed interior pointer (`ref T`), которые GC поддерживает только на стеке/в регистрах. `Memory<T>` хранит ссылку на объект (массив/`MemoryManager`) + индекс + длину — обычные поля.

> [!question]- Что даёт C# 13 `allows ref struct`?
> Позволяет generic-методам и типам принимать `ref struct` (например, `Span<T>`) как аргумент типа — так BCL сделал `IEnumerable`-подобные API и `Func<>`-совместимые делегаты для span.

> [!question]- Когда JIT не уберёт bounds check в цикле по span?
> Если индекс вычисляется сложно (`span[i * 2 + 1]`), если цикл идёт до внешней переменной, а не `span.Length`, или если span меняется внутри цикла.

> [!question]- Чем `ReadOnlySpan<char>` из `string` отличается от `string.Substring`?
> Срез не создаёт объект и не копирует символы; `Substring` аллоцирует новую строку.

## Задание

- [ ] Написать `ref struct`-токенайзер для строки `key=value;key=value` и пройтись по нему `foreach`.
- [ ] Через [[disassembly-diagnoser]] сравнить ассемблер цикла `for (i < span.Length)` и `for (i < n)` — найти проверку границ.
- [ ] Найти в своём коде 3 места с `Substring`/`Split`, которые можно заменить срезами.
