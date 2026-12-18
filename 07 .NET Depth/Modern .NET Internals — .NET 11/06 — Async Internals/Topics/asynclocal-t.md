---
title: "AsyncLocal<T>"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 6
tags: [dotnet-internals, async-internals, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# AsyncLocal<T>

> [!summary] Коротко
> `AsyncLocal<T>` — «ambient»-значение, которое течёт **вниз** по логическому потоку выполнения (через await, `Task.Run`, `ThreadPool.QueueUserWorkItem`, таймеры), но **не течёт вверх**: изменение внутри async-метода не видно вызывающему после возврата. Хранится не в самом объекте, а в неизменяемой карте внутри `ExecutionContext`; каждый `set` = новая карта + новый `ExecutionContext` (copy-on-write). Карта раздела: [[06 — Async Internals/00 — Async Internals]].

## 1. Что это такое

- `AsyncLocal<T>` — ключ. Значение лежит в `ExecutionContext.m_localValues` (`IAsyncLocalValueMap`).
- `Value { get; set; }` — читает/пишет в **текущем** EC потока (`Thread.CurrentThread._executionContext`).
- Опционально `Action<AsyncLocalValueChangedArgs<T>>` — уведомление при изменении, в т.ч. при «переключении» контекста (`ThreadContextChanged == true`).

Используется в: `Activity.Current` (OpenTelemetry/distributed tracing), `IHttpContextAccessor` (через holder), `ILogger.BeginScope` (`LoggerExternalScopeProvider`), `TransactionScope` (с `AsyncFlowOption.Enabled`), `CultureInfo.CurrentCulture` (с .NET 4.6 течёт), EF Core/Umbraco scope-провайдеры.

## 2. Зачем это нужно

- Сквозной контекст без протаскивания параметров: correlation id, tenant, user, tracing.
- Понимать **баги**: «значение пропало» (изменили во вложенном методе и ждут наверху), «значение утекло» (фоновая задача унаследовала контекст запроса и удерживает его), «HttpContext в фоновом потоке после конца запроса».
- Понимать **стоимость**: каждое `Value = x` аллоцирует; каждое продолжение восстанавливает EC.

## 3. Как работает под капотом

- `IAsyncLocalValueMap` — набор специализированных **неизменяемых** реализаций: `EmptyAsyncLocalValueMap`, `OneElementAsyncLocalValueMap`, `Two…`, `Three…`, `Four…`, `MultiElementAsyncLocalValueMap` (массив до 16), затем `ManyElementAsyncLocalValueMap` (Dictionary) ⚠️ пороги — деталь реализации.
- `set`: `ExecutionContext.SetLocalValue(local, value, needChangeNotifications)` → `map.Set(...)` возвращает **новую** карту → создаётся **новый** `ExecutionContext` → записывается в текущий поток. Старый EC не меняется — поэтому захваченные ранее продолжения видят старые значения.
- Flow: при `await` builder захватывает ссылку на текущий EC (дёшево — просто ссылка) и восстанавливает её при `MoveNext`.
- «Не течёт вверх»: `AsyncMethodBuilderCore.Start` после синхронной части возвращает потоку EC, который был до вызова; после асинхронного возобновления вызывающий восстанавливает свой захваченный EC.
- `null`-значение с `T` reference-типом удаляет ключ из карты (для экономии) ⚠️.
- `ExecutionContext.SuppressFlow()` / `ThreadPool.UnsafeQueueUserWorkItem` / `UnsafeRegister` — не захватывают EC → AsyncLocal не попадает в фоновую работу.

## 4. История и сравнение платформ

- **.NET Framework:** `CallContext.LogicalSetData` (remoting-based, copy-on-write для immutable значений) — предок; `AsyncLocal<T>` появился в **.NET 4.6**.
- **.NET Core:** `CallContext` удалён; `AsyncLocal` — единственный механизм. `ExecutionContext` упрощён (нет `SecurityContext`, `HostExecutionContext`).
- **.NET Core 3.0+:** специализированные карты, дефолтный EC не захватывается.
- **.NET 11 Runtime Async:** по Learn runtime может **не выполнять capture/restore**, если продолжение не зависит от изменений EC — семантика должна сохраняться; проверяй сценарии с `AsyncLocal` на своём коде ⚠️ preview.

## 5. Пример C# / IL

```csharp
static readonly AsyncLocal<string?> Tenant = new();

static async Task Main()
{
    Tenant.Value = "A";
    await Inner();
    Console.WriteLine(Tenant.Value);        // "A" — изменение в Inner не поднялось

    _ = Task.Run(() => Console.WriteLine(Tenant.Value));   // "A" — унаследовано

    using (ExecutionContext.SuppressFlow())
        _ = Task.Run(() => Console.WriteLine(Tenant.Value ?? "null"));   // "null"
}

static async Task Inner()
{
    Console.WriteLine(Tenant.Value);        // "A"
    Tenant.Value = "B";
    await Task.Yield();
    Console.WriteLine(Tenant.Value);        // "B" — внутри метода видно
}
```

Наблюдение: «вниз — да, вверх — нет». Чтобы вернуть значение наверх — mutable holder: `AsyncLocal<Holder>` где `Holder.Value` меняется (так устроен `HttpContextAccessor`), но это осознанный обход семантики.

## 6. Схема

```mermaid
flowchart TD
    A["Main: EC1 {Tenant=A}"] -->|"call Inner"| B["Inner: reads EC1"]
    B -->|"Tenant=B"| C["new EC2 {Tenant=B} on thread"]
    C -->|"await: capture EC2"| D["resume Inner under EC2"]
    D -->|"return"| E["Main restores EC1: Tenant=A"]
    A -->|"Task.Run captures EC1"| F["worker sees Tenant=A"]
    A -->|"SuppressFlow"| G["worker sees default EC: null"]
```

## 7. Частые ошибки

- Ждать, что значение, установленное в `await`-нутом методе, будет видно вызывающему.
- Хранить в `AsyncLocal` тяжёлые объекты (DbContext, HttpContext) и запускать fire-and-forget — фоновая работа удерживает их и обращается после dispose.
- Частые `set` в горячем цикле — аллокация EC на каждое изменение.
- Использовать `[ThreadStatic]` в async-коде — после await поток другой.
- Хранить mutable-объект и менять его из параллельных веток — общий объект без синхронизации.

## 8. Применение в проектах

- **ASP.NET Core:** `IHttpContextAccessor` = AsyncLocal + holder; ASP.NET Core очищает holder в конце запроса, поэтому фоновая задача видит `null`, а не мёртвый контекст. Не захватывай `HttpContext` в фон — копируй нужные данные.
- **Микросервисы:** `Activity.Current` течёт через AsyncLocal — trace-контекст OpenTelemetry сам доходит до HttpClient/брокера; при `UnsafeQueueUserWorkItem`/своих потоках его надо передавать явно.
- **Umbraco:** `IScopeProvider`/`ICoreScopeProvider` использует ambient scope (AsyncLocal-подобный стек) — создание scope в одном async-потоке и dispose в другом даёт исключение «scope not the ambient scope».

> [!tip] Архитектору
> Ambient context — удобный, но скрытый канал зависимостей. Разрешай его только для cross-cutting (tracing, logging scope, tenant), никогда для бизнес-данных; документируй, где он очищается.

## 9. Практическое задание

1. Запусти пример; добавь `AsyncLocal` с `valueChangedHandler` и залогируй все `ThreadContextChanged`.
2. BenchmarkDotNet: `await Task.Yield()` при 0, 1, 4 и 20 AsyncLocal-значениях в EC; `[MemoryDiagnoser]` — стоимость `set`.
3. ASP.NET Core: в endpoint запусти `Task.Run` с задержкой 5 с и обращением к `IHttpContextAccessor.HttpContext` — увидишь `null` после завершения запроса.

## 10. Senior/Lead вопросы

- Почему `AsyncLocal` не течёт вверх и как это связано с builder'ом?
- Как `HttpContextAccessor` обходит это ограничение и зачем?
- Что изменилось с переходом от `CallContext` к `AsyncLocal`?

## 11. Официальные источники

- [AsyncLocal<T>](https://learn.microsoft.com/en-us/dotnet/api/system.threading.asynclocal-1)
- [Stephen Toub — ExecutionContext vs SynchronizationContext](https://devblogs.microsoft.com/dotnet/executioncontext-vs-synchronizationcontext/)
- [Source: AsyncLocal.cs](https://source.dot.net/#System.Private.CoreLib/src/libraries/System.Private.CoreLib/src/System/Threading/AsyncLocal.cs)
- [ASP.NET Core — IHttpContextAccessor guidance](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/http-context)

## 12. Связанные заметки

- [[06 — Async Internals/00 — Async Internals]]
- [[06 — Async Internals/Topics/executioncontext-flow|ExecutionContext Flow]] · [[05 — Threading and Concurrency/Topics/executioncontext|ExecutionContext (Threading)]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
