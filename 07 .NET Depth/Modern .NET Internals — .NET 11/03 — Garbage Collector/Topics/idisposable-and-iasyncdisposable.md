---
title: "IDisposable and IAsyncDisposable"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# IDisposable and IAsyncDisposable

> [!summary] Коротко
> GC освобождает **память**, но не **ресурсы** (сокеты, файлы, соединения БД, lock'и, подписки). `IDisposable.Dispose()` / `IAsyncDisposable.DisposeAsync()` — контракт **детерминированного** освобождения; `using` / `await using` — языковая гарантия вызова через `try/finally`. Владение объектами в ASP.NET Core определяет DI-контейнер. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

- `IDisposable { void Dispose(); }` — с .NET 1.0. `IAsyncDisposable { ValueTask DisposeAsync(); }` — .NET Core 3.0 / C# 8.
- **Контракт Dispose**: идемпотентен (повторный вызов безопасен), после него методы могут бросать `ObjectDisposedException`, не бросает исключений в нормальной ситуации.
- `using var x = ...;` (C# 8) — dispose в конце области. `await using` — `DisposeAsync`. Для `ref struct` работает **pattern-based** `Dispose()` без интерфейса (C# 8).
- **Dispose pattern** (`Dispose(bool disposing)`) нужен только для иерархий с финализатором; для `sealed` класса без unmanaged-ресурсов — просто `Dispose()`.

## 2. Зачем это нужно

Связь с GC: объект, который не вызвал `Dispose`, держит ресурс до финализации (если она вообще есть) → истощение пула соединений, `SocketException`, file lock, рост finalization queue. GC при этом может не запускаться минутами, если аллокаций мало, — **ресурс «утёк», хотя памяти полно**.

## 3. Как работает под капотом

**Lowering `using`** (Roslyn):

```csharp
using (var s = new FileStream(path, FileMode.Open)) { Work(s); }
// ≈
var s = new FileStream(path, FileMode.Open);
try { Work(s); }
finally { if (s != null) ((IDisposable)s).Dispose(); }   // для struct — без boxing (constrained call)
```

**`await using`**: `finally { if (s != null) await s.DisposeAsync(); }` — внутри async state machine; `ConfigureAwait(false)` применяется через `await using (x.ConfigureAwait(false))`.

**Связь с финализацией**: правильный `Dispose` вызывает `GC.SuppressFinalize(this)` — объект уходит из finalization queue и будет собран за одну сборку.

**DI-контейнер (`Microsoft.Extensions.DependencyInjection`)**:
- контейнер вызывает `Dispose`/`DisposeAsync` для **созданных им** `IDisposable`/`IAsyncDisposable` при уничтожении своего scope;
- `Scoped` и `Transient`, разрешённые из request scope, — освобождаются в конце запроса;
- **`Transient` IDisposable, разрешённый из root provider** (например, в singleton или через `app.Services`), — хранится в списке root scope **до конца приложения** → утечка памяти и ресурсов;
- объекты, переданные готовыми экземплярами (`AddSingleton(instance)`), контейнер не освобождает;
- если в scope есть только `IAsyncDisposable`-сервис, синхронный `scope.Dispose()` бросит `InvalidOperationException` — используй `CreateAsyncScope()` (.NET 6+).

## 4. История и сравнение платформ

- **.NET 1.0**: `IDisposable`, `using`. **C# 8 / .NET Core 3.0**: `using var`, `IAsyncDisposable`, `await using`, pattern-based dispose для `ref struct`.
- **.NET 6**: `CreateAsyncScope()`. **.NET 7**: `ObjectDisposedException.ThrowIf(bool, object)`.
- **.NET 8**: `TimeProvider`/`ITimer : IDisposable, IAsyncDisposable`; keyed services тоже освобождаются контейнером.
- **Java** `AutoCloseable` + try-with-resources; **Go** `defer`; **Rust** — RAII через `Drop` (детерминизм на уровне компилятора). В .NET детерминизм — ответственность разработчика + анализаторов (CA2000, CA1816, CA2213, IDE0063/0067…).

## 5. Пример C# / IL

```csharp
public sealed class ReportWriter : IAsyncDisposable, IDisposable
{
    private readonly Stream _stream;
    private bool _disposed;

    public ReportWriter(string path) =>
        _stream = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None, 4096, useAsync: true);

    public async Task WriteAsync(ReadOnlyMemory<byte> data, CancellationToken ct)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);           // .NET 7+
        await _stream.WriteAsync(data, ct);
    }

    public async ValueTask DisposeAsync()
    {
        if (_disposed) return;
        _disposed = true;
        await _stream.FlushAsync();
        await _stream.DisposeAsync();
        // финализатора нет — SuppressFinalize не обязателен (CA1816 попросит для не-sealed)
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _stream.Dispose();
    }
}

// Использование
await using var w = new ReportWriter("r.bin");
await w.WriteAsync("hello"u8.ToArray(), CancellationToken.None);

// Ловушка DI: transient disposable из root provider
var sp = new ServiceCollection().AddTransient<ReportWriterFactoryTarget>().BuildServiceProvider();
for (int i = 0; i < 10_000; i++) sp.GetRequiredService<ReportWriterFactoryTarget>(); // копятся до sp.Dispose()
sealed class ReportWriterFactoryTarget : IDisposable { public void Dispose() { } }
```

Посмотри lowering `await using` в SharpLab (C# → C#): `try/finally` внутри `MoveNext` и awaiter для `ValueTask`.

## 6. Схема

```mermaid
flowchart TB
    R["HTTP request"] --> S["DI scope (per request)"]
    S --> A["Scoped DbContext"]
    S --> B["Transient IDisposable"]
    S -- "конец запроса:<br/>DisposeAsync в обратном порядке" --> X["ресурсы освобождены"]
    Root["Root provider (singleton)"] --> T["Transient IDisposable<br/>resolved from root"]
    T -. "держится до остановки приложения" .-> L["⚠️ утечка"]
    GC["GC"] -. "освобождает только память,<br/>ресурс — только через Dispose/финализатор" .-> X
```

## 7. Частые ошибки

- `new HttpClient()` на каждый запрос + `using` — dispose закрывает соединение, сокеты висят в TIME_WAIT → используй `IHttpClientFactory` (см. Resilient HTTP курс).
- Disposing объектов, которыми не владеешь (полученных из DI или из параметров) — ломаешь других потребителей.
- Sync `Dispose()` у типа, который нуждается в async flush (`Stream` с буфером, Kafka producer) → sync-over-async внутри или потеря данных; реализуй `IAsyncDisposable`.
- Забыть отписаться от событий/`CancellationToken.Register` в `Dispose` — регистрация держит граф живым (см. [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]]).
- Возвращать `IDisposable` из метода и надеяться, что вызывающий догадается — документируй владение (или верни owner-тип, например `IMemoryOwner<T>`).

## 8. Применение в проектах

- **ASP.NET Core**: включи `ValidateScopes` и `ValidateOnBuild` (дефолт в Development); анализаторы CA2000/CA2213 как warnings в CI. Long-running `BackgroundService` — создавай scope на итерацию (`CreateAsyncScope`).
- **Микросервисы**: consumers брокеров (`IConnection`, `IChannel` RabbitMQ.Client 7 — async API, `IAsyncDisposable`), graceful shutdown: `IHostApplicationLifetime` + `DisposeAsync` в правильном порядке (сначала перестать принимать, потом flush, потом закрыть соединения).
- **Umbraco**: `IScope`/`ICoreScope` (`using var scope = _scopeProvider.CreateCoreScope(); ... scope.Complete();`) — пропущенный `Dispose` ломает транзакции и блокировки; `IUmbracoContextFactory.EnsureUmbracoContext()` возвращает disposable reference — оборачивай в `using` в фоновых задачах.

> [!tip] Архитектору
> «Кто владеет ресурсом и кто его освобождает» — часть дизайна API и DI-регистраций. Фиксируй ownership в сигнатурах (owner-типы, фабрики) и в правилах ревью.

## 9. Практическое задание

1. В SharpLab посмотри lowering `using var` и `await using` (Release).
2. Воспроизведи утечку transient disposable из root provider: 1 млн resolve → `dotnet-gcdump collect` → найди `List<object>` внутри `ServiceProviderEngineScope` с миллионом элементов.
3. Включи анализаторы `<AnalysisMode>Recommended</AnalysisMode>` + `dotnet_diagnostic.CA2000.severity = warning` на своём проекте — посчитай находки.
4. Напиши graceful shutdown для воркера, который flush'ит буфер в `DisposeAsync` — проверь `docker stop` (SIGTERM) и `HostOptions.ShutdownTimeout`.

## 10. Senior/Lead вопросы

- Почему GC не решает проблему ресурсов и что видно в production, когда `Dispose` пропущен?
- Как DI-контейнер решает, кого освобождать, и где возникают утечки?
- Когда нужен `IAsyncDisposable` и как сочетать его с синхронным `Dispose`?
- Как встроить контроль disposal в CI?

## 11. Официальные источники

- [Implement a Dispose method](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/implementing-dispose)
- [Implement a DisposeAsync method](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/implementing-disposeasync)
- [DI guidelines — Disposal of services](https://learn.microsoft.com/en-us/dotnet/core/extensions/dependency-injection-guidelines#disposal-of-services)
- [using statement (C# reference)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/statements/using)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/finalization|Finalization]] · [[02 — Memory Management/Topics/managed-and-unmanaged-resources|Managed and unmanaged resources]]
- [[06 — Async Internals/00 — Async Internals|Async Internals]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю разницу память vs ресурс и lowering `using`/`await using`.
- [ ] Знаю правила disposal DI-контейнера и ловушку root-transient.
- [ ] Включил анализаторы disposal в проекте.
- [ ] Реализовал корректный `IAsyncDisposable` с graceful shutdown.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
