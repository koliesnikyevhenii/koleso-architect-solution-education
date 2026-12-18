---
title: "Memory Management"
status: not-started
difficulty: senior
estimated_hours: 19
week: 2
tags: [dotnet-internals, memory-management]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 2. Memory Management

> [!summary] Фокус недели
> Построить одну модель памяти .NET-процесса: **где живут данные** (регистры/стек, GC heap, native), **как выглядят байты** (layout, alignment, boxing), **как к ним обращаться без копий** (byrefs, `Span`/`Memory`, `ref struct`, `scoped`), **как переиспользовать** (пулы) и **как освобождать то, что не видит GC** (native memory, ресурсы). Механика сборки мусора — следующая неделя: [[03 — Garbage Collector/00 — Garbage Collector]].

## Результат недели

К концу недели ты можешь без конспекта:
- нарисовать память процесса (GC heap + native + стеки + код) и объяснить OOMKilled при «маленьком» heap;
- разобрать layout объекта, массива, строки и struct с padding; посчитать реальный размер кеша;
- объяснить, почему `Span<T>` — `ref struct`, через то, как GC работает с interior pointers;
- выбрать между `stackalloc`, `ArrayPool`, `MemoryPool`, native-памятью и обычным `new` по измерениям;
- показать в JIT disasm escape analysis (.NET 9–10), отсутствие bounds checks и boxing;
- сформулировать правила для команды: struct vs class, пулы и ownership, unsafe-зоны, disposal в DI.

> [!warning] Уровень утверждений
> Разделяй storage location, lifetime и ownership. Value type не означает автоматически stack allocation; `Span<T>` — безопасное представление области памяти с ограниченным временем жизни. Всё, что сказано о layout, размерах, порогах пулов и stack allocation JIT, — **implementation detail CoreCLR конкретной версии и архитектуры** (здесь — .NET 11, x64/Arm64, 64-bit).

> [!tip] Архитектору
> Из этой главы архитектору нужны не трюки, а **решения и стандарты**: бюджет памяти контейнера (heap + native), политика пулов и ownership буферов в API, правила для struct/record, граница unsafe-кода, disposal и lifetime в DI. Микрооптимизации — только по профилю.

## Учебные темы

- [ ] [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]]
- [ ] [[02 — Memory Management/Topics/value-types-vs-reference-types|Value Types vs Reference Types]]
- [ ] [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing and Unboxing]]
- [ ] [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]]
- [ ] [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]]
- [ ] [[02 — Memory Management/Topics/span-t|Span<T>]]
- [ ] [[02 — Memory Management/Topics/memory-t|Memory<T>]]
- [ ] [[02 — Memory Management/Topics/ref-struct|ref struct]]
- [ ] [[02 — Memory Management/Topics/ref-in-out-scoped|ref, in, out, scoped]]
- [ ] [[02 — Memory Management/Topics/stackalloc|stackalloc]]
- [ ] [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]]
- [ ] [[02 — Memory Management/Topics/memorypool-t|MemoryPool<T>]]
- [ ] [[02 — Memory Management/Topics/unsafe-api|Unsafe API]]
- [ ] [[02 — Memory Management/Topics/native-memory|Native Memory]]
- [ ] [[02 — Memory Management/Topics/managed-and-unmanaged-resources|Managed and Unmanaged Resources]]

## Модель раздела

```mermaid
flowchart TB
    subgraph Proc["Процесс .NET (cgroup limit)"]
        subgraph Th["Потоки"]
            REG["Регистры / stack frames: локалы, byrefs, stackalloc, stack-allocated objects (.NET 9-10)"]
        end
        subgraph GCH["GC heap (следующая неделя)"]
            SOH["SOH Gen0/1/2: объекты header|MT|поля, boxes, массивы"]
            LOH["LOH ≥ 85 000 B"]
            POH["POH: pinned (Kestrel блоки)"]
        end
        subgraph NAT["Native"]
            RT["runtime: loader/code heaps, GC bookkeeping"]
            NM["NativeMemory / native libs / SafeHandle"]
        end
    end
    REG -- "ссылки (roots)" --> SOH
    REG -- "Span/byref: interior pointer" --> SOH
    REG -- "Span из указателя" --> NM
    POOL["ArrayPool / MemoryPool"] -- "переиспользует" --> SOH
    POOL -- "pinned blocks" --> POH
    OWN["IDisposable / SafeHandle / DI scope"] -- "детерминированно освобождает" --> NM
```

| Слой | Вопрос | Темы |
|---|---|---|
| Где | стек, heap или native; что решает JIT | Stack vs Heap, Value vs Reference, Native Memory |
| Как выглядит | байты объекта, padding, cache lines, box | Object Layout, Alignment, Boxing |
| Как обращаться | byref без копий и с проверкой lifetime | Span, Memory, ref struct, ref/in/out/scoped, Unsafe |
| Как переиспользовать | без аллокаций и без LOH | stackalloc, ArrayPool, MemoryPool |
| Как освобождать | то, что не видит GC | Native Memory, Managed/Unmanaged Resources |

## Порядок изучения

1. **Фундамент (≈3 ч):** Stack vs Heap → Value vs Reference → Boxing. Цель — убрать миф «struct = стек», понять скрытые аллокации.
2. **Байты (≈2 ч):** Object Memory Layout → Memory Alignment. Сразу [[11 — Practical Labs/02--object-header-and-methodtable|Lab 02]].
3. **Доступ без копий (≈4.75 ч):** ref/in/out/scoped → Span → ref struct → Memory. Идём от byref (IL `T&`) к типам, построенным на нём.
4. **Переиспользование (≈2.5 ч):** stackalloc → ArrayPool → MemoryPool. Затем [[11 — Practical Labs/04--array-span-arraypool|Lab 04]].
5. **За пределами GC (≈3.25 ч):** Unsafe API → Native Memory → Managed/Unmanaged Resources. Затем [[11 — Practical Labs/06--diagnose-memory-leak|Lab 06]] (сценарий подписки и native-утечки).

Итого: ≈15.25 ч тем + ≈4 ч лабораторных (02, 03, 04, 06) ≈ **19 ч** (≈ 1.5–2 недели при 10–12 ч/нед).

## Ключевые числа и умолчания (.NET 11, x64)

| Что | Значение | Где подробно |
|---|---|---|
| Object header + MethodTable* | 8 + 8 = 16 B; минимум объекта 24 B | [[02 — Memory Management/Topics/object-memory-layout\|Layout]] |
| Boxed `int` | 24 B | [[02 — Memory Management/Topics/boxing-and-unboxing\|Boxing]] |
| `Span<T>` / `Memory<T>` | 16 B (ref + int) / 16 B (object + 2×int) | [[02 — Memory Management/Topics/span-t\|Span]] |
| Порог LOH | 85 000 B | [[03 — Garbage Collector/Topics/large-object-heap\|LOH]] |
| `ArrayPool.Shared` | 27 bucket'ов 16…2³⁰, TLS 1 массив/размер/поток, ≤32 на партицию × ядра, trim после Gen2 | [[02 — Memory Management/Topics/arraypool-t\|ArrayPool]] |
| Kestrel `PinnedBlockMemoryPool` | блоки 4 KB в POH; eviction простоя с .NET 10 | [[02 — Memory Management/Topics/memorypool-t\|MemoryPool]] |
| Стек потока | 1 MB (Windows), 1.5 MB (Linux) ⚠️ | [[02 — Memory Management/Topics/stack-vs-heap\|Stack vs Heap]] |
| Практичный порог `stackalloc` | 256–1024 B, иначе пул | [[02 — Memory Management/Topics/stackalloc\|stackalloc]] |
| GC heap hard limit в контейнере | 75 % лимита cgroup по умолчанию | [[02 — Memory Management/Topics/native-memory\|Native Memory]] |
| Cache line | 64 B (x64), 128 B Apple M ⚠️ | [[02 — Memory Management/Topics/memory-alignment\|Alignment]] |

## Что нового по версиям (сжатая лента)

- **.NET Core 2.1 / C# 7.2** — `Span`/`Memory`/`ref struct`/`in`/пулы как первоклассные инструменты.
- **.NET 5** — POH, `[SkipLocalsInit]`, `GetArrayDataReference`. **.NET 6** — `NativeMemory`, ArrayPool до 2³⁰ ⚠️.
- **.NET 7 / C# 11** — ref fields, `scoped`. **.NET 8 / C# 12** — `[InlineArray]`, `UnsafeAccessor`, `Unsafe.BitCast`, `ref readonly`.
- **.NET 9 / C# 13** — `allows ref struct`, ref struct с интерфейсами, stack allocation boxes.
- **.NET 10 / C# 14** — stack allocation малых массивов и делегатов, escape analysis через поля struct; first-class span; eviction пулов Kestrel.
- **.NET 11 / C# 15** — `union` (struct + `object?`, value-кейсы **боксятся**), memory-safety **preview** (`requires-unsafe`, `unsafe(expr)`, pointer relaxations), `ExtendedLayout(CStruct/CUnion)`, BCE после `!span.IsEmpty`, `ReadOnlyMemoryStream`/`ReadOnlySequenceStream`, fix cgroup v2 root limits.

## Что архитектор должен знать vs deep-dive

| Должен знать (решения) | Deep-dive (по необходимости) |
|---|---|
| Бюджет памяти = GC heap + native + стеки + код; как мониторить в Kubernetes | Точный алгоритм auto layout и GCDesc |
| Struct vs class/record: правила для команды, strongly-typed IDs | ABI передачи struct в регистрах, physical promotion |
| Ownership буферов в API (`IMemoryOwner`, кто вызывает `Dispose`) | Внутренности `SharedArrayPool` (TLS, trim) |
| Use-after-return в пуле = утечка данных между запросами | Stack probing, frame layout с `localloc` |
| Граница unsafe-кода и C# 15 memory-safety | Отдельные `Unsafe.*` интринсики и их asm |
| Disposal и lifetime в DI, `HttpClient`, подписки | Handle recycling и ref counting `SafeHandle` |
| Когда escape analysis сделает работу сам (.NET 10+) | Условия escape в JIT (`DOTNET_JitObjectStackAllocation*`) |

## Практика

Лабораторные этой главы из [[11 — Practical Labs/00 — Practical Labs]]:

- [[11 — Practical Labs/02--object-header-and-methodtable|02 — Object Header and MethodTable]] — layout, `dumpobj`, `Unsafe.SizeOf` vs `Marshal.SizeOf`.
- [[11 — Practical Labs/03--boxing-cost|03 — Boxing Cost]] — boxing на .NET 8 vs 11, escape analysis.
- [[11 — Practical Labs/04--array-span-arraypool|04 — Array, Span, ArrayPool]] — аллокации, LOH, пул под нагрузкой.
- [[11 — Practical Labs/06--diagnose-memory-leak|06 — Diagnose Memory Leak]] — подписки, transient в root scope, native-утечка.

Инструменты недели: BenchmarkDotNet (`[MemoryDiagnoser]`, `[DisassemblyDiagnoser]`), `DOTNET_JitDisasm`, SharpLab, ObjectLayoutInspector, `dotnet-counters`, `dotnet-trace` (AllocationTick, ArrayPoolEventSource), `dotnet-dump` (`dumpobj`, `dumpheap -stat`, `gcroot`, `eeheap`). Фиксируй версии SDK, runtime, ОС, архитектуру CPU, конфигурацию и команду запуска. Не превращай один замер в универсальное утверждение.

> [!note] Связь с другими курсами
> Практика zero-allocation (Span-парсинг, ownership, BenchmarkDotNet) — в [[Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление|Метапрограммирование и Zero-Allocation]] (уроки 1–4); пулы, Pipelines и SIMD в конвейерах — в [[High-Performance Data Processing в .NET — курс/00 — Оглавление|High-Performance Data Processing]] (уроки 2–3, 6). Эта глава — механика runtime под ними: читай её **до** или **параллельно** с этими уроками, а практику не дублируй.

## Ошибки и анти-паттерны

- Принимать деталь CoreCLR за гарантию C# («struct всегда на стеке», «поля лежат в порядке объявления»).
- Объяснять performance без контролируемого эксперимента; писать `Unsafe`-циклы там, где JIT уже убрал bounds checks.
- Use-after-return / double return буферов пула; хранение `Span`-данных через `Unsafe`.
- `stackalloc` от внешнего размера; рекурсия без лимита глубины.
- Sizing контейнера по GC heap без учёта native.
- Финализаторы «на всякий случай»; transient `IDisposable` из root provider; подписки singleton → scoped.
- Переносить вывод между .NET Framework, разными версиями .NET и архитектурами CPU без проверки.

## Применение

- **ASP.NET Core:** allocations/request на hot endpoints, Kestrel Pipelines и его пул, `Utf8JsonReader`/STJ, `HttpContext.Items` boxing, `IHttpClientFactory`, disposal в DI.
- **Микросервисы:** бюджет памяти pod'а (heap + native + стеки), glibc-фрагментация, пулы в consumer'ах брокеров и владение `ReadOnlyMemory<byte>` тела сообщения, strongly-typed IDs как struct.
- **Umbraco:** память NuCache/кешей контента (layout × число узлов), `Value<T>()` boxing в Razor, ImageSharp-буферы, `UmbracoContextReference`/`CoreScope` через `using` в фоновых задачах, рекурсивный обход дерева.
- **Edge AI / робототехника:** выровненные native-буферы под кадры и тензоры, `SafeHandle` для native SDK.

## Вопросы Senior/Lead

- Как проверить утверждение «этот код не аллоцирует» в конкретном runtime и что будет опровергающим результатом?
- Почему `Span<T>` не может жить в heap — что именно не умеет GC?
- Почему процесс получил OOMKilled при GC heap 300 МБ и лимите 1 ГБ?
- Как пул буферов может стать уязвимостью и как это предотвратить на уровне API?
- Какие изменения .NET 9–11 уменьшают потребность в ручных оптимизациях памяти, а какие (C# 15 unions) добавляют новые аллокации?
- Где граница между публичным контрактом и implementation detail в каждой теме недели?

## Источники

- [BOTR — Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr) (Garbage Collection Design, Type Loader, Type System)
- Konrad Kokosa, *Pro .NET Memory Management* — [prodotnetmemory.com](https://prodotnetmemory.com/) (2-е изд. охватывает .NET 8 ⚠️)
- [Memory and spans — Microsoft Learn](https://learn.microsoft.com/en-us/dotnet/standard/memory-and-spans/)
- [What's new in .NET 10 runtime — Stack allocation](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#stack-allocation)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [C# 15](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-15)
- Stephen Toub — [Performance Improvements in .NET 8/9/10/11](https://devblogs.microsoft.com/dotnet/author/toub/)
- [source.dot.net](https://source.dot.net/) — `Span.cs`, `Memory.cs`, `SharedArrayPool.cs`, `NativeMemory.cs`
- [learn (ru)](https://learn.microsoft.com/ru-ru/dotnet/)

## Связанные заметки

- [[00 — Dashboard]]
- [[01 — CLR Architecture/00 — CLR Architecture]] · [[03 — Garbage Collector/00 — Garbage Collector]] · [[04 — JIT Compiler/00 — JIT Compiler]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Критерии завершения

- [ ] Объясняю модель памяти процесса и ограничения реализации без заметки.
- [ ] Выполнил лабораторные 02, 03, 04, 06 и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET (ленту версий выше могу рассказать).
- [ ] Сформулировал 5 правил памяти для своей команды (struct, пулы, unsafe, disposal, бюджет контейнера).
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
