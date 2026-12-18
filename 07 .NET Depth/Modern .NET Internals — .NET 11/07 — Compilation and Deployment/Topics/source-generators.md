---
title: "Source Generators"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Source Generators

> [!summary] Коротко
> Source generator — плагин Roslyn, который во время компиляции читает синтаксис и семантическую модель проекта и **добавляет новые C#-файлы** в компиляцию (изменять существующий код нельзя). Результат — обычный IL, видимый trimming'у и Native AOT. Это механизм, которым .NET переносит работу reflection/emit из рантайма в compile time: STJ, Regex, LoggerMessage, LibraryImport, RDG, configuration binder. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Source generators — стратегический инструмент для **AOT-готовности и быстрого старта** платформы. Но это код, исполняющийся в компиляторе и IDE: плохо написанный генератор замедляет каждое нажатие клавиши у всей команды. Ставьте требования к инкрементальности и тестам так же, как к продакшн-коду.

## 1. Что это такое

Генератор — класс в netstandard2.0-сборке, реализующий `IIncrementalGenerator` (Roslyn 4.0+, .NET 6 SDK) с атрибутом `[Generator]`. Поставляется как analyzer: `analyzers/dotnet/cs/MyGen.dll` в NuGet или `ProjectReference` с `OutputItemType="Analyzer" ReferenceOutputAssembly="false"`.

Контракт:
- вход — `Compilation`, `AdditionalTexts`, `AnalyzerConfigOptions` (MSBuild-свойства через `CompilerVisibleProperty`), `ParseOptions`;
- выход — `AddSource(hintName, SourceText)` и диагностики;
- нельзя менять существующие деревья, нельзя видеть вывод других генераторов (все работают «параллельно» на исходной компиляции).

Старый `ISourceGenerator` (.NET 5) устарел — он перезапускался на каждое изменение и убивал производительность IDE.

## 2. Зачем это нужно

- **Перенос reflection в compile time:** сериализаторы, маппинг, DI-регистрация → быстрее старт, нет аллокаций reflection, совместимость с trimming/AOT.
- **Устранение boilerplate:** `INotifyPropertyChanged`, strongly-typed IDs, `[LoggerMessage]`.
- **Interop:** `[LibraryImport]`, `[GeneratedComInterface]` — маршалинг генерируется как C# вместо runtime IL-стабов.
- Симптомы проблем: IDE «думает» секунды после каждого символа (неинкрементальный генератор), `CS8785` (generator threw exception), сгенерированный код не обновляется (кэширование на несравнимых моделях).

## 3. Как работает под капотом

**Incremental pipeline** — декларативный граф узлов поверх `IncrementalGeneratorInitializationContext`:

```text
SyntaxProvider.ForAttributeWithMetadataName("My.GenerateAttribute", predicate, transform)
   → IncrementalValuesProvider<Model>      // кэшируется по равенству Model
   → .Combine(CompilationProvider / AnalyzerConfigOptionsProvider)
   → RegisterSourceOutput(...)             // вызывается только для изменившихся моделей
```

Ключевые механизмы:
1. **Predicate** (синтаксический, дешёвый) вызывается на каждом изменении дерева, но только для изменившихся файлов.
2. **`ForAttributeWithMetadataName`** (Roslyn 4.3+) использует индекс атрибутов компилятора — в десятки раз дешевле, чем `CreateSyntaxProvider` со своим поиском ⚠️ (по замерам Roslyn-команды).
3. **Transform** получает `SemanticModel` и должен вернуть **equatable модель** (record из строк/примитивов/`EquatableArray`), а не `ISymbol`/`SyntaxNode`: узлы кэшируются по `Equals`, и если модель держит символы — кэш не работает никогда, плюс удерживается вся старая компиляция в памяти.
4. Driver (`GeneratorDriver`) хранит состояние между компиляциями (в IDE — между нажатиями) и пересчитывает только «грязные» узлы.
5. Сгенерированные деревья добавляются в компиляцию **до** binding'а пользовательского кода → partial-классы, сгенерированные методы видны компилятору как обычный код; дальше обычный emit IL.

**Interceptors** (C# 12 experimental → стабилизированы в .NET 9 SDK/C# 13 через `InterceptorsNamespaces` ⚠️; .NET 10 — новая форма `InterceptableLocation`): генератор может «перехватить» конкретный call site и подменить вызов на сгенерированный метод — так RDG и config binder заменяют `app.MapGet(...)` / `config.Bind(...)` без изменения пользовательского кода.

## 4. История и сравнение платформ

- **.NET Framework эпоха:** T4-шаблоны, PostSharp/Fody (IL weaving после компиляции), Reflection.Emit в рантайме.
- **.NET 5 / C# 9:** `ISourceGenerator`.
- **.NET 6:** `IIncrementalGenerator`; STJ source gen, `[LoggerMessage]`.
- **.NET 7:** `[GeneratedRegex]`, `[LibraryImport]`, `ForAttributeWithMetadataName`.
- **.NET 8:** RDG для Minimal API, configuration binding generator, `[GeneratedComInterface]`, `[OptionsValidator]`, interceptors (preview).
- **.NET 9–11:** стабилизация interceptors ⚠️, больше генераторов в BCL/ASP.NET Core; runtime-библиотеки .NET 11 сами собраны с runtime-async.
- **Отличие от IL weaving** (Fody): генератор не может менять существующий код, но прозрачен для отладки и IDE.

## 5. Пример C# / IL

```csharp
// --- Generator (netstandard2.0 project) ---
using System.Linq;
using Microsoft.CodeAnalysis;

[Generator]
public sealed class ToStringGenerator : IIncrementalGenerator
{
    public void Initialize(IncrementalGeneratorInitializationContext ctx)
    {
        var models = ctx.SyntaxProvider.ForAttributeWithMetadataName(
            "Demo.AutoToStringAttribute",
            predicate: static (node, _) => node is Microsoft.CodeAnalysis.CSharp.Syntax.ClassDeclarationSyntax,
            transform: static (c, _) =>
            {
                var type = (INamedTypeSymbol)c.TargetSymbol;
                var props = type.GetMembers().OfType<IPropertySymbol>()
                                .Select(p => p.Name).ToArray();
                // Equatable model: только строки, без ISymbol
                return new Model(type.ContainingNamespace.ToDisplayString(), type.Name, string.Join(",", props));
            });

        ctx.RegisterSourceOutput(models, static (spc, m) =>
        {
            var body = string.Join(" + \", \" + ", m.Props.Split(',').Select(p => $"\"{p}=\" + {p}"));
            spc.AddSource($"{m.Name}.ToString.g.cs",
                $"namespace {m.Ns}; partial class {m.Name} {{ public override string ToString() => {body}; }}");
        });
    }

    private sealed record Model(string Ns, string Name, string Props);
}

// --- Consumer ---
// [AutoToString] public partial class Order { public int Id { get; set; } public string Sku { get; set; } = ""; }
```

Наблюдение: `<EmitCompilerGeneratedFiles>true</EmitCompilerGeneratedFiles>` → файлы в `obj/Debug/net11.0/generated/`. В IL нет следа генератора — обычный метод `ToString`. Тесты генератора — `CSharpGeneratorDriver.Create(gen).RunGenerators(compilation)` + проверка `GetRunResult()` и `TrackedSteps` на кэширование (`IncrementalStepRunReason.Cached`).

## 6. Схема

```mermaid
flowchart LR
    SRC["User .cs files"] --> P["Parse → syntax trees"]
    P --> FAWMN["ForAttributeWithMetadataName: attribute index"]
    FAWMN --> TR["Transform → equatable Model"]
    TR --> CACHE{"Model equal to previous?"}
    CACHE -- yes --> SKIP["cached: no output work"]
    CACHE -- no --> OUT["RegisterSourceOutput → AddSource"]
    OUT --> COMP["Compilation + generated trees"]
    P --> COMP
    COMP --> EMIT["Bind + emit IL"]
```

## 7. Частые ошибки

- Хранить `ISymbol`/`SyntaxNode`/`Compilation` в модели — ломает кэш и течёт памятью в IDE.
- `CompilationProvider.Combine(...)` на верхнем уровне — пересчёт всего на каждое нажатие.
- Целить генератор в `net8.0` — он должен быть `netstandard2.0` (грузится в компилятор/VS).
- Зависимости генератора (Newtonsoft и т.п.) без упаковки в `analyzers/` — `CS8784`.
- Генерировать код, требующий reflection, — теряется смысл для AOT.

## 8. Применение в проектах

- **ASP.NET Core:** включай STJ `JsonSerializerContext` (+ `TypeInfoResolver`), `[LoggerMessage]`, `[GeneratedRegex]`, `[OptionsValidator]` — меньше старт и аллокации даже без AOT.
- **Микросервисы:** общий генератор платформы для strongly-typed IDs, регистрации handlers, контрактов сообщений (версионирование схем) — убирает сканирование сборок на старте.
- **Umbraco:** Umbraco ModelsBuilder — генерация моделей контента (режимы `SourceCodeManual`/`SourceCodeAuto` — генерирует файлы, не Roslyn SG ⚠️); собственные SG подходят для маппинга content → DTO в headless API.

Практика построения генератора с тестами — [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|урок 09 курса Метапрограммирование]].

## 9. Практическое задание

1. Реализуй генератор из примера; добавь unit-тест с `CSharpGeneratorDriver` и проверкой, что второй запуск без изменений даёт `Cached` для всех шагов (`trackIncrementalGeneratorSteps: true`).
2. Сломай кэширование (положи `INamedTypeSymbol` в модель) — увидь `Modified` в шагах.
3. В реальном API включи `EmitCompilerGeneratedFiles` и прочти, что генерирует RDG для одного `MapGet` и STJ для одного DTO.
4. Замерь `dotnet build -bl` → Analyzer/Generator timings (в binlog: `/p:ReportAnalyzer=true`).

## 10. Senior/Lead вопросы

- Почему модель инкрементального генератора обязана быть equatable?
- Чем interceptors отличаются от обычного генератора и почему это важно для RDG?
- Как source generators связаны с trimming и Native AOT?
- Когда генератор хуже runtime-решения (сложность, время сборки, поддержка)?

## 11. Официальные источники

- [Incremental generators (Roslyn docs)](https://github.com/dotnet/roslyn/blob/main/docs/features/incremental-generators.md)
- [Incremental generators cookbook](https://github.com/dotnet/roslyn/blob/main/docs/features/incremental-generators.cookbook.md)
- [Interceptors](https://github.com/dotnet/roslyn/blob/main/docs/features/interceptors.md)
- [Source generators overview](https://learn.microsoft.com/en-us/dotnet/csharp/roslyn-sdk/source-generators-overview)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[01 — CLR Architecture/Topics/roslyn-compiler]]
- [[07 — Compilation and Deployment/Topics/libraryimport]] · [[07 — Compilation and Deployment/Topics/native-aot]] · [[07 — Compilation and Deployment/Topics/reflection-internals]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|Метапрограммирование — урок 09]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю incremental pipeline и роль equatable моделей.
- [ ] Написал генератор с тестом на кэширование.
- [ ] Знаю, какие генераторы .NET/ASP.NET Core заменяют reflection, и включил их в проекте.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
