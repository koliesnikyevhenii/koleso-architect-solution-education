---
title: "MethodDesc"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# MethodDesc

> [!summary] Коротко
> `MethodDesc` (MD) — runtime-описание метода в CoreCLR: какой это метод (token, слот, тип, вид), где сейчас его код (**stable entry point**: precode → JIT-код), и всё, что нужно для JIT, reflection и stack walking. `MethodInfo.MethodHandle.Value` — это указатель на MD; `CORINFO_METHOD_HANDLE` в JIT — тоже. Через MD и его **precode** работают ленивый JIT, tiered compilation и бэкпатчинг вызовов. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- MD создаётся для каждого метода типа при загрузке типа и группируется в `MethodDescChunk`'и (в loader heap).
- **Виды MD** (classification): `IL` (обычный), `FCall` (реализован в C++ runtime: `[MethodImpl(InternalCall)]`), `NDirect` (P/Invoke), `EEImpl` (делегаты: `Invoke`), `Array` (`Get`/`Set`/`Address` для многомерных массивов), `Instantiated` (generic-методы и методы generic-типов), `ComInterop`, `Dynamic` (`DynamicMethod`, IL-стабы).
- Ключевые данные: `m_wSlotNumber`, `m_wFlags`, token RID, ссылка на chunk → MethodTable; **слот** для указателя на код (в vtable или отдельный «non-vtable slot»), опционально **native code slot**.
- **Precode** — маленький thunk, который стоит «перед» методом до/между компиляциями: `FixupPrecode` (по умолчанию), `StubPrecode`, `ThisPtrRetBufPrecode`.

## 2. Зачем это нужно

- Объясняет, **как работает ленивый JIT**: никто не компилирует метод, пока его не вызовут.
- Объясняет **tiered compilation**: Tier0 → счётчик вызовов → Tier1 (+ OSR для длинных циклов) и почему «первые N вызовов медленнее».
- Объясняет, что видят профайлеры и `dotnet-trace` (`MethodLoad`/`MethodJittingStarted` события несут `MethodID` = MD*).
- Production-кейс: CPU-всплеск JIT при старте/после деплоя, «медленные первые запросы» — это MD-уровневая история (JIT, R2R-код, tier-up в фоне).

## 3. Как работает под капотом

**Жизненный цикл вызова** (JIT-сценарий, .NET 8–11):
1. Тип загружен, MD создан; слот метода указывает на **precode** (temporary entry point).
2. Первый вызов: `call [slot]` → precode → `ThePreStub` → `MethodDesc::DoPrestub`:
   - если есть R2R-код в образе — использовать его (не JIT);
   - иначе JIT на **Tier0** (быстро, без оптимизаций; с instrumentation для Dynamic PGO, если включено);
   - записать адрес кода: в precode-target («патч» precode) и/или в слот.
3. **Call counting**: после ~30 вызовов (`TC_CallCountThreshold` по умолчанию 30) и задержки tiering (`TC_CallCountingDelayMs` ≈100 мс без новых Tier0-активностей ⚠️ значения по умолчанию сверь в docs/clr-configuration) метод ставится в очередь фоновой компиляции **Tier1** (с PGO-данными).
4. После Tier1 runtime бэкпатчит entry point (через precode или `MethodDescBackpatchInfo` — для слотов в vtable наследников), новые вызовы идут в оптимизированный код. Старый код продолжает исполняться в активных фреймах.
5. Методы с циклами на Tier0 используют **OSR** (On-Stack Replacement): переход из Tier0-фрейма в оптимизированную версию прямо посреди цикла.

**Stable entry point** — адрес, который можно «вшить» в вызывающий код: JIT при компиляции вызывающего метода обычно вызывает через **indirection cell** / precode, чтобы будущий tier-up стал виден без перекомпиляции вызывающего.

**Reflection**: `MethodInfo.Invoke` → MD → (с .NET 8) `MethodInvoker` генерирует IL-стаб для вызова, который кешируется → вызов через reflection стал в разы дешевле, чем в .NET Framework.

## 4. История и сравнение платформ

- **.NET Framework**: MD и precode есть; tiered compilation нет (только полная JIT-оптимизация или NGen-код).
- **.NET Core 2.1**: tiered compilation (opt-in), **.NET Core 3.0** — по умолчанию.
- **.NET 5–6**: OSR (x64/Arm64 в .NET 7 включён по умолчанию), Dynamic PGO opt-in.
- **.NET 8**: Dynamic PGO по умолчанию; новые `MethodInvoker`/`ConstructorInvoker`.
- **.NET 9–10**: улучшения R2R + tiering, меньше стабов ⚠️.
- **.NET 11**: tiering распространяется на runtime-async версии методов (у async-метода могут быть два варианта кода — «task-returning» и «async» — оба проходят Tier0 → Tier1); интерпретатор CoreCLR на iOS исполняет методы без JIT — MD указывает на интерпретируемый код ⚠️ детали реализации.
- **NativeAOT**: MD в runtime нет в том же виде — весь код скомпилирован заранее, вызовы прямые.

## 5. Пример C# / IL

```csharp
using System.Reflection;
using System.Runtime.CompilerServices;

MethodInfo mi = typeof(Calc).GetMethod(nameof(Calc.Add))!;
Console.WriteLine($"MethodDesc* = 0x{mi.MethodHandle.Value:X}");
Console.WriteLine($"Entry (before) = 0x{mi.MethodHandle.GetFunctionPointer():X}");

for (int i = 0; i < 10_000; i++) Calc.Add(i, 1);
Thread.Sleep(500);                          // дать фоновому Tier1 завершиться
for (int i = 0; i < 100; i++) Calc.Add(i, 1);

Console.WriteLine($"Entry (after)  = 0x{mi.MethodHandle.GetFunctionPointer():X}");
RuntimeHelpers.PrepareMethod(mi.MethodHandle); // форсирует JIT (без tier-up)

static class Calc { [MethodImpl(MethodImplOptions.NoInlining)] public static int Add(int a, int b) => a + b; }
```

```
DOTNET_JitStdOutFile=jit.txt DOTNET_JitDisasmSummary=1 dotnet run -c Release
# jit.txt:  JIT compiled Calc:Add(int,int):int [Tier0, IL size=4]
#           JIT compiled Calc:Add(int,int):int [Tier1, IL size=4]
```

Ожидаемое наблюдение: `GetFunctionPointer()` стабилен (stable entry point/precode), а `DOTNET_JitDisasmSummary` показывает две компиляции одного MD — Tier0 и Tier1. ⚠️ Если код уже есть в R2R-образе (например, для методов CoreLib) — увидишь `Tier1` после `ReadyToRun` без Tier0.

## 6. Схема

```mermaid
stateDiagram-v2
    [*] --> Precode: тип загружен, MD создан
    Precode --> PreStub: первый вызов
    PreStub --> R2R: есть код в R2R-образе
    PreStub --> Tier0: JIT без оптимизаций (+PGO instr.)
    R2R --> CallCounting
    Tier0 --> CallCounting: ~30 вызовов + delay
    Tier0 --> OSR: горячий цикл
    CallCounting --> Tier1: фоновый JIT с PGO
    OSR --> Tier1
    Tier1 --> [*]: бэкпатч entry point
```

## 7. Частые ошибки

- Benchmark без прогрева — меряешь Tier0 или JIT (BenchmarkDotNet это решает).
- Отключать tiering глобально (`TieredCompilation=false`) «для скорости» — растёт startup, теряется Dynamic PGO.
- Считать `PrepareMethod` эквивалентом прогрева — он компилирует, но не обязательно в Tier1.
- Ожидать, что `[MethodImpl(AggressiveOptimization)]` ускорит метод — он **отключает** tiering и PGO для метода, часто замедляя steady state.

## 8. Применение в проектах

- **ASP.NET Core:** `TieredPGO` (по умолчанию on), ReadyToRun для образа (`PublishReadyToRun`) и `TieredCompilation` — три ручки startup vs steady-state. Health-check «warm-up» запросы перед вводом инстанса в балансировщик уменьшают p99 первых минут.
- **Микросервисы:** в Kubernetes с CPU-limit фоновый Tier1 JIT конкурирует с запросами — после rollout виден всплеск латентности; смягчают R2R, warm-up и достаточный CPU request.
- **Umbraco:** первый запрос после рестарта (app pool / pod) медленный: JIT + построение кешей контента; ReadyToRun для Umbraco-сборок частично помогает ⚠️ размер образа растёт.

> [!tip] Архитектору
> Стратегия прогрева (R2R, warm-up endpoints, readiness probes, минимальный CPU) — архитектурная часть SLO для p99 после деплоя; её основа — жизненный цикл MethodDesc.

## 9. Практическое задание

1. Запусти пример с `DOTNET_JitStdOutFile` + `DOTNET_JitDisasmSummary=1`; найди Tier0 и Tier1 для `Calc.Add`.
2. Повтори с `DOTNET_TieredCompilation=0` и с `DOTNET_TieredPGO=0` — сравни список компиляций.
3. `dotnet-counters monitor -n App --counters System.Runtime` — счётчики `methods-jitted-count`, `time-in-jit`.
4. В дампе: `dumpmd <MD>` — увидишь `IsJitted`, `Current CodeAddr`, `Version History` (уровни tiering).
5. Свяжи с [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] и [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]].

## 10. Senior/Lead вопросы

- Что такое precode и зачем он нужен после того, как метод скомпилирован?
- Как runtime узнаёт, что метод «горячий», и что происходит с уже исполняющимся Tier0-кодом?
- Почему `AggressiveOptimization` может замедлить метод?
- Как R2R-код вписывается в tiering?

## 11. Официальные источники

- [BOTR — Method Descriptor](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/method-descriptor.md)
- [Tiered compilation design](https://github.com/dotnet/runtime/blob/main/docs/design/features/tiered-compilation.md)
- [Runtime configuration — compilation](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/compilation)
- [Performance Improvements in .NET 8 — Tiering/PGO](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]]
- [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]] · [[04 — JIT Compiler/Topics/on-stack-replacement|OSR]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
