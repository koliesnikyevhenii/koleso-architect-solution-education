---
title: "Object Header"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Object Header

> [!summary] Коротко
> Перед каждым объектом в GC heap CoreCLR хранит **object header** (`ObjHeader`, на x64 — 8 байт, из них используются 4): битовое поле, в котором живёт либо **thin lock** (id потока-владельца + рекурсия для `lock`/`Monitor`), либо **hash code** из `RuntimeHelpers.GetHashCode`, либо **индекс sync block** — когда нужно и то и другое, или есть contention, или `Monitor.Wait`. Плюс несколько GC-битов (mark/pinned в фоновом GC). Ссылка на объект указывает **после** header'а — на MethodTable-указатель. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

Раскладка объекта на x64 (CoreCLR):

```
 адрес-8  [ ObjHeader: 4 байта padding | 4 байта sync block value ]
 адрес+0  [ MethodTable* (8 байт) ]          ← ссылка на объект указывает сюда
 адрес+8  [ поля ... ]
```

Минимальный объект — **24 байта** на x64 (header 8 + MT 8 + минимум 8 под поля, даже если их нет — чтобы GC мог превратить свободное место в «free object»), **12 байт** на x86.

Значение 32-битного «sync block value» (упрощённо, ⚠️ точные биты см. `syncblk.h`):
- старшие биты — флаги: `BIT_SBLK_FINALIZER_RUN`, `BIT_SBLK_GC_RESERVE`, `BIT_SBLK_SPIN_LOCK`, `BIT_SBLK_IS_HASH_OR_SYNCBLKINDEX`, `BIT_SBLK_IS_HASHCODE`;
- если `IS_HASH_OR_SYNCBLKINDEX` = 0 → **thin lock**: ~16 бит managed thread id + ~6 бит recursion level;
- если установлен и `IS_HASHCODE` = 1 → в оставшихся ~26 битах — **hash code**;
- если установлен и `IS_HASHCODE` = 0 → **индекс в SyncBlock table**.

## 2. Зачем это нужно

- Объясняет **накладные расходы** каждого объекта (header + MT = 16 байт).
- Объясняет, **почему `lock(obj)` без contention дешёвый** (CAS в header) и почему с contention — дороже (раздувание до SyncBlock, ожидание на событии ядра).
- Объясняет, почему `RuntimeHelpers.GetHashCode(obj)` стабилен на всё время жизни объекта несмотря на компактацию GC (хеш хранится в header, а не вычисляется из адреса).
- Production-кейс: в дампе тысячи SyncBlock'ов (`!syncblk`) — признак массового `lock` на разных объектах или «вечных» `Monitor.Wait`; deadlock виден как «owned by thread X, waiting threads…».

## 3. Как работает под капотом

**`Monitor.Enter(obj)`** (через `lock`):
1. Прочитать header. Если пуст — CAS записать thin lock (свой thread id, recursion = 0). Готово — без аллокаций.
2. Если thin lock наш — увеличить recursion.
3. Если thin lock чужой — короткий **spin** (адаптивный), затем «раздуть»: выделить **SyncBlock** в `SyncBlockCache`, перенести туда состояние (владелец, рекурсия) и записать в header индекс. SyncBlock содержит `AwareLock` (с ожиданием на событии) и `SyncBlock::m_Monitor`, а также может хранить hash code, COM-данные, слабые ссылки ⚠️.
4. Если в header уже **hash code** — thin lock некуда положить → сразу SyncBlock (и hash переезжает туда).

**`RuntimeHelpers.GetHashCode`** (используется `object.GetHashCode()` по умолчанию): если header пуст — сгенерировать псевдослучайный hash (per-thread генератор) и записать с флагом; если там thin lock — раздуть до SyncBlock и хранить hash там.

**SyncBlock cleanup**: SyncBlock'и освобождаются, когда GC обнаруживает, что объект-владелец умер; финализационный поток/GC чистят таблицу. Утечка SyncBlock'ов = утечка объектов.

**GC использует header**: во время marking в некоторых режимах бит в header/MT-указателе помечает «живой» объект; pinning в фоновом GC; `BIT_SBLK_FINALIZER_RUN` — чтобы `GC.ReRegisterForFinalize` работал корректно.

## 4. История и сравнение платформ

- .NET Framework 2.0+: та же схема thin lock / SyncBlock.
- **.NET Core 3.0+**: `Monitor` и `AwareLock` оптимизированы (spin-wait tuning).
- **.NET 9 (C# 13)**: новый тип **`System.Threading.Lock`** — отдельный объект-лок, **не использующий object header**; `lock (lockObj)` с переменной типа `Lock` компилируется в `lockObj.EnterScope()` — быстрее и без SyncBlock-инфляции. Рекомендуется для нового кода. См. [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]].
- **.NET 10–11**: ⚠️ CoreCLR частично перевёл реализацию `Monitor`/thin lock в managed-код (`ObjectHeader.CoreCLR.cs`) — сверь с исходниками `System.Private.CoreLib` своей версии.
- **NativeAOT**: header тоже есть; thin lock и hash реализованы в managed-коде `ObjectHeader`, SyncBlock заменён «sync table» ⚠️.
- **Mono**: другая схема (`MonoThreadsSync` через «lock word»).

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

var o = new object();
Dump(o, "new");
lock (o) { Dump(o, "thin lock held"); }
Dump(o, "released");
int h = RuntimeHelpers.GetHashCode(o);
Dump(o, $"hash {h:X}");
lock (o) { Dump(o, "lock after hash → SyncBlock"); }

static unsafe void Dump(object obj, string label)
{
    // ⚠️ Учебный хак, CoreCLR x64: header находится за 8 байт до MT*, значимы младшие 4 байта header'а
    nint objPtr = *(nint*)Unsafe.AsPointer(ref obj);
    uint header = *(uint*)(objPtr - 4);
    Console.WriteLine($"{label,-32} 0x{header:X8}");
}
```

Ожидаемое наблюдение (x64, ⚠️ значения зависят от версии/потока): `new` → `0x00000000`; под `lock` — маленькое число (thread id в младших битах); после `GetHashCode` — установлены старшие биты `0x0C000000|hash`; `lock` после хеша — header содержит `0x08000000|index` (SyncBlock). В дампе: `syncblk` покажет созданный блок.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> ThinLock: Monitor.Enter (CAS)
    ThinLock --> Empty: Monitor.Exit
    Empty --> Hash: GetHashCode()
    ThinLock --> SyncBlock: contention / Wait / нужен hash
    Hash --> SyncBlock: Monitor.Enter
    SyncBlock --> [*]: объект умер → GC освобождает блок
```

## 7. Частые ошибки

- `lock(this)`, `lock(typeof(T))`, `lock("string")` — внешний код может взять тот же лок; строковые литералы интернированы глобально.
- Lock на value type → boxing каждый раз → новый объект → лок не работает (компилятор запрещает `lock(int)`, но `lock((object)x)` — нет).
- Считать, что `GetHashCode()` по умолчанию зависит от адреса.
- Использовать `Monitor` в async-коде (`await` внутри `lock` запрещён компилятором; `Monitor.Enter` + `await` = выход на другом потоке → `SynchronizationLockException`).
- Оценивать память, забывая про 16 байт на каждый объект.

## 8. Применение в проектах

- **ASP.NET Core:** для синхронизации in-memory кешей и singleton-состояния — `System.Threading.Lock` (.NET 9+) или lock-free (`ConcurrentDictionary`, `Interlocked`); для async — `SemaphoreSlim`. Высокая contention видна в `dotnet-counters` (`monitor-lock-contention-count`).
- **Микросервисы:** распределённые блокировки — не про header; но локальный lock вокруг I/O под нагрузкой убивает throughput и ThreadPool.
- **Umbraco:** кастомные кеши в composers и `static` словари с `lock` — частый источник contention на больших сайтах; проверяй `monitor-lock-contention-count` при нагрузочном тесте.

> [!tip] Архитектору
> Правило для guidelines: новый код — `System.Threading.Lock` для коротких критических секций, `SemaphoreSlim` для async, никаких lock на публично доступных объектах. Метрика contention — часть стандартного дашборда сервиса.

## 9. Практическое задание

1. Запусти пример (`<AllowUnsafeBlocks>true</AllowUnsafeBlocks>`) и запиши значения header на каждом шаге.
2. Создай 1000 объектов, у каждого вызови `GetHashCode()` и `lock` — в дампе `syncblk` покажет рост таблицы.
3. Benchmark: `lock(object)` vs `lock(Lock)` (.NET 9+) без contention и с 8 потоками; `[ThreadingDiagnoser]` покажет `Lock Contentions`.
4. `dotnet-counters monitor --counters System.Runtime` → `monitor-lock-contention-count` под нагрузкой.
5. Сделай [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02]].

## 10. Senior/Lead вопросы

- Что такое thin lock и когда он превращается в SyncBlock?
- Почему hash code объекта не меняется после компактации?
- Чем `System.Threading.Lock` лучше `lock(object)` и как компилятор отличает их?
- Почему минимальный размер объекта 24 байта на x64?

## 11. Официальные источники

- [runtime/src/coreclr/vm/syncblk.h](https://github.com/dotnet/runtime/blob/main/src/coreclr/vm/syncblk.h)
- [BOTR — Threading (monitors)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/threading.md)
- [System.Threading.Lock](https://learn.microsoft.com/en-us/dotnet/api/system.threading.lock)
- [SOS: syncblk, dumpobj](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/sos-debugging-extension)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]]
- [[05 — Threading and Concurrency/Topics/monitor|Monitor]] · [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
