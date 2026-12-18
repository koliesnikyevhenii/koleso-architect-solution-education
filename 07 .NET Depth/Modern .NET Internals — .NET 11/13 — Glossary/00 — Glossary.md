---
title: "Glossary"
status: not-started
difficulty: reference
estimated_hours: 1
week: null
tags: [dotnet-internals, glossary]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Glossary — Modern .NET Internals

> [!summary] Как пользоваться
> ~125 терминов, сгруппированных по главам курса. Одна строка — точное определение (что это **в CoreCLR / .NET 11**, а не «вообще»), ссылка ведёт в topic note, где механизм разобран. Не путать деталь реализации CoreCLR с гарантией ECMA-335 или спецификации C#: где это важно, в определении стоит «(деталь CoreCLR)».
> Версионные факты сверены 2026-12-18 с learn.microsoft.com «What's new in .NET 11» (GA).

## 01 — CLR Architecture

| Термин | Определение | Тема |
|---|---|---|
| CLI | Common Language Infrastructure — стандарт ECMA-335: CTS, metadata, CIL, VES; спецификация, а не реализация | [[01 — CLR Architecture/Topics/cts-and-cls]] |
| CLR | Common Language Runtime — реализация VES от Microsoft: загрузка типов, JIT, GC, EH, безопасность типов | [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono]] |
| CoreCLR | кроссплатформенный runtime современного .NET (VM + RyuJIT + GC); с .NET 11 — и runtime мобильных приложений вместо Mono | [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono]] |
| Mono | альтернативный runtime (Xamarin, Unity, WASM); в .NET 11 вытеснен CoreCLR на iOS/Android | [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono]] |
| NativeAOT runtime | урезанный runtime (бывш. CoreRT), линкуемый в нативный бинарь; без JIT, с ILC-компиляцией всего кода | [[07 — Compilation and Deployment/Topics/native-aot]] |
| Roslyn | компилятор C#/VB (C# → IL + metadata), выполняет lowering (`async`, `yield`, lambdas, pattern matching) | [[01 — CLR Architecture/Topics/roslyn-compiler]] |
| Lowering | переписывание высокоуровневой конструкции C# в более простую до эмиссии IL (например, `foreach` → `GetEnumerator`/`MoveNext`) | [[01 — CLR Architecture/Topics/roslyn-compiler]] |
| CIL / IL / MSIL | стековый байткод ECMA-335, независимый от CPU; три имени одной сущности | [[01 — CLR Architecture/Topics/cil-il-msil]] |
| Evaluation stack | абстрактный стек операндов IL; JIT превращает его в регистры/слоты, в рантайме его нет | [[01 — CLR Architecture/Topics/cil-il-msil]] |
| Metadata | таблицы ECMA-335 в PE-файле (TypeDef, MethodDef, MemberRef…) + heaps строк/блобов/GUID; основа reflection и загрузки типов | [[01 — CLR Architecture/Topics/metadata]] |
| Metadata token | 32-битный идентификатор строки metadata-таблицы (старший байт — номер таблицы), операнд IL-инструкций | [[01 — CLR Architecture/Topics/metadata]] |
| Assembly | единица развёртывания и версионирования: manifest + модули + ресурсы; identity = name, version, culture, public key token | [[01 — CLR Architecture/Topics/assembly-loading]] |
| Assembly loading / binding | разрешение ссылки на сборку в файл: TPA-список, deps.json, probing, `AssemblyLoadContext.Resolving` | [[01 — CLR Architecture/Topics/assembly-loading]] |
| TPA | Trusted Platform Assemblies — список путей framework-сборок, который host передаёт runtime при старте | [[01 — CLR Architecture/Topics/assembly-loading]] |
| AssemblyLoadContext (ALC) | изолированная область загрузки сборок; collectible ALC позволяет выгружать плагины | [[01 — CLR Architecture/Topics/assemblyloadcontext]] |
| CTS | Common Type System — модель типов CLI: value/reference types, члены, наследование, видимость | [[01 — CLR Architecture/Topics/cts-and-cls]] |
| CLS | Common Language Specification — подмножество CTS для межъязыковой совместимости (`[CLSCompliant]`) | [[01 — CLR Architecture/Topics/cts-and-cls]] |
| Type system (runtime) | представление типов в VM: TypeHandle, MethodTable, EEClass, TypeDesc; загрузка по уровням | [[01 — CLR Architecture/Topics/type-system]] |
| TypeHandle | указатель-обёртка на MethodTable или TypeDesc (для массивов/указателей/generic-параметров) — identity типа в рантайме | [[01 — CLR Architecture/Topics/type-system]] |
| MethodTable | горячая runtime-структура типа: размер экземпляра, флаги, родитель, слоты виртуальных методов, interface map; на неё указывает каждый объект | [[01 — CLR Architecture/Topics/methodtable]] |
| EEClass | «холодная» часть описания типа (поля, metadata-связи), разделяемая между инстанциациями; деталь CoreCLR | [[01 — CLR Architecture/Topics/methodtable]] |
| MethodDesc | runtime-дескриптор метода: токен, слот, указатель на precode/native code, флаги | [[01 — CLR Architecture/Topics/methoddesc]] |
| Precode / stub | маленький трамплин, через который идёт первый вызов метода до (пере)компиляции; патчится на native code | [[01 — CLR Architecture/Topics/methoddesc]] |
| Object header | 8 байт (x64) перед указателем на объект: sync block index / thin lock / hash code bits | [[01 — CLR Architecture/Topics/object-header]] |
| Sync block | запись в таблице sync blocks для «раздутого» монитора, hash code и COM-данных, когда thin lock не помещается в header | [[01 — CLR Architecture/Topics/object-header]] |
| Virtual dispatch | вызов через слот vtable в MethodTable: загрузить MT → загрузить слот → косвенный call | [[01 — CLR Architecture/Topics/virtual-method-dispatch]] |
| VSD | Virtual Stub Dispatch — interface dispatch в CoreCLR через lookup → resolve stubs с кэшем (BOTR `virtual-stub-dispatch.md`) | [[01 — CLR Architecture/Topics/virtual-method-dispatch]] |
| Shared generics | одна native-копия кода для всех reference-type инстанциаций (`__Canon`), тип берётся из generic dictionary | [[01 — CLR Architecture/Topics/generics-internals]] |
| Generic dictionary | runtime-таблица lookup'ов (handles, методы, поля) для shared generic кода | [[01 — CLR Architecture/Topics/generics-internals]] |
| Two-pass exception handling | SEH-модель CLR: 1-й проход ищет `catch`/filter, 2-й раскручивает стек и выполняет `finally` | [[01 — CLR Architecture/Topics/exception-handling]] |
| Exception filter | `catch (X) when (cond)` — выполняется в 1-м проходе до раскрутки стека | [[01 — CLR Architecture/Topics/exception-handling]] |
| Stack walking | обход кадров потока по unwind-информации и GC info; нужен GC, EH, `StackTrace`, профайлерам | [[01 — CLR Architecture/Topics/stack-walking]] |
| Funclet | вынесенный JIT'ом в отдельную «функцию» `catch`/`finally`/filter-блок с общим кадром родителя (x64/Arm64) | [[01 — CLR Architecture/Topics/stack-walking]] |

## 02 — Memory Management

| Термин | Определение | Тема |
|---|---|---|
| Stack | область потока для кадров методов (локальные, spill-слоты, return address); освобождается при возврате, не сканируется как heap | [[02 — Memory Management/Topics/stack-vs-heap]] |
| Managed heap | память под объекты, управляемая GC (сегменты/regions SOH, LOH, POH) | [[02 — Memory Management/Topics/stack-vs-heap]] |
| Value type | тип, значение которого хранится inline в месте хранения (локальная, поле, элемент массива); семантика копирования | [[02 — Memory Management/Topics/value-types-vs-reference-types]] |
| Reference type | тип, экземпляр которого живёт в heap с header + MethodTable pointer; переменная хранит ссылку | [[02 — Memory Management/Topics/value-types-vs-reference-types]] |
| Boxing | копирование value type в новый heap-объект с MethodTable, чтобы обращаться к нему как к `object`/интерфейсу | [[02 — Memory Management/Topics/boxing-and-unboxing]] |
| Unboxing | проверка типа boxed-объекта и получение managed-указателя на его данные (копирование — отдельный шаг) | [[02 — Memory Management/Topics/boxing-and-unboxing]] |
| Object layout | расположение полей экземпляра: header, MT pointer, поля (auto-layout переупорядочивает по размеру) | [[02 — Memory Management/Topics/object-memory-layout]] |
| StructLayout | атрибут `Sequential`/`Explicit`/`Auto` + `Pack`/`Size`, управляющий layout value types (особенно для interop) | [[02 — Memory Management/Topics/memory-alignment]] |
| Alignment / padding | выравнивание полей по их размеру и объекта по 8 байт (x64); padding — «пустые» байты между полями | [[02 — Memory Management/Topics/memory-alignment]] |
| `Span<T>` | ref struct (ref field + length) — безопасное окно на непрерывную память: массив, stack, native | [[02 — Memory Management/Topics/span-t]] |
| `Memory<T>` | heap-хранимый аналог Span (object + index + length), можно хранить в полях и через `await` | [[02 — Memory Management/Topics/memory-t]] |
| ref struct | value type, который может жить только на стеке (нельзя box, поля классов, до C# 13 — async/iterators) | [[02 — Memory Management/Topics/ref-struct]] |
| ref field | поле `ref T` внутри ref struct (C# 11/.NET 7) — основа `Span<T>` | [[02 — Memory Management/Topics/ref-struct]] |
| Managed pointer (byref) | `ref T` — указатель, который GC отслеживает и обновляет при перемещении объекта (interior pointer) | [[02 — Memory Management/Topics/ref-in-out-scoped]] |
| `scoped` | модификатор, запрещающий ref/ref struct покидать текущий метод (escape analysis компилятора) | [[02 — Memory Management/Topics/ref-in-out-scoped]] |
| `stackalloc` | выделение блока на стеке текущего кадра; в `Span<T>` безопасно без `unsafe` | [[02 — Memory Management/Topics/stackalloc]] |
| `ArrayPool<T>` | пул массивов с бакетами по степеням двойки; `Shared` — per-core/thread-local кэши | [[02 — Memory Management/Topics/arraypool-t]] |
| `MemoryPool<T>` | пул, выдающий `IMemoryOwner<T>` (явное владение буфером); основа Pipelines/Kestrel | [[02 — Memory Management/Topics/memorypool-t]] |
| Native memory | память вне managed heap (`NativeMemory.Alloc`, `Marshal.AllocHGlobal`, нативные библиотеки); GC её не видит | [[02 — Memory Management/Topics/native-memory]] |
| Managed / unmanaged resource | managed — память под объекты (GC); unmanaged — handles, сокеты, native память (нужен Dispose/SafeHandle) | [[02 — Memory Management/Topics/managed-and-unmanaged-resources]] |
| `Unsafe` API | `System.Runtime.CompilerServices.Unsafe` — операции без проверок (`As`, `Add`, `ReadUnaligned`) для byref | [[02 — Memory Management/Topics/unsafe-api]] |

## 03 — Garbage Collector

| Термин | Определение | Тема |
|---|---|---|
| Tracing GC | GC, определяющий живые объекты обходом графа от roots (не reference counting) | [[03 — Garbage Collector/Topics/gc-architecture]] |
| GC root | ссылка вне heap, делающая объект достижимым: локальные/регистры (по GC info), статики, handles, finalization queue | [[03 — Garbage Collector/Topics/gc-roots]] |
| GC handle | запись в handle table: Strong, Weak, WeakTrackResurrection, Pinned, Dependent | [[03 — Garbage Collector/Topics/gc-roots]] |
| Generational hypothesis | большинство объектов умирают молодыми → чаще собирать молодое поколение | [[03 — Garbage Collector/Topics/generational-gc]] |
| Gen0 / Gen1 / Gen2 | поколения SOH: gen0 — новые, gen1 — буфер, gen2 — долгоживущие; сборка gen N собирает и все младшие | [[03 — Garbage Collector/Topics/generation-0-1-2]] |
| Card table | битовая карта «грязных» участков старшего поколения, где записали ссылку на младший объект; позволяет не сканировать gen2 при gen0 GC | [[03 — Garbage Collector/Topics/generational-gc]] |
| Write barrier | код, который JIT вставляет при записи ссылки в поле heap-объекта, чтобы обновить card table | [[03 — Garbage Collector/Topics/generational-gc]] |
| Allocation context | per-thread участок gen0, в котором allocation — bump pointer без блокировок | [[03 — Garbage Collector/Topics/small-object-heap]] |
| SOH | Small Object Heap — объекты < 85 000 байт, поколения 0/1/2, компактизируется | [[03 — Garbage Collector/Topics/small-object-heap]] |
| LOH | Large Object Heap — объекты ≥ 85 000 байт; логически gen2, по умолчанию не компактизируется | [[03 — Garbage Collector/Topics/large-object-heap]] |
| POH | Pinned Object Heap (.NET 5+) — для заранее закреплённых объектов (`GC.AllocateArray(pinned: true)`), не мешает компакции SOH | [[03 — Garbage Collector/Topics/pinned-object-heap]] |
| Regions | (.NET 7+) heap разбит на регионы фиксированного размера вместо больших сегментов; поколение = набор регионов | [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11]] |
| Mark / Plan / Sweep / Compact | фазы GC: пометка живых → план перемещений → освобождение (sweep) или сдвиг с обновлением ссылок (compact) | [[03 — Garbage Collector/Topics/mark-sweep-compact]] |
| Pinning | запрет перемещать объект (`fixed`, pinned handle); фрагментирует SOH | [[03 — Garbage Collector/Topics/mark-sweep-compact]] |
| Workstation GC | один heap, сборка на потоке-инициаторе; для клиентских/малых процессов | [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc]] |
| Server GC | heap и GC-поток на логический CPU; максимальный throughput, больше памяти; по умолчанию в ASP.NET Core | [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc]] |
| Background GC | конкурентная сборка gen2 параллельно с работой приложения; gen0/1 при этом могут выполняться foreground | [[03 — Garbage Collector/Topics/background-gc]] |
| DATAS | Dynamic Adaptation To Application Sizes — Server GC динамически меняет число heaps по нагрузке; по умолчанию с .NET 9 | [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes]] |
| GC pause / STW | stop-the-world — приостановка managed-потоков на safe point на время (части) сборки | [[03 — Garbage Collector/Topics/gc-architecture]] |
| Safe point | место в коде, где GC может остановить поток и точно знает, где ссылки (GC info) | [[03 — Garbage Collector/Topics/gc-architecture]] |
| Finalization | вызов `~T()` специальным потоком после того, как объект признан мёртвым; объект переживает ещё одну сборку | [[03 — Garbage Collector/Topics/finalization]] |
| F-reachable queue | очередь объектов, готовых к финализации; это root, поэтому они и их граф живы до вызова финализатора | [[03 — Garbage Collector/Topics/finalization]] |
| `IDisposable` / `IAsyncDisposable` | детерминированное освобождение ресурсов (`using` / `await using`), независимое от GC | [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable]] |
| SafeHandle | критически финализируемая обёртка OS handle с ref-counting против handle recycling | [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable]] |
| WeakReference | ссылка через weak GC handle — не удерживает объект; short vs long (track resurrection) | [[03 — Garbage Collector/Topics/weak-references]] |
| ConditionalWeakTable | эфемерон-таблица: значение живо, пока жив ключ (dependent handle) | [[03 — Garbage Collector/Topics/weak-references]] |
| Fragmentation | свободные промежутки в heap, которые нельзя использовать под новые объекты (pinning, LOH) | [[03 — Garbage Collector/Topics/memory-fragmentation]] |
| Managed memory leak | рост heap из-за объектов, по-прежнему достижимых от roots (статика, события, кэши), а не «GC не работает» | [[03 — Garbage Collector/Topics/memory-leaks]] |

## 04 — JIT Compiler

| Термин | Определение | Тема |
|---|---|---|
| JIT | компиляция IL → машинный код при первом вызове метода (в процессе приложения) | [[04 — JIT Compiler/Topics/il-to-native-code]] |
| RyuJIT | JIT CoreCLR: importer → morph → SSA/VN-оптимизации → LSRA → codegen | [[04 — JIT Compiler/Topics/ryujit-architecture]] |
| GenTree / LIR | внутренние представления RyuJIT: дерево выражений (HIR) и линейный IR после rationalization | [[04 — JIT Compiler/Topics/ryujit-architecture]] |
| SSA / Value Numbering | формы анализа, на которых JIT доказывает равенство значений (CSE, BCE, assertion prop) | [[04 — JIT Compiler/Topics/ryujit-architecture]] |
| LSRA | Linear Scan Register Allocator — распределитель регистров RyuJIT | [[04 — JIT Compiler/Topics/ryujit-architecture]] |
| Tiered compilation | Tier0 (быстро, без оптимизаций) → после 30 вызовов + задержки → Tier1 (полная оптимизация) | [[04 — JIT Compiler/Topics/tiered-compilation]] |
| Tier0 / Tier1 / Tier1-instr | уровни кода: минимальный, полностью оптимизированный, и инструментированный для сбора PGO | [[04 — JIT Compiler/Topics/tiered-compilation]] |
| OSR | On-Stack Replacement — переход долгого цикла из Tier0 в оптимизированный код прямо в середине выполнения | [[04 — JIT Compiler/Topics/on-stack-replacement]] |
| Dynamic PGO | сбор профиля (типы, ветки) в Tier1-instr и оптимизация по нему; по умолчанию с .NET 8 | [[04 — JIT Compiler/Topics/dynamic-pgo]] |
| PGO | Profile-Guided Optimization — оптимизация по данным о реальном выполнении: static (MIBC в R2R/AOT) или dynamic (в процессе) | [[04 — JIT Compiler/Topics/dynamic-pgo]] |
| GDV | Guarded Devirtualization — `if (obj.MT == Likely) call Likely.M (inlined) else virtual call` по данным PGO | [[04 — JIT Compiler/Topics/dynamic-pgo]] |
| Inlining | подстановка тела вызываемого метода в вызывающий; открывает остальные оптимизации | [[04 — JIT Compiler/Topics/method-inlining]] |
| Devirtualization | замена virtual/interface вызова прямым, когда точный тип известен (sealed, exact type, GDV) | [[04 — JIT Compiler/Topics/devirtualization]] |
| Escape analysis / object stack allocation | доказательство, что объект не покидает метод → размещение на стеке (ограниченные случаи в .NET 9, расширено в .NET 10 ⚠️ точный список — в Toub .NET 10) | [[04 — JIT Compiler/Topics/escape-analysis]] |
| BCE | Bounds Check Elimination — удаление проверки индекса, когда JIT доказал `0 <= i < Length` | [[04 — JIT Compiler/Topics/bounds-check-elimination]] |
| Loop optimizations | loop cloning, hoisting инвариантов, inversion, (до .NET 10) ограниченный unrolling | [[04 — JIT Compiler/Topics/loop-optimizations]] |
| SIMD | одна инструкция над вектором значений; в .NET — `Vector<T>`, `Vector128/256/512<T>` | [[04 — JIT Compiler/Topics/simd]] |
| Hardware intrinsics | методы `System.Runtime.Intrinsics.X86/Arm`, которые JIT превращает в конкретные инструкции (`Avx2.Add`) | [[04 — JIT Compiler/Topics/hardware-intrinsics]] |
| x86-64-v2 | уровень ISA (SSE4.2, POPCNT, CX16…) — минимум CPU для .NET 11 на x64 | [[04 — JIT Compiler/Topics/hardware-intrinsics]] |
| CPU cache line | единица обмена кэша и памяти (обычно 64 байта); locality определяет реальную скорость | [[04 — JIT Compiler/Topics/cpu-cache]] |
| Branch prediction | угадывание CPU направления ветки; промах ≈ 10–20 тактов сброса конвейера | [[04 — JIT Compiler/Topics/branch-prediction]] |

## 05 — Threading and Concurrency

| Термин | Определение | Тема |
|---|---|---|
| OS thread / managed Thread | managed `Thread` в CoreCLR = 1:1 OS thread + runtime-структура `Thread` (GC mode, EC, alloc context) | [[05 — Threading and Concurrency/Topics/os-threads-vs-managed-threads]] |
| ThreadPool | общий пул worker-потоков + I/O completion; в .NET 6+ — managed реализация | [[05 — Threading and Concurrency/Topics/threadpool-internals]] |
| Hill climbing | алгоритм ThreadPool, подбирающий число потоков по throughput | [[05 — Threading and Concurrency/Topics/threadpool-internals]] |
| Starvation | все workers заблокированы (sync-over-async), очередь растёт, пул добавляет потоки медленно (~1–2/с сверх min) | [[05 — Threading and Concurrency/Topics/threadpool-starvation]] |
| Work stealing | у каждого worker локальная LIFO-очередь; простаивающие воруют из чужих с другого конца | [[05 — Threading and Concurrency/Topics/work-stealing]] |
| TaskScheduler | абстракция, решающая, где выполнять `Task`; `Default` = ThreadPool | [[05 — Threading and Concurrency/Topics/taskscheduler]] |
| SynchronizationContext | абстракция «куда вернуть continuation» (UI-поток, старый ASP.NET); в ASP.NET Core отсутствует | [[05 — Threading and Concurrency/Topics/synchronizationcontext]] |
| ExecutionContext | контейнер ambient-состояния (AsyncLocal, culture, security), который «течёт» через async/потоки | [[05 — Threading and Concurrency/Topics/executioncontext]] |
| Monitor / `lock` | thin lock в header → sync block при contention; spin, затем ожидание на событии | [[05 — Threading and Concurrency/Topics/monitor]] |
| `System.Threading.Lock` | (.NET 9) выделенный тип блокировки; `lock` на нём использует `EnterScope` вместо Monitor | [[05 — Threading and Concurrency/Topics/system-threading-lock]] |
| Mutex | kernel-объект для межпроцессной синхронизации; на Unix в .NET 11 named mutex по умолчанию user-scope | [[05 — Threading and Concurrency/Topics/mutex]] |
| SemaphoreSlim | лёгкий семафор с `WaitAsync` — основной async-совместимый примитив ограничения параллелизма | [[05 — Threading and Concurrency/Topics/semaphoreslim]] |
| Interlocked | атомарные RMW-операции (`lock cmpxchg`/LSE на Arm64) с полным барьером | [[05 — Threading and Concurrency/Topics/interlocked]] |
| volatile | acquire-семантика чтения / release-семантика записи поля; не делает операцию атомарной | [[05 — Threading and Concurrency/Topics/volatile]] |
| Memory barrier | инструкция/правило, запрещающее переупорядочивание памяти через себя (`Interlocked.MemoryBarrier`) | [[05 — Threading and Concurrency/Topics/memory-barriers]] |
| .NET memory model | документированные гарантии порядка в CoreCLR (сильнее ECMA): нет «выдуманных» записей, release для записи ссылок на объект | [[05 — Threading and Concurrency/Topics/net-memory-model]] |
| Race condition | результат зависит от порядка выполнения потоков; data race — конкурентный неатомарный доступ с записью | [[05 — Threading and Concurrency/Topics/race-conditions]] |
| Deadlock | циклическое ожидание ресурсов; в .NET часто `.Result` на async при SynchronizationContext | [[05 — Threading and Concurrency/Topics/deadlocks]] |
| False sharing | разные потоки пишут в разные переменные одной cache line → постоянная инвалидация | [[05 — Threading and Concurrency/Topics/false-sharing]] |
| Concurrent collections | `ConcurrentDictionary` (striped locks + lock-free reads), `ConcurrentQueue` (сегменты), `ConcurrentBag` | [[05 — Threading and Concurrency/Topics/concurrent-collections]] |
| Channels | `System.Threading.Channels` — async producer/consumer очередь с bounded backpressure | [[05 — Threading and Concurrency/Topics/system-threading-channels]] |

## 06 — Async Internals

| Термин | Определение | Тема |
|---|---|---|
| APM | Asynchronous Programming Model — пара `BeginX/EndX` + `IAsyncResult` (.NET 1.0) | [[06 — Async Internals/Topics/apm--begin-end]] |
| EAP | Event-based Async Pattern — `XAsync()` + событие `XCompleted` (.NET 2.0) | [[06 — Async Internals/Topics/eap]] |
| TPL | Task Parallel Library (.NET 4.0) — `Task`, `TaskScheduler`, `Parallel` | [[06 — Async Internals/Topics/tpl]] |
| `Task` | объект-обещание: состояние, результат/исключение, список continuations | [[06 — Async Internals/Topics/task-internals]] |
| `ValueTask<T>` | struct: результат либо `Task<T>`, либо `IValueTaskSource<T>` — без аллокации на синхронном пути; await только один раз | [[06 — Async Internals/Topics/valuetask-internals]] |
| `IValueTaskSource` | интерфейс переиспользуемого источника завершения для `ValueTask` (сокеты, Channels) | [[06 — Async Internals/Topics/valuetask-internals]] |
| `IAsyncStateMachine` | интерфейс compiler-generated машины состояний (`MoveNext`, `SetStateMachine`) | [[06 — Async Internals/Topics/iasyncstatemachine]] |
| `AsyncTaskMethodBuilder` | builder, создающий `Task`, боксящий state machine при первом реальном suspend и регистрирующий продолжения | [[06 — Async Internals/Topics/asynctaskmethodbuilder]] |
| `MoveNext` | метод state machine: исполняет код до следующего незавершённого await, сохраняет состояние и возвращается | [[06 — Async Internals/Topics/movenext]] |
| Awaiter pattern | duck-typing контракт: `GetAwaiter()`, `IsCompleted`, `OnCompleted/UnsafeOnCompleted`, `GetResult()` | [[06 — Async Internals/Topics/awaiter-pattern]] |
| Continuation | делегат/объект, который запускается при завершении awaitable и возобновляет метод | [[06 — Async Internals/Topics/continuations]] |
| `ContinueWith` | явная регистрация continuation на `Task` с опциями/планировщиком (до async/await) | [[06 — Async Internals/Topics/continuewith]] |
| `ConfigureAwait(false)` | не захватывать SynchronizationContext/TaskScheduler для продолжения | [[06 — Async Internals/Topics/configureawait]] |
| `AsyncLocal<T>` | значение, хранящееся в ExecutionContext и копируемое в продолжения (copy-on-write) | [[06 — Async Internals/Topics/asynclocal-t]] |
| EC flow / suppress | захват ExecutionContext при регистрации продолжения и восстановление при запуске; в .NET 11 пропускается, если контекст пуст | [[06 — Async Internals/Topics/executioncontext-flow]] |
| CancellationToken | struct-ссылка на `CancellationTokenSource`; кооперативная отмена через регистрацию callbacks | [[06 — Async Internals/Topics/cancellationtoken]] |
| `IAsyncEnumerable<T>` | асинхронный поток элементов; `await foreach` + `MoveNextAsync` (ValueTask) | [[06 — Async Internals/Topics/iasyncenumerable-t]] |
| I/O completion | завершение OS-операции (IOCP на Windows, epoll/kqueue на Unix), которое запускает continuation без блокированного потока | [[06 — Async Internals/Topics/i-o-completion]] |
| Runtime Async | модель async, где suspension/resumption делают JIT/VM, а не Roslyn-state machine; в .NET 11 **preview, opt-in для своего кода** (`<Features>runtime-async=on</Features>`), runtime/BCL уже собраны с ним | [[06 — Async Internals/Topics/runtime-async-in-net-11]] |
| Compiler-generated async | классическая модель: Roslyn генерирует struct state machine + builder | [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async]] |
| Async stack trace | стек с async-фреймами; с Runtime Async live stack показывает реальные методы без `AsyncMethodBuilderCore.Start` | [[06 — Async Internals/Topics/async-stack-traces]] |
| Sync-over-async | блокирующее ожидание async-кода (`.Result`, `.Wait()`) — путь к starvation/deadlock | [[06 — Async Internals/Topics/async-performance]] |

## 07 — Compilation and Deployment

| Термин | Определение | Тема |
|---|---|---|
| AOT | Ahead-of-Time — компиляция в машинный код до запуска | [[07 — Compilation and Deployment/Topics/jit-vs-aot]] |
| Native AOT | публикация в один нативный бинарь без JIT (`PublishAot`), требует trimming-совместимости | [[07 — Compilation and Deployment/Topics/native-aot]] |
| ILC | IL Compiler — компилятор Native AOT (whole-program analysis + RyuJIT как backend) | [[07 — Compilation and Deployment/Topics/native-aot]] |
| ReadyToRun (R2R) | pre-compiled native code внутри IL-сборки; ускоряет старт, при необходимости JIT перекомпилирует в Tier1 | [[07 — Compilation and Deployment/Topics/readytorun]] |
| Composite R2R | один R2R-образ для набора сборок (framework + app) с кросс-сборочным inlining | [[07 — Compilation and Deployment/Topics/readytorun]] |
| crossgen2 | компилятор, производящий R2R-код | [[07 — Compilation and Deployment/Topics/crossgen2]] |
| Trimming | удаление неиспользуемого IL при публикации (ILLink); ломается от неаннотированного reflection | [[07 — Compilation and Deployment/Topics/trimming]] |
| Trim warnings / `DynamicallyAccessedMembers` | аннотации, сообщающие тримеру, какие члены нужны reflection'у | [[07 — Compilation and Deployment/Topics/trimming]] |
| Self-contained / framework-dependent | публикация с собственным runtime или с опорой на установленный shared framework | [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent]] |
| Single-file | упаковка приложения (и опционально runtime) в один исполняемый файл с bundle | [[07 — Compilation and Deployment/Topics/single-file-deployment]] |
| Reflection | runtime-доступ к metadata и вызов членов; в .NET 8+ быстрые invokers, `[UnsafeAccessor]` | [[07 — Compilation and Deployment/Topics/reflection-internals]] |
| Expression trees | данные, описывающие код (`Expression<T>`), компилируемые в делегат через `Compile()` (LCG/интерпретатор) | [[07 — Compilation and Deployment/Topics/expression-trees]] |
| Dynamic code generation | `DynamicMethod`/`ILGenerator` (LCG), `AssemblyBuilder` — генерация IL в рантайме; недоступно в Native AOT | [[07 — Compilation and Deployment/Topics/dynamic-code-generation]] |
| Source generators | расширения Roslyn, генерирующие C# во время компиляции — AOT-дружелюбная замена reflection | [[07 — Compilation and Deployment/Topics/source-generators]] |
| P/Invoke | вызов нативной функции через `DllImport`/`LibraryImport` с маршалингом аргументов | [[07 — Compilation and Deployment/Topics/p-invoke]] |
| `LibraryImport` | (.NET 7) source-generated P/Invoke-маршалинг вместо runtime IL stubs — AOT-совместимо | [[07 — Compilation and Deployment/Topics/libraryimport]] |
| Blittable type | тип с одинаковым представлением в managed и native памяти — передаётся без копирования | [[07 — Compilation and Deployment/Topics/native-interop]] |
| `UnmanagedCallersOnly` | метод, вызываемый из native как function pointer; в .NET 11 Native AOT требует blittable-сигнатуру | [[07 — Compilation and Deployment/Topics/native-interop]] |
| Assembly metadata (deploy) | `deps.json`, `runtimeconfig.json`, атрибуты версий — что host читает при запуске | [[07 — Compilation and Deployment/Topics/assembly-metadata]] |

## 08 — Performance Engineering

| Термин | Определение | Тема |
|---|---|---|
| EventPipe | кроссплатформенный in-process механизм сбора событий runtime/провайдеров; транспорт для dotnet-trace/counters | [[08 — Performance Engineering/Topics/eventpipe]] |
| Diagnostic port | IPC-канал (Unix socket / named pipe), через который инструменты управляют EventPipe и дампами | [[08 — Performance Engineering/Topics/eventpipe]] |
| dotnet-counters | live-мониторинг EventCounters/Meters (`System.Runtime`, `Microsoft.AspNetCore.*`) | [[08 — Performance Engineering/Topics/dotnet-counters]] |
| dotnet-trace | сбор EventPipe-трейса (`.nettrace`) — CPU sampling, GC, contention, кастомные события | [[08 — Performance Engineering/Topics/dotnet-trace]] |
| dotnet-dump | сбор и анализ дампа процесса (SOS-команды) без Visual Studio | [[08 — Performance Engineering/Topics/dotnet-dump]] |
| dotnet-gcdump | снимок только managed heap-графа (лёгкий, без native памяти) | [[08 — Performance Engineering/Topics/dotnet-gcdump]] |
| SOS | debugger extension (`!dumpheap`, `!gcroot`, `!clrstack`, `!threadpool`) для анализа CLR-состояния | [[08 — Performance Engineering/Topics/sos-debugging]] |
| PerfView | инструмент анализа ETW/EventPipe трейсов: CPU stacks, GC stats, heap snapshots | [[08 — Performance Engineering/Topics/perfview]] |
| CPU sampling | периодический снимок стеков потоков; flame graph показывает, где тратится CPU | [[08 — Performance Engineering/Topics/cpu-profiling]] |
| Memory profiling | анализ allocations (кто аллоцирует) и retention (кто держит) | [[08 — Performance Engineering/Topics/memory-profiling]] |
| BenchmarkDotNet | фреймворк микробенчмарков: warmup, pilot, статистика, изоляция процесса | [[08 — Performance Engineering/Topics/benchmarkdotnet]] |
| Benchmark | контролируемое воспроизводимое измерение конкретного сценария с фиксированными версией SDK/runtime, CPU и данными | [[08 — Performance Engineering/Topics/microbenchmarking]] |
| MemoryDiagnoser | диагностер BDN: allocated bytes/op и число GC на 1000 операций | [[08 — Performance Engineering/Topics/memory-diagnoser]] |
| DisassemblyDiagnoser | диагностер BDN, выводящий asm, сгенерированный JIT для бенчмарка | [[08 — Performance Engineering/Topics/disassembly-diagnoser]] |
| `DOTNET_JitDisasm` | env var, печатающая asm указанных методов (`DOTNET_JitDisasm=Method`, .NET 7+ в Release runtime) | [[08 — Performance Engineering/Topics/disassembly-diagnoser]] |
| Microbenchmarking | измерение изолированного кода; риск dead-code elimination, неучтённого tiering и нерепрезентативных данных | [[08 — Performance Engineering/Topics/microbenchmarking]] |
| OpenTelemetry | стандарт traces/metrics/logs; .NET — через `ActivitySource`, `Meter`, `ILogger` + OTel SDK | [[08 — Performance Engineering/Topics/opentelemetry]] |
| p99 / tail latency | 99-й перцентиль задержки — то, что видят «невезучие» запросы; чувствителен к GC-паузам и очередям | [[08 — Performance Engineering/Topics/asp-net-core-performance]] |
| Crash report (in-process) | (.NET 11, Linux/macOS) запись managed stack и состояния runtime самим падающим процессом (`DOTNET_EnableCrashReport=1`) | [[08 — Performance Engineering/Topics/production-performance-troubleshooting]] |

> [!note] Правило
> Пополнять определения по мере чтения. Если термин — деталь CoreCLR (MethodTable, sync block, regions, funclets), не формулировать его как гарантию C#/ECMA. Версии фич: Dynamic PGO default — .NET 8; DATAS default — .NET 9; `System.Threading.Lock` — .NET 9; Runtime Async — preview в .NET 11; x86-64-v2 — минимум .NET 11.

## Связанные заметки

[[00 — Dashboard]] · [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]] · [[09 — Interview Questions/00 — Interview Questions]] · [[10 — Resources/00 — Resources]]
