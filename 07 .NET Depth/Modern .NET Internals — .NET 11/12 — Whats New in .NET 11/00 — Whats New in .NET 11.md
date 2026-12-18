---
title: "Whats New in .NET 11"
status: not-started
difficulty: advanced
estimated_hours: 4
week: null
tags: [dotnet-internals, whats-new-in-net-11]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Что нового в .NET 11 — обзор GA для архитектора

> [!summary] Коротко
> **.NET 11 вышел в GA 10 ноября 2026** (анонс «Announcing .NET 11» на devblogs, .NET Conf 10–13 ноября). Это **STS**-релиз; LTS — по-прежнему **.NET 10**. C# 15 — язык по умолчанию для `net11.0`. В тот же день закончилась поддержка **.NET 8 и .NET 9**. Главное для internals: **Runtime Async** (runtime и BCL уже собраны с ним, для своего кода — **preview, opt-in**), новый **минимум CPU x86-64-v2**, пачка JIT-оптимизаций (bounds checks, devirtualization generic virtual methods, constant folding), in-process crash reports, CoreCLR вместо Mono на мобильных платформах.

> [!info] Проверка фактов — 2026-12-18
> Сверено с learn.microsoft.com: «What's new in .NET 11» (overview, обновлено 2026-12-01, помечено «last updated for GA»), «.NET 11 runtime» (2026-12-10, GA), «SDK and tooling» (2026-12-01, GA), «What's new in C# 15» (2026-11-19), «What's New in EF Core 11» (2026-12-14), «Breaking changes in .NET 11» (2026-11-23), «What's new in ASP.NET Core 11» (2026-11-23 — ⚠️ страница всё ещё ссылается на Preview 4–6/RC1, явной пометки GA нет). Support policy — dotnet.microsoft.com/platform/support/policy/dotnet-core. Umbraco 19 — umbraco.com/blog/umbraco-19-is-here + docs.umbraco.com upgrade notes. Статус Runtime Async (preview) — learn «Runtime async» (обновлено 2026-12-10), подтверждён координатором курса 2026-12-18.
> Не читал целиком: пост Toub «Performance Improvements in .NET 11» (2026-09-15, по preview-сборкам) и сам «Announcing .NET 11» — цифры ускорений здесь не приводятся, только перечень механизмов.

---

## 1. Сроки поддержки и место релиза

| Релиз | Тип | GA | End of support | Комментарий |
|---|---|---|---|---|
| .NET 8 | LTS | 2023-11-14 | **2026-11-10** | закончился в день выхода .NET 11 |
| .NET 9 | STS | 2024-11-12 | **2026-11-10** | STS продлён до 24 мес. (политика с 2025-09) |
| .NET 10 | **LTS** | 2025-11-11 | **2028-11-14** | текущий LTS |
| .NET 11 | **STS** | **2026-11-10** | **2028-11-14** | 24 месяца |
| .NET 12 | LTS (ожидаемо) | ~2027-11 ⚠️ | ~2030-11 ⚠️ | по чётности/циклу; дату не проверял |

Ключевой факт, который ломает интуицию «STS = короче»: после перехода STS на 24 месяца **.NET 10 LTS и .NET 11 STS заканчиваются в один день — 2028-11-14**. Переход на 11 не сокращает горизонт поддержки, но и не продлевает его. Последние 6 месяцев любой ветки — maintenance (только security-фиксы).

**Matters for us?** Да, прямо для планирования: всё, что ещё на .NET 8/9, **уже без патчей** — это первоочередная миграция, и выбор «10 или 11» — уже второй вопрос (см. раздел 12).

---

## 2. Runtime

### 2.1 Runtime Async — статус и включение

| Что | Факт (GA, проверено 2026-12-18) |
|---|---|
| Статус для пользовательского кода | **preview**; не production-default |
| Включение | `<Features>runtime-async=on</Features>` в проекте `net11.0` |
| `EnablePreviewFeatures` | **больше не нужен** для `net11.0` |
| Runtime/BCL | **собраны с `runtime-async=on`** — в библиотеках .NET 11 больше нет compiler-generated state machines |
| Opt-out | `<UseRuntimeAsync>false</UseRuntimeAsync>` |
| Удалено | env-переключатели `DOTNET_RuntimeAsync`, `UNSUPPORTED_RuntimeAsync` |
| AOT/R2R | поддерживается Native AOT и ReadyToRun; crossgen2 теперь инлайнит runtime-async методы |
| Совместимость | смешивание старой и новой модели на границе через thunks; covariant `Task` → `Task<T>` overrides чинятся runtime-thunk'ом |

```xml
<PropertyGroup>
  <TargetFramework>net11.0</TargetFramework>
  <Features>runtime-async=on</Features>   <!-- preview, только в эксперименте/на стейдже -->
</PropertyGroup>
```

Что изменилось механически: вместо `IAsyncStateMachine` + builder + `MoveNext` компилятор выдаёт метод с suspension-aware контрактом, а **JIT/VM сами сохраняют живые locals в continuation и возобновляют метод**. В GA добавились: tiered compilation для async-версий методов, JIT-интринсики для `Task.FromResult`/`Task.CompletedTask`/`ValueTask.FromResult`, tail-merge suspension points, кэширование continuations, implicit tail-await, `await Task.Yield()` без лишних аллокаций.

**Важная деталь, которая работает и без opt-in:** continuations теперь **пропускают capture/restore `ExecutionContext`**, если ambient-состояния нет (нет `AsyncLocal<T>`). Это относится к `Task`, `Task<T>`, `ValueTask`, `ValueTask<T>` — т. е. к обычному compiler-generated async тоже.

Видимый эффект: **live stack trace** (`new StackTrace()`, профайлер, окно Call Stack) из 13 фреймов превращается в 5 — без `AsyncMethodBuilderCore.Start`. Exception stack traces и так выглядели одинаково.

**Matters for us?**
- *ASP.NET Core APIs / микросервисы:* бесплатный выигрыш уже есть — Kestrel, `HttpClient`, `System.Text.Json`, EF Core внутри BCL-путей используют runtime async. Включать для своего кода — только эксперимент: замер allocations/throughput + проверка APM-агента/профайлера, который вы реально используете.
- *Umbraco 19:* не включать в проде; ждать, пока Umbraco/пакеты официально заявят поддержку.
- Темы: [[06 — Async Internals/Topics/runtime-async-in-net-11]], [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async]], [[06 — Async Internals/Topics/async-stack-traces]], [[06 — Async Internals/Topics/executioncontext-flow]], [[06 — Async Internals/Topics/asynclocal-t]], lab [[11 — Practical Labs/12--traditional-async-vs-runtime-async]].

### 2.2 Минимальные требования к железу

| ОС | JIT/AOT minimum (было → стало) | R2R target (было → стало) |
|---|---|---|
| x64 Windows/Linux | x86-64-v1 → **x86-64-v2** | x86-64-v2 → **x86-64-v3** (AVX2, BMI1/2, FMA, LZCNT, MOVBE) |
| x64 macOS | x86-64-v1 → x86-64-v2 | без изменений |
| Arm64 Windows | armv8.0-a → **armv8.0-a + LSE** | → armv8.2-a + RCPC |
| Arm64 Linux | без изменений (Raspberry Pi с одним AdvSimd жив) | → armv8.0-a + LSE |

x86-64-v2 = гарантированы `CX16`, `POPCNT`, `SSE3`, `SSSE3`, `SSE4.1`, `SSE4.2`. На старом CPU процесс падает с «The current CPU is missing one or more of the baseline instruction sets». На железе ниже R2R-таргета (нет AVX2) R2R-код отбрасывается → **больше JIT при старте**.

**Matters for us?** Практически да только для экзотики: старые on-prem VM с эмулированным/урезанным CPU-флагом (некоторые гипервизоры маскируют SSE4.2/AVX по умолчанию — проверьте `cpu model` в Proxmox/KVM), старые build-агенты. Облака (Azure App Service, AKS, AWS) — ок. Raspberry Pi 2 (ARMv7, 32-bit) к .NET 11 не относится в любом случае ⚠️ (arm32-поддержка Linux не проверялась в этой ревизии). Темы: [[04 — JIT Compiler/Topics/hardware-intrinsics]], [[07 — Compilation and Deployment/Topics/readytorun]].

### 2.3 JIT

- **Bounds check elimination:** паттерн `i + cns < len`, доступ `values[^1]`, первый элемент после `!span.IsEmpty`.
- **Devirtualization:** generic virtual methods (shared без runtime lookup и non-shared), default interface methods на generic-интерфейсах; результат `Activator.CreateInstance<T>()` считается exact type.
- **Constant folding:** `string.Equals`/`SequenceEqual` двух констант (включая `"PNG"u8`) — особенно после inlining; `SELECT(cond, c, c)` → `c`; `x is 0 or 1 or 2…` → branchless.
- **Redundant branch/test elimination**, удаление избыточных `checked`-контекстов.
- `Math.BigMul(long,long,out long)` → одна `MUL r/m64`; более быстрый `uint`→`float/double` без AVX-512.
- **Saturating** unchecked-конверсии `float/double` → малые целые (breaking behavioral change!).
- Новая cost-модель SIMD для x64 (не x87-эпохи) → лучше CSE/hoisting; `Vector128.Dot` без `vdpps`.
- Prolog больше не обязан помещаться в один instruction group.

**Matters for us?** Код не меняем — выигрыш приходит с перекомпиляцией под runtime. Для hot-path библиотек (парсеры, сериализация, маппинг) — повод перепроверить бенчмарки и **удалить ручные «оптимизации»**, которые JIT теперь делает сам. Темы: [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11]], [[04 — JIT Compiler/Topics/bounds-check-elimination]], [[04 — JIT Compiler/Topics/devirtualization]], [[04 — JIT Compiler/Topics/method-inlining]], [[04 — JIT Compiler/Topics/tiered-compilation]].

### 2.4 Hardware intrinsics и SIMD

- Hardware FP16 для `Half` (AVX10.1 на x64, FP16 на Arm64), конверсии через F16C.
- AVX-VNNI-512 (`AvxVnni.V512`), новые SVE2-интринсики, раздельная детекция `SVE_AES`, `SHA3`, `SM4`; фикс ложной детекции AVX10.
- Новые кросс-лейн API на `Vector64/128/256/512<T>` и `Vector<T>`: `CreateGeometricSequence`, `CreateAlternatingSequence`, `Zip/Unzip`, `Concat*`, `Reverse`.
- Arm64: `IndexOfAnyAsciiSearcher`/`Count`/`IndexOf` быстрее на 5–50%.

**Matters for us?** Для типичных API — косвенно (через BCL). Напрямую — только если пишете векторизованный код (см. HPDP-курс). Темы: [[04 — JIT Compiler/Topics/simd]], [[04 — JIT Compiler/Topics/hardware-intrinsics]], [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP — 06 SIMD]].

### 2.5 GC и память

На странице runtime для GA **нет новых крупных GC-фич**; есть надёжностные изменения:
- runtime стартует на машинах с **>1024 логических CPU** (CPU set выделяется динамически); лимит GC в 1024 heaps сохранён;
- **корректный GC на Windows с несколькими CPU groups**;
- на Linux корректно читаются **cgroup v2 memory limits в корне иерархии** — важно для контейнеров (раньше лимит мог не подхватываться → GC считал, что памяти больше, чем есть).

Контекст: DATAS (Dynamic Adaptation To Application Sizes) включён по умолчанию для Server GC с .NET 9 — в .NET 11 эта модель остаётся. ⚠️ GC-раздел поста Toub про .NET 11 не читал — возможны тюнинги без отдельного упоминания в Learn.

**Matters for us?** Да, для микросервисов в Kubernetes: фикс cgroup v2 + DATAS = меньше OOMKilled при плотной упаковке подов. Проверка: `dotnet-counters monitor -n <proc> System.Runtime` → `gc-heap-size`, `gc-committed`. Темы: [[03 — Garbage Collector/Topics/gc-improvements-in-net-6-11]], [[03 — Garbage Collector/Topics/dynamic-adaptation-to-application-sizes]], [[03 — Garbage Collector/Topics/server-gc-vs-workstation-gc]].

### 2.6 Crash reports и диагностика

- **In-process crash report**: перед завершением процесс сам пишет managed stack, список модулей и состояние runtime. Пришло с мобильных платформ, теперь и **Linux/macOS**. Если `DOTNET_DbgEnableMiniDump` не включён — `DOTNET_EnableCrashReport=1` или `DOTNET_EnableCrashReportOnly=1`; при включённых минидампах работает прежний `createdump`.
- Async-профайлер инструментирует **и runtime-async, и state-machine методы** — единая модель событий.
- Улучшенный perf-map для интерпретатора; фикс парсинга `CORECLR_NOTIFICATION_PROFILERS`.

**Matters for us?** Да для контейнеров на Linux: дешёвый «последний вздох» без настройки томов под полные дампы. В Dockerfile/Helm: `DOTNET_EnableCrashReportOnly=1` + сбор stdout/файла в лог-пайплайн. Темы: [[08 — Performance Engineering/Topics/dotnet-dump]], [[08 — Performance Engineering/Topics/production-performance-troubleshooting]], [[01 — CLR Architecture/Topics/stack-walking]].

### 2.7 ReadyToRun, VM, прочее

- `Comparer<T>.Default`/`EqualityComparer<T>.Default` **специализируются в R2R-образах** (раньше уходили в JIT) — до 20× в коллекциях на старте.
- `Guid.NewGuid()` на Linux через `getrandom()` с батчингом (~12%).
- Cached interface dispatch на платформах без JIT (iOS) — до 200×.
- ConcurrentQueue `TryDequeue/TryPeek` больше не возвращают ложное «пусто» во время роста сегмента.
- GVM dispatch больше не виснет после многократных выгрузок `AssemblyLoadContext`.

**Matters for us?** R2R-компараторы ускоряют cold start всех сервисов (`Dictionary<TKey,…>` есть везде). ALC-фикс — для плагинных систем. Темы: [[07 — Compilation and Deployment/Topics/readytorun]], [[01 — CLR Architecture/Topics/assemblyloadcontext]], [[05 — Threading and Concurrency/Topics/concurrent-collections]].

---

## 3. Библиотеки (BCL)

| Область | Что нового | Matters for us? |
|---|---|---|
| `System.Diagnostics.Process` | run-and-capture, fire-and-forget, `StartSuspended`, `TryGetProcessById`, `Process.Signal(PosixSignal)`, `ProcessExitStatus` | средне: утилиты/воркеры, вызывающие CLI |
| Compression | **Zstandard** в `System.IO.Compression`, CRC32-проверка ZIP, `Reset()` у encoder'ов | да: zstd для внутренних payload/кэша |
| System.Text.Json | C#/F# **unions**, **JSON Lines**, расширенный полиморфизм, naming/ignore-контролы | да: API-контракты, логи в JSONL |
| Numerics | `Decimal32/64/128` (IEEE 754), `Complex<T>`, `TryParsePartial`, generic `Random.NextInteger<T>` | редко |
| Caching | встроенные OTel-метрики `MemoryCache` (атрибуты переименованы в GA) | **да**: hit ratio без самописных счётчиков |
| Networking | сжатие request body, настраиваемый eviction соединений, `DnsResolver` с типизированными DNS-записями, `InitialHttp2MaxConcurrentStreams`, `QuicStream.Priority`, HTTP/2 downgrade для Windows auth | да: тюнинг `SocketsHttpHandler` |
| TLS/crypto | hardening handshake, `X25519DiffieHellman`, AES Key Wrap, ML-KEM/HPKE (experimental), `TlsBufferSession` (experimental) | средне |
| LINQ | `FullJoin`, tuple-`Join`/`GroupJoin` (Enumerable/Queryable/AsyncEnumerable) | да, + EF Core 11 транслирует `FullJoin` |
| Validation | `AsyncValidationAttribute`, `IAsyncValidatableObject`, `Validator.ValidateObjectAsync`, `IAsyncStartupValidator` для Options | **да**: валидация с запросом в БД без костылей |
| Streams | `ReadOnlyMemoryStream`, `WritableMemoryStream`, `ReadOnlySequenceStream`, `StringStream` — без копирования | да для zero-copy (см. Мета-курс) |
| Tracing | rules-based конфигурация `Activity` в `Microsoft.Extensions.Diagnostics` | да: управление семплингом без `ActivityListener` |
| Прочее | `EqualityComparer<T>.Create(keySelector)`, `BitArray` из span, `FORCE_COLOR`, Tar GNU sparse, CBOR incremental | по ситуации |

Темы: [[02 — Memory Management/Topics/memory-t]], [[08 — Performance Engineering/Topics/opentelemetry]], [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Мета — 02 ReadOnlySequence]].

---

## 4. ASP.NET Core 11

> [!warning] ⚠️ Страница learn «What's new in ASP.NET Core 11» на 2026-12-18 (обновлена 2026-11-23) не помечена как GA и упоминает preview/RC. Список ниже — по ней; перед апгрейдом сверить с GA release notes на GitHub `dotnet/aspnetcore`.

- **Minimal APIs:** endpoint filters видят ошибки binding (могут переписать 400); C# unions в JSON/SignalR/OpenAPI (`anyOf`); **async validation**; `[ShortCircuit]`; встроенная локализация валидации.
- **OpenAPI 3.2 по умолчанию** (`OpenApiVersion` пиннит старую), HTTP `QUERY`, SSE `itemSchema`, `[Obsolete]` → `deprecated: true`. Breaking: `Microsoft.OpenApi` 3.3.x.
- **Kestrel:** HTTP/1.1-парсер без исключений на мусорных запросах (до 20–40% throughput на таком трафике), HTTP/3 обрабатывает запрос до SETTINGS, `ITlsHandshakeFeature.Exception`, `UseTlsClientHelloListener`, **zstd** в response compression/request decompression включён по умолчанию.
- **Auth/Identity:** `TimeProvider` в Identity, Negotiate с TLS channel binding (Kerberos/NTLM), единая авторизационная метадата MVC/SignalR/Blazor, Device Bound Session Credentials (experimental).
- **Observability:** activity source `Microsoft.AspNetCore` сам эмитит атрибуты OTel semantic conventions; pooling буферов HTTP logging.
- **Blazor:** client-side validation в static SSR, pause circuit, QuickGrid c URL-состоянием, `CacheView`, `IHostedService` в WASM.
- Breaking: `app.UseAntiforgery()` убран из шаблона (SSR antiforgery в middleware), Grpc.Swagger deprecated.

**Matters for us?** Для API — **да**: OpenAPI 3.2 (проверить генераторы клиентов/NSwag/Kiota — ⚠️ поддержка 3.2 в них не проверена), async validation, native OTel-атрибуты (можно убрать часть instrumentation-пакетов), Kestrel-парсер против сканеров/ботов. Для Umbraco 19 — через сам Umbraco. Темы: [[08 — Performance Engineering/Topics/asp-net-core-performance]], [[08 — Performance Engineering/Topics/opentelemetry]].

---

## 5. EF Core 11

> [!important] EF Core 11 **требует .NET 11 runtime** — на `net10.0` не запустится. Это главный «рычаг», который тянет проект на .NET 11.

- Complex types и JSON-колонки на TPT/TPC; ключи и индексы на свойствах complex types.
- SQL: лучше to-one joins, переиспользование single-result подзапросов, компактнее null-логика, убираются no-op CAST, `MaxBy/MinBy`, трансляция **`FullJoin`**, `EF.Functions.JsonPathExists()`.
- SQL Server: **`VECTOR_SEARCH()` и vector indexes**, vector-свойства не грузятся по умолчанию, full-text, JSON indexes, `JSON_CONTAINS` для `Contains`, temporal period → CLR-свойства.
- Cosmos: complex types, transactional batches, bulk, ретраи.
- Migrations: **create+apply одним шагом**, исключение FK из миграций, ID последней миграции в snapshot, `DROP_EXISTING` для индексов, конфиг-файл для `dotnet ef`, поддержка file-based apps.
- DbContext: tracked entries by state, удаление регистраций DbContext, pooled factory без конфиг-делегата.

**Matters for us?** Да для микросервисов на EF (vector search для RAG-фич на SQL Server, меньше SQL-шума). Umbraco 19 — EF Core используется внутри Umbraco ⚠️ (какую версию EF тянет Umbraco 19, не проверял). Тема для связки: [[Архитектура данных — курс/00 — Оглавление|Архитектура данных]].

---

## 6. C# 15

| Фича | Статус | Суть |
|---|---|---|
| Union types | GA в C# 15 | `public union Pet(Cat, Dog, Bird);` — неявные конверсии, exhaustive `switch`; runtime-scaffolding `UnionAttribute`/`IUnion` в BCL .NET 11 |
| Closed hierarchies | GA | `public closed record class GateState;` — наследники только в той же сборке → `switch` без default |
| Collection expression arguments | GA | `List<string> l = [with(capacity: 64), ..xs];`, `HashSet<string> s = [with(StringComparer.OrdinalIgnoreCase), …]` |
| Extension indexers | GA | индексаторы в `extension(...)`-блоке |
| Labeled `break`/`continue` | GA | `continue outer;` (+ IDE0410) |
| Non-virtual static interface members на старых runtime | GA | |
| **Memory safety** (`unsafe` на операциях доступа, `unsafe(expr)`, `safe`) | **preview** | `LangVersion=preview` + feature `updated-memory-safety-rules` |

**Matters for us?** Unions/closed — да, для доменных моделей и Result-типов в API (замена OneOf и т. п.), но **union в публичном JSON-контракте** = новая форма схемы (`anyOf`) для потребителей — решать через ADR. Internals-угол: union — это lowering компилятора, не новый тип в CTS ⚠️ (точную runtime-форму union-структуры смотреть в SharpLab). Memory safety — для тех, кто пишет `unsafe`-код: в будущем изменит правила аудита. Темы: [[01 — CLR Architecture/Topics/roslyn-compiler]], [[02 — Memory Management/Topics/unsafe-api]], [[01 — CLR Architecture/Topics/type-system]].

---

## 7. SDK и tooling

- **NativeAOT-хост `dotnet` CLI включён по умолчанию** (`--version`, `--info`, `--help`, запуск tools без 600–700 мс managed-старта); opt-out `DOTNET_CLI_ENABLEAOT=false`.
- **MSBuild server по умолчанию**; opt-out `DOTNET_CLI_USE_MSBUILD_SERVER=false` / `MSBUILDUSESERVER=0`. На CI — следить, чтобы висящий сервер не мешал кэшу/очистке агента.
- `dotnet test` на MTP: `--no-dependencies`, `--timeout`, `--maximum-failed-tests`, `--results-directory-layout per-module`, traversal-проекты, experimental affected-tests; шаблон xUnit v3 → MTP.
- File-based apps: `#:include` (в т. ч. `.dll`), `dotnet format app.cs`, `dotnet run -e KEY=VALUE`.
- Containers: предпочтение `wslc` (Windows)/`container` (macOS) перед Docker/Podman; multi-arch с Podman; **reproducible digests** через `SOURCE_DATE_EPOCH`; пропуск загрузки, если манифест уже есть.
- **Supply chain:** `dotnet nuget add/update source --min-publish-age-hours` — не брать пакеты моложе N часов.
- CA1873 менее шумный; `AnalysisLevel=latest` теперь реально = .NET 11 (раньше брал правила .NET 9 → после апгрейда **появятся новые предупреждения**).

**Matters for us?** Да для CI/CD: reproducible images, min-publish-age (защита от свежескомпрометированных пакетов), MTP. Темы: [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent]], [[07 — Compilation and Deployment/Topics/single-file-deployment]].

---

## 8. Native AOT

- **Interface dispatch через общий dispatch helper** (патчится после прогрева) — меньше код в call sites, быстрее interface-heavy код; GVM тоже через dispatch cells.
- `Assembly.GetCallingAssembly()` работает на AOT при наличии stack trace data.
- Runtime Async поддерживается в AOT.
- Optimized publish — **opt-in**: `<UseOptimizedPublish>true</UseOptimizedPublish>` (в .NET 12 станет default).
- Breaking: AOT отвергает **non-blittable `UnmanagedCallersOnly`**; на Unix нативные библиотеки получают префикс `lib`.

**Matters for us?** Для микросервисов/воркеров, где важен cold start и память (scale-to-zero, Lambda/Functions) — да. Umbraco на AOT — нет (reflection-heavy). Темы: [[07 — Compilation and Deployment/Topics/native-aot]], [[07 — Compilation and Deployment/Topics/trimming]], [[07 — Compilation and Deployment/Topics/jit-vs-aot]], [[01 — CLR Architecture/Topics/virtual-method-dispatch]], [[07 — Compilation and Deployment/Topics/native-interop]], lab [[11 — Practical Labs/14--native-aot-vs-jit]].

---

## 9. MAUI / мобильные: CoreCLR вместо Mono

- **CoreCLR заменяет Mono** как runtime для .NET mobile (Android/iOS); code generation на мобильных — с Mono на CoreCLR; trace events — CoreCLR; отладка — `ICorDebug`; Mono embedding API и Mono-настройки больше не работают.
- Android x86 не поддерживается; минимум Android API 24.
- CoreCLR на WebAssembly проходит весь libraries test suite; WebCIL V1 по умолчанию для CoreCLR-WASM.

**Matters for us?** Для серверной команды — косвенно: «один runtime везде» упрощает диагностику (одни и те же EventPipe-события). Для мобильной команды клиента — крупный breaking-апгрейд. Тема: [[01 — CLR Architecture/Topics/clr-vs-coreclr-vs-mono]], [[08 — Performance Engineering/Topics/eventpipe]].

---

## 10. Breaking changes, которые стоит знать серверной команде

| Изменение | Тип | Почему важно |
|---|---|---|
| **Пустая строка в chained configuration переопределяет предыдущих провайдеров** | behavioral | `Foo=""` в env var теперь **затирает** значение из `appsettings.json` — проверить Helm/App Service settings |
| `IHost.RunAsync/StopAsync` **бросают**, если `BackgroundService` упал | behavioral | процесс завершится с ошибкой вместо «тихого» продолжения — пересмотреть health/restart policy |
| DI: dispose scope агрегирует исключения | behavioral | `AggregateException` вместо первого исключения |
| Часть `Microsoft.Extensions.*` в shared framework | behavioral | версии пакетов vs framework — проверить binding |
| `configProperties` в `.runtimeconfig.dev.json` переопределяют `.runtimeconfig.json` | behavioral | локально GC-настройки могут отличаться от прода |
| HttpClient high-cardinality metrics → observable counters | behavioral | дашборды/алерты на метриках HttpClient |
| `SslStream` server-side AIA downloads выключены; на Linux AIA ≤ 2 загрузок на цепочку | behavioral | mTLS с неполными цепочками может начать падать |
| `Uri` parsing/`UriBuilder` validation | behavioral | редиректы, кастомные URL |
| Named mutexes на Unix по умолчанию user-scope | behavioral | межпроцессная синхронизация под разными пользователями |
| Saturating FP → small int; `Math.Round` correctly rounded; Decimal/BigInteger rounding | behavioral | финансовые расчёты, тесты с «магическими» числами |
| `DateOnly/TimeOnly.TryParse` бросают на невалидном input ⚠️ (по заголовку — ArgumentException для недопустимых аргументов, не для строк; прочитать статью) | behavioral | |
| Минимум CPU x86-64-v2 | behavioral | старые VM |
| Restore не ищет higher version в global packages folder | source | «у меня собирается, на CI нет» |
| Строже Base64-декодинг (по Umbraco 19 RC: HMAC-ключ imaging должен быть канонический Base64) ⚠️ в общем списке breaking changes отдельной строкой не нашёл | behavioral | Umbraco 19 не стартует с «грязным» ключом |

Тема: [[01 — CLR Architecture/Topics/exception-handling]], [[05 — Threading and Concurrency/Topics/mutex]].

---

## 11. Umbraco: 17 LTS vs 19 STS

| | Umbraco 17 | Umbraco 19 |
|---|---|---|
| Тип | **LTS** | **STS** |
| .NET | .NET 10 | **.NET 11 обязательно** (`net11.0` во всех проектах, runtime на хостинге) |
| Вышел | 2025-11 ⚠️ (дата из памяти) | **2026-12-10** |
| Поддержка до | ⚠️ ~2028 (уточнить на umbraco.com LTS page) | **декабрь 2027** |
| Откат | — | после апгрейда Umbraco 18 не откроет БД — только restore бэкапа |

Особенность: **Umbraco 19 STS заканчивается раньше, чем сам .NET 11** (12/2027 vs 11/2028). Forms 19 и UI Builder 19 требуют .NET 11. Следующий LTS по циклу «каждая 4-я мажорная» — Umbraco 21 ⚠️ (на каком .NET — не проверено; логично .NET 12 LTS).

---

## 12. Решение об апгрейде: остаться на .NET 10 LTS или переходить на 11

```mermaid
flowchart TD
    A[Проект] --> B{Ещё на .NET 8/9?}
    B -- да --> C[Срочно: без патчей с 2026-11-10]
    C --> D{Umbraco?}
    B -- нет, .NET 10 --> D
    D -- да --> E{Нужны фичи Umbraco 19 / клиент готов к STS-ритму?}
    E -- нет --> F[Umbraco 17 LTS на .NET 10]
    E -- да --> G[Umbraco 19 на .NET 11, план апгрейда к 21 LTS]
    D -- нет: API / микросервис --> H{Нужен EF Core 11 / C# 15 unions / OpenAPI 3.2 / AOT-улучшения?}
    H -- да --> I[.NET 11]
    H -- нет --> J{Команда умеет ежегодный апгрейд?}
    J -- да --> I
    J -- нет --> K[.NET 10 LTS, следующая цель .NET 12 LTS]
```

| Аргумент | За .NET 10 LTS | За .NET 11 |
|---|---|---|
| Срок поддержки | 2028-11-14 | **тот же** 2028-11-14 |
| Риск | минимальный, экосистема устоялась | новые behavioral changes (config, IHost, metrics), молодые пакеты |
| Производительность | хорошая | JIT/R2R/ExecutionContext-оптимизации, BCL на runtime async — «бесплатно» |
| Фичи | — | EF Core 11 (vector search, FullJoin), C# 15, OpenAPI 3.2, async validation, zstd, OTel из коробки |
| Путь дальше | 10 → 12 LTS (один прыжок) | 11 → 12 LTS (маленький прыжок) |
| Umbraco | 17 LTS | 19 STS (до 12/2027) |

**Рекомендация для нас:**
1. Всё на .NET 8/9 — мигрировать сейчас; целевая версия по таблице выше.
2. **Umbraco-сайты клиентов — Umbraco 17 LTS / .NET 10** по умолчанию; Umbraco 19 — только если клиент хочет конкретные фичи и согласен на апгрейд к 21 LTS в 2027–2028.
3. **Новые API/микросервисы — .NET 11** допустим: поддержка та же, CI/CD у нас умеет обновляться; перед переходом — прогнать раздел 10 как чек-лист + нагрузочный тест (p99, allocations, GC).
4. Runtime Async для своего кода — **не в прод** до выхода из preview; эксперимент на стейдже с метриками.
5. Проверить старые VM/агенты на x86-64-v2.

> [!tip] Архитектору
> STS после 2025 года — это уже не «короткий» релиз, а «ранний доступ с тем же EOS». Решение 10 vs 11 — это решение о **ритме апгрейдов команды и зависимостях (Umbraco, EF)**, а не о сроке поддержки. Фиксируйте его ADR на портфель проектов, а не на каждый сервис отдельно.

---

## 13. Чек-лист после чтения

- [ ] Могу назвать даты GA/EOS .NET 10 и 11 и объяснить, почему EOS совпадает.
- [ ] Объясняю статус Runtime Async (preview для своего кода, BCL уже на нём) и как включить/выключить.
- [ ] Знаю, что такое x86-64-v2 и как это проверить на VM.
- [ ] Прошёл breaking changes из раздела 10 по одному реальному сервису.
- [ ] Сделал lab [[11 — Practical Labs/12--traditional-async-vs-runtime-async]] на .NET 11 GA SDK.

## Источники

- [What's new in .NET 11 (overview)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/overview) · [runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [libraries](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/libraries) · [SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)
- [Runtime async (C#)](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [What's new in C# 15](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-15)
- [What's new in ASP.NET Core 11](https://learn.microsoft.com/en-us/aspnet/core/release-notes/aspnetcore-11) · [EF Core 11](https://learn.microsoft.com/en-us/ef/core/what-is-new/ef-core-11.0/whatsnew)
- [Breaking changes in .NET 11](https://learn.microsoft.com/en-us/dotnet/core/compatibility/11)
- [.NET support policy](https://dotnet.microsoft.com/platform/support/policy/dotnet-core) · [STS 24 months (devblogs, 2025-09-16)](https://devblogs.microsoft.com/dotnet/dotnet-sts-releases-supported-for-24-months/)
- [Performance Improvements in .NET 11 — Toub](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Umbraco 19 is here](https://umbraco.com/blog/umbraco-19-is-here/) · [Umbraco version-specific upgrade notes](https://docs.umbraco.com/umbraco-cms/get-started/upgrading-and-migrating/version-specific)

## Связанные заметки

- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]] · [[10 — Resources/00 — Resources]] · [[09 — Interview Questions/00 — Interview Questions]]
- [[06 — Async Internals/00 — Async Internals]] · [[04 — JIT Compiler/00 — JIT Compiler]] · [[03 — Garbage Collector/00 — Garbage Collector]] · [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
