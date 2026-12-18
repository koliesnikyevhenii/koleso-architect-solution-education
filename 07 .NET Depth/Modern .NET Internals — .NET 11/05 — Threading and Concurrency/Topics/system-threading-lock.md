---
title: "System.Threading.Lock"
status: not-started
difficulty: advanced
estimated_hours: 0.5
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# System.Threading.Lock

> [!summary] Коротко
> `System.Threading.Lock` (**.NET 9**, распознаётся **C# 13**) — выделенный тип для mutual exclusion. `lock (myLock)` над ним компилируется в `using (myLock.EnterScope())`, а не в `Monitor.Enter`. Состояние хранится **в полях самого объекта Lock**, а не в object header/SyncBlock — меньше накладных расходов и чище намерение. Семантика как у [[05 — Threading and Concurrency/Topics/monitor|Monitor]]: reentrant, thread-affine, без `Wait/Pulse`.

> [!tip] Архитектору
> Делай стандартом кодстайла: `private readonly Lock _gate = new();` вместо `object`. Это бесплатная (по API) модернизация при переходе на .NET 9+/10 LTS. Но **не** меняй тип поля на `object`/generic — тогда компилятор молча вернётся к Monitor.

## 1. Что это такое

```csharp
public sealed class Lock
{
    public void Enter(); public bool TryEnter(); public bool TryEnter(TimeSpan timeout);
    public void Exit();
    public Scope EnterScope();          // ref struct Scope : Dispose() → Exit()
    public bool IsHeldByCurrentThread { get; }
}
```

Компилятор (C# 13): если статический тип выражения в `lock` — `System.Threading.Lock`, генерируется
```csharp
using (Lock.Scope s = myLock.EnterScope()) { body }
```
Если `Lock` приведён к `object`/интерфейсу/generic `T` — используется Monitor (на объекте Lock как на обычном object!), и компилятор выдаёт **warning CS9216** при таком приведении.

## 2. Зачем это нужно

- Явный тип вместо «любого object» → нельзя случайно залочиться на `this`/строку, понятна роль поля.
- Не трогает object header → не конфликтует с hash code, нет inflation в SyncBlock, нет нативной таблицы SyncBlock.
- Производительность: быстрее Monitor в неконкурентном и конкурентном случаях (Toub, *Performance Improvements in .NET 9*, порядок —десятки процентов ⚠️ проверь цифры в посте для своего железа).
- `Scope` — `ref struct`, нельзя протащить через await.

## 3. Как работает под капотом

- Поля (упрощённо, `Lock.cs` в CoreLib): `_owningThreadId`, `_state` (флаги locked / waiters / spinner), `_recursionCount`, ленивый `AutoResetEvent`/waiter для блокировки ⚠️ (точные поля смотри в source).
- **Enter fast path:** `Interlocked.CompareExchange(ref _state, Locked, 0)` + запись owner id. Id потока берётся из быстрого thread-static (`ManagedThreadId` кэшируется).
- **Contention:** адаптивный spin (число итераций подстраивается по истории успеха), затем регистрация waiter'а и ожидание на событии. При `Exit` с waiters — будится один.
- **Reentrancy:** если owner = текущий поток → `_recursionCount++`.
- Acquire/release семантика — как у Monitor (Interlocked = полный барьер).
- В NativeAOT Monitor сам реализован поверх этой же логики ⚠️.

## 4. История и сравнение платформ

- До .NET 9: только Monitor (+ `SpinLock`, `ReaderWriterLockSlim`, `SemaphoreSlim`).
- **.NET 9 / C# 13:** `Lock` + новый lowering. Библиотеки в BCL постепенно переведены на `Lock`.
- **.NET 10 (LTS) / .NET 11:** без изменения API ⚠️. При multi-targeting (`net8.0;net10.0`) приём: `#if NET9_0_OR_GREATER using Lock = System.Threading.Lock; #else using Lock = object; #endif` ⚠️ (alias на `object` — работает как Monitor на старых TFM; полиfill-пакеты тоже существуют).
- Аналоги: Java `ReentrantLock`, Rust `Mutex<T>` (но Rust защищает данные типом).

## 5. Пример C# / IL

```csharp
using System.Threading;

sealed class Counter
{
    private readonly Lock _gate = new();
    private long _value;

    public void Increment()
    {
        lock (_gate) { _value++; }           // → using (_gate.EnterScope())
    }

    public bool TryIncrement(TimeSpan timeout)
    {
        if (!_gate.TryEnter(timeout)) return false;
        try { _value++; return true; }
        finally { _gate.Exit(); }
    }

    public void Wrong()
    {
        object o = _gate;                    // warning CS9216
        lock (o) { _value++; }               // Monitor на объекте Lock — НЕ исключает Increment()!
    }
}
```

IL для `Increment` (Release): `ldfld _gate; callvirt Lock::EnterScope(); stloc s; .try { … } finally { ldloca s; call Lock/Scope::Dispose(); }` — ни одного `Monitor::Enter`. Сравни в SharpLab с `object _gate`.

Ожидаемое наблюдение: `Wrong()` и `Increment()` **не взаимоисключаются** — это реальная гонка, которую ловит только warning.

## 6. Схема

```mermaid
flowchart LR
    C["lock (expr)"] --> T{"static type of expr"}
    T -->|"System.Threading.Lock"| L["EnterScope() / Scope.Dispose()<br/>state in Lock fields"]
    T -->|"object / T / interface"| M["Monitor.Enter/Exit<br/>state in object header → SyncBlock"]
    L --> F["CAS fast path → adaptive spin → wait event"]
```

## 7. Частые ошибки

- Хранить `Lock` в поле типа `object` или передавать как `object` → тихий откат к Monitor и потенциально **два разных механизма** на одном «замке».
- Ожидать `Wait/Pulse` — у Lock их нет; для условий используй `SemaphoreSlim`, `Channel`, `ManualResetEventSlim` или Monitor.
- Думать, что Lock async-friendly — нет, thread-affine; `await` внутри `lock` всё так же запрещён.
- Массово рефакторить ради микросекунд без измерения — польза есть, но в I/O-bound сервисе её не видно.

## 8. Применение в проектах

- **ASP.NET Core:** singleton-кэши, in-memory счётчики, lazy-инициализация — заменить `object _sync` на `Lock` при переходе на .NET 10 LTS (если твой проект на .NET 10 — актуально).
- **Микросервисы:** правило в `.editorconfig`/review: новые критические секции — только `Lock`; анализатор на CS9216 как error (`<WarningsAsErrors>CS9216</WarningsAsErrors>`).
- **Umbraco:** Umbraco 15+ на .NET 9, Umbraco 17 на .NET 10 ⚠️ — в собственных пакетах/расширениях можно использовать `Lock`; при multi-target под старые версии — alias-трюк.

## 9. Практическое задание

1. В SharpLab сравни IL `lock` над `object` и над `Lock`.
2. BenchmarkDotNet (`net8.0` vs `net11.0` для object-lock; `Lock` только на net9+): неконкурентный lock и 4-поточная конкуренция, `[ThreadingDiagnoser]`. Запиши ns/op и Lock Contentions ([[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|BenchmarkDotNet]]).
3. Воспроизведи `Wrong()`: два потока, один через `Increment`, другой через `Wrong`, 1M итераций — получи потерянные инкременты. Включи `CS9216` как error.

## 10. Senior/Lead вопросы

- Почему C# выбрал pattern-based lowering для конкретного типа, а не новый keyword?
- Чем Lock дешевле Monitor структурно?
- Как безопасно мигрировать codebase с `object`-локов?

## 11. Официальные источники

- [System.Threading.Lock API](https://learn.microsoft.com/en-us/dotnet/api/system.threading.lock)
- [C# 13 — new lock object](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-13#new-lock-object)
- [lock statement](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/statements/lock)
- Toub — *Performance Improvements in .NET 9* (раздел Threading)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/monitor|Monitor]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и lowering.
- [ ] Воспроизвёл CS9216-гонку.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
