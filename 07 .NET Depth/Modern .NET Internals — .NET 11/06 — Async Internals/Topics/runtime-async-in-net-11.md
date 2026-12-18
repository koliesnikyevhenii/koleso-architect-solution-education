---
title: "Runtime Async in .NET 11"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Runtime Async in .NET 11

> [!summary] Коротко
> **Runtime Async** переносит реализацию `async/await` из компилятора (state machine + builder) в **CLR и JIT**: Roslyn помечает метод флагом `async` в metadata и вызывает `AsyncHelpers.Await(...)`, а JIT сам генерирует suspension/resumption и сохраняет живые locals в runtime-continuation. В **.NET 11 (GA 2026-11-10, STS)** фича имеет статус **preview**: BCL .NET 11 уже собрана с Runtime Async, а для **своего** кода — opt-in через `<Features>runtime-async=on</Features>`. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

> [!warning] Статус проверен 2026-12-18
> Learn-страница «Runtime async» (обновлена 2026-12-10) по-прежнему называет фичу **preview** в .NET 11; анонс .NET 11 советует протестировать зависимости и диагностику перед включением. Сторонние статьи пишут «GA с 2026-11-10» — это GA **.NET 11**, а не фичи. Перепроверяй на каждом servicing-релизе и при выходе .NET 12 previews.

## 1. Что это такое

### Подтверждённое состояние (базовый абзац, 2026-12-13)

На 2026-12-13 официальные Learn docs и .NET 11 notes обозначают Runtime Async как **preview**. Для приложения, target'ящего `net11.0`, opt-in: `<Features>runtime-async=on</Features>`. Документация сейчас говорит, что `<EnablePreviewFeatures>true</EnablePreviewFeatures>` для этого opt-in не нужен; project opt-out — `<UseRuntimeAsync>false</UseRuntimeAsync>`. Старые переменные среды `DOTNET_RuntimeAsync` и `UNSUPPORTED_RuntimeAsync` удалены.

Компилятор формирует более компактный suspension-aware IL contract, а runtime/JIT генерируют управление продолжением и сохранением живого состояния. Runtime Async может устранять промежуточные task/state-machine edges в подходящих цепочках. Главный публично описанный эффект для диагностики — более прямой **live stack trace**; exception stack traces уже имели async cleanup.

Preview feature не имеет общего обещания ускорения. Проверяй конкретные dependencies, debugger/profiler, NativeAOT/R2R, `AsyncLocal<T>`/`ExecutionContext`, cancellation и error paths на точной preview-сборке. См. [[06 — Async Internals/00 — Async Internals]].

Повторная проверка 2026-12-18 (Learn, обновлено 2026-12-10): всё перечисленное актуально; плюс официально заявлены поддержка **Native AOT и ReadyToRun** (crossgen2), снятие ограничений на inlining runtime-async методов при R2R, bridging-thunks для covariant `Task<T>`/`Task` overrides.

## 2. Зачем это нужно

- **Производительность async-heavy цепочек:** при `await` прямого вызова (`call M(); call AsyncHelpers.Await`) runtime может не создавать промежуточный `Task` между двумя runtime-async методами; продолжение аллоцируется только при реальной suspension и (по Learn) переиспользуется между точками await.
- **Размер кода:** нет сгенерированных struct'ов, интерфейсов, `MoveNext` — меньше metadata и бинарей (важно для Native AOT).
- **Диагностика:** чистые **live** стеки в профайлерах/отладчике без `AsyncMethodBuilderCore.Start` фреймов; breakpoints и stepping без state-machine remapping.
- **Tiered compilation/PGO:** runtime-async методы участвуют в tiering напрямую; JIT распознаёт `Task.FromResult`/`Task.CompletedTask` как intrinsics.

## 3. Как работает под капотом

По спецификации `docs/design/specs/runtime-async.md` (dotnet/runtime):
- Метод помечается `[MethodImpl(MethodImplOptions.Async)]`, флаг **`0x2000`** в MethodImplAttributes (в IL — ключевое слово `async`). Только для методов с IL-телом, возвращающих `Task`, `ValueTask`, `Task<T>`, `ValueTask<T>`; несовместим с `Synchronized`, byref/ref-like return, vararg.
- `await` компилируется в вызов `System.Runtime.CompilerServices.AsyncHelpers.Await(task)` (перегрузки для Task/ValueTask и их `Configured…` вариантов) или `AwaitAwaiter`/`UnsafeAwaitAwaiter<TAwaiter>` для произвольных awaiter'ов. Эти helper'ы легальны только внутри async-методов.
- В IL тело выглядит почти как синхронное: для `Task<T>` на стеке оставляется само значение `T`, а не Task.
- **JIT** превращает каждую точку await в suspension point: если ожидаемое не завершено — сохраняет **живые** locals в continuation-объект (heap), связывает его в цепочку и возвращает управление вызывающему; при завершении runtime восстанавливает фрейм и продолжает. Если завершено — fast path без сохранения.
- **Ограничения спецификации:** byref-locals и ref struct / pinned locals **не переживают** suspension point (после него читаются как default/null — компилятор C# запрещает такие конструкции); точки await запрещены внутри `catch`/`filter`/`finally`/`fault` на уровне IL (Roslyn переписывает C#-код с `await` в catch/finally); временно запрещены `tail.` и `localloc`.
- **Граница с обычным миром:** вызывающий, не знающий runtime async, получает обычный `Task` — runtime генерирует thunk-варианты ⚠️ (детали в спецификации описаны кратко; смотри «Performance Improvements in .NET 11»).
- **ExecutionContext:** runtime может опускать capture/restore, если продолжение не зависит от изменений EC (Learn).

## 4. История и сравнение платформ

- **2023–2024:** эксперимент «green threads» в .NET отклонён; выбрано направление «async в runtime» (runtime-async V1 → V2 прототипы, env `DOTNET_RuntimeAsync`).
- **.NET 10:** прототипы/инфраструктура в runtime, не для пользователей ⚠️.
- **.NET 11 Preview 1–7, RC:** фича доступна как preview; BCL собрана с ней; env-переключатели удалены в пользу MSBuild.
- **.NET 11 GA (2026-11-10):** фича остаётся **preview**, opt-in для своего кода.
- **.NET Framework / Mono:** не поддерживается.
- **Ожидание (не факт):** default-on в одной из следующих версий — ⚠️ не планируй по этому предположению.

## 5. Пример C# / IL

```xml
<PropertyGroup>
  <TargetFramework>net11.0</TargetFramework>
  <Features>runtime-async=on</Features>          <!-- opt-in для этого проекта -->
  <!-- <UseRuntimeAsync>false</UseRuntimeAsync>    opt-out -->
</PropertyGroup>
```

```csharp
static async Task<int> OuterAsync() => await MiddleAsync() + 1;
static async Task<int> MiddleAsync() => await InnerAsync() * 2;
static async Task<int> InnerAsync()
{
    await Task.Delay(10);
    Console.WriteLine(new System.Diagnostics.StackTrace());   // live stack
    return 1;
}
```

IL-форма с runtime async (упрощённо, ⚠️ точный вывод смотри в ILSpy/ildasm для своего SDK):

```
.method static class Task`1<int32> MiddleAsync() cil managed async
{
    call  class Task`1<int32> Program::InnerAsync()
    call  !!0 AsyncHelpers::Await<int32>(class Task`1<!!0>)
    ldc.i4.2
    mul
    ret
}
```

Наблюдение: без флага `StackTrace` содержит фреймы `AsyncMethodBuilderCore.Start`; с флагом — только `InnerAsync`/`MiddleAsync`/`OuterAsync` (при условии синхронного пути до точки печати). ⚠️ Проверено в лабе 12 на SDK 11.0.101: **после реальной suspension** (`Task.Yield`) ни традиционная, ни runtime-async сборка не показывает вызывающие методы — в live-стеке только текущий метод и фреймы ThreadPool. Логическая цепочка видна в exception stack traces и в отладчике, но не в `new StackTrace()` после продолжения.

## 6. Схема

```mermaid
flowchart TD
    A["C# async method"] --> B{"runtime-async=on?"}
    B -->|no| C["Roslyn: state machine struct + builder + MoveNext"]
    B -->|yes| D["Roslyn: IL flag async 0x2000 + AsyncHelpers.Await calls"]
    D --> E["JIT: suspension points"]
    E --> F{"awaited completed?"}
    F -->|yes| G["fast path, no heap"]
    F -->|no| H["save live locals to runtime continuation, return"]
    H --> I["completion: runtime restores frame, resumes"]
    D --> J["Task boundary for non-runtime-async callers"]
```

## 7. Частые ошибки

- Считать фичу GA и включать её по умолчанию во всех сервисах — это preview.
- Использовать удалённые env `DOTNET_RuntimeAsync`/`UNSUPPORTED_RuntimeAsync` — не работают в .NET 11.
- Ожидать ускорения в любом коде: выигрыш в глубоких async-цепочках; код, где Task пересекает границу (WhenAll, хранение Task), выигрывает меньше.
- Сравнивать Debug-сборку с Release или разные SDK.
- Не проверить инструменты: профилировщики/APM-агенты (Datadog, Application Insights, dotTrace), анализаторы и IL-weaver'ы (Fody, PostSharp/Metalama), которые полагаются на `IAsyncStateMachine`/`[AsyncStateMachine]`.
- Забыть, что BCL .NET 11 **уже** собрана с Runtime Async — изменения в стеках/поведении библиотек ты видишь даже без opt-in.

## 8. Применение в проектах

- **ASP.NET Core:** кандидат на эксперимент — сервис с глубокими цепочками `controller → service → repository → client`. Включай в отдельной ветке, гоняй нагрузочный тест (bombardier/k6) + `dotnet-counters` (alloc rate, CPU), сравни p50/p99.
- **Микросервисы:** включать **по сервису**, а не глобально в `Directory.Build.props`; держать возможность отката флагом `UseRuntimeAsync=false`; проверить APM-агент и OpenTelemetry (Activity flow).
- **Umbraco:** Umbraco 17 таргетирует .NET 10 (LTS) ⚠️ — Runtime Async применим только если проект переходит на `net11.0` (STS). Для LTS-проектов клиента — не включать; для внутренних сервисов на .NET 11 — пилот.

> [!tip] Архитектору
> Это решение уровня ADR: «пилотируем Runtime Async на сервисе X, критерии успеха — alloc rate −N%, p99 без регрессий, APM/отладчик работают, план отката — `UseRuntimeAsync=false`». Не включать на LTS-критичных клиентских проектах, пока фича preview.

## 9. Практическое задание

1. Лаба [[11 — Practical Labs/12--traditional-async-vs-runtime-async]]: один проект, две конфигурации (с флагом и без), BenchmarkDotNet `[MemoryDiagnoser]` на цепочке из 5 async-методов с `Task.Yield()` на дне.
2. ILSpy/`ildasm`: найди `cil managed async` и вызовы `AsyncHelpers.Await`; убедись, что типа `<MiddleAsync>d__N` нет.
3. Напечатай `new StackTrace()` в обоих режимах; сохрани вывод.
4. `dotnet-trace collect (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` на нагрузке — сравни глубину стеков в PerfView/Speedscope.

## 10. Senior/Lead вопросы

- Что именно перестаёт генерировать Roslyn и что начинает делать JIT?
- Почему byref/ref struct не могут пережить suspension point?
- Какие инструменты в твоём стеке могут сломаться и как это проверить до включения?
- По каким метрикам ты примешь решение о включении в production?

## 11. Официальные источники

- [Runtime async — C# (Learn, обновлено 2026-12-10)](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Runtime async spec — dotnet/runtime](https://github.com/dotnet/runtime/blob/main/docs/design/specs/runtime-async.md)
- [Announcing .NET 11](https://devblogs.microsoft.com/dotnet/announcing-dotnet-11/)
- [Performance Improvements in .NET 11](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler vs Runtime Async]] · [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]] · [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
