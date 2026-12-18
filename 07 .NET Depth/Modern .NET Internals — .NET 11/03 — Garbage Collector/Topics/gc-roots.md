---
title: "GC Roots"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# GC Roots

> [!summary] Коротко
> Корни — ссылки, которые GC считает живыми по определению: живые слоты стеков и регистров (по точной GC info от JIT), статические поля, GC handles (strong, pinned, dependent…), finalization queue. Всё, что достижимо от корней, живо; «утечка памяти» в .NET = **нежелательный путь от корня**. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

| Вид корня | Где живёт | Пример |
|---|---|---|
| **Stack / registers** | кадры managed-методов, по GC info JIT | локальная переменная, аргумент, временное значение |
| **Statics** | статические поля ссылочных типов (хранятся в managed-структурах runtime, которые сами являются корнями ⚠️ детали меняются по версиям) | `static List<Order> _cache` |
| **Thread statics** | per-thread storage | `[ThreadStatic]`, `ThreadLocal<T>` |
| **GC handles** | handle table | Strong (`GCHandle.Alloc`), Pinned, Weak/WeakTrackResurrection (не корни, а наблюдатели), Dependent (условный корень), AsyncPinned (overlapped I/O), RefCounted (COM) |
| **Finalization** | finalization queue / f-reachable queue | объект с финализатором, ожидающий `Finalize()` |
| **Cross-generation** | card table | старые объекты как источники при ephemeral GC (технически не корень, но трактуется так) |

**Контракт C#**: объект может быть собран, как только он **недостижим**, даже если переменная формально ещё «в области видимости». Время жизни ≠ lexical scope.

## 2. Зачем это нужно

- Любой разбор утечки — это поиск **пути от корня** (`gcroot` в dotnet-dump / «Paths to root» в профайлере).
- Обратная ситуация: объект собран **раньше**, чем ожидали (таймер без ссылки, native-ресурс, используемый после того как managed-владелец стал недостижим) → нужен `GC.KeepAlive`.
- Количество корней влияет на стоимость mark: тысячи GC handles, огромные стеки, много потоков — всё увеличивает pause.

## 3. Как работает под капотом

**Точные корни стека.** CoreCLR — *precise* GC: JIT для каждого метода генерирует **GC info** — какие регистры/слоты стека содержат ссылки в каждой safe point (partially interruptible) или в каждой инструкции (fully interruptible). При GC runtime разворачивает стек каждого потока (stack walk), декодирует GC info и репортит живые ссылки. Поэтому:
- в **Release** JIT считает переменную мёртвой после последнего использования → объект может быть собран посреди метода;
- в **Debug** (или под отладчиком) время жизни продлено до конца метода — поведение отличается!
- **interior pointers** (`ref` на поле/элемент) тоже репортятся; GC находит по ним объект-владельца (через brick table).

**Statics.** Статические ссылочные поля хранятся в managed-массивах/структурах, которые закреплены handle'ами runtime; для GC это обычные корни. Объект в `static` живёт до выгрузки `AssemblyLoadContext` (для default ALC — до конца процесса).

**Handles.** Handle table сканируется на каждом GC; strong и pinned — корни; weak обнуляются, если цель не достигнута иначе; **dependent handle** (основа `ConditionalWeakTable`) держит secondary живым, только пока жив primary. В .NET 11 dependent handles стареют вместе с их объектами, и ephemeral GC может пропускать старые (dotnet/runtime#78746).

**Conservative режим**: CoreCLR умеет консервативное сканирование стека только как отладочный/портировочный режим (`DOTNET_gcConservative` ⚠️). Mono — консервативный по стеку.

## 4. История и сравнение платформ

- **.NET Framework**: те же корни + AppDomain statics, `SizedRef` handles (ASP.NET для расчёта кеша). Выгрузка AppDomain освобождала statics.
- **.NET Core 3.0+**: `AssemblyLoadContext` collectible — statics освобождаются при unload, если нет внешних ссылок (частая ловушка плагинов).
- **.NET 6**: публичный `DependentHandle`.
- **.NET 8**: часть статических объектов (литералы строк, `RuntimeType`) в NonGC heap — они не корни, а вообще вне GC.
- **.NET 11 Runtime Async**: continuation state хранится runtime'ом; корнями становятся объекты continuation, а не state machine box — граф удержания в дампах выглядит иначе ⚠️ (проверь на своём дампе).

## 5. Пример C# / IL

```csharp
// dotnet run -c Release   vs   dotnet run -c Debug
var weak = MakeAndWatch();
static WeakReference MakeAndWatch()
{
    var big = new byte[1000];
    var wr = new WeakReference(big);
    // big больше не используется — в Release JIT считает его мёртвым здесь
    GC.Collect();
    Console.WriteLine($"Alive inside method: {wr.IsAlive}");   // Release: False, Debug: True
    return wr;
}

// Таймер, который собирается GC (классика)
var t = new Timer(_ => Console.WriteLine("tick"), null, 0, 100);
GC.Collect();          // в Release t недостижим → таймер может перестать тикать
Thread.Sleep(500);
GC.KeepAlive(t);       // продлевает жизнь t до этой точки

// Статический корень — утечка
static class Registry { public static readonly List<object> Items = new(); }
```

Посмотри GC info: `DOTNET_JitDisasm=MakeAndWatch` + `DOTNET_JitGCDump=MakeAndWatch` (доступно в Checked runtime / частично в Release ⚠️) или в WinDbg `!gcinfo`. Видно, после какой инструкции слот `big` перестаёт репортиться.

## 6. Схема

```mermaid
flowchart LR
    subgraph Roots
        S["Stack slots / registers<br/>(GC info)"]
        ST["Statics"]
        H["Strong / Pinned handles"]
        FQ["f-reachable queue"]
        CT["card table (ephemeral GC)"]
    end
    S --> A["Request DTO"]
    ST --> C["Cache dictionary"] --> D["Order objects"]
    H --> P["Pinned buffer"]
    FQ --> F["Object awaiting Finalize"]
    W["Weak handle"] -. "не удерживает" .-> X["Unreachable → collected"]
    DH["Dependent handle"] -. "держит secondary пока жив primary" .-> D
```

## 7. Частые ошибки

- Ожидать, что `obj = null` «помогает GC» в Release — JIT и так знает, что переменная мертва. Полезно только для полей долгоживущих объектов и статиков.
- Проверять утечки в Debug-сборке — продлённые времена жизни дают ложные «утечки».
- Забывать про таймеры: `System.Threading.Timer` **без** ссылки может быть собран; а `TimerQueue` при активном таймере держит callback → closure → весь граф. Двойная ловушка.
- Не учитывать `AsyncLocal`/`ExecutionContext`: значения, положенные в `AsyncLocal`, захватываются продолжениями и живут, пока живы continuations.
- Collectible ALC не выгружается из-за одного статического event-handler'а в default ALC.

## 8. Применение в проектах

- **ASP.NET Core**: singleton-сервис, захвативший scoped-зависимость (captive dependency), — корень через DI root container. Включай `ValidateScopes`/`ValidateOnBuild` в Development.
- **Микросервисы**: подписки на события/`IObservable` без отписки, статические `ConcurrentDictionary` «для кеша» без вытеснения.
- **Umbraco**: обработчики `INotificationHandler` регистрируются в DI (scope управляется контейнером), а вот статические события/кеши в пользовательских composers — частый корень утечек; `IAppCache` с бесконечным TTL.

> [!tip] Архитектору
> Требуй, чтобы любой долгоживущий контейнер (static, singleton, cache) имел явную политику вытеснения и владельца. Это правило ревью архитектуры, а не оптимизация.

## 9. Практическое задание

1. Запусти пример в Debug и Release, зафиксируй разницу `IsAlive`.
2. Создай утечку: статический `List<byte[]>`, куда endpoint кладёт 100 КБ на запрос. Нагрузи.
3. `dotnet-dump collect -p <PID>` → `dotnet-dump analyze <dump>`:
   - `dumpheap -stat` → найди `System.Byte[]`;
   - `dumpheap -mt <MT> -min 100000` → адрес;
   - `gcroot <addr>` → путь до статического корня.
4. Повтори с `dotnet-gcdump collect` и открой `.gcdump` в Visual Studio/PerfView — сравни представление «paths to root».

См. также [[11 — Practical Labs/06--diagnose-memory-leak|Лаба 06 — Diagnose Memory Leak]].

## 10. Senior/Lead вопросы

- Что значит «precise GC» и как JIT сообщает GC о живых ссылках?
- Почему объект может быть собран до конца метода и когда это ломает код?
- Какие типы GC handles существуют и какие из них корни?
- Как найти путь удержания объекта в production-дампе без Visual Studio?

## 11. Официальные источники

- [Fundamentals of GC — What happens during GC (roots)](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals)
- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [dotnet-dump / SOS commands](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-dump)
- [GC.KeepAlive](https://learn.microsoft.com/en-us/dotnet/api/system.gc.keepalive)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[03 — Garbage Collector/Topics/weak-references|Weak References]] · [[03 — Garbage Collector/Topics/finalization|Finalization]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Перечисляю виды корней и где они живут.
- [ ] Объясняю раннюю сборку в Release и `GC.KeepAlive`.
- [ ] Нашёл путь удержания через `gcroot`.
- [ ] Знаю ловушки таймеров, AsyncLocal, ALC.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
