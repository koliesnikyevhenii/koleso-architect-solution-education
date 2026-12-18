---
title: "IAsyncEnumerable<T>"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# IAsyncEnumerable<T>

> [!summary] Коротко
> `IAsyncEnumerable<T>` (C# 8 / .NET Core 3.0) — pull-based асинхронный поток: потребитель вызывает `MoveNextAsync()` → `ValueTask<bool>`, производитель отдаёт элементы по мере готовности. `async`-итератор с `yield return` компилируется в **один** объект, который одновременно enumerable, enumerator, state machine и `IValueTaskSource<bool>` — поэтому шаги итерации почти не аллоцируют. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

```csharp
public interface IAsyncEnumerable<out T> { IAsyncEnumerator<T> GetAsyncEnumerator(CancellationToken ct = default); }
public interface IAsyncEnumerator<out T> : IAsyncDisposable { T Current { get; } ValueTask<bool> MoveNextAsync(); }
```

Языковые конструкции: `await foreach`, `async IAsyncEnumerable<T> M(...) { yield return ...; }`, `[EnumeratorCancellation] CancellationToken ct`, `.WithCancellation(ct)`, `.ConfigureAwait(false)`.

LINQ: пакет `System.Linq.Async` (community) → в **.NET 10** `System.Linq.AsyncEnumerable` вошёл в BCL (⚠️ проверь конфликт имён при апгрейде со старым пакетом).

## 2. Зачем это нужно

- Стриминг без буферизации: строки из БД (`EF Core AsAsyncEnumerable`), страницы внешнего API, сообщения из `Channel<T>` (`ReadAllAsync`), gRPC server streaming.
- **Backpressure естественно**: производитель продвигается только когда потребитель вызвал `MoveNextAsync`.
- ASP.NET Core (System.Text.Json с .NET 6) сериализует `IAsyncEnumerable<T>` в JSON-массив по мере поступления, не держа всё в памяти.

## 3. Как работает под капотом

Для `async IAsyncEnumerable<int> Gen()` Roslyn генерирует класс `<Gen>d__0`:
- реализует `IAsyncEnumerable<int>`, `IAsyncEnumerator<int>`, `IAsyncDisposable`, `IValueTaskSource<bool>`, `IValueTaskSource`, `IAsyncStateMachine`;
- поля: `<>1__state`, `<>t__builder` (`AsyncIteratorMethodBuilder`), `<>v__promiseOfValueOrEnd` (`ManualResetValueTaskSourceCore<bool>`), `<>2__current`, `<>w__disposeMode`, параметры + hoisted locals ⚠️ имена;
- `GetAsyncEnumerator`: если вызван впервые на том же потоке, что создал объект, — **возвращает себя** (как синхронные итераторы), иначе — клон.
- `MoveNextAsync()`: `Reset` promise → `builder.MoveNext(ref this)` → если дошли до `yield return` синхронно — `new ValueTask<bool>(true)` без аллокации; если встретился незавершённый `await` — `new ValueTask<bool>(this, version)` — объект сам является источником.
- `yield return x`: `<>2__current = x`, `promise.SetResult(true)`, приостановка (без await).
- `DisposeAsync`: выставляет `disposeMode`, прогоняет `finally`-блоки до конца (асинхронно, если там await).
- Отмена: токен из `GetAsyncEnumerator(ct)` и параметр с `[EnumeratorCancellation]` объединяются в linked CTS.

## 4. История и сравнение платформ

- **.NET Core 3.0 / C# 8:** интерфейсы, async iterators, `await foreach`, `IAsyncDisposable`.
- **.NET 5–6:** `Channel.Reader.ReadAllAsync`, STJ стриминговая сериализация (ASP.NET Core 6).
- **.NET 10:** `System.Linq.AsyncEnumerable` в BCL.
- **.NET Framework:** через пакет `Microsoft.Bcl.AsyncInterfaces`, C# 8+ с ограничениями.
- **.NET 11 Runtime Async:** async iterators ⚠️ по документации отдельно не описаны как переведённые на runtime async — проверь в ILSpy, генерируется ли `<Gen>d__0` при `runtime-async=on`.

## 5. Пример C# / IL

```csharp
static async IAsyncEnumerable<Order> ReadOrders(
    DbConnection conn, [EnumeratorCancellation] CancellationToken ct = default)
{
    await using var cmd = conn.CreateCommand();
    cmd.CommandText = "SELECT Id, Total FROM Orders";
    await using var reader = await cmd.ExecuteReaderAsync(ct);
    while (await reader.ReadAsync(ct))
        yield return new Order(reader.GetInt32(0), reader.GetDecimal(1));
}

// Minimal API: стримит JSON-массив без буферизации всего результата
app.MapGet("/orders", (DbConnection c, CancellationToken ct) => ReadOrders(c, ct));

// Потребитель с таймаутом
await foreach (var o in ReadOrders(conn).WithCancellation(cts.Token).ConfigureAwait(false))
    Console.WriteLine(o);
```

Наблюдение: `[MemoryDiagnoser]` на 10k элементах — аллокации растут по числу `Order`, но не по числу итераций (кроме реальных suspensions чтения).

## 6. Схема

```mermaid
sequenceDiagram
    participant C as Consumer (await foreach)
    participant I as Iterator object
    participant S as Source (DB / IO)
    C->>I: GetAsyncEnumerator(ct)
    loop each item
        C->>I: MoveNextAsync()
        I->>S: await ReadAsync
        alt data buffered
            I-->>C: ValueTask(true) sync, 0 alloc
        else pending
            I-->>C: ValueTask(this, version)
            S-->>I: complete -> resume
            I-->>C: promise.SetResult(true)
        end
        C->>I: Current
    end
    C->>I: DisposeAsync -> run finally blocks
```

## 7. Частые ошибки

- Материализовать поток `ToListAsync()` «для удобства» и потерять стриминг.
- Забыть `[EnumeratorCancellation]` → токен из `WithCancellation` не доходит до итератора.
- Параллельные `MoveNextAsync` на одном enumerator — не поддерживается (ValueTask-контракт).
- Держать DB-соединение открытым, пока клиент медленно читает HTTP-ответ — стриминг переносит медленного клиента на БД; нужен таймаут/лимит.
- Возвращать `IAsyncEnumerable` из EF Core и затем делать второй запрос на том же `DbContext` во время итерации → исключение «A second operation was started».

## 8. Применение в проектах

- **ASP.NET Core:** большие выгрузки (CSV/JSON) через `IAsyncEnumerable` — память O(1) по числу строк; при этом response buffering должен быть выключен (по умолчанию так).
- **Микросервисы:** gRPC server streaming и `Channel<T>` дают тот же pull-контракт; для межсервисных потоков решай, где backpressure (pull) и где очередь (push).
- **Umbraco:** экспорт контента/медиа большими объёмами — стримить через `IAsyncEnumerable`, а не собирать в память; для Examine-поиска — постранично.

> [!tip] Архитектору
> `IAsyncEnumerable` переносит **время жизни ресурса** (соединение, транзакция) на скорость потребителя. Решай явно: стриминг с таймаутом или буферизация с лимитом.

## 9. Практическое задание

1. SharpLab: async-итератор с одним `await` и одним `yield` — найди реализацию `IValueTaskSource<bool>` и `ManualResetValueTaskSourceCore`.
2. Minimal API: эндпоинт с 1M элементов через `IAsyncEnumerable` vs `List<T>`; `dotnet-counters monitor System.Runtime` — `gc-heap-size` и `alloc-rate`.
3. Проверь отмену: `curl` с `--max-time 1` и логирование в `finally` итератора.
4. Практика конвейеров: [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP 03 — Потоковый I/O]].

## 10. Senior/Lead вопросы

- Почему итератор может вернуть себя из `GetAsyncEnumerator`?
- Как реализован backpressure и где он ломается?
- Чем `IAsyncEnumerable` отличается от `IObservable` (push) с точки зрения ресурсов?

## 11. Официальные источники

- [Generate and consume async streams](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/generate-consume-asynchronous-stream)
- [Stephen Toub — Iterating with async enumerables](https://learn.microsoft.com/en-us/archive/msdn-magazine/2019/november/csharp-iterating-with-async-enumerables-in-csharp-8)
- [C# 8 async streams proposal](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/proposals/csharp-8.0/async-streams)
- [System.Linq.AsyncEnumerable (.NET 10)](https://learn.microsoft.com/en-us/dotnet/api/system.linq.asyncenumerable)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]] · [[06 — Async Internals/Topics/cancellationtoken|CancellationToken]] · [[05 — Threading and Concurrency/Topics/system-threading-channels|Channels]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
