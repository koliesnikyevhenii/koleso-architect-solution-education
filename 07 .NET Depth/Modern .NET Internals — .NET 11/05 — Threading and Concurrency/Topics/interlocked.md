---
title: "Interlocked"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Interlocked

> [!summary] Коротко
> `Interlocked` — атомарные read-modify-write операции над одной ячейкой памяти (`Increment`, `Add`, `Exchange`, `CompareExchange`, `And`, `Or`, `Read`), JIT превращает их в **одну аппаратную инструкцию** (`lock xadd`/`lock cmpxchg` на x64, `ldaddal`/`casal` на ARM64 с LSE). Каждая операция — **полный барьер** памяти. Основа всех lock-free структур в BCL.

> [!tip] Архитектору
> Interlocked дешёв без конкуренции (~единицы ns), но **один горячий счётчик**, который инкрементируют все ядра, превращается в cache-line ping-pong (десятки–сотни ns). Для метрик под высокой нагрузкой — шардинг/per-thread счётчики (как это делают `System.Diagnostics.Metrics` и `ConcurrentDictionary.Count`).

## 1. Что это такое

| Метод | Семантика | x64 | ARM64 (LSE) |
|---|---|---|---|
| `Increment/Decrement/Add` | атомарно `+=`, вернуть **новое** значение | `lock xadd` | `ldaddal` |
| `Exchange` | записать, вернуть старое | `xchg` (неявный lock) | `swpal` |
| `CompareExchange(ref loc, value, comparand)` | если `loc == comparand` → записать; вернуть **старое** | `lock cmpxchg` | `casal` |
| `And/Or` (.NET 5) | атомарно `&=`/`|=`, вернуть старое | `lock and` или CAS-цикл | `ldclral`/`ldsetal` |
| `Read(ref long)` | атомарное чтение 64-bit на 32-bit платформе | обычный `mov` на x64 | — |
| `MemoryBarrier()` / `MemoryBarrierProcessWide()` | полный барьер / барьер во всех потоках процесса | см. [[05 — Threading and Concurrency/Topics/memory-barriers\|Memory Barriers]] | |

Типы: `int`, `long`, `uint`, `ulong` (.NET 5), `float`/`double` (`Exchange/CompareExchange`), `IntPtr/UIntPtr`, reference `T`. **.NET 9**: `Exchange/CompareExchange` для `byte/sbyte/short/ushort` и generic `T` без ограничения `class` (enum/примитивы) ⚠️ (проверь точную версию в API docs).

## 2. Зачем это нужно

- Счётчики, флаги «один раз» (`CompareExchange(ref _state, 1, 0) == 0`), lock-free publish (`Exchange` ссылки на immutable snapshot).
- Понимание: почему `count++` не атомарен (load → add → store), почему CAS-цикл может крутиться под конкуренцией, что такое ABA.

## 3. Как работает под капотом

- JIT распознаёт методы `Interlocked` как **intrinsics** и не делает вызова. На x64 префикс `lock` захватывает cache line в состоянии **Modified/Exclusive** (MESI) на время операции — других ядер это не останавливает, но конкурентные ядра ждут передачи линии.
- x64 `lock`-инструкции — полный барьер (сериализуют store buffer).
- **ARM64:** до ARMv8.1 — цикл LL/SC (`ldaxr`/`stlxr` + повтор при неуспехе) + `dmb`. С **LSE** (ARMv8.1) — одна инструкция (`ldaddal`, `casal`). **.NET 11** поднял baseline: на Windows ARM64 **LSE обязателен**, а ReadyToRun-код для Linux ARM64 собран с LSE (см. [.NET 11 runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)) — Interlocked в R2R-коде теперь сразу одна инструкция.
- **CAS-цикл** — универсальный шаблон для произвольной атомарной операции:
  ```csharp
  int seen, next;
  do { seen = Volatile.Read(ref _max); next = Math.Max(seen, value); }
  while (seen != next && Interlocked.CompareExchange(ref _max, next, seen) != seen);
  ```
- **ABA:** CAS проверяет значение, а не «историю». Для ссылок в .NET ABA почти не возникает, т.к. GC не переиспользует адрес живого объекта, на который у тебя есть ссылка; для индексов/int-состояний — возможно (решение: версия/счётчик в старших битах).
- **Атомарность** гарантирована только для выровненных ячеек ≤ pointer size и для методов Interlocked; `long` на 32-bit — только через `Interlocked`/`Volatile`.

## 4. История и сравнение платформ

- **.NET Framework 1.x–4.x:** `Increment/Decrement/Exchange/CompareExchange/Add/Read`.
- **.NET Core 2.0:** `MemoryBarrierProcessWide` (обёртка над `FlushProcessWriteBuffers`).
- **.NET 5:** `And/Or`, unsigned overloads.
- **.NET 8/9:** расширение типов (small ints, generic) ⚠️.
- **.NET 11:** ARM64 LSE baseline (Windows) / R2R target (Linux).
- Java: `AtomicInteger`, `LongAdder` (шардированный счётчик — в .NET встроенного аналога нет); C++ `std::atomic` с выбором memory order (в .NET Interlocked всегда seq-cst-подобный full fence).

## 5. Пример C# / IL

```csharp
// Потерянные инкременты vs Interlocked vs шардированный счётчик
int plain = 0, atomic = 0;
Parallel.For(0, 8, _ =>
{
    for (int i = 0; i < 1_000_000; i++) { plain++; Interlocked.Increment(ref atomic); }
});
Console.WriteLine($"plain={plain} atomic={atomic}");   // plain < 8_000_000

// Однократная инициализация без lock
sealed class Once
{
    private int _state;                         // 0 = не начато, 1 = захвачено
    public bool TryClaim() => Interlocked.CompareExchange(ref _state, 1, 0) == 0;
}

// Шардированный счётчик против contention
sealed class StripedCounter
{
    private readonly PaddedLong[] _cells = new PaddedLong[Environment.ProcessorCount];
    public void Increment() =>
        Interlocked.Increment(ref _cells[Thread.GetCurrentProcessorId() % _cells.Length].Value);
    public long Sum() { long s = 0; foreach (ref var c in _cells.AsSpan()) s += Volatile.Read(ref c.Value); return s; }
}
[System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Explicit, Size = 128)]
struct PaddedLong { [System.Runtime.InteropServices.FieldOffset(0)] public long Value; }
```

x64 asm (`DOTNET_JitDisasm="*Increment*"`, .NET 11, Tier1): `lock xadd dword ptr [rcx], eax` / `inc eax` — проверь сам; на ARM64 с LSE — `ldaddal`.

Ожидаемое наблюдение: `plain` теряет значительную долю инкрементов; `StripedCounter` в бенчмарке с 8 потоками в разы быстрее одного `Interlocked` счётчика (см. [[05 — Threading and Concurrency/Topics/false-sharing|False Sharing]] про padding).

## 6. Схема

```mermaid
sequenceDiagram
    participant C1 as Core 1
    participant L as Cache line (counter)
    participant C2 as Core 2
    C1->>L: lock xadd (line → Modified in C1)
    C2->>L: lock xadd (request line, wait)
    L-->>C2: line transferred (invalidate C1)
    C1->>L: lock xadd (request back …)
    Note over C1,C2: contention = ping-pong линии, ~десятки–сотни ns на операцию
```

## 7. Частые ошибки

- Комбинировать несколько Interlocked-операций и считать результат атомарным (`if (Interlocked.Read(ref a) > 0) Interlocked.Decrement(ref a)` — гонка между проверкой и действием). Нужен CAS-цикл или lock.
- Читать поле, обновляемое Interlocked, обычным чтением в цикле — JIT может закэшировать; используй `Volatile.Read`.
- Использовать возвращаемое значение неправильно (`Increment` → новое, `Exchange/CompareExchange/And/Or` → старое).
- Interlocked над полем `struct`, скопированного по значению (атомарно меняется копия).
- Глобальный горячий счётчик в hot path каждого запроса.

## 8. Применение в проектах

- **ASP.NET Core:** in-flight counters, «только один фоновой refresh» (`CompareExchange` флага), swap immutable конфигурации/кэша (`Interlocked.Exchange(ref _snapshot, newSnapshot)`) — читатели без lock.
- **Микросервисы:** собственные метрики — лучше `System.Diagnostics.Metrics` `Counter<T>` (агрегация внутри SDK) вместо ручных Interlocked-полей.
- **Umbraco:** кастомные кэши (например, словарь редиректов) — пересборка snapshot в фоне и атомарная подмена ссылки; запросы читают без блокировки.

## 9. Практическое задание

1. Запусти пример; BenchmarkDotNet: `Interlocked.Increment` 1 поток vs 8 потоков на один счётчик vs `StripedCounter`.
2. `DOTNET_JitDisasm="Increment"` + `DOTNET_JitStdOutFile=asm.txt` — найди `lock xadd`. Если есть ARM64 (Mac M-series, Raspberry Pi 4/5 с 64-bit OS, Windows ARM) — сравни.
3. Реализуй lock-free `AtomicMax` через CAS-цикл и проверь stress-тестом (8 потоков × 10M).
4. В SharpLab посмотри, во что превращается `Interlocked.CompareExchange<MyEnum>` на .NET 9+.

## 10. Senior/Lead вопросы

- Почему Interlocked — полный барьер и чем это дороже acquire/release?
- Что такое ABA и почему в .NET со ссылками оно редко?
- Как масштабировать счётчик, который инкрементируют все ядра?
- Что изменил LSE baseline в .NET 11 для ARM64?

## 11. Официальные источники

- [Interlocked class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.interlocked)
- [Memory model spec (Interlocked = full fence)](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- [.NET 11 runtime — minimum hardware (LSE)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/volatile|Volatile]] · [[05 — Threading and Concurrency/Topics/memory-barriers|Memory Barriers]] · [[05 — Threading and Concurrency/Topics/false-sharing|False Sharing]]
- [[Race condition]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Видел `lock xadd` в asm.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
