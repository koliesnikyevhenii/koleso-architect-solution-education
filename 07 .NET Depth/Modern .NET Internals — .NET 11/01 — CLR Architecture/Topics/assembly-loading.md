---
title: "Assembly Loading"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Assembly Loading

> [!summary] Коротко
> Assembly loading — путь от `AssemblyRef` в metadata (или вызова `Assembly.Load`) до загруженной в процесс сборки. В современном .NET его определяют **host** (`runtimeconfig.json` + `deps.json` → TPA list) и **binder** (`AssemblyLoadContext.Default` и пользовательские ALC). GAC, binding redirects, `probing privatePath` и AppDomains из .NET Framework здесь не участвуют. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

Контракт: когда код впервые обращается к типу из другой сборки, runtime должен найти **ровно одну** подходящую сборку по её identity (`Name, Version, Culture, PublicKeyToken`) в контексте загрузки вызывающей сборки, загрузить её (memory-map PE), проверить и сделать типы доступными. Ошибка = `FileNotFoundException` / `FileLoadException` / `BadImageFormatException`.

Участники:
- **Muxer/hostfxr/hostpolicy** — выбирают runtime и строят список путей.
- **TPA (Trusted Platform Assemblies)** — полный список путей сборок приложения + shared framework; Default ALC ищет **только** в нём (плюс `APP_PATHS`, если задан).
- **Binder** (native `AssemblyBinder` в VM + managed `AssemblyLoadContext`) — разрешает имя → файл, кеширует результат.
- **Ленивость**: загрузка происходит при JIT/type-load метода, который ссылается на тип, а не при старте приложения.

## 2. Зачем это нужно

- Диагностика «работает локально, падает в контейнере»: файл не попал в publish → нет в `deps.json`/TPA.
- Понимание, почему нельзя загрузить две версии одной сборки в Default ALC (нужен отдельный ALC).
- Плагины, hot-reload модулей, multi-tenant расширения — всё строится на правилах loading.
- Производственный симптом: первая обработка определённого endpoint'а медленная — runtime в этот момент лениво грузит и JIT-ит сборки (видно в `dotnet-trace` событиями `Loader/AssemblyLoad`).

## 3. Как работает под капотом

**Старт процесса** (`dotnet app.dll` или apphost `app.exe`):
1. `hostfxr` читает `app.runtimeconfig.json` → `Microsoft.NETCore.App` (+ `Microsoft.AspNetCore.App`) версии X, политика **roll-forward** (по умолчанию `Minor`: последняя patch-версия, либо следующая minor, если нужной нет).
2. `hostpolicy` читает `app.deps.json` (зависимости приложения + RID-специфичные assets) и deps.json фреймворков, собирает TPA, `NATIVE_DLL_SEARCH_DIRECTORIES`, `PLATFORM_RESOURCE_ROOTS`.
3. `coreclr_initialize(properties)` — VM создаёт Default ALC, загружает `System.Private.CoreLib`.

**Разрешение ссылки** в Default ALC:
1. Проверить кеш уже загруженных сборок контекста.
2. Найти имя в TPA → загрузить файл; версия на диске должна быть **≥** запрошенной (больший `AssemblyVersion` принимается — неявная «unification вверх»; меньший → `FileLoadException`).
3. Если не нашли — событие `AssemblyLoadContext.Resolving` (последний шанс), затем `AppDomain.AssemblyResolve`.

**Satellite assemblies** (ресурсы культур) ищутся в подпапках `culture/`. **Native libraries** (`DllImport`) разрешаются отдельным путём: `NativeLibrary.SetDllImportResolver` → `LoadUnmanagedDll` ALC → пути из deps.json → системный поиск.

**Single-file**: сборки упакованы в bundle и маппятся из него; `Assembly.Location` возвращает пустую строку. **NativeAOT**: загрузки сборок в runtime нет вовсе — весь код скомпилирован заранее; `Assembly.Load` нового кода не поддерживается.

## 4. История и сравнение платформ

| | .NET Framework | .NET Core / .NET 5–11 |
|---|---|---|
| Хранилище | GAC + appbase + `probing` | TPA из deps.json + shared frameworks |
| Изоляция | AppDomain, Load/LoadFrom/LoadFile контексты | AssemblyLoadContext |
| Конфликт версий | binding redirects в app.config | «берём версию ≥ запрошенной», без redirects |
| Strong naming | влияет на binding и GAC | имя/ключ проверяются в identity, но подпись не валидируется |
| Выгрузка | только целого AppDomain | collectible ALC (с .NET Core 3.0) |

.NET 5+ добавил `AssemblyDependencyResolver` (читает deps.json плагина), .NET 6+ — улучшения single-file (большинство сборок без распаковки), .NET 5+ — подробные события binder'а в `dotnet-trace` (provider `Microsoft-Windows-DotNETRuntime`, keyword Loader / AssemblyLoader) ⚠️ точную версию появления событий сверь со статьёй «Collect detailed assembly loading information». В .NET 11 изменений в модели загрузки не заявлено; исправлен hang GVM-dispatch после многократных выгрузок ALC.

## 5. Пример C# / IL

```csharp
using System.Runtime.Loader;

AppDomain.CurrentDomain.AssemblyLoad += (_, e) =>
    Console.WriteLine($"[load] {e.LoadedAssembly.GetName().Name} ← {AssemblyLoadContext.GetLoadContext(e.LoadedAssembly)?.Name}");

AssemblyLoadContext.Default.Resolving += (alc, name) =>
{
    Console.WriteLine($"[resolving] {name} in {alc.Name}");
    return null; // не нашли — будет FileNotFoundException
};

var tpa = ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!).Split(Path.PathSeparator);
Console.WriteLine($"TPA entries: {tpa.Length}");

Console.WriteLine("before first use of System.Text.Json");
UseJson(); // сборка грузится только при JIT этого метода
static void UseJson() => Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new { a = 1 }));
```

Ожидаемое наблюдение: строка `[load] System.Text.Json` появляется **после** «before first use…» — ленивость загрузки. TPA содержит ~170+ путей (зависит от фреймворков).

## 6. Схема

```mermaid
sequenceDiagram
    participant H as hostfxr/hostpolicy
    participant VM as CoreCLR VM
    participant ALC as Default ALC (binder)
    participant FS as Диск/bundle
    H->>H: runtimeconfig.json → версия фреймворка (roll-forward)
    H->>H: deps.json → TPA list
    H->>VM: coreclr_initialize(TPA, ...)
    VM->>ALC: JIT метода видит AssemblyRef
    ALC->>ALC: кеш контекста?
    ALC->>FS: путь из TPA, version ≥ requested
    FS-->>ALC: PE mapped
    ALC-->>VM: Assembly → type load
    Note over ALC: не нашли → Resolving → AppDomain.AssemblyResolve → FileNotFoundException
```

## 7. Частые ошибки

- Копировать DLL в папку вручную и ожидать загрузки: без записи в deps.json сборки нет в TPA (если deps.json существует).
- Использовать `Assembly.LoadFrom`/`LoadFile` для плагинов в .NET — нет изоляции зависимостей; используй свой ALC.
- Ожидать, что binding redirects из `app.config` работают — в .NET они игнорируются.
- Использовать `Assembly.Location` в single-file/AOT — пустая строка; для путей — `AppContext.BaseDirectory`.
- Ловить `FileNotFoundException` и не включать loader-трассировку.

## 8. Применение в проектах

- **ASP.NET Core:** Application Parts (`AddApplicationPart`) — контроллеры из других сборок; framework-dependent образ `aspnet` содержит shared framework, ваше приложение — только свои DLL. Self-contained меняет roll-forward-поведение: фреймворк зафиксирован в образе.
- **Микросервисы:** контролируй roll-forward (`RollForward` в csproj, `DOTNET_ROLL_FORWARD`) — при обновлении базового образа patch-версия runtime меняется без пересборки.
- **Umbraco:** пакеты Umbraco — обычные NuGet-зависимости, попадают в deps.json; копирование DLL в `bin` «как в Umbraco 8» в новом Umbraco не работает. Конфликты версий пакетов (например, разные `Newtonsoft.Json`/`Examine`) проявляются как `FileLoadException` при старте.

> [!tip] Архитектору
> Модель загрузки определяет, возможны ли плагины, «горячая» замена модулей и несколько версий библиотеки в процессе. Если требуется изоляция — закладывай ALC или отдельный процесс в архитектуру с самого начала.

## 9. Практическое задание

1. Запусти код из п. 5. Затем добавь ссылку на любой NuGet-пакет (например, `Humanizer`), используй его в отдельном методе, сделай `dotnet publish`, удали DLL пакета из папки publish и запусти — получишь `FileNotFoundException` и увидишь `[resolving]` перед падением.
2. Включи трассировку загрузчика: `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x4:4 -- dotnet app.dll` (ключ `0x4` = Loader ⚠️ проверь маску в документации) и открой в PerfView.
3. Сравни `app.deps.json` и вывод TPA.
4. Поменяй `runtimeconfig.json` на несуществующую версию фреймворка и изучи сообщение hostfxr; затем `DOTNET_ROLL_FORWARD=LatestMajor`.

## 10. Senior/Lead вопросы

- Как runtime выбирает версию shared framework и что такое roll-forward?
- Почему в Default ALC нельзя иметь две версии одной сборки и как это обойти?
- Что ломается при переходе на single-file и NativeAOT в коде, который грузит сборки?
- Как бы ты расследовал `FileLoadException` в production-контейнере?

## 11. Официальные источники

- [BOTR — (Assembly) Binder](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/README.md)
- [Default probing](https://learn.microsoft.com/en-us/dotnet/core/dependency-loading/default-probing)
- [Understanding AssemblyLoadContext](https://learn.microsoft.com/en-us/dotnet/core/dependency-loading/understanding-assemblyloadcontext)
- [Collect detailed assembly loading information](https://learn.microsoft.com/en-us/dotnet/core/dependency-loading/collect-details)
- [Framework-dependent apps roll forward](https://learn.microsoft.com/en-us/dotnet/core/versions/selection)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/assemblyloadcontext|AssemblyLoadContext]] · [[01 — CLR Architecture/Topics/metadata|Metadata]]
- [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent|Self-contained vs Framework-dependent]] · [[07 — Compilation and Deployment/Topics/single-file-deployment|Single-file]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
