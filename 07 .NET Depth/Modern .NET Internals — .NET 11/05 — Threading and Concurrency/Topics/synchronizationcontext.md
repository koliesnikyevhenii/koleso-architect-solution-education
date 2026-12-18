---
title: "SynchronizationContext"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# SynchronizationContext

> [!summary] Коротко
> `SynchronizationContext` — абстракция «**куда** отправить продолжение»: `Post` (асинхронно) и `Send` (синхронно). UI-фреймворки (WinForms, WPF, MAUI, Blazor) устанавливают контекст, привязанный к UI-потоку/рендереру; **ASP.NET Core контекста не имеет**. `await` по умолчанию захватывает текущий контекст и возвращается в него — отсюда `ConfigureAwait(false)` и классический deadlock `.Result`.

> [!tip] Архитектору
> Правило для библиотек команды (NuGet, shared SDK): **`ConfigureAwait(false)` на каждом await** — библиотеку могут вызвать из UI, Blazor или тестового контекста. Для кода приложения ASP.NET Core это не обязательно. Отсутствие SyncContext в ASP.NET Core = нет классических deadlock'ов, но **нет и последовательного выполнения** продолжений одного запроса «на одном потоке» — HttpContext не потокобезопасен.

## 1. Что это такое

```csharp
public class SynchronizationContext
{
    public virtual void Post(SendOrPostCallback d, object? state);  // default: ThreadPool.QueueUserWorkItem
    public virtual void Send(SendOrPostCallback d, object? state);  // default: вызвать синхронно
    public virtual void OperationStarted(); public virtual void OperationCompleted();
    public static SynchronizationContext? Current { get; }          // per-thread
    public static void SetSynchronizationContext(SynchronizationContext? ctx);
}
```

Реализации: `WindowsFormsSynchronizationContext` (`Control.BeginInvoke`), `DispatcherSynchronizationContext` (WPF Dispatcher), MAUI (main thread dispatcher), **Blazor** `RendererSynchronizationContext` (последовательная очередь, не поток), **ASP.NET classic** `AspNetSynchronizationContext` (один запрос — по одному продолжению за раз, восстанавливает HttpContext.Current), **xUnit** `AsyncTestSyncContext`/`MaxConcurrencySyncContext` ⚠️.

## 2. Зачем это нужно

- UI: изменять контролы можно только из UI-потока → продолжение после `await` должно вернуться туда.
- Понимать deadlock `.Result` ([[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]]) и зачем `ConfigureAwait(false)`.
- Понимать, почему «тот же код» ведёт себя по-разному в консоли, ASP.NET Core, WPF и тестах.

## 3. Как работает под капотом

1. При `await task` (не завершён) awaiter (`TaskAwaiter.OnCompleted` → `Task.SetContinuationForAwait`) проверяет `continueOnCapturedContext` (true по умолчанию):
   - если `SynchronizationContext.Current` не null и не базовый тип `SynchronizationContext` → создаётся `SynchronizationContextAwaitTaskContinuation` → по завершении **`ctx.Post(MoveNext)`**;
   - иначе, если `TaskScheduler.Current != Default` → продолжение на этот scheduler ([[05 — Threading and Concurrency/Topics/taskscheduler|TaskScheduler]]);
   - иначе — продолжение запускается на потоке, завершившем задачу, или ставится в пул.
2. `ConfigureAwait(false)` → `ConfiguredTaskAwaitable` пропускает захват SyncContext/TaskScheduler.
3. **.NET 8:** `ConfigureAwait(ConfigureAwaitOptions)` — `ContinueOnCapturedContext`, `SuppressThrowing`, `ForceYielding`.
4. SyncContext **не** входит в `ExecutionContext` в .NET Core (в Framework частично тёк с EC) — `Task.Run` выполняется без контекста; EC.Run сбрасывает SyncContext для callback ⚠️.
5. Важная деталь: если задача **уже завершена** при `await`, контекст не используется вовсе — продолжение синхронное. Поэтому `ConfigureAwait(false)` на первом await не гарантирует уход с UI-потока.
6. **Runtime Async (.NET 11):** семантика захвата контекста сохраняется (контракт `await` не меняется), реализация — в runtime ⚠️ проверь поведение в своих сценариях.

## 4. История и сравнение платформ

- **.NET 2.0:** `SynchronizationContext` для `BackgroundWorker`/EAP.
- **.NET 4.5 (2012):** async/await сделал его центральным; эпоха deadlock'ов в ASP.NET/WPF.
- **ASP.NET Core 1.0 (2016):** отказ от SyncContext ради производительности; `HttpContext.Current` → `IHttpContextAccessor` (AsyncLocal).
- **Blazor (2018+):** свой контекст с однопоточной семантикой; `InvokeAsync` для вызовов извне.
- **.NET 8:** `ConfigureAwaitOptions`.
- **Аналоги:** Android `Looper/Handler`, Kotlin `Dispatchers.Main`, JS event loop (всегда «UI-контекст»).

## 5. Пример C# / IL

```csharp
// Однопоточный контекст (как UI) + демонстрация deadlock и его отсутствия
sealed class SingleThreadContext : SynchronizationContext, IDisposable
{
    private readonly System.Collections.Concurrent.BlockingCollection<(SendOrPostCallback, object?)> _q = new();
    private readonly Thread _thread;
    public SingleThreadContext()
    {
        _thread = new Thread(() => { SetSynchronizationContext(this); foreach (var (d, s) in _q.GetConsumingEnumerable()) d(s); })
                  { IsBackground = true, Name = "UI" };
        _thread.Start();
    }
    public override void Post(SendOrPostCallback d, object? state) => _q.Add((d, state));
    public void Dispose() => _q.CompleteAdding();
}

static async Task<string> LibraryAsync(bool configureAwait)
{
    await Task.Delay(100).ConfigureAwait(configureAwait);
    return Thread.CurrentThread.Name ?? $"pool#{Environment.CurrentManagedThreadId}";
}

using var ui = new SingleThreadContext();
var done = new ManualResetEventSlim();
ui.Post(_ =>
{
    // Вызов на "UI-потоке"
    var ok = LibraryAsync(configureAwait: false).Result;   // работает: продолжение ушло в пул
    Console.WriteLine($"ConfigureAwait(false): continuation on {ok}");
    var task = LibraryAsync(configureAwait: true);
    Console.WriteLine(task.Wait(2000) ? "no deadlock?" : "DEADLOCK: continuation waits for blocked UI thread");
    done.Set();
}, null);
done.Wait();
```

Ожидаемое наблюдение: первая строка — `pool#N`; вторая — `DEADLOCK` (через 2 s таймаута). В консоли/ASP.NET Core без контекста `.Result` не дедлочит, но блокирует поток пула.

## 6. Схема

```mermaid
flowchart TB
    AW["await task (not completed)"] --> CA{"ConfigureAwait(true)?"}
    CA -->|false| POOL["continuation: completing thread / ThreadPool"]
    CA -->|true| SC{"SynchronizationContext.Current<br/>non-default?"}
    SC -->|yes| POST["ctx.Post(MoveNext) → UI thread / Blazor queue"]
    SC -->|no| TS{"TaskScheduler.Current != Default?"}
    TS -->|yes| CUS["custom scheduler"]
    TS -->|no| POOL
```

## 7. Частые ошибки

- `ConfigureAwait(false)` в коде, который после await трогает UI/`HttpContext` в ASP.NET classic — потеря контекста.
- Только первый `await` с `ConfigureAwait(false)` в библиотеке — остальные вернутся в контекст, если первый завершился синхронно.
- Думать, что в ASP.NET Core `ConfigureAwait(false)` ускорит что-то заметно — эффект мизерный (контекста нет), но в библиотеках обязательно.
- Blazor Server: вызов `StateHasChanged` из фонового потока без `InvokeAsync` → исключение «The current thread is not associated with the Dispatcher».
- xUnit-тесты, которые зависают на `.Result` — у xUnit есть контекст ⚠️.

## 8. Применение в проектах

- **ASP.NET Core:** SyncContext отсутствует; `HttpContext` не потокобезопасен → не обращайся к нему из параллельных задач (`Task.WhenAll` с доступом к `HttpContext.Request`).
- **Микросервисы / shared libraries:** анализатор CA2007 (`ConfigureAwait`) включить для library-проектов, выключить для приложений; документировать в `.editorconfig`.
- **Umbraco:** Umbraco 9+ на ASP.NET Core — контекста нет; но back-office расширения на Blazor/MAUI-клиенты (если есть) и legacy-код из Umbraco 7/8 (ASP.NET classic) с `.Result` нужно мигрировать осознанно: в Core он превращается из deadlock в [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]].

## 9. Практическое задание

1. Запусти пример, подтверди deadlock; исправь, сделав вызывающий код async.
2. Проверь эффект «уже завершённой задачи»: замени `Task.Delay(100)` на `Task.CompletedTask` и посмотри, на каком потоке продолжение при `ConfigureAwait(false)`.
3. Попробуй `ConfigureAwait(ConfigureAwaitOptions.ForceYielding)` (.NET 8+) и объясни разницу.
4. В ASP.NET Core выведи `SynchronizationContext.Current` в endpoint (будет `null`), в Blazor Server-компоненте — тип контекста.

## 10. Senior/Lead вопросы

- Зачем ASP.NET Core отказался от SyncContext и что это изменило для разработчиков?
- Почему `ConfigureAwait(false)` надо ставить на **каждом** await в библиотеке?
- Чем SyncContext отличается от TaskScheduler и ExecutionContext?
- Как Blazor обеспечивает однопоточную семантику без выделенного потока?

## 11. Официальные источники

- [ConfigureAwait FAQ — Stephen Toub](https://devblogs.microsoft.com/dotnet/configureawait-faq/)
- [SynchronizationContext class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.synchronizationcontext)
- Stephen Cleary — *It's All About the SynchronizationContext* (MSDN Magazine, 2011)
- [ExecutionContext vs SynchronizationContext — Toub](https://devblogs.microsoft.com/dotnet/executioncontext-vs-synchronizationcontext/)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[06 — Async Internals/Topics/configureawait|ConfigureAwait]] · [[06 — Async Internals/Topics/continuations|Continuations]]
- [[05 — Threading and Concurrency/Topics/executioncontext|ExecutionContext]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл SyncContext-deadlock своим контекстом.
- [ ] Могу объяснить алгоритм выбора места продолжения.
- [ ] Записал различия Framework / ASP.NET Core / Blazor.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
