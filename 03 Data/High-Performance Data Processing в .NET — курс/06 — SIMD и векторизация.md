[[05 — Sylvan — схема, биндинг, запись и сравнение|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Конвейеры, параллелизм и backpressure]]

# Урок 6 — SIMD и векторизация

> [!summary] Коротко
> **SIMD** (Single Instruction, Multiple Data) — одна инструкция процессора обрабатывает сразу 16/32/64 байта. Именно так быстрые парсеры ищут разделители и кавычки. В .NET есть три уровня: **готовые векторизованные API** (`IndexOfAny`, `SearchValues<T>`, `TensorPrimitives`) — использовать всегда; **кросс-платформенные векторы** (`Vector128/256/512<T>`, `Vector<T>`) — писать свои ядра; **intrinsics** (`Avx2`, `AdvSimd`) — только когда очень надо. 95 % пользы даёт первый уровень.

## Цель

Понимать, как SIMD ускоряет обработку данных, уметь пользоваться векторизованными API BCL и написать простое векторное ядро с fallback.

## Термины

- **SIMD lane** — один элемент внутри вектора (в `Vector256<byte>` — 32 lanes).
- **SSE2 / AVX2 / AVX-512** (x64), **AdvSimd / NEON** (ARM64) — наборы SIMD-инструкций.
- **`Vector128<T>` / `Vector256<T>` / `Vector512<T>`** — кросс-платформенные векторы фиксированной ширины (.NET 7/8).
- **`Vector<T>`** — вектор «оптимальной ширины для этой машины».
- **`IsHardwareAccelerated`** — проверка, что ширина поддерживается железом.
- **Mask / movemask** — битовая маска «в каких lanes условие истинно» (`ExtractMostSignificantBits`).
- **`SearchValues<T>`** (.NET 8) — предвычисленный набор символов/байт (.NET 9 — и строк) для векторного поиска.
- **`TensorPrimitives`** (пакет System.Numerics.Tensors) — векторизованные `Sum`, `Max`, `Dot`, `CosineSimilarity` и др. над span.
- **Auto-vectorization** — JIT .NET почти **не** векторизует циклы сам; векторизация — явная или через BCL.

## Теория

### Идея на примере поиска разделителя

```mermaid
flowchart LR
    subgraph Scalar["Скалярно: 32 сравнения"]
        S1["1"] --> S2[","] --> S3["4"] --> S4["..."]
    end
    subgraph Simd["SIMD: 1 сравнение на 32 байта"]
        V["Vector256: '1,42,2026-12-01,99.50,USD,ok\n...'"]
        V --> EQ["Equals(v, ',') → маска"]
        EQ --> M["0b0000100000100000...<br/>TrailingZeroCount → позиция"]
    end
```

Быстрые CSV-парсеры загружают 32/64 байта, одной инструкцией сравнивают их с `,` `"` `\r` `\n`, получают битовую маску позиций и обрабатывают только найденные места.

### Уровни использования

| Уровень | Что | Когда |
|---|---|---|
| 1. BCL | `span.IndexOf`, `IndexOfAny`, `IndexOfAnyExcept`, `SequenceEqual`, `Count`, `Contains`, `Split`, `Base64`, `Utf8`, `Ascii` | **Всегда** — уже векторизовано |
| 1. BCL | `SearchValues.Create(",\"\r\n")` + `IndexOfAny(searchValues)` | Поиск по набору символов в hot path |
| 1. BCL | `TensorPrimitives.Sum/Max/Min/Dot` | Агрегации над массивами чисел, эмбеддинги |
| 2. Векторы | `Vector128/256/512<T>`, `Vector<T>` | Своё ядро: подсчёт, фильтр, валидация байт |
| 3. Intrinsics | `Avx2.Shuffle`, `Sse42`, `AdvSimd.Arm64` | Специфичные трюки (shuffle, prefix-sum) — редко |

### Где SIMD реально помогает в данных

- Поиск разделителей и переводов строк (парсеры CSV/JSON — уже сделано за тебя в Sylvan/Sep/STJ).
- Проверка «всё ASCII?» (`Ascii.IsValid`), транскодинг UTF-8 ↔ UTF-16 (`Encoding.UTF8` векторизован).
- Подсчёт символов/строк (`span.Count((byte)'\n')`).
- Агрегации по колонкам чисел (колоночный формат + `TensorPrimitives.Sum` — урок 9).
- Сравнение/хеширование ключей.

> [!tip] Почему колоночные форматы дружат с SIMD
> В Parquet/Arrow колонка `Amount` — это сплошной массив `double`. Его можно суммировать векторами. В CSV значения перемешаны с текстом и разделителями — сначала нужен разбор.

## Практика (C#)

Уровень 1 — `SearchValues` для поиска служебных символов:

```csharp
using System.Buffers;

static class CsvChars
{
    public static readonly SearchValues<char> Special = SearchValues.Create(",\"\r\n");
}

static int CountSpecial(ReadOnlySpan<char> text)
{
    int count = 0, i;
    while ((i = text.IndexOfAny(CsvChars.Special)) >= 0)  // векторизованный поиск
    {
        count++;
        text = text[(i + 1)..];
    }
    return count;
}
```

Подсчёт строк в UTF-8 буфере — одна строка кода, векторизованно:

```csharp
int lines = utf8Buffer.Count((byte)'\n');   // MemoryExtensions.Count, .NET 8
```

Уровень 2 — своё векторное ядро с fallback: сколько байт равны `target`:

```csharp
using System.Numerics;
using System.Runtime.Intrinsics;

static int CountByte(ReadOnlySpan<byte> data, byte target)
{
    int count = 0, i = 0;

    if (Vector256.IsHardwareAccelerated && data.Length >= Vector256<byte>.Count)
    {
        var t = Vector256.Create(target);
        int last = data.Length - Vector256<byte>.Count;
        for (; i <= last; i += Vector256<byte>.Count)
        {
            var v = Vector256.Create(data.Slice(i, Vector256<byte>.Count));    // .NET 8
            uint mask = Vector256.Equals(v, t).ExtractMostSignificantBits();
            count += BitOperations.PopCount(mask);
        }
    }
    else if (Vector128.IsHardwareAccelerated && data.Length >= Vector128<byte>.Count)
    {
        var t = Vector128.Create(target);
        int last = data.Length - Vector128<byte>.Count;
        for (; i <= last; i += Vector128<byte>.Count)
        {
            var v = Vector128.Create(data.Slice(i, Vector128<byte>.Count));
            count += BitOperations.PopCount(Vector128.Equals(v, t).ExtractMostSignificantBits());
        }
    }

    for (; i < data.Length; i++)          // хвост — скалярно
        if (data[i] == target) count++;

    return count;
}
```

Агрегация колонки чисел:

```csharp
using System.Numerics.Tensors;

double[] amounts = LoadAmountColumn();   // например, из Parquet/Arrow
double total = TensorPrimitives.Sum(amounts);
double max = TensorPrimitives.Max(amounts);
```

Бенчмарк: скалярный цикл vs `CountByte` vs `span.Count` на 100 MB — проверь, что BCL не хуже своего кода.

```csharp
[MemoryDiagnoser, DisassemblyDiagnoser]
public class CountBench
{
    private byte[] _data = null!;
    [GlobalSetup] public void Setup() => _data = File.ReadAllBytes("orders-100mb.csv");

    [Benchmark(Baseline = true)] public int Scalar() { int c = 0; foreach (var b in _data) if (b == (byte)'\n') c++; return c; }
    [Benchmark] public int Vector() => CountByte(_data, (byte)'\n');
    [Benchmark] public int Bcl() => _data.AsSpan().Count((byte)'\n');
}
```

## Грабли

> [!warning] Писать SIMD вместо того, чтобы вызвать BCL
> `IndexOfAny`, `Count`, `SequenceEqual`, UTF-8 транскодинг уже используют AVX2/AVX-512/NEON и проверены на всех платформах. Своё ядро — только для операции, которой в BCL нет.

> [!warning] Нет fallback
> Код только на `Avx2` упадёт с `PlatformNotSupportedException` на ARM64 (Graviton, Apple Silicon, Azure Cobalt). Всегда проверяй `IsHardwareAccelerated`/`IsSupported` и оставляй скалярную ветку.

> [!warning] AVX-512 не всегда быстрее
> На части процессоров широкие инструкции снижают частоту ядра. `Vector512` выгоден на больших объёмах; мерь на целевом железе (тип VM в облаке!).

> [!warning] Забытый хвост
> Длина данных не кратна ширине вектора → последние байты не обработаны. Хвост — скалярно или через перекрывающийся последний вектор.

> [!warning] SIMD не лечит I/O и БД
> Если узкое место — `SqlBulkCopy` или сеть (урок 1), ускорение парсинга в 3 раза даст 0 % общего выигрыша.

## Самопроверка

> [!question]- Что делает `ExtractMostSignificantBits` в поиске разделителей?
> Превращает вектор результатов сравнения (каждый lane — 0x00 или 0xFF) в битовую маску `uint`, где бит i = 1, если в позиции i найден символ. Дальше `TrailingZeroCount`/`PopCount` дают позицию или количество.

> [!question]- Почему JIT не векторизует обычный `foreach` сам?
> Автовекторизация в RyuJIT практически отсутствует (в отличие от C++ компиляторов). Поэтому команда .NET векторизует BCL вручную, а для своего кода нужны `Vector128/256/512`.

> [!question]- Сервис переезжает с x64 на ARM64 (Graviton). Что проверить в коде с SIMD?
> Наличие ветки для `AdvSimd`/кросс-платформенных `Vector128` и скалярного fallback; отсутствие прямых вызовов `Avx2`/`Sse` без проверки `IsSupported`; перемерить бенчмарки.

> [!question]- Зачем `SearchValues<char>` создавать один раз в статическом поле?
> Создание анализирует набор символов и выбирает оптимальную векторную стратегию — это дорого. Использование потом дешёвое.

## Задание

- [ ] Запустить `CountBench` с `DisassemblyDiagnoser`, найти в ассемблере `vpcmpeqb` (AVX2) или `cmeq` (ARM).
- [ ] Переписать любой «ручной» цикл поиска символа в своём коде на `IndexOfAny(SearchValues)`.
- [ ] Посчитать сумму колонки `Amount` через `TensorPrimitives.Sum` после загрузки в `double[]` и сравнить с LINQ `Sum()`.
