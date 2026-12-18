---
title: "JIT improvements in .NET 6–11"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# JIT improvements in .NET 6–11

> [!summary] Коротко
> За шесть релизов JIT прошёл путь от «быстрого, но консервативного» к **профильно-управляемому компилятору с de-abstraction**: .NET 6 — PGO opt-in и OSR preview; .NET 7 — OSR по умолчанию, кроссплатформенный SIMD; .NET 8 — Dynamic PGO по умолчанию, AVX-512, if-conversion, physical promotion; .NET 9 — stack allocation боксов, IV-оптимизации циклов, AVX10.1/SVE; .NET 10 — массивы на стеке, devirtualization array interfaces, 3-opt layout, inlining с `try/finally`; .NET 11 — devirtualization generic virtual methods, новые BCE-паттерны, redundant branch elimination, поднятый ISA baseline, runtime-async в JIT. Эта заметка — карта, детали — в профильных темах. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

Сводка изменений кодогенерации CoreCLR (RyuJIT + связанный VM) по версиям, с акцентом на то, **что меняется для существующего кода без правок** (бесплатные ускорения при апгрейде) и **что меняет рекомендации** (идиомы, которые стали/перестали быть нужны).

Поддержка на 2026-12-18: .NET 10 — LTS (до ноября 2028), .NET 11 — STS (GA 2026-11-10, 2 года поддержки), .NET 8 и 9 — end of support (2026-11-10).

## 2. Зачем это нужно

- Обосновать апгрейд runtime бизнесу: «+X% throughput / −Y% аллокаций без изменения кода» — с ссылкой на конкретные механизмы.
- Не тащить устаревшие микрооптимизации (ручные `sealed`-хаки ради PGO, отказ от `foreach` по интерфейсу, `unsafe` ради BCE) и знать, какие **остались** полезными.
- Правильно интерпретировать бенчмарки «.NET 6 vs .NET 11»: изменилось не только качество кода, но и tiering/PGO по умолчанию, и baseline железа.

## 3. Как работает под капотом

### Таблица по версиям

| Версия | Tiering / PGO | Inlining / Devirt | Память / escape | Циклы / ветки / BCE | SIMD / ISA |
|---|---|---|---|---|---|
| **.NET 6** (LTS 2021) | Dynamic PGO opt-in; OSR preview | GDV по PGO | — | loop alignment | Arm64 улучшения |
| **.NET 7** (2022) | **OSR + QuickJitForLoops по умолчанию** (x64/Arm64) | delegate GDV; `ExtendedDefaultPolicy` | — | больше loop cloning | **кроссплатформенный `Vector128/256`** |
| **.NET 8** (LTS 2023) | **Dynamic PGO по умолчанию**; instrumentation только горячих методов | multi-guess GDV; PGO-inlining | **physical promotion** struct'ов | **if-conversion** (`cmov`/`csel`); static readonly → const | **AVX-512, `Vector512`** |
| **.NET 9** (2024) | cast profiling; profile synthesis | — | **stack allocation боксов** | **IV widening, strength reduction, down-counting**; Arm64 post-indexed | AVX10.1, **SVE (experimental)** |
| **.NET 10** (LTS 2025) | profile-aware inlining budget | **array interface devirt**; late devirt; return-type propagation; **inlining с `try/finally`** | **small arrays (value и ref) на стеке**, escape через struct fields, **делегаты**, conditional escape (enumerators) | **graph-based loop inversion**, **3-opt block layout** | AVX10.2 (off by default); Arm64 write barrier |
| **.NET 11** (STS 2026) | async-версии методов в tiering | **GVM devirt**, DIM на generic interfaces, `Activator.CreateInstance<T>()` exact type; inlining runtime-async в crossgen2 | — | **`i + cns < len`, `[^1]`, empty-span guard BCE**; redundant checked removal; **redundant branch/test elimination**; multi-constant pattern → branchless; `SELECT(c,k,k)` fold | **baseline x86-64-v2**, R2R target x86-64-v3 (Win/Linux); SVE2, AVX-VNNI-512, FP16 `Half`, `Vector*` lane APIs, лучшая SIMD cost model |

Дополнительно .NET 11 (What's new): constant folding `string.Equals` / `SequenceEqual` для констант (после inlining), `Math.BigMul` → один `mul`, saturating float→small int conversions, prolog больше не ограничен одной IG, JIT компилирует отдельную runtime-async версию task-returning метода, R2R-специализация `Comparer<T>.Default`/`EqualityComparer<T>.Default` (до 20× в операциях коллекций).

### Тренды, которые стоит понимать

1. **PGO как основа** (.NET 6→8): решения JIT больше не «статические» — зависят от трафика.
2. **De-abstraction** (.NET 9→11): цель — чтобы `IEnumerable<T>`, лямбды, боксы, generic virtual стоили как ручной код. Механика: devirt → inlining → escape analysis → promotion.
3. **Железо как параметр** (.NET 8→11): AVX-512/AVX10/SVE + повышение baseline; R2R-код теперь сильнее зависит от целевого CPU.
4. **Async в runtime** (.NET 11): JIT стал участником async-модели (suspension points, continuation reuse) — см. [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]].

## 4. История и сравнение платформ

- **До .NET 6:** .NET Core 2.0 — RyuJIT на всех платформах; 2.1 — `Span<T>` zero-cost; 3.0 — tiering по умолчанию, hardware intrinsics; 5 — Arm64 intrinsics, улучшения BCE/inlining.
- **.NET Framework 4.8.x** — заморожен: нет tiering, PGO, OSR, escape analysis, AVX-512. Типичный выигрыш миграции Framework → .NET 10/11 на CPU-bound коде — разы, а не проценты (⚠️ зависит от кода).
- **Native AOT:** получает все улучшения кодогенерации, **кроме** зависящих от PGO/tiering; взамен — whole-program devirtualization и отсутствие JIT при старте.
- **Mono (WASM/iOS):** собственная история; в .NET 11 CoreCLR-on-WASM прогоняет тесты библиотек — ⚠️ перспектива замены Mono.

## 5. Пример C# / IL

Один бенчмарк, показывающий накопленный эффект (multi-target):

```xml
<TargetFrameworks>net8.0;net9.0;net10.0;net11.0</TargetFrameworks>
```

```csharp
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Jobs;

[MemoryDiagnoser, DisassemblyDiagnoser(maxDepth: 2)]
[SimpleJob(RuntimeMoniker.Net80), SimpleJob(RuntimeMoniker.Net90), SimpleJob(RuntimeMoniker.Net10_0)] // + Net11 moniker ⚠️ имя в твоей версии BDN
public class Evolution
{
    int[] _data = Enumerable.Range(0, 1024).ToArray();

    [Benchmark] public int EnumerableSum() { int s = 0; foreach (var x in (IEnumerable<int>)_data) s += x; return s; }   // .NET 10: devirt + stack enumerator
    [Benchmark] public int LambdaSum() { int k = 1; Func<int,int> f = x => x + k; int s = 0; foreach (var x in _data) s += f(x); return s; } // .NET 10: Func на стеке
    [Benchmark] public bool BoxEquals() { object o = _data.Length; return o.Equals(1024); }   // .NET 9: box на стеке
    [Benchmark] public int Pairs() { int s = 0; var v = _data.AsSpan(); for (int i = 0; i + 1 < v.Length; i++) s += v[i] ^ v[i + 1]; return s; } // .NET 11: BCE
}
```

Ожидаемое: колонка `Allocated` по версиям падает до 0 для первых трёх (кроме closure в `LambdaSum`), время `EnumerableSum` в .NET 10+ приближается к циклу по массиву; `Pairs` в .NET 11 без bounds check внутри цикла.

## 6. Схема

```mermaid
timeline
    title RyuJIT 2021–2026
    .NET 6 : PGO opt-in : OSR preview : loop alignment
    .NET 7 : OSR default : Vector128/256 cross-platform : delegate GDV
    .NET 8 : Dynamic PGO default : AVX-512 : if-conversion : physical promotion
    .NET 9 : box stack alloc : IV opts : AVX10.1 + SVE
    .NET 10 : array devirt : stack arrays + delegates : 3-opt layout : try/finally inlining
    .NET 11 : GVM devirt : BCE i+cns : branch elimination : x86-64-v2 baseline : runtime-async JIT
```

## 7. Частые ошибки

- Сравнивать версии без фиксации CPU/ОС и без одинаковых настроек tiering/PGO.
- Приписывать .NET 11 улучшения, которые на деле пришли в .NET 8–10 (частая ошибка в докладах и статьях) — сверяйся с What's new конкретной версии.
- Считать, что апгрейд «бесплатен»: .NET 11 baseline отрезает старые x64 (до ~2013) и меняет R2R target → на CPU без AVX2 больше JIT при старте.
- Оставлять в коде устаревшие обходы (`AggressiveOptimization`, `TieredCompilation=false`) после апгрейда — они отключают PGO.
- Выбирать STS (.NET 11) для продукта с длинным циклом поддержки без плана апгрейда на .NET 12 (LTS) ⚠️ ожидается в ноябре 2027.

## 8. Применение в проектах

- **ASP.NET Core:** апгрейд .NET 8 → 10 (LTS) — основной путь для продуктов; .NET 11 — для сервисов, где нужен конкретный выигрыш (GVM devirt в MediatR-подобных pipeline, runtime async). Перед апгрейдом: baseline-бенчмарки горячих эндпойнтов + `alloc-rate`, `time-in-jit`, p99.
- **Микросервисы:** проверь железо узлов k8s/инстансов на `x86-64-v2` (практически все облачные — да) и наличие AVX2 для R2R-пути; multi-arch образы.
- **Umbraco:** Umbraco 17 — LTS на .NET 10 ⚠️ (проверь матрицу совместимости Umbraco перед планом); .NET 11 для Umbraco-проектов — только когда Umbraco официально поддерживает.

> [!tip] Архитектору
> Апгрейд runtime — самый дешёвый performance-проект в .NET. Формализуй его: LTS-стратегия по умолчанию, STS — по измеренной выгоде; набор регрессионных бенчмарков + production-метрик (alloc rate, p99, CPU per request) как acceptance criteria апгрейда.

## 9. Практическое задание

1. Запусти бенчмарк `Evolution` на всех доступных runtime; заполни таблицу «метод × версия × время × Allocated».
2. Для каждой строки найди в этой заметке механизм и ссылку на профильную тему; где эффект не совпал с ожиданием — сними asm и объясни.
3. Прочитай разделы JIT в «Performance Improvements in .NET 10» и (если опубликован) «.NET 11» Stephen Toub; выпиши 5 изменений, которых нет в таблице, и добавь их сюда.
4. Подготовь 1-страничное обоснование апгрейда твоего сервиса .NET 8 → 10 с ожидаемыми механизмами выигрыша.

## 10. Senior/Lead вопросы

- Какие три изменения 6–11 дали наибольший эффект «бесплатно» для типичного ASP.NET Core сервиса и почему?
- Что такое de-abstraction и какую цепочку оптимизаций она использует?
- Какие риски несёт апгрейд на .NET 11 с точки зрения железа и R2R?
- Как ты бы доказал бизнесу выгоду апгрейда до его выполнения?

## 11. Официальные источники

- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) (GA, обновлено 2026-12-10)
- [What's new in .NET 10 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime)
- [What's new in .NET 9 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)
- [Stephen Toub — Performance Improvements in .NET 6 / 7 / 8 / 9 / 10 / 11](https://devblogs.microsoft.com/dotnet/author/toub/)
- [.NET support policy](https://dotnet.microsoft.com/platform/support/policy/dotnet-core)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/bounds-check-elimination|BCE]]
- [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу по памяти назвать 2 ключевых изменения JIT для каждой версии 6–11.
- [ ] Запустил multi-runtime бенчмарк и объяснил каждое изменение.
- [ ] Составил обоснование апгрейда для реального сервиса.
- [ ] Знаю hardware-риски .NET 11.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
