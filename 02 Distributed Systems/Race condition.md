#csharp #backend #concurrency #dotnet #umbraco 
# Race Condition

## Что это?

**Race condition** (состояние гонки) — ситуация в многопоточном/многопроцессном коде, когда результат выполнения зависит от **порядка и времени** выполнения потоков. Итог становится непредсказуемым, потому что несколько потоков обращаются к общему ресурсу одновременно без должной синхронизации.

> Классическая аналогия: два человека одновременно снимают деньги с одного счёта через разные банкоматы.

---

## Почему это опасно?

- Баг **не воспроизводится стабильно** — зависит от нагрузки, планировщика ОС, железа
- Сложно поймать в дебаггере (сам факт паузы меняет тайминг)
- Может проявляться только в **production** под реальной нагрузкой
- Последствия: порча данных, deadlock, некорректные бизнес-операции

---

## Пример в C#

### ❌ Проблемный код

```csharp
public class Counter
{
    private int _count = 0;

    public void Increment() => _count++; // NOT thread-safe!

    public int Value => _count;
}

// Запускаем 1000 потоков
var counter = new Counter();
var tasks = Enumerable.Range(0, 1000)
    .Select(_ => Task.Run(() => counter.Increment()));

await Task.WhenAll(tasks);

Console.WriteLine(counter.Value); // Ожидаем 1000, получаем < 1000
```

Проблема: `_count++` — это три операции (`READ → MODIFY → WRITE`), и потоки могут перекрываться между ними.

### ✅ Решения

#### 1. `Interlocked` — самый быстрый способ для примитивов

```csharp
public class Counter
{
    private int _count = 0;

    public void Increment() => Interlocked.Increment(ref _count);

    public int Value => _count;
}
```

#### 2. `lock` — для критической секции

```csharp
private readonly object _lock = new();

public void Increment()
{
    lock (_lock)
    {
        _count++;
    }
}
```

#### 3. `SemaphoreSlim` — для async/await кода

```csharp
private readonly SemaphoreSlim _semaphore = new(1, 1);

public async Task IncrementAsync()
{
    await _semaphore.WaitAsync();
    try
    {
        _count++;
    }
    finally
    {
        _semaphore.Release();
    }
}
```

#### 4. Immutable state + `Interlocked.CompareExchange`

CAS (Compare-And-Swap) имеет смысл, когда **новое значение вычисляется из текущего**: прочитали → посчитали → атомарно записали, *только если* значение никто не успел поменять; иначе — повторить с новым снимком.

```csharp
// Lock-free через CAS: атомарно "увеличить, но не больше max"
private int _count = 0;

public bool TryIncrement(int max)
{
    while (true)
    {
        int current = Volatile.Read(ref _count);   // 1. снимок
        if (current >= max) return false;          // 2. бизнес-правило на снимке
        int next = current + 1;                    // 3. новое значение из снимка

        // 4. записать next, только если _count всё ещё == current
        if (Interlocked.CompareExchange(ref _count, next, current) == current)
            return true;
        // кто-то успел изменить _count → цикл повторяется с новым снимком
    }
}
```

Тот же приём для ссылочных типов — **immutable state + атомарная замена ссылки**:

```csharp
private ImmutableList<string> _items = ImmutableList<string>.Empty;

public void Add(string item)
{
    while (true)
    {
        var current = Volatile.Read(ref _items);
        var next = current.Add(item);              // новый объект, старый не мутируется
        if (Interlocked.CompareExchange(ref _items, next, current) == current)
            return;
    }
}

// То же самое, готовым хелпером:
// ImmutableInterlocked.Update(ref _items, list => list.Add(item));
```

> [!warning] Чем был плох «CAS ради записи»
> Цикл вида `do { original = _state; } while (CompareExchange(ref _state, newValue, original) != original)` просто записывает `newValue` — это эквивалент `Interlocked.Exchange(ref _state, newValue)` (или даже `Volatile.Write`). CAS-цикл нужен только когда `newValue` **зависит** от `original`. Под высокой конкуренцией CAS-цикл крутится долго (contention) — тогда `lock` бывает быстрее.

---

## В контексте Umbraco / веб-приложений

Race condition особенно актуальна в следующих сценариях:

|Сценарий|Риск|
|---|---|
|Кэш (MemoryCache / Umbraco RuntimeCache)|Двойная инициализация / запись|
|Счётчики просмотров, лайков|Потеря инкрементов|
|Создание уникальных записей (slug, order number)|Дубликаты в БД|
|Фоновые задачи (IBackgroundTask в Umbraco 13+)|Параллельный запуск одной задачи|
|Обработка вебхуков / очередей|Двойная обработка одного события|

### Пример: двойная запись в Umbraco ContentService

```csharp
// ❌ Плохо: два параллельных запроса могут создать дубль
public IContent GetOrCreatePage(string name)
{
    var existing = _contentService.GetByLevel(1)
        .FirstOrDefault(x => x.Name == name);

    if (existing == null)
    {
        // Оба потока прошли эту проверку одновременно!
        var page = _contentService.Create(name, -1, "page");
        _contentService.SaveAndPublish(page);
        return page;
    }

    return existing;
}

// ✅ Вариант 1 (простой и ограниченный): striped locks —
// фиксированный массив семафоров, ключ → индекс по хешу.
// Память не растёт, удалять ничего не нужно; цена — редкие "ложные" ожидания
// между разными ключами с одинаковым индексом.
private static readonly SemaphoreSlim[] _stripes =
    Enumerable.Range(0, 64).Select(_ => new SemaphoreSlim(1, 1)).ToArray();

private static SemaphoreSlim StripeFor(string key) =>
    _stripes[(StringComparer.Ordinal.GetHashCode(key) & int.MaxValue) % _stripes.Length];

public async Task<IContent> GetOrCreatePageAsync(string name, CancellationToken ct = default)
{
    var sem = StripeFor(name);
    await sem.WaitAsync(ct);
    try
    {
        var existing = _contentService.GetByLevel(1)
            .FirstOrDefault(x => x.Name == name);

        if (existing != null) return existing;

        var page = _contentService.Create(name, -1, "page");
        _contentService.SaveAndPublish(page);
        return page;
    }
    finally
    {
        sem.Release();
    }
}
```

> [!warning] Почему не `ConcurrentDictionary<string, SemaphoreSlim>` «как есть»
> Наивный `_locks.GetOrAdd(name, _ => new SemaphoreSlim(1, 1))` без удаления — **утечка памяти**: на каждый новый ключ (имя, id, email) в статическом словаре навсегда остаётся семафор. Удалять «после Release» тоже нельзя наивно: между `Release` и `TryRemove` другой поток мог уже взять тот же семафор, а третий — создать новый → два потока в «одной» критической секции. Если нужен именно per-key lock, используйте **счётчик ссылок** под общим lock (удалять запись, когда refCount == 0) или готовую библиотеку — например `AsyncKeyedLock` (NuGet), которая делает ровно это. Striped locks выше — самый простой корректный вариант.

```csharp
// ✅ Вариант 2: per-key lock со счётчиком ссылок (запись удаляется, когда никто не ждёт)
public sealed class KeyedAsyncLock
{
    private sealed class Entry { public readonly SemaphoreSlim Sem = new(1, 1); public int RefCount; }
    private readonly Dictionary<string, Entry> _entries = new();

    public async Task<IDisposable> LockAsync(string key, CancellationToken ct = default)
    {
        Entry entry;
        lock (_entries)
        {
            if (!_entries.TryGetValue(key, out entry!))
                _entries[key] = entry = new Entry();
            entry.RefCount++;
        }
        try { await entry.Sem.WaitAsync(ct); }
        catch { Release(key, entry, semaphoreHeld: false); throw; }
        return new Releaser(this, key, entry);
    }

    private void Release(string key, Entry entry, bool semaphoreHeld)
    {
        lock (_entries)
        {
            if (semaphoreHeld) entry.Sem.Release();
            if (--entry.RefCount == 0) _entries.Remove(key);
        }
    }

    private sealed class Releaser(KeyedAsyncLock owner, string key, Entry entry) : IDisposable
    {
        private int _disposed;
        public void Dispose()
        {
            if (Interlocked.Exchange(ref _disposed, 1) == 0)
                owner.Release(key, entry, semaphoreHeld: true);
        }
    }
}

// использование
// using (await _keyedLock.LockAsync($"page:{name}")) { ... }
```

> [!note] Это защищает только **один процесс**
> Любой in-process lock (striped, keyed, `lock`) бесполезен, если приложение запущено в 2+ инстансах (load balancer, Umbraco на нескольких серверах). Тогда — уникальный индекс в БД (самая надёжная защита от дублей) или distributed lock (ниже).

---

## Distributed Race Condition (многосерверная среда)

В облачных / load-balanced средах `lock` и `Interlocked` **не помогают** — нужны распределённые блокировки:

- **Redis** — `RedLock` алгоритм (`StackExchange.Redis` + `RedLock.net`)
- **SQL** — `sp_getapplock` или `SELECT ... WITH (UPDLOCK, HOLDLOCK)`
- **Azure Blob Storage** — Lease-механизм
- **Azure Service Bus** — peek-lock + sessions (одна сессия обрабатывается одним consumer'ом). ⚠️ Доставка при этом **at-least-once**, а не «однократная»: lock сообщения может истечь, и сообщение придёт повторно → обработчик должен быть идемпотентным ([[Idempotency]])

```csharp
// Redis distributed lock (RedLock.net)
using var redLock = await _redlockFactory.CreateLockAsync(
    resource: $"create-page:{name}",
    expiryTime: TimeSpan.FromSeconds(10));

if (redLock.IsAcquired)
{
    // критическая секция
}
```

> [!warning] Redlock — не гарантия взаимного исключения (критика Kleppmann)
> Martin Kleppmann в статье [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) показал, что lock с TTL (Redlock и любой lease) **может истечь, пока владелец ещё работает**: GC-пауза, page fault, сетевая задержка, скачок часов на Redis-узле. Процесс A «думает», что держит lock, lock уже выдан процессу B → оба пишут в ресурс. Redlock к тому же опирается на допущения о времени (ограниченные задержки и дрейф часов), которые в реальных системах не гарантированы.
> - Если lock нужен ради **эффективности** (не делать работу дважды, дубль не катастрофа) — Redis-lock (даже на одном узле) подходит.
> - Если lock нужен ради **корректности** (деньги, уникальность) — нужен **fencing token**: монотонно растущий номер, который выдаётся вместе с lock и проверяется **самим ресурсом** (БД/хранилищем) при каждой записи. Запись с токеном меньше последнего принятого отклоняется — «опоздавший» владелец больше ничего не испортит.
> - Альтернативы с честными гарантиями: lock/транзакция в самой БД (`sp_getapplock`, `pg_advisory_xact_lock`, `SELECT ... FOR UPDATE`), уникальный constraint, ZooKeeper/etcd (у них есть монотонные версии — готовые fencing tokens).
>
> Подробно: [[Distributed Locks]].

```csharp
// Fencing token: ресурс сам отклоняет запись от "устаревшего" владельца lock
// token — монотонный номер, выданный вместе с lock (например, INCR в Redis / версия в etcd)
var rows = await db.Database.ExecuteSqlInterpolatedAsync($"""
    UPDATE Pages
    SET    Title = {title}, LastFencingToken = {token}
    WHERE  Id = {pageId} AND LastFencingToken < {token}
    """);

if (rows == 0)
    throw new InvalidOperationException("Lock потерян: более новый владелец уже записал данные");
```

---

## Как обнаружить?

- **Stress testing**: параллельные запросы (k6, NBomber, Parallel.For в тестах)
- **Thread Sanitizer** (для нативного кода)
- **Анализаторы**: Roslyn analyzers, `Microsoft.CodeAnalysis.BannedApiAnalyzers`
- **Логирование** с `Thread.CurrentThread.ManagedThreadId`
- **Chaos Engineering**: искусственные задержки в критических секциях

---

## Паттерны для защиты

| Паттерн                        | Когда использовать                       |
| ------------------------------ | ---------------------------------------- |
| `Interlocked`                  | Счётчики, флаги — примитивные типы       |
| `lock`                         | Короткие синхронные критические секции   |
| `SemaphoreSlim`                | Async критические секции                 |
| `ReaderWriterLockSlim`         | Много читателей, мало писателей          |
| `ConcurrentDictionary / Queue` | Коллекции без явных блокировок           |
| `Channel<T>`                   | Producer-consumer, пайплайны             |
| `Immutable state`              | Функциональный подход, исключает мутацию |
| Distributed lock               | Несколько серверов / процессов           |

---

## Связанные понятия

- Deadlock
- Livelock
- Thread Safety
- Mutex vs Semaphore
- Optimistic vs Pessimistic Locking
- Actor Model
- CQRS

---

## Ссылки

- [Microsoft Docs — Thread Safety](https://learn.microsoft.com/en-us/dotnet/standard/thread-safety)
- [Stephen Cleary — Concurrency in C#](https://stephencleary.com/book/)
- [RedLock.net](https://github.com/samcook/RedLock.net)
- [Martin Kleppmann — How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
- [AsyncKeyedLock](https://github.com/MarkCiliaVincenti/AsyncKeyedLock) — per-key async lock с очисткой
- [[Distributed Locks]]

---

_Tags: #concurrency #threading #dotnet #backend #umbraco #distributed-systems_