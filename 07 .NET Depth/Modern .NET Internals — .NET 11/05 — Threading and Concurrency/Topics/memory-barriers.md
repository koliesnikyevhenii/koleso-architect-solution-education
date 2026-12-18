---
title: "Memory Barriers"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Barriers

> [!summary] Коротко
> **Memory barrier (fence)** запрещает переупорядочивание обращений к памяти через себя — как **компилятору (JIT)**, так и **CPU** (store buffer, out-of-order, кэш-иерархия). В .NET: полный барьер — `Thread.MemoryBarrier()` и все `Interlocked.*`; половинчатые — acquire/release у [[05 — Threading and Concurrency/Topics/volatile|Volatile]] и lock; process-wide — `Interlocked.MemoryBarrierProcessWide()`. Lock'и, `Task`, `Channel` и concurrent collections ставят барьеры за тебя.

> [!tip] Архитектору
> Явный `Thread.MemoryBarrier()` в прикладном коде — почти всегда признак самописной lock-free конструкции, которую надо либо заменить стандартной, либо покрыть stress-тестами на ARM64 и задокументировать. Понимать барьеры нужно, чтобы **читать** код runtime/библиотек и ревьюить такие PR.

## 1. Что это такое

Типы переупорядочиваний (load→load, load→store, store→store, **store→load**). Барьеры:
- **Full fence** — запрещает все четыре; .NET: `Thread.MemoryBarrier`, `Interlocked.*`, `lock` (Enter = acquire, Exit = release; вместе ≈ полный порядок для секции).
- **Acquire** (load-load + load-store после) — `Volatile.Read`, `Monitor.Enter`.
- **Release** (load-store + store-store до) — `Volatile.Write`, `Monitor.Exit`.
- **Process-wide barrier** — заставляет все потоки процесса «выполнить» барьер (Windows `FlushProcessWriteBuffers`, Linux `membarrier()`). Позволяет сделать **асимметричную** синхронизацию: частая сторона без барьеров, редкая платит дорогой process-wide.
- **Compiler-only barrier** — запрет оптимизаций JIT без CPU-инструкции (volatile на x64 фактически такой).

## 2. Зачем это нужно

CPU выполняют инструкции не по порядку, а store buffer задерживает видимость записей для других ядер. На x64 (TSO) видимо только **store→load** переупорядочивание; на ARM64 — почти любое. JIT дополнительно переставляет, объединяет и выносит из циклов обращения. Барьеры — минимальный инструмент, чтобы получить гарантии порядка; знание их цены объясняет, почему `Interlocked` дороже обычного инкремента даже без конкуренции.

## 3. Как работает под капотом

| Операция .NET | x64 | ARM64 |
|---|---|---|
| `Thread.MemoryBarrier()` | `lock or dword ptr [rsp], 0` (дешевле `mfence`) ⚠️ | `dmb ish` |
| `Interlocked.*` | `lock`-инструкция (неявный full fence) | LSE `…al` инструкции (acquire+release) / LL/SC + `dmb` |
| `Volatile.Read` | `mov` (только запрет JIT) | `ldar` / `ldapr` (RCPC) |
| `Volatile.Write` | `mov` | `stlr` |
| `MemoryBarrierProcessWide` | `FlushProcessWriteBuffers` (IPI на все ядра) | Linux `membarrier(MEMBARRIER_CMD_PRIVATE_EXPEDITED)` или fallback ⚠️ |

Классический пример, где volatile недостаточно — **Dekker/Peterson** (store→load):
```
Thread A: flagA = 1; r1 = flagB;      Thread B: flagB = 1; r2 = flagA;
```
На x64 возможен результат `r1 == 0 && r2 == 0` (обе записи ещё в store buffer'ах). Лечится полным барьером между store и load на **обеих** сторонах.

Внутри runtime барьеры используются: GC write barrier (не путать! это «барьер» для card table, а не memory fence), `Lazy<T>`, `ConcurrentQueue` (Volatile/Interlocked на head/tail), публикация сегментов, suspension для GC (process-wide).

## 4. История и сравнение платформ

- **.NET Framework:** `Thread.MemoryBarrier`, `Thread.VolatileRead/Write` (реализованы через полный барьер — медленнее нужного).
- **.NET Framework 4.5:** `Volatile` class (точные acquire/release).
- **.NET Core 2.0:** `Interlocked.MemoryBarrierProcessWide`.
- **ARM64 в .NET Core 3.0/.NET 5+:** JIT научился эмитить `ldar/stlr` вместо `dmb`-сэндвичей ⚠️; .NET 11 — RCPC в R2R-target Windows ARM64 (`ldapr`).
- **C++11:** `std::atomic_thread_fence(memory_order_*)`; **Java:** `VarHandle.fullFence/acquireFence/releaseFence` (Java 9).

## 5. Пример C# / IL

```csharp
// Store-buffer litmus test (Dekker). Считаем «невозможные» исходы.
int x = 0, y = 0, r1 = 0, r2 = 0;
int bothZero = 0;
const int Iter = 2_000_000;
using var b = new Barrier(2);

var t1 = new Thread(() => {
    for (int i = 0; i < Iter; i++) {
        b.SignalAndWait();
        x = 1;
        // Thread.MemoryBarrier();   // ← раскомментируй
        r1 = y;
        b.SignalAndWait();
    }
});
var t2 = new Thread(() => {
    for (int i = 0; i < Iter; i++) {
        b.SignalAndWait();
        y = 1;
        // Thread.MemoryBarrier();
        r2 = x;
        b.SignalAndWait();
        if (r1 == 0 && r2 == 0) bothZero++;
        x = 0; y = 0;   // reset (упрощённо; на одном потоке после барьера)
    }
});
t1.Start(); t2.Start(); t1.Join(); t2.Join();
Console.WriteLine($"r1==0 && r2==0 observed {bothZero} times");
```

Ожидаемое наблюдение: без барьера на многоядерном x64 счётчик обычно **> 0** (store→load reordering, порядок частоты зависит от CPU); с `Thread.MemoryBarrier()` в обеих ветках — 0. `Barrier` сам ставит барьеры на границах итераций, но не между `x = 1` и `r1 = y`. Тест вероятностный — запусти несколько раз, запиши CPU.

## 6. Схема

```mermaid
flowchart LR
    subgraph Core1
        S1["store x=1"] --> SB1[("store buffer")]
        L1["load y"] --> C1[("L1 cache")]
    end
    subgraph Core2
        S2["store y=1"] --> SB2[("store buffer")]
        L2["load x"] --> C2[("L1 cache")]
    end
    SB1 -.->|"позже"| MEM[("coherent memory")]
    SB2 -.->|"позже"| MEM
    F["full fence: drain store buffer before load"] --> SB1
    F --> SB2
```

## 7. Частые ошибки

- Путать **GC write barrier** (card marking при записи ссылки) и memory barrier.
- Ставить `MemoryBarrier` «на удачу» — без формулировки, какое переупорядочивание запрещается, это шум с ценой.
- Ставить барьер только на одной стороне протокола — барьеры работают **парами** (release у писателя ↔ acquire у читателя).
- Тестировать lock-free код только на x64 (TSO скрывает ошибки load→load/store→store).
- Использовать `MemoryBarrierProcessWide` в hot path — это IPI на все ядра, микросекунды+.

## 8. Применение в проектах

- **ASP.NET Core / микросервисы:** прикладной код использует барьеры **неявно** через lock, `Interlocked`, `Task`/`await` (завершение задачи публикует результат), `Channel`, `ConcurrentDictionary`. Явные барьеры — только в инфраструктурных библиотеках.
- **ARM64-миграция:** для собственных lock-free кэшей/ring buffer'ов — stress-тесты на ARM64 CI-агентах.
- **Umbraco:** прикладных причин для явных барьеров нет; если в пакете встречается `Thread.MemoryBarrier` — кандидат на review.

## 9. Практическое задание

1. Запусти litmus-тест 5 раз без и с барьером; запиши CPU и количество «невозможных» исходов.
2. `DOTNET_JitDisasm="*<Main>*"` — найди `lock or` в asm после добавления `Thread.MemoryBarrier()`.
3. Найди в `ConcurrentQueueSegment.cs` (source.dot.net) все `Volatile.Read`/`Interlocked` и объясни для каждого, какой порядок он обеспечивает.
4. Прочти раздел о process-wide barrier в Memory-model.md и найди его использование в `System.Private.CoreLib` (поиск `MemoryBarrierProcessWide`).

## 10. Senior/Lead вопросы

- Какое переупорядочивание разрешено на x64 и почему этого достаточно для багов?
- Чем full fence отличается от acquire/release и где нужен именно full?
- Что такое асимметричная синхронизация через process-wide barrier?
- Почему ты почти никогда не должен писать барьеры в прикладном коде?

## 11. Официальные источники

- [Memory model spec](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- [Thread.MemoryBarrier](https://learn.microsoft.com/en-us/dotnet/api/system.threading.thread.memorybarrier), [Interlocked.MemoryBarrierProcessWide](https://learn.microsoft.com/en-us/dotnet/api/system.threading.interlocked.memorybarrierprocesswide)
- Intel SDM Vol. 3, *Memory Ordering*; ARM Architecture Reference Manual, *Barriers*

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/net-memory-model|.NET Memory Model]] · [[05 — Threading and Concurrency/Topics/volatile|Volatile]] · [[05 — Threading and Concurrency/Topics/interlocked|Interlocked]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл store→load reordering.
- [ ] Могу сопоставить .NET API с x64/ARM64 инструкциями.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
