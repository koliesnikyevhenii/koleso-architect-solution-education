---
title: "Managed and Unmanaged Resources"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Managed and Unmanaged Resources

> [!summary] Коротко
> GC управляет **только managed-памятью**. Всё остальное — дескрипторы ОС (файлы, сокеты, mutex, registry), native-память, соединения из пулов, подписки, таймеры, блокировки — это ресурсы с *ограниченным количеством* или *внешним эффектом*, и их освобождение должно быть **детерминированным** (`Dispose`/`DisposeAsync`), а не «когда-нибудь в финализаторе». Правильная иерархия: OS handle → `SafeHandle` (единственный, у кого финализатор) → ваш класс с `IDisposable` без финализатора → владелец по DI/`using`. Часть темы [[02 — Memory Management/00 — Memory Management]]; механика финализации — в [[03 — Garbage Collector/Topics/finalization|Finalization]] и [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable и IAsyncDisposable]].

> [!tip] Архитектору
> Ресурсы — это вопрос **владения и lifetime в DI**, а не синтаксиса `using`. В архитектурном ревью проверяйте: кто создаёт, кто владеет, какой lifetime (singleton/scoped/transient), что произойдёт при исключении и при graceful shutdown. Большинство production-утечек — это не забытый `Dispose`, а неверный lifetime (transient disposable в root scope, `HttpClient` на запрос, подписка singleton'а на событие scoped-объекта).

## 1. Что это такое

| Категория | Примеры | Кто освобождает | Последствие утечки |
|---|---|---|---|
| Managed memory | объекты, массивы, строки | GC | рост heap, Gen2 |
| Unmanaged OS handle | `FileStream`, `Socket`, `Mutex`, `Process`, `RegistryKey` | `SafeHandle` → `CloseHandle`/`close` | исчерпание дескрипторов (`ulimit -n`), залоченные файлы |
| Native memory | `NativeMemory.Alloc`, буферы native-библиотек | `Free` через `SafeHandle` | рост RSS, OOMKilled |
| Pooled logical | `DbConnection`, `HttpClient` handler, lease rate limiter | возврат в пул (`Dispose`) | пул исчерпан → таймауты |
| Logical/subscription | `event +=`, `IObservable.Subscribe`, `IChangeToken` callback, `Timer`, `CancellationTokenRegistration` | `Dispose`/`-=` | утечка памяти через ссылки, «призрачные» обработчики |

«Managed resource» в Dispose pattern — это **другой `IDisposable`-объект**, которым владеет ваш класс (его надо dispose'нуть в `Dispose(true)`); «unmanaged» — сырые handles/указатели (их освобождают и в финализаторе).

## 2. Зачем это нужно

GC не знает о дефиците дескрипторов или соединений: у вас может быть 5 ГБ свободного heap и при этом 0 свободных сокетов. Финализатор запускается **недетерминированно** (после GC, в отдельном потоке), а при graceful shutdown .NET Core финализаторы **не вызываются** — `Dispose` единственная гарантия.

## 3. Как работает под капотом

**Финализируемый объект** (есть `~T()`/`Finalize` override):
1. Аллокация идёт slow path — объект регистрируется в *finalization queue* (не fast bump-pointer allocator).
2. Когда объект стал недостижим, GC переносит его в *f-reachable queue* — объект и всё, на что он ссылается, **воскрешаются** и переживают текущую сборку (promotion в следующее поколение).
3. Finalizer thread вызывает `Finalize`; только на следующей сборке поколения память освобождается.
Итог: минимум +1 GC жизни, promotion, нагрузка на один поток финализации. `GC.SuppressFinalize(this)` в `Dispose` снимает регистрацию.

**`SafeHandle`** — `CriticalFinalizerObject`: финализатор выполняется после обычных, гарантированно (в рамках того, что гарантирует runtime). Внутри — ref count: P/Invoke-маршаллер вызывает `DangerousAddRef` на время вызова, поэтому `Dispose` из другого потока не закроет handle посреди `ReadFile` (иначе — *handle recycling attack*: ОС переиспользует номер, и вы пишете в чужой файл).

**`IAsyncDisposable`** (.NET Core 3.0 / C# 8) — для ресурсов, чьё закрытие требует I/O (flush в сеть, graceful close соединения). `await using`. Класс, реализующий оба интерфейса, должен корректно работать при любом из вызовов.

**DI-контейнер** (`Microsoft.Extensions.DependencyInjection`) dispose'ит `IDisposable`/`IAsyncDisposable`, **которые сам создал**, при dispose своего scope:
- scoped/transient из request scope — в конце запроса;
- transient, разрешённый из **root provider** (singleton-фабрика, `app.Services.GetService` в фоне), хранится в root до остановки приложения → утечка памяти;
- экземпляры, зарегистрированные как `AddSingleton(instance)`, контейнер **не** dispose'ит.

## 4. История и сравнение платформ

- **.NET Framework 1.0** — `IDisposable` + финализаторы; **2.0** — `SafeHandle`, `CriticalFinalizerObject`, CER (constrained execution regions — в .NET Core не поддерживаются).
- **.NET Framework** вызывал финализаторы при выгрузке AppDomain/выходе процесса; **.NET Core/.NET 5+** — **не вызывает** при завершении процесса.
- **.NET Core 3.0 / C# 8** — `IAsyncDisposable`, `using var` declarations, pattern-based `Dispose` для ref struct.
- **.NET 8** — keyed services, `IHostedLifecycleService` (стадии остановки), `TimeProvider`/`ITimer` (disposable).
- **.NET 11** — `SafeFileHandle`/`SafeProcessHandle` получили новые члены (lifecycle методы для процессов) по official what's-new libraries ⚠️ детали API проверь.
- Java: `AutoCloseable` + try-with-resources, `Cleaner` вместо `finalize()` (deprecated JDK 9+); Go: `defer f.Close()`; Rust: RAII через `Drop` — детерминизм гарантирован владением, чего .NET добиться не может.

## 5. Пример C# / IL

```csharp
// 1. Класс-владелец: НЕТ финализатора, только Dispose (handle уже в SafeHandle внутри FileStream)
public sealed class AuditWriter : IAsyncDisposable, IDisposable
{
    private readonly FileStream _file;
    private readonly StreamWriter _writer;
    public AuditWriter(string path)
    {
        _file = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.Read, 4096, useAsync: true);
        _writer = new StreamWriter(_file);
    }
    public Task WriteAsync(string line) => _writer.WriteLineAsync(line);
    public async ValueTask DisposeAsync() { await _writer.DisposeAsync(); } // flush + close
    public void Dispose() => _writer.Dispose();
}

// 2. Утечка через подписку: singleton держит scoped-объект навсегда
public sealed class PriceCache { public event Action<decimal>? Changed; }
public sealed class CartService(PriceCache cache) : IDisposable
{
    private readonly Action<decimal> _h = _ => { /* ... */ };
    public void Init() => cache.Changed += _h;      // singleton → ссылка на scoped
    public void Dispose() => cache.Changed -= _h;    // без этого — утечка на каждый запрос
}

// 3. DI-ловушка: transient IDisposable из root provider
// builder.Services.AddTransient<AuditWriter>(_ => new AuditWriter("audit.log"));
// app.Services.GetRequiredService<AuditWriter>(); // root scope хранит его до остановки процесса
```

`using var w = new AuditWriter(p);` компилируется в `try { ... } finally { if (w != null) ((IDisposable)w).Dispose(); }` — в IL видно `.try`/`finally` с `callvirt IDisposable::Dispose` (для struct — `constrained.` без boxing).

## 6. Схема

```mermaid
flowchart TB
    OS["OS handle / native buffer"] --> SH["SafeHandle (critical finalizer, ref count)"]
    SH --> W["FileStream / Socket (IDisposable, без своего финализатора)"]
    W --> APP["Ваш класс (IDisposable/IAsyncDisposable)"]
    APP --> DI["DI scope / using / await using"]
    DI -- "Dispose детерминированно" --> APP
    GCN["GC + finalizer thread"] -. "страховка, не гарантия (нет при выходе процесса)" .-> SH
```

## 7. Частые ошибки

- Финализатор в обычном классе «на всякий случай» — замедляет аллокацию и продлевает жизнь объектов; финализатор нужен только для сырого handle, а лучше — `SafeHandle`.
- `new HttpClient()` на запрос — сокеты в TIME_WAIT, исчерпание портов; правильно — `IHttpClientFactory`/singleton с `PooledConnectionLifetime`.
- Не dispose'ить `CancellationTokenRegistration`, `IChangeToken.RegisterChangeCallback`, `Timer` — утечки в долгоживущих сервисах.
- `async void`/fire-and-forget, использующий scoped-ресурс после окончания запроса → `ObjectDisposedException`.
- Синхронный `Dispose` у ресурса, требующего асинхронного flush (блокировка потока или потеря данных) — реализуйте `IAsyncDisposable`.
- Игнорировать анализаторы CA2000, CA2213, CA1816, CA2215.

## 8. Применение в проектах

- **ASP.NET Core:** `DbContext` — scoped (пул соединений ADO.NET под ним); `HttpClient` — через factory; `IHostedService`/`BackgroundService` создают свой scope (`IServiceScopeFactory.CreateAsyncScope()`) на каждую итерацию.
- **Микросервисы:** клиенты брокеров (RabbitMQ connection/channel, Kafka producer) — singleton с корректным `DisposeAsync` при shutdown (flush outbox!); `HostOptions.ShutdownTimeout` должен покрывать время flush.
- **Umbraco:** `IUmbracoContextFactory.EnsureUmbracoContext()` возвращает `UmbracoContextReference` — **обязательно** `using` в фоновых задачах; `IScopeProvider.CreateCoreScope()` — `using` + `Complete()`; подписки на notifications регистрируются через DI, а не `event +=` в статике.

## 9. Практическое задание

1. Выполни [[11 — Practical Labs/06--diagnose-memory-leak|Lab 06 — Diagnose Memory Leak]] со сценарием «подписка singleton на scoped».
2. BenchmarkDotNet: аллокация класса с пустым финализатором vs без — сравни время и `Gen1` колонку.
3. Тестовое API, создающее `new HttpClient()` на запрос; нагрузи и посмотри `netstat -an | find "TIME_WAIT" /c` (Windows) или `ss -s` (Linux); исправь на factory.
4. `dotnet-dump analyze` → `finalizequeue` — сколько объектов ждут финализации; `gcroot <addr>` для утёкшего `CartService`.
5. Зарегистрируй transient `IDisposable`, резолвь из root в цикле → `dumpheap -stat` покажет рост.

## 10. Senior/Lead вопросы

- Почему у вашего класса, оборачивающего `FileStream`, не должно быть финализатора?
- Что такое handle recycling и как `SafeHandle` от него защищает?
- Какие disposable-объекты DI-контейнер не освобождает?
- Почему в .NET Core финализаторы не запускаются при выходе процесса и что это значит для flush логов/метрик?

## 11. Официальные источники

- [Cleaning up unmanaged resources](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/unmanaged)
- [Implement a Dispose method](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/implementing-dispose)
- [Implement a DisposeAsync method](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/implementing-disposeasync)
- [DI guidelines — disposal of services](https://learn.microsoft.com/en-us/dotnet/core/extensions/dependency-injection-guidelines#disposal-of-services)
- [BOTR — Finalization (in GC design)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/native-memory|Native Memory]]
- [[03 — Garbage Collector/Topics/finalization|Finalization]] · [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable и IAsyncDisposable]] · [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Классифицирую ресурсы и знаю, кто освобождает каждый.
- [ ] Объясняю цену финализатора и роль SafeHandle.
- [ ] Нашёл утечку через подписку в дампе.
- [ ] Знаю DI-правила disposal.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
