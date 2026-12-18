---
title: "ValueTask Internals"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ValueTask Internals

> [!summary] Коротко
> `ValueTask<T>` — readonly struct-«дискриминированное объединение»: либо готовый `T`, либо `Task<T>`, либо `IValueTaskSource<T>` + `short token`. Он позволяет **не аллоцировать при синхронном завершении** и **переиспользовать объект** при асинхронном. Цена — жёсткий контракт: ждать один раз, не параллельно, не после завершения. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Поля `ValueTask<TResult>` (⚠️ внутренние имена): `object? _obj` (null / `Task<T>` / `IValueTaskSource<T>`), `TResult? _result`, `short _token`, `bool _continueOnCapturedContext`. Необобщённый `ValueTask` — без `_result`.

`IValueTaskSource<T>`:
```csharp
ValueTaskSourceStatus GetStatus(short token);
void OnCompleted(Action<object?> continuation, object? state, short token, ValueTaskSourceOnCompletedFlags flags);
T GetResult(short token);
```
`token` — версия операции: source переиспользуется, и устаревший `ValueTask` с чужим token'ом получает `InvalidOperationException` (если реализация проверяет).

Готовый помощник — `ManualResetValueTaskSourceCore<T>` (mutable struct, встраивается в свой класс): `Reset()` увеличивает `Version`, `SetResult/SetException`, `RunContinuationsAsynchronously`.

## 2. Зачем это нужно

- Hot path, который **чаще всего завершается синхронно** (чтение из буфера, кеш-хит): `Stream.ReadAsync(Memory<byte>)`, `PipeReader.ReadAsync`, `Channel.Reader.ReadAsync`, `IAsyncEnumerator.MoveNextAsync`.
- Hot path, где асинхронная операция повторяется на одном объекте последовательно (сокет): Kestrel/`Socket` переиспользуют `AwaitableSocketAsyncEventArgs` → ноль аллокаций на receive.

## 3. Как работает под капотом

- `await vt`: `ValueTaskAwaiter.IsCompleted` → если `_obj == null` — true; если Task — `task.IsCompleted`; если source — `GetStatus(token) != Pending`.
- Регистрация продолжения: builder распознаёт `ValueTaskAwaiter` (внутренний `IStateMachineBoxAwareAwaiter`) и передаёт box напрямую в `source.OnCompleted(s_invokeAsyncStateMachineBox, box, token, flags)` — без делегата.
- `GetResult` → `source.GetResult(token)`; после этого source вправе быть сброшен и выдан другому вызывающему.
- `AsyncValueTaskMethodBuilder<T>`: при синхронном завершении — `ValueTask` с результатом, **без аллокации**; при асинхронном (по умолчанию) — тот же `AsyncStateMachineBox`, который является `Task<T>`, т.е. аллокация как у Task.
- `PoolingAsyncValueTaskMethodBuilder<T>` (.NET 6, `[AsyncMethodBuilder(typeof(...))]` на методе, C# 10): box реализует `IValueTaskSource<T>` и возвращается в пул после `GetResult` (кеш per-thread + per-core ⚠️ детали меняются).

## 4. История и сравнение платформ

- **.NET Core 2.0:** `ValueTask<T>` (пакет `System.Threading.Tasks.Extensions` для .NET Framework) — только result|Task.
- **.NET Core 2.1:** `IValueTaskSource`, необобщённый `ValueTask`, `Socket`/`Stream` на ValueTask.
- **.NET Core 3.0:** `ManualResetValueTaskSourceCore<T>`, async iterators на нём.
- **.NET 5:** эксперимент с пулингом через env `DOTNET_SYSTEM_THREADING_POOLASYNCVALUETASKS` (удалён).
- **.NET 6:** `PoolingAsyncValueTaskMethodBuilder`, opt-in per method.
- **.NET Framework:** работает через пакет, но без runtime-оптимизаций (`IStateMachineBoxAwareAwaiter`).

## 5. Пример C# / IL

```csharp
sealed class CachedReader(Stream inner)
{
    private readonly byte[] _buf = new byte[8192];
    private int _pos, _len;

    // Частый случай — данные уже в буфере: ноль аллокаций
    public ValueTask<int> ReadByteAsync(CancellationToken ct = default)
    {
        if (_pos < _len) return new ValueTask<int>(_buf[_pos++]);
        return SlowAsync(ct);
    }

    [AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder<>))]   // .NET 6+
    private async ValueTask<int> SlowAsync(CancellationToken ct)
    {
        _len = await inner.ReadAsync(_buf, ct);
        _pos = 0;
        return _len == 0 ? -1 : _buf[_pos++];
    }
}

// Ошибка: двойное ожидание
ValueTask<int> vt = reader.ReadByteAsync();
int a = await vt;
int b = await vt;          // UB для source-backed: может вернуть чужой результат или бросить
// Если нужно несколько ожиданий — vt.AsTask() (аллокация) или vt.Preserve()
```

Наблюдение: `[MemoryDiagnoser]` — 0 B/op на буферизованном пути; на slow path с pooling — ~0 B/op после прогрева.

## 6. Схема

```mermaid
flowchart TD
    V["ValueTask of T"] --> R{"_obj"}
    R -->|null| A["готовый _result: 0 alloc"]
    R -->|"Task of T"| B["обычный Task path"]
    R -->|"IValueTaskSource of T + token"| C["reusable source"]
    C --> D["GetStatus / OnCompleted / GetResult"]
    D --> E["Reset: Version++ -> следующий вызывающий"]
```

## 7. Частые ошибки

- Ожидать `ValueTask` дважды, параллельно (`WhenAll` без `AsTask`) или вызывать `.Result` до завершения.
- Хранить `ValueTask` в поле/кеше «на потом».
- Возвращать `ValueTask` из публичного интерфейса «на всякий случай» — каждый потребитель вынужден соблюдать ограничения, а выигрыша нет при обычно-асинхронном пути.
- Включать pooling везде: пул удерживает память, а объекты живут дольше (Gen2). Измеряй.
- Забыть `RunContinuationsAsynchronously` в своём `IValueTaskSource` → продолжения потребителя выполняются внутри `SetResult` производителя.

## 8. Применение в проектах

- **ASP.NET Core:** Kestrel, `PipeReader`, `Channel<T>` уже на ValueTask — твой код получает выгоду бесплатно. В контроллерах и сервисах — `Task`.
- **Микросервисы:** кеш-слой (`IDistributedCache`-обёртка с in-memory L1) — кандидат на `ValueTask<T>`: hit = синхронно.
- **Umbraco:** обёртки над `IAppPolicyCache`/`IPublishedContentCache` с частыми хитами — `ValueTask` уместен во внутреннем API, не в публичном пакете.

> [!tip] Архитектору
> Правило API-дизайна: публичные контракты — `Task`, внутренние горячие пути с доказанным sync-hit-rate > ~90% — `ValueTask`. Решение принимай по `[MemoryDiagnoser]` и профилю, не по интуиции.

## 9. Практическое задание

1. Лаба [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]: BenchmarkDotNet, `[MemoryDiagnoser]`, sync-hit 0/50/99%: `Task<int>`, `ValueTask<int>`, `ValueTask<int>` + `PoolingAsyncValueTaskMethodBuilder`.
2. Реализуй свой `IValueTaskSource<int>` на `ManualResetValueTaskSourceCore<int>`; сделай двойной await и посмотри поведение (`InvalidOperationException` по token).
3. В `dotnet-counters monitor System.Runtime` сравни `gc-heap-alloc-rate` для вариантов.

## 10. Senior/Lead вопросы

- Почему `AsyncValueTaskMethodBuilder` по умолчанию не пулит?
- Когда `ValueTask` медленнее `Task`?
- Как Kestrel достигает нуля аллокаций на чтение из сокета?

## 11. Официальные источники

- [Stephen Toub — Understanding the Whys, Whats, and Whens of ValueTask](https://devblogs.microsoft.com/dotnet/understanding-the-whys-whats-and-whens-of-valuetask/)
- [ValueTask<TResult> — remarks](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.valuetask-1)
- [ManualResetValueTaskSourceCore<TResult>](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.sources.manualresetvaluetasksourcecore-1)
- [Performance Improvements in .NET 6 — pooling builders](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-6/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/task-internals|Task Internals]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/iasyncenumerable-t|IAsyncEnumerable]]
- Практика буферов: [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Мета 02 — Memory и владение буферами]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
