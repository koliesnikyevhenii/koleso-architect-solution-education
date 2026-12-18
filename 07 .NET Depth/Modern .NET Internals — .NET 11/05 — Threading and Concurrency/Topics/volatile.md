---
title: "Volatile"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Volatile

> [!summary] Коротко
> В .NET «volatile» = **упорядочивание**, а не «свежесть» и не атомарность. `Volatile.Read` — **acquire** (последующие обращения не переедут выше), `Volatile.Write` — **release** (предыдущие не переедут ниже). C#-keyword `volatile` просто заставляет компилятор эмитить IL-префикс `volatile.` на каждом доступе к полю. Главный практический эффект — JIT **не может закэшировать/выкинуть** чтение (polling loop) и не переставит публикацию.

> [!tip] Архитектору
> Если в code review видишь `volatile` — спроси «какой инвариант он защищает?». В 90% случаев правильнее `lock`, `Interlocked` или immutable snapshot. `volatile` уместен для одного флага остановки или публикации ссылки — и только с комментарием.

## 1. Что это такое

- `Volatile.Read(ref x)` / `Volatile.Write(ref x, v)` — для `bool`, целых, `float/double`, `IntPtr`, ссылок, generic `T : class`.
- `volatile` поле (C#) — разрешено для ссылок, `int`-подобных ≤ 32 bit, enum, `IntPtr` (не для `long/double` — из-за атомарности на 32-bit).
- `Volatile.ReadBarrier()` / `Volatile.WriteBarrier()` — standalone acquire/release барьеры, упомянуты в официальном memory model ⚠️ (новый API, проверь версию появления — вероятно .NET 10).
- Официальный memory model: volatile **не** подразумевает атомарность и «немедленную видимость».

## 2. Зачем это нужно

Без volatile-семантики JIT (и CPU на слабых моделях памяти, ARM64) вправе:
- поднять чтение флага из цикла (`while (!_stop) {}` → бесконечный цикл в Release);
- переставить запись полей объекта и запись ссылки на него (на ARM64 другой поток увидит ссылку раньше данных — для **обычных** полей; публикацию нового объекта .NET гарантирует, см. Memory Model).
Отличать «работает на x64» от «правильно» — ключ к переносу на ARM64 (AWS Graviton, Azure Cobalt, Apple Silicon).

## 3. Как работает под капотом

- **IL:** `volatile.` префикс перед `ldfld/stfld/ldsfld/stsfld/ldind/stind`. Keyword `volatile` = префикс на всех доступах к полю; `Volatile.Read/Write` — intrinsics с той же семантикой для конкретного доступа.
- **JIT:** volatile-доступ — «side effect», который нельзя удалять, объединять с соседними, выносить из цикла; соседние обращения не переносятся через него в запрещённом направлении.
- **x64 (TSO):** железо и так не переставляет load-load, store-store, load-store; поэтому volatile read/write = **обычный `mov`** — стоимость только в запрете JIT-оптимизаций. Store→load reordering x64 **разрешает** — volatile его не запрещает (нужен полный барьер, см. Dekker в [[05 — Threading and Concurrency/Topics/memory-barriers|Memory Barriers]]).
- **ARM64:** `Volatile.Read` → `ldar` (или `ldapr` при наличии **RCPC** — .NET 11 поднял R2R-target Windows ARM64 до `armv8.2-a + RCPC`), `Volatile.Write` → `stlr`. Старые версии JIT могли использовать `dmb ish` + обычные load/store ⚠️.
- Стоимость: x64 — ~0 (кроме упущенных оптимизаций); ARM64 — небольшая.

## 4. История и сравнение платформ

- **ECMA-335 (2002):** volatile = acquire/release; при этом формальная модель была слабой, CLR 2.0 на x86 давал более сильные гарантии (на практике).
- **.NET Framework 4.5:** класс `Volatile` (до этого `Thread.VolatileRead/Write`, которые реализовывались через полный барьер — дороже).
- **.NET Core / ARM64 (.NET Core 3.0+, .NET 5):** реальные баги «работает на x64, ломается на ARM» сделали модель важной; **memory model spec** в dotnet/runtime формализовал гарантии.
- **Java `volatile`** сильнее: sequentially consistent (запрещает и store→load). **C++** `std::atomic` с `memory_order_acquire/release` — ближайший аналог .NET `Volatile`.

## 5. Пример C# / IL

```csharp
// Polling loop: в Release без volatile может зависнуть навсегда
sealed class Worker
{
    private bool _stop;                 // попробуй: private volatile bool _stop;
    public void Run()
    {
        long spins = 0;
        while (!_stop) spins++;         // JIT может поднять чтение _stop из цикла
        Console.WriteLine($"stopped after {spins}");
    }
    public void Stop() => _stop = true;
}

var w = new Worker();
var t = new Thread(w.Run);
t.Start();
Thread.Sleep(500);
w.Stop();
Console.WriteLine(t.Join(2000) ? "joined" : "HANG — read hoisted out of loop");

// Правильная публикация через release/acquire
sealed class Config { public int Port; public string Host = ""; }
static Config? s_cfg;
static void Publish() { var c = new Config { Port = 8080, Host = "x" }; Volatile.Write(ref s_cfg, c); }
static int ReadPort() => Volatile.Read(ref s_cfg)?.Port ?? -1;
```

Ожидаемое наблюдение: в Release + Tier1 (подожди tiering или `<TieredPGO>`/`DOTNET_TieredCompilation=0`) вариант без volatile часто печатает **HANG**. В asm (`DOTNET_JitDisasm="Run"`) видно, что `_stop` читается один раз перед циклом; с volatile — на каждой итерации. На x64 инструкция чтения та же `movzx`, разница — только в её месте.

## 6. Схема

```mermaid
flowchart TB
    subgraph Acquire["Volatile.Read (acquire)"]
        A1["volatile load"] --> A2["later loads/stores"]
        A2 -.-x|"не могут подняться выше"| A1
    end
    subgraph Release["Volatile.Write (release)"]
        R1["earlier loads/stores"] --> R2["volatile store"]
        R1 -.-x|"не могут опуститься ниже"| R2
    end
    N["Store → Load (Dekker)"] -->|"НЕ запрещено volatile"| FB["нужен full fence: Interlocked / MemoryBarrier"]
```

## 7. Частые ошибки

- `volatile int _count; _count++;` — не атомарно (load + store); нужен `Interlocked`.
- Считать, что volatile = «читаю самое свежее значение» — это про порядок; «свежесть» в смысле линеаризуемости даёт только full fence/lock.
- Делать volatile все поля «на всякий случай» — теряются оптимизации, а инварианты между полями всё равно не защищены.
- Double-checked locking без volatile/без публикации готового объекта (поля инициализировать **до** записи ссылки). В .NET безопаснее `Lazy<T>` или `LazyInitializer`.
- Ожидать, что `volatile` поле, переданное по `ref` в метод, остаётся volatile (компилятор предупреждает CS0420: семантика теряется — используй `Volatile.Read(ref ...)` внутри).

## 8. Применение в проектах

- **ASP.NET Core:** флаги «прогрет/готов» для readiness, `CancellationToken` вместо самописных stop-флагов; публикация immutable конфигурации (`IOptionsMonitor` делает это за тебя).
- **Микросервисы / ARM64:** при переезде на Graviton/Cobalt прогони stress-тесты lock-free кода — x64 маскирует ошибки порядка.
- **Umbraco:** кастомные кэши с флагом «needs rebuild» — `Volatile.Read/Write` или `Interlocked.Exchange`; публикация нового словаря — через запись ссылки после полной сборки.

## 9. Практическое задание

1. Воспроизведи HANG в Release; затем добавь `volatile`. Сними asm: `$env:DOTNET_JitDisasm="Run"; dotnet run -c Release`.
2. Повтори на ARM64 (если доступно) и сравни инструкции (`ldar`/`ldapr`/`stlr`).
3. Напиши `Lazy`-подобную публикацию через `Volatile.Write` и проверь Jepsen-стиль stress-тестом (миллионы итераций, проверка инварианта `Host != null` при `Port != 0`).
4. Прочти раздел *Volatile reads and writes* в Memory-model.md и выпиши 3 гарантии и 3 негарантии.

## 10. Senior/Lead вопросы

- Почему на x64 volatile read — обычный `mov`, но всё равно меняет поведение программы?
- Почему volatile не решает Dekker/Peterson?
- Чем `Thread.VolatileRead` в .NET Framework отличался от `Volatile.Read`?
- Как проверить lock-free код на ARM64?

## 11. Официальные источники

- [Memory model spec — volatile reads/writes](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- [Volatile class](https://learn.microsoft.com/en-us/dotnet/api/system.threading.volatile)
- [volatile keyword (C#)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/keywords/volatile)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/net-memory-model|.NET Memory Model]] · [[05 — Threading and Concurrency/Topics/memory-barriers|Memory Barriers]] · [[05 — Threading and Concurrency/Topics/interlocked|Interlocked]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Воспроизвёл hoisting в Release.
- [ ] Могу назвать, что volatile гарантирует и что нет.
- [ ] Записал различия x64/ARM64.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
