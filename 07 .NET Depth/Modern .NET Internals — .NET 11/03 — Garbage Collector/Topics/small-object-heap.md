---
title: "Small Object Heap"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Small Object Heap

> [!summary] Коротко
> SOH — часть кучи для объектов < 85 000 байт, разделённая на gen0/gen1/gen2. Аллокация в SOH — самая дешёвая операция managed-кода (bump pointer в per-thread allocation context), но каждая аллокация **тратит бюджет gen0** и приближает следующий GC. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- **Порог**: объект, чей полный размер (заголовок + MethodTable + данные) меньше `LOHThreshold` (по умолчанию 85 000 байт), идёт в SOH.
- **Минимальный объект** на 64-bit — 24 байта: 8 байт object header (sync block index / thin lock / hash), 8 байт MethodTable pointer, минимум 8 байт данных (даже у `new object()`). На 32-bit — 12 байт.
- **Выравнивание**: 8 байт на 64-bit (размеры объектов кратны 8).
- **Структура**: с .NET 7 SOH = набор **регионов** по 4 МБ (по умолчанию), каждый принадлежит поколению; gen0 и gen1 — несколько регионов, gen2 — много.

## 2. Зачем это нужно

Allocation rate (МБ/с) — главный рычаг стоимости GC в веб-сервисе. 500 МБ/с аллокаций при gen0 budget 50 МБ = 10 gen0 GC/с на heap. Каждый — suspension всех потоков. Понимание SOH объясняет, почему `string.Concat` в цикле, LINQ в hot path, `params object[]`, boxing и лишние closures заметны в p99.

## 3. Как работает под капотом

**Быстрый путь** (JIT helper, на x64 — ассемблерный, например `JIT_TrialAllocSFastMP_InlineGetThread` ⚠️ имя зависит от версии/ОС):

```text
p = thread.alloc_context.alloc_ptr
if (p + size > alloc_limit) goto slow
alloc_ptr = p + size
*(MethodTable**)p = mt        ; память уже обнулена
return p
```

Это ~10 инструкций, без lock. Память в allocation context **предварительно обнулена** GC (обнуление — заметная часть стоимости аллокации больших объектов).

**Медленный путь** (`allocate_more_space`): выдать потоку новое окно (allocation quantum) из текущего gen0-региона; если регион кончился — взять новый регион; если **gen0 budget** исчерпан — запустить GC. У Server GC при этом выбирается heap (обычно heap «своего» CPU, с балансировкой между heap'ами).

**Gen2 free list**: в gen2 после sweep остаются дыры; при promotion из gen1 GC может размещать объекты в free list gen2 (allocation in older generation), а не только в конец.

**Объекты с финализатором** идут через медленный путь — их адрес регистрируется в finalization queue.

**Escape analysis** (JIT, .NET 9+ boxes; .NET 10 малые массивы, делегаты, struct fields; .NET 11 — больше паттернов, напр. nullable boxing, enumerators) — объект, не покидающий метод, размещается на стеке и вообще не попадает в SOH.

## 4. История и сравнение платформ

- **.NET Framework**: SOH = ephemeral segment + gen2 segments; одинаковый bump pointer.
- **.NET Core 3.0**: `GC.GetAllocatedBytesForCurrentThread`, `GC.GetTotalAllocatedBytes(precise)` — основа для тестов аллокаций.
- **.NET 5**: `GC.AllocateUninitializedArray<T>` — пропуск обнуления (выигрыш заметен на больших массивах; маленькие всё равно берутся из обнулённого окна ⚠️).
- **.NET 7**: regions (4 МБ, `GCRegionSize` настраивается: 1 МБ для очень маленьких куч, 32 МБ чтобы уменьшить число mmap на Linux).
- **.NET 9–11**: рост escape analysis → меньше коротких объектов в SOH без изменений кода.

## 5. Пример C# / IL

```csharp
// BenchmarkDotNet: dotnet run -c Release -- --filter *Soh*
using BenchmarkDotNet.Attributes;

[MemoryDiagnoser]
public class SohBench
{
    private readonly int[] _data = Enumerable.Range(0, 100).ToArray();

    [Benchmark(Baseline = true)]
    public int ForLoop() { int s = 0; foreach (var x in _data) s += x; return s; }   // 0 B

    [Benchmark]
    public int Linq() => _data.Where(x => x % 2 == 0).Sum();      // итератор + (возможно) closure

    [Benchmark]
    public string Concat() { var s = ""; for (int i = 0; i < 10; i++) s += i; return s; } // 10+ строк

    [Benchmark]
    public object Box() => (object)42;                              // 24 B, если не устранено JIT
}
```

Колонка `Allocated` покажет байты на операцию. Сравни на `net8.0` и `net11.0` (`--runtimes net8.0 net11.0`): часть аллокаций (boxing при инлайнинге, enumerator при devirtualization) исчезает в новых версиях. Asm: `DOTNET_JitDisasm=Box DOTNET_JitStdOutFile=box.asm` — ищи `CORINFO_HELP_NEWSFAST`.

## 6. Схема

```mermaid
flowchart LR
    T1["Thread 1<br/>alloc_ptr → limit"] --> R1["gen0 region A (4 MB)"]
    T2["Thread 2<br/>alloc_ptr → limit"] --> R1
    T3["Thread 3"] --> R2["gen0 region B"]
    R1 -. "окно исчерпано" .-> SP["slow path"]
    SP -- "budget ok" --> R2
    SP -- "budget исчерпан" --> GC["gen0 GC"]
    GC --> G1["выжившие → gen1 regions"]
```

## 7. Частые ошибки

- Считать аллокацию «бесплатной», потому что bump pointer быстрый. Платишь не при `new`, а при GC: suspension + mark выживших + promotion.
- Оптимизировать маленькие одноразовые аллокации вне hot path. Сначала профиль (`dotnet-trace --profile gc-verbose` → Allocation Tick events, или Visual Studio .NET Object Allocation tool).
- Использовать структуры «вместо классов» везде — копирование больших struct и boxing при интерфейсах могут быть хуже.
- Пулить мелкие объекты (`ObjectPool<StringBuilder>` — ок, пул DTO — обычно нет): пулы делают объекты долгоживущими → gen2 + card marking.

## 8. Применение в проектах

- **ASP.NET Core**: цель для hot endpoint — стабильные **байты на запрос** (меряй `GC.GetTotalAllocatedBytes` / `dotnet.gc.heap.total_allocated` ÷ RPS). Источники: сериализация в `string` вместо `Stream`/`IBufferWriter`, логирование с интерполяцией без `LoggerMessage`, LINQ, `ToList()` без нужды.
- **Микросервисы**: allocation rate × число реплик = CPU, потраченный на GC, в масштабе кластера — это деньги.
- **Umbraco**: рендеринг Razor-шаблонов и `IPublishedContent.Value<T>()` с конвертерами аллоцируют много; кешируй тяжёлые view models на уровне output/partial cache.

> [!tip] Архитектору
> Вводи «бюджет аллокаций на запрос» как нефункциональное требование для критичных API и проверяй его BenchmarkDotNet-тестом в CI — это дешевле, чем тюнинг GC в проде.

## 9. Практическое задание

1. Прогони `SohBench` на net8.0 и net11.0; запиши `Mean` и `Allocated`.
2. Найди в SharpLab (Release, x64) `CORINFO_HELP_NEWSFAST` для `Box()`; затем оберни в метод, который JIT инлайнит в вызывающий с `Equals` — пропала ли аллокация (object stack allocation .NET 9+)?
3. В своём ASP.NET Core API: `dotnet-counters monitor -n Api System.Runtime` под нагрузкой (`bombardier`/`k6`) — посчитай байт на запрос.

Практика zero-allocation приёмов — в [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Zero-Allocation курс — BenchmarkDotNet]] и [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP — память без аллокаций]].

## 10. Senior/Lead вопросы

- Почему аллокация дешёвая, а программа с большим allocation rate медленная?
- Что такое allocation context и зачем он per-thread?
- Какие аллокации JIT .NET 9–11 может убрать сам, и почему на это нельзя полагаться в API-дизайне?
- Как ввести контроль аллокаций в CI?

## 11. Официальные источники

- [Fundamentals of GC — Managed heap](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [BOTR — Garbage Collection Design (allocation)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [What's new in .NET 10 runtime — Stack allocation](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime)
- [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)

## 12. Связанные заметки

- [[02 — Memory Management/Topics/object-memory-layout|Object memory layout]] · [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]]
- [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[11 — Practical Labs/03--boxing-cost|Лаба 03 — Boxing Cost]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Описываю быстрый и медленный путь аллокации.
- [ ] Знаю минимальный размер объекта и почему.
- [ ] Измерил байты на операцию BenchmarkDotNet и байты на запрос в API.
- [ ] Видел, как JIT убирает аллокацию (escape analysis).
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
