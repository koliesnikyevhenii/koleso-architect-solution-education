---
title: "Monitor"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Monitor

> [!summary] Коротко
> `Monitor` (и `lock (obj)` над ним) — reentrant mutual exclusion в пределах процесса, привязанный к **любому reference-объекту**. Неконкурентный захват — **thin lock** в object header (одна CAS); при конкуренции, `Wait/Pulse` или хэш-коде lock «раздувается» в **SyncBlock** с `AwareLock` (spin → kernel event). Даёт acquire/release-семантику (см. [[05 — Threading and Concurrency/Topics/net-memory-model|Memory Model]]). С .NET 9 для новых кодов предпочтителен [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]].

> [!tip] Архитектору
> `lock` — правильный выбор для коротких критических секций **без I/O и без await**. Метрика `dotnet.monitor.lock_contentions` (.NET 9 meter) / `monitor-lock-contention-count` — первая подсказка, что «общее состояние» стало узким местом и дизайн надо менять (шардинг, immutable snapshot, actor/Channel), а не lock оптимизировать.

## 1. Что это такое

- API: `Enter/Exit`, `TryEnter(timeout)`, `IsEntered`, `Wait/Pulse/PulseAll` (condition variable), `LockContentionCount`.
- Компилятор: `lock (x) { body }` →
  ```csharp
  bool taken = false;
  try { Monitor.Enter(x, ref taken); body } finally { if (taken) Monitor.Exit(x); }
  ```
  (с C# 4; если `x` имеет тип `System.Threading.Lock` — другой lowering, см. Lock.)
- Свойства: **reentrant** (поток может войти повторно, счётчик рекурсии), **thread-affine** (выйти может только владелец → нельзя `await` внутри, компилятор запрещает: CS1996), **не fair**, без таймаута по умолчанию.

## 2. Зачем это нужно

Защита инвариантов, затрагивающих несколько полей (кэш + счётчик, список + индекс). Понимание thin/fat lock объясняет: почему lock на `this`/`typeof(T)`/строке опасен, почему `GetHashCode` на объекте влияет на lock, откуда в dump SyncBlock'и (`!syncblk`) и почему конкурентный lock стоит микросекунды, а неконкурентный — наносекунды.

## 3. Как работает под капотом

Object header (8 байт перед MethodTable pointer на 64-bit, см. [[01 — CLR Architecture/Topics/object-header|Object Header]]) содержит 32-битное поле, которое может быть:
- **thin lock:** id managed-потока владельца + счётчик рекурсии (несколько бит);
- **hash code** (после `RuntimeHelpers.GetHashCode`);
- **индекс SyncBlock** (флаг `BIT_SBLK_IS_HASH_OR_SYNCBLKINDEX`).

Алгоритм `Monitor.Enter` (CoreCLR, `syncblk.cpp`/`ObjHeader::EnterObjMonitor` ⚠️ имена в новых версиях частично перенесены в managed код):
1. **Fast path:** header пуст → CAS записывает thread id. ~1 `lock cmpxchg`, наносекунды.
2. Тот же поток → инкремент рекурсии.
3. Занят другим → **spin** с экспоненциальным backoff (короткие секции часто освобождаются быстрее, чем стоит переход в ядро).
4. Не дождались, или нужен Wait/Pulse, или в header уже hash code → **inflation**: выделяется `SyncBlock` в таблице SyncBlock (нативная память, индекс в header), с `AwareLock` (владелец, рекурсия, waiter count, auto-reset event). Waiter блокируется в ядре (preemptive GC mode).
5. `Exit` при наличии waiters сигналит событие; пробуждённый поток снова конкурирует (не FIFO; возможна «barging»).
6. SyncBlock'и могут освобождаться GC, когда объект мёртв ⚠️.

`Wait/Pulse`: `Monitor.Wait` освобождает lock, ставит поток в очередь ожидания SyncBlock, ждёт `Pulse`, затем снова захватывает lock. Классическая condition variable: проверяй условие в `while`, не в `if`.

Семантика памяти: Enter = acquire, Exit = release (официальный memory model) — значит обычные поля внутри lock не нуждаются в `volatile`.

## 4. История и сравнение платформ

- **.NET Framework 1.0+:** тот же дизайн thin lock/SyncBlock; `lock` до C# 4 мог «потерять» Exit при ThreadAbort между Enter и try.
- **.NET Core:** без изменений семантики; abort удалён → `lockTaken` нужен в основном для асинхронных исключений вроде OOM ⚠️.
- **.NET 9:** появился `System.Threading.Lock`; `Monitor` остаётся для совместимости и `Wait/Pulse`. В NativeAOT Monitor реализован поверх managed lock ⚠️.
- **.NET 9 метрики:** `dotnet.monitor.lock_contentions`.
- Java `synchronized` — та же идея (biased/thin/fat locks; biased locking в Java удалён в JDK 15+).

## 5. Пример C# / IL

```csharp
// Thin vs fat lock и цена конкуренции.
var o = new object();

Console.WriteLine(Monitor.LockContentionCount);
lock (o) { }                       // thin lock, no contention

_ = o.GetHashCode();              // hash в header
lock (o) { }                       // header занят hash → inflation в SyncBlock

// Конкуренция: 8 потоков × короткая секция
long shared = 0;
Parallel.For(0, 8, _ =>
{
    for (int i = 0; i < 1_000_000; i++)
        lock (o) { shared++; }
});
Console.WriteLine($"shared={shared}, contention={Monitor.LockContentionCount}");
```

IL для `lock (o) {…}` (Release): `ldloc o; stloc tmp; ldc.i4.0; stloc taken; .try { ldloc tmp; ldloca taken; call Monitor::Enter(object, bool&); … leave } finally { ldloc taken; brfalse; ldloc tmp; call Monitor::Exit(object); endfinally }`. Проверь в SharpLab (C# → IL).

Ожидаемое наблюдение: `LockContentionCount` растёт только в Parallel-части; `dotnet-dump analyze` → `syncblk` покажет SyncBlock у `o`.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> Free: header = 0
    Free --> Thin: Enter (CAS thread id)
    Thin --> Thin: re-enter (recursion++)
    Thin --> Free: Exit
    Thin --> Spin: other thread Enter
    Spin --> Thin: owner exited in time
    Spin --> Fat: spin exhausted / Wait / hash present
    Free --> Fat: Enter when header holds hashcode
    Fat --> Fat: waiters block on event
    Fat --> [*]: object dead → SyncBlock reclaimed
```

## 7. Частые ошибки

- `lock (this)`, `lock (typeof(T))`, `lock ("key")` (интернированные строки общие для процесса!) — чужой код может взять тот же lock. Используй `private readonly object _gate = new();` или `Lock`.
- `lock` на value type → boxing, каждый раз новый объект, защиты нет (компилятор ругается для `lock`, но не для `Monitor.Enter(int)`).
- I/O, логирование, вызов колбэков/событий внутри lock → длинные секции, deadlock'и и [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]].
- `await` внутри lock невозможен — но «обходят» через `Monitor.Enter` + `await` → `SynchronizationLockException` на Exit с другого потока. Для async — [[05 — Threading and Concurrency/Topics/semaphoreslim|SemaphoreSlim]].
- `Monitor.Wait` в `if` вместо `while` (spurious wake-up, чужой Pulse).
- Вложенные lock'и в разном порядке → [[05 — Threading and Concurrency/Topics/deadlocks|deadlock]].

## 8. Применение в проектах

- **ASP.NET Core:** singleton-сервисы с изменяемым состоянием (in-memory cache, rate counters) — lock допустим для наносекундных секций; если `lock_contentions` растёт пропорционально RPS — переход на `ConcurrentDictionary`, шардинг или immutable snapshot + `Interlocked.Exchange`.
- **Микросервисы:** lock защищает только **один процесс**. Для инвариантов между репликами — БД (optimistic concurrency), distributed lock (Redis/Postgres advisory) — см. `[[Distributed Locks]]`.
- **Umbraco:** в кастомных кэшах/`IComponent` стараемся не держать lock во время вызовов `IContentService`/`IPublishedContentQuery`; Umbraco сам использует SQL distributed locks (`umbracoLock`) для записи контента между инстансами.

## 9. Практическое задание

1. Запусти пример; сними `dotnet-dump collect`, в `analyze` выполни `syncblk` и `dumpobj` на объекте — посмотри, есть ли SyncBlock.
2. BenchmarkDotNet: `lock` без конкуренции vs `Interlocked.Increment` vs `lock` при 2/4/8 потоках (`[ThreadingDiagnoser]` покажет `Lock Contentions`).
3. Посмотри x64 asm fast path: `DOTNET_JitDisasm="*Run*"` для метода с `lock` — увидишь вызов helper'а `Monitor.Enter`/`JIT_MonEnter` ⚠️ (имя helper'а зависит от версии; в .NET 9+ часть логики в managed `Monitor`).
4. Реализуй bounded buffer на `Monitor.Wait/PulseAll` и сравни с `Channel.CreateBounded`.

## 10. Senior/Lead вопросы

- Как хэш-код объекта влияет на lock?
- Почему `lock` даёт видимость изменений без `volatile`?
- Почему lock не fair и чем это грозит под нагрузкой (convoy)?
- Когда заменять lock на lock-free, а когда на изменение дизайна?

## 11. Официальные источники

- [BOTR — Threading (sync blocks)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/threading.md)
- [Monitor class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.monitor)
- [lock statement (C#)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/statements/lock)
- [Memory model spec](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]]
- [[Race condition]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить thin lock → SyncBlock.
- [ ] Увидел SyncBlock в dump.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
