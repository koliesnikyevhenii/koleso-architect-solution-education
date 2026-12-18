---
title: "MoveNext"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# MoveNext

> [!summary] Коротко
> `MoveNext` — тело async-метода, разрезанное по точкам `await` и превращённое в `switch` по `<>1__state`. Каждый вызов `MoveNext` выполняет код **от последней точки приостановки до следующего незавершённого await** (или до конца) и всегда завершается через `SetResult`/`SetException` или `return` после регистрации продолжения. Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

Контракт: `MoveNext()` вызывается (1) из `builder.Start` синхронно на потоке вызывающего и (2) из продолжения при завершении awaiter'а. Он **не бросает исключения наружу** — весь пользовательский код обёрнут в `try/catch`, ловящий исключение в `builder.SetException`.

Точный вид — деталь Roslyn и меняется между версиями: метки, порядок полей, обработка `try/finally`, `using`, `foreach`, `await` в `catch/finally` (C# 6).

## 2. Зачем это нужно

- Читать «сырые» стектрейсы и профили: фреймы `<DoAsync>d__5.MoveNext()` — это твой метод, а `AsyncMethodBuilderCore.Start` — его синхронная часть.
- Понимать **sync fast path**: если все await'ы уже завершены, весь метод исполняется за один `MoveNext` без аллокаций.
- Понимать, почему код до первого await выполняется синхронно на потоке вызывающего (валидация аргументов, «первый await — граница»).

## 3. Как работает под капотом

Шаблон, который генерирует Roslyn (Release, упрощённо):

1. `int num = <>1__state;` — локальная копия состояния.
2. `try {` → `switch (num)` прыгает на метку возобновления (`case 0: goto IL_resume0`). При `-1` — с начала.
3. Перед await: `awaiter = expr.GetAwaiter(); if (!awaiter.IsCompleted) { <>1__state = num = 0; <>u__1 = awaiter; <>t__builder.AwaitUnsafeOnCompleted(ref awaiter, ref this); return; }`
4. Метка возобновления: `awaiter = <>u__1; <>u__1 = default; <>1__state = num = -1;` — **поле awaiter'а очищается**, чтобы не удерживать ссылки.
5. `awaiter.GetResult();` — здесь бросается исключение ожидаемой операции.
6. `} catch (Exception e) { <>1__state = -2; <>t__builder.SetException(e); return; }`
7. `<>1__state = -2; <>t__builder.SetResult(result);`

Особые случаи:
- **`await` внутри `try` с `finally`:** перед `return` при suspension `finally` **не должен** выполниться. Roslyn генерирует флаг/проверку `if (num < 0) { finally-код }`, т.е. finally выполняется только при реальном выходе из блока.
- **`await` в `catch`/`finally`:** исключение сохраняется в поле (`<>s__N`), блок вынесен за try, повторный throw через `ExceptionDispatchInfo.Capture(ex).Throw()`.
- **`using`/`await using`:** разворачиваются в try/finally с `DisposeAsync` как ещё одной точкой await.
- **Вложенные try:** диспетчеризация по `switch` на каждом уровне вложенности.

## 4. История и сравнение платформ

- **C# 5:** базовая схема; нельзя `await` в `catch/finally`.
- **C# 6:** `await` в `catch/finally`.
- **C# 8:** `await using`, `await foreach` — дополнительные состояния; async iterators используют отрицательные состояния ⚠️ для «yield return» точек.
- **Roslyn 4.x+:** уменьшение hoisting'а, переиспользование полей awaiter.
- **.NET 11 Runtime Async:** `MoveNext` нет: метод остаётся обычным методом, а suspension — инструкция для JIT (`call AsyncHelpers.Await(...)` в методе с флагом `MethodImplOptions.Async = 0x2000` — по runtime-async spec), сохранение locals — в runtime continuation.

## 5. Пример C# / IL

```csharp
static async Task<int> TwoStepsAsync(HttpClient http)
{
    try
    {
        string a = await http.GetStringAsync("https://a");   // state 0
        string b = await http.GetStringAsync("https://b");   // state 1
        return a.Length + b.Length;
    }
    finally
    {
        Console.WriteLine("finally");                        // НЕ печатается при suspension
    }
}
```

В SharpLab (Release, C#) смотри декомпилированный `MoveNext`: `switch (num) { case 0: ... case 1: ... }`, поле `<a>5__2` (значение `a` живёт через второй await), а `b` присваивается и используется уже после последнего await, поэтому может остаться обычным local ⚠️ (зависит от версии Roslyn — проверь), одно поле `<>u__1` типа `TaskAwaiter<string>` для обоих await'ов, и `if (num < 0) Console.WriteLine("finally")`.

## 6. Схема

```mermaid
flowchart TD
    S["MoveNext()"] --> D{"switch state"}
    D -->|"-1"| A["код до await #0"]
    D -->|"0"| R0["resume #0: awaiter=u1, state=-1"]
    D -->|"1"| R1["resume #1"]
    A --> W0{"awaiter.IsCompleted?"}
    W0 -->|"yes: fast path"| R0
    W0 -->|"no"| P0["state=0, save awaiter, AwaitUnsafeOnCompleted, return"]
    R0 --> G0["GetResult"] --> W1{"await #1 completed?"}
    W1 -->|yes| R1
    W1 -->|no| P1["state=1, return"]
    R1 --> E["state=-2, SetResult"]
    G0 -.exception.-> X["state=-2, SetException"]
```

## 7. Частые ошибки

- Думать, что код до первого await выполняется асинхронно: тяжёлая синхронная работа в начале async-метода блокирует вызывающий поток (в ASP.NET Core — поток запроса).
- Валидация аргументов внутри async-метода → исключение не бросается при вызове, а попадает в Task. Для eager-валидации — non-async обёртка + локальная async-функция.
- Ожидать, что `finally` выполнится при каждой suspension.
- Огромные async-методы с десятками await → большой state machine и `switch`; JIT может не оптимизировать хорошо, отладка тяжёлая.

## 8. Применение в проектах

- **ASP.NET Core:** в `dotnet-trace`/PerfView CPU-стеки показывают `MoveNext` твоих handler'ов — так находят синхронную работу до первого await (например, сериализация на потоке запроса).
- **Микросервисы:** eager-валидация в клиентских SDK (`ArgumentNullException` сразу, а не в Task) — часть контракта библиотеки.
- **Umbraco:** в стектрейсах логов Serilog ищи `d__N.MoveNext` своих сервисов, чтобы отделить свой код от фреймворка.

> [!tip] Архитектору
> «Синхронная часть async-метода» — реальная нагрузка на поток вызывающего. В стандартах кода фиксируй: тяжёлая CPU-работа не должна стоять до первого await в request path.

## 9. Практическое задание

1. SharpLab: пример выше; найди `switch`, очистку `<>u__1 = default`, условие `num < 0` в finally.
2. Добавь `await` внутрь `catch` и найди `ExceptionDispatchInfo` в декомпиляции.
3. Лаба [[11 — Practical Labs/11--manual-async-state-machine]]: напиши ручной `MoveNext` для двух await'ов и сравни с выводом Roslyn.

## 10. Senior/Lead вопросы

- Почему поле awaiter'а очищается после возобновления?
- Как реализуется `finally` при наличии await внутри try?
- Почему исключение из `GetResult` не теряет оригинальный stack trace?

## 11. Официальные источники

- [Roslyn: AsyncMethodToStateMachineRewriter](https://github.com/dotnet/roslyn/tree/main/src/Compilers/CSharp/Portable/Lowering/AsyncRewriter)
- [Stephen Toub — How Async/Await Really Works](https://devblogs.microsoft.com/dotnet/how-async-await-really-works/)
- [SharpLab](https://sharplab.io/)
- [C# spec — async functions](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/language-specification/classes#1515-async-functions)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/awaiter-pattern|Awaiter Pattern]] · [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
