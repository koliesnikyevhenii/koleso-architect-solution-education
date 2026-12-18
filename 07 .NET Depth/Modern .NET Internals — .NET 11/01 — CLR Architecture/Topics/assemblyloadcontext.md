---
title: "AssemblyLoadContext"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# AssemblyLoadContext

> [!summary] Коротко
> `AssemblyLoadContext` (ALC) — единица изоляции загрузки сборок в .NET Core+: замена AppDomain для сценариев «плагины», «несколько версий одной библиотеки», «выгружаемый код». Каждый ALC — отдельное пространство имён сборок со своей логикой разрешения (`Load` override); **collectible** ALC можно выгрузить вместе со всеми его типами и JIT-кодом. Изоляции памяти, безопасности и исключений ALC **не** даёт — это всё ещё один процесс и один GC heap. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- `AssemblyLoadContext.Default` — контекст приложения (TPA list), существует всегда, не выгружается.
- Пользовательский ALC: `class PluginLoadContext : AssemblyLoadContext` с override `Load(AssemblyName)` и `LoadUnmanagedDll(string)`.
- **Identity типа** = (сборка, **ALC**, имя). `IPlugin`, загруженный в двух контекстах, — это **два разных типа**: каст между ними даёт `InvalidCastException`. Поэтому контрактные сборки (`Plugin.Abstractions`) должны грузиться из Default ALC (верни `null` из `Load` — сработает fallback в Default).
- `isCollectible: true` — ALC можно выгрузить через `Unload()`; фактическая выгрузка асинхронна и происходит, когда GC не найдёт ни одной ссылки на объекты/типы/делегаты контекста.

## 2. Зачем это нужно

- **Плагины** с собственными зависимостями (плагин A требует `Newtonsoft.Json 12`, плагин B — `13`).
- **Выгрузка динамического кода**: скрипты (Roslyn scripting), генерируемые сборки, шаблоны — без утечки памяти на каждую перекомпиляцию.
- **Hot reload модулей** в долгоживущих процессах (multi-tenant платформы, правила бизнес-логики, загружаемые из БД).
- Production-симптом, который объясняет модель: рост памяти `Loader Heap`/количества сборок (`dotnet-counters`: `assembly-count`) при каждой «перезагрузке плагина» — выгрузка не происходит из-за удерживаемой ссылки.

## 3. Как работает под капотом

**Разрешение в пользовательском ALC** (порядок):
1. Кеш уже загруженных сборок этого ALC.
2. `Load(AssemblyName)` override — твоя логика (обычно `AssemblyDependencyResolver.ResolveAssemblyToPath`, читающий `plugin.deps.json`). Вернул `Assembly` — готово; вернул `null` → шаг 3.
3. **Default ALC** (по TPA).
4. Событие `Resolving` на исходном ALC.
5. `AppDomain.AssemblyResolve`.

Неявные загрузки (через ссылки в metadata) идут в ALC **сборки, которая ссылается**. Явный `Assembly.Load(name)` использует `AssemblyLoadContext.CurrentContextualReflectionContext` (если установлен через `EnterContextualReflection()`), иначе ALC вызывающего кода — частый источник «загрузилось не туда».

**Collectible ALC и выгрузка**:
- Каждый collectible ALC имеет свой **LoaderAllocator** — отдельную кучу для `MethodTable`, `MethodDesc`, JIT-кода, статических полей, стабов. Типы такого ALC обнуляют/учитывают ссылки иначе: `MethodTable` держит слабую ссылку на `LoaderAllocator`-объект.
- `Unload()` только инициирует выгрузку. Пока на любом потоке есть фрейм из сборки контекста, пока жив хоть один объект его типа, делегат на его метод, `GCHandle`, подписка на static event в Default ALC, закешированный `Type` в статическом словаре — LoaderAllocator жив.
- После того как GC докажет недостижимость, runtime освобождает loader heaps и JIT-код.
- Ограничения collectible: нельзя использовать некоторые interop-сценарии (например, `[DllImport]`-методы в collectible сборках поддерживаются, но native-библиотеки сами не выгружаются ⚠️), `ThreadStatic` и COM-объекты требуют внимания.

**Стоимость**: каждый ALC с собственной копией зависимостей заново JIT-ит их код и строит свои MethodTables — память и startup масштабируются по числу контекстов. Общий код держи в Default ALC.

## 4. История и сравнение платформ

- **.NET Framework**: AppDomain — изоляция кода + security + выгрузка, но маршалинг между доменами (Remoting) дорог; `Load`/`LoadFrom`/`LoadFile` контексты — источник «двух одинаковых типов».
- **.NET Core 1.0–2.x**: ALC без выгрузки.
- **.NET Core 3.0**: collectible ALC, `AssemblyDependencyResolver`, `EnterContextualReflection`.
- **.NET 5–10**: улучшения диагностики (имена ALC в событиях, `AssemblyLoadContext.All`), стабилизация выгрузки.
- **.NET 11**: исправлен hang generic virtual method dispatch после многократной выгрузки ALC (reliability fix из release notes) — актуально для систем с частыми reload.
- **NativeAOT**: ALC для загрузки нового IL не работает — плагины только через процессы/WASM/скрипты.

## 5. Пример C# / IL

```csharp
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.Loader;

sealed class PluginContext(string mainPath) : AssemblyLoadContext(name: Path.GetFileName(mainPath), isCollectible: true)
{
    private readonly AssemblyDependencyResolver _resolver = new(mainPath);

    protected override Assembly? Load(AssemblyName name)
    {
        if (name.Name == "Plugin.Abstractions") return null;      // общий контракт — из Default
        var path = _resolver.ResolveAssemblyToPath(name);
        return path is null ? null : LoadFromAssemblyPath(path);
    }

    protected override IntPtr LoadUnmanagedDll(string name) =>
        _resolver.ResolveUnmanagedDllToPath(name) is { } p ? LoadUnmanagedDllFromPath(p) : IntPtr.Zero;
}

static class Host
{
    [MethodImpl(MethodImplOptions.NoInlining)]   // не дать JIT продлить жизнь ссылок в вызывающем фрейме
    static WeakReference RunOnce(string path)
    {
        var alc = new PluginContext(path);
        var asm = alc.LoadFromAssemblyPath(path);
        var plugin = (IPlugin)Activator.CreateInstance(asm.GetTypes().First(t => typeof(IPlugin).IsAssignableFrom(t)))!;
        plugin.Execute();
        alc.Unload();
        return new WeakReference(alc);
    }

    public static void Main(string[] args)
    {
        var weak = RunOnce(args[0]);
        for (int i = 0; weak.IsAlive && i < 10; i++) { GC.Collect(); GC.WaitForPendingFinalizers(); }
        Console.WriteLine($"Unloaded: {!weak.IsAlive}");
    }
}
```

Ожидаемое наблюдение: `Unloaded: True`. Сохрани `plugin` в статическое поле — получишь `False` и стабильно растущую память при повторе.

## 6. Схема

```mermaid
flowchart TB
    subgraph Default["Default ALC (TPA)"]
      H["Host.dll"]
      A["Plugin.Abstractions.dll"]
      N13["Newtonsoft.Json 13"]
    end
    subgraph P1["PluginContext A (collectible)"]
      PA["PluginA.dll"] --> N12["Newtonsoft.Json 12"]
    end
    subgraph P2["PluginContext B (collectible)"]
      PB["PluginB.dll"] --> NB["Newtonsoft.Json 13 (своя копия)"]
    end
    PA -.Load()=null → fallback.-> A
    PB -.Load()=null → fallback.-> A
    H --> A
```

## 7. Частые ошибки

- Грузить контрактную сборку и в Default, и в плагинный ALC → `InvalidCastException: IPlugin to IPlugin`.
- Ожидать синхронную выгрузку после `Unload()`.
- Удерживать ссылки: static кеши (`ConcurrentDictionary<Type,…>` в Default), подписки на события хоста, `ThreadPool`-таймеры плагина, логгеры, захватившие типы плагина, `JsonSerializerOptions` с кешем метаданных типов плагина.
- Использовать `Assembly.LoadFile` для «изоляции».
- Думать, что ALC защищает хост от падения плагина: `StackOverflowException` или `Environment.FailFast` в плагине убивают весь процесс. Для недоверенного кода нужен процесс/контейнер.

## 8. Применение в проектах

- **ASP.NET Core:** модульные монолиты с подгружаемыми модулями — ALC + Application Parts; но DI-контейнер, MVC-кеши и Razor держат ссылки на типы модулей → выгрузка на лету в ASP.NET Core практически не реальна без перезапуска хоста ⚠️. Для hot reload модулей проще перезапускать процесс.
- **Микросервисы:** вместо плагинов в процессе часто правильнее отдельный сервис или sidecar; ALC оправдан для правил/скриптов с высокой частотой изменения и доверенного кода.
- **Umbraco:** Umbraco не использует пользовательские ALC для пакетов — все пакеты в Default ALC через NuGet; `InMemoryAuto` ModelsBuilder исторически использовал collectible ALC для перекомпилируемых моделей ⚠️ проверь в текущей версии.

> [!tip] Архитектору
> ALC — это изоляция **зависимостей**, а не **отказов**. Матрица выбора: доверенный код + конфликт версий → ALC; недоверенный код или требование не ронять хост → процесс/контейнер/WASM.

## 9. Практическое задание

1. Создай решение: `Host` (console), `Plugin.Abstractions` (`IPlugin`), `PluginA` с `<EnableDynamicLoading>true</EnableDynamicLoading>` и `<Private>false</Private>` на ссылке на абстракции.
2. Запусти пример из п. 5 — получи `Unloaded: True`.
3. Добавь «утечку» (static список плагинов) и в цикле 100 раз загрузи/выгрузи. Наблюдай: `dotnet-counters monitor -n Host --counters System.Runtime` (`assembly-count`, `gc-heap-size`).
4. Найди удерживающую ссылку: `dotnet-dump collect -p <pid>`, затем `dotnet-dump analyze` → `dumpheap -type LoaderAllocator`, `gcroot <addr>`.

## 10. Senior/Lead вопросы

- Почему один и тот же тип в двух ALC несовместим при касте?
- Что может удерживать collectible ALC от выгрузки? Как найти виновника?
- ALC vs отдельный процесс vs WASM-sandbox для плагинов — критерии выбора?
- Как `EnterContextualReflection` влияет на `Type.GetType(string)`?

## 11. Официальные источники

- [Understanding AssemblyLoadContext](https://learn.microsoft.com/en-us/dotnet/core/dependency-loading/understanding-assemblyloadcontext)
- [How to use and debug assembly unloadability](https://learn.microsoft.com/en-us/dotnet/standard/assembly/unloadability)
- [Create a .NET application with plugins](https://learn.microsoft.com/en-us/dotnet/core/tutorials/creating-app-with-plugin-support)
- [Design: AssemblyLoadContext.ContextualReflection](https://github.com/dotnet/runtime/blob/main/docs/design/features/AssemblyLoadContext.ContextualReflection.md)
- [What's new in .NET 11 runtime — reliability fixes](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/assembly-loading|Assembly Loading]]
- [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
