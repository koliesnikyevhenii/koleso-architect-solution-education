---
title: "History of Asynchronous Programming in .NET"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# History of Asynchronous Programming in .NET

> [!summary] Коротко
> Асинхронность в .NET прошла пять поколений: **APM** (2002) → **EAP** (2005) → **TPL/Task** (2010) → **async/await** (2012) → **ValueTask / IAsyncEnumerable / pooling** (2018–2021) → **Runtime Async** (.NET 11, preview). Каждое поколение решало проблему предыдущего и оставило след в API, который ты встречаешь до сих пор. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Это не «одна фича», а эволюция **контракта асинхронной операции**: как вызывающий код узнаёт о завершении, получает результат/исключение, отменяет операцию и в каком контексте выполняется продолжение.

| Поколение | Версия | Контракт завершения | Кто управляет продолжением |
|---|---|---|---|
| APM | .NET 1.0 (2002) | `IAsyncResult` + `AsyncCallback` + `EndXxx` | вызывающий (callback на I/O потоке) |
| EAP | .NET 2.0 (2005) | событие `XxxCompleted` | `AsyncOperation` + `SynchronizationContext` |
| TPL | .NET 4.0 (2010) | объект `Task`/`Task<T>` | `ContinueWith` + `TaskScheduler` |
| async/await | C# 5 / .NET 4.5 (2012) | awaiter pattern | Roslyn state machine + builder |
| ValueTask, `IValueTaskSource` | .NET Core 2.0/2.1 (2017–2018) | struct-обёртка над result/Task/source | builder + reusable sources |
| `IAsyncEnumerable<T>` | C# 8 / .NET Core 3.0 (2019) | `MoveNextAsync()` → `ValueTask<bool>` | async iterator builder |
| `PoolingAsyncValueTaskMethodBuilder` | C# 10 / .NET 6 (2021) | ValueTask с пулом box'ов | builder per-method |
| Runtime Async | .NET 11 (2026, preview) | тот же `Task`, но suspension в VM/JIT | CLR + JIT |

## 2. Зачем это нужно

Архитектор постоянно работает с наследием: `Stream.BeginRead`, `WebClient`, `BackgroundWorker`, `SqlCommand.BeginExecuteReader`, WCF-клиенты с `XxxAsync`/`XxxCompleted`, `Task.Factory.StartNew` в старом коде. Понимая, *почему* появилось каждое поколение, ты быстрее:
- находишь причину deadlock'а (`.Result` поверх EAP/SyncContext-модели);
- выбираешь правильный мост (`Task.Factory.FromAsync`, `TaskCompletionSource`) при миграции .NET Framework → .NET 8/10/11;
- объясняешь команде, почему `ValueTask` — не «быстрый Task», а другой контракт.

## 3. Как работает под капотом

Общая цепочка в любой эпохе одна: **I/O-запрос в ОС → сигнал завершения (IOCP/epoll/kqueue) → поток пула → вызов продолжения**. Меняется только «упаковка» продолжения:
- APM: продолжение = делегат `AsyncCallback`, состояние = `object state`, результат достаётся через `EndXxx(IAsyncResult)` (бросает исключение операции).
- EAP: продолжение = обработчик события; `AsyncOperation.PostOperationCompleted` маршалит вызов в захваченный `SynchronizationContext` (UI-поток в WinForms/WPF).
- TPL: продолжение хранится в поле `Task.m_continuationObject` (одно продолжение или список); при завершении Task запускает их через `TaskScheduler`.
- async/await: компилятор превращает метод в state machine; продолжение = `MoveNext` box'а state machine, зарегистрированный в awaiter.
- Runtime Async: продолжение = runtime-managed continuation-объект, создаваемый JIT-кодом только при реальной suspension.

## 4. История и сравнение платформ

- **.NET Framework 4.x:** есть все поколения, включая `Delegate.BeginInvoke` (APM над делегатами), `SynchronizationContext` в ASP.NET (legacy `AspNetSynchronizationContext`) — источник классических deadlock'ов `.Result`.
- **.NET Core 2.1:** `AsyncStateMachineBox` (state machine + Task в одном объекте), `IValueTaskSource`, понятные exception stack traces.
- **.NET Core 3.0:** `IAsyncEnumerable<T>`, `IAsyncDisposable`, `await using`, `Delegate.BeginInvoke` — `PlatformNotSupportedException`.
- **.NET 6:** managed (portable) ThreadPool, `Parallel.ForEachAsync`, `Task.WaitAsync`, `PoolingAsyncValueTaskMethodBuilder`.
- **.NET 8:** `ConfigureAwaitOptions`, `TaskToAsyncResult`, `CancellationTokenSource.CancelAsync`.
- **.NET 9:** `Task.WhenEach`. **.NET 10:** `System.Linq.AsyncEnumerable` в BCL.
- **.NET 11 (GA 2026-11-10, STS):** Runtime Async — BCL собрана с ним, для своего кода opt-in, статус **preview** (Learn, обновлено 2026-12-10).

## 5. Пример C# / IL

Одна и та же операция в трёх эпохах:

```csharp
// APM (.NET 1.0)
stream.BeginRead(buf, 0, buf.Length, ar =>
{
    int n = stream.EndRead(ar);              // исключение операции бросается здесь
    Console.WriteLine(n);
}, state: null);

// TPL (.NET 4.0) — мост из APM
Task<int> t = Task.Factory.FromAsync(stream.BeginRead, stream.EndRead, buf, 0, buf.Length, null);
t.ContinueWith(x => Console.WriteLine(x.Result), TaskScheduler.Default);

// async/await (.NET 4.5+)
int n = await stream.ReadAsync(buf);
Console.WriteLine(n);
```

Наблюдение: в IL третьего варианта нет вызова `ContinueWith` — есть `GetAwaiter`/`get_IsCompleted`/`AwaitUnsafeOnCompleted` в `MoveNext` сгенерированного типа `<Main>d__0` (смотри в SharpLab, Release).

## 6. Схема

```mermaid
timeline
    title Эволюция async в .NET
    2002 : APM IAsyncResult Begin/End
    2005 : EAP XxxAsync + Completed event
    2010 : TPL Task, ContinueWith, Parallel
    2012 : async/await C# 5
    2018 : ValueTask + IValueTaskSource
    2019 : IAsyncEnumerable, await using
    2021 : Pooling builders, managed ThreadPool
    2026 : Runtime Async .NET 11 preview
```

## 7. Частые ошибки

- Считать, что `async` = «новый поток». Ни одно поколение не создаёт поток на операцию, кроме явного `Thread`/`LongRunning`.
- Оборачивать APM в `Task.Run(() => EndXxx(BeginXxx(...)))` — блокирует поток пула; правильно `FromAsync` или TCS.
- Переносить советы эпохи .NET Framework (`ConfigureAwait(false)` везде «от deadlock'а») в ASP.NET Core без понимания, что там нет `SynchronizationContext`.
- Путать Runtime Async с новым синтаксисом: C#-код не меняется, меняется lowering.

## 8. Применение в проектах

- **ASP.NET Core:** весь pipeline — async/await поверх `Task`/`ValueTask`; Kestrel использует `IValueTaskSource`-сокеты и Pipelines, чтобы не аллоцировать на каждом чтении.
- **Микросервисы:** старые SDK (SOAP/WCF-прокси, ранние SDK облаков) иногда остаются в EAP/APM — оборачивай один раз на границе адаптера.
- **Umbraco:** v8 жил на .NET Framework + `AspNetSynchronizationContext`; при миграции на v10+ (ASP.NET Core) убирай sync-over-async в контроллерах и composers — контекста нет, но starvation ThreadPool остаётся.

> [!tip] Архитектору
> При аудите legacy-кода классифицируй каждую async-API по поколению: это сразу говорит, какой мост, какой контекст продолжения и какой риск deadlock/starvation.

## 9. Практическое задание

1. В SharpLab (Release, C#) вставь три варианта из п.5; сравни IL: `FromAsync` vs `<Main>d__0.MoveNext`.
2. Напиши EAP-класс с `AsyncOperationManager` и вызови его из WinForms/консоли — убедись, что в консоли (`SynchronizationContext.Current == null`) событие приходит на поток пула.
3. На .NET 11 вызови `Action a = () => {}; a.BeginInvoke(null, null);` — ожидаемо `PlatformNotSupportedException`. Запиши, какие API в твоём проекте ещё используют APM (`grep -r "Begin[A-Z].*AsyncCallback"`).

## 10. Senior/Lead вопросы

- Почему EAP плохо компонуется (несколько операций, отмена, исключения) и как TPL это решил?
- Почему `ValueTask` появился только в 2017-м, а не вместе с `Task`?
- Что сохраняет Runtime Async из контракта async/await, а что меняет?

## 11. Официальные источники

- [Asynchronous programming patterns (APM/EAP/TAP)](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/)
- [Stephen Toub — How Async/Await Really Works in C#](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)
- [Runtime async — C#](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/apm--begin-end|APM]] · [[06 — Async Internals/Topics/eap|EAP]] · [[06 — Async Internals/Topics/tpl|TPL]] · [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
