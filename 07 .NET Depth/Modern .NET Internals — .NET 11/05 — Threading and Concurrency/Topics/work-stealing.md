---
title: "Work Stealing"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Work Stealing

> [!summary] Коротко
> Каждый worker пула имеет **локальную deque** (`WorkStealingQueue`). Владелец кладёт и берёт с хвоста (**LIFO**, почти без синхронизации), простаивающие потоки **крадут** с головы (**FIFO**, под lock). Это даёт cache locality и масштабируемость без единой горячей очереди, но платит справедливостью. Часть [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]].

> [!tip] Архитектору
> Важно при fan-out внутри запроса (много `Task.Run`/continuations) и при «почему старые запросы ждут дольше новых»: LIFO локальных очередей может отодвигать старую работу. Для справедливости — `PreferFairness`, отдельные очереди (Channels) или ограничение fan-out.

## 1. Что это такое

Алгоритм балансировки, предложенный для Cilk (Blumofe & Leiserson, 1999) и развитый в Chase–Lev deque (2005). В .NET используется с .NET Framework 4.0 (TPL). Контракт API ничего не говорит о work stealing — это implementation detail `ThreadPoolWorkQueue`.

Что попадает в локальную очередь:
- `Task.Run`/`Task.Factory.StartNew` **с потока пула** (без `PreferFairness`);
- продолжения `await`, запланированные с потока пула;
- `ThreadPool.UnsafeQueueUserWorkItem(item, preferLocal: true)`.

Что идёт в глобальную: работа извне пула (Kestrel I/O, таймеры, main thread), `PreferFairness`, `QueueUserWorkItem` по умолчанию (`preferLocal:false`).

## 2. Зачем это нужно

- **Нет единой точки конкуренции:** при одной общей очереди все ядра бьются за её head/tail (cache-line ping-pong, см. [[05 — Threading and Concurrency/Topics/false-sharing|False Sharing]]).
- **Locality:** только что созданная подзадача работает с теми же данными, что и родитель — они ещё в L1/L2 того же ядра. LIFO = «самое свежее и горячее первым».
- **Divide-and-conquer:** рекурсивный parallel sort/`Parallel.For` естественно балансируется: вор берёт самую **старую** (= самую крупную) задачу из головы.

## 3. Как работает под капотом

Структура (упрощённо, по `ThreadPoolWorkQueue.WorkStealingQueue`):
- `object[] m_array` (начальный размер 32, растёт удвоением), `m_mask`, `volatile int m_headIndex`, `volatile int m_tailIndex`, lock для воров/роста.
- **LocalPush (owner):** пишет в `m_array[tail & mask]`, затем `m_tailIndex = tail + 1` (volatile write — публикация). Lock берётся только при заполнении массива (рост) или переполнении индексов.
- **LocalPop (owner):** уменьшает tail, затем `Interlocked.Exchange`/барьер и проверяет head. Если между head и tail ≥ 1 элемент свободно — забирает без lock. Если остался последний элемент (конфликт с вором) — берёт lock.
- **TrySteal (thief):** берёт lock (с таймаутом/`TryEnter`, чтобы не застревать), инкрементирует head, проверяет, что head < tail, иначе откатывает.
- **Поиск жертвы:** в `Dispatch` после своей очереди и глобальной поток обходит массив всех локальных очередей, начиная со **случайного** индекса — чтобы воры не толпились у одной жертвы.
- **Выход потока:** при завершении потока его локальная очередь «сливается»/остаётся доступной для кражи — работа не теряется.
- **Inlining:** если поток ждёт Task (`Wait`), который лежит в **его** локальной очереди и ещё не начат, `TaskScheduler.TryExecuteTaskInline` может выполнить его прямо на этом потоке — «вынуть» из deque (`LocalFindAndPop`). Это снижает риск самоблокировки при `Wait` на дочерних задачах.

Почему корректно без lock на быстром пути — классический аргумент Chase–Lev: owner и thief конкурируют только за **последний** элемент, а этот случай разрешается через полный барьер + lock. Порядок записей держится на volatile/Interlocked (см. [[05 — Threading and Concurrency/Topics/net-memory-model|.NET Memory Model]]).

## 4. История и сравнение платформ

- **.NET Framework 4.0:** TPL принёс work-stealing в CLR thread pool (для Task); старый `QueueUserWorkItem` шёл в глобальную очередь.
- **.NET Core 3.0:** `ThreadPool.UnsafeQueueUserWorkItem(IThreadPoolWorkItem, bool preferLocal)` — явный выбор очереди без аллокации делегата.
- **.NET 6+:** та же структура внутри managed portable pool.
- **Java ForkJoinPool**, **Go scheduler** (local run queue на P + steal half), **Tokio** (Rust) — та же идея; Go крадёт половину очереди, .NET — по одному элементу ⚠️.

## 5. Пример C# / IL

```csharp
// Fan-out внутри работы пула: локальные очереди + кражи.
// Наблюдаем: какой поток выполнил подзадачи и в каком порядке.
var order = new System.Collections.Concurrent.ConcurrentQueue<(int id, int thread)>();

await Task.Run(() =>
{
    int parent = Environment.CurrentManagedThreadId;
    var children = new Task[16];
    for (int i = 0; i < children.Length; i++)
    {
        int id = i;
        children[i] = Task.Run(() =>
        {
            Thread.SpinWait(200_000);          // немного CPU-работы
            order.Enqueue((id, Environment.CurrentManagedThreadId));
        });
    }
    Task.WaitAll(children);                    // может инлайнить детей на parent-потоке
    Console.WriteLine($"parent thread = {parent}");
});

foreach (var (id, t) in order) Console.Write($"{id}@{t} ");
// Варианты для сравнения:
// 1) TaskCreationOptions.PreferFairness через Task.Factory.StartNew → глобальная очередь (FIFO)
// 2) запуск с main thread (не из пула) → все дети в глобальной очереди
```

Ожидаемое наблюдение: часть детей выполняется на parent-потоке в порядке убывания id (LIFO + inlining из `WaitAll`), часть — на других потоках в возрастающем порядке (кражи с головы). С `PreferFairness` порядок ближе к возрастающему. Результат недетерминирован — запусти 10 раз.

## 6. Схема

```mermaid
flowchart LR
    subgraph W1["Worker 1 deque"]
        direction LR
        H1["head (oldest)"] --- A["t0"] --- B["t1"] --- C["t2"] --- T1["tail (newest)"]
    end
    O["Owner W1"] -->|"push/pop tail · LIFO · no lock"| T1
    S["Thief W2 (idle)"] -->|"steal head · FIFO · lock"| H1
    S2["Thief W3"] -->|"random victim order"| H1
```

## 7. Частые ошибки

- Ожидать FIFO-порядок от `Task.Run` в цикле — порядка нет.
- Делать огромный fan-out (`Task.Run` на каждый из 10 000 элементов) в запросе: локальная очередь одного потока раздувается, остальные запросы ждут; лучше `Parallel.ForEachAsync` с `MaxDegreeOfParallelism` или батчи.
- Считать, что `Task.Wait` на дочерней задаче всегда безопасен из-за inlining: inlining возможен, только если задача ещё не начата и лежит в локальной очереди текущего потока.
- Использовать `PreferFairness` везде: глобальная очередь — общая точка конкуренции.

## 8. Применение в проектах

- **ASP.NET Core:** продолжения запроса обычно попадают в локальную очередь потока, который завершил I/O, — хорошо для locality. Но CPU-тяжёлый fan-out внутри запроса конкурирует с другими запросами за те же workers; ограничивай параллелизм.
- **Микросервисы / batch:** обработчик сообщений, который `Task.Run`-ит под-работы, получает перекос: «старые» сообщения дольше ждут. Для очередей с требованием справедливости используй Channels с явными consumer'ами ([[05 — Threading and Concurrency/Topics/system-threading-channels|Channels]]).
- **Umbraco:** массовые операции (импорт, пересчёт кэша) с `Parallel.ForEach` в фоне конкурируют с фронтом за пул — ограничивай `MaxDegreeOfParallelism` (например, `ProcessorCount / 2`).

## 9. Практическое задание

1. Запусти пример 10 раз в Release, запиши долю детей, выполненных на parent-потоке.
2. Замени `Task.Run` на `Task.Factory.StartNew(..., TaskCreationOptions.PreferFairness)` и сравни порядок.
3. Открой `ThreadPoolWorkQueue.cs` на source.dot.net, найди `LocalPush`, `LocalPop`, `TrySteal`, отметь, где берётся lock и где стоят `Interlocked`/`Volatile`.
4. BenchmarkDotNet: 1000 мелких Task из потока пула vs с `PreferFairness` — сравни throughput ([[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet]]).

## 10. Senior/Lead вопросы

- Почему owner — LIFO, а вор — FIFO? Что было бы при обратном выборе?
- Где в work-stealing deque нужна синхронизация и почему только там?
- Как work stealing влияет на справедливость обслуживания запросов?
- Когда стоит обходить локальные очереди осознанно?

## 11. Официальные источники

- [source.dot.net — ThreadPoolWorkQueue.cs (WorkStealingQueue)](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/ThreadPoolWorkQueue.cs)
- [Task Scheduler — learn.microsoft.com (local queues, work stealing)](https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/task-schedulers)
- Chase, Lev — *Dynamic Circular Work-Stealing Deque* (SPAA 2005)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] · [[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил порядок выполнения экспериментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
