---
title: "Finalization"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Finalization

> [!summary] Коротко
> Финализатор (`~T()` → override `Finalize`) — страховка для освобождения **unmanaged** ресурсов, если `Dispose` не вызвали. Цена: регистрация при аллокации, **минимум две сборки** до освобождения памяти, обязательная promotion, один общий finalizer thread и отсутствие гарантий порядка и запуска при выходе процесса. В современном коде вместо своих финализаторов — `SafeHandle`. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- C#: `~Connection() { ... }` компилируется в `protected override void Finalize() { try { ... } finally { base.Finalize(); } }`.
- **Контракт**: финализатор *может* быть вызван после того, как объект стал недостижим. Не гарантировано: когда, в каком порядке относительно других объектов, на каком потоке (известно — finalizer thread), будет ли вызван вообще до выхода процесса.
- В .NET (Core) **финализаторы не запускаются при завершении процесса** (в отличие от .NET Framework).
- `GC.SuppressFinalize(this)` — убрать объект из очереди финализации (вызывается в `Dispose`).
- `GC.ReRegisterForFinalize(obj)`, `GC.WaitForPendingFinalizers()` — редкие инструменты.

## 2. Зачем это нужно

- Понимать, почему класс с финализатором **дороже** даже если финализатор пустой.
- Диагностировать утечку «через finalizer thread»: один финализатор блокируется (lock, sync-over-async, COM STA) → очередь растёт → память не освобождается.
- Правильно проектировать обёртки над native-ресурсами (SafeHandle, а не `~T`).

## 3. Как работает под капотом

1. **Аллокация**: JIT для типа с финализатором вызывает медленный allocation helper, который добавляет указатель на объект в **finalization queue** (внутренняя таблица GC, разбита по поколениям).
2. **GC**: после mark GC проходит finalization queue; если объект не помечен — переносит его в **f-reachable queue** и **помечает живым** (вместе со всем, на что он ссылается). Объект и его граф **переживают** эту сборку → продвигаются в следующее поколение.
3. **Finalizer thread** (один на процесс, высокий приоритет) просыпается, вызывает `Finalize()` для каждого объекта из f-reachable queue и удаляет его оттуда.
4. **Следующая сборка того поколения**, где теперь лежит объект, реально освобождает память. Если объект был в gen0 → теперь gen1 → ждём gen1 GC; часто — gen2.
5. **Критические финализаторы**: наследники `CriticalFinalizerObject` (включая `SafeHandle`) финализируются после обычных — так `FileStream.Finalize` успевает сбросить буфер до закрытия handle.
6. **Short vs long weak references**: short weak обнуляется до финализации, long (trackResurrection) — после. Финализатор может «воскресить» объект (сохранить `this` в static) — resurrection.

## 4. История и сравнение платформ

- **.NET Framework**: финализаторы запускались при выгрузке AppDomain/выходе процесса (с таймаутом); `CriticalFinalizerObject` и CER для надёжности.
- **.NET Core / .NET 5+**: без запуска финализаторов на выходе; CER удалены; `SafeHandle` — основной паттерн.
- **.NET 7**: `ObjectDisposedException.ThrowIf`.
- **Java**: `finalize()` deprecated (JDK 9) и deprecated-for-removal (JDK 18) в пользу `Cleaner`/try-with-resources — та же логика: финализация — антипаттерн для бизнес-кода.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
int gen0 = GC.CollectionCount(0);
for (int i = 0; i < 1_000_000; i++) _ = new WithFinalizer();
GC.Collect(); GC.WaitForPendingFinalizers(); GC.Collect();
Console.WriteLine($"Finalized: {WithFinalizer.Count}, GCs: {GC.CollectionCount(0) - gen0}");

// Как НЕ надо: блокирующий финализатор → утечка всей очереди
class Bad { ~Bad() { Thread.Sleep(Timeout.Infinite); } }

class WithFinalizer
{
    public static int Count;
    ~WithFinalizer() => Interlocked.Increment(ref Count);
}

// Правильная обёртка над native-ресурсом — SafeHandle, без своего финализатора
sealed class NativeBufferHandle : Microsoft.Win32.SafeHandles.SafeHandleZeroOrMinusOneIsInvalid
{
    public NativeBufferHandle(nint size) : base(ownsHandle: true)
        => SetHandle((nint)System.Runtime.InteropServices.NativeMemory.Alloc((nuint)size));
    protected override unsafe bool ReleaseHandle()
    { System.Runtime.InteropServices.NativeMemory.Free((void*)handle); return true; }
}
```

BenchmarkDotNet: аллокация `new WithFinalizer()` vs `new NoFinalizer()` — разница в разы на аллокацию + рост gen1/gen2. В asm (`DOTNET_JitDisasm`) у типа с финализатором другой allocation helper ⚠️ (имя зависит от версии).

## 6. Схема

```mermaid
flowchart LR
    A["new T() с ~T()"] --> FQ["finalization queue"]
    FQ -- "GC #1: T недостижим" --> FR["f-reachable queue<br/>(T и граф снова живы,<br/>promotion)"]
    FR --> FT["Finalizer thread<br/>T.Finalize()"]
    FT --> D["T снова недостижим"]
    D -- "GC #2 (его поколения)" --> X["память освобождена"]
    S["Dispose() + GC.SuppressFinalize"] -. "убирает из queue" .-> FQ
```

## 7. Частые ошибки

- Писать финализатор в классе, который владеет только managed-объектами (`Stream`, `DbConnection`) — бессмысленно: их собственные финализаторы/SafeHandle уже есть, а ссылки на них в финализаторе могут быть уже финализированы.
- Обращаться в финализаторе к другим финализируемым объектам, логгеру, DI, async-коду.
- Бросать исключение из финализатора — в .NET это **крэш процесса**.
- Блокироваться в финализаторе (lock, `.Result`, сетевой вызов) — finalizer thread один на всё приложение.
- Полагаться на финализатор для освобождения дефицитных ресурсов (соединения к БД, файловые lock'и) — момент недетерминирован.

## 8. Применение в проектах

- **ASP.NET Core**: дамп с огромным `!finalizequeue` и стоящим finalizer thread — классическая причина «утечки»; проверь `dotnet-dump analyze` → `finalizequeue`, `clrstack` на finalizer thread.
- **Микросервисы**: обёртки над native SDK (Kafka librdkafka, gRPC native, ONNX Runtime, OpenCV для edge AI) — убедись, что ты вызываешь `Dispose`, а не надеешься на финализатор их SafeHandle.
- **Umbraco**: собственные интеграции с `Image`/`Bitmap`, Lucene `IndexWriter` — только детерминированный `Dispose`.

> [!tip] Архитектору
> Правило ревью: «пользовательский финализатор = требуется обоснование». Native-ресурсы — через `SafeHandle`; всё остальное — через `IDisposable`/`IAsyncDisposable` и владение в DI.

## 9. Практическое задание

1. BenchmarkDotNet `[MemoryDiagnoser]`: `new WithFinalizer()` vs `new NoFinalizer()` — сравни время и Gen0/Gen1 колонки.
2. Запусти класс `Bad` в цикле аллокаций; через минуту `dotnet-counters` покажет рост heap. Сними `dotnet-dump collect`, затем `finalizequeue` и `clrstack -all` — найди finalizer thread в `Thread.Sleep`.
3. Перепиши обёртку над `NativeMemory` на `SafeHandle` и проверь, что `Dispose` освобождает сразу, а без `Dispose` — освобождает финализатор SafeHandle.

## 10. Senior/Lead вопросы

- Почему объект с финализатором переживает минимум одну лишнюю сборку?
- Что такое f-reachable queue и resurrection?
- Почему в .NET Core финализаторы не выполняются при выходе процесса и что это значит для flush логов/буферов?
- Когда собственный финализатор оправдан в 2026 году?

## 11. Официальные источники

- [Finalizers (C# guide)](https://learn.microsoft.com/en-us/dotnet/csharp/programming-guide/classes-and-structs/finalizers)
- [Object.Finalize — remarks](https://learn.microsoft.com/en-us/dotnet/fundamentals/runtime-libraries/system-object-finalize)
- [SafeHandle](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.safehandle)
- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable and IAsyncDisposable]] · [[03 — Garbage Collector/Topics/weak-references|Weak References]]
- [[02 — Memory Management/Topics/managed-and-unmanaged-resources|Managed and unmanaged resources]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую путь объекта через finalization и f-reachable queue.
- [ ] Измерил цену финализатора BenchmarkDotNet.
- [ ] Диагностировал заблокированный finalizer thread в дампе.
- [ ] Пишу обёртки над native через SafeHandle.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
