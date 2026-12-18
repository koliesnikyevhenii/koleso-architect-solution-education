---
title: "Compiler-generated Async vs Runtime Async"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Compiler-generated Async vs Runtime Async

> [!summary] Коротко
> Одна и та же C#-семантика `async/await`, две стратегии реализации. **Compiler-generated** (C# 5 → сегодня, default): Roslyn строит struct state machine, builder, `MoveNext`, поля для hoisted locals. **Runtime Async** (.NET 11, preview, opt-in): Roslyn выдаёт метод с флагом `async` и вызовами `AsyncHelpers.Await`, а JIT/VM реализуют suspension. Сравнивать их нужно по аллокациям, CPU, размеру кода, диагностике и совместимости инструментов — на одной сборке, в Release. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

### Модели (базовый абзац)

| Традиционная | Runtime Async preview |
|---|---|
| Roslyn генерирует тип state machine и `MoveNext`/builder calls | Compiler выдаёт suspension-aware IL/metadata; VM/JIT реализуют suspension/runtime state |
| Async locals/awaiter переходят в поля, когда нужны после await | Runtime выбирает сохраняемое состояние по runtime/JIT liveness |
| Применяется по умолчанию в обычных проектах | .NET 11 opt-in через `<Features>runtime-async=on</Features>` |
| Известная диагностика и широкая совместимость | Preview: проверить инструменты, dependencies и edge cases |

Обе модели сохраняют C#-поведение на уровне языка; различается lowering/execution strategy. Смешанные границы поддерживаются adapters/thunks, но конкретную цепочку проверяй на актуальном preview. Не сравнивай одну модель в Debug, другую в Release.

```mermaid
flowchart LR
    A["async C#"] --> B["Roslyn state machine"] --> C["Builder / awaiter"]
    A --> D["Runtime Async IL contract"] --> E["CLR / JIT continuation"]
```

**Лабораторная:** [[11 — Practical Labs/12--traditional-async-vs-runtime-async]].

## 2. Зачем это нужно

Архитектору нужно уметь ответить: «Что изменится, если включить Runtime Async в сервисе X?» — по пяти осям: (1) аллокации на suspension, (2) CPU на await-цепочку, (3) размер сборки/AOT-бинаря, (4) что видят профайлер/отладчик/APM, (5) какие библиотеки и инструменты зависят от артефактов state machine (`[AsyncStateMachine]`, `IAsyncStateMachine`, имена `d__N`).

## 3. Как работает под капотом

Детальное сравнение (⚠️ — характеристики runtime async по Learn/spec, количественные эффекты проверяй сам):

| Ось | Compiler-generated | Runtime Async (.NET 11 preview) |
|---|---|---|
| Артефакты в сборке | вложенный тип `<M>d__N`, `[AsyncStateMachine]`, stub-метод | метод с `MethodImplOptions.Async (0x2000)`, без доп. типов |
| Await | `GetAwaiter`/`IsCompleted`/`AwaitUnsafeOnCompleted` в `MoveNext` | `call AsyncHelpers.Await(task)` → JIT suspension point |
| Сохранение состояния | поля struct'а; box `AsyncStateMachineBox` при первой suspension | runtime continuation-объект только с живыми locals, переиспользуется ⚠️ |
| Промежуточные Task | каждый async-вызов возвращает Task (box) | между runtime-async методами Task может не материализоваться |
| Синхронный путь | 0 аллокаций при кешируемом результате | 0 аллокаций, `Task.FromResult`/`CompletedTask` как JIT-intrinsics |
| EC flow | capture при suspension, restore в `MoveNext` | может опускаться, если не нужен (Learn) |
| Live stack | фреймы `MoveNext`, `AsyncMethodBuilderCore.Start` | только логические методы |
| Ограничения | byref/ref struct через await запрещены C# | то же + IL-ограничения (нет await в handler-блоках на IL-уровне, временно нет `tail.`/`localloc`) |
| AOT/R2R | полностью | заявлено полностью (Native AOT, crossgen2) |
| Инструменты | зрелые | APM/weaver'ы/анализаторы — проверять |

Смешанный код: библиотека, собранная традиционно, и приложение с runtime async (или наоборот) взаимодействуют через `Task` — граница прозрачна для C#.

## 4. История и сравнение платформ

- **C# 5 (2012) → C# 14:** compiler-generated модель с постоянными оптимизациями (struct SM, box = Task, pooling builders).
- **.NET 11 (2026):** Runtime Async как preview; BCL собрана с ним, поэтому даже «традиционное» приложение на .NET 11 вызывает runtime-async код фреймворка.
- **Другие платформы для сравнения:** Java 21 virtual threads (stackful, без раскраски функций) vs .NET (stackless, `Task` в сигнатуре); Rust async (compiler state machines, zero-cost, без runtime-кучи по умолчанию); Go goroutines (stackful). Runtime Async остаётся **stackless** с раскраской функций — меняется только место реализации.

## 5. Пример C# / IL

```csharp
// Бенчмарк для сравнения моделей: один код, две сборки
[MemoryDiagnoser]
public class AsyncChain
{
    [Benchmark] public Task<int> Depth5() => L1();
    static async Task<int> L1() => await L2() + 1;
    static async Task<int> L2() => await L3() + 1;
    static async Task<int> L3() => await L4() + 1;
    static async Task<int> L4() => await L5() + 1;
    static async Task<int> L5() { await Task.Yield(); return 0; }
}
```

```xml
<!-- Benchmarks.Traditional.csproj -->  <TargetFramework>net11.0</TargetFramework>
<!-- Benchmarks.RuntimeAsync.csproj -->  <TargetFramework>net11.0</TargetFramework><Features>runtime-async=on</Features>
```

Наблюдение для записи: `Allocated` и `Mean` для Depth5 в обеих сборках; ожидание — меньше аллокаций с runtime async при реальной suspension (⚠️ величину не обещаем, измерь). Также сравни размер DLL (`dir bin/Release`).

## 6. Схема

```mermaid
flowchart TB
    subgraph T["Compiler-generated"]
        T1["L1 box"] --> T2["L2 box"] --> T3["L3 box"] --> T4["L4 box"] --> T5["L5 box + Yield"]
    end
    subgraph R["Runtime Async"]
        R1["L1..L5 frames on stack"] --> R2["suspension at Yield"]
        R2 --> R3["runtime continuations: live locals only"]
        R3 --> R4["Task materialized at boundary to caller"]
    end
```

## 7. Частые ошибки

- Сравнивать Debug vs Release или разные версии SDK.
- Считать, что Runtime Async меняет семантику (контекст, исключения, отмена) — по дизайну не должен; если видишь различие — это баг/ограничение preview, фиксируй и репорти.
- Забыть про инструменты, читающие `[AsyncStateMachine]` (например, логгеры, «демистификаторы» стеков, Fody/Metalama-аспекты, некоторые mocking/coverage-инструменты ⚠️).
- Делать вывод по микробенчмарку без нагрузочного теста реального сервиса.

## 8. Применение в проектах

- **ASP.NET Core:** пилот на одном сервисе с глубокими цепочками; метрики — alloc rate, GC count/pause, CPU per request, p99.
- **Микросервисы:** матрица совместимости: APM-агент, OpenTelemetry, профайлер, coverage (coverlet), AOT-сборка. Решение — по сервису.
- **Umbraco:** проекты на LTS (.NET 10) — традиционная модель; эксперименты — только во внутренних .NET 11 сервисах вокруг CMS.

> [!tip] Архитектору
> Фиксируй выбор модели в ADR с матрицей совместимости и планом отката. Это не «бесплатный флаг» — это смена execution model под всеми инструментами наблюдаемости.

## 9. Практическое задание

1. Лаба [[11 — Practical Labs/12--traditional-async-vs-runtime-async]] с бенчмарком выше; таблица Mean/Allocated/DLL size.
2. ILSpy: сравни обе сборки — наличие `<L1>d__1` и `[AsyncStateMachine]`.
3. Сними `dotnet-trace collect (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` для обоих вариантов под нагрузкой и сравни стеки в Speedscope.
4. Проверь свой APM/профайлер на runtime-async сборке; запиши результат.

## 10. Senior/Lead вопросы

- Какие оси сравнения важны для твоего сервиса и почему?
- Чем stackless Runtime Async отличается от stackful virtual threads Java?
- Как убедиться, что смешанная граница (библиотека традиционная, приложение runtime-async) не меняет поведение?

## 11. Официальные источники

- [Runtime async — C#](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [Runtime async spec](https://github.com/dotnet/runtime/blob/main/docs/design/specs/runtime-async.md)
- [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Stephen Toub — How Async/Await Really Works](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]] · [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/async-performance|Async Performance]]
- BenchmarkDotNet на практике: [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Мета 04 — BenchmarkDotNet]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
