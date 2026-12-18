---
title: "04 — Array Span ArrayPool"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 4
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 04: Array Span ArrayPool

> [!summary] Цель
> Сравнить четыре способа получить временный буфер — `new byte[]`, `stackalloc`, `ArrayPool<byte>.Shared`, гибрид stack/pool — на трёх размерах (256 B, 4 KB, 100 KB, т.е. по разные стороны порога LOH 85 000 байт). Отдельно — `string.Split` против `ReadOnlySpan<char>.Split`. И руками потрогать механику пула: округление до bucket'а, повторная выдача того же массива, use-after-return.

## Условия

- .NET 11 SDK, Release, BenchmarkDotNet **0.16.0-preview.2+** (0.15.x падает на `net11.0` out-of-process; обход — `--inProcess`, см. [[03--boxing-cost|Лабу 03]]).
- Абсолютное время зависит от CPU и размера кэшей; **Allocated** и наличие Gen2 — нет. Записать CPU, OS, строку `[Host]`.
- `MemoryExtensions.Split(ReadOnlySpan<char>, char)` — API .NET 9+.

## Код

`BuffersLab.csproj` — как в Лабе 03 (`net11.0`, `BenchmarkDotNet 0.16.0-preview.2`), имя проекта `BuffersLab`.

`Program.cs`:

```csharp
using System.Buffers;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

if (args.Length > 0 && args[0] == "mechanics") { Mechanics.Run(); return; }
BenchmarkSwitcher.FromAssembly(typeof(BufferBenchmarks).Assembly).Run(args);

static class Mechanics
{
    public static void Run()
    {
        // 1. Rent возвращает массив >= запрошенного (bucket'ы степеней двойки)
        foreach (var size in new[] { 1, 100, 1000, 4096, 5000, 100_000 })
        {
            var a = ArrayPool<byte>.Shared.Rent(size);
            Console.WriteLine($"Rent({size,7}) -> Length {a.Length,7}, Gen {GC.GetGeneration(a)}");
            ArrayPool<byte>.Shared.Return(a);
        }

        // 2. Return + Rent того же bucket на том же потоке -> тот же экземпляр (TLS-кэш)
        var first = ArrayPool<byte>.Shared.Rent(4096);
        ArrayPool<byte>.Shared.Return(first);
        var second = ArrayPool<byte>.Shared.Rent(4096);
        Console.WriteLine($"Same instance after Return/Rent: {ReferenceEquals(first, second)}");

        // 3. Use-after-return: старая ссылка видит данные нового владельца
        second[0] = 42;
        ArrayPool<byte>.Shared.Return(second);            // clearArray: false (по умолчанию)
        var third = ArrayPool<byte>.Shared.Rent(4096);
        Console.WriteLine($"third[0] = {third[0]}  (мусор от предыдущего владельца, если 42)");
        ArrayPool<byte>.Shared.Return(third);

        // 4. LOH: массив >= 85 000 байт сразу попадает в gen2-учёт
        Console.WriteLine($"new byte[84_000] gen = {GC.GetGeneration(new byte[84_000])}");
        Console.WriteLine($"new byte[85_000] gen = {GC.GetGeneration(new byte[85_000])}");

        // 5. Span не аллоцирует: Slice — это (ref, length), а не копия
        var buffer = new byte[16];
        Span<byte> slice = buffer.AsSpan(4, 4);
        slice.Fill(0xFF);
        Console.WriteLine($"buffer: {Convert.ToHexString(buffer)}");
        Console.WriteLine($"Allocated by this thread so far: {GC.GetAllocatedBytesForCurrentThread():N0} bytes");
    }
}

[MemoryDiagnoser]
[HideColumns("Error", "StdDev", "Median", "RatioSD")]
public class BufferBenchmarks
{
    [Params(256, 4096, 100_000)]
    public int Size;

    // --- A. Получение временного буфера --------------------------------------
    [Benchmark(Baseline = true)]
    public int NewArray()
    {
        var buf = new byte[Size];                          // аллокация + zeroing каждый вызов
        return Work(buf);
    }

    [Benchmark]
    public int Stackalloc()
    {
        if (Size > 1024) return -1;                        // stackalloc только для маленьких размеров!
        Span<byte> buf = stackalloc byte[Size];
        return Work(buf);
    }

    [Benchmark]
    public int RentFromPool()
    {
        var rented = ArrayPool<byte>.Shared.Rent(Size);
        try { return Work(rented.AsSpan(0, Size)); }       // работаем только с [0..Size), Length может быть больше
        finally { ArrayPool<byte>.Shared.Return(rented); }
    }

    [Benchmark]
    public int RentHybrid()                                // типичный паттерн BCL: stack для малого, pool для большого
    {
        byte[]? rented = null;
        Span<byte> buf = Size <= 512 ? stackalloc byte[512] : (rented = ArrayPool<byte>.Shared.Rent(Size));
        buf = buf[..Size];
        try { return Work(buf); }
        finally { if (rented is not null) ArrayPool<byte>.Shared.Return(rented); }
    }

    private static int Work(Span<byte> buf)
    {
        for (int i = 0; i < buf.Length; i++) buf[i] = (byte)i;
        int sum = 0;
        foreach (var b in buf) sum += b;
        return sum;
    }
}

// --- B. Split/Substring vs Span (не зависит от Size, поэтому отдельный класс) --
[MemoryDiagnoser]
[HideColumns("Error", "StdDev", "Median", "RatioSD")]
public class ParseBenchmarks
{
    private readonly string _csvLine = string.Join(',', Enumerable.Range(0, 64));

    [Benchmark(Baseline = true)]
    public int ParseWithSplit()
    {
        int sum = 0;
        foreach (var part in _csvLine.Split(',')) sum += int.Parse(part);     // string[] + 64 строки
        return sum;
    }

    [Benchmark]
    public int ParseWithSpan()
    {
        int sum = 0;
        foreach (var range in _csvLine.AsSpan().Split(','))                 // MemoryExtensions.Split (.NET 9+): ranges, без аллокаций
            sum += int.Parse(_csvLine.AsSpan(range));
        return sum;
    }
}
```

## Команды

**Windows PowerShell:**

```powershell
dotnet new console -n BuffersLab -f net11.0; cd BuffersLab
dotnet add package BenchmarkDotNet --prerelease
dotnet run -c Release -- mechanics                                  # часть 1: механика
dotnet run -c Release -- --filter "*BufferBenchmarks*" --job short  # часть 2: буферы (3 размера)
dotnet run -c Release -- --filter "*ParseBenchmarks*"               # часть 3: парсинг
```

**Linux (bash):** идентично; кавычки вокруг `"*…*"` обязательны, иначе bash раскроет glob.

## Ход эксперимента

1. **Mechanics.** Ожидаемая форма вывода:
   - `Rent(1) -> 16`, `Rent(100) -> 128`, `Rent(1000) -> 1024`, `Rent(4096) -> 4096`, `Rent(5000) -> 8192`, `Rent(100000) -> 131072, Gen 2`. Bucket'ы — степени двойки от 16 байт; отсюда правило: **никогда не использовать `rented.Length` как длину данных**, хранить свою длину или резать `AsSpan(0, size)`.
   - `Same instance after Return/Rent: True` — `SharedArrayPool` держит per-thread кэш (по одному массиву на bucket в TLS) + per-core стеки; на том же потоке вернётся тот же объект.
   - `third[0] = 42` — `Return` по умолчанию **не очищает** массив. Любой код, сохранивший ссылку после `Return`, читает/портит чужие данные. Для секретов — `Return(arr, clearArray: true)`.
   - `new byte[84_000] gen = 0`, `new byte[85_000] gen = 2` — порог LOH (85 000 байт, включая заголовок массива); LOH-объекты сразу считаются gen2.
   - `buffer: 00000000FFFFFFFF…` — `Slice` + `Fill` изменили исходный массив: Span — окно `(ref T, int length)`, а не копия.
2. **BufferBenchmarks.** Смотри по группам `Size`:
   - **256:** `NewArray` ~280 B Allocated (256 + заголовок массива), остальные `-`. По времени все близки — `Work` доминирует.
   - **4096:** `NewArray` ~4 KB/op и Gen0 > 0; `RentFromPool`/`RentHybrid` — 0 B и чуть быстрее (нет zeroing и нет GC). `Stackalloc` возвращает `-1` за ~3 нс — это охранное условие, не «скорость stackalloc»: для 4 KB stackalloc мы сознательно не делаем.
   - **100 000:** `NewArray` ~100 KB/op и **Gen0 = Gen1 = Gen2** (одинаковые числа!) — каждая LOH-аллокация расходует бюджет LOH, и при его исчерпании запускается **полная gen2-сборка**. `RentFromPool` — 0 B, заметно быстрее. Это главный аргумент за пул для больших буферов.
3. **ParseBenchmarks.** `ParseWithSplit` ~2.5 KB/op (массив `string[64]` + 64 строки), `ParseWithSpan` — 0 B и быстрее. `int.Parse(ReadOnlySpan<char>)` парсит прямо из исходной строки, не создавая подстрок.
4. Запиши таблицу «размер → лучший способ» и отметь, где разница во времени в пределах шума (на 256 B — почти везде).

### Вариации (меняй один фактор)

- **A. `[SkipLocalsInit]`.** Добавь `<AllowUnsafeBlocks>true</AllowUnsafeBlocks>` и атрибут `[System.Runtime.CompilerServices.SkipLocalsInit]` на класс `BufferBenchmarks`. `Stackalloc`/`RentHybrid` на 256 B должны ускориться: JIT перестаёт обнулять stackalloc-память. Цена — мусор в буфере, если ты читаешь до записи.
- **B. `clearArray: true`.** Поменяй `Return(rented)` на `Return(rented, clearArray: true)` и сравни `RentFromPool` на 100 000: очистка 128 KB видна во времени. Пул не бесплатен, когда ты платишь за безопасность.
- **C. Утечка из пула.** Удали `Return` в `RentFromPool`. Allocated станет ≈ размеру bucket'а (а не `Size`!) — пул просто отдаёт новые массивы (создаёт их через `GC.AllocateUninitializedArray`, без zeroing), а «забытые» собирает GC. Для 100 000 — 131 072 B и Gen2-сборки, т.е. хуже, чем `new byte[]`.
- **D. Свой пул.** `ArrayPool<byte>.Create(maxArrayLength: 1 << 20, maxArraysPerBucket: 16)` — `ConfigurableArrayPool` с lock'ом вместо TLS; сравни под многопоточной нагрузкой (`[Benchmark] + Parallel.For`).

### Troubleshooting

- **`CS8353: A result of a stackalloc expression … cannot be used in this context`** — `stackalloc` в выражении требует присвоения в `Span<T>` (как в коде), а не в `var` внутри `?:` без целевого типа.
- **StackOverflow на `stackalloc`** — убрали охрану `Size > 1024`. Стек потока — порядка 1–8 MB в зависимости от OS и типа потока (main / secondary / ThreadPool) ⚠️ точные значения сверь для своей платформы; stackalloc больше ~1 KB в библиотечном коде — плохая идея.
- **`ParseWithSpan` не компилируется** — `MemoryExtensions.Split` с `SpanSplitEnumerator` появился в .NET 9; проверь `TargetFramework`.
- **Allocated у `RentFromPool` не 0 на первом размере** — прогрев пула; BDN делает warmup, но при `--job dry` увидишь первую аллокацию.

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, x64, `--job short`):*

**Наблюдение.** На 256 B все способы равны по времени, но только `NewArray` аллоцирует. На 4 KB пул и гибрид дают 0 B и −10–15% времени. На 100 KB `NewArray` вызывает по ~31 сборке **каждого** поколения на 1000 операций, пул — ни одной, выигрыш ~25%. `Span.Split` — 0 B против 2.5 KB у `string.Split`.

**Механизм.** `new T[]` = bump-pointer аллокация в gen0 allocation context + обнуление памяти; стоимость растёт линейно с размером (zeroing) и косвенно через частоту GC. Массивы ≥ 85 000 B идут в LOH: аллокация дороже (LOH allocator под lock'ом, память обнуляется), сборка LOH происходит только вместе с gen2, а compaction LOH по умолчанию нет → фрагментация. `ArrayPool.Shared` превращает «аллокация на запрос» в «аренда»: Rent/Return — несколько обращений к TLS/per-core стеку, без zeroing; массивы в пуле — долгоживущие (gen2/LOH) и GC их не трогает. `Span<T>` — ref struct `(ref T, length)`, он только *адресует* память (массив, stack, native), поэтому slicing и парсинг через span не создают объектов.

**Альтернативные объяснения.** Часть выигрыша пула на 100 KB — отсутствие zeroing, а не отсутствие GC; разделить можно вариацией B (`clearArray: true` возвращает zeroing, но не GC).

**Правило для кода.** `stackalloc` — до ~512 B–1 KB и только в синхронном коде; `ArrayPool` — для всего, что больше, особенно ≥ 85 KB; ownership пула — строго try/finally и никаких ссылок после `Return`; для передачи владения между компонентами — `IMemoryOwner<T>` / `MemoryPool<T>`.

## Связи

- [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/stackalloc|stackalloc]] · [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]] · [[02 — Memory Management/Topics/memorypool-t|MemoryPool<T>]] · [[02 — Memory Management/Topics/memory-t|Memory<T>]] · [[02 — Memory Management/Topics/ref-struct|ref struct]]
- [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]] · [[08 — Performance Engineering/Topics/memory-diagnoser|MemoryDiagnoser]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Span и ReadOnlySpan изнутри]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Memory и владение буферами]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/03 — Zero-allocation parsing|Zero-allocation parsing]] · [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|Память без аллокаций — Span, пулы, строки]]
- Соседние лабы: [[03--boxing-cost|03 — Boxing]] · [[05--gc-generations|05 — GC Generations]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Вывод `mechanics` объяснён построчно (bucket, TLS, use-after-return, LOH, slice).
- [ ] Для 100 000 B объяснено, почему Gen0 = Gen1 = Gen2 у `NewArray`.
- [ ] Выполнены вариации A и C.
