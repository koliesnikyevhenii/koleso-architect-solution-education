---
title: "Weak References"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Weak References

> [!summary] Коротко
> Weak reference позволяет ссылаться на объект, **не удерживая** его: GC обнуляет ссылку, когда объект недостижим иначе. Реализовано через **GC handles** (weak short / weak long). Родственник — **dependent handle** (`ConditionalWeakTable`, `DependentHandle`): «держи значение живым, пока жив ключ». Это инструмент для метаданных и наблюдения, **не** для кешей. Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

| API | Handle | Семантика |
|---|---|---|
| `new WeakReference<T>(obj)` / `WeakReference(obj)` | **weak short** | обнуляется, как только объект недостижим (до финализации) |
| `new WeakReference(obj, trackResurrection: true)` | **weak long** | обнуляется после финализации (видит «воскресшие» объекты) |
| `ConditionalWeakTable<TKey,TValue>` | **dependent** | значение живо, пока жив ключ; ключ значением не удерживается |
| `DependentHandle` (.NET 6+, public) | dependent | низкоуровневый примитив для своих структур |
| `GCHandle.Alloc(obj, GCHandleType.Weak)` | weak short | вручную, требует `Free()` |

`WeakReference<T>.TryGetTarget(out T target)` — получить сильную ссылку атомарно (после этого объект жив, пока жива `target`).

## 2. Зачем это нужно

- **Привязать данные к чужому объекту** без утечки: метаданные к `Type`/`Assembly`, состояние к экземпляру, который ты не контролируешь (CWT использует runtime для `Lazy` ⚠️, для compiler-generated кешей, `System.Text.Json` метаданных и т.п.).
- **Weak event pattern**: долгоживущий publisher не должен удерживать короткоживущих подписчиков.
- **Тест выгрузки `AssemblyLoadContext`**: `WeakReference` на ALC — после unload и нескольких GC он должен стать `null`.
- **Диагностика**: в тестах на утечки — «после Dispose объект должен быть собран».

## 3. Как работает под капотом

- Каждая weak reference = объект `WeakReference` (managed) + **слот в handle table** (native). Создание — аллокация handle (взятие lock'а таблицы ⚠️), уничтожение — освобождение handle в финализаторе `WeakReference` (у него есть финализатор!) ⚠️ в новых версиях часть работы перенесена в native, проверь source.
- На каждом GC (соответствующего поколения) runtime проходит weak handles: если цель не помечена — обнуляет слот. Порядок: **short weak → финализация (promote f-reachable) → long weak**.
- **Dependent handle**: во время mark GC повторяет проход «если primary помечен — пометить secondary», пока граф не стабилизируется (итеративно; дорого при большом числе handle'ов и цепочках).
- **.NET 11**: dependent handles «стареют» вместе с referent'ами, и ephemeral GC может пропускать старые handle'ы (dotnet/runtime#78746) — `ConditionalWeakTable` стал дешевле для gen0 GC.
- Weak handles сами по себе **увеличивают работу GC**: десятки тысяч `WeakReference` = заметное время в handle scanning.

## 4. История и сравнение платформ

- **.NET 1.0**: `WeakReference`; **.NET 4.0**: `ConditionalWeakTable`; **.NET 4.5**: `WeakReference<T>`.
- **.NET 6**: `DependentHandle` public, улучшения CWT (`AddOrUpdate`, `Clear`, enumeration — ⚠️ часть API с .NET Core 2.0/3.0).
- **.NET 11**: aging dependent handles.
- **Java**: `WeakReference`, `SoftReference` (очищается только при нехватке памяти — в .NET **нет** аналога soft reference), `PhantomReference`, `WeakHashMap` (ключи weak; ≈ CWT, но CWT — reference equality).

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
using System.Runtime.CompilerServices;

var wr = CreateWeak();
GC.Collect();
Console.WriteLine(wr.TryGetTarget(out _) ? "alive" : "collected");   // collected

static WeakReference<byte[]> CreateWeak() => new(new byte[1024]);

// ConditionalWeakTable: метаданные к объекту, которым не владеешь
var meta = new ConditionalWeakTable<object, RequestInfo>();
var request = new object();
meta.Add(request, new RequestInfo(DateTime.UtcNow));
Console.WriteLine(meta.TryGetValue(request, out var info) ? info.Started : default);
request = null; // после GC запись исчезнет; RequestInfo не удерживает ключ

// Плохой «кеш» на WeakReference: умирает при первом gen0 GC
var cache = new Dictionary<string, WeakReference<byte[]>>();

record RequestInfo(DateTime Started);
```

Тест на утечку (xUnit):

```csharp
[Fact]
public void View_is_collected_after_dispose()
{
    WeakReference weak = CreateAndDispose();       // отдельный метод — чтобы JIT не держал локал
    for (int i = 0; i < 3; i++) { GC.Collect(); GC.WaitForPendingFinalizers(); }
    Assert.False(weak.IsAlive);
}
```

## 6. Схема

```mermaid
flowchart LR
    subgraph HandleTable["GC handle table"]
        WS["weak short"] 
        WL["weak long"]
        DH["dependent (primary → secondary)"]
    end
    WS -. "не корень" .-> A["obj A"]
    WL -. "не корень" .-> B["obj B (finalizable)"]
    DH -- "если primary жив" --> V["value"]
    DH -. "primary" .-> K["key"]
    GC["GC mark"] --> P1["1. short weak: null если не помечен"]
    P1 --> P2["2. f-reachable promote"]
    P2 --> P3["3. long weak: null если не помечен"]
```

## 7. Частые ошибки

- **Кеш на WeakReference** — объекты умирают на ближайшем gen0/gen1 GC, hit rate непредсказуем. Используй `IMemoryCache` с `SizeLimit`, `HybridCache` (.NET 9+) или явный LRU.
- Проверять `IsAlive`, а затем `Target` — гонка; используй `TryGetTarget`.
- Использовать `ConditionalWeakTable` с ключами-строками/value-like объектами: сравнение по **ссылке**, интернированные строки живут вечно → запись тоже.
- Значение CWT ссылается на ключ → ключ всё равно не удерживается (dependent handle это учитывает), но если значение доступно откуда-то ещё — удержит ключ.
- Создавать миллионы weak references — нагрузка на handle table и GC.

## 8. Применение в проектах

- **ASP.NET Core**: weak references почти никогда не нужны в прикладном коде; если видишь их в кешах на ревью — красный флаг.
- **Микросервисы / плагины**: тестирование выгрузки collectible ALC (динамические правила, скрипты) через `WeakReference`.
- **Umbraco**: события/нотификации реализованы через DI-handler'ы — weak events не нужны; но в пакетах, подписывающихся на статические события (`ContentService` events в старых версиях ⚠️), — источник утечек.
- **Desktop/MAUI**: weak event pattern (`WeakEventManager`) — основное применение.

> [!tip] Архитектору
> WeakReference — сигнал «здесь неясное владение». Прежде чем одобрить, спроси: кто владелец, какая политика жизни? Обычно правильный ответ — явный lifetime (DI scope, Dispose, eviction), а не weak.

## 9. Практическое задание

1. Запусти пример; добавь `GC.Collect(0)` между вставкой в «кеш» и чтением — посмотри, как быстро исчезают значения.
2. Бенчмарк: `ConditionalWeakTable.TryGetValue` vs `Dictionary` vs поле в объекте; и стоимость gen0 GC при 1 млн записей CWT (на net10.0 и net11.0 — эффект #78746).
3. Напиши тест выгрузки collectible `AssemblyLoadContext` с `WeakReference`; затем намеренно сломай (статическое событие в default ALC) и найди корень через `dotnet-dump` → `gcroot`.
4. `dotnet-dump analyze` → `gchandles` — статистика handle'ов по типам в своём сервисе.

## 10. Senior/Lead вопросы

- Чем short weak отличается от long weak и в каком порядке GC их обрабатывает?
- Как работает `ConditionalWeakTable` и почему её нельзя заменить `Dictionary<object, …>`?
- Почему WeakReference — плохой кеш, и почему в .NET нет soft references?
- Какую цену weak/dependent handles добавляют к GC?

## 11. Официальные источники

- [Weak references](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/weak-references)
- [ConditionalWeakTable<TKey,TValue>](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.conditionalweaktable-2)
- [DependentHandle](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.dependenthandle)
- [Performance Improvements in .NET 11 (dependent handle aging)](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)
- [How to use and debug assembly unloadability](https://learn.microsoft.com/en-us/dotnet/standard/assembly/unloadability)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[03 — Garbage Collector/Topics/finalization|Finalization]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Различаю weak short / long / dependent и порядок их обработки.
- [ ] Применил CWT для метаданных и написал тест на сборку объекта.
- [ ] Протестировал выгрузку ALC.
- [ ] Могу аргументировать на ревью, почему weak-кеш плох.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
