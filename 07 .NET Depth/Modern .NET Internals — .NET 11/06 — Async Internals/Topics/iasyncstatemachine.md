---
title: "IAsyncStateMachine"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# IAsyncStateMachine

> [!summary] Коротко
> `IAsyncStateMachine` — интерфейс из двух методов (`MoveNext`, `SetStateMachine`), который Roslyn реализует для каждого `async`-метода. Сгенерированный тип хранит **состояние**, **builder**, **параметры**, **hoisted locals**, живущие через `await`, и **поля awaiter'ов**. В Release это `struct`, который «переезжает» в heap только при первой реальной suspension. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

```csharp
public interface IAsyncStateMachine
{
    void MoveNext();
    void SetStateMachine(IAsyncStateMachine stateMachine);   // legacy, в .NET Core фактически no-op
}
```

Для `async Task<int> FooAsync(...)` Roslyn генерирует вложенный тип `<FooAsync>d__N` (имя — деталь компилятора), атрибут `[AsyncStateMachine(typeof(<FooAsync>d__N))]` на исходном методе и «stub» с телом: инициализировать struct → `builder.Start(ref sm)` → `return builder.Task`.

## 2. Зачем это нужно

- Читать декомпилированный код, дампы и профили: имена `<FooAsync>d__12`, `<>1__state`, `<>u__1` встречаются в `dumpheap`, в allocation-профилях и в старых стектрейсах.
- Понимать, **какие locals становятся полями** — от этого зависят размер box'а, удержание объектов (memory leak через hoisted local) и стоимость каждой suspension.
- Отличать compiler-generated модель от Runtime Async (.NET 11), где такого типа нет.

## 3. Как работает под капотом

### Механика (базовый абзац)

Roslyn lowering реализует интерфейс `MoveNext()` / `SetStateMachine(...)`. В Release state machine обычно начинает как struct; `AsyncTaskMethodBuilder.Start` вызывает её синхронно до первого незавершённого await. Если awaiter уже completed, выполняется fast path без регистрации continuation. Если нет — state, awaiter и все locals, нужные после точки suspension, сохраняются; builder регистрирует продолжение.

```csharp
static async Task<int> ReadAsync(Stream s) { byte[] b = new byte[32]; return await s.ReadAsync(b); }
```

Проверь реальный lowering своего SDK в SharpLab и ILSpy: состояние и поля не являются фиксированным контрактом; Debug и Release различаются.

```mermaid
stateDiagram-v2
    [*] --> Running
    Running --> Suspended: awaiter.IsCompleted == false
    Running --> Completed: synchronous fast path
    Suspended --> Running: continuation calls MoveNext
    Running --> Completed: GetResult / SetResult
    Running --> Faulted: exception / SetException
```

**Senior prompt:** какие значения должны пережить suspension и как проверить, что конкретная локальная переменная стала полем state machine?

### Анатомия сгенерированного типа (Release, Roslyn 4.x–5.x ⚠️ имена)

| Поле | Смысл |
|---|---|
| `<>1__state` (`int`) | `-1` — выполняется/старт, `0..N-1` — приостановлен на await #N, `-2` — завершён |
| `<>t__builder` | `AsyncTaskMethodBuilder<T>` / `AsyncValueTaskMethodBuilder<T>` / `AsyncVoidMethodBuilder` |
| параметры | копии аргументов (`s`, `this` как `<>4__this`) |
| `<b>5__2` | hoisted local, **только если** живёт через await |
| `<>s__3` | spilled временные значения выражения, прерванного await (`x + await y`) |
| `<>u__1` | поле awaiter'а; одно поле на **тип** awaiter'а, переиспользуется разными await'ами |

**Boxing при suspension:** `AwaitUnsafeOnCompleted(ref awaiter, ref stateMachine)` в первый раз вызывает `GetStateMachineBox` → копирует struct в `AsyncStateMachineBox<TStateMachine>` (класс, наследник `Task<T>`). Все дальнейшие `MoveNext` работают с копией в box'е. Отсюда правило: **struct state machine не аллоцирует, пока метод не приостановится**.

**Debug:** state machine — `class` (для Edit and Continue и отладчика), и в поля поднимаются **все** locals (чтобы их было видно в watch). Поэтому Debug-сборка аллоцирует всегда и сравнивать производительность в Debug бессмысленно.

## 4. История и сравнение платформ

- **C# 5 / .NET 4.5:** struct state machine + отдельный boxed object + `MoveNextRunner` + `Action`.
- **.NET Core 2.1:** `AsyncStateMachineBox` объединяет box и Task — одна аллокация.
- **Roslyn (разные версии):** меньше hoisting'а (анализ liveness), переиспользование awaiter-полей, Debug→class.
- **.NET 11 Runtime Async (preview, opt-in):** при `<Features>runtime-async=on</Features>` Roslyn **не генерирует** `IAsyncStateMachine` для метода — состояние сохраняет runtime/JIT. BCL .NET 11 уже собрана так.

## 5. Пример C# / IL

```csharp
static async Task<int> SumAsync(Stream s)
{
    var buf = new byte[16];          // живёт через await -> поле <buf>5__2
    int before = 1;                  // не нужен после await -> остаётся local внутри MoveNext
    Console.WriteLine(before);
    int n = await s.ReadAsync(buf);  // <>u__1 : ValueTaskAwaiter<int>
    return n + buf[0];
}
```

В SharpLab (Release) ищи: `.class nested private auto ansi sealed beforefieldinit '<SumAsync>d__0' extends [System.Runtime]System.ValueType implements IAsyncStateMachine`. В Debug — `extends System.Object`, и `before` становится полем.

## 6. Схема

```mermaid
flowchart LR
    A["Stub: SumAsync"] --> B["struct d__0 on stack"]
    B --> C["builder.Start(ref sm)"]
    C --> D["MoveNext: sync part"]
    D -->|"await completed"| E["SetResult, no heap"]
    D -->|"await pending"| F["GetStateMachineBox: copy struct to heap box"]
    F --> G["box = Task + state machine"]
    G -->|"resume"| H["box.MoveNext"]
```

## 7. Частые ошибки

- Мерить аллокации async в Debug.
- Держать большой объект в local, живущем через await (например, весь `byte[]` или `DbContext`), — он удерживается box'ом до конца метода; при «вечных» операциях это утечка.
- Ожидать, что имена `<X>d__N` стабильны между сборками — нет, не используй их в рефлексии.
- Реализовывать `IAsyncStateMachine` вручную для production — только для обучения (см. разбор в гиде главы).

## 8. Применение в проектах

- **ASP.NET Core:** в профиле аллокаций (PerfView/dotnet-trace `gc-verbose`) топ-тип `AsyncStateMachineBox<...<HandleAsync>d__5>` показывает, какой endpoint/middleware чаще всего реально приостанавливается.
- **Микросервисы:** long-polling/streaming handlers держат box всё время ожидания — считай память на соединение (размер box'а × concurrent connections).
- **Umbraco:** в dump'е ищи box'ы notification handlers и background tasks, которые не завершаются.

> [!tip] Архитектору
> Размер state machine = память на каждую одновременно висящую операцию. Для систем с 10⁵ соединений (SignalR, long polling) это прямой вклад в capacity planning.

## 9. Практическое задание

1. SharpLab: метод выше в Release и Debug, найди поля и `switch` по `<>1__state`.
2. `dotnet-dump analyze` под нагрузкой: `dumpheap -stat | findstr StateMachineBox`, затем `dumpobj` на один box — увидишь поля state machine.
3. Добавь `<Features>runtime-async=on</Features>` (.NET 11) и проверь в ILSpy, что тип `d__0` исчез.

## 10. Senior/Lead вопросы

- Почему Release использует struct, а Debug — class?
- Какие условия заставляют local стать полем?
- Что именно копируется при боксинге и почему это безопасно (ссылка `ref this` после копии)?

## 11. Официальные источники

- [IAsyncStateMachine](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.iasyncstatemachine)
- [Stephen Toub — How Async/Await Really Works](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)
- [Roslyn source: AsyncRewriter / AsyncMethodToStateMachineRewriter](https://github.com/dotnet/roslyn)
- [Source: AsyncTaskMethodBuilderT.cs — GetStateMachineBox](https://source.dot.net/)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/movenext|MoveNext]] · [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]] · [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler vs Runtime Async]]
- Лаба: [[11 — Practical Labs/11--manual-async-state-machine]] · [[11 — Practical Labs/01--decompile-c-to-il]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
