---
title: "System.Threading.Channels"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# System.Threading.Channels

> [!summary] Коротко
> `Channel<T>` — async producer/consumer очередь: `Writer` (`WriteAsync`, `TryWrite`, `Complete`) и `Reader` (`ReadAsync`, `TryRead`, `WaitToReadAsync`, `ReadAllAsync`, `Completion`). Bounded-каналы дают **backpressure** (`FullMode`: Wait / DropOldest / DropNewest / DropWrite). Внутри — `lock` на маленьком объекте + `Deque<T>` + **переиспользуемые `IValueTaskSource`** ожидания → почти без аллокаций. Здесь — механика; прикладные конвейеры и backpressure — в [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07]].

> [!tip] Архитектору
> Channel — внутрипроцессная «очередь сообщений» и главный инструмент для: развязки запроса от фоновой работы (`BackgroundService` consumer), ограничения параллелизма, изоляции синхронных зависимостей на выделенных потоках. Bounded по умолчанию: unbounded канал — это отложенный OutOfMemory. При рестарте пода содержимое теряется — для гарантий нужен брокер/outbox.

## 1. Что это такое

- Фабрики: `Channel.CreateUnbounded<T>(UnboundedChannelOptions)`, `Channel.CreateBounded<T>(capacity | BoundedChannelOptions)`, **.NET 9:** `Channel.CreateUnboundedPrioritized<T>(...)` (с `IComparer<T>`).
- Опции: `SingleReader`, `SingleWriter` (подсказки для оптимизированных реализаций), `AllowSynchronousContinuations` (продолжения читателя могут выполниться внутри `TryWrite` писателя), `FullMode`, `itemDropped` callback при `Drop*` (.NET 6+ ⚠️ проверь версию).
- Завершение: `Writer.Complete(exception?)` → после вычитывания `ReadAllAsync` завершается, `Reader.Completion` завершается (или с ошибкой).
- `Reader.Count`/`CanCount`, `CanPeek`/`TryPeek` — зависят от реализации.

## 2. Зачем это нужно

Заменяет `BlockingCollection` (блокирующий, синхронный), `ConcurrentQueue` + polling, `BufferBlock` из Dataflow (тяжелее). Механика объясняет, почему Channels дешёвые (ValueTask + pooling), где могут быть ловушки (`AllowSynchronousContinuations`, один reader op за раз для `SingleReader`), и как работает backpressure без блокировки потоков.

## 3. Как работает под капотом

`BoundedChannel<T>` (упрощённо):
- Поля: `Deque<T> _items`, `Deque<BlockedReadAsyncOperation<T>> _blockedReaders`, `Deque<BlockedWriteAsyncOperation<T>> _blockedWriters`, `AsyncOperation<bool>? _waitingReadersTail`, `_bufferedCapacity`, `_doneWriting`, общий `SyncObj` для `lock`.
- **TryWrite:** `lock` → если есть ожидающий reader → снять его из очереди и **отдать item напрямую** (вне lock завершить операцию) → иначе положить в `_items`, если не превышена ёмкость → иначе по `FullMode`: `Wait` — вернуть false (а `WriteAsync` создаст `BlockedWriteAsyncOperation` и вернёт незавершённый `ValueTask`), `DropOldest/DropNewest` — удалить элемент из deque (и вызвать `itemDropped`), `DropWrite` — отбросить новый.
- **ReadAsync:** `lock` → есть item → вернуть синхронно завершённый `ValueTask<T>` (без аллокаций); освободилось место → разбудить блокированного writer'а. Иначе — **`AsyncOperation<T>`**, реализующий `IValueTaskSource<T>`; для `SingleReader` используется **один переиспользуемый** экземпляр (`_readerSingleton`) → zero-alloc в steady state, но **нельзя** иметь два конкурентных `ReadAsync`.
- Завершение операций идёт **вне lock**; по умолчанию continuations выполняются асинхронно (через пул), если не `AllowSynchronousContinuations`.
- `UnboundedChannel<T>` — на `ConcurrentQueue<T>` + lock для ожидающих читателей ⚠️; `SingleConsumerUnboundedChannel<T>` (Unbounded + `SingleReader`) — оптимизирован под одного потребителя на `SingleProducerSingleConsumerQueue` ⚠️.
- `ReadAllAsync` = `while (await WaitToReadAsync()) while (TryRead(out var x)) yield return x;` — пакетное вычитывание без лишних await.

## 4. История и сравнение платформ

- **2018:** NuGet `System.Threading.Channels` (для .NET Core 2.1 / .NET Standard).
- **.NET Core 3.0:** в shared framework; используется в Kestrel/SignalR внутри.
- **.NET 5/6:** `ReadAllAsync`, `itemDropped` ⚠️, оптимизации.
- **.NET 9:** `CreateUnboundedPrioritized`.
- **.NET 11:** изменений API в release notes не найдено ⚠️; библиотека собрана с Runtime Async (внутренние async-методы).
- Аналоги: Go channels (синтаксис + `select`; в .NET нет `select` — используется `WaitToReadAsync` + `Task.WhenAny`), Kotlin `Channel`, Java `BlockingQueue` (синхронная).

## 5. Пример C# / IL

```csharp
using System.Threading.Channels;

// Bounded канал: API принимает работу быстро, BackgroundService обрабатывает с N consumers
var channel = Channel.CreateBounded<Job>(new BoundedChannelOptions(capacity: 1000)
{
    FullMode = BoundedChannelFullMode.Wait,   // backpressure: WriteAsync ждёт
    SingleReader = false,
    SingleWriter = false,
});

// Producer (например, endpoint): не ждём бесконечно — fail fast → 429/503
async Task<bool> EnqueueAsync(Job job, CancellationToken ct)
{
    if (channel.Writer.TryWrite(job)) return true;                 // fast path, без await
    using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
    cts.CancelAfter(TimeSpan.FromMilliseconds(200));
    try { await channel.Writer.WriteAsync(job, cts.Token); return true; }
    catch (OperationCanceledException) when (!ct.IsCancellationRequested) { return false; } // очередь полна
}

// Consumers: 4 параллельных обработчика
var consumers = Enumerable.Range(0, 4).Select(async id =>
{
    await foreach (var job in channel.Reader.ReadAllAsync())
        await ProcessAsync(job);
}).ToArray();

// Graceful shutdown
channel.Writer.Complete();
await Task.WhenAll(consumers);

static Task ProcessAsync(Job j) => Task.Delay(10);
record Job(int Id);
```

Ожидаемое наблюдение: при скорости записи выше обработки `TryWrite` начинает возвращать false, `WriteAsync` ждёт, память ограничена ёмкостью; `[MemoryDiagnoser]` на `TryWrite`/`TryRead` — 0 B/op.

## 6. Схема

```mermaid
flowchart LR
    P1["Producer"] -->|"TryWrite / WriteAsync"| CH
    P2["Producer"] --> CH
    subgraph CH["BoundedChannel (lock SyncObj)"]
        I[("Deque items ≤ capacity")]
        BR[("blocked readers: AsyncOperation (pooled IValueTaskSource)")]
        BW[("blocked writers")]
    end
    CH -->|"item handed directly to waiting reader"| C1["Consumer 1"]
    CH --> C2["Consumer N"]
    CH -->|"full: Wait / DropOldest / DropNewest / DropWrite"| BP["Backpressure"]
    W["Writer.Complete()"] --> CMP["Reader.Completion"]
```

## 7. Частые ошибки

- **Unbounded** канал между быстрым producer'ом (HTTP) и медленным consumer'ом → рост памяти до OOM.
- `SingleReader = true`, но читают из нескольких задач → `InvalidOperationException`/порча (переиспользуемая операция).
- `AllowSynchronousContinuations = true` + тяжёлый consumer → `TryWrite` в запросе выполняет обработку inline, latency producer'а растёт.
- Забыть `Complete()` → `ReadAllAsync` висит вечно, shutdown зависает.
- Исключение в consumer'е убивает цикл `await foreach` → канал перестаёт вычитываться (обрабатывай per-item, логируй, перезапускай).
- Хранить в канале то, что требует гарантии доставки (заказы, платежи) — при рестарте всё потеряется; нужен брокер (RabbitMQ — `[[RabbitMQ — basic]]`) или outbox (`[[Transactional Outbox]]`).
- Проверять `Reader.Count` для принятия решений — значение устаревает.

## 8. Применение в проектах

- **ASP.NET Core:** паттерн «202 Accepted + фоновая обработка»: endpoint → `TryWrite` → `BackgroundService` с N consumers; при переполнении — 429/503 вместо роста latency. Изоляция синхронной библиотеки: канал + N **выделенных** потоков-consumers (`LongRunning`), чтобы не трогать пул ([[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]]).
- **Микросервисы:** буфер между consumer брокера и обработкой (prefetch + bounded channel), batch-запись в БД (`ReadAllAsync` + накопление пачки по размеру/времени).
- **Umbraco:** очередь фоновых задач по событиям публикации (переиндексация во внешний поиск, отправка webhooks) — handler только кладёт в канал, обработка в hosted service; на load-balanced сайте — только на SchedulingPublisher-сервере ⚠️.

## 9. Практическое задание

1. Запусти пример; BenchmarkDotNet (`[MemoryDiagnoser]`): `TryWrite+TryRead` для Bounded/Unbounded, `SingleReader` true/false; сравни с `BlockingCollection`.
2. Перегрузи канал (producer 10× быстрее) и сравни `FullMode`: `Wait` (latency producer'а), `DropOldest` (потери, `itemDropped`), unbounded (`dotnet-counters`: `dotnet.gc.heap.total_allocated`, working set).
3. Открой `BoundedChannel.cs` на source.dot.net и найди, где item передаётся ожидающему reader'у напрямую минуя deque.
4. Пройди практику [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07]] — конвейер из нескольких каналов.

## 10. Senior/Lead вопросы

- Почему Channels почти не аллоцируют? Что ограничивает `SingleReader`?
- Чем bounded channel отличается от `SemaphoreSlim`-throttling?
- Какой `FullMode` выбрать для телеметрии, для заказов, для UI-событий?
- Когда in-process канал достаточен, а когда нужен брокер?

## 11. Официальные источники

- [Channels — learn.microsoft.com](https://learn.microsoft.com/en-us/dotnet/core/extensions/channels)
- Stephen Toub — *An Introduction to System.Threading.Channels* (devblogs, 2019)
- [source.dot.net — BoundedChannel.cs](https://source.dot.net/#System.Threading.Channels/System/Threading/Channels/BoundedChannel.cs)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[High-Performance Data Processing в .NET — курс/07 — Конвейеры, параллелизм и backpressure|HPDP 07 — Конвейеры, параллелизм и backpressure]]
- [[05 — Threading and Concurrency/Topics/concurrent-collections|Concurrent Collections]] · [[05 — Threading and Concurrency/Topics/semaphoreslim|SemaphoreSlim]]
- [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить устройство BoundedChannel.
- [ ] Измерил аллокации и поведение FullMode.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
