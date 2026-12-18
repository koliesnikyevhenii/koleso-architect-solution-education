---
title: "Trimming"
status: not-started
difficulty: advanced
estimated_hours: 1.5
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Trimming

> [!summary] Коротко
> Trimming — статический mark-and-sweep по IL всего приложения: от корней (entry point, явные дескрипторы) ILLink помечает достижимые типы/методы/поля и удаляет остальное. Корректность держится на **data-flow анализе** reflection-паттернов и аннотациях `DynamicallyAccessedMembers`/`RequiresUnreferencedCode`; там, где анализ бессилен, выдаются предупреждения IL2xxx. Native AOT использует тот же анализ внутри ILC. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> «0 trim warnings» — это **контракт библиотеки**, а не свойство приложения. Политика для платформенной команды: внутренние NuGet-пакеты публикуются с `IsTrimmable`/`IsAotCompatible`, предупреждения — ошибки в CI. Иначе AOT/trimming для сервисов останется недостижимым.

## 1. Что это такое

`<PublishTrimmed>true</PublishTrimmed>` (только для self-contained) запускает **ILLink** (`Microsoft.NET.ILLink.Tasks`, наследник Mono.Linker) после компиляции и перед R2R/упаковкой. Он переписывает сборки, оставляя только используемое.

Режимы (`TrimMode`):
- `full` — по умолчанию с .NET 7 (и обязательно в Native AOT): тримятся все сборки на уровне членов;
- `partial` — тримятся только сборки, явно помеченные `IsTrimmable` (атрибут `[assembly: AssemblyMetadata("IsTrimmable", "True")]`), остальные сохраняются целиком;
- `copyused` (ранние версии) — удаляются только неиспользуемые сборки целиком.

Предупреждения: `IL2026` (вызов `[RequiresUnreferencedCode]`), `IL2055/2060` (generic через reflection), `IL2070–IL2075`, `IL2087–IL2091` (несоответствие `DynamicallyAccessedMembers`), `IL2104` (сборка с предупреждениями при `TrimmerSingleWarn`), `IL3000`/`IL3001` (single-file), `IL3050` (AOT, `RequiresDynamicCode`).

## 2. Зачем это нужно

- Размер self-contained приложения падает с ~70 МБ до 10–20 МБ ⚠️ (зависит от используемых частей BCL) → меньше слой образа, быстрее pull при холодном масштабировании.
- Обязательная часть Native AOT и мобильных/WASM сценариев.
- Симптомы непонимания: после trimming `MissingMethodException` в рантайме при работе DI/сериализации, «пропавшие» свойства в JSON, падение конфигурационного binder'а — всё это reflection без аннотаций.

## 3. Как работает под капотом

1. **Корни:** entry point; сборки в `TrimmerRootAssembly`; дескрипторы `ILLink.Descriptors.xml` (embedded resource); `[DynamicDependency]`; для библиотек в `partial` — все публичные API нетримируемых сборок.
2. **Marking:** очередь рабочих элементов; для каждого помеченного метода ILLink сканирует IL: `call`/`newobj`/`ldfld`/`ldtoken` → помечает цели; виртуальные методы помечаются, если помечен тип и базовый слот; интерфейсные реализации — если интерфейс используется.
3. **Data-flow анализ** (intraprocedural, с аннотациями на границах): отслеживает значения типа `System.Type`/`string`, пришедшие в API reflection. `typeof(Foo).GetMethod("Bar")` с константами — известен, `Bar` сохраняется. `Type.GetType(userInput)` — неизвестен → IL2057. Параметр с `[DynamicallyAccessedMembers(PublicMethods)]` переносит требование на вызывающий код.
4. **Feature switches / substitutions:** свойство, привязанное к `RuntimeHostConfigurationOption` (или атрибутом `[FeatureSwitchDefinition]`, .NET 9+), заменяется константой → ветки `if (Feature.IsSupported)` удаляются целиком. Так работают `InvariantGlobalization`, `EventSourceSupport`, `UseSystemResourceKeys`, `JsonSerializerIsReflectionEnabledByDefault`, `MetricsSupport` и др. `[FeatureGuard]` (.NET 9) позволяет анализатору понимать, что ветка безопасна ⚠️.
5. **Sweep:** удаление непомеченного, переписывание сборок (`Mono.Cecil`), удаление пустых сборок.

Анализаторы (`EnableTrimAnalyzer`, включается `IsTrimmable`/`PublishTrimmed`/`IsAotCompatible`) выдают те же предупреждения в IDE во время build — без публикации.

## 4. История и сравнение платформ

- **Mono/Xamarin linker** — исторический источник (iOS требовал линковки ради размера).
- **.NET Core 3.0** — `PublishTrimmed` (preview, только целые сборки).
- **.NET 5** — member-level trimming (`TrimMode=link`), первые аннотации в BCL.
- **.NET 6** — BCL полностью аннотирована, trim analyzers, «trimming supported» для console.
- **.NET 7** — `full` по умолчанию, предупреждения не сгруппированы при `TrimmerSingleWarn=false`.
- **.NET 8** — `IsAotCompatible`; ASP.NET Core Minimal API тримится при AOT.
- **.NET 9** — `[FeatureSwitchDefinition]`, `[FeatureGuard]`.
- **.NET Framework** — trimming не существует.
- **Не поддерживаются** официально: WPF, WinForms (WinForms — экспериментально ⚠️), MVC/Razor runtime compilation.

## 5. Пример C# / IL

```csharp
using System.Diagnostics.CodeAnalysis;

// IL2057/IL2026-класс: имя типа неизвестно статически
static object CreateUnsafe(string typeName) =>
    Activator.CreateInstance(Type.GetType(typeName)!)!;

// Безопасно: аннотация «переносит» требование на вызывающий код
static object CreateSafe(
    [DynamicallyAccessedMembers(DynamicallyAccessedMemberTypes.PublicParameterlessConstructor)] Type t)
    => Activator.CreateInstance(t)!;

// Явный контракт для API, которое нельзя сделать безопасным
[RequiresUnreferencedCode("Scans assemblies for handlers; use the source-generated registry instead.")]
static IEnumerable<Type> ScanHandlers() =>
    AppDomain.CurrentDomain.GetAssemblies().SelectMany(a => a.GetTypes())
             .Where(t => t.Name.EndsWith("Handler"));

Console.WriteLine(CreateSafe(typeof(Greeter)));

class Greeter { public override string ToString() => "hi"; }

// Feature switch (.NET 9+): ветка удаляется при значении false
static class Features
{
    [FeatureSwitchDefinition("Contoso.Telemetry.IsEnabled")]
    internal static bool TelemetryEnabled =>
        AppContext.TryGetSwitch("Contoso.Telemetry.IsEnabled", out var on) ? on : true;
}
```

```xml
<ItemGroup>
  <RuntimeHostConfigurationOption Include="Contoso.Telemetry.IsEnabled" Value="false" Trim="true" />
</ItemGroup>
```

Наблюдение: `dotnet publish -c Release -r win-x64 --self-contained -p:PublishTrimmed=true -p:TrimmerSingleWarn=false` — предупреждения на `CreateUnsafe` и вызовах `ScanHandlers`; `CreateSafe` чистый. В ILSpy опубликованной сборки нет кода внутри `if (Features.TelemetryEnabled)`.

## 6. Схема

```mermaid
flowchart TB
    ROOTS["Roots: Main, descriptors, DynamicDependency, root assemblies"] --> Q["Mark queue"]
    Q --> SCAN["Scan IL of marked method"]
    SCAN --> DF{"Reflection call?"}
    DF -- "known constant / annotated" --> MARK["Mark target members"]
    DF -- "unknown value" --> WARN["IL2xxx warning"]
    SCAN --> SUB["Feature switch substitution: constant fold branches"]
    MARK --> Q
    SUB --> Q
    Q --> SWEEP["Sweep: remove unmarked, rewrite assemblies"]
```

## 7. Частые ошибки

- `SuppressTrimAnalysisWarnings=true` / `NoWarn IL2026` «чтобы собралось» — переносит отказ в рантайм.
- Смотреть только на `IL2104` («assembly X produced trim warnings») и не включить `TrimmerSingleWarn=false`.
- `TrimmerRootAssembly` на половину зависимостей — размер растёт, а реальная проблема (reflection без аннотаций) остаётся.
- Тестировать только Debug/JIT-сборку — trimming применяется на publish; нужен e2e-тест опубликованного артефакта.
- Сериализация через reflection (Newtonsoft, STJ без контекста) — частая причина пустых объектов.

## 8. Применение в проектах

- **ASP.NET Core:** trimming оправдан почти только вместе с Native AOT; для обычного JIT-деплоя в контейнер выигрыш (≈десятки МБ слоя) редко стоит рисков.
- **Микросервисы:** платформенные библиотеки (логирование, outbox, клиенты) должны быть `IsAotCompatible` — это открывает AOT для сервисов. Проверяй в CI отдельным проектом-«тестером», который ссылается на библиотеку с `PublishAot`.
- **Umbraco:** **не тримится** — сканирование типов (`TypeLoader`), композеры, плагины, Razor views, NPoco/EF Core. Не пытаться.

## 9. Практическое задание

1. Консольное приложение с `Newtonsoft.Json` + `System.Text.Json` (reflection) + `Activator.CreateInstance(Type.GetType(...))`.
2. Опубликуй `-p:PublishTrimmed=true -p:TrimmerSingleWarn=false`, запиши все IL-предупреждения, запусти бинарник — что падает?
3. Исправь: STJ source generator, аннотации DAM, `[DynamicDependency]`. Добейся 0 предупреждений.
4. Сравни размер publish с `PublishTrimmed=false`.
5. Добавь собственный feature switch и проверь в ILSpy, что ветка удалена.
Практика по паттернам — в [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|уроке 10 курса Метапрограммирование]].

## 10. Senior/Lead вопросы

- Как ILLink понимает, что `typeof(Foo).GetProperty("Bar")` безопасен, а `GetType(name)` — нет?
- Чем `DynamicallyAccessedMembers` отличается от `DynamicDependency` и когда что использовать?
- Как feature switches уменьшают размер без изменения кода вызывающих?
- Как построить политику trim-совместимости для внутренних NuGet-пакетов?

## 11. Официальные источники

- [Trim self-contained deployments](https://learn.microsoft.com/en-us/dotnet/core/deploying/trimming/trim-self-contained)
- [Prepare .NET libraries for trimming](https://learn.microsoft.com/en-us/dotnet/core/deploying/trimming/prepare-libraries-for-trimming)
- [Trimming options](https://learn.microsoft.com/en-us/dotnet/core/deploying/trimming/trimming-options)
- [Trim warnings reference](https://learn.microsoft.com/en-us/dotnet/core/deploying/trimming/trim-warnings)
- [ILLink docs в dotnet/runtime](https://github.com/dotnet/runtime/tree/main/docs/tools/illink)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/native-aot]] · [[07 — Compilation and Deployment/Topics/reflection-internals]] · [[07 — Compilation and Deployment/Topics/single-file-deployment]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Метапрограммирование — урок 10]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю mark-and-sweep ILLink и data-flow анализ reflection.
- [ ] Исправил реальные IL2xxx предупреждения, а не подавил их.
- [ ] Реализовал feature switch и проверил удаление кода.
- [ ] Могу сформулировать политику trim/AOT-совместимости для библиотек команды.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
