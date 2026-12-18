---
title: "APM — Begin/End"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# APM — Begin/End

> [!summary] Коротко
> **Asynchronous Programming Model** (.NET 1.0): пара методов `BeginXxx(args, AsyncCallback, object state) → IAsyncResult` и `EndXxx(IAsyncResult) → result`. Сегодня это legacy, но он живёт в `Stream`, `Socket`, `SqlCommand`, WCF и в мостах `Task.Factory.FromAsync` / `TaskToAsyncResult`. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Контракт APM:
- `BeginXxx` **запускает** операцию и сразу возвращает `IAsyncResult` (`IsCompleted`, `AsyncWaitHandle`, `AsyncState`, `CompletedSynchronously`).
- По завершении вызывается `AsyncCallback(IAsyncResult)` — на произвольном потоке (обычно поток пула / I/O completion).
- `EndXxx` вызывается **ровно один раз**: возвращает результат или бросает исключение операции; если операция не завершена — блокирует.

Что implementation detail: на каком потоке вызван callback, создаётся ли `WaitHandle` (лениво, только при обращении к `AsyncWaitHandle`).

## 2. Зачем это нужно

- Читать и мигрировать legacy-код (.NET Framework, WCF, старые ADO.NET-паттерны).
- Реализовывать APM-фасад поверх `Task` для библиотек, которые ещё ждут `IAsyncResult` (некоторые старые pipeline-интерфейсы, `Stream`-наследники).
- Понимать симптом: «CompletedSynchronously = true → callback вызван на том же стеке → stack overflow при рекурсивном чтении в цикле». Это та же проблема, которую async/await решает через sync fast path без рекурсии.

## 3. Как работает под капотом

Цепочка для `FileStream.BeginRead` на Windows в .NET Framework: `BeginRead` → overlapped `ReadFile` с `NativeOverlapped` → IOCP → поток I/O completion пула → `AsyncCallback`. В **современном .NET** почти все `BeginXxx` в BCL реализованы *поверх Task*: `Stream.BeginRead` вызывает `ReadAsync` и оборачивает `Task` через внутренний `TaskToAsyncResult` (публичный с .NET 8: `System.Threading.Tasks.TaskToAsyncResult.Begin/End/Unwrap`). То есть направление моста инвертировалось: раньше Task строился над APM, теперь APM — над Task.

`Task` сам реализует `IAsyncResult`, поэтому `Task` можно вернуть из `BeginXxx`, если `AsyncState` совпадает с переданным `state` (иначе нужна обёртка — именно это делает `TaskToAsyncResult`).

`Delegate.BeginInvoke/EndInvoke` (APM над любым делегатом через remoting) в .NET Core+ **не поддерживается** — `PlatformNotSupportedException`.

## 4. История и сравнение платформ

- **.NET Framework 1.0–4.x:** основной async-паттерн BCL; `ThreadPool.BindHandle`, I/O completion threads.
- **.NET 4.0:** `Task.Factory.FromAsync` — мост APM → Task.
- **.NET Core 3.0:** `Delegate.BeginInvoke` убран.
- **.NET 8:** `TaskToAsyncResult` стал публичным — официальный способ реализовать APM поверх Task.
- **.NET 11:** APM-методы остаются для совместимости, новые API не получают Begin/End.

## 5. Пример C# / IL

```csharp
// Мост APM → Task (потребление legacy)
Task<int> ReadLegacyAsync(Stream s, byte[] buf) =>
    Task.Factory.FromAsync(s.BeginRead, s.EndRead, buf, 0, buf.Length, state: null);

// Мост Task → APM (реализация legacy-контракта)
sealed class MyStream : Stream
{
    public override IAsyncResult BeginRead(byte[] b, int o, int c, AsyncCallback? cb, object? st) =>
        TaskToAsyncResult.Begin(ReadAsync(b, o, c), cb, st);
    public override int EndRead(IAsyncResult ar) => TaskToAsyncResult.End<int>(ar);
    // ... остальные члены Stream
}
```

Наблюдение: `FromAsync` не блокирует поток — он передаёт свой callback в `BeginRead` и завершает внутренний `Task` в нём. Вариант `Task.Run(() => s.EndRead(s.BeginRead(...)))` блокирует поток пула на всё время I/O.

## 6. Схема

```mermaid
sequenceDiagram
    participant C as Caller
    participant S as Stream
    participant OS as IOCP / epoll
    participant TP as ThreadPool
    C->>S: BeginRead(buf, callback, state)
    S->>OS: overlapped read
    S-->>C: IAsyncResult
    OS-->>TP: completion packet
    TP->>C: callback(IAsyncResult)
    C->>S: EndRead(ar) -> bytes or exception
```

## 7. Частые ошибки

- Не вызвать `EndXxx` → утечка ресурсов (`WaitHandle`, overlapped) и проглоченные исключения.
- Вызвать `EndXxx` на потоке UI сразу после `BeginXxx` → синхронная блокировка.
- Игнорировать `CompletedSynchronously` в цикле чтения → рекурсия callback'ов и stack overflow.
- Обращаться к `AsyncWaitHandle` без нужды → аллокация kernel-объекта.
- Возвращать из `BeginXxx` чужой `Task` с неверным `AsyncState`.

## 8. Применение в проектах

- **ASP.NET Core:** APM не нужен; если сторонняя библиотека отдаёт только Begin/End — один адаптер через `FromAsync` в инфраструктурном слое.
- **Микросервисы:** старые SDK (SOAP-прокси, сгенерированные `svcutil` с `/async`) — оборачивай и покрывай таймаутом (`WaitAsync(timeout, ct)`), так как APM не знает `CancellationToken`.
- **Umbraco:** в v8 (.NET Framework) встречались `BeginExecuteReader` в кастомных репозиториях; при переходе на v13+/v17 заменяй на `ExecuteReaderAsync`.

> [!tip] Архитектору
> APM — признак кода, который не умеет отмену. На границе с ним всегда добавляй timeout и политику, иначе зависшая операция держит ресурсы бесконечно.

## 9. Практическое задание

1. Возьми `FileStream` с `useAsync: true`, прочитай файл через `FromAsync(BeginRead, EndRead)` и через `ReadAsync`. В `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x10000` (ThreadPool) сравни число рабочих элементов.
2. Реализуй `BeginRead/EndRead` через `TaskToAsyncResult` и проверь, что `ar.AsyncState` равен переданному `state`.
3. Вызови `EndRead` дважды — запиши, какое исключение получил.

## 10. Senior/Lead вопросы

- Почему современный BCL реализует APM поверх Task, а не наоборот?
- Чем `CompletedSynchronously` в APM аналогичен `IsCompleted` fast path в awaiter pattern?
- Как добавить отмену к операции, контракт которой её не поддерживает?

## 11. Официальные источники

- [Asynchronous Programming Model (APM)](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/asynchronous-programming-model-apm)
- [Interop with other asynchronous patterns and types](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/interop-with-other-asynchronous-patterns-and-types)
- [TaskToAsyncResult API](https://learn.microsoft.com/en-us/dotnet/api/system.threading.tasks.tasktoasyncresult)
- [.NET Source Browser — Stream.BeginRead](https://source.dot.net/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/history-of-asynchronous-programming-in-net|History]] · [[06 — Async Internals/Topics/eap|EAP]] · [[06 — Async Internals/Topics/i-o-completion|I/O Completion]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
