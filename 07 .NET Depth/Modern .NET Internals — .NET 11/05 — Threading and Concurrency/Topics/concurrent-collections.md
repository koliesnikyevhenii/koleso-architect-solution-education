---
title: "Concurrent Collections"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Concurrent Collections

> [!summary] Коротко
> `System.Collections.Concurrent` — коллекции, у которых **каждая отдельная операция** потокобезопасна: `ConcurrentDictionary` (lock striping + lock-free чтение), `ConcurrentQueue` (lock-free сегменты-кольца), `ConcurrentStack` (CAS по связному списку), `ConcurrentBag` (per-thread списки + кража), `BlockingCollection` (legacy обёртка). Для read-mostly данных часто лучше **immutable snapshot** (`FrozenDictionary`, `ImmutableDictionary`). Когда они вообще нужны в API — [[Когда использовать конкаренси коллекции в апи]].

> [!tip] Архитектору
> Выбор коллекции — это выбор **модели записи**: много писателей с мелкими апдейтами → `ConcurrentDictionary`; редкие перестройки + огромное число чтений → frozen/immutable snapshot + `Interlocked.Exchange`; producer/consumer с backpressure → [[05 — Threading and Concurrency/Topics/system-threading-channels|Channels]], не `ConcurrentQueue` с polling'ом. И помни: in-memory коллекция — это состояние **одного пода**.

## 1. Что это такое

| Тип | Алгоритм | Особенности |
|---|---|---|
| `ConcurrentDictionary<K,V>` | массив buckets + **массив locks** (striping); чтение без lock | `GetOrAdd/AddOrUpdate` — фабрика вне lock, может вызваться несколько раз; `Count`/`ToArray` берут **все** locks |
| `ConcurrentQueue<T>` | связный список сегментов-кольцевых буферов, CAS по head/tail с sequence numbers | FIFO, lock-free, почти без аллокаций в steady state |
| `ConcurrentStack<T>` | Treiber stack (CAS на head) | аллокация узла на каждый Push |
| `ConcurrentBag<T>` | per-thread `WorkStealingQueue` + кража | эффективна, когда **тот же поток** и кладёт, и берёт; иначе медленнее очереди |
| `BlockingCollection<T>` | обёртка над `IProducerConsumerCollection` + `SemaphoreSlim` | синхронная блокировка; для async — Channels |
| `ImmutableDictionary` / `FrozenDictionary` (.NET 8) | persistent AVL-дерево / оптимизированная read-only таблица | snapshot-семантика, lock-free чтение по определению |

## 2. Зачем это нужно

- Shared-состояние singleton'ов (кэши, реестры, счётчики per key) без глобального lock.
- Понимание внутренностей объясняет: почему `Count` дорогой, почему фабрика `GetOrAdd` выполнилась дважды, почему `ConcurrentBag` «тормозит», почему перечисление не snapshot.

## 3. Как работает под капотом

**ConcurrentDictionary** (`ConcurrentDictionary.cs`):
- Внутреннее состояние — объект `Tables`: `VolatileNode[] _buckets`, `object[] _locks`, `int[] _countPerLock`. Узлы — неизменяемый ключ + `volatile` value + next.
- **Чтение (`TryGetValue`)**: `Volatile.Read` таблиц → хэш → bucket → проход по цепочке **без lock**. Корректно, т.к. узлы публикуются целиком, а значения — volatile.
- **Запись**: lock `_locks[bucketIndex % locks.Length]` — только своей «полосы». Число locks по умолчанию = `Environment.ProcessorCount` (concurrencyLevel) и может расти при resize (если `growLockArray`).
- **Resize**: берёт **все** locks, перестраивает таблицу, публикует новую `Tables`. Дорогой stop-the-world для писателей.
- **Count**: берёт все locks и суммирует `_countPerLock`. **IsEmpty** — тоже ⚠️ (в новых версиях оптимизирован проверкой без lock).
- **Enumeration**: не snapshot, без lock; может увидеть или не увидеть конкурентные изменения, но не бросает.
- `GetOrAdd(key, factory)`: TryGet → вызвать фабрику **вне lock** → TryAdd под lock; если другой поток успел — твоё значение выбрасывается. Отсюда паттерн `Lazy<T>`.
- **.NET 9:** `GetAlternateLookup<TAlternate>()` — поиск по `ReadOnlySpan<char>` для `string`-ключей без аллокации строки.

**ConcurrentQueue** (переписан в .NET Core 2.0):
- Сегмент = массив слотов `{ T Item; int SequenceNumber }` + `PaddedHeadAndTail` (head и tail в разных cache lines, см. [[05 — Threading and Concurrency/Topics/false-sharing|False Sharing]]).
- Enqueue: CAS на tail, запись item, `Volatile.Write` sequence number = «готово». Dequeue: CAS на head, ждёт sequence. Сегмент заполнен → новый сегмент удвоенного размера (до лимита).
- Сегмент «замораживается» при перечислении/`ToArray`, чтобы сохранить корректность снимка — тогда следующие Enqueue идут в новый сегмент.
- **.NET 11** reliability fix: `TryDequeue`/`TryPeek` больше не возвращают ложное «пусто», пока сегмент замораживается при росте (what's new .NET 11).

**ConcurrentBag**: каждый поток кладёт в свою локальную очередь (lock-free для владельца, как в [[05 — Threading and Concurrency/Topics/work-stealing|work stealing]]); `TryTake` сначала из своей, иначе крадёт у других с lock.

## 4. История и сравнение платформ

- **.NET Framework 1.x:** `Hashtable.Synchronized` — один lock на всё; compound-операции небезопасны.
- **4.0 (2010):** `System.Collections.Concurrent`.
- **.NET Core 2.0:** новый `ConcurrentQueue` (быстрее, меньше аллокаций), оптимизации `ConcurrentBag`.
- **.NET Core 3.0+/.NET 5:** `ConcurrentDictionary` без аллокаций на TryGetValue, `GetOrAdd(key, factory, arg)` без замыкания.
- **.NET 8:** `FrozenDictionary/FrozenSet`. **.NET 9:** alternate lookup. **.NET 11:** fix `ConcurrentQueue.TryDequeue`.
- Java: `ConcurrentHashMap` (с Java 8 — CAS по bucket + synchronized на голове цепочки, `computeIfAbsent` атомарен — **в отличие** от .NET `GetOrAdd`).

## 5. Пример C# / IL

```csharp
using System.Collections.Concurrent;
using System.Collections.Frozen;

// 1) GetOrAdd: фабрика может выполниться несколько раз
int factoryCalls = 0;
var cd = new ConcurrentDictionary<string, string>();
Parallel.For(0, 32, _ => cd.GetOrAdd("k", k => { Interlocked.Increment(ref factoryCalls); Thread.Sleep(10); return "v"; }));
Console.WriteLine($"factory calls = {factoryCalls}");    // часто > 1

// ✅ однократное создание
var lazy = new ConcurrentDictionary<string, Lazy<string>>();
string v = lazy.GetOrAdd("k", k => new Lazy<string>(() => "v", LazyThreadSafetyMode.ExecutionAndPublication)).Value;

// 2) Alternate lookup (.NET 9): ключ из span без аллокации строки
var counts = new ConcurrentDictionary<string, int>(StringComparer.Ordinal);
var alt = counts.GetAlternateLookup<ReadOnlySpan<char>>();
ReadOnlySpan<char> word = "hello world".AsSpan(0, 5);
alt.AddOrUpdate(word, 1, (_, c) => c + 1);              // ⚠️ проверь наличие AddOrUpdate у AlternateLookup

// 3) Read-mostly: frozen snapshot + атомарная подмена
FrozenDictionary<string, string> routes = new Dictionary<string, string> { ["/a"] = "A" }.ToFrozenDictionary();
void Reload(Dictionary<string, string> fresh) => Interlocked.Exchange(ref routes, fresh.ToFrozenDictionary());
```

Ожидаемое наблюдение: `factory calls` > 1 под конкуренцией. BenchmarkDotNet покажет: чтение из `FrozenDictionary` быстрее `ConcurrentDictionary`, а `Count` у `ConcurrentDictionary` на порядки дороже `TryGetValue`.

## 6. Схема

```mermaid
flowchart TB
    subgraph CD["ConcurrentDictionary Tables"]
        B["buckets[0..n] (VolatileNode chains)"]
        L["locks[0..k] — stripe = bucket % k"]
        CPL["countPerLock[k]"]
    end
    R["TryGetValue"] -->|"Volatile.Read tables → chain, NO lock"| B
    W["TryAdd / AddOrUpdate"] -->|"lock stripe"| L --> B
    RS["Resize / Count"] -->|"take ALL locks"| L
    subgraph Q["ConcurrentQueue"]
        S1["Segment ring (seq numbers)"] -->|"full → next segment ×2"| S2["Segment ring"]
        HT["PaddedHeadAndTail"]
    end
```

## 7. Частые ошибки

- Check-then-act поверх concurrent-методов (`ContainsKey` + `Add`, `TryGetValue` + `TryUpdate` без цикла) — см. [[05 — Threading and Concurrency/Topics/race-conditions|Race Conditions]].
- Побочные эффекты в фабрике `GetOrAdd`/`AddOrUpdate` (создание соединений, I/O) — выполнятся несколько раз.
- Частый `Count`/`IsEmpty`/`ToArray`/LINQ по `ConcurrentDictionary` в hot path — глобальная блокировка.
- `ConcurrentBag` как общая очередь producer→consumer между разными потоками — медленнее `ConcurrentQueue`.
- `ConcurrentQueue` + `while(true) { TryDequeue; Thread.Sleep }` вместо Channels.
- Неограниченный рост in-memory кэша на `ConcurrentDictionary` — нет eviction (используй `IMemoryCache`/`HybridCache` с лимитами).
- Мутабельные значения в словаре (`List<T>` как value) — потокобезопасен словарь, а не значение.

## 8. Применение в проектах

- **ASP.NET Core:** реестры (per-tenant конфигурация, compiled delegates, HttpClient per host) — `ConcurrentDictionary` + `Lazy`; read-mostly конфигурация — `FrozenDictionary` snapshot; кэш с TTL — `IMemoryCache`/`HybridCache` (.NET 9).
- **Микросервисы:** состояние в коллекции не переживает рестарт и не видно другим подам — для shared-состояния Redis/БД.
- **Umbraco:** кастомные кэши (редиректы, словари переводов, маппинги) — rebuild по `ContentCacheRefresher`-событиям и атомарная подмена frozen snapshot; учитывай load-balancing (каждый инстанс перестраивает свой кэш по cache refresher уведомлениям).

## 9. Практическое задание

1. Запусти пример `factory calls`; исправь через `Lazy`.
2. BenchmarkDotNet: `TryGetValue` для `Dictionary` (под lock), `ConcurrentDictionary`, `FrozenDictionary`, `ImmutableDictionary` при 1 и 8 читателях; отдельно `cd.Count`.
3. Сравни `ConcurrentQueue` vs `ConcurrentBag` vs `Channel.CreateUnbounded` для 4 producer / 4 consumer (разные потоки).
4. Открой `ConcurrentDictionary.cs` на source.dot.net, найди `TryGetValueInternal` и `AcquireAllLocks` — объясни, какие операции их вызывают.
5. Перечитай [[Когда использовать конкаренси коллекции в апи]] и сверь с выводами бенчмарков.

## 10. Senior/Lead вопросы

- Почему чтение `ConcurrentDictionary` безопасно без lock?
- Почему `GetOrAdd` не атомарен в смысле вызова фабрики (в отличие от Java `computeIfAbsent`)?
- Когда выбрать frozen snapshot вместо `ConcurrentDictionary`?
- Почему `ConcurrentBag` — плохой выбор для классической очереди?

## 11. Официальные источники

- [Thread-safe collections](https://learn.microsoft.com/en-us/dotnet/standard/collections/thread-safe/)
- [source.dot.net — ConcurrentDictionary.cs](https://source.dot.net/#System.Collections.Concurrent/System/Collections/Concurrent/ConcurrentDictionary.cs)
- [.NET 11 runtime — Reliability fixes (ConcurrentQueue)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- Toub — *Performance Improvements in .NET Core 2.0* (ConcurrentQueue/Bag), *.NET 8* (Frozen collections), *.NET 9* (alternate lookup)

## 12. Связанные заметки

- [[Когда использовать конкаренси коллекции в апи]] · [[Race condition]]
- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/system-threading-channels|Channels]] · [[05 — Threading and Concurrency/Topics/race-conditions|Race Conditions]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить striping, lock-free чтение и цену Count.
- [ ] Воспроизвёл множественный вызов фабрики.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу выбрать коллекцию под модель записи.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
