---
title: "Native AOT"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Native AOT

> [!summary] Коротко
> Native AOT — режим публикации, в котором ILC (ILCompiler) выполняет whole-program анализ IL всего приложения, компилирует достижимый код через RyuJIT в объектный файл и линкует его вместе с компактным NativeAOT runtime (GC, исключения, type system) в один нативный исполняемый файл без JIT. Плата — закрытый мир: всё, что не видно статически, должно быть объявлено заранее. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Native AOT — это **ограничение на всю цепочку зависимостей**, а не флаг в csproj. Его стоит выбирать, когда startup/RSS/размер образа — бизнес-метрика (serverless, scale-to-zero, CLI, sidecar, edge-устройства), и только после аудита библиотек на `IsAotCompatible`.

## 1. Что это такое

`<PublishAot>true</PublishAot>` + `dotnet publish -r <rid>` → один файл (`app.exe` / `app`) плюс опционально символы (`.pdb` / `.dbg`). Внутри:
- **машинный код** всех достижимых методов, включая используемые части BCL;
- **предвычисленные структуры type system** — `MethodTable` для каждого используемого типа, vtables, interface maps, статические поля, «frozen» объекты (строковые литералы, иногда предынициализированные статики);
- **reflection metadata** — только для того, что было явно или неявно запрошено;
- **NativeAOT runtime** (исторически CoreRT): тот же GC, что и в CoreCLR, но свой минимальный VM без JIT, загрузчика сборок и Reflection.Emit.

`RuntimeFeature.IsDynamicCodeSupported` возвращает `false`; вызовы API, помеченных `[RequiresDynamicCode]`, дают предупреждение IL3050 на сборке и `PlatformNotSupportedException` (или деградацию в интерпретатор) в рантайме.

## 2. Зачем это нужно

- **Холодный старт** десятки миллисекунд вместо сотен: нет JIT, нет загрузки сборок, нет построения `MethodTable` на лету.
- **Меньше RSS**: нет JIT, кэшей метаданных и IL в памяти. Плотнее упаковка pod'ов, дешевле Lambda по GB-s.
- **Маленький образ**: `runtime-deps` (chiseled) базовый образ + один бинарник, без `aspnet` runtime.
- **Нет зависимости от установленного runtime** и меньшая поверхность атаки (нет JIT → нельзя сгенерировать код в процессе).

Симптомы непонимания модели: «на dev работало, в AOT-бинарнике `MissingMetadataException`/`NotSupportedException`»; JSON сериализует `{}`; DI не находит сервис, зарегистрированный через сканирование сборок.

## 3. Как работает под капотом

Пайплайн (MSBuild targets пакета `Microsoft.DotNet.ILCompiler` + `runtime.<rid>.Microsoft.DotNet.ILCompiler`):

1. **Roslyn** компилирует проект как обычно → IL-сборки.
2. **ILC** загружает все сборки (своя реализация type system — `ILCompiler.TypeSystem`, тот же код, что у crossgen2) и строит **граф зависимостей** (DependencyAnalysisFramework): от корней (`Main`, `[DynamicDependency]`, rd.xml/ILLink descriptors, `[UnmanagedCallersOnly]` exports) рекурсивно добавляет методы, типы, generic-инстанциации, vtable-слоты.
3. **Scanner** (быстрый проход) вычисляет полный набор; затем **compilation**: каждый метод передаётся RyuJIT через JIT-EE интерфейс, где ILC играет роль «VM». Data-flow анализ trimming встроен — ILC выдаёт те же предупреждения IL2xxx, что ILLink, плюс IL3xxx.
4. Генерируется **объектный файл** (`.obj`/`.o`) с кодом и данными (MethodTable, GC info, unwind info, metadata blob).
5. **Платформенный линкер** (`link.exe` из MSVC Build Tools на Windows, `clang`/`ld` на Linux, Xcode toolchain на macOS) линкует объект с `Runtime.WorkstationGC.lib`/`libRuntime.*.a`, bootstrapper'ом и системными библиотеками.

Следствия «закрытого мира»:
- **Generics:** все инстанциации над value types должны быть видны статически. `typeof(List<>).MakeGenericType(typeof(MyStruct))` для невиденного сочетания — исключение в рантайме. Для reference types используется shared canonical код (`__Canon`), поэтому они проще.
- **Reflection** работает, но metadata есть только для «отмеченного» — через `DynamicallyAccessedMembers`, `typeof(T)` в достижимом коде и т.п.
- **Reflection.Emit / `Assembly.Load(bytes)` / `AssemblyLoadContext` для плагинов** — не поддерживаются.
- **`Expression.Compile()`** переключается на интерпретатор (`System.Linq.Expressions.Interpreter`).
- **Built-in COM** не поддерживается — только `ComWrappers`/COM source generator; C++/CLI — нет.
- **Кросс-компиляция по ОС невозможна** (нужен линкер целевой платформы); кросс-архитектура (x64 → arm64) возможна при наличии toolchain.

Ключевые MSBuild-свойства:

| Свойство | Эффект |
|---|---|
| `PublishAot` | включает ILC при `publish` и AOT-анализаторы при `build` |
| `IsAotCompatible` | для библиотек: включает анализаторы trim/AOT/single-file |
| `OptimizationPreference` | `Size` или `Speed` |
| `IlcInstructionSet` | целевой ISA, например `native` или `x86-x64-v3` ⚠️ (точный синтаксис — в docs) |
| `InvariantGlobalization` | без ICU: −ICU данных, но без культур |
| `StackTraceSupport=false`, `UseSystemResourceKeys=true` | меньше размер, хуже диагностика |
| `StripSymbols` | на Linux символы выносятся в `.dbg` (по умолчанию `true` с .NET 8) |
| `UseOptimizedPublish` | .NET 11: opt-in быстрый publish без полного build chain; по умолчанию с .NET 12 |

ASP.NET Core в AOT опирается на source generators вместо reflection: **Request Delegate Generator** (Minimal API), **configuration binding generator**, **System.Text.Json `JsonSerializerContext`**, `[LoggerMessage]`, `[OptionsValidator]`. `WebApplication.CreateSlimBuilder()` убирает тяжёлые по умолчанию фичи (HTTPS config, IIS, EventLog и т.п.).

**.NET 11:** interface dispatch идёт через общий patchable dispatch helper (меньше размер call sites, выше throughput); generic virtual methods — через dispatch cells; `Assembly.GetCallingAssembly()` работает при наличии stack trace data. Источник: [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime).

## 4. История и сравнение платформ

- **.NET Native (UWP, 2015)** — первый AOT для UWP, закрытый toolchain, rd.xml.
- **CoreRT (2016–2020)** — экспериментальный open-source runtime; переехал в `runtimelab` как NativeAOT.
- **.NET 7** — Native AOT официально для console apps (Windows/Linux).
- **.NET 8** — ASP.NET Core (Minimal API, gRPC, Worker Service), macOS, Linux Arm64; `IsAotCompatible`.
- **.NET 9–10** — меньше размер, iOS/MacCatalyst на NativeAOT (вместо Mono AOT) ⚠️, file-based apps с AOT по умолчанию в .NET 10 ⚠️.
- **.NET 11** — dispatch helper, CLI `dotnet` сам на AOT, `UseOptimizedPublish`.
- **.NET Framework** — аналога нет (NGen всё равно требует JIT/CLR и IL).
- **Mono AOT** (Xamarin, Blazor WASM AOT) — отдельная реализация с режимом full-AOT + интерпретатор.

## 5. Пример C# / IL

```csharp
using System.Diagnostics.CodeAnalysis;
using System.Text.Json;
using System.Text.Json.Serialization;

var order = new Order(42, "EUR", 199.90m);

// 1) Reflection-сериализация: IL2026/IL3050 при PublishAot — metadata может быть урезана
// Console.WriteLine(JsonSerializer.Serialize(order));

// 2) AOT-safe: метаданные сериализации сгенерированы на этапе компиляции
Console.WriteLine(JsonSerializer.Serialize(order, AppJson.Default.Order));

// 3) Динамический generic — работает под JIT, в AOT только если инстанциация видна статически
Type t = typeof(List<>).MakeGenericType(typeof(int)); // List<int> скорее всего уже в графе
Console.WriteLine(Activator.CreateInstance(t));

static void CreateByName([DynamicallyAccessedMembers(DynamicallyAccessedMemberTypes.PublicParameterlessConstructor)] Type type)
    => Activator.CreateInstance(type); // аннотация сообщает ILC: сохрани конструктор

public record Order(int Id, string Currency, decimal Amount);

[JsonSerializable(typeof(Order))]
internal partial class AppJson : JsonSerializerContext;
```

Наблюдение: `dotnet publish -c Release -r win-x64 -p:PublishAot=true` с раскомментированной строкой 1 выдаёт `IL2026`/`IL3050`; без неё — 0 предупреждений. Размер бинарника и список включённых типов смотри через `-p:IlcGenerateMapFile=true` ⚠️ / `-p:IlcGenerateMstatFile=true` + [sizoscope](https://github.com/MichalStrehovsky/sizoscope).

## 6. Схема

```mermaid
flowchart TB
    CS["C# + source generators"] --> R["Roslyn → IL assemblies"]
    R --> ILC["ILC: dependency graph from roots"]
    ILC --> SC["Scanner + trim data-flow: IL2xxx / IL3xxx"]
    SC --> JIT["RyuJIT as AOT codegen via JIT-EE interface"]
    JIT --> OBJ["object file: code + MethodTables + GC info + metadata"]
    OBJ --> LNK["platform linker: link.exe / clang"]
    RT["NativeAOT runtime lib: GC, EH, type loader"] --> LNK
    LNK --> EXE["single native executable"]
```

## 7. Частые ошибки

- Подавлять IL2026/IL3050 через `NoWarn` вместо исправления — проблема переедет в рантайм.
- Проверять AOT только `dotnet run` (это JIT!) — тестировать нужно опубликованный бинарник, в CI.
- Забыть про MSVC Build Tools/clang в build-агенте или пытаться собрать Linux-бинарник на Windows.
- Ожидать, что EF Core полностью AOT-совместим: precompiled queries/compiled models — экспериментальная зона ⚠️, проверяй текущую версию EF.
- Сравнивать размер с self-contained JIT без `InvariantGlobalization`/`OptimizationPreference` — разные настройки дают разницу в разы.

## 8. Применение в проектах

- **ASP.NET Core:** Minimal API + `CreateSlimBuilder` + STJ source gen + Dapper AOT/raw ADO.NET; без MVC controllers и Razor Pages (не поддерживались в AOT по .NET 10 включительно; ⚠️ перепроверь матрицу для .NET 11), SignalR — с ограничениями ⚠️.
- **Микросервисы:** образ `mcr.microsoft.com/dotnet/runtime-deps:11.0-noble-chiseled` ⚠️ (проверь тег), non-root, распределённый трейсинг через OpenTelemetry (AOT-совместим). Хорош для sidecar/proxy, webhook-обработчиков, consumers с scale-to-zero.
- **Umbraco:** не применим к CMS-хосту. Применим к **сопутствующим** сервисам: импорт-утилиты, webhook-приёмники, CLI для uSync/миграций.

## 9. Практическое задание

1. `dotnet new webapiaot -n AotApi -f net11.0`; опубликуй `-r win-x64` (или `linux-x64` в WSL/контейнере).
2. Добавь эндпоинт, сериализующий тип **без** `JsonSerializable` — посмотри предупреждение и поведение бинарника.
3. Собери `-p:IlcGenerateMstatFile=true`, открой `.mstat` в sizoscope: какие пространства имён занимают больше всего места? Повтори с `OptimizationPreference=Size` и `InvariantGlobalization=true`.
4. Сравни startup и RSS с JIT-вариантом (см. [[07 — Compilation and Deployment/Topics/jit-vs-aot]] п. 9).
5. Собери Docker-образ на `runtime-deps` chiseled, сравни размер с образом на `aspnet`.

## 10. Senior/Lead вопросы

- Чем ILC отличается от ILLink + crossgen2 и почему ему нужен платформенный линкер?
- Почему `MakeGenericType` над value type опасен в AOT, а над reference type — нет?
- Как организовать в CI гарантию, что сервис остаётся AOT-совместимым?
- Какие зависимости вашего стека (ORM, mapper, DI-сканирование, логгер) блокируют AOT и чем их заменить?

## 11. Официальные источники

- [Native AOT deployment overview](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/)
- [ASP.NET Core support for Native AOT](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/native-aot)
- [Introduction to AOT warnings](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/fixing-warnings)
- [NativeAOT docs в dotnet/runtime](https://github.com/dotnet/runtime/tree/main/src/coreclr/nativeaot/docs)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/trimming]] · [[07 — Compilation and Deployment/Topics/crossgen2]] · [[07 — Compilation and Deployment/Topics/source-generators]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Метапрограммирование — урок 10: Native AOT и trimming на практике]]
- [[11 — Practical Labs/14--native-aot-vs-jit]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю пайплайн ILC → RyuJIT → object → linker без заметки.
- [ ] Опубликовал AOT-сервис, разобрал .mstat и привёл размер к осознанному.
- [ ] Знаю список того, что не работает в AOT, и альтернативы для каждого пункта.
- [ ] Могу оценить AOT-готовность реального сервиса по зависимостям.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
