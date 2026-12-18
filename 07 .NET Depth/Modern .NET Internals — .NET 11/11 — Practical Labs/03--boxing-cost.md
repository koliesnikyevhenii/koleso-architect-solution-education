---
title: "03 — Boxing Cost"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 3
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 03: Boxing Cost

> [!summary] Цель
> Измерить реальную цену boxing в .NET 11 и научиться отличать три случая: **(1)** boxing есть в IL и в рантайме (аллокация 24 байта на `int` на x64), **(2)** boxing есть в IL, но JIT его убрал (intrinsic, escape analysis), **(3)** boxing скрыт в библиотеке (`ArrayList`, `Dictionary` с ключом-struct без `IEquatable<T>`). Инструменты: BenchmarkDotNet `[MemoryDiagnoser]` + `[DisassemblyDiagnoser]`, IL из [[01--decompile-c-to-il|Лабы 01]].

## Условия

- .NET 11 SDK, Release, без отладчика. Закрой тяжёлые приложения, ноутбук — на питании от сети.
- **BenchmarkDotNet 0.16.0-preview.2 или новее.** Стабильная 0.15.8 падает на `net11.0` с `NotImplementedException: GetRuntimeVersion not implemented for NotRecognized` (проверено 2026-12-18). Когда выйдет стабильная 0.16 — используй её.
- Запиши CPU и строку `[Host] : .NET 11.0.x … X64 RyuJIT x86-64-v3` из шапки отчёта: абсолютные наносекунды зависят от CPU, **Allocated** — нет.

## Код

`BoxingLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="BenchmarkDotNet" Version="0.16.0-preview.2" />
  </ItemGroup>
</Project>
```

`Program.cs`:

```csharp
using System.Collections;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

BenchmarkSwitcher.FromAssembly(typeof(BoxingBenchmarks).Assembly).Run(args);

public readonly struct Point : IComparable<Point>
{
    public readonly int X, Y;
    public Point(int x, int y) { X = x; Y = y; }
    public int CompareTo(Point other) => X.CompareTo(other.X);
}

// struct БЕЗ IEquatable<T>: Dictionary пойдёт через ObjectEqualityComparer -> Equals(object) -> box
public readonly struct NaiveKey
{
    public readonly int Id;
    public NaiveKey(int id) => Id = id;
    public override int GetHashCode() => Id;
}

// struct С IEquatable<T>: GenericEqualityComparer<T>, без boxing
public readonly struct GoodKey : IEquatable<GoodKey>
{
    public readonly int Id;
    public GoodKey(int id) => Id = id;
    public bool Equals(GoodKey other) => Id == other.Id;
    public override bool Equals(object? obj) => obj is GoodKey k && Equals(k);
    public override int GetHashCode() => Id;
}

[Flags] public enum Perm { None = 0, Read = 1, Write = 2, Exec = 4 }

[MemoryDiagnoser]
[DisassemblyDiagnoser(maxDepth: 2)]
[HideColumns("Error", "StdDev", "Median", "RatioSD")]
public class BoxingBenchmarks
{
    private const int N = 1_000;
    private readonly int[] _values = Enumerable.Range(0, N).ToArray();
    private readonly Point[] _points = Enumerable.Range(0, N).Select(i => new Point(i, -i)).ToArray();
    private readonly Dictionary<NaiveKey, int> _naive = Enumerable.Range(0, N).ToDictionary(i => new NaiveKey(i), i => i);
    private readonly Dictionary<GoodKey, int> _good  = Enumerable.Range(0, N).ToDictionary(i => new GoodKey(i), i => i);
    private Perm _perm = Perm.Read | Perm.Write;
    private object? _sink;
    private int _a = 42, _b = 42;

    // --- A. Явный boxing в object-параметр ---------------------------------
    [Benchmark(Baseline = true)]
    public long ObjectParameter()
    {
        long sum = 0;
        foreach (var v in _values) sum += TakeObject(v);          // IL: box Int32 на каждой итерации
        return sum;
    }

    [Benchmark]
    public long GenericParameter()
    {
        long sum = 0;
        foreach (var v in _values) sum += TakeGeneric(v);         // T=int: отдельная специализация, box нет
        return sum;
    }

    // --- B. Интерфейс на struct: cast к интерфейсу vs constrained generic --
    [Benchmark]
    public int InterfaceCast()
    {
        int c = 0;
        for (int i = 1; i < _points.Length; i++)
        {
            IComparable<Point> cmp = _points[i];                   // box Point -> вызов через интерфейс
            c += cmp.CompareTo(_points[i - 1]);
        }
        return c;
    }

    [Benchmark]
    public int ConstrainedGeneric()
    {
        int c = 0;
        for (int i = 1; i < _points.Length; i++)
            c += Compare(_points[i], _points[i - 1]);              // constrained. callvirt -> прямой вызов
        return c;
    }

    // --- C. Скрытый boxing в коллекциях -------------------------------------
    [Benchmark]
    public int ArrayListSum()
    {
        var list = new ArrayList(N);
        foreach (var v in _values) list.Add(v);                    // box на каждый Add
        int s = 0;
        foreach (object o in list) s += (int)o;                    // unbox
        return s;
    }

    [Benchmark]
    public int ListOfIntSum()
    {
        var list = new List<int>(N);
        foreach (var v in _values) list.Add(v);
        int s = 0;
        foreach (var v in list) s += v;
        return s;
    }

    [Benchmark]
    public int DictionaryNaiveKey()
    {
        int s = 0;
        for (int i = 0; i < N; i++) s += _naive[new NaiveKey(i)];   // ValueType.Equals(object): box
        return s;
    }

    [Benchmark]
    public int DictionaryGoodKey()
    {
        int s = 0;
        for (int i = 0; i < N; i++) s += _good[new GoodKey(i)];
        return s;
    }

    // --- D. Места, где boxing «должен быть», но JIT его убирает -------------
    [Benchmark]
    public int EnumHasFlag()
    {
        int c = 0;
        for (int i = 0; i < N; i++) if (_perm.HasFlag(Perm.Write)) c++;   // IL: box, JIT: intrinsic -> test
        return c;
    }

    [Benchmark]
    public bool BoxThatDoesNotEscape() => AreEqual(_a, _b);       // IL: 2 x box; после inlining JIT видит, что box не утекает

    [Benchmark]
    public int BoxInLoopNoEscape()
    {
        int c = 0;
        foreach (var v in _values)
        {
            object o = v;                                          // box внутри цикла: escape analysis консервативнее
            c += o.GetHashCode();
        }
        return c;
    }

    [Benchmark]
    public void BoxThatEscapes()
    {
        foreach (var v in _values) _sink = v;                      // уходит в поле -> heap allocation обязательна
    }

    private static bool AreEqual(object x, object y) => x.Equals(y);
    private static long TakeObject(object o) => (int)o;
    private static long TakeGeneric<T>(T value) where T : struct => value is int i ? i : 0;
    private static int Compare<T>(T a, T b) where T : IComparable<T> => a.CompareTo(b);
}
```

## Команды

**Windows PowerShell:**

```powershell
dotnet new console -n BoxingLab -f net11.0; cd BoxingLab
dotnet add package BenchmarkDotNet --prerelease        # или Version="0.16.0-preview.2" в csproj
dotnet build -c Release
dotnet run -c Release -- --filter "*" --job short       # быстрый прогон (~2 мин), для черновика
dotnet run -c Release -- --filter "*"                   # полный прогон для выводов (~10+ мин)
dotnet run -c Release -- --filter "*Dictionary*"        # только одна группа
# результаты: .\BenchmarkDotNet.Artifacts\results\BoxingBenchmarks-report-github.md и *-asm.md
ilspycmd -il bin\Release\net11.0\BoxingLab.dll | Select-String '\bbox\b'
```

**Linux (bash):** те же команды; поиск — `ilspycmd -il bin/Release/net11.0/BoxingLab.dll | grep -n '\bbox\b'`.

## Ход эксперимента

1. **IL-гипотеза.** Сначала `ilspycmd … | Select-String box`: `box` должен найтись в `ObjectParameter`, `InterfaceCast`, `ArrayListSum`, `EnumHasFlag`, `BoxThatDoesNotEscape` (×2), `BoxInLoopNoEscape`, `BoxThatEscapes`. Для `DictionaryNaiveKey` в *твоём* IL box нет — он внутри BCL. Запиши прогноз «где будет Allocated > 0».
2. **Прогон.** Смотри колонки **Allocated** (главная, детерминирована), **Gen0** (сборок на 1000 операций), **Ratio**, **Code Size**. Mean — только для порядка величин.
3. **Группа A.** `ObjectParameter`: Allocated = `N × 24 B` = **24000 B** (box `int` на x64 = 8 header + 8 MT + 4 значение + 4 padding). `GenericParameter`: `-` (0 B), Mean в разы меньше. В `*-asm.md` для `ObjectParameter` ищи `mov rbp,offset MT_System.Int32` и `call <helper>` внутри цикла — это аллокация (в выводе `DOTNET_JitDisasm` она называется `CORINFO_HELP_NEWSFAST`).
4. **Группа B.** `InterfaceCast` ≈ 24000 B (999 box'ов `Point` по 24 B), `ConstrainedGeneric` — 0 B. Один и тот же метод `CompareTo`, разница только в том, приводим ли struct к интерфейсу.
5. **Группа C.** `ArrayListSum` > `ListOfIntSum` по Allocated: у `List<int>` остаётся только сам список и `int[1000]` (~4 КБ), у `ArrayList` — ещё 1000 box'ов и `object[]`. `DictionaryNaiveKey` — самый дорогой: несколько десятков-сотни байт **на каждый lookup** и Mean на порядок выше `DictionaryGoodKey` (0 B). Причина: без `IEquatable<T>` `EqualityComparer<T>.Default` = `ObjectEqualityComparer<T>`, который вызывает `Equals(object)` → box аргумента и `this` для `ValueType.Equals`. ⚠️ Точный состав байтов на lookup (сколько box'ов и что ещё аллоцирует `ValueType.Equals`) — проверь вариацией C.
6. **Группа D.**
   - `EnumHasFlag`: 0 B, Code Size ~30 B, в asm — просто `test r8b,2`. `Enum.HasFlag` — JIT intrinsic (с .NET Core 2.1): box в IL есть, в машинном коде нет.
   - `BoxThatDoesNotEscape`: 0 B, ~2 нс, asm из 6 инструкций (`mov eax,[rcx+34] / mov ecx,[rcx+38] / cmp / sete`). После inlining `AreEqual` и `Int32.Equals` JIT видит, что box'ы не покидают метод → **object stack allocation** + promotion полей → от box'ов не остаётся ничего. ⚠️ Stack allocation box'ов появилась в .NET 9 и расширялась в .NET 10–11 — поведение зависит от версии.
   - `BoxInLoopNoEscape`: всё ещё 24000 B — escape analysis консервативен (виртуальный `GetHashCode` на `object`, аллокация в цикле). Тот же паттерн, что и выше, но оптимизация не сработала: **не полагайся на неё без замера**.
   - `BoxThatEscapes`: 24000 B — объект сохраняется в поле, heap неизбежен.

### Вариации (меняй один фактор)

- **A. Убери `IEquatable<GoodKey>`** (оставь override `Equals(object)`) — `DictionaryGoodKey` начнёт аллоцировать как `NaiveKey`. Это частая ошибка с ключами-struct (`(int, int)` tuple — уже `IEquatable`, свой `record struct` — тоже).
- **B. Отключи оптимизации JIT:** `$env:DOTNET_TieredCompilation=0; $env:DOTNET_JITMinOpts=1` (bash: `DOTNET_JITMinOpts=1 dotnet run …`) — `EnumHasFlag` и `BoxThatDoesNotEscape` начнут аллоцировать: оптимизации делает JIT, а не C#-компилятор. Не забудь удалить переменные.
- **C. Где именно аллокации:** добавь к классу `[EventPipeProfiler(EventPipeProfile.GcVerbose)]` и запусти `--filter "*NaiveKey*"` — BDN сохранит `.nettrace`; открой в PerfView (*GC Heap Alloc Ignore Free*) и посмотри стеки аллокаций внутри `ObjectEqualityComparer`/`ValueType.Equals`.

### Troubleshooting

- **`GetRuntimeVersion not implemented for NotRecognized`** — BenchmarkDotNet < 0.16 не знает `net11.0` при out-of-process запуске; обнови пакет на `0.16.0-preview.2`. Временный обход на 0.15.x — `dotnet run -c Release -- --filter "*" --inProcess` (без отдельного процесса на бенчмарк: изоляция хуже, env-var jobs не работают).
- **`Benchmark was built in DEBUG configuration`** — запускай с `-c Release`.
- **Огромный разброс Mean / предупреждения про `MultimodalDistribution`** — `--job short` даёт только 3 итерации; для выводов — полный прогон. Allocated от этого не зависит.
- **`DisassemblyDiagnoser` пустой** на Linux/macOS без прав — на некоторых конфигурациях нужен запуск с правами на чтение памяти процесса; в крайнем случае убери атрибут и используй `DOTNET_JitDisasm` (Лаба 08).
- **Ratio у `BoxThatDoesNotEscape` ~0.000** — метод делает 1 операцию, а baseline — 1000; сравнивай его по Allocated и asm, а не по Ratio.

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, x64, `--job short`):*

**Наблюдение.** Allocated совпадает с прогнозом `N × 24 B` везде, где boxing реально случается (`ObjectParameter`, `InterfaceCast`, `BoxInLoopNoEscape`, `BoxThatEscapes`). Generic/constrained варианты — 0 B и в 4–8 раз быстрее. `DictionaryNaiveKey` — 0.1 КБ на lookup и ~15× медленнее `DictionaryGoodKey`. `EnumHasFlag` и `BoxThatDoesNotEscape` содержат `box` в IL, но 0 B в рантайме.

**Механизм.** Boxing = `newobj` в heap (MT + копия значения) + последующая нагрузка на gen0 GC. Цена складывается из аллокации (bump pointer — дёшево), zeroing, записи и, главное, **GC pressure**: колонка Gen0 > 0 означает, что каждые N операций приходит сборка. Generic над value type компилируется JIT'ом в отдельную специализацию (shared code — только для reference types), поэтому `constrained.` превращается в прямой call без box. JIT в .NET 11 умеет убирать box в двух случаях: intrinsic-методы (`HasFlag`, `typeof(T) == typeof(int)` и т.п.) и escape analysis, когда после inlining видно, что объект не утекает.

**Альтернативные объяснения.** Разница по Mean может быть из-за interface dispatch, а не аллокации: сравни `InterfaceCast` с вариантом, где интерфейс вызывается на reference type (dispatch есть, box нет).

**Вывод для кода.** В hot path: generic + constraint вместо `object`/интерфейса, `IEquatable<T>` на каждом struct-ключе, `List<T>` вместо `ArrayList`, проверять горячие методы `[MemoryDiagnoser]`, а не чтением IL.

## Связи

- [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing and Unboxing]] · [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference Types]] · [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]]
- [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]]
- [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]] · [[08 — Performance Engineering/Topics/memory-diagnoser|MemoryDiagnoser]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet как инженерный инструмент]] · [[High-Performance Data Processing в .NET — курс/01 — Модель производительности обработки данных|Модель производительности обработки данных]]
- Соседние лабы: [[01--decompile-c-to-il|01 — IL]] · [[08--jit-assembly|08 — JIT Assembly]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Таблица «IL содержит box / Allocated > 0» заполнена для всех 12 бенчмарков, расхождения объяснены.
- [ ] В `*-asm.md` найдена аллокация в `ObjectParameter` и её отсутствие в `EnumHasFlag`.
- [ ] Выполнена вариация A (ключ без `IEquatable<T>`).
