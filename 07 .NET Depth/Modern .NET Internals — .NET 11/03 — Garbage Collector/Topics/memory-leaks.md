---
title: "Memory Leaks"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Memory Leaks

> [!summary] Коротко
> В .NET «утечка» = объекты остаются **достижимыми** дольше, чем нужно (managed leak), или растёт память **вне** GC heap (native leak), или растёт фрагментация. Диагностика: сначала отделить managed от native по метрикам, затем два снимка кучи и `gcroot` до корня. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

| Тип | Признак в метриках | Инструмент |
|---|---|---|
| **Managed leak** (лишний путь от корня) | `gc heap size` после gen2 растёт «лесенкой» | `dotnet-gcdump`, `dotnet-dump` (`dumpheap -stat`, `gcroot`) |
| **Финализационная утечка** | heap растёт, finalizer thread заблокирован | `dotnet-dump`: `finalizequeue`, `clrstack` finalizer thread |
| **Фрагментация** | heap ≫ live, `FragmentedBytes` высокий | `GCMemoryInfo`, `dumpheap -stat` → `Free` |
| **Native leak** | RSS/working set растёт, GC heap стабилен | `dotnet-dump`/WinDbg `!address -summary`, `heaptrack`/`valgrind` на Linux, ETW native heap |
| **Resource leak** | память стабильна, растут handles/сокеты/соединения | `dotnet-counters` (connections), `lsof`/`handle.exe` |

## 2. Зачем это нужно

Утечки в долгоживущих сервисах — один из самых частых инцидентов: под периодически OOMKilled, рестарты «лечат» симптомы, никто не знает причину. Архитектору нужно уметь (а) быстро классифицировать тип, (б) организовать сбор артефактов в production (dump в k8s), (в) заложить предотвращение в стандарты.

## 3. Как работает под капотом

GC никогда не освобождает достижимое. Значит, каждый managed leak — **цепочка ссылок от корня** (static, singleton, handle, стек вечного потока, таймер, finalization queue). Типовые цепочки:

1. **Static/singleton коллекции** без вытеснения: `static ConcurrentDictionary<string, X>`, `IMemoryCache` без `SizeLimit` и с ключами из пользовательского ввода.
2. **События**: publisher (долгоживущий) → delegate `_invocationList` → target (подписчик) → весь граф подписчика. Отписка забыта.
3. **Таймеры**: `TimerQueue` (static) → `TimerQueueTimer` → callback delegate → closure → `this`. Таймер не `Dispose`'нут.
4. **CancellationToken.Register** на долгоживущем токене (`IHostApplicationLifetime.ApplicationStopping`) без `Dispose` регистрации — каждый запрос добавляет callback.
5. **DI captive dependency**: singleton держит scoped; transient `IDisposable` из root provider (см. [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable]]).
6. **`AsyncLocal`/`ExecutionContext`** с большими объектами, захваченные в долгоживущие continuations/timers.
7. **Collectible ALC**, не выгружающийся из-за ссылки из default ALC (кеш типов сериализатора, статическое событие).
8. **Логгеры/метрики с высокой кардинальностью** (теги с userId/URL) — `Meter`/OpenTelemetry агрегаторы держат миллионы time series.
9. **Native**: не освобождённые `NativeMemory`, неправильные P/Invoke, native-библиотеки (image processing, ONNX), glibc arenas.

**Почему heap «лесенкой»**: после каждой gen2 размер не возвращается к базовому уровню; правильная метрика — `dotnet.gc.last_collection.heap.size` (после GC), а не текущий heap.

## 4. История и сравнение платформ

- **.NET Framework**: WinDbg + SOS, `!dumpheap`, `!gcroot`; AppDomain-утечки; ASP.NET `Cache`.
- **.NET Core 3.0+**: кроссплатформенные `dotnet-dump`, `dotnet-gcdump`, `dotnet-counters`, `dotnet-trace`; `createdump` на Linux.
- **.NET 5+**: `DOTNET_DbgEnableMiniDump` + `DOTNET_DbgMiniDumpType` — dump при крэше.
- **.NET 8+**: `dotnet-monitor` с триггерами (collection rules: dump при превышении памяти).
- **.NET 9**: встроенные runtime-метрики в OpenTelemetry-формате (`System.Runtime` meter).
- **.NET 11**: in-process crash report на Linux/macOS (`DOTNET_EnableCrashReport=1`) — стек и модули перед смертью процесса.

## 5. Пример C# / IL

```csharp
// Утечка через событие + CancellationToken.Register
public sealed class PriceFeed                    // singleton
{
    public event EventHandler<decimal>? PriceChanged;
}

public sealed class QuoteHandler                 // создаётся на запрос
{
    private readonly byte[] _state = new byte[50_000];
    public QuoteHandler(PriceFeed feed, IHostApplicationLifetime life)
    {
        feed.PriceChanged += OnPrice;            // ❌ нет отписки → feed держит handler навсегда
        life.ApplicationStopping.Register(() => Console.WriteLine(_state.Length)); // ❌ регистрация навсегда
    }
    private void OnPrice(object? s, decimal p) { }
}

// Исправление
public sealed class QuoteHandlerFixed : IDisposable
{
    private readonly PriceFeed _feed;
    private readonly CancellationTokenRegistration _reg;
    public QuoteHandlerFixed(PriceFeed feed, IHostApplicationLifetime life)
    {
        _feed = feed; _feed.PriceChanged += OnPrice;
        _reg = life.ApplicationStopping.Register(static () => { });
    }
    private void OnPrice(object? s, decimal p) { }
    public void Dispose() { _feed.PriceChanged -= OnPrice; _reg.Dispose(); }
}
```

## 6. Схема

```mermaid
flowchart TB
    S["Симптом: память растёт"] --> Q1{"GC heap после gen2 растёт?"}
    Q1 -- нет --> N["Native / RSS:<br/>!address -summary, heaptrack,<br/>MALLOC_ARENA_MAX, native libs"]
    Q1 -- да --> Q2{"live ≈ heap?"}
    Q2 -- нет --> F["Фрагментация:<br/>pinning, LOH, ConserveMemory"]
    Q2 -- да --> Q3{"finalizer thread стоит?"}
    Q3 -- да --> FZ["Блокирующий финализатор"]
    Q3 -- нет --> D["2 gcdump с интервалом → diff по типам<br/>→ gcroot → корень → фикс"]
```

## 7. Частые ошибки

- Снимать один дамп — без сравнения непонятно, что растёт. Нужны **два снимка** под нагрузкой с интервалом.
- Искать утечку в Debug или под отладчиком (продлённые lifetime).
- Путать «кеш прогревается» с утечкой — смотри, выходит ли рост на плато.
- `GC.Collect()` в коде «чтобы проверить» в production.
- Снимать full dump 8 ГБ пода в k8s без места на диске/с таймаутом liveness probe → под убит посреди дампа. Планируй: `emptyDir`/PVC для дампов, отключение liveness на время, `dotnet-gcdump` (только граф, меньше и безопаснее — но вызывает full GC!).
- Дампы содержат **PII и секреты** — обращайся как с production-данными.

## 8. Применение в проектах

- **ASP.NET Core**: метрики `dotnet.gc.last_collection.heap.size`, `dotnet.process.memory.working_set` ⚠️ имя проверь в built-in metrics, алерт на тренд за 24 ч; `dotnet-monitor` sidecar с collection rule «dump при working set > 80% limit».
- **Микросервисы**: стандарт платформы — debug-образ/sidecar с `dotnet-dump`, shared `/tmp` (diagnostic port через `DOTNET_DiagnosticPorts`), runbook «как снять дамп в k8s».
- **Umbraco**: частые источники — собственные статические кеши в composers, подписки на `ContentService` нотификации вне DI, `IAppPolicyCache` без TTL, Examine-индексы при множественных перестройках, `IPublishedContent`, сохранённый в singleton (держит снапшот кеша). Проверяй heap после повторной публикации всего сайта — не должен расти.

> [!tip] Архитектору
> Делай диагностируемость требованием платформы: метрики heap-after-GC, готовый способ снять дамп в k8s, runbook и правила ревью (static-коллекции, события, таймеры, кардинальность метрик). Утечку дешевле предотвратить, чем ловить в 3 часа ночи.

## 9. Практическое задание

1. Подними API с `QuoteHandler` (transient) и `PriceFeed` (singleton). Нагрузи 5 минут.
2. `dotnet-counters monitor -n Api System.Runtime` — убедись, что heap после GC растёт.
3. `dotnet-gcdump collect -n Api -o 1.gcdump`, через 2 мин — `2.gcdump`. Открой в Visual Studio (Diff) или `dotnet-gcdump report 2.gcdump` — найди `QuoteHandler`/`Byte[]`.
4. `dotnet-dump collect -n Api` → `dotnet-dump analyze`: `dumpheap -stat -type QuoteHandler`, `dumpheap -mt <MT>`, `gcroot <addr>` — увидишь `PriceFeed.PriceChanged` → `EventHandler` → `QuoteHandler`.
5. Примени фикс, повтори, зафиксируй плато.

См. [[11 — Practical Labs/06--diagnose-memory-leak|Лаба 06 — Diagnose Memory Leak]] и [[11 — Practical Labs/15--profile-asp-net-core-api|Лаба 15]].

## 10. Senior/Lead вопросы

- Как за 10 минут классифицировать тип утечки по метрикам?
- Почему нужно два снимка и как их сравнивать?
- Как безопасно снять дамп в Kubernetes и что с PII?
- Какие правила ревью предотвращают 80% managed-утечек?

## 11. Официальные источники

- [Debug a memory leak (tutorial)](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-memory-leak)
- [dotnet-gcdump](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-gcdump) · [dotnet-dump](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)
- [dotnet-monitor](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-monitor)
- [.NET runtime built-in metrics](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/built-in-metrics-runtime)
- [What's new in .NET 11 runtime — in-process crash report](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/memory-fragmentation|Memory Fragmentation]] · [[03 — Garbage Collector/Topics/finalization|Finalization]]
- [[11 — Practical Labs/06--diagnose-memory-leak|Лаба 06]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Классифицирую утечку по метрикам (managed / finalizer / fragmentation / native / resource).
- [ ] Нашёл корень утечки через два gcdump и `gcroot`.
- [ ] Знаю, как снять дамп в k8s и защитить PII.
- [ ] Составил чеклист ревью против утечек.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
