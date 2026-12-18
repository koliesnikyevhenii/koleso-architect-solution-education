---
title: "ArrayPool<T>"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ArrayPool<T>

> [!summary] Коротко
> `ArrayPool<T>.Shared` — процессный пул массивов: **27 bucket'ов по степеням двойки (16 … 2³⁰ элементов)**, на каждый bucket — **TLS-слот на один массив** на поток + **per-core партиции** (стек до 32 массивов под lock'ом), и **автотримминг** по Gen2 GC и давлению памяти. `Rent(n)` возвращает массив длиной ≥ n (обычно следующая степень двойки), **не обнулённый**; `Return` обязан вернуть именно его. Пул заменяет аллокации в Gen0/LOH на переиспользование, но переносит на вас ответственность за lifetime. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!note] Разделение с курсами
> Паттерны применения пулов в конвейерах импорта — [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP, урок 2]]; ownership через `IMemoryOwner` — [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Мета-курс, урок 2]]. Здесь — устройство `SharedArrayPool` и его поведение под нагрузкой.

> [!tip] Архитектору
> Пул — это **ручное управление памятью внутри managed-мира**: use-after-return приводит не к крэшу, а к **перемешиванию данных между запросами/тенантами** (security-инцидент). Разрешайте `ArrayPool` в инфраструктурном коде с чётким владельцем (`try/finally`, `IMemoryOwner`), запрещайте «протаскивать» арендованные массивы через слои бизнес-логики.

## 1. Что это такое

```csharp
byte[] buf = ArrayPool<byte>.Shared.Rent(minimumLength: 5000); // buf.Length == 8192
try { /* использовать только buf[..5000] */ }
finally { ArrayPool<byte>.Shared.Return(buf, clearArray: false); }
```

- `ArrayPool<T>.Shared` — `SharedArrayPool<T>` (sealed, оптимизирован под TLS/ядра).
- `ArrayPool<T>.Create(maxArrayLength, maxArraysPerBucket)` — `ConfigurableArrayPool<T>`: простые bucket'ы под `SpinLock`, свой экземпляр (изоляция от остального процесса).

## 2. Зачем это нужно

- Буферы ≥ 85 000 байт попадают в **LOH**, который собирается только с Gen2 → каждый `new byte[100_000]` на запрос = путь к Gen2 GC и фрагментации. Пул убирает эти аллокации.
- Средние буферы (4–64 КБ) в Gen0 — высокий allocation rate → частые Gen0 GC и promotion живых буферов в Gen1/Gen2 при `await`.
- Вся BCL/ASP.NET Core на нём: `Stream.CopyToAsync`, `System.Text.Json`, `StreamReader`, `string.Create` хелперы, `ValueStringBuilder`.

## 3. Как работает под капотом

(по `SharedArrayPool.cs`, dotnet/runtime main, проверено 2026-12-18)

**Bucket'ы.** 27 bucket'ов: длины 16, 32, 64, …, 2³⁰. `Rent(n)` → `SelectBucketIndex(n)` = log2 округлённый вверх. Запросы больше 2³⁰ (≈1 млрд элементов) — просто `new T[n]` без пула; `Rent(0)` — `Array.Empty<T>()`.

**Rent (fast path):**
1. `[ThreadStatic]` массив TLS-слотов: по **одному** массиву каждого размера на поток. Есть — забрали, без синхронизации.
2. Иначе — `SharedArrayPoolPartitions` bucket'а: партиция `Thread.GetCurrentProcessorId() % partitionCount`, lock, pop; при пустой — round-robin по остальным.
3. Иначе — новая аллокация: `GC.AllocateUninitializedArray<T>(bucketSize)` для примитивов (без обнуления).

**Return:**
1. Если длина вне диапазона bucket'ов — массив молча отбрасывается (событие `OverMaximumSize` в EventSource).
2. `clearArray: true` → `Array.Clear`.
3. Длина ≠ точному размеру bucket'а → `ArgumentException("buffer is not from the pool")`.
4. Кладём в TLS-слот; ранее лежавший там массив вытесняется в per-core партицию; если партиция полна (32 по умолчанию) — массив отдаётся GC.

**Партиции и настройки.** Число партиций = `min(ProcessorCount, DOTNET_SYSTEM_BUFFERS_SHAREDARRAYPOOL_MAXPARTITIONCOUNT)`, ёмкость партиции = `DOTNET_SYSTEM_BUFFERS_SHAREDARRAYPOOL_MAXARRAYSPERPARTITION` (32).

**Trim.** При первой инициализации TLS регистрируется `Gen2GcCallback` — после каждого Gen2 GC вызывается `Trim()`:
- давление памяти (`GC.GetGCMemoryInfo`) **high** → очистить всё (партиции и TLS);
- иначе партиции теряют 1–2 массива, если не использовались 60 с; TLS-массивы освобождаются, если «простаивают» 30 с (low) / 15 с (medium).
Итог: пул сам отдаёт память после пиков, но **с задержкой** и только после Gen2.

**Наблюдаемость.** EventSource `System.Buffers.ArrayPoolEventSource`: `BufferRented`, `BufferAllocated` (промах пула), `BufferReturned`, `BufferTrimmed`, `BufferDropped` ⚠️ имена событий проверь в source.

## 4. История и сравнение платформ

- **.NET Core 1.0 / пакет System.Buffers** — `ArrayPool<T>` с ConfigurableArrayPool-подобной реализацией; .NET Framework — только через NuGet.
- **.NET Core 2.x–3.0** — `TlsOverPerCoreLockedStacksArrayPool` (предок `SharedArrayPool`): TLS + per-core стеки, trim по Gen2.
- **.NET 6** — максимальный размер поднят с 1 МБ (2²⁰) до 2³⁰ элементов ⚠️ версию подтверди в Toub «Performance improvements in .NET 6»; большие буферы больше не «проваливаются» мимо пула.
- **.NET 8–10** — ёмкость/партиции стали настраиваемыми через env vars; `GetCurrentProcessorId` дешевле ⚠️.
- **.NET 11** — изменений `ArrayPool` в official what's-new нет.
- Java — стандартного пула нет (Netty `PooledByteBufAllocator` — сторонний аналог с arena по потокам).

## 5. Пример C# / IL

```csharp
using System.Buffers;

static async Task<long> HashFileAsync(string path, CancellationToken ct)
{
    byte[] buffer = ArrayPool<byte>.Shared.Rent(81_920);   // < LOH порога, bucket 131072
    try
    {
        using var sha = System.Security.Cryptography.IncrementalHash.CreateHash(
            System.Security.Cryptography.HashAlgorithmName.SHA256);
        await using var fs = File.OpenRead(path);
        int read; long total = 0;
        while ((read = await fs.ReadAsync(buffer.AsMemory(0, 81_920), ct)) > 0)
        {
            sha.AppendData(buffer, 0, read);                 // только [0..read)!
            total += read;
        }
        return total;
    }
    finally
    {
        ArrayPool<byte>.Shared.Return(buffer);             // ровно один раз
    }
}

// Изолированный пул для подсистемы с большими буферами
static readonly ArrayPool<byte> ImportPool = ArrayPool<byte>.Create(maxArrayLength: 4 * 1024 * 1024, maxArraysPerBucket: 16);
```

`Rent(81_920)` вернёт массив длиной **131 072** — `buffer.Length` нельзя использовать как длину данных.

## 6. Схема

```mermaid
flowchart TB
    R["Rent(n) → bucket = ceil(log2 n) - 4"] --> TLS{"TLS slot этого потока?"}
    TLS -- "есть" --> OUT["вернуть массив (без lock)"]
    TLS -- "нет" --> P{"партиция ядра (lock), затем соседние"}
    P -- "есть" --> OUT
    P -- "пусто" --> NEW["GC.AllocateUninitializedArray(2^k)"] --> OUT
    RET["Return(arr)"] --> CHK{"Length == 2^k?"}
    CHK -- "нет (в диапазоне)" --> EX["ArgumentException"]
    CHK -- "да" --> T2["в TLS; старый → партиция (≤32) или GC"]
    GC2["Gen2 GC callback"] --> TRIM["Trim: по давлению памяти и возрасту"]
```

## 7. Частые ошибки

- **Use-after-return / double return** → два владельца одного массива → данные одного запроса утекают в другой. Самая опасная ошибка.
- Использовать `buffer.Length` вместо запрошенной длины (сериализация «хвоста» мусора в ответ/файл).
- Возврат «чужого» массива (`new byte[1000]`) → `ArgumentException`.
- Не возвращать вовсе (исключение без `finally`) — не утечка, но пул деградирует до `new`.
- Аренда огромных буферов (> 2³⁰ / сотни МБ) «на всякий случай» — они держатся в пуле до trim, растёт working set.
- `clearArray: false` для буферов с секретами/PII — следующий арендатор видит данные. Для чувствительных данных — `clearArray: true` или `CryptographicOperations.ZeroMemory`.

## 8. Применение в проектах

- **ASP.NET Core:** STJ, `StreamReader`, response buffering, `IFormFile.CopyToAsync` уже используют пул. Свой код: обработка тел запросов, прокси/стриминг (`Stream.CopyToAsync` с пулом), генерация отчётов.
- **Микросервисы:** consumer'ы брокеров — буфер на сообщение из пула + обязательный `Return` после ack; метрика промахов (`BufferAllocated`) показывает, хватает ли ёмкости партиций при пиках.
- **Umbraco:** импорт медиа/CSV, ImageSharp (собственный пул `MemoryAllocator` с лимитами — настраивайте его в Umbraco `ImagingSettings` ⚠️), генерация sitemap для больших сайтов.

## 9. Практическое задание

1. Выполни [[11 — Practical Labs/04--array-span-arraypool|Lab 04 — Array, Span, ArrayPool]].
2. BenchmarkDotNet `[MemoryDiagnoser]`: `new byte[100_000]` vs `Rent/Return` при 1 и 16 потоках (`[Params]`); посмотреть Gen0/Gen2 колонки.
3. `dotnet-trace collect --providers System.Buffers.ArrayPoolEventSource:0xFFFFFFFF:5 -p <pid>` под нагрузкой (`bombardier`/`k6`) — посчитать `BufferAllocated` vs `BufferRented`.
4. Специально сделай double return в тестовом API и докажи порчу данных между параллельными запросами (интеграционный тест) — запиши это как аргумент для code review.
5. Поиграй с `DOTNET_SYSTEM_BUFFERS_SHAREDARRAYPOOL_MAXARRAYSPERPARTITION=4` и посмотри рост промахов.

## 10. Senior/Lead вопросы

- Почему `Rent` возвращает степень двойки и что это значит для API, получающих массив?
- Как пул решает проблему LOH и почему он сам может стать «утечкой» working set?
- Почему use-after-return — уязвимость, а не просто баг?
- Когда нужен отдельный `ArrayPool.Create`, а не `Shared`?

## 11. Официальные источники

- [ArrayPool<T> — API docs](https://learn.microsoft.com/en-us/dotnet/api/system.buffers.arraypool-1)
- [SharedArrayPool.cs (dotnet/runtime)](https://github.com/dotnet/runtime/blob/main/src/libraries/System.Private.CoreLib/src/System/Buffers/SharedArrayPool.cs)
- [Stephen Toub — Performance Improvements in .NET 6 (ArrayPool)](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-6/)
- [Memory<T> usage guidelines — ownership](https://learn.microsoft.com/en-us/dotnet/standard/memory-and-spans/memory-t-usage-guidelines)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/memorypool-t|MemoryPool<T>]] · [[02 — Memory Management/Topics/stackalloc|stackalloc]] · [[02 — Memory Management/Topics/memory-t|Memory<T>]]
- [[03 — Garbage Collector/Topics/large-object-heap|Large Object Heap]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Fragmentation]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Рисую путь Rent/Return через TLS и партиции.
- [ ] Знаю условия trim и почему пул держит память после пика.
- [ ] Измерил промахи пула через EventSource.
- [ ] Сформулировал правила использования пула для команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
