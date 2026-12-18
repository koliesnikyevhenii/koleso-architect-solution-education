---
title: "OS Threads vs Managed Threads"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# OS Threads vs Managed Threads

> [!summary] Коротко
> В CoreCLR `System.Threading.Thread` — это **1:1 обёртка над потоком ОС** плюс runtime-состояние (GC mode, Thread Local Storage, ExecutionContext, alloc context). Поток дорогой (стек 1.5–8 MB reserve, syscalls, планировщик ОС), поэтому почти вся работа идёт через [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool]]. Глава: [[05 — Threading and Concurrency/00 — Threading and Concurrency]].

> [!tip] Архитектору
> Важно, когда кто-то предлагает «поток на клиента/соединение/очередь» или `new Thread` в сервисе: каждый поток — это память, переключения контекста и участник GC suspension. Модель .NET — **мало потоков + async**, а не green threads.

## 1. Что это такое

- **OS thread** — единица планирования ядра (Windows `CreateThread`, Linux `pthread_create` → `clone`). Имеет kernel stack, user stack, регистры, приоритет, affinity.
- **Managed thread** — объект `System.Threading.Thread` + нативная структура `Thread` в VM (`src/coreclr/vm/threads.h`). Связь в CoreCLR строго **1:1** (в .NET Framework хост, например SQL Server CLR, мог маппить managed thread на fiber — эта возможность удалена).
- Runtime хранит на потоке: `m_fPreemptiveGCDisabled` (cooperative/preemptive режим для GC), **allocation context** (кусок gen0 для bump-pointer аллокаций без lock), thread statics, текущий `ExecutionContext`/`SynchronizationContext`, данные для exception handling и stack walking.

## 2. Зачем это нужно

Понимание цены потока объясняет: почему thread-per-request не масштабируется; почему 1000 потоков в dump — симптом (обычно starvation или блокировки), а не «нагрузка»; почему GC pause растёт с числом потоков (каждый надо остановить и просканировать стек); почему `Thread.Abort` убрали.

## 3. Как работает под капотом

1. `new Thread(start)` создаёт только managed-объект; `Start()` вызывает `SetupThread`/`CreateNewThread` → ОС создаёт поток с **reserve** стека (по умолчанию **1.5 MB Windows/macOS, 8 MB Linux**; с **.NET 10** настраивается `System.Threading.DefaultStackSize` / `DOTNET_Thread_DefaultStackSize`). Commit страниц происходит лениво.
2. Новый поток регистрируется в `ThreadStore` (список всех managed threads — его обходит GC и `!threads` в SOS).
3. **GC modes.** Управляемый код работает в *cooperative* режиме: GC может остановить поток только в safepoint. При P/Invoke/блокирующем ожидании поток переходит в *preemptive* — GC не ждёт его. Остановка: GC ставит флаг `g_TrapReturningThreads`, потоки в cooperative-режиме останавливаются через **GC poll** в циклах или через **return address hijacking** (BOTR: *Threading*, *Stackwalking*). Поэтому длинный tight loop без вызовов может задерживать GC (JIT вставляет polls в циклы).
4. **Thread statics.** `[ThreadStatic]` хранятся в per-thread блоках; с **.NET 8** доступ к ним JIT инлайнит (без helper call) — заметно ускорило `ThreadLocal`-heavy код (Toub, *Performance Improvements in .NET 8*). `ThreadLocal<T>` — обёртка с поддержкой `Values` и `Dispose`, дороже `[ThreadStatic]`.
5. **Foreground vs background:** процесс живёт, пока жив хоть один foreground-поток. Потоки пула — background.
6. **Завершение:** `Thread.Abort`, `Suspend`, `Resume` в .NET Core бросают `PlatformNotSupportedException` — асинхронная инъекция исключения ломала инварианты (locks, finally). Отмена — только кооперативная (`CancellationToken`).

## 4. История и сравнение платформ

- **.NET Framework:** 1:1 по умолчанию, но CLR Hosting API позволял fibers; `Thread.Abort` + CER; AppDomain-unload делал abort потоков.
- **.NET Core 1.0–3.x:** abort удалён, AppDomain один. Thread pool был нативным (C++).
- **.NET 6+:** managed-реализация пула (portable thread pool) — см. [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]].
- **Green threads experiment (2023):** команда .NET прототипировала green threads и официально решила **не** продолжать, сделав ставку на async; в **.NET 11** развитие идёт через Runtime Async ([[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]]).
- **Java 21 virtual threads / Go goroutines** — M:N модель; в .NET аналогичная роль у async state machine + пул.

## 5. Пример C# / IL

```csharp
using System.Diagnostics;

// Цена создания потока vs постановки в пул (порядок величин, не константа)
const int N = 2_000;
var sw = Stopwatch.StartNew();
for (int i = 0; i < N; i++)
{
    var t = new Thread(static () => { }) { IsBackground = true };
    t.Start(); t.Join();
}
Console.WriteLine($"Thread create+join: {sw.Elapsed.TotalMicroseconds / N:F1} µs/op");

sw.Restart();
using var cde = new CountdownEvent(N);
for (int i = 0; i < N; i++)
    ThreadPool.UnsafeQueueUserWorkItem(static s => ((CountdownEvent)s!).Signal(), cde);
cde.Wait();
Console.WriteLine($"ThreadPool item: {sw.Elapsed.TotalMicroseconds / N:F2} µs/op");

Console.WriteLine($"Process threads: {Process.GetCurrentProcess().Threads.Count}, " +
                  $"pool threads: {ThreadPool.ThreadCount}");
```

Ожидаемое наблюдение: создание потока — десятки µs (зависит от ОС), work item — доли µs. Разница — 2–3 порядка, поэтому `new Thread` оправдан только для долгоживущих выделенных потоков (consumer loop, блокирующий legacy SDK).

## 6. Схема

```mermaid
flowchart TB
    subgraph Managed["Managed world"]
        T["System.Threading.Thread"] --> VT["VM Thread (threads.h)"]
        VT --> AC["alloc context (gen0)"]
        VT --> TS["thread statics"]
        VT --> EC["ExecutionContext / SyncContext"]
        VT --> GM["GC mode: cooperative / preemptive"]
    end
    VT -->|1:1| OS["OS thread (kernel object, stack 1.5–8 MB reserve)"]
    OS --> SCH["OS scheduler → CPU core"]
    GC["GC suspension"] -.->|"poll / hijack"| GM
```

## 7. Частые ошибки

- `new Thread` на каждое сообщение/запрос — память стеков, context switches, рост GC pause.
- Думать, что `ManagedThreadId` = OS thread id (это разные числа; OS id видно в `dotnet-dump` `threads`).
- Полагаться на `[ThreadStatic]` в async-коде: после `await` продолжение может быть на другом потоке → используйте `AsyncLocal<T>` ([[06 — Async Internals/Topics/asynclocal-t|AsyncLocal]]).
- Забывать `IsBackground = true` у служебного потока → процесс не завершается.
- Менять приоритеты потоков ради «скорости» — priority inversion и непредсказуемость.

## 8. Применение в проектах

- **ASP.NET Core:** Kestrel не держит поток на соединение; запрос — серия work items. Если в dump сотни потоков пула — ищите блокировки ([[05 — Threading and Concurrency/Topics/threadpool-starvation|Starvation]]).
- **Микросервисы:** в контейнере `Environment.ProcessorCount` учитывает CPU limit (cgroups); сотни потоков на 1–2 vCPU = постоянные переключения контекста.
- **Umbraco:** фоновые задачи (`IRecurringBackgroundJob`/hosted services) работают на пуле; выделенный поток нужен только для долгого блокирующего цикла (например, синхронный SDK внешней системы).

## 9. Практическое задание

1. Запусти пример выше в Release на .NET 11 (`dotnet run -c Release`), запиши µs/op на Windows и в Linux-контейнере (`docker run --cpus=2 mcr.microsoft.com/dotnet/sdk:11.0`).
2. Создай 500 потоков с `Thread.Sleep(Timeout.Infinite)`, сними `dotnet-counters monitor -p <PID> --counters System.Runtime` и `dotnet-dump collect -p <PID>`; в `dotnet-dump analyze` выполни `threads` и `clrstack -all | head`. Наблюдай: Working Set/committed memory и что стеки reserve ≠ commit.
3. Сравни GC pause (`dotnet-counters`: `dotnet.gc.pause.time`) с 10 и 500 спящими потоками при одинаковом аллокационном давлении.

## 10. Senior/Lead вопросы

- Почему CoreCLR отказался от `Thread.Abort` и чем это заменено?
- Что такое cooperative/preemptive GC mode и при чём тут P/Invoke?
- Когда выделенный поток лучше пула? (долгий блокирующий цикл, real-time-ish обработка, STA COM)
- Почему .NET не пошёл по пути virtual threads, как Java?

## 11. Официальные источники

- [BOTR — Threading](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/threading.md)
- [Threading config settings (DefaultStackSize, .NET 10)](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/threading)
- [Managed threading basics](https://learn.microsoft.com/en-us/dotnet/standard/threading/managed-threading-basics)
- [Green threads experiment results (dotnet/runtimelab)](https://github.com/dotnet/runtimelab/issues/2398) ⚠️ ссылку на issue перепроверь

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/threadpool-internals|ThreadPool Internals]]
- [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
