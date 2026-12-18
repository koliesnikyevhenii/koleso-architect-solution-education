---
title: "I/O Completion"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# I/O Completion

> [!summary] Коротко
> Пока идёт асинхронный I/O, **ни один поток его не ждёт** («There is no thread»). Запрос уходит в ОС, а сигнал завершения собирает небольшое число потоков-«поллеров»: **IOCP** на Windows (`GetQueuedCompletionStatusEx`), **epoll** на Linux, **kqueue** на macOS. Они переводят событие в завершение `Task`/`IValueTaskSource`, а продолжение `await` выполняется на потоке ThreadPool. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Контракт для пользователя: `await socket.ReceiveAsync(...)`/`stream.ReadAsync(...)` не блокирует поток; после завершения продолжение выполняется на потоке пула. Детали — как runtime узнаёт о завершении — зависят от ОС и вида I/O:

| | Windows | Linux | macOS |
|---|---|---|---|
| Сокеты | overlapped I/O + IOCP | non-blocking + **epoll** (`SocketAsyncEngine`) | kqueue |
| Файлы | overlapped I/O + IOCP (`FileStream` с `FileOptions.Asynchronous`) | **синхронный read/write на потоке пула** (нет общего async file I/O по умолчанию ⚠️) | так же, синхронно в пуле |
| Pipes | IOCP | epoll | kqueue |

## 2. Зачем это нужно

- Объяснить, почему 10 000 одновременных запросов к БД/HTTP не требуют 10 000 потоков — и почему sync-over-async это ломает.
- Понимать, почему **файловый** async на Linux не бесплатен (занимает поток пула на время операции) — важно для сервисов, читающих много файлов (медиа, импорт).
- Диагностировать задержки: перегруженные поллеры, inline-продолжения на I/O-потоках, starvation пула.

## 3. Как работает под капотом

**Windows (IOCP):** сокет/файл привязан к порту завершения runtime (`ThreadPool.BindHandle`). `WSARecv`/`ReadFile` с `OVERLAPPED` возвращают `ERROR_IO_PENDING`. Ядро по завершении кладёт пакет в порт. С **.NET 7** portable ThreadPool использует выделенные потоки-поллеры IOCP, которые достают пакеты пачками (`GetQueuedCompletionStatusEx`) и **ставят обработку в очередь worker-потоков** ⚠️ (детали распределения менялись в .NET 6–8). Колбэк завершения находит `NativeOverlapped` → объект операции (`SocketAsyncEventArgs`/`AwaitableSocketAsyncEventArgs`) → `SetResult` → продолжение await.

**Linux (epoll):** `SocketAsyncEngine` — несколько engine'ов (число зависит от числа ядер ⚠️), каждый со своим epoll fd и потоком, вызывающим `epoll_wait`. Сокеты non-blocking: операция сначала пробуется синхронно (`recv`); при `EAGAIN` — ставится в очередь операций сокета и ждёт edge-triggered события. Поток engine'а **не выполняет пользовательский код**: он ставит обработку событий в ThreadPool (`IThreadPoolWorkItem`). Опция `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` — выполнять продолжения прямо на потоке epoll (меньше задержка, риск блокировки поллера; используется в бенчмарках TechEmpower).

**Kestrel:** поверх сокетов — `System.IO.Pipelines`; чтение сокета пишет в `PipeWriter`, приложение читает `PipeReader.ReadAsync` → `ValueTask` без аллокаций. Планировщик продолжений Kestrel настраивается (`IOQueue`).

**Файлы:** .NET 6 переписал `FileStream` (strategy-based): на Windows — настоящий overlapped I/O + `RandomAccess` API; на Unix — `RandomAccess.ReadAtOffsetAsync` выполняет `pread` в пуле.

## 4. История и сравнение платформ

- **.NET Framework:** отдельные «I/O completion threads» пула (видны в `ThreadPool.GetAvailableThreads(out worker, out io)`), native-реализация пула.
- **.NET Core 2.x:** `SocketAsyncEngine` на epoll для Linux.
- **.NET 6:** managed portable ThreadPool по умолчанию на всех ОС; `FileStream` rewrite.
- **.NET 7:** IOCP-обработка на Windows интегрирована в portable ThreadPool.
- **io_uring:** ⚠️ обсуждался/прототипировался в dotnet/runtime, по состоянию на .NET 11 не включён по умолчанию — проверь release notes перед утверждениями.

## 5. Пример C# / IL

```csharp
// Наблюдаем: сколько потоков нужно для 1000 одновременных I/O-ожиданий
var http = new HttpClient();
ThreadPool.GetMinThreads(out var minW, out _);
Console.WriteLine($"min worker = {minW}, threads now = {ThreadPool.ThreadCount}");

var tasks = Enumerable.Range(0, 1000)
    .Select(_ => http.GetAsync("http://localhost:5000/delay/2000"));   // сервер отвечает через 2 c
var sw = Stopwatch.StartNew();
await Task.WhenAll(tasks);
Console.WriteLine($"{sw.ElapsedMilliseconds} ms, peak threads ~ {ThreadPool.ThreadCount}");
// Ожидание: ~2000 ms и число потоков порядка числа ядер, а не 1000

// Sync-over-async: тот же сценарий, но .Result внутри Task.Run -> рост потоков и задержка
```

Наблюдение: `dotnet-counters monitor System.Runtime` — `ThreadPool Thread Count` почти не растёт в async-варианте; в sync-over-async растёт медленно (hill climbing ~1–2 потока/сек ⚠️) и общее время многократно больше.

## 6. Схема

```mermaid
sequenceDiagram
    participant App as Code (await ReceiveAsync)
    participant RT as Socket / SocketAsyncEngine
    participant K as Kernel (IOCP / epoll)
    participant P as Poller thread
    participant W as ThreadPool worker
    App->>RT: ReceiveAsync
    RT->>K: overlapped recv / try recv -> EAGAIN, register
    RT-->>App: pending ValueTask (thread is free)
    K-->>P: completion packet / epoll event
    P->>W: queue work item
    W->>RT: complete operation -> SetResult
    W->>App: continuation (MoveNext) on worker
```

## 7. Частые ошибки

- «Асинхронный» файловый I/O на Linux считать бесплатным — он занимает поток пула; для массового чтения файлов ограничивай параллелизм.
- `FileStream` без `FileOptions.Asynchronous`/`useAsync: true` на Windows → `ReadAsync` эмулируется через пул.
- Блокирующий код в продолжении после `await ReceiveAsync` — блокирует worker'а, а при inline-completions — поллер.
- Путать «I/O threads» из `GetAvailableThreads` (.NET Framework-модель) с поллерами современного .NET.
- `Task.Run(() => File.ReadAllText(...))` в ASP.NET Core «для асинхронности» — тот же поток пула, только хуже.

## 8. Применение в проектах

- **ASP.NET Core:** Kestrel + Pipelines — продолжения на worker-потоках; capacity определяется числом одновременно **выполняющихся** (а не ждущих) запросов. Sync-over-async превращает ожидание в занятый поток.
- **Микросервисы:** в контейнере с 1–2 vCPU пул маленький; один блокирующий вызов к брокеру/БД на поток быстро даёт starvation. Мониторь `threadpool-queue-length`.
- **Umbraco:** медиа на локальном диске/Azure Blob — Blob-клиент сетевой (epoll/IOCP), локальный диск на Linux — пул; при массовой генерации thumbnails (ImageSharp) ограничивай параллелизм.

> [!tip] Архитектору
> Ёмкость async-сервиса = CPU + число **занятых** потоков, а не число соединений. Сетевой I/O масштабируется почти бесплатно, файловый на Linux — нет: учитывай это при выборе хранилища (blob vs локальный диск).

## 9. Практическое задание

1. Запусти пример с локальным сервером задержки (Minimal API `await Task.Delay(ms)`); снимай `dotnet-counters monitor -n Client System.Runtime`.
2. Linux/WSL: `strace -f -e epoll_wait,recvfrom -p <pid>` — найди потоки `SocketAsyncEngine` и их вызовы.
3. `dotnet-trace collect (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` во время 1000 одновременных запросов — убедись, что потоки не стоят в блокирующих вызовах.
4. Лаба [[11 — Practical Labs/10--threadpool-starvation]] — sync-over-async vs async.

## 10. Senior/Lead вопросы

- Где выполняется продолжение после завершения сокетного чтения на Linux и почему не на потоке epoll?
- Почему async-чтение файла на Linux всё равно занимает поток?
- Что даёт `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS` и чем рискуешь?

## 11. Официальные источники

- [Stephen Cleary — There Is No Thread](https://blog.stephencleary.com/2013/11/there-is-no-thread.html)
- [Performance Improvements in .NET 6 — FileStream, ThreadPool](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-6/)
- [Performance Improvements in .NET 7 — IOCP in portable thread pool](https://devblogs.microsoft.com/dotnet/performance_improvements_in_net_7/)
- [Source: SocketAsyncEngine.Unix.cs](https://source.dot.net/#System.Net.Sockets/System/Net/Sockets/SocketAsyncEngine.Unix.cs)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]] · [[05 — Threading and Concurrency/Topics/threadpool-starvation|ThreadPool Starvation]] · [[06 — Async Internals/Topics/continuations|Continuations]]
- Pipelines на практике: [[High-Performance Data Processing в .NET — курс/03 — Потоковый I-O — Stream, Pipelines, IAsyncEnumerable|HPDP 03 — Потоковый I/O]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
