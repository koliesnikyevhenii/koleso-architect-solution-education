---
title: "CPU Cache"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CPU Cache

> [!summary] Коротко
> Современный CPU выполняет арифметику за ~0.3 ns, а промах до DRAM стоит ~80–120 ns. Поэтому производительность .NET-кода чаще определяется **паттерном доступа к памяти**, чем инструкциями: cache line (64 B на x64, 128 B на Apple M-series для L2 ⚠️), иерархия L1/L2/L3, prefetcher, TLB, false sharing. JIT почти не управляет кэшем — это делает **раскладка данных**: массивы структур vs объекты, порядок полей (CLR auto layout), локальность GC-аллокаций. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Иерархия (ориентиры для серверного x64 2024–2026, ⚠️ CPU-зависимо):**

| Уровень | Размер | Латентность | Принадлежность |
|---|---|---|---|
| Регистры | — | 0 | ядро |
| L1d / L1i | 32–48 KB | ~4–5 тактов (~1 ns) | ядро |
| L2 | 1–2 MB | ~12–16 тактов (~4 ns) | ядро |
| L3 (LLC) | 32–384 MB | ~40–70 тактов (~15–20 ns) | сокет / CCX |
| DRAM | GB | ~80–120 ns (+ NUMA remote ×1.5–2) | система |

Единица обмена — **cache line** (64 B). Протокол когерентности (MESI/MOESI) синхронизирует линии между ядрами: запись в линию инвалидирует её копии в других ядрах.

**Контракт .NET:** никакого про кэш. Есть контракт **memory model** (ECMA-335 + .NET-усиления: записи не переупорядочиваются друг с другом на x64/Arm64 через release semantics для ссылок…), `volatile`, `Interlocked`, `MemoryBarrier`. Layout полей по умолчанию для классов — **auto** (CLR переупорядочивает), для struct — `Sequential` (если нет ссылок ⚠️).

## 2. Зачем это нужно

- Объясняет, почему `List<SmallClass>` обходить в 3–10× медленнее, чем `SmallStruct[]`: pointer chasing — каждая ссылка = потенциальный промах.
- Объясняет **false sharing**: два счётчика в одном объекте, инкрементируемые разными потоками, «пинг-понгуют» линией между ядрами → многопоточный код медленнее однопоточного.
- Объясняет пользу compacting GC: Gen0 объекты, аллоцированные подряд, лежат подряд → хорошая локальность (в отличие от malloc-фрагментации).
- Для архитектора: выбор структур данных в кэшах (in-memory cache на миллионы объектов vs массивы/`FrozenDictionary`), шардирование по ядрам, NUMA-настройки Server GC.

## 3. Как работает под капотом

1. **Spatial locality:** загрузка `a[0]` приносит в L1 64 байта → `a[1..15]` (int) бесплатны. Последовательный обход массива + **hardware prefetcher** (распознаёт шаг) → почти пропускная способность памяти.
2. **Pointer chasing:** `node = node.Next` — адрес следующего неизвестен до загрузки текущего → prefetcher бессилен, латентность складывается.
3. **Объект CLR в памяти:** header (8 B) + MethodTable ptr (8 B) + поля, выравнивание 8 B → минимум 24 B на x64 (см. [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]]). `List<Point>` где `Point` — класс: массив ссылок (8 B) + объекты по 24–32 B разбросанные по heap. `Point[]` где `Point` — struct: 16 B подряд.
4. **CLR auto layout:** поля класса сортируются (ссылки сначала, затем по размеру) для плотности; для контроля — `[StructLayout(LayoutKind.Explicit)]` с `[FieldOffset]` (не для ссылок в классах ⚠️ ограничения).
5. **False sharing и padding:** BCL использует `PaddedReference`/`[StructLayout(Size = 128)]`-подобные приёмы (например, в `ConcurrentQueue` сегментах `PaddedHeadAndTail`, в ThreadPool) — 128 B, т.к. adjacent-line prefetcher тянет парные линии.
6. **TLB:** каждая 4 KB страница = запись в TLB; случайный доступ к большим структурам (сотни MB) даёт TLB misses → GC regions/Large Pages (`GCLargePages`, ⚠️ требует настройки ОС) снижают это.
7. **GC и кэш:** компактизация сохраняет относительный порядок объектов («аллоцировал вместе — лежат вместе»), но Gen2-объекты из разных периодов перемешаны; mark-фаза GC сама «вымывает» кэш (cache pollution) — ещё одна стоимость GC.
8. **JIT и кэш:** JIT влияет косвенно — размер кода (inlining → I-cache), hot/cold splitting (PGO, block layout .NET 10), loop alignment, promotion struct-полей в регистры. Prefetch-инструкций JIT не вставляет; есть `Sse.Prefetch0` для ручного использования (редко оправдано).

## 4. История и сравнение платформ

- **.NET Framework:** те же принципы; не было `Span`, `ref struct`, `CollectionsMarshal` — плотные структуры данных были неудобны.
- **.NET Core 2.1+:** `Span<T>`, `Memory<T>`, `ArrayPool` — удобные плотные буферы.
- **.NET 5:** `CollectionsMarshal.AsSpan(List<T>)`; GC pinned object heap.
- **.NET 7:** GC **regions** (вместо segments) — влияет на локальность и TLB.
- **.NET 8:** `FrozenDictionary/FrozenSet` (плотная read-optimized раскладка), `InlineArray` — фиксированные буферы в struct без unsafe.
- **.NET 9–11:** DATAS (динамическая адаптация Server GC к нагрузке; по умолчанию в .NET 9 для Server GC) — меньше heap'ов → иное распределение памяти по ядрам ⚠️ эффект на кэш зависит от нагрузки. .NET 11: GC поддерживает >1024 CPU на старте, GC с несколькими CPU groups на Windows исправлен.
- **Java:** нет value types до Valhalla → pointer chasing по умолчанию; .NET со struct имеет преимущество.

## 5. Пример C# / IL

```csharp
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;
BenchmarkRunner.Run<CacheBench>();

public class PointC { public double X, Y; }
public struct PointS { public double X, Y; }

[MemoryDiagnoser]
public class CacheBench
{
    const int N = 4_000_000;                  // ~64 MB объектов > L3 на большинстве машин
    PointC[] _classes = null!; PointS[] _structs = null!; int[] _shuffled = null!;

    [GlobalSetup]
    public void Setup()
    {
        _structs = new PointS[N]; _classes = new PointC[N];
        for (int i = 0; i < N; i++) _classes[i] = new PointC { X = i };
        _shuffled = Enumerable.Range(0, N).OrderBy(_ => Random.Shared.Next()).ToArray();
    }

    [Benchmark(Baseline = true)] public double Structs() { double s = 0; foreach (ref var p in _structs.AsSpan()) s += p.X; return s; }
    [Benchmark] public double Classes() { double s = 0; foreach (var p in _classes) s += p.X; return s; }
    [Benchmark] public double RandomAccess() { double s = 0; foreach (var i in _shuffled) s += _structs[i].X; return s; }
}

// False sharing
sealed class Counters { public long A; public long B; }                // A и B в одной линии
[System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Explicit, Size = 256)]
struct PaddedCounters { [System.Runtime.InteropServices.FieldOffset(0)] public long A; [System.Runtime.InteropServices.FieldOffset(128)] public long B; }
```

Ожидаемое наблюдение (⚠️ CPU-зависимо): `Classes` в 2–5× медленнее `Structs` (объекты лежат подряд после аллокации — хуже, если перемешать порядок аллокаций); `RandomAccess` в 5–20× медленнее (промахи до DRAM). Два потока, инкрементирующие `Counters.A`/`.B`, в разы медленнее, чем `PaddedCounters`.

Hardware counters: Windows — `PerfView` (CPU counters: `-KernelEvents=... -CpuCounters=LLCMisses:...` ⚠️), Linux — `perf stat -e cache-misses,LLC-load-misses dotnet run -c Release`; BenchmarkDotNet — `[HardwareCounters(HardwareCounter.CacheMisses, HardwareCounter.LlcMisses)]` (Windows, admin).

## 6. Схема

```mermaid
flowchart LR
    CORE["Core: registers"] -->|"~1 ns"| L1["L1d 32–48KB"]
    L1 -->|"~4 ns"| L2["L2 1–2MB"]
    L2 -->|"~15–20 ns"| L3["L3 shared"]
    L3 -->|"~80–120 ns"| RAM["DRAM / remote NUMA"]
    subgraph Layout[".NET layout"]
      S["PointS[]: 16B подряд → prefetch"]
      C["PointC[]: refs → объекты 24–32B → pointer chasing"]
    end
    S -.-> L1
    C -.-> RAM
```

## 7. Частые ошибки

- Оптимизировать инструкции (BCE, inlining), когда узкое место — промахи кэша. Сначала hardware counters / профиль с LLC misses.
- `ConcurrentDictionary`/`lock` вокруг счётчика, инкрементируемого всеми ядрами → contention + cache line bouncing. Используй per-core/thread-local агрегацию (`Meter`/`Counter<T>` в System.Diagnostics.Metrics уже так сделан ⚠️).
- Большие struct (>64 B) в массиве «ради кэша», но обрабатывается одно поле → читаешь в 4× больше памяти. Рассмотри SoA (struct of arrays).
- Бенчмарк с данными, помещающимися в L1/L2, и вывод «моя структура быстрая» — на проде данные в DRAM.
- Игнорировать NUMA на больших серверах (2 сокета): Server GC heap affinity, `GCHeapAffinitizeMask` ⚠️.

## 8. Применение в проектах

- **ASP.NET Core:** in-memory cache на сотни тысяч объектов (`IMemoryCache` = `ConcurrentDictionary` + объекты-entry) — pointer chasing, GC Gen2. Для read-mostly справочников — `FrozenDictionary` построенный на старте.
- **Микросервисы:** «много маленьких подов» vs «один большой» — разная L3 на под (shared на хосте, noisy neighbours). CPU limit в k8s не изолирует кэш — шумные соседи ухудшают p99.
- **Umbraco:** published content cache (NuCache/HybridCache в Umbraco 15+ ⚠️) держит граф объектов в памяти; обход `Descendants()` по большому дереву = pointer chasing. Кэшируй плоские проекции (массивы id/url) для навигации и sitemap.
- Плотные буферы и пулы на практике — [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP 02]].

> [!tip] Архитектору
> Data-oriented design — архитектурное решение: формат in-memory данных (объектный граф vs плотные массивы/колоночный формат) определяет пропускную способность сильнее, чем язык и JIT. Для hot read-path закладывай плотные read-only структуры, построенные заранее.

## 9. Практическое задание

1. Запусти `CacheBench`, затем увеличь `N` до 40 000 (влезает в L2) — сравни ratio. Запиши, где «обрыв».
2. Перемешай порядок аллокации объектов в `Setup` (аллоцируй в случайном порядке индексов) → `Classes` должен заметно замедлиться.
3. False sharing: два `Task.Run` по 100 млн инкрементов `Counters.A`/`.B` vs `PaddedCounters`; сравни время.
4. Linux/WSL: `perf stat -e cache-misses,cache-references dotnet bin/Release/net11.0/app.dll` для каждого варианта.
5. Запиши выводы в терминах ns/элемент и сопоставь с таблицей латентностей.

## 10. Senior/Lead вопросы

- Почему BCL паддит до 128, а не до 64 байт?
- Как compacting GC помогает локальности и когда перестаёт помогать?
- Когда SoA лучше AoS в .NET и как это сочетается с `Vector<T>`?
- Как CPU limits и noisy neighbours в k8s влияют на кэш и p99?

## 11. Официальные источники

- [What Every Programmer Should Know About Memory (Drepper)](https://people.freebsd.org/~lstewart/articles/cpumemory.pdf)
- [Intel 64 and IA-32 Optimization Reference Manual](https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html)
- [.NET memory model](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- [BenchmarkDotNet HardwareCounters](https://benchmarkdotnet.org/articles/configs/diagnosers.html)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/branch-prediction|Branch Prediction]] · [[04 — JIT Compiler/Topics/simd|SIMD]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]] · [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference Types]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Помню порядки латентностей L1/L2/L3/DRAM.
- [ ] Измерил AoS vs массив объектов vs random access и нашёл «обрыв» по размеру.
- [ ] Воспроизвёл false sharing и исправил padding'ом.
- [ ] Могу обосновать выбор плотной структуры данных для hot read-path.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
