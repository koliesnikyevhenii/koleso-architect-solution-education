---
title: "Interview Questions"
status: not-started
difficulty: advanced
estimated_hours: 7
week: null
tags: [dotnet-internals, interview-questions]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Senior / Lead / Architect interview bank — .NET Internals

> [!summary] Как пользоваться
> 62 вопроса по главам курса. Ответы свёрнуты (`> [!question]-`) — сначала ответь вслух, потом раскрой. Модельный ответ — 3–6 строк: то, что реально успевают сказать за 1–2 минуты; глубина — в topic note по ссылке. **⭐ = топ-15** вопросов, которые чаще всего всплывают на architect-интервью (связь internals ↔ production-решения). Ответы актуальны для **.NET 11 GA** (2026-11-10); версии фич указаны.
> Общий банк архитектурных вопросов (System Design, Distributed, AI, Leadership): [[00 — Interview bank index]].

> [!tip] Как отвечать на internals-вопрос на architect-уровне
> 1) контракт (что гарантирует язык/ECMA/API) → 2) механизм в CoreCLR (структура, алгоритм, цена) → 3) как это **измерить** (counter/trace/dump/BDN) → 4) какое **решение** в системе из этого следует. Интервьюера на lead/architect интересует п. 3–4 больше, чем п. 2.

## ⭐ Топ-15 для architect-интервью

1, 9, 12, 15, 17, 21, 26, 30, 33, 36, 40, 44, 49, 54, 58 — прогонять перед каждым интервью; остальные — по графику повторения из [[00 — Dashboard]].

---

## 01 — CLR Architecture

> [!question]- ⭐ 1. Что происходит от `dotnet run` до выполнения первой строки `Main`?
> Host (`dotnet`/apphost) читает `runtimeconfig.json` + `deps.json`, находит runtime (hostfxr → hostpolicy), строит TPA-список и стартует CoreCLR. Runtime создаёт default ALC, загружает CoreLib и сборку приложения, загружает тип с `Main` (MethodTable), вызывает метод через precode → JIT компилирует Tier0 (или берёт R2R-код). GC heap, ThreadPool и finalizer thread создаются при старте/лениво.
> Архитектору: здесь живёт cold start — R2R, Native AOT, trimming и количество сборок прямо влияют на время до первого запроса.
> → [[01 — CLR Architecture/Topics/assembly-loading]] · [[07 — Compilation and Deployment/Topics/readytorun]]

> [!question]- 2. Как отделить ECMA CLI guarantee от CoreCLR implementation detail?
> Начни с контракта (ECMA-335, спецификация C#, документация API), затем покажи версию исходников runtime (тег) и воспроизводимый эксперимент. Пример: «struct на стеке» — не гарантия; «sync block index в header» — деталь CoreCLR; порядок вычисления аргументов слева направо — гарантия C#. Детали реализации меняются между версиями (regions в .NET 7, Runtime Async в 11).
> → [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono]]

> [!question]- 3. Что такое MethodTable и что лежит в первых 16 байтах объекта на x64?
> 8 байт **перед** указателем — object header (sync block index / thin lock / hash bits); по указателю — указатель на MethodTable, далее поля. MethodTable — runtime-описание типа: размер, флаги, parent, vtable-слоты, interface map; холодные данные — в EEClass. Минимальный объект — 24 байта (header + MT + 8 байт payload/padding).
> → [[01 — CLR Architecture/Topics/methodtable]] · [[01 — CLR Architecture/Topics/object-header]]

> [!question]- 4. Как работает вызов virtual и interface метода? Почему interface call дороже?
> Virtual: загрузить MT объекта → загрузить слот vtable по фиксированному смещению → indirect call. Interface: слот не фиксирован (тип может реализовать много интерфейсов), поэтому CoreCLR использует Virtual Stub Dispatch: call site → lookup/dispatch stub с кэшем ожидаемого MT → resolve stub с хэш-таблицей. Native AOT в .NET 11 перешёл на общий dispatch helper. JIT убирает это через devirtualization/GDV.
> → [[01 — CLR Architecture/Topics/virtual-method-dispatch]] · [[04 — JIT Compiler/Topics/devirtualization]]

> [!question]- 5. Как устроены generics в runtime: почему `List<int>` и `List<string>` компилируются по-разному?
> Для value-type аргументов JIT генерирует отдельную специализированную копию кода (нет боксинга, точные размеры). Для всех reference-типов — одна shared копия над `__Canon`, а конкретный тип достаётся через generic dictionary (runtime lookup). Следствие: generic-код над value types быстрее, но раздувает код; shared-код платит за lookup.
> → [[01 — CLR Architecture/Topics/generics-internals]]

> [!question]- 6. Сколько стоит исключение и почему?
> `throw` захватывает стек, затем two-pass SEH: 1-й проход ищет handler (выполняя filters), 2-й раскручивает кадры и выполняет `finally`. Стоимость — микросекунды+ и растёт с глубиной стека, плюс аллокация исключения и stack trace. .NET 9 переписал EH на managed-реализацию (быстрее в разы), но исключения всё равно не для control flow. В API — Result-паттерн/ProblemDetails для ожидаемых ошибок.
> → [[01 — CLR Architecture/Topics/exception-handling]]

> [!question]- 7. Что такое AssemblyLoadContext и когда его выгрузка не срабатывает?
> ALC — изолированная область загрузки сборок (свои версии зависимостей, плагины). Collectible ALC выгружается, только когда не осталось ни одной ссылки на его типы/объекты: статики в shared-сборках, event handlers, кэши (`TypeDescriptor`, сериализаторы), живые потоки. Диагностика — dump + `!gcroot` на `LoaderAllocator`.
> → [[01 — CLR Architecture/Topics/assemblyloadcontext]]

> [!question]- 8. Что делает Roslyn, а что JIT? Где происходит оптимизация?
> Roslyn: парсинг, семантика, lowering (async, iterators, lambdas, pattern matching) → IL почти без оптимизаций (в Release — немного: константы, удаление мёртвых веток). JIT: все серьёзные оптимизации (inlining, BCE, devirtualization, регистры, векторизация) под конкретный CPU и с профилем. Поэтому смотреть IL для оценки производительности бесполезно — смотреть asm.
> → [[01 — CLR Architecture/Topics/roslyn-compiler]] · [[04 — JIT Compiler/Topics/il-to-native-code]]

## 02 — Memory Management

> [!question]- ⭐ 9. Почему `struct` не гарантирует stack allocation?
> Value types размещаются inline в содержащем storage; storage может быть локальной переменной (стек или регистр), полем объекта (heap), элементом массива (heap), захваченной в замыкание/async-машину переменной (heap) или boxed object. «Стек vs heap» — деталь реализации; правильная модель — «value semantics + место хранения». Архитектурно struct выбирают ради копирования/плотности данных, а не «чтобы было на стеке».
> → [[02 — Memory Management/Topics/value-types-vs-reference-types]] · [[02 — Memory Management/Topics/stack-vs-heap]]

> [!question]- 10. Где в типичном коде прячется boxing?
> Вызов интерфейса на struct (без constrained generic), `object`-параметры (`string.Format`, старые логгеры), `Enum.HasFlag` (раньше), non-generic коллекции, `ToString/GetHashCode` на struct без override, захват struct в `IEnumerable` через интерфейс, `params object[]`. Ищется MemoryDiagnoser + asm (`CORINFO_HELP_BOX`) или allocation-трейсом.
> → [[02 — Memory Management/Topics/boxing-and-unboxing]] · lab [[11 — Practical Labs/03--boxing-cost]]

> [!question]- 11. Почему `Span<T>` — ref struct, и что это запрещает?
> Span может указывать на стек (`stackalloc`) или внутрь объекта (interior pointer). Если бы он попал в heap (поле класса, boxing, захват в async-машину), ссылка на стек пережила бы кадр. Поэтому: нельзя box, нельзя быть полем класса, нельзя через `await` (до C# 13 — вообще в async-методах). Для хранения — `Memory<T>`. С C# 13 — `allows ref struct` в generics.
> → [[02 — Memory Management/Topics/span-t]] · [[02 — Memory Management/Topics/ref-struct]]

> [!question]- ⭐ 12. Когда `ArrayPool<T>` ухудшает систему?
> При неправильном возврате (двойной Return, использование после Return → порча данных другого запроса), удержании больших буферов (память не возвращается ОС), запросе размеров вне бакетов (больше ~1 МБ → новый массив каждый раз), cross-thread return с `Shared` (промахи per-core кэша), забытом `clearArray` для секретов. Решение: владение через `IMemoryOwner`/`using`, замер до и после.
> → [[02 — Memory Management/Topics/arraypool-t]] · [[02 — Memory Management/Topics/memorypool-t]]

> [!question]- 13. Что такое `scoped` и `ref` fields и зачем они архитектору?
> `ref` fields (C# 11) позволили написать `Span<T>` на C#. `scoped` ограничивает время жизни ref/ref struct параметра текущим методом — компилятор делает escape analysis и запрещает утечку. Архитектору: это даёт zero-allocation API (парсеры, форматтеры) без `unsafe`, но усложняет публичные контракты — использовать на hot path библиотек, не в бизнес-логике.
> → [[02 — Memory Management/Topics/ref-in-out-scoped]]

> [!question]- 14. Чем managed allocation отличается от native allocation по цене и рискам?
> Managed: bump-pointer в allocation context (единицы нс), но позже платим GC (mark/compact, паузы). Native (`NativeMemory.Alloc`, malloc): дороже сам вызов, нет GC-пауз, но ручное освобождение, утечки невидимы для GC-инструментов (только по RSS/private bytes), нужен `SafeHandle`/Dispose. `GC.AddMemoryPressure` — чтобы GC знал о крупных native буферах.
> → [[02 — Memory Management/Topics/native-memory]] · [[02 — Memory Management/Topics/managed-and-unmanaged-resources]]

## 03 — Garbage Collector

> [!question]- ⭐ 15. Почему `GC.Collect()` обычно не лечит memory leak?
> Он не удалит живой объект: утечка в .NET — это объекты, всё ещё достижимые от root (static-кэш, событие, `IServiceProvider` singleton, таймер). Сначала ищут dominator/root path через dump (`dotnet-gcdump`, `!gcroot`), сравнение двух снимков. `GC.Collect` к тому же портит эвристики поколений и вызывает паузу.
> → [[03 — Garbage Collector/Topics/memory-leaks]] · lab [[11 — Practical Labs/06--diagnose-memory-leak]]

> [!question]- 16. Как работает поколенческий GC и зачем write barrier?
> Новые объекты — в gen0; переживший сборку объект продвигается. Чтобы собрать gen0, не сканируя gen2, GC должен знать ссылки «старый → молодой»: JIT вставляет write barrier на каждую запись ссылки в heap-поле, он помечает card table. При gen0 GC сканируются только «грязные» карты. Цена — барьер на каждую запись ссылки (поэтому массивы ссылок дороже массивов структур).
> → [[03 — Garbage Collector/Topics/generational-gc]] · [[03 — Garbage Collector/Topics/generation-0-1-2]]

> [!question]- ⭐ 17. Server GC vs Workstation GC vs DATAS — что выбрать для сервиса в Kubernetes?
> Workstation: один heap, меньше память, больше паузы под нагрузкой. Server: heap и GC-поток на ядро — throughput, но много памяти. DATAS (.NET 9+ default для Server GC) адаптирует число heaps под нагрузку — снимает классическую проблему «Server GC съел лимит пода». Для подов с 1–2 vCPU и жёстким лимитом — Server+DATAS или Workstation; проверить `GCHeapHardLimit`/процент, cgroup-лимиты (в .NET 11 исправлено чтение cgroup v2 в корне), мерить `gc-heap-size` и p99.
> → [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc]] · [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes]]

> [!question]- 18. Что такое LOH, почему 85 000 байт и чем опасен?
> Объекты ≥ 85 000 байт попадают в LOH: логически gen2, собирается только при gen2 GC, по умолчанию не компактизируется (копировать большие объекты дорого) → фрагментация и рост памяти. Частые временные большие массивы (буферы, `MemoryStream.ToArray`, большие JSON-строки) провоцируют gen2. Решения: пулы, streaming, `GCSettings.LargeObjectHeapCompactionMode` разово.
> → [[03 — Garbage Collector/Topics/large-object-heap]]

> [!question]- 19. Зачем Pinned Object Heap, и почему pinning вредит?
> Закреплённый объект нельзя сдвинуть → в gen0 он оставляет «дыры», мешает компакции и продвижению. POH (.NET 5) — отдельная куча для объектов, закреплённых с рождения (`GC.AllocateArray(pinned: true)`), обычно для долгоживущих I/O-буферов (Kestrel, сокеты). Кратковременный `fixed` — дешёвый; долгий pinned handle в SOH — вредный.
> → [[03 — Garbage Collector/Topics/pinned-object-heap]] · [[03 — Garbage Collector/Topics/memory-fragmentation]]

> [!question]- 20. Финализатор vs Dispose: почему финализаторы — fallback?
> Finalizer запускается на одном finalizer thread в неизвестный момент после того, как GC признал объект мёртвым; объект и его граф переживают ещё одну сборку (продвигаются). Нет гарантии порядка и даже вызова при завершении процесса. `Dispose` задаёт детерминированный момент. Правило: финализатор только в `SafeHandle`, свои классы — Dispose-паттерн без финализатора.
> → [[03 — Garbage Collector/Topics/finalization]] · [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable]]

> [!question]- ⭐ 21. p99 латентности API растёт волнами. Как доказать или опровергнуть, что виноват GC?
> `dotnet-counters`: `time-in-gc`, `gen-2-gc-count`, `gc-pause-time` ⚠️ (имя счётчика зависит от версии), allocation rate. Наложить на график p99 по времени. Если корреляция — `dotnet-trace --profile gc-verbose` → PerfView GCStats: какие поколения, длительность пауз, причина (alloc, LOH). Затем allocation-профиль, кто аллоцирует. Если GC чист — смотреть ThreadPool queue, contention, downstream.
> → [[03 — Garbage Collector/Topics/gc-architecture]] · [[08 — Performance Engineering/Topics/dotnet-counters]]

> [!question]- 22. Что такое regions и что изменилось для нас?
> С .NET 7 GC управляет heap'ом регионами фиксированного размера вместо больших сегментов на поколение. Поколение — набор регионов; свободные регионы можно отдавать другим поколениям и ОС → меньше фрагментация и проще уменьшение памяти. Для нас: лучшее поведение в контейнерах; старые статьи про сегменты (Kokosa 2018) читать с поправкой.
> → [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11]]

> [!question]- 23. Когда использовать `WeakReference` и `ConditionalWeakTable`?
> `WeakReference` — кэш, который не должен удерживать объект (но для обычных кэшей лучше `MemoryCache` с лимитами — weak-кэш очищается на каждом GC, хит-рейт непредсказуем). `ConditionalWeakTable` — прикрепить данные к чужому объекту, не продлевая его жизнь (ephemeron через dependent handle). Цена: GC handles и их сканирование.
> → [[03 — Garbage Collector/Topics/weak-references]]

## 04 — JIT Compiler

> [!question]- 24. Что такое tiered compilation и почему первый вызов не репрезентативен?
> Сначала метод компилируется Tier0 (быстро, без оптимизаций) или берётся R2R-код; после 30 вызовов (+ задержка ~100 мс без новых tier0-компиляций) он перекомпилируется в Tier1 в фоне, с Dynamic PGO — через инструментированный tier. Циклы переходят через OSR. Поэтому первые запросы медленнее, а бенчмарк без warmup измеряет не тот код.
> → [[04 — JIT Compiler/Topics/tiered-compilation]] · [[04 — JIT Compiler/Topics/on-stack-replacement]]

> [!question]- 25. Что делает Dynamic PGO и как он меняет архитектурные решения?
> В инструментированном tier собираются типы на call sites и частоты веток; Tier1 использует их: guarded devirtualization (`if (MT == Hot) inline else virtual`), раскладка горячих блоков, лучшее inlining. Default с .NET 8. Следствие: «интерфейсы медленные» больше не аргумент против абстракций на мономорфных call sites; но полиморфные hot-path всё ещё платят.
> → [[04 — JIT Compiler/Topics/dynamic-pgo]] · lab [[11 — Practical Labs/09--dynamic-pgo-benchmark]]

> [!question]- ⭐ 26. Как проверить, что JIT заинлайнил/девиртуализировал метод?
> BenchmarkDotNet `[DisassemblyDiagnoser]` или `DOTNET_JitDisasm="Method"` — смотреть asm на отсутствие `call` и проверок. `DOTNET_JitDisasmSummary=1` — какой tier. Затем подтвердить production-профилем (CPU sampling), что это вообще горячий путь. Атрибуты `AggressiveInlining`/`sealed` — подсказки, не гарантии.
> → [[04 — JIT Compiler/Topics/method-inlining]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser]]

> [!question]- 27. Что такое bounds check elimination и как писать код, где он срабатывает?
> JIT удаляет проверку индекса, когда доказал `0 <= i < length`: канонический `for (i = 0; i < arr.Length; i++)`, `foreach` по span/массиву, локальная копия массива, `(uint)i < (uint)len`. В .NET 11 — ещё `i + cns < len`, `^1`, первый элемент после `!span.IsEmpty`. Ломают BCE: поле вместо локальной, длина из другого источника, сложная арифметика индекса.
> → [[04 — JIT Compiler/Topics/bounds-check-elimination]]

> [!question]- 28. Что такое escape analysis в .NET и почему это меняет «allocation-free» советы?
> С .NET 9/10 JIT может размещать на стеке объекты, которые не покидают метод (часть боксингов, небольшие массивы, делегаты — ⚠️ точные случаи по Toub .NET 10). Значит, часть ручных оптимизаций «избегай аллокации» JIT делает сам, но только если доказал отсутствие escape (после inlining). Проверять MemoryDiagnoser, не верить на слово.
> → [[04 — JIT Compiler/Topics/escape-analysis]]

> [!question]- 29. Когда нужен `Vector<T>`/hardware intrinsics, и как обеспечить fallback?
> Когда профиль показывает, что CPU тратится в плотном цикле по примитивам (парсинг, поиск, агрегации) и BCL-методы (`IndexOfAny`, `SearchValues`, `TensorPrimitives`) не покрывают случай. Писать на cross-platform `Vector128/256` API, проверять `IsHardwareAccelerated`/`IsSupported`, держать скалярный путь и тесты на обоих. Учесть: минимум .NET 11 — x86-64-v2, AVX2 не гарантирован.
> → [[04 — JIT Compiler/Topics/simd]] · [[04 — JIT Compiler/Topics/hardware-intrinsics]]

> [!question]- ⭐ 30. Что изменилось в JIT между .NET 6 и 11, что влияет на дизайн кода?
> .NET 6–7: tiered PGO opt-in, OSR, AVX-512 подготовка; .NET 8: Dynamic PGO default; .NET 9: object stack allocation, loop opts; .NET 10: расширенный escape analysis и devirtualization; .NET 11: BCE для новых паттернов, devirtualization generic virtual methods и DIM, constant folding `SequenceEqual`, Runtime Async в JIT. Итог: абстракции дешевеют, «ручные» микрооптимизации надо перемерять при апгрейде.
> → [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11]]

> [!question]- 31. Что такое false sharing и как его увидеть?
> Два потока пишут в разные переменные, лежащие в одной 64-байтной cache line → линия постоянно мигрирует между ядрами (MESI), масштабирование падает. Типично — массив счётчиков по потокам. Лечится padding'ом (`[StructLayout(Size = 64/128)]`) или per-thread агрегацией. Видно в бенчмарке с ростом числа потоков и в аппаратных счётчиках (`perf c2c`).
> → [[05 — Threading and Concurrency/Topics/false-sharing]] · [[04 — JIT Compiler/Topics/cpu-cache]]

## 05 — Threading and Concurrency

> [!question]- 32. Как устроен ThreadPool в .NET 6+?
> Managed реализация: глобальная очередь + локальные LIFO-очереди потоков (work stealing), hill climbing подбирает число workers по throughput, starvation-детектор добавляет потоки при блокировке (медленно, ~1–2/с сверх `MinThreads`). I/O completion — отдельный механизм (IOCP/epoll-потоки, затем continuation в пул). `ThreadPool.SetMinThreads` — пластырь, не решение.
> → [[05 — Threading and Concurrency/Topics/threadpool-internals]] · [[05 — Threading and Concurrency/Topics/work-stealing]]

> [!question]- ⭐ 33. Как диагностировать ThreadPool starvation и отличить его от медленного downstream?
> Starvation: `threadpool-queue-length` растёт, `threadpool-thread-count` медленно ползёт вверх, CPU низкий, латентность растёт у всех эндпоинтов, даже не ходящих в downstream. Дамп/`dotnet-stack`: много потоков в `.Result`/`Wait`/`Monitor.Enter`. Медленный downstream: очередь пустая, потоков мало, латентность только у зависимых эндпоинтов, в трейсах — долгие HTTP/DB spans.
> → [[05 — Threading and Concurrency/Topics/threadpool-starvation]] · lab [[11 — Practical Labs/10--threadpool-starvation]]

> [!question]- 34. `lock` vs `System.Threading.Lock` vs `SemaphoreSlim` vs `Interlocked` — когда что?
> `Interlocked` — одиночная атомарная операция над словом. `lock` на `Lock` (.NET 9+) — короткая критическая секция без await, быстрее Monitor и без sync block. `Monitor`/`lock(object)` — legacy, то же, но через header. `SemaphoreSlim.WaitAsync` — когда внутри есть `await` или нужно ограничить параллелизм N. Межпроцессно — Mutex/distributed lock.
> → [[05 — Threading and Concurrency/Topics/system-threading-lock]] · [[05 — Threading and Concurrency/Topics/semaphoreslim]] · [[05 — Threading and Concurrency/Topics/interlocked]]

> [!question]- 35. Что гарантирует `volatile` и чем memory model .NET отличается от x86?
> `volatile` — acquire на чтение и release на запись, запрет некоторых переупорядочиваний и кэширования в регистре; не делает `x++` атомарным. .NET memory model (docs `Memory-model.md`) сильнее ECMA: запись ссылки на объект публикует его инициализированные поля, нет «выдуманных» чтений/записей. На x86 (TSO) многие ошибки не проявляются, на Arm64 — проявляются. Тестировать lock-free код на Arm64.
> → [[05 — Threading and Concurrency/Topics/volatile]] · [[05 — Threading and Concurrency/Topics/net-memory-model]] · [[05 — Threading and Concurrency/Topics/memory-barriers]]

> [!question]- ⭐ 36. Channels vs ConcurrentQueue vs BlockingCollection vs TPL Dataflow для pipeline в сервисе?
> `Channel<T>` — async producer/consumer с bounded capacity и `FullMode` (backpressure без блокировки потоков) — default для in-process pipeline/background workers. `ConcurrentQueue` — без ожидания (polling). `BlockingCollection` — блокирует потоки, плохо для ASP.NET Core. Dataflow — графы с параллелизмом на блоке, тяжелее. Для межсервисного — брокер, не in-memory.
> → [[05 — Threading and Concurrency/Topics/system-threading-channels]] · [[05 — Threading and Concurrency/Topics/concurrent-collections]]

> [!question]- 37. Как `ConcurrentDictionary.GetOrAdd` может выполнить фабрику дважды и почему это важно?
> Фабрика вызывается вне lock'а: два потока могут оба не найти ключ, оба вызвать фабрику, сохранится одно значение. Если фабрика дорогая/с побочными эффектами (создание соединения) — дубли. Решение: `Lazy<T>` в значении или `GetOrAdd` с `AsyncLazy`; для кэшей с TTL — `HybridCache`/`MemoryCache` с защитой от stampede.
> → [[05 — Threading and Concurrency/Topics/concurrent-collections]] · [[05 — Threading and Concurrency/Topics/race-conditions]]

> [!question]- 38. Типичный deadlock в .NET и почему его нет в ASP.NET Core «из коробки»?
> `.Result` на async-методе при однопоточном SynchronizationContext (WinForms/WPF, старый ASP.NET): продолжение ждёт поток, который заблокирован ожиданием. В ASP.NET Core SynchronizationContext нет — дедлока нет, но тот же код вызывает **starvation** под нагрузкой. Классические lock-order deadlock'и никуда не делись — фиксированный порядок захвата.
> → [[05 — Threading and Concurrency/Topics/deadlocks]] · [[05 — Threading and Concurrency/Topics/synchronizationcontext]]

## 06 — Async Internals

> [!question]- 39. Что компилятор делает с `async` методом? (классическая модель)
> Roslyn генерирует struct state machine (`IAsyncStateMachine`): поля — параметры, locals, живущие через await, awaiters, `state`. Метод-заглушка создаёт машину, builder (`AsyncTaskMethodBuilder`) вызывает `MoveNext`. На каждом `await` при `!IsCompleted` — сохранить state, `AwaitUnsafeOnCompleted`, return; при первом реальном suspend машина боксится в heap. Синхронное завершение — без аллокаций (кроме `Task<T>`, если результат не кэширован).
> → [[06 — Async Internals/Topics/iasyncstatemachine]] · [[06 — Async Internals/Topics/movenext]] · lab [[11 — Practical Labs/11--manual-async-state-machine]]

> [!question]- ⭐ 40. Почему async I/O не равно «один поток на запрос»?
> Pending I/O не держит поток: сокет зарегистрирован в IOCP/epoll, метод вернул незавершённый Task, поток ушёл в пул. По завершении OS сигнализирует, I/O-поток ставит continuation в ThreadPool, метод продолжается на любом worker. Поэтому 10k одновременных запросов держатся десятками потоков — пока никто не блокирует.
> → [[06 — Async Internals/Topics/i-o-completion]] · [[06 — Async Internals/Topics/continuations]]

> [!question]- 41. Когда `ValueTask<T>` уместен и какие ограничения он создаёт?
> Когда метод часто завершается синхронно (кэш, буферизованный поток) или использует `IValueTaskSource` для переиспользования (сокеты, Channels) — экономит аллокацию `Task<T>`. Ограничения: await только один раз, нельзя `.Result` до завершения, нельзя await параллельно; `AsTask()` если нужно больше. В публичном API по умолчанию — `Task`, `ValueTask` — по данным профиля.
> → [[06 — Async Internals/Topics/valuetask-internals]] · lab [[11 — Practical Labs/13--task-vs-valuetask-benchmark]]

> [!question]- 42. Нужен ли `ConfigureAwait(false)` в ASP.NET Core в 2026 году?
> В коде приложения ASP.NET Core — нет SynchronizationContext, эффект практически нулевой. В **библиотеках** (NuGet, shared-пакеты, которые могут вызвать из WPF/MAUI/старого ASP.NET) — да, это защищает от дедлоков и лишних переключений. Архитектурно: правило линтера для library-проектов (CA2007), не для приложений.
> → [[06 — Async Internals/Topics/configureawait]]

> [!question]- 43. Как работает `AsyncLocal<T>` и почему он может «утекать» или быть дорогим?
> Значение хранится в immutable ExecutionContext; изменение создаёт новый EC (copy-on-write), который захватывается каждым продолжением. Изменения в дочернем async-методе не видны родителю. Цена — аллокация EC при каждом Set и захват/восстановление при каждом await (в .NET 11 пропускается, если EC пуст). «Утечка» — значение живёт, пока жив захвативший его EC (таймеры, долгие задачи).
> → [[06 — Async Internals/Topics/asynclocal-t]] · [[06 — Async Internals/Topics/executioncontext-flow]]

> [!question]- ⭐ 44. В чём различие compiler-generated async и Runtime Async в .NET 11, и стоит ли его включать?
> Классика: Roslyn генерирует state machine + builder. Runtime Async: компилятор помечает метод, а JIT/VM сами сохраняют живые locals в continuation и возобновляют метод → меньше кода, чистые live stack traces, меньше аллокаций на глубоких цепочках. В .NET 11 GA runtime/BCL **уже собраны с ним**; для своего кода — **preview**, opt-in `<Features>runtime-async=on</Features>`, opt-out `UseRuntimeAsync=false`. В прод не включать; эксперимент на стейдже с замером и проверкой APM/профайлера.
> → [[06 — Async Internals/Topics/runtime-async-in-net-11]] · [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async]] · lab [[11 — Practical Labs/12--traditional-async-vs-runtime-async]]

> [!question]- 45. Как правильно реализовать отмену в цепочке сервисов?
> `CancellationToken` пробрасывается до I/O (HttpClient, EF, Channels); `HttpContext.RequestAborted` + таймаут через `CancellationTokenSource.CreateLinkedTokenSource`/`CancelAfter`. Не создавать CTS без Dispose в hot path (таймеры). Отмена кооперативна: CPU-цикл должен сам проверять `ThrowIfCancellationRequested`. На уровне системы — deadline propagation (gRPC deadline, заголовок).
> → [[06 — Async Internals/Topics/cancellationtoken]]

> [!question]- 46. `IAsyncEnumerable<T>` vs возврат `List<T>` из API — что выбрать?
> `IAsyncEnumerable` стримит элементы по мере получения: меньше памяти и TTFB для больших выборок, System.Text.Json сериализует потоково. Но держит соединение с БД дольше, ошибки в середине — частичный ответ, сложнее ретраи/кэш. Для небольших ответов — `List`; для экспорта/больших отчётов — stream (+ JSON Lines в .NET 11).
> → [[06 — Async Internals/Topics/iasyncenumerable-t]]

> [!question]- 47. Почему `async void` и fire-and-forget `Task.Run` опасны в сервисе?
> `async void`: исключение уходит в SynchronizationContext/ThreadPool → падение процесса; нельзя дождаться. Fire-and-forget `Task.Run`: работа не привязана к lifetime (обрывается при остановке), исключения теряются (UnobservedTaskException), scope DI уже disposed. Правильно: `BackgroundService` + `Channel`, или очередь/Hangfire/TickerQ. В .NET 11 упавший `BackgroundService` роняет `IHost.RunAsync`.
> → [[06 — Async Internals/Topics/async-performance]] · [[06 — Async Internals/Topics/task-internals]]

## 07 — Compilation and Deployment

> [!question]- 48. JIT vs ReadyToRun vs Native AOT — чем различаются по старту, пиковой скорости и ограничениям?
> JIT: медленный старт, лучший steady state (PGO), любой reflection/emit. R2R: предкомпилированный код в IL-сборке → быстрый старт, затем tiering перекомпилирует горячее в Tier1 — пик как у JIT; больше размер. Native AOT: мгновенный старт, малая память, один бинарь; нет JIT (нет Dynamic PGO), нет `Reflection.Emit`, нужна trimming-совместимость.
> → [[07 — Compilation and Deployment/Topics/jit-vs-aot]] · [[07 — Compilation and Deployment/Topics/readytorun]] · [[07 — Compilation and Deployment/Topics/native-aot]]

> [!question]- ⭐ 49. Когда вы выберете Native AOT для микросервиса, а когда нет?
> Да: scale-to-zero/serverless, CLI, sidecars, много мелких подов, где важны cold start и память; Minimal API + System.Text.Json source gen + Dapper/ADO.NET. Нет: EF Core-heavy (ограниченная поддержка ⚠️), reflection-фреймворки (AutoMapper, часть DI-магии), Umbraco/CMS, плагины, долгоживущие сервисы, где JIT+PGO дают больший throughput. Решение — ADR с замером старта/RSS/RPS.
> → [[07 — Compilation and Deployment/Topics/native-aot]] · lab [[11 — Practical Labs/14--native-aot-vs-jit]]

> [!question]- 50. Почему reflection ломает trimming и что с этим делать?
> Trimmer строит граф статически; `Type.GetType("…")`, `GetMethod(name)`, сериализация по рефлексии — невидимые ребра → нужный код удаляется. Решения: аннотации `[DynamicallyAccessedMembers]`, `[RequiresUnreferencedCode]` на опасных API, source generators (STJ, logging, регулярки, `LibraryImport`), `[UnsafeAccessor]`. Trim warnings = ошибки сборки в CI.
> → [[07 — Compilation and Deployment/Topics/trimming]] · [[07 — Compilation and Deployment/Topics/reflection-internals]] · [[07 — Compilation and Deployment/Topics/source-generators]]

> [!question]- 51. Reflection vs Expression.Compile vs IL Emit vs Source Generators — как выбрать для маппера/сериализатора?
> Reflection — просто, медленно на вызов (в .NET 8+ быстрее). Expression.Compile — быстрые делегаты, дорогая компиляция (кэшировать), в AOT — интерпретатор. IL Emit — максимум скорости, сложно, нет в AOT. Source generators — нулевая runtime-цена, AOT-совместимо, но только для известных на компиляции типов. Для новых библиотек — SG по умолчанию.
> → [[07 — Compilation and Deployment/Topics/expression-trees]] · [[07 — Compilation and Deployment/Topics/dynamic-code-generation]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Мета — 10]]

> [!question]- 52. `DllImport` vs `LibraryImport` — в чём разница внутри?
> `DllImport` — runtime генерирует IL stub маршалинга при первом вызове (рефлексивно, не AOT-friendly для сложных типов). `LibraryImport` (.NET 7) — source generator пишет маршалинг на C# во время компиляции, а в runtime остаётся blittable `DllImport`. Плюсы: видимый код, AOT/trimming-совместимость, меньше стоимость первого вызова.
> → [[07 — Compilation and Deployment/Topics/libraryimport]] · [[07 — Compilation and Deployment/Topics/p-invoke]]

> [!question]- 53. Self-contained vs framework-dependent для контейнеров — что выбираете?
> Framework-dependent на официальном `aspnet` образе: общий слой runtime кэшируется между образами, патчи runtime — пересборкой базового образа. Self-contained (+ trimming) — для `runtime-deps`/distroless, контроль версии runtime внутри образа, меньше поверхность. Для флота сервисов обычно FDD на общем базовом образе + автоматическое обновление тега; для AOT — `runtime-deps`.
> → [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent]] · [[07 — Compilation and Deployment/Topics/single-file-deployment]]

## 08 — Performance Engineering

> [!question]- ⭐ 54. Как доказать, что узкое место — CPU, а не I/O или contention?
> USE/RED: CPU utilization процесса vs лимит, `threadpool-queue-length`, `monitor-lock-contention-count`, GC time. Если CPU близок к лимиту — CPU sampling (`dotnet-trace --profile cpu-sampling`, flame graph): где горячие стеки. Если CPU низкий, а латентность высокая — wall-clock: трейсы с spans downstream (OTel), contention-события, ThreadPool starvation. Гипотеза подтверждается экспериментом (убрать/ускорить → метрика изменилась).
> → [[08 — Performance Engineering/Topics/cpu-profiling]] · [[08 — Performance Engineering/Topics/production-performance-troubleshooting]]

> [!question]- 55. Как правильно написать микробенчмарк и какие типичные ошибки?
> BenchmarkDotNet (warmup, pilot, статистика, отдельный процесс, Release), `[MemoryDiagnoser]`, возвращать результат (иначе dead-code elimination), реалистичные данные/размеры, `[Params]`, несколько runtime (`--runtimes net10.0 net11.0`). Ошибки: Stopwatch в Debug, один прогон, кэш-тёплые данные, сравнение на разных машинах, выводы о системе по одной наносекунде.
> → [[08 — Performance Engineering/Topics/benchmarkdotnet]] · [[08 — Performance Engineering/Topics/microbenchmarking]]

> [!question]- 56. dotnet-counters, dotnet-trace, dotnet-dump, dotnet-gcdump — когда какой?
> counters — первый взгляд, live-метрики (GC, ThreadPool, exceptions, Kestrel). trace — «что делает процесс во времени»: CPU, GC события, contention, кастомные EventSource. gcdump — граф managed heap (кто держит память), лёгкий. dump — полный снимок процесса: стеки, heap, native, для зависаний/крашей/утечек. Все через diagnostic port — в контейнере нужен общий `/tmp` или sidecar.
> → [[08 — Performance Engineering/Topics/dotnet-counters]] · [[08 — Performance Engineering/Topics/dotnet-trace]] · [[08 — Performance Engineering/Topics/dotnet-dump]] · [[08 — Performance Engineering/Topics/dotnet-gcdump]]

> [!question]- 57. Что такое EventPipe и как собрать диагностику в Kubernetes без доступа к ноде?
> EventPipe — in-process сбор событий runtime, управляемый через diagnostic port (Unix socket в `/tmp`). Варианты: `kubectl debug` с ephemeral-контейнером, разделяющим process namespace и `/tmp`; sidecar с dotnet-monitor (HTTP API для трейсов/дампов, триггеры по метрикам); `DOTNET_DiagnosticPorts` для connect-режима. Плюс in-process crash report .NET 11 на Linux.
> → [[08 — Performance Engineering/Topics/eventpipe]]

> [!question]- ⭐ 58. Production case: ASP.NET Core API — растут p99, allocations и очередь ThreadPool. Ваш план?
> 1) Baseline: дашборд p50/p99/RPS, counters (`gc`, `threadpool-queue-length`, `alloc-rate`), OTel-трейсы по зависимостям. 2) Сопоставить по времени: GC-паузы? starvation (sync-over-async, `lock` с I/O)? медленная зависимость? 3) Сбор доказательств: `dotnet-trace` (cpu + gc + contention), `dotnet-stack`/dump при пике. 4) Гипотеза → локальный BDN/нагрузочный тест (k6/NBomber) на копии. 5) Фикс за feature flag, canary, сравнение метрик, план отката. Записать postmortem/ADR.
> → [[08 — Performance Engineering/Topics/asp-net-core-performance]] · lab [[11 — Practical Labs/15--profile-asp-net-core-api]]

> [!question]- 59. Как встроить OpenTelemetry так, чтобы он сам не стал проблемой производительности?
> Использовать встроенные `ActivitySource`/`Meter` (ASP.NET Core 11 эмитит semantic-convention атрибуты сам), head/tail sampling, ограничить кардинальность метрик (не userId в теге — в .NET 11 HttpClient high-cardinality метрики стали observable counters), батч-экспорт OTLP, не логировать тела. Проверить overhead нагрузочным тестом с включённым/выключенным экспортом.
> → [[08 — Performance Engineering/Topics/opentelemetry]]

> [!question]- 60. Как найти и доказать memory leak в production-сервисе?
> Признак: `gc-heap-size` после gen2 растёт монотонно (а не RSS из-за native/фрагментации — сравнить). Два `dotnet-gcdump` с интервалом → diff по типам → путь к root (`!gcroot` в dump). Типичные корни: static-кэши без лимита, подписки на события singleton'ов, `IHttpClientFactory` misuse, captured `HttpContext`. Фикс + нагрузочный тест с графиком памяти на часы.
> → [[08 — Performance Engineering/Topics/memory-profiling]] · [[03 — Garbage Collector/Topics/memory-leaks]]

## .NET 11 и решения

> [!question]- 61. Стоит ли переводить сервис с .NET 10 LTS на .NET 11 STS?
> Оба заканчиваются 2028-11-14 (STS теперь 24 мес.), так что поддержка не сокращается. За 11: JIT/R2R-оптимизации, BCL на Runtime Async, EF Core 11 (требует .NET 11), C# 15 unions, OpenAPI 3.2. Против: behavioral breaking changes (пустые строки в config, `IHost` бросает при падении `BackgroundService`, x86-64-v2), ритм апгрейдов. Umbraco: 17 LTS на .NET 10 vs 19 STS (до 12/2027) на .NET 11.
> → [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]

> [!question]- 62. Что такое минимум CPU x86-64-v2 в .NET 11 и где это может выстрелить?
> .NET 11 требует SSE4.2/POPCNT/CX16 (x86-64-v2); R2R-код собран под x86-64-v3 (AVX2) — на CPU без AVX2 R2R отбрасывается и всё JIT'ится (медленный старт). Стреляет на старых on-prem VM, гипервизорах с маскированным CPU model, старых CI-агентах: процесс не стартует с «missing baseline instruction sets».
> → [[04 — JIT Compiler/Topics/hardware-intrinsics]] · [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]

---

## Production case (было в заметке — сохранено)

Предложи план для ASP.NET Core API с растущими p99, allocations и очередью ThreadPool: сначала baseline/trace/counters, сопоставить dependencies/locks/GC, затем гипотеза, локальный benchmark, нагрузочный эксперимент и безопасное rollout/rollback. (Развёрнутый ответ — вопрос 58.)

## Как тренировать

- [ ] Раунд 1: топ-15 вслух, по 2 минуты, записать на диктофон.
- [ ] Раунд 2: по главе, которую закончил на этой неделе.
- [ ] Раунд 3: «почему?» × 3 на каждый ответ (интервьюер копает вглубь).
- [ ] Раунд 4: связать 3 вопроса в один кейс (например, 17 + 21 + 58).
- [ ] Перенести 3–5 лучших вопросов как отдельные заметки в [[00 — Interview bank index]] (формат банка — English, по CLAUDE.md vault).

## Использованные материалы

[[01 — CLR Architecture/00 — CLR Architecture]] · [[02 — Memory Management/00 — Memory Management]] · [[03 — Garbage Collector/00 — Garbage Collector]] · [[04 — JIT Compiler/00 — JIT Compiler]] · [[05 — Threading and Concurrency/00 — Threading and Concurrency]] · [[06 — Async Internals/00 — Async Internals]] · [[07 — Compilation and Deployment/00 — Compilation and Deployment]] · [[08 — Performance Engineering/00 — Performance Engineering]] · [[10 — Resources/00 — Resources]] · [[13 — Glossary/00 — Glossary]]
