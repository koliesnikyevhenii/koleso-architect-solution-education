---
title: "Race Conditions"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Race Conditions

> [!summary] Коротко
> **Race condition** — корректность зависит от относительного порядка/тайминга операций. **Data race** — два потока обращаются к одной ячейке, хотя бы один пишет, без синхронизации. Это разные вещи: можно иметь race condition без data race (всё через `ConcurrentDictionary`, но check-then-act) и data race без видимого бага. Базовая заметка с примерами: [[Race condition]]. Здесь — механика на уровне runtime и архитектуры.

> [!tip] Архитектору
> Самые дорогие гонки сегодня — **распределённые**: две реплики, два запроса, at-least-once доставка. Внутрипроцессный `lock` их не видит. Проектируй инварианты на уровне хранилища: optimistic concurrency (rowversion/ETag), уникальные индексы, идемпотентные ключи, single-writer per partition.

## 1. Что это такое

Классы гонок:
1. **Read-modify-write:** `count++` = load, add, store → потерянные обновления.
2. **Check-then-act:** `if (!dict.ContainsKey(k)) dict.Add(k, v)`; `if (File.Exists) File.Open` (TOCTOU).
3. **Lazy initialization:** два потока создают «singleton» одновременно.
4. **Unsafe publication / torn reads:** чтение struct > 8 байт, частично сконструированный объект при мутации после публикации ([[05 — Threading and Concurrency/Topics/net-memory-model|Memory Model]]).
5. **Compound invariant:** два поля, которые должны меняться вместе (balance + history).
6. **Collection corruption:** `Dictionary<K,V>`/`List<T>` при конкурентной записи ломают внутреннюю структуру.
7. **Distributed:** lost update в БД, двойная обработка сообщения, двойное списание.

## 2. Зачем это нужно

Гонки — недетерминированные баги: не воспроизводятся в отладчике (пауза меняет тайминг), проявляются под нагрузкой, на большем числе ядер или на ARM64. Понимание механики позволяет находить их **ревью и дизайном**, а не только тестами.

## 3. Как работает под капотом

- `count++` для поля → IL `ldarg.0; dup; ldfld; ldc.i4.1; add; stfld` → x64 `mov eax,[rcx+8]; inc eax; mov [rcx+8],eax` (или `inc dword ptr [rcx+8]` без `lock` — всё равно не атомарно между ядрами). Между load и store другой поток успевает записать.
- **Dictionary corruption:** конкурентный resize/вставка могут создать цикл в цепочке `entries[i].next` → `FindValue` крутится бесконечно (100% CPU на потоке). В .NET Core 3.0+ в ряде путей добавлена детекция: `InvalidOperationException: Operations that change non-concurrent collections must have exclusive access` ⚠️ (детекция best-effort, не гарантия).
- **TOCTOU** в ФС/БД: между проверкой и действием состояние меняет другой процесс — lock в памяти не поможет.
- **Distributed lost update:** два запроса читают `Stock = 5`, оба пишут `4`. Решения: `UPDATE ... SET Stock = Stock - 1 WHERE Id = @id AND Stock > 0` (атомарно в БД), EF Core concurrency token (`[Timestamp]`/`IsConcurrencyToken` → `DbUpdateConcurrencyException`), `SELECT ... FOR UPDATE`/`UPDLOCK`, идемпотентность.
- Инструменты .NET: нет встроенного TSan для managed кода. Есть **Microsoft Coyote** (систематическое тестирование конкуренции, контролирует расписание задач), stress-тесты, `Parallel.For` с проверкой инвариантов, analyzers. В нативном коде CoreCLR — TSan/ASan при сборке runtime.

## 4. История и сравнение платформ

- **.NET Framework:** `Hashtable` был безопасен для одного писателя + многих читателей; `Dictionary` — нет; `SyncRoot`/`Synchronized()` обёртки (давали ложное чувство безопасности для compound-операций).
- **.NET Framework 4.0:** `System.Collections.Concurrent`, `Lazy<T>` с `LazyThreadSafetyMode`.
- **.NET Core 3.0+:** детекция части конкурентных модификаций `Dictionary`.
- **Go:** встроенный `-race` детектор; **Rust:** data race невозможен в safe коде (ownership); **Java:** те же классы проблем, `ConcurrentHashMap.compute`.

## 5. Пример C# / IL

```csharp
// 1) Check-then-act на concurrent коллекции — race condition БЕЗ data race
var cache = new ConcurrentDictionary<string, ExpensiveClient>();
// ❌ два потока создадут клиента дважды (один утечёт, не будет Dispose)
if (!cache.TryGetValue("k", out var c)) { c = new ExpensiveClient(); cache.TryAdd("k", c); }
// ✅ атомарно на уровне словаря + однократное создание
var lazyCache = new ConcurrentDictionary<string, Lazy<ExpensiveClient>>();
var client = lazyCache.GetOrAdd("k", _ => new Lazy<ExpensiveClient>(() => new ExpensiveClient())).Value;

// 2) Distributed lost update → решаем в БД (EF Core)
public sealed class Product { public int Id { get; set; } public int Stock { get; set; }
    [System.ComponentModel.DataAnnotations.Timestamp] public byte[] RowVersion { get; set; } = []; }

async Task ReserveAsync(AppDb db, int id)
{
    var p = await db.Products.FindAsync(id);
    if (p!.Stock <= 0) throw new InvalidOperationException("Out of stock");
    p.Stock--;
    try { await db.SaveChangesAsync(); }            // WHERE Id=@id AND RowVersion=@orig
    catch (DbUpdateConcurrencyException) { /* reload + retry или 409 Conflict */ throw; }
}
// Или одним атомарным SQL (EF Core 7+):
// await db.Products.Where(x => x.Id == id && x.Stock > 0)
//     .ExecuteUpdateAsync(s => s.SetProperty(x => x.Stock, x => x.Stock - 1));

sealed class ExpensiveClient { }
```

Ожидаемое наблюдение: stress-тест с 100 параллельными `ReserveAsync` при Stock = 10 без RowVersion продаёт > 10; с RowVersion/`ExecuteUpdate` — ровно 10, остальные получают конфликт.

## 6. Схема

```mermaid
sequenceDiagram
    participant A as Request A
    participant DB as Database
    participant B as Request B
    A->>DB: SELECT Stock → 5
    B->>DB: SELECT Stock → 5
    A->>DB: UPDATE Stock = 4
    B->>DB: UPDATE Stock = 4   (lost update!)
    Note over A,B: Fix: WHERE RowVersion=@v / Stock = Stock-1 / unique constraint
```

## 7. Частые ошибки

- «Использую `ConcurrentDictionary` — значит, потокобезопасно» (compound-операции не атомарны; `GetOrAdd` фабрика может вызваться несколько раз).
- Защищать запись lock'ом, а чтение — нет (читатель видит промежуточное состояние составного инварианта).
- Lock в памяти для инвариантов, общих для реплик.
- `async void` обработчики событий, модифицирующие общее состояние параллельно.
- Scoped `DbContext`, используемый из нескольких параллельных задач в одном запросе (`Task.WhenAll` по одному контексту) — EF бросит `InvalidOperationException`, но не всегда сразу.
- Лечить гонку `Thread.Sleep`/`Task.Delay` («подождём, пока первый закончит»).

## 8. Применение в проектах

- **ASP.NET Core:** singleton-сервисы с изменяемым состоянием; static-поля; `IMemoryCache.GetOrCreate` (фабрика может выполниться несколько раз — для дорогих операций используй `Lazy`/`HybridCache` (.NET 9) со stampede protection). Подробно: [[Когда использовать конкаренси коллекции в апи]].
- **Микросервисы:** at-least-once доставка → идемпотентные потребители (`[[Idempotency]]`), outbox (`[[Transactional Outbox]]`), optimistic concurrency, partition key = single writer.
- **Umbraco:** два редактора публикуют один узел; notification handlers, срабатывающие на нескольких инстансах load-balanced сайта (выполняй side effects только на SchedulingPublisher-сервере ⚠️ проверь API `IServerRoleAccessor`); кастомные таблицы без concurrency token.

## 9. Практическое задание

1. Stress-тест: `Dictionary<int,int>` с 8 писателями — поймай исключение или зависание (сними `dotnet-dump`, `clrstack -all`, найди `FindValue`).
2. Реализуй резерв склада тремя способами (наивно, RowVersion, `ExecuteUpdateAsync`) на SQLite/Postgres; 100 параллельных запросов, Stock = 10. Запиши результат.
3. Попробуй Microsoft Coyote на маленьком примере check-then-act (`coyote test`) и посмотри, за сколько итераций он находит баг ⚠️ (проверь поддержку .NET 10/11 в актуальной версии Coyote).
4. Перечитай [[Race condition]] и дополни её разделом «distributed races» ссылкой сюда (по желанию).

## 10. Senior/Lead вопросы

- Чем data race отличается от race condition? Пример каждого без другого.
- Почему `ConcurrentDictionary` не делает код потокобезопасным автоматически?
- Как спроектировать списание баланса без lost update в кластере?
- Как тестировать конкурентный код, если баг воспроизводится раз в неделю?

## 11. Официальные источники

- [Managed threading best practices](https://learn.microsoft.com/en-us/dotnet/standard/threading/managed-threading-best-practices)
- [EF Core — Handling concurrency conflicts](https://learn.microsoft.com/en-us/ef/core/saving/concurrency)
- [Microsoft Coyote](https://microsoft.github.io/coyote/)

## 12. Связанные заметки

- [[Race condition]] · [[Когда использовать конкаренси коллекции в апи]]
- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/concurrent-collections|Concurrent Collections]] · [[05 — Threading and Concurrency/Topics/interlocked|Interlocked]] · [[05 — Threading and Concurrency/Topics/net-memory-model|Memory Model]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу классифицировать гонку по 7 типам.
- [ ] Воспроизвёл lost update и исправил двумя способами.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
