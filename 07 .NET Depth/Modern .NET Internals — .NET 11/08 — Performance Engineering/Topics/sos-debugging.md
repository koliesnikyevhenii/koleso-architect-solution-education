---
title: "SOS Debugging"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# SOS Debugging

> [!summary] Коротко
> SOS (Son of Strike) — расширение отладчика, которое «понимает» CLR: показывает managed-стеки, объекты, MethodTable, GC-кучу, lock-и, async state machines. Его движок работает в `dotnet-dump analyze`, WinDbg, lldb и (частично) в Visual Studio. В [[08 — Performance Engineering/00 — Performance Engineering]] это язык, на котором читают дампы и живые процессы, а также окно в структуры runtime из глав 01–03.

## 1. Что это такое

Набор команд поверх **DAC** (Data Access Component) — библиотеки, которая умеет читать внутренние структуры CoreCLR из чужой памяти (дамп или остановленный процесс), не исполняя кода runtime. Хосты:
- `dotnet-dump analyze` — встроенный SOS, без нативного отладчика;
- **WinDbg** (Windows): `!clrstack`, `!dumpheap`… + нативные стеки, `!analyze -v`, TTD (Time Travel Debugging);
- **lldb** (Linux/macOS): `dotnet-sos install` → `sos clrstack` / `clrstack`.

## 2. Зачем это нужно

Ответить на вопросы, на которые нет метрики: почему объект жив (`gcroot`), что за поток держит lock (`syncblk`), какой метод на этом адресе (`ip2md`), как выглядит JIT-код (`clru`), какие finalizer-ы в очереди (`finalizequeue`), где фрагментация (`dumpheap -stat` → `Free`), куда ушла память вне GC (`eeheap`, `lm`). Плюс учебная ценность: можно **увидеть** `MethodTable`, object header, поколения — темы глав [[01 — CLR Architecture/Topics/methodtable|MethodTable]] и [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]].

## 3. Как работает под капотом

- Отладчик даёт SOS абстракцию «прочитай память / регистры / список модулей». SOS загружает `mscordaccore` **версии runtime цели** (из дампа берётся по build-id, качается с `https://msdl.microsoft.com/download/symbols`).
- DAC знает layout `Thread`, `MethodTable`, `EEClass`, `MethodDesc`, GC heap (regions в .NET 7+, раньше segments), `SyncBlock` table, handle table.
- `dumpheap` проходит GC heap объект за объектом: читает `MethodTable*` из первого указателя объекта, берёт базовый размер (+ компонент × длина для массивов) и переходит к следующему. Поэтому повреждённая куча ломает обход — `verifyheap` это ловит.
- `gcroot` строит граф от корней (стеки — через GC info JIT-кода, handles, finalizer queue, statics) до цели — дорого на больших кучах.
- `clrstack` раскручивает managed-кадры по unwind info JIT/R2R-кода; `-a` даёт args/locals (в оптимизированном коде часто `<no data>`).

## 4. История и сравнение платформ

- **.NET Framework:** `.loadby sos clr` в WinDbg, `psscor4`, `sosex` (сторонний, `!dlk` для deadlock).
- **.NET Core:** SOS переехал в репозиторий `dotnet/diagnostics`, распространяется через `dotnet-sos` и встроен в `dotnet-dump`; кросс-платформенный через lldb.
- **.NET 6–8:** новые команды `parallelstacks`, `dumpasync`, `threadpoolqueue`, `dumpconcurrentdictionary`, `timerinfo`, `taskstate` (⚠️ привязка к версиям не проверена; список команд — по актуальной документации dotnet-dump).
- **.NET 7+:** GC regions — вывод `eeheap -gc` и `dumpgen` изменился. ⚠️ Мелкие отличия вывода между версиями SOS ожидаемы.
- Альтернатива для автоматизации — **ClrMD** (`Microsoft.Diagnostics.Runtime`) — та же модель как C#-API.

## 5. Пример C# / IL

Исследуем объект и его тип:

```csharp
record Customer(int Id, string Name);
static readonly List<Customer> Cache = new();
// ... Cache.Add(new Customer(42, "Ann"));  затем снять дамп
```

```text
> dumpheap -type Customer -stat
> dumpheap -mt <MT>                 # адреса экземпляров
> dumpobj <addr>                    # поля: Id = 42, Name -> строка
> dumpmt -md <MT>                   # MethodTable + методы (JIT/PreJIT/NONE)
> gcroot <addr>                     # static List<Customer> → массив → объект
> name2ee Shop.Api.dll Shop.Api.Pricing.Calculate
> clru <MethodDesc или IP>          # аннотированный ассемблер JIT-кода
> eeheap -gc                        # регионы/поколения, размеры
> finalizequeue                     # объекты с финализаторами
```

ClrMD-автоматизация (для CI-проверок дампов или собственного «анализатора»):

```csharp
using Microsoft.Diagnostics.Runtime;
using var dt = DataTarget.LoadDump("app.dmp");
var rt = dt.ClrVersions[0].CreateRuntime();
var top = rt.Heap.EnumerateObjects()
    .GroupBy(o => o.Type?.Name)
    .Select(g => (Type: g.Key, Size: g.Sum(o => (long)o.Size)))
    .OrderByDescending(x => x.Size).Take(10);
foreach (var t in top) Console.WriteLine($"{t.Size,15:N0} {t.Type}");
```

## 6. Схема

```mermaid
flowchart LR
    H["Хост: dotnet-dump / WinDbg / lldb / ClrMD"] --> SOS["SOS команды"]
    SOS --> DAC["mscordaccore (версия = runtime цели)"]
    DAC --> M["Память цели: дамп или live-процесс"]
    M --> S1["Thread / stack + GC info"]
    M --> S2["GC heap: regions, objects, MethodTable"]
    M --> S3["SyncBlock table, handle table, finalizer queue"]
```

## 7. Частые ошибки

- Несовпадение DAC/runtime версии (`Failed to load data access module`) → `setclrpath` или symbol server.
- `gcroot` на миллионах объектов — часы; сначала `dumpheap -stat`, сузить тип, брать несколько адресов.
- Доверять `clrstack -a` locals в Release — оптимизатор их выкинул.
- Считать `dumpheap` размер «retained size» — это shallow size; удержание считает PerfView/VS/dotMemory.
- Live-attach WinDbg к prod-процессу останавливает его целиком.

## 8. Применение в проектах

- **ASP.NET Core:** `dumpasync` и `pstacks` для «висящих» запросов; `dumpheap -stat` с `-min 85000` для LOH-давления от больших JSON-буферов/`MemoryStream`.
- **Микросервисы:** ClrMD-скрипт, который из дампа выдаёт top-типов, число потоков в `Wait`, владельцев `syncblk` — прикладывается к инцидентам автоматически.
- **Umbraco:** `dumpheap -stat` по `Umbraco.Cms.*` типам показывает размер content cache и property value converters; `finalizequeue` — неосвобождённые Lucene/Examine ресурсы.

> [!tip] Архитектору
> SOS нужен архитектору не каждый день, но умение «прочитать дамп» отличает решения на фактах от решений на догадках во время major incident. Достаточно 15 команд + ClrMD для автоматизации.

## 9. Практическое задание

1. `dotnet tool install -g dotnet-sos && dotnet-sos install` (lldb) или WinDbg из Microsoft Store.
2. Сними `Heap` дамп сервиса с кэшем `List<Customer>`: пройди цепочку `dumpheap -stat → -mt → dumpobj → gcroot`.
3. `dumpmt -md` для своего типа: посмотри, какие методы `JIT`, какие `NONE` (ещё не вызывались) — свяжи с [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]].
4. `clru` на горячем методе после прогрева и до (Tier-0 vs Tier-1).
5. Напиши ClrMD-утилиту top-10 типов и сравни с `dumpheap -stat`.

## 10. Senior/Lead вопросы

- Что такое DAC и почему SOS не может выполнять код в дампе?
- Чем shallow size отличается от retained size и какой инструмент даёт второе?
- Как найти, какой managed-метод соответствует адресу из нативного стека?
- Когда WinDbg лучше `dotnet-dump`?

## 11. Официальные источники

- [SOS debugging extension](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/sos-debugging-extension)
- [dotnet-sos](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-sos) · [dotnet/diagnostics](https://github.com/dotnet/diagnostics)
- [ClrMD](https://github.com/microsoft/clrmd) · [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]]
- [[01 — CLR Architecture/Topics/object-header|Object Header]] · [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]] · [[03 — Garbage Collector/Topics/gc-roots|GC Roots]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю роль DAC и симптом несовпадения версий.
- [ ] Прошёл цепочку от типа до корня удержания.
- [ ] Посмотрел MethodTable и JIT-код своего метода.
- [ ] Написал ClrMD-скрипт анализа дампа.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
