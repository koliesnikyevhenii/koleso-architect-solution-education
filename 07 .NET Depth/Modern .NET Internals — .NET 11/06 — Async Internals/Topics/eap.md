---
title: "EAP"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# EAP

> [!summary] Коротко
> **Event-based Asynchronous Pattern** (.NET 2.0): метод `XxxAsync(args, userState)` + событие `XxxCompleted` с `AsyncCompletedEventArgs` + `CancelAsync`. Ключевая идея — событие поднимается в **захваченном `SynchronizationContext`**, т.е. на UI-потоке. Это удобно для WinForms и опасно для серверов. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Контракт EAP:
- `void DownloadStringAsync(Uri uri, object? userState)` — старт, возвращает `void`.
- `event DownloadStringCompletedEventHandler DownloadStringCompleted` — завершение; в args: `Result`, `Error`, `Cancelled`, `UserState`. Обращение к `Result` при `Error != null` бросает `TargetInvocationException`.
- `CancelAsync()` — кооперативная отмена.
- Опционально `ProgressChanged`.

Implementation detail — механизм маршалинга: `AsyncOperationManager.CreateOperation(userState)` захватывает `SynchronizationContext.Current` (или создаёт дефолтный, который пушит в ThreadPool), а `AsyncOperation.PostOperationCompleted` делает `SynchronizationContext.Post`.

Примеры в BCL: `WebClient`, `BackgroundWorker`, `SmtpClient.SendAsync`, `Ping.SendAsync`, `SoundPlayer.LoadAsync`, сгенерированные WCF/ASMX-прокси.

## 2. Зачем это нужно

- Понимать, откуда в UI-приложениях взялась привычка «продолжение на UI-потоке» — `await` унаследовал это через `SynchronizationContext`.
- Мигрировать legacy: `WebClient` помечен obsolete (SYSLIB0014, .NET 6) → `HttpClient`.
- Писать мост EAP → Task без утечек обработчиков событий.

## 3. Как работает под капотом

1. `XxxAsync` создаёт `AsyncOperation` (захват `SynchronizationContext`).
2. Работа запускается: либо настоящий async I/O, либо (часто!) делегат на потоке пула — многие EAP-реализации внутри просто блокирующие.
3. По завершении вызывается `asyncOp.PostOperationCompleted(callback, args)` → `SynchronizationContext.Post` → обработчик события на UI-потоке (WinForms `WindowsFormsSynchronizationContext` → `Control.BeginInvoke`, WPF `DispatcherSynchronizationContext`) или на ThreadPool, если контекста не было.
4. Для отслеживания outstanding-операций контекст получает `OperationStarted/OperationCompleted` — так legacy ASP.NET (`AspNetSynchronizationContext`) не завершал запрос, пока EAP-операция жива.

## 4. История и сравнение платформ

- **.NET Framework 2.0:** EAP — рекомендуемый паттерн для компонентов (особенно UI); `BackgroundWorker`.
- **.NET 4.5:** TAP (Task-based) объявлен рекомендованным; EAP — legacy.
- **.NET Core / .NET 5+:** EAP-типы есть для совместимости; `WebClient` obsolete с .NET 6.
- **.NET 11:** новых EAP-API нет; модель интересна как предок `SynchronizationContext`-семантики `await`.

## 5. Пример C# / IL

```csharp
// Мост EAP -> Task без утечки обработчика
static Task<string> DownloadAsync(WebClient wc, Uri uri, CancellationToken ct)
{
    var tcs = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    DownloadStringCompletedEventHandler? h = null;
    h = (_, e) =>
    {
        if (e.UserState != tcs) return;                 // чужая операция на том же клиенте
        wc.DownloadStringCompleted -= h;                // отписка обязательна
        if (e.Error is not null) tcs.TrySetException(e.Error);
        else if (e.Cancelled) tcs.TrySetCanceled(ct);
        else tcs.TrySetResult(e.Result);
    };
    wc.DownloadStringCompleted += h;
    using var reg = ct.Register(wc.CancelAsync);       // ⚠️ упрощение: reg живёт до конца метода
    wc.DownloadStringAsync(uri, tcs);                   // userState = tcs для корреляции
    return tcs.Task;
}
```

Наблюдение: `RunContinuationsAsynchronously` защищает от того, что продолжения `await` выполнятся *внутри* обработчика события (на UI-потоке или внутри `WebClient`). ⚠️ Регистрацию отмены корректнее освобождать в обработчике завершения, а не через `using` в синхронной части метода.

## 6. Схема

```mermaid
sequenceDiagram
    participant UI as UI thread
    participant C as Component
    participant AO as AsyncOperation
    participant W as Worker / IO
    UI->>C: XxxAsync(args, state)
    C->>AO: CreateOperation (capture SyncContext)
    C->>W: start work
    W-->>AO: PostOperationCompleted
    AO->>UI: SyncContext.Post -> XxxCompleted event
```

## 7. Частые ошибки

- Запуск второй операции на том же объекте до завершения первой (`WebClient` бросает `NotSupportedException`).
- Подписка на событие в цикле без отписки → множественные вызовы и утечки.
- Ждать `XxxCompleted` через `ManualResetEvent.WaitOne()` на UI-потоке → **deadlock**: событие постится в тот же заблокированный поток.
- Использовать EAP-компоненты в ASP.NET Core как «асинхронные» — многие внутри блокируют поток пула.

## 8. Применение в проектах

- **ASP.NET Core:** `SynchronizationContext` нет → события придут на ThreadPool; никакой UI-магии. Используй только через TCS-мост.
- **Микросервисы:** EAP-клиенты (старые SOAP-прокси) заменяй на TAP-генерацию (`dotnet-svcutil` создаёт Task-методы).
- **Umbraco:** в кастомных пакетах для v7/v8 встречались `WebClient`/`SmtpClient.SendAsync`; в v10+ используй `IEmailSender`/`HttpClient` через DI.

> [!tip] Архитектору
> EAP показывает цену «магического» контекста продолжения: удобство для UI, но связность с потоком. В серверной архитектуре контекст продолжения должен быть явным (или отсутствовать).

## 9. Практическое задание

1. WinForms-приложение (.NET 11, `dotnet new winforms`): `BackgroundWorker.RunWorkerAsync`, в `RunWorkerCompleted` выведи `Environment.CurrentManagedThreadId` — совпадёт с UI-потоком.
2. То же в консоли — поток пула. Объясни разницу через `SynchronizationContext.Current`.
3. Воспроизведи deadlock: в обработчике кнопки `DownloadAsync(...).Result`. Затем убери `.Result` и используй `await`.

## 10. Senior/Lead вопросы

- Почему EAP плохо компонуется (WhenAll, retry, timeout)?
- Как EAP повлиял на поведение `await` по умолчанию и на появление `ConfigureAwait(false)`?
- Что делает `OperationStarted/OperationCompleted` у `SynchronizationContext` и зачем это было legacy ASP.NET?

## 11. Официальные источники

- [Event-based Asynchronous Pattern (EAP)](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/event-based-asynchronous-pattern-eap)
- [Interop: EAP and TAP](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/tasks-and-the-event-based-asynchronous-pattern-eap)
- [AsyncOperationManager](https://learn.microsoft.com/en-us/dotnet/api/system.componentmodel.asyncoperationmanager)
- [SYSLIB0014 — WebClient obsolete](https://learn.microsoft.com/en-us/dotnet/fundamentals/syslib-diagnostics/syslib0014)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]] · [[06 — Async Internals/Topics/configureawait|ConfigureAwait]] · [[06 — Async Internals/Topics/apm--begin-end|APM]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
