---
title: "IL to Native Code"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# IL to Native Code

> [!summary] Коротко
> Метод в CoreCLR не компилируется заранее: его `MethodDesc` указывает на **precode/stub**, который при первом вызове зовёт `ThePreStub` → VM ищет готовый код (R2R-образ, уже скомпилированная версия) или вызывает JIT → результат записывается в slot/precode, и следующие вызовы идут напрямую в native code. Понимание этой цепочки объясняет «первый вызов медленный», стоимость generic instantiation и как tiering подменяет код на лету. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт:** CLI (ECMA-335) гарантирует, что метод будет исполнен с семантикой его IL; *когда* и *как* IL превращается в машинный код — implementation detail. В CoreCLR действует ленивая (on-demand) компиляция по методам.

Участники:
- **`MethodDesc`** — runtime-описание метода (см. [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]]); содержит slot или указатель на **Precode** (FixupPrecode/StubPrecode).
- **`ThePreStub` / `MethodDesc::DoPrestub`** — общий вход для «ещё не готового» метода.
- **`PrepareInitialCode` / `CodeVersionManager`** — выбор версии кода (с tiering у метода может быть несколько `NativeCodeVersion`).
- **`UnsafeJitFunction` → `CILJit::compileMethod`** — вызов RyuJIT.
- **Code heap / `EEJitManager`** — где хранится JIT-код; `ReadyToRunJitManager` — для кода из R2R-образа.

## 2. Зачем это нужно

- Объясняет **первый запрос** к эндпойнту: prestub → загрузка типов (MethodTable), разрешение токенов, JIT, static constructors.
- Объясняет, почему **generic over value types** порождают отдельный native code на каждую инстанциацию (`List<int>` и `List<long>` — разный код), а reference types делят *shared canonical code* (`List<__Canon>`) с runtime lookup через generic dictionary.
- Даёт модель для `dotnet-counters` метрик `methods-jitted-count`, `time-in-jit` и для ETW-событий `MethodJittingStarted`/`MethodLoadVerbose`.

## 3. Как работает под капотом

1. **Загрузка типа.** При первом обращении к типу class loader строит `MethodTable` + `EEClass`, а для методов — `MethodDescChunk`. Слоты vtable для ещё не скомпилированных методов указывают на precode.
2. **Первый вызов.** Вызывающий код делает `call [slot]` → precode → `ThePreStub` (asm-thunk сохраняет регистры аргументов) → `PreStubWorker` → `MethodDesc::DoPrestub`.
3. **Поиск кода.**
   - если в сборке есть **ReadyToRun**-код и его fixups валидны (version bubble, ISA совпадает) — используем его (это «tier0-подобный» код, позже может быть заменён Tier1);
   - иначе — JIT: `UnsafeJitFunction` собирает `CORINFO_METHOD_INFO`, вызывает JIT, получает код + GC info + unwind info, регистрирует в `EEJitManager` (Nibble map для поиска метода по IP).
4. **Backpatching.** Адрес кода записывается в precode/slot (`SetCodeEntryPoint`); с tiering используется **call counting stub** между slot и кодом, а при переходе на Tier1 — повторный backpatch всех слотов (`MethodDescBackpatchInfo`) для virtual-методов.
5. **Последующие вызовы** — прямой переход через slot, без VM.
6. **Helpers.** Код JIT вызывает VM-helpers: аллокация (`CORINFO_HELP_NEWSFAST`), write barrier (`CORINFO_HELP_ASSIGN_REF`), cast (`CastHelpers.ChkCast…` — с .NET 5 частично на C#), static base (`CORINFO_HELP_GETSHARED_*STATIC_BASE`), generic lookup.

**Стоимость (порядок, x64, ⚠️ зависит от метода и CPU):** prestub + Tier0 JIT маленького метода ~20–100 µs; Tier1 ~2–5× дороже; вызов через готовый slot — несколько ns. Тысячи методов при старте ASP.NET Core = сотни мс JIT.

**Лямбды/делегаты:** делегат хранит указатель на код или на precode; `Delegate.Invoke` для ещё не скомпилированного метода тоже пройдёт через prestub.

**DynamicMethod / IL Emit:** `LCGMethod` компилируется тем же JIT, но код живёт в отдельном heap и может быть собран GC (collectible). Практика — в [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit|Метапрограммирование 08 — DynamicMethod и IL Emit]].

## 4. История и сравнение платформ

- **.NET Framework:** та же идея prestub, плюс **NGen** — native images в GAC (`mscorlib.ni.dll`), жёстко привязанные к конкретной версии CLR; любые изменения → NGen invalid → JIT.
- **.NET Core 1–2:** crossgen (R2R v1) — version-resilient native code вместо NGen.
- **.NET Core 3.0:** tiering → у метода несколько версий кода, появляется `CodeVersionManager` и call counting.
- **.NET 5–6:** crossgen2 (C# реализация, composite R2R); cast helpers и часть VM helpers переписаны на C#.
- **.NET 7:** `DOTNET_JitDisasm` работает в обычном (release) runtime.
- **.NET 11:** R2R target для Windows/Linux x64 = `x86-64-v3`: на CPU без AVX2 R2R-код методов, зависящих от ISA, отбрасывается → больше JIT при старте; `Comparer<T>.Default`/`EqualityComparer<T>.Default` специализируются в R2R, меньше отката в JIT.
- **Native AOT:** prestub нет вообще — весь код скомпилирован ILC, нет JIT в процессе.

## 5. Пример C# / IL

```csharp
using System.Diagnostics;
using System.Runtime.CompilerServices;

var sw = Stopwatch.StartNew();
Compute(1);                        // 1-й вызов: prestub + JIT
var first = sw.Elapsed; sw.Restart();
Compute(2);                        // 2-й вызов: прямой вызов Tier0-кода
Console.WriteLine($"first={first.TotalMicroseconds:F1}µs second={sw.Elapsed.TotalMicroseconds:F1}µs");
Console.WriteLine($"jitted={JitInfo.GetCompiledMethodCount()} jitTime={JitInfo.GetCompilationTime().TotalMilliseconds}ms");

[MethodImpl(MethodImplOptions.NoInlining)]
static long Compute(int x) { long s = 0; for (int i = 0; i < 100; i++) s += i * x; return s; }
```

IL фрагмент `Compute` (Release): `ldc.i4.0; conv.i8; stloc.0; ldc.i4.0; stloc.1; br.s IL_LOOPCHECK; ... ldloc.0; ldloc.1; ldarg.0; mul; conv.i8; add; stloc.0; ...`. Обрати внимание: `call` в IL ссылается на **токен** (`MethodDef`/`MemberRef`), JIT превращает его через `ICorJitInfo::resolveToken` в `CORINFO_METHOD_HANDLE` и `call [addr]`.

`System.Runtime.JitInfo` (с .NET 6) — публичный API для числа скомпилированных методов и JIT time.

## 6. Схема

```mermaid
sequenceDiagram
    participant C as Caller code
    participant P as Precode / slot
    participant S as ThePreStub
    participant VM as MethodDesc::DoPrestub
    participant R as R2R image
    participant J as RyuJIT
    C->>P: call [slot]
    P->>S: jump (code not ready)
    S->>VM: PreStubWorker
    VM->>R: lookup precompiled code
    alt R2R hit
        R-->>VM: native code + fixups
    else miss
        VM->>J: compileMethod(IL)
        J-->>VM: code + GC info + unwind
    end
    VM->>P: backpatch entry point
    VM-->>C: continue in native code
    C->>P: next call → direct jump
```

## 7. Частые ошибки

- Мерить первый вызов как «скорость метода». Это prestub + JIT + type load + cctor.
- Ожидать, что `RuntimeHelpers.PrepareMethod` даст Tier1-код. Он компилирует **начальный** tier (обычно Tier0); для прогрева Tier1 нужны реальные вызовы.
- Считать, что R2R = «без JIT». Generic instantiation через границу version bubble, методы с несовпавшим ISA, lambdas по generic-типам из других сборок — всё равно JIT.
- Забывать про стоимость **static constructor** (beforefieldinit vs precise) на первом вызове.

## 8. Применение в проектах

- **ASP.NET Core:** startup-профиль: `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x10:5` (JIT keyword) → в PerfView/Speedscope видно, какие методы JIT-ятся в первые секунды. Решения: R2R (`<PublishReadyToRun>true</PublishReadyToRun>`), warm-up endpoint перед readiness probe.
- **Микросервисы:** при scale-out каждая реплика заново платит JIT — в autoscale-сценариях это прямая latency пользователю. Native AOT для небольших сервисов, R2R для больших.
- **Umbraco:** первый рендер страницы после рестарта (Razor views компилируются заранее в .NET 6+, но их код всё равно JIT-ится); замерь `methods-jitted-count` после старта и после первых 100 запросов.

> [!tip] Архитектору
> Lazy JIT — это налог на старт и на каждую новую реплику. Если SLO включает cold start (serverless, scale-to-zero, частые деплои), закладывай R2R/AOT и warm-up в архитектуру, а не «потом оптимизируем».

## 9. Практическое задание

1. Запусти пример выше: `dotnet run -c Release`. Запиши `first`/`second` и `jitted`.
2. `dotnet-counters monitor -n <app> --counters System.Runtime[methods-jitted-count,time-in-jit]` для минимального ASP.NET Core API: замерь до и после первого запроса.
3. Опубликуй тот же API с `-p:PublishReadyToRun=true` и повтори — сравни `methods-jitted-count` после старта.
4. `DOTNET_JitStdOutFile=jit.txt DOTNET_JitDisasmSummary=1` — найди методы `Instrumented Tier0` / `Tier1` и методы, пришедшие из R2R (они не попадают в summary, пока не перекомпилируются в Tier1).
Ожидаемо: R2R резко снижает число JIT-компиляций при старте, но не до нуля.

## 10. Senior/Lead вопросы

- Что такое precode и зачем нужен backpatching при tiering virtual-методов?
- Почему `List<int>` и `List<string>` отличаются по числу скомпилированных копий кода?
- Почему R2R-код может быть отвергнут на конкретной машине и что это значит после .NET 11 baseline change?
- Как бы ты доказал, что медленный первый запрос вызван JIT, а не DI/EF model building?

## 11. Официальные источники

- [BOTR — Method Descriptor (Precode, prestub)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/method-descriptor.md)
- [BOTR — Code Versioning](https://github.com/dotnet/runtime/blob/main/docs/design/features/code-versioning.md)
- [BOTR — ReadyToRun overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/readytorun-overview.md)
- [JitInfo API](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.jitinfo)
- [.NET 11 minimum hardware / R2R target](https://learn.microsoft.com/en-us/dotnet/core/compatibility/jit/11/minimum-hardware-requirements)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/ryujit-architecture|RyuJIT Architecture]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]
- [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]] · [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]] · [[01 — CLR Architecture/Topics/cil-il-msil|CIL]]
- [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]] · [[11 — Practical Labs/01--decompile-c-to-il|Lab 01 — Decompile C# to IL]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу пройти путь `call` → precode → prestub → JIT → backpatch без конспекта.
- [ ] Замерил первый/второй вызов и `JitInfo` counters.
- [ ] Сравнил `methods-jitted-count` с R2R и без.
- [ ] Объясняю shared generics (`__Canon`) vs value-type instantiations.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
