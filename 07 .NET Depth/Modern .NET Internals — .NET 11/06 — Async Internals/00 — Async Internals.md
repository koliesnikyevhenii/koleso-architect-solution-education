---
title: "Async Internals"
status: not-started
difficulty: senior
estimated_hours: 25
week: 6
tags: [dotnet-internals, async-internals]
last_reviewed: null
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 6. Async Internals

> [!summary] Фокус недели
> Связать язык C# с конкретными механизмами runtime, научиться отделять гарантии API от implementation details и закрепить знание лабораторной работой.

## Результат недели

К концу недели объясни архитектуру раздела без конспекта, покажи код/trace, назови trade-offs в ASP.NET Core и ответь на вопросы Senior/Lead.

> [!warning] Уровень утверждений
> `await` не создаёт поток сам по себе. Он регистрирует продолжение, если awaitable не завершён; конкретная реализация зависит от awaiter и runtime.

## Учебные темы

- [ ] [[06 — Async Internals/Topics/history-of-asynchronous-programming-in-net|History of Asynchronous Programming in .NET]]
- [ ] [[06 — Async Internals/Topics/apm--begin-end|APM — Begin/End]]
- [ ] [[06 — Async Internals/Topics/eap|EAP]]
- [ ] [[06 — Async Internals/Topics/tpl|TPL]]
- [ ] [[06 — Async Internals/Topics/continuewith|ContinueWith]]
- [ ] [[06 — Async Internals/Topics/task-internals|Task Internals]]
- [ ] [[06 — Async Internals/Topics/valuetask-internals|ValueTask Internals]]
- [ ] [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]]
- [ ] [[06 — Async Internals/Topics/asynctaskmethodbuilder|AsyncTaskMethodBuilder]]
- [ ] [[06 — Async Internals/Topics/movenext|MoveNext]]
- [ ] [[06 — Async Internals/Topics/awaiter-pattern|Awaiter Pattern]]
- [ ] [[06 — Async Internals/Topics/continuations|Continuations]]
- [ ] [[06 — Async Internals/Topics/configureawait|ConfigureAwait]]
- [ ] [[06 — Async Internals/Topics/asynclocal-t|AsyncLocal<T>]]
- [ ] [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]]
- [ ] [[06 — Async Internals/Topics/cancellationtoken|CancellationToken]]
- [ ] [[06 — Async Internals/Topics/iasyncenumerable-t|IAsyncEnumerable<T>]]
- [ ] [[06 — Async Internals/Topics/i-o-completion|I/O Completion]]
- [ ] [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]]
- [ ] [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler-generated Async vs Runtime Async]]
- [ ] [[06 — Async Internals/Topics/async-performance|Async Performance]]
- [ ] [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]]

## Модель раздела

```mermaid
flowchart LR
    A["C# / API"] --> B["Runtime contract"]
    B --> C["CoreCLR implementation"]
    C --> D["Observable behavior"]
```

| Угол анализа | Что записать |
|---|---|
| Контракт | Что гарантирует язык/API и что нет |
| Реализация | Где это находится в CoreCLR, библиотеке или JIT |
| Наблюдение | Как проверить: IL, disassembly, counter, trace, dump |
| Production | Какую метрику и симптом искать в ASP.NET Core/Umbraco |

## Практика

Выбери задания из [[11 — Practical Labs/00 — Practical Labs]]; фиксируй версии SDK, runtime, ОС, архитектуру CPU, конфигурацию и команду запуска. Не превращай один замер в универсальное утверждение.

## Ошибки и анти-паттерны

- Принимать деталь CoreCLR за гарантию C#.
- Объяснять performance без контролируемого эксперимента.
- Переносить вывод между .NET Framework, разными версиями .NET и архитектурами CPU без проверки.
- Оптимизировать до определения горячего пути.

## Применение

- **ASP.NET Core:** анализировать allocations, latency, ThreadPool/GC и цену middleware в реальном профиле.
- **Микросервисы:** учитывать startup, контейнерные лимиты, throughput, tail latency и ресурсную изоляцию.
- **Umbraco:** оценивать стоимость request pipeline, кеширования, сериализации, поисковых индексов и background jobs без предположения, что CMS сама является узким местом.

## Вопросы Senior/Lead

- Как проверить это утверждение в конкретном runtime и что будет опровергающим результатом?
- Где граница между публичным контрактом и implementation detail?
- Какое production-измерение подтвердит, что механизм влияет на пользовательскую задержку?

## Источники

- [runtime](https://github.com/dotnet/runtime)
- [roslyn](https://github.com/dotnet/roslyn)
- [designs](https://github.com/dotnet/designs)
- [learn](https://learn.microsoft.com/ru-ru/dotnet/)
- [toub](https://devblogs.microsoft.com/dotnet/author/toub/)

## Связанные заметки

- [[00 — Dashboard]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторную и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET.
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.


## Глубокий разбор: обычный `async/await` → State Machine

Исходный код:

```csharp
static async Task<int> ReadLengthAsync(Stream stream, CancellationToken ct)
{
    byte[] buffer = new byte[4096];
    int count = await stream.ReadAsync(buffer.AsMemory(), ct).ConfigureAwait(false);
    return count;
}
```

Упрощённый lowering в Release (точные поля/код зависят от версии Roslyn, Debug/Release и awaiter):

```csharp
[AsyncStateMachine(typeof(ReadLengthAsyncStateMachine))]
static Task<int> ReadLengthAsync(Stream stream, CancellationToken ct)
{
    var sm = new ReadLengthAsyncStateMachine {
        State = -1,
        Builder = AsyncTaskMethodBuilder<int>.Create(),
        Stream = stream,
        CancellationToken = ct
    };
    sm.Builder.Start(ref sm);
    return sm.Builder.Task;
}

struct ReadLengthAsyncStateMachine : IAsyncStateMachine
{
    public int State; // -1 running, 0 suspended at first await, -2 completed
    public AsyncTaskMethodBuilder<int> Builder;
    public Stream Stream;
    public CancellationToken CancellationToken;
    private byte[]? _buffer;
    private ValueTaskAwaiter<int> _awaiter;

    public void MoveNext()
    {
        int result;
        try
        {
            if (State == 0) goto Resume;
            _buffer = new byte[4096];
            var pending = Stream.ReadAsync(_buffer.AsMemory(), CancellationToken);
            var awaiter = pending.GetAwaiter();
            if (!awaiter.IsCompleted)
            {
                State = 0;
                _awaiter = awaiter;
                Builder.AwaitUnsafeOnCompleted(ref _awaiter, ref this);
                return;
            }
            _awaiter = awaiter;
        Resume:
            result = _awaiter.GetResult();
        }
        catch (Exception ex)
        {
            State = -2;
            Builder.SetException(ex);
            return;
        }
        State = -2;
        Builder.SetResult(result);
    }

    public void SetStateMachine(IAsyncStateMachine stateMachine) { }
}
```

Это **объяснительная схема**, а не буквальный результат компилятора. Реальный compiler-generated код переносит locals/awaiter, защищает `try/finally`, вызывает правильный builder, а boxed state machine/`IAsyncStateMachineBox` и allocation оптимизируются runtime. Посмотри точную сборку через ILSpy/ildasm и SharpLab.

### Ручная реализация для обучения

Приведённый выше тип показывает обязательный контракт `IAsyncStateMachine`, но **не является самостоятельной безопасной реализацией**: вручную управлять внутренним builder и `AwaitUnsafeOnCompleted` легко ошибочно. Для исполняемого эксперимента ниже — прозрачный callback state machine без compiler magic:

```csharp
using System;
using System.Threading.Tasks;

sealed class ManualStateMachine
{
    private readonly TaskCompletionSource<int> _tcs =
        new(TaskCreationOptions.RunContinuationsAsynchronously);
    private int _state; // 0 = start, 1 = resumed, 2 = done

    public Task<int> Completion => _tcs.Task;

    public void MoveNext()
    {
        try
        {
            if (_state == 0)
            {
                _state = 1;
                Task.Delay(100).GetAwaiter().OnCompleted(MoveNext);
                return;
            }
            _state = 2;
            _tcs.TrySetResult(42);
        }
        catch (Exception e) { _tcs.TrySetException(e); }
    }
}

var machine = new ManualStateMachine();
machine.MoveNext();
Console.WriteLine(await machine.Completion);
```

Это ручная **концептуальная state machine**, не реализация `IAsyncStateMachine` и не replacement для `async/await`: здесь не показаны cancellation, exception semantics всех await patterns, `ExecutionContext`, builder pooling и stack semantics. Сравни callback-based machine с точным lowering Roslyn.

## Runtime Async в .NET 11 — проверенный статус на 2026-12-13

> [!warning] Preview, не включать как production-default
> Официальный .NET 11 runtime what's-new и C# docs помечают Runtime Async как **preview**. Наличие в .NET 11 и предварительное тестирование библиотек не меняют статус preview; проверь ещё раз release notes перед использованием.

- Для проекта `net11.0`: `<Features>runtime-async=on</Features>`. По текущей документации для этого opt-in не требуется `<EnablePreviewFeatures>true</EnablePreviewFeatures>`.
- Отключение на уровне проекта: `<UseRuntimeAsync>false</UseRuntimeAsync>`.
- Удалены старые env switches `DOTNET_RuntimeAsync` и `UNSUPPORTED_RuntimeAsync`; не использовать их как актуальные настройки.
- Компилятор генерирует suspension-aware IL/metadata contract; VM/JIT управляют suspension/resumption, continuations и сохранением живых locals. Это не просто «вообще больше нет async-кода в компиляторе».
- Можно сочетать новую и традиционную модель на границах: runtime формирует adapters/thunks, чтобы смешивать библиотеки, собранные разными моделями.
- Сильнейший ожидаемый эффект — async-heavy call chains с прямыми `call Task<T>` + `await`; отдельные сценарии могут не выиграть.
- Совместимость и ограничения тестируй для используемых analyzers, debuggers, profiler, NativeAOT/R2R и библиотек. Точный список ограничений меняется между preview; не обещай всем приложениям одинаковое ускорение.
- Главный документированный диагностический выигрыш — **live stack traces**, отличать от exception stack traces.

```xml
<PropertyGroup>
  <TargetFramework>net11.0</TargetFramework>
  <Features>runtime-async=on</Features>
</PropertyGroup>
```

### Сопоставление моделей

| | Compiler-generated async | Runtime Async preview |
|---|---|---|
| Преобразование | Roslyn lowering в `IAsyncStateMachine`/builder/`MoveNext` | компилятор выдаёт меньший suspension-aware контракт, runtime/JIT формируют execution model |
| Resume state | поля state machine и awaiters | runtime-managed continuation state |
| Инструменты | хорошо известная модель; async mapping в debugger | более прямые live stacks; preview tooling всё ещё надо проверить |
| Включение | обычный `async`/`await` | проектный feature flag для .NET 11 |
| Рекомендация | базовая совместимая модель | экспериментировать на .NET 11 preview, измерять и проверять зависимости |

```mermaid
flowchart LR
    A["C# async method"] --> B["Roslyn suspension-aware IL"]
    B --> C["CLR / JIT runtime async"]
    C --> D["Task boundary + continuation"]
```

### Источники Runtime Async

- [C# Runtime async — требования, preview status и configuration](https://learn.microsoft.com/en-us/dotnet/csharp/asynchronous-programming/runtime-async)
- [.NET 11 runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Performance Improvements in .NET 11 — Runtime Async mechanics](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [Announcing .NET 11 — preview status](https://devblogs.microsoft.com/dotnet/announcing-dotnet-11/)

## Диаграмма традиционного await

```mermaid
sequenceDiagram
    participant C as Caller
    participant M as MoveNext
    participant A as Awaiter
    participant T as Task/IO
    C->>M: Start()
    M->>A: GetAwaiter / IsCompleted
    A-->>M: false
    M->>T: register continuation
    M-->>C: return Task
    T->>M: resume MoveNext
    M->>A: GetResult
    M-->>C: complete builder Task
```

## Критерии завершения Async

- [ ] Могу вручную нарисовать `MoveNext` state transitions и объяснить fast path.
- [ ] Реализовал callback state machine и отличаю её от builder-based compiler lowering.
- [ ] В SharpLab/ILSpy посмотрел output своего SDK в Release и Debug.
- [ ] Объясняю `ExecutionContext`, cancellation, exception и continuation policy.
- [ ] Для Runtime Async проверил официальный статус, opt-in и ограничения текущего preview.
