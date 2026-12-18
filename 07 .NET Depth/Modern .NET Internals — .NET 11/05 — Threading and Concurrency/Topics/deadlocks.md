---
title: "Deadlocks"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Deadlocks

> [!summary] Коротко
> **Deadlock** — набор потоков/задач, каждый из которых ждёт ресурс, удерживаемый другим из набора; прогресса нет никогда. Условия Коффмана: mutual exclusion, hold-and-wait, no preemption, **circular wait**. В .NET встречаются: lock ordering, **sync-over-async с SynchronizationContext**, async-deadlock на `SemaphoreSlim`, type initializer deadlock, deadlock в БД. CLR **не обнаруживает** managed deadlock'и автоматически.

> [!tip] Архитектору
> Ломай **circular wait** правилами: глобальный порядок захвата, никаких вызовов «чужого» кода под lock, никаких блокировок на async, таймауты на все ожидания (lock → `TryEnter`, БД → `lock_timeout`, HTTP → deadline). В распределённых системах вместо distributed deadlock'ов — саги и таймауты.

## 1. Что это такое

Типы в .NET:
1. **Lock ordering:** поток 1 держит A и ждёт B, поток 2 держит B и ждёт A.
2. **Sync-over-async + SyncContext:** UI-поток / ASP.NET classic вызывает `.Result`, продолжение `await` хочет вернуться на тот же (занятый) контекст → ждут друг друга ([[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]]).
3. **Async self-deadlock:** не-reentrant `SemaphoreSlim(1,1)` захвачен, вложенный вызов снова `WaitAsync` → вечное ожидание (стека потока нет — виден только через async-дамп).
4. **Exclusive scheduler / single-threaded context** + `Wait` на задаче, запланированной туда же.
5. **Type initializer (cctor) deadlock:** поток 1 в `cctor` A ждёт поток 2, который ждёт завершения `cctor` A (CLR детектирует часть циклов между cctor'ами одного потока, но не все межпоточные сценарии).
6. **БД:** две транзакции захватили строки в разном порядке; SQL Server обнаруживает и убивает жертву (ошибка **1205**), Postgres — `deadlock detected` (40P01).
7. **Distributed:** сервис A синхронно ждёт B, который синхронно ждёт A (через HTTP) при ограниченном пуле/лимитах — «распределённый deadlock» по ресурсу.

## 2. Зачем это нужно

Deadlock = зависший запрос/фоновой процесс навсегда, часто без логов и без CPU. Диагностика требует dump'а и понимания, кто чем владеет. Отличие от [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]]: starvation рассасывается со временем/снижением нагрузки, deadlock — никогда.

## 3. Как работает под капотом

- **Monitor:** владелец хранится в thin lock/SyncBlock → SOS `syncblk` показывает «owning thread» и число ожидающих — можно построить граф ожиданий.
- **SyncContext deadlock (WinForms/WPF/ASP.NET classic):**
  1. UI-поток: `var s = GetAsync().Result;` — блокируется.
  2. `GetAsync` внутри: `await http.GetStringAsync(...)` захватил `SynchronizationContext` → продолжение будет `Post`-нуто в UI-очередь.
  3. UI-поток заблокирован → очередь не обрабатывается → продолжение не выполнится → `.Result` не вернётся.
  Решения: async all the way; `ConfigureAwait(false)` **во всей цепочке** библиотеки (одного места недостаточно).
- **ASP.NET Core:** SyncContext нет → классический вариант не воспроизводится, но тот же код вызывает starvation.
- **Lock ordering:** CLR не ведёт граф ожидания для Monitor; есть только `TryEnter(timeout)`.
- **БД:** lock manager строит wait-for graph и периодически ищет циклы (SQL Server — каждые ~5 s, адаптивно ⚠️).

## 4. История и сравнение платформ

- **.NET Framework:** SyncContext-deadlock — самый частый async-баг 2012–2018 (ASP.NET `AspNetSynchronizationContext`, UI).
- **ASP.NET Core (2016+):** без SyncContext; Blazor Server и WinUI/WPF/MAUI всё ещё имеют контекст.
- **.NET 8:** `ConfigureAwaitOptions` (`SuppressThrowing`, `ForceYielding`) — не про deadlock напрямую, но расширили контроль продолжений.
- **Java:** `ThreadMXBean.findDeadlockedThreads()` — JVM умеет находить циклы в мониторах; в .NET встроенного аналога нет (WinDbg/SOS `!dlk` в SOSEX для Framework).
- **Go:** runtime паникует «all goroutines are asleep — deadlock!» только когда **все** спят.

## 5. Пример C# / IL

```csharp
// 1) Lock ordering deadlock + лечение порядком
sealed class Account(int id) { public readonly int Id = id; public decimal Balance; public readonly Lock Gate = new(); }

static void TransferBad(Account from, Account to, decimal amount)
{
    lock (from.Gate) { Thread.Sleep(1); lock (to.Gate) { from.Balance -= amount; to.Balance += amount; } }
}
static void TransferGood(Account from, Account to, decimal amount)
{
    var (first, second) = from.Id < to.Id ? (from, to) : (to, from);   // глобальный порядок
    lock (first.Gate) lock (second.Gate) { from.Balance -= amount; to.Balance += amount; }
}

var a = new Account(1); var b = new Account(2);
var t1 = Task.Run(() => { for (int i = 0; i < 1000; i++) TransferBad(a, b, 1); });
var t2 = Task.Run(() => { for (int i = 0; i < 1000; i++) TransferBad(b, a, 1); });
Console.WriteLine(Task.WaitAll([t1, t2], 3000) ? "ok" : "DEADLOCK");

// 2) Async self-deadlock (не reentrant)
var gate = new SemaphoreSlim(1, 1);
async Task OuterAsync() { await gate.WaitAsync(); try { await InnerAsync(); } finally { gate.Release(); } }
async Task InnerAsync() { await gate.WaitAsync(); try { /* ... */ } finally { gate.Release(); } } // висит вечно
```

Ожидаемое наблюдение: `TransferBad` почти всегда даёт `DEADLOCK`; `TransferGood` — `ok`. `OuterAsync()` никогда не завершается, при этом ни один поток не заблокирован (CPU 0, потоков нет в стеках) — найти можно только через `dumpasync`.

## 6. Схема

```mermaid
flowchart LR
    T1["Thread 1"] -->|holds| A(("Lock A"))
    T1 -->|waits| B(("Lock B"))
    T2["Thread 2"] -->|holds| B
    T2 -->|waits| A
    subgraph SyncContextDeadlock["UI / ASP.NET classic"]
        UI["UI thread: .Result (blocked)"] -->|"waits task"| TK["Task"]
        TK -->|"continuation Post → UI queue"| UI
    end
```

## 7. Частые ошибки

- Вызывать события/колбэки/виртуальные методы/логгер под lock (чужой код может взять другой lock).
- `.Result`/`.Wait()` в библиотеке, которую вызывают из UI/Blazor/xUnit-контекста.
- Ставить `ConfigureAwait(false)` только на первом await библиотеки.
- Бесконечные ожидания: `lock`, `Wait()`, `WaitAsync()` без таймаута/токена в инфраструктурном коде.
- Тяжёлая логика в static конструкторе (I/O, запуск задач, ожидание других потоков).
- В БД — обновлять таблицы в разном порядке в разных use-case'ах; долгие транзакции с пользовательским вводом/HTTP-вызовами внутри.

## 8. Применение в проектах

- **Диагностика:** `dotnet-dump collect -p <PID>` → `analyze`:
  - `syncblk` — владельцы Monitor-локов и ожидающие;
  - `clrstack -all` / `pstacks` ⚠️ — где ждут потоки;
  - `dumpasync` — висящие async-цепочки (async-deadlock'и без потоков);
  - для БД — SQL Server `system_health` XEvent / deadlock graph, Postgres `log_lock_waits`.
- **ASP.NET Core:** классики нет, но есть async-deadlock'и и [[05 — Threading and Concurrency/Topics/threadpool-starvation|starvation]]; Blazor Server — SyncContext есть.
- **Микросервисы:** синхронные циклические вызовы (A→B→A) при лимитах конкуренции = deadlock по ресурсам; запрещай циклы в графе зависимостей, ставь deadlines.
- **Umbraco:** SQL deadlock'и при параллельной массовой публикации/импорте (scope + `umbracoLock`) — делай импорт последовательно или батчами; кастомные notification handlers не должны синхронно ждать HTTP.

## 9. Практическое задание

1. Запусти `TransferBad`, во время зависания сними `dotnet-dump collect`, в `analyze` выполни `syncblk` и построй граф «поток → держит → ждёт».
2. Запусти `OuterAsync` и найди висящую цепочку через `dumpasync` (без `-stacks` и с ним).
3. Создай WinForms/WPF или xUnit-тест с `.Result` на async-методе без `ConfigureAwait(false)` и воспроизведи SyncContext-deadlock; исправь двумя способами.
4. В SQL Server/Postgres воспроизведи deadlock двух транзакций и найди deadlock graph.

## 10. Senior/Lead вопросы

- Перечисли условия Коффмана и какое из них проще всего ломать в коде?
- Почему в ASP.NET Core нет классического `.Result`-deadlock, но `.Result` всё равно вреден?
- Как найти async-deadlock, если ни один поток не заблокирован?
- Как избегать deadlock'ов в БД архитектурно?

## 11. Официальные источники

- [dotnet-dump (syncblk, dumpasync)](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)
- Stephen Cleary — *Don't Block on Async Code* (blog, 2012)
- [ConfigureAwait FAQ — Stephen Toub](https://devblogs.microsoft.com/dotnet/configureawait-faq/)
- [SQL Server deadlocks guide](https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-deadlocks-guide)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/monitor|Monitor]] · [[05 — Threading and Concurrency/Topics/synchronizationcontext|SynchronizationContext]] · [[05 — Threading and Concurrency/Topics/semaphoreslim|SemaphoreSlim]]
- [[06 — Async Internals/Topics/configureawait|ConfigureAwait]]
- [[Race condition]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл и нашёл в dump lock-ordering и async deadlock.
- [ ] Могу объяснить SyncContext-deadlock по шагам.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
