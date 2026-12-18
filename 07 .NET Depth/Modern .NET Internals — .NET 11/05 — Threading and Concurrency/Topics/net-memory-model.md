---
title: ".NET Memory Model"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 5
tags: [dotnet-internals, threading-and-concurrency, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# .NET Memory Model

> [!summary] Коротко
> Memory model — **контракт** между кодом, JIT и CPU о том, какие значения один поток может увидеть из записей другого. Официальная спецификация — `docs/design/specs/Memory-model.md` в dotnet/runtime: атомарность выровненных доступов ≤ pointer size, acquire/release у volatile и lock, full fence у `Interlocked`/`MemoryBarrier`, **безопасная публикация нового объекта через запись ссылки**, data dependency, запрет спекулятивных записей и введения чтений. Это сильнее ECMA-335 и одинаково для всех платформ CoreCLR.

> [!tip] Архитектору
> Memory model отвечает на вопрос «можно ли без lock?». Правило для команды: **без lock можно только (1) immutable-объекты, опубликованные записью ссылки, (2) `Interlocked` на одной ячейке, (3) готовые concurrent-типы BCL.** Всё остальное — lock или ревью экспертом + stress-тест на ARM64.

## 1. Что это такое

Ключевые правила спецификации (сверено с Memory-model.md, 2026-12-18):
1. **Alignment/atomicity:** примитивы естественно выровнены; доступы до размера указателя (включая ссылки, enum, `nint`) **атомарны**. `long/double` на 32-bit, `decimal`, `Guid`, любые struct > pointer size — **могут рваться** (torn read). `Unsafe.ReadUnaligned` — не атомарен.
2. **Side effects:** чтения/записи считаются только чтением/записью. Поэтому: **спекулятивные записи запрещены**, **введение новых чтений запрещено**, неиспользуемые чтения можно удалить, **соседние не-volatile чтения/записи одной ячейки можно объединить** (→ hoisting в цикле).
3. **Volatile read** (`volatile.` IL, `Volatile.Read`, `Monitor.Enter`, вход в synchronized-метод) = **acquire**. **Volatile write** (`Volatile.Write`, `Monitor.Exit`) = **release**. Volatile ≠ атомарность и ≠ немедленная видимость.
4. **Full fence:** `Thread.MemoryBarrier`, все `Interlocked`. **Process-wide barrier:** `Interlocked.MemoryBarrierProcessWide`.
5. **Data dependency:** чтение через ссылку не выполнится раньше получения ссылки.
6. **Object publication:** запись ссылки на объект в разделяемую память — это **release** для полей и метаданных этого экземпляра: другой поток, увидевший ссылку, увидит инициализированный объект. Не полагаться на это как на общий механизм упорядочивания; гарантия помечена как «under verification» (issue #79764).
7. **Конструкторы экземпляра** никаких гарантий порядка не дают; эффекты **статического конструктора** видимы не позже первого обращения к члену типа.

## 2. Зачем это нужно

- Отличать «работает на моей машине (x64)» от «корректно по контракту» — важно для ARM64 в облаке.
- Обосновать lock-free паттерны в review: double-checked locking, immutable snapshot, флаг остановки.
- Понимать, почему некоторые «очевидные» оптимизации JIT законны (объединение чтений, удаление неиспользуемых).

## 3. Как работает под капотом

Контракт реализуется двумя слоями:
- **JIT:** знает, какие операции volatile/интринсики барьеров; не переносит через них обращения в запрещённом направлении, не удаляет/не объединяет volatile-доступы. Для правила (6) на ARM64 JIT/GC используют барьер при записи ссылки на новый объект или полагаются на data dependency на стороне читателя ⚠️ (точный механизм — в issue #79764 и коде write barrier helpers).
- **CPU:** x64 — TSO (нужен только store→load fence); ARM64 — weak (JIT ставит `ldar/stlr/dmb` по требованию).

Позволенные модели публикации (примеры из спецификации):
```csharp
// 1) Публикация через static без барьеров — безопасна (правило 6)
static Config? s_cfg;
s_cfg = new Config(port: 80);         // читатель видит либо null, либо полностью инициализированный объект

// 2) Singleton на lock — acquire/release lock'а
// 3) Singleton на Interlocked.CompareExchange — full fence
// 4) Polling flag — нужен Volatile.Read, иначе чтение могут вынести из цикла
```
Не гарантировано: что **изменения полей существующего объекта** после публикации будут видны в порядке записи без volatile/lock.

## 4. История и сравнение платформ

- **ECMA-335 (Partition I §12.6):** слабая модель: только volatile acquire/release, атомарность ≤ native int. Многое разрешено «на бумаге».
- **CLR 2.0 (2005, x86/x64):** де-факто сильнее (каждая запись — release); Vance Morrison — статья *Understand the Impact of Low-Lock Techniques* (MSDN Magazine 2005).
- **.NET Core на ARM/ARM64:** реальные расхождения → потребовалась явная спецификация; документ Memory-model.md добавлен в dotnet/runtime в эпоху .NET 7/8 ⚠️.
- **Java (JSR-133, 2004):** happens-before, `final`-поля гарантируют безопасную публикацию (аналог правила 6, но только для `final`). **C++11:** формальная модель с memory_order.

## 5. Пример C# / IL

```csharp
// Безопасно: immutable snapshot + публикация ссылки
sealed record Routes(IReadOnlyDictionary<string, string> Map);

sealed class RouteTable
{
    private Routes _current = new(new Dictionary<string, string>());

    public string? Resolve(string path) =>
        Volatile.Read(ref _current).Map.TryGetValue(path, out var t) ? t : null; // acquire: явно и читаемо

    public void Reload(IEnumerable<(string, string)> rows)
    {
        var map = rows.ToDictionary(r => r.Item1, r => r.Item2);   // строим полностью
        Volatile.Write(ref _current, new Routes(map));               // release-публикация
    }
}

// Небезопасно: torn read у struct > 8 байт
struct Pair { public long A, B; }
static Pair s_pair;
// писатель: s_pair = new Pair { A = i, B = i };
// читатель: var p = s_pair; if (p.A != p.B) Console.WriteLine("TORN");   // возможно!
```

Ожидаемое наблюдение: stress-тест `Pair` (писатель в цикле, читатель в цикле) печатает `TORN` за секунды; `RouteTable` под той же нагрузкой никогда не видит частично построенный словарь.

## 6. Схема

```mermaid
flowchart TB
    W["Writer thread"] -->|"1. init fields"| O["new object"]
    W -->|"2. store reference (release)"| S[("shared field")]
    R["Reader thread"] -->|"3. load reference"| S
    R -->|"4. load fields (data dependency)"| O
    subgraph Guarantees
        G1["атомарность ≤ pointer size"]
        G2["volatile = acquire/release"]
        G3["Interlocked/MemoryBarrier = full fence"]
        G4["публикация нового объекта безопасна"]
    end
```

## 7. Частые ошибки

- Читать/писать `decimal`, `Guid`, `DateTimeOffset`, `(long,long)` из нескольких потоков без lock — torn values.
- Мутировать объект **после** публикации и ожидать, что читатели увидят согласованное состояние.
- Полагаться на правило публикации для **порядка между разными объектами** — его нет.
- Считать ECMA-335 актуальным источником для CoreCLR (он слабее реального контракта) — или наоборот, переносить гарантии CoreCLR на Mono/другие рантаймы без проверки.
- Путать «нет data race» с «нет race condition»: memory model не спасает от check-then-act ([[05 — Threading and Concurrency/Topics/race-conditions|Race Conditions]]).

## 8. Применение в проектах

- **ASP.NET Core:** `IOptionsMonitor`, `FrozenDictionary` snapshot, кэши конфигурации — паттерн «собрать → опубликовать ссылку». Singleton'ы с изменяемыми полями без lock — анти-паттерн.
- **Микросервисы:** ARM64-инстансы (Graviton/Cobalt) дешевле — но lock-free код надо проверять на них; добавь ARM64-агент в CI для пакетов с низкоуровневой конкуренцией.
- **Umbraco:** published cache — immutable snapshots; собственные расширения кэшей проектируй так же (rebuild + swap).

## 9. Практическое задание

1. Прочти Memory-model.md целиком (≈20 мин) и составь конспект «гарантировано / не гарантировано».
2. Запусти torn-read тест для `Pair` и для `decimal`; затем оберни в `lock` и подтверди исчезновение.
3. Реализуй `RouteTable` и stress-тест: 1 писатель (Reload каждые 1 ms), 8 читателей; проверь инвариант «словарь всегда полный (Count == N)».
4. Найди issue dotnet/runtime #79764 и запиши текущий статус гарантии публикации.

## 10. Senior/Lead вопросы

- Какие операции в .NET атомарны «бесплатно», а какие нет?
- Почему JIT вправе вынести не-volatile чтение из цикла?
- Почему публикация immutable-объекта безопасна без lock, а изменение полей существующего — нет?
- Чем модель CoreCLR отличается от ECMA-335 и Java?

## 11. Официальные источники

- [dotnet/runtime — Memory-model.md](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Memory-model.md)
- ECMA-335 Partition I §12.6 *Memory model and optimizations*
- Vance Morrison — *Understand the Impact of Low-Lock Techniques in Multithreaded Apps* (MSDN Magazine, 2005)

## 12. Связанные заметки

- [[05 — Threading and Concurrency/00 — Threading and Concurrency]]
- [[05 — Threading and Concurrency/Topics/volatile|Volatile]] · [[05 — Threading and Concurrency/Topics/memory-barriers|Memory Barriers]] · [[05 — Threading and Concurrency/Topics/race-conditions|Race Conditions]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу перечислить 7 правил модели по памяти.
- [ ] Воспроизвёл torn read.
- [ ] Записал различия ECMA / CoreCLR / Java.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
