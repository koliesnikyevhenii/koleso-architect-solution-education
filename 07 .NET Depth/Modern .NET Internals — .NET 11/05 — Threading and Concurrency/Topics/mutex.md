---
title: "Mutex"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Mutex

> [!summary] Коротко
> `System.Threading.Mutex` — **kernel-level** взаимное исключение (`WaitHandle`), которое может быть **именованным** и работать **между процессами на одной машине**. Каждая операция — syscall (микросекунды против наносекунд у `lock`), есть thread affinity и состояние **abandoned**. Между машинами/подами Mutex бесполезен — нужен distributed lock.

> [!tip] Архитектору
> Реальные сценарии — single-instance приложение, координация процессов на одном хосте (агент + updater), доступ к общему файлу. Если в дизайне сервиса в k8s/кластере появился Mutex — это красный флаг: инстансы на разных нодах его не видят.

## 1. Что это такое

- `new Mutex(initiallyOwned, name, out createdNew)`, `Mutex.OpenExisting`, `WaitOne(timeout)`, `ReleaseMutex()`.
- Наследник `WaitHandle` → можно `WaitHandle.WaitAny/WaitAll` с другими handle.
- **Thread affinity:** освободить может только поток-владелец (иначе `ApplicationException`). Reentrant (счётчик рекурсии).
- **Abandoned:** владелец завершился, не освободив → следующий `WaitOne` получает владение **и** `AbandonedMutexException` — сигнал, что защищённые данные могут быть неконсистентны.
- Имена на Windows: `Global\name` (все сессии), `Local\name` (сессия, по умолчанию).

## 2. Зачем это нужно

Нужен там, где `lock` не достаёт: другой процесс. Понимание цены (syscall) и affinity объясняет, почему Mutex нельзя использовать в async-коде и в hot path.

## 3. Как работает под капотом

- **Windows:** `CreateMutexEx`/`OpenMutex` — объект ядра; `WaitOne` → `WaitForSingleObjectEx` (поток переходит в preemptive GC mode и блокируется в ядре). Владение, abandonment и рекурсию ведёт ядро.
- **Linux/macOS:** в ОС нет именованных кросс-процессных mutex с abandonment-семантикой, поэтому CoreCLR (PAL) реализует их сам: состояние в shared memory файле (`/tmp/.dotnet/shm/...` ⚠️ путь может отличаться) + `pthread_mutex` с `PTHREAD_PROCESS_SHARED` и robust-атрибутом либо file lock (`flock`) для обнаружения abandonment. Безымянный Mutex на Unix — внутрипроцессная эмуляция.
- **.NET 11:** в release notes runtime — reliability fix: «Sharing Unix named mutexes with older .NET processes no longer causes spurious abandoned-mutex errors» — признак, что реализация Unix named mutex в .NET 11 менялась ⚠️ (проверь детали в dotnet/runtime PR, если используешь межпроцессный mutex между процессами на разных версиях .NET).
- Стоимость: каждый `WaitOne`/`ReleaseMutex` — переход в ядро, ~0.5–several µs неконкурентно (порядок, измерь).

## 4. История и сравнение платформ

- **.NET Framework:** только Windows; `MutexSecurity` (ACL) для `Global\`.
- **.NET Core 1–2:** именованные mutex на Unix появились не сразу ⚠️; ACL вынесены в `System.Threading.AccessControl` (`MutexAcl.Create`, Windows only).
- **.NET 11:** fix совместимости named mutex на Unix (см. выше).
- Альтернативы: `Semaphore` (kernel, без affinity, тоже named), `EventWaitHandle`, `FileStream` с `FileShare.None` как межпроцессный lock, `flock`.

## 5. Пример C# / IL

```csharp
// Single-instance приложение + корректная обработка abandoned.
const string Name = @"Global\MyCompany.MyTool.SingleInstance";

using var mutex = new Mutex(initiallyOwned: false, Name, out bool createdNew);
bool owned = false;
try
{
    try { owned = mutex.WaitOne(TimeSpan.Zero); }
    catch (AbandonedMutexException)
    {
        owned = true;   // владение получено, но прошлый процесс упал
        Console.WriteLine("Previous instance crashed — validating shared state…");
    }

    if (!owned) { Console.WriteLine("Already running"); return; }
    Console.WriteLine("Working… press Enter");
    Console.ReadLine();
}
finally
{
    if (owned) mutex.ReleaseMutex();   // тот же поток, что и WaitOne!
}
```

❌ Async-ловушка:
```csharp
mutex.WaitOne();
await DoAsync();          // продолжение на другом потоке
mutex.ReleaseMutex();     // ApplicationException: object synchronization method was called from an unsynchronized block
```

Ожидаемое наблюдение: второй экземпляр печатает «Already running»; если убить первый через Task Manager, следующий запуск получит `AbandonedMutexException`.

## 6. Схема

```mermaid
flowchart LR
    P1["Process A thread"] -->|"WaitOne → syscall"| K[("Kernel mutex<br/>Global\\name")]
    P2["Process B thread"] -->|"WaitOne (blocks)"| K
    K -->|"owner died"| AB["Abandoned → next waiter owns + AbandonedMutexException"]
    POD1["Pod 1 (node X)"] -.-x|"не видит"| POD2["Pod 2 (node Y)"]
    POD1 --> DL["Distributed lock: Redis / Postgres advisory / SQL sp_getapplock"]
    POD2 --> DL
```

## 7. Частые ошибки

- Mutex для синхронизации внутри процесса — в 100× дороже `lock`/`Lock`.
- `await` между `WaitOne` и `ReleaseMutex` (affinity).
- Игнорировать `AbandonedMutexException` или ловить его как «ошибку» и не брать владение.
- Не освобождать в `finally`; `Dispose` не освобождает владение.
- Использовать Mutex «для защиты от двойного запуска job» в нескольких репликах сервиса.
- На Linux в контейнерах `/tmp` не общий между контейнерами → «межпроцессный» mutex не работает между контейнерами.

## 8. Применение в проектах

- **ASP.NET Core:** почти никогда. Исключение — один хост с несколькими процессами (IIS web garden ⚠️, sidecar на том же volume).
- **Микросервисы:** для «только один инстанс выполняет X» — distributed lock (`DistributedLock` NuGet от madelson: Postgres/SQL Server/Redis/Azure Blob), leader election (k8s Lease), или идемпотентность + очередь. См. `[[Distributed Locks]]`.
- **Umbraco:** load-balanced Umbraco использует SQL distributed locks (`IDistributedLockingMechanism`, таблица `umbracoLock`) и SchedulingPublisher/Subscriber роли — не Mutex ⚠️ (имена ролей проверь в docs для своей версии).

## 9. Практическое задание

1. Запусти пример дважды; затем убей первый процесс и запусти снова — поймай `AbandonedMutexException`.
2. BenchmarkDotNet: `Mutex.WaitOne/ReleaseMutex` vs `lock` vs `SemaphoreSlim.Wait/Release` (неконкурентно). Запиши ns/op на Windows и Linux (WSL/Docker).
3. Воспроизведи async-ловушку и прочти текст исключения.
4. Набросай ADR: «как гарантировать единственный запуск nightly job при 3 репликах» — Mutex vs distributed lock vs Hangfire/TickerQ (`[[TickerQ]]`).

## 10. Senior/Lead вопросы

- Чем Mutex отличается от Semaphore(1) и `lock`?
- Что означает abandoned и как на это реагировать?
- Как устроен named mutex на Linux, если ядро не даёт такого примитива?
- Почему Mutex не решает задачу эксклюзивного выполнения в кластере?

## 11. Официальные источники

- [Mutex class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.mutex)
- [Mutexes — overview](https://learn.microsoft.com/en-us/dotnet/standard/threading/mutexes)
- [.NET 11 runtime what's new — Reliability fixes](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/semaphoreslim|SemaphoreSlim]] · [[05 — Threading and Concurrency/Topics/monitor|Monitor]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Поймал abandoned mutex.
- [ ] Записал различия между Windows и Unix.
- [ ] Могу объяснить, почему Mutex ≠ distributed lock.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
