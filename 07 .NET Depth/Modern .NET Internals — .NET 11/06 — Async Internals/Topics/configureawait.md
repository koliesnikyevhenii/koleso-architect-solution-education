---
title: "ConfigureAwait"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ConfigureAwait

> [!summary] Коротко
> `ConfigureAwait(false)` возвращает другой awaitable (`ConfiguredTaskAwaitable`), чей awaiter **не захватывает `SynchronizationContext`/`TaskScheduler`** при регистрации продолжения. Он **не** отключает flow `ExecutionContext` (AsyncLocal, Activity, culture сохраняются) и **ничего не делает**, если Task уже завершён. С .NET 8 есть `ConfigureAwait(ConfigureAwaitOptions)`: `SuppressThrowing`, `ForceYielding`. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

- `task.ConfigureAwait(bool continueOnCapturedContext)` → `ConfiguredTaskAwaitable(<T>)`; для `ValueTask` — `ConfiguredValueTaskAwaitable`.
- `true` (поведение по умолчанию `await`): продолжение пытается вернуться в захваченный `SynchronizationContext.Current` или нестандартный `TaskScheduler.Current`.
- `false`: продолжение выполняется там, где удобно runtime (inline на завершающем потоке или ThreadPool).
- `.NET 8` `ConfigureAwaitOptions` (только для `Task`, не `ValueTask` ⚠️): `None` (= false), `ContinueOnCapturedContext`, `SuppressThrowing` (не бросать исключение — только для `Task` без результата), `ForceYielding` (всегда асинхронно, как `Task.Yield`).

## 2. Зачем это нужно

- **Библиотеки**, которые могут вызываться из UI (WinForms/WPF/MAUI) или legacy ASP.NET: без `ConfigureAwait(false)` возможен классический deadlock, если вызывающий заблокировался `.Result`, и лишние переходы на UI-поток.
- **Производительность**: избегаешь `Post` в контекст на каждом await.
- **ASP.NET Core**: `SynchronizationContext` нет → в приложении `ConfigureAwait(false)` не нужен (но не вредит); в переиспользуемой библиотеке — нужен, так как она может попасть в UI.

## 3. Как работает под капотом

- `ConfiguredTaskAwaiter.UnsafeOnCompleted(action)` → `Task.UnsafeOnCompletedInternal(continueOnCapturedContext: false)` → `SetContinuationForAwait`: при `false` **не читает** `SynchronizationContext.Current`/`TaskScheduler.Current` и регистрирует box напрямую.
- При `true`: если `SynchronizationContext.Current` не null и тип не базовый `SynchronizationContext` → `SynchronizationContextAwaitTaskContinuation`; иначе если `TaskScheduler.Current != Default` → `TaskSchedulerAwaitTaskContinuation`.
- Fast path: `IsCompleted == true` → продолжение не регистрируется, поток остаётся тем же, включая UI-поток. Поэтому `ConfigureAwait(false)` на первом await не гарантирует уход с UI-потока.
- `ExecutionContext` flow делает builder независимо от `ConfigureAwait`.
- `ForceYielding`: `IsCompleted` возвращает `false` всегда → продолжение ставится в очередь.
- `SuppressThrowing`: `GetResult` не бросает для Faulted/Canceled — полезно для «дождаться завершения, игнорируя исход» (graceful shutdown).

## 4. История и сравнение платформ

- **.NET 4.5:** `ConfigureAwait(bool)`.
- **.NET Core 3.0:** `ConfigureAwait` для `IAsyncEnumerable`/`IAsyncDisposable` (`await foreach (... in x.ConfigureAwait(false))`, `await using (x.ConfigureAwait(false))`).
- **.NET 8:** `ConfigureAwaitOptions`, анализатор CA2007 (ConfigureAwait) и CA2261.
- **.NET Framework ASP.NET:** `AspNetSynchronizationContext` → deadlock при `.Result`.
- **ASP.NET Core (все версии):** контекста нет. **Blazor Server/WASM, MAUI, WPF:** контекст есть.
- **.NET 11:** API без изменений; Runtime Async сохраняет семантику контекста ⚠️ (проверь на своих сценариях UI).

## 5. Пример C# / IL

```csharp
// Классический deadlock (WinForms/WPF или legacy ASP.NET)
private void Button_Click(object s, EventArgs e)
{
    string text = LoadAsync().Result;     // UI-поток заблокирован
}
async Task<string> LoadAsync()
{
    await Task.Delay(100);                // продолжение хочет вернуться на UI-поток -> deadlock
    return "ok";
}
// Исправление в библиотеке: await Task.Delay(100).ConfigureAwait(false);
// Правильное исправление в UI: async void Button_Click + await LoadAsync()

// .NET 8+: дождаться фоновой задачи при shutdown, игнорируя исход
await backgroundTask.ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
```

Наблюдение: в WinForms с `ConfigureAwait(false)` deadlock исчезает, но `.Result` всё равно блокирует UI на 100 мс.

## 6. Схема

```mermaid
flowchart TD
    A["await task.ConfigureAwait(x)"] --> B{"task.IsCompleted?"}
    B -->|yes| C["continue same thread, context ignored"]
    B -->|no| D{"continueOnCapturedContext?"}
    D -->|false| E["register box directly: inline or ThreadPool"]
    D -->|true| F{"SyncContext.Current != null?"}
    F -->|yes| G["Post to SynchronizationContext"]
    F -->|no| H{"TaskScheduler.Current != Default?"}
    H -->|yes| I["queue to TaskScheduler"]
    H -->|no| E
    E --> J["ExecutionContext still flows"]
    G --> J
```

## 7. Частые ошибки

- Думать, что `ConfigureAwait(false)` «отключает контекст для всего метода» — он действует на одно ожидание; после sync-завершённого await ты всё ещё на UI-потоке.
- Ожидать, что `AsyncLocal`/`HttpContext` «потеряются» после `ConfigureAwait(false)` — нет, EC течёт; `HttpContext` в ASP.NET Core вообще не связан с SyncContext.
- Использовать `ConfigureAwait(false)` как «лекарство от deadlock» в приложении вместо удаления sync-over-async.
- Обращаться к UI-элементам после `ConfigureAwait(false)` → cross-thread exception.
- `SuppressThrowing` на `Task<T>` → `ArgumentOutOfRangeException` (не поддерживается).

## 8. Применение в проектах

- **ASP.NET Core:** в приложении — не обязателен; командное правило: либо везде (через CA2007 в библиотеках), либо нигде в app-слое. Важнее не блокировать.
- **Микросервисы:** общие NuGet-пакеты (клиенты, SDK) → `ConfigureAwait(false)` везде + CA2007 as warning; их могут подключить в Blazor/MAUI.
- **Umbraco:** Umbraco v10+ работает на ASP.NET Core без SyncContext; но пакеты для backoffice-плагинов на .NET (не JS) — по правилам библиотек.

> [!tip] Архитектору
> Решение принимается на уровне типа артефакта: **library → ConfigureAwait(false) + analyzer**, **app (ASP.NET Core) → не требуется**. Зафиксируй в `.editorconfig` (`dotnet_diagnostic.CA2007.severity`) по проектам.

## 9. Практическое задание

1. WinForms (.NET 11): воспроизведи deadlock из примера, затем исправь двумя способами; запиши Id потоков.
2. Консоль: установи свой `SynchronizationContext` (наследник с логированием `Post`), сравни число `Post` для `await` и `await ...ConfigureAwait(false)` в цикле 1000 итераций.
3. Проверь `AsyncLocal<int>` до/после `ConfigureAwait(false)` — значение сохраняется.

## 10. Senior/Lead вопросы

- Почему `ConfigureAwait(false)` не влияет на `ExecutionContext`?
- Почему в ASP.NET Core нет `SynchronizationContext` и что это дало?
- Когда `ForceYielding` полезнее `Task.Yield()`?

## 11. Официальные источники

- [Stephen Toub — ConfigureAwait FAQ](https://devblogs.microsoft.com/dotnet/configureawait-faq/)
- [ConfigureAwaitOptions (.NET 8)](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.configureawaitoptions)
- [CA2007](https://learn.microsoft.com/en-us/dotnet/fundamentals/code-analysis/quality-rules/ca2007)
- [Source: TaskAwaiter.cs — ConfiguredTaskAwaiter](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Runtime/CompilerServices/TaskAwaiter.cs)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]] · [[05 — Threading and Concurrency/Topics/deadlocks|Deadlocks]] · [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
