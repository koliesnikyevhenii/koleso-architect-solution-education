[[08 — Runtime Code Generation — DynamicMethod и IL Emit|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Выбор подхода, Native AOT и trimming]]

# Урок 9 — Source Generators

> [!summary] Коротко
> **Source Generator** — плагин компилятора Roslyn, который во время сборки анализирует твой код и **добавляет новые C#-файлы** в компиляцию. Это метапрограммирование без рантайма: нет reflection, нет `Compile()`, нет Emit → **нулевая цена старта, скорость рукописного кода, полная совместимость с trimming и Native AOT**, а сгенерированный код можно прочитать и отладить. Так в современном .NET работают `System.Text.Json` (`JsonSerializerContext`), `[GeneratedRegex]`, `[LoggerMessage]`, биндинг конфигурации, Minimal API в AOT, Mapperly, Dapper.AOT. Писать нужно **incremental generators** (`IIncrementalGenerator`).

## Цель

Понимать модель incremental generators, написать генератор маппера `DbDataReader → T` по атрибуту, правильно упаковать, отладить и протестировать его; знать генераторы BCL, которые стоит включать в проектах.

## Термины

- **Roslyn** — компилятор C# как платформа ([[roslyn-compiler]], [[source-generators]]).
- **`IIncrementalGenerator`** — современный API генераторов; `ISourceGenerator` (v1) — устаревший, медленный в IDE.
- **Incremental pipeline** — цепочка `IncrementalValuesProvider<T>` с кэшированием по равенству значений.
- **`ForAttributeWithMetadataName`** — самый быстрый способ найти типы/члены с атрибутом.
- **Syntax vs Semantic model** — дерево синтаксиса (текст) vs символы (`INamedTypeSymbol`, типы, атрибуты).
- **Equatable model** — модель данных между стадиями должна сравниваться по значению, иначе кэширование не работает.
- **`RegisterPostInitializationOutput`** — добавить фиксированный код (например, атрибут-маркер).
- **Diagnostic** — ошибка/предупреждение, которое генератор выдаёт пользователю (`DiagnosticDescriptor`).
- **Interceptors** — механизм, позволяющий генератору подменить вызов метода в конкретном месте кода (используется в ASP.NET Core RDG, ConfigurationBinder, Dapper.AOT).

## Теория

### Где работает генератор

```mermaid
flowchart LR
    SRC["Твой код<br/>[GenerateReaderMapper] class Order"] --> ROS["Roslyn: parse + semantic model"]
    ROS --> GEN["Incremental generator<br/>найти → модель → сгенерировать"]
    GEN --> OUT["OrderReaderMapper.g.cs"]
    OUT --> ROS2["Компиляция вместе с твоим кодом"]
    ROS2 --> DLL["Сборка: обычный IL,<br/>без reflection в рантайме"]
```

### Incremental pipeline

```mermaid
flowchart LR
    A["SyntaxProvider.ForAttributeWithMetadataName<br/>(быстрый фильтр по атрибуту)"] --> B["transform: символ → MapperModel<br/>(только строки и примитивы!)"]
    B --> C{"Модель изменилась?<br/>Equals"}
    C -->|нет| SKIP["Кэш — генерация пропущена"]
    C -->|да| D["RegisterSourceOutput:<br/>сгенерировать текст"]
```

Генератор вызывается **на каждое нажатие клавиши в IDE**. Если модель содержит `ISymbol`, `SyntaxNode` или `ImmutableArray` (сравнение по ссылке), кэш никогда не срабатывает → тормозит Visual Studio/Rider.

### Генераторы BCL и экосистемы, которые стоит знать

| Генератор | Что заменяет | Как включить |
|---|---|---|
| `System.Text.Json` source gen | Reflection-сериализацию | `[JsonSerializable(typeof(Order))] partial class AppJsonContext : JsonSerializerContext` |
| `[GeneratedRegex]` (.NET 7) | `new Regex(...)` + интерпретацию | `[GeneratedRegex("...")] private static partial Regex Sku();` |
| `[LoggerMessage]` | `logger.LogInformation("...{X}", x)` с boxing и парсингом шаблона | `[LoggerMessage(Level = …, Message = "…")] static partial void Log…(ILogger l, …)` |
| Configuration binding (.NET 8) | Reflection-биндинг `IConfiguration` | `<EnableConfigurationBindingGenerator>true</EnableConfigurationBindingGenerator>` |
| `[OptionsValidator]` (.NET 8) | Reflection-валидация DataAnnotations | `[OptionsValidator] partial class MyOptionsValidator : IValidateOptions<MyOptions>` |
| Request Delegate Generator | Reflection в Minimal API | Включается при `PublishAot` / `<EnableRequestDelegateGenerator>` |
| `[LibraryImport]` | `[DllImport]` маршалинг в рантайме | [[libraryimport]] |
| Mapperly | AutoMapper (expression/reflection) | `[Mapper] partial class OrderMapper` |
| Dapper.AOT | Emit в Dapper | Пакет + атрибут `[DapperAot]` |

## Практика (C#)

### 1. Проект генератора

```xml
<!-- ReaderMapper.Generator.csproj -->
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>netstandard2.0</TargetFramework>   <!-- обязательно: так генератор грузится любой версией компилятора -->
    <LangVersion>latest</LangVersion>
    <Nullable>enable</Nullable>
    <IsRoslynComponent>true</IsRoslynComponent>
    <EnforceExtendedAnalyzerRules>true</EnforceExtendedAnalyzerRules>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.CodeAnalysis.CSharp" Version="4.*" PrivateAssets="all" />
  </ItemGroup>
</Project>
```

### 2. Генератор

```csharp
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Text;

[Generator]
public sealed class ReaderMapperGenerator : IIncrementalGenerator
{
    private const string AttributeName = "ReaderMapper.GenerateReaderMapperAttribute";

    private const string AttributeSource = """
        namespace ReaderMapper
        {
            [System.AttributeUsage(System.AttributeTargets.Class)]
            internal sealed class GenerateReaderMapperAttribute : System.Attribute { }
        }
        """;

    public void Initialize(IncrementalGeneratorInitializationContext context)
    {
        // 1. Атрибут-маркер добавляется в сборку пользователя
        context.RegisterPostInitializationOutput(ctx =>
            ctx.AddSource("GenerateReaderMapperAttribute.g.cs", SourceText.From(AttributeSource, Encoding.UTF8)));

        // 2. Найти классы с атрибутом и превратить в equatable-модель
        IncrementalValuesProvider<MapperModel> models = context.SyntaxProvider.ForAttributeWithMetadataName(
            AttributeName,
            predicate: static (node, _) => node is ClassDeclarationSyntax,
            transform: static (ctx, _) => MapperModel.From((INamedTypeSymbol)ctx.TargetSymbol));

        // 3. Сгенерировать код
        context.RegisterSourceOutput(models, static (spc, model) =>
            spc.AddSource($"{model.TypeName}ReaderMapper.g.cs", SourceText.From(Emit(model), Encoding.UTF8)));
    }

    private static string Emit(MapperModel m)
    {
        var sb = new StringBuilder();
        sb.AppendLine("// <auto-generated/>");
        sb.AppendLine("#nullable enable");
        if (m.Namespace.Length > 0) sb.AppendLine($"namespace {m.Namespace};");
        sb.AppendLine($"public static class {m.TypeName}ReaderMapper");
        sb.AppendLine("{");
        sb.AppendLine($"    public static global::System.Collections.Generic.IEnumerable<{m.FullTypeName}> Map(global::System.Data.Common.DbDataReader r)");
        sb.AppendLine("    {");
        for (int i = 0; i < m.Properties.Count; i++)
            sb.AppendLine($"        int o{i} = r.GetOrdinal(\"{m.Properties[i].Name}\");");
        sb.AppendLine("        while (r.Read())");
        sb.AppendLine("        {");
        sb.AppendLine($"            yield return new {m.FullTypeName}");
        sb.AppendLine("            {");
        for (int i = 0; i < m.Properties.Count; i++)
        {
            var p = m.Properties[i];
            string read = $"r.GetFieldValue<{p.UnderlyingType}>(o{i})";
            sb.AppendLine(p.IsNullable
                ? $"                {p.Name} = r.IsDBNull(o{i}) ? default : {read},"
                : $"                {p.Name} = {read},");
        }
        sb.AppendLine("            };");
        sb.AppendLine("        }");
        sb.AppendLine("    }");
        sb.AppendLine("}");
        return sb.ToString();
    }
}

// Модель: только строки/bool, сравнение по значению → кэш работает
internal sealed class MapperModel : System.IEquatable<MapperModel>
{
    public string Namespace = "", TypeName = "", FullTypeName = "";
    public List<PropModel> Properties = new();

    public static MapperModel From(INamedTypeSymbol type) => new()
    {
        Namespace = type.ContainingNamespace.IsGlobalNamespace ? "" : type.ContainingNamespace.ToDisplayString(),
        TypeName = type.Name,
        FullTypeName = type.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat),
        Properties = type.GetMembers().OfType<IPropertySymbol>()
            .Where(p => p.SetMethod is { DeclaredAccessibility: Accessibility.Public } && !p.IsStatic)
            .Select(PropModel.From)
            .ToList()
    };

    public bool Equals(MapperModel? o) => o is not null && Namespace == o.Namespace && FullTypeName == o.FullTypeName
                                         && Properties.SequenceEqual(o.Properties);
    public override bool Equals(object? obj) => Equals(obj as MapperModel);
    public override int GetHashCode() => FullTypeName.GetHashCode();
}

internal sealed class PropModel : System.IEquatable<PropModel>
{
    public string Name = "", UnderlyingType = "";
    public bool IsNullable;

    public static PropModel From(IPropertySymbol p)
    {
        var t = p.Type;
        bool nullableValue = t is INamedTypeSymbol { OriginalDefinition.SpecialType: SpecialType.System_Nullable_T };
        var underlying = nullableValue ? ((INamedTypeSymbol)t).TypeArguments[0] : t;
        return new PropModel
        {
            Name = p.Name,
            UnderlyingType = underlying.WithNullableAnnotation(NullableAnnotation.NotAnnotated)
                                       .ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat),
            IsNullable = nullableValue || (t.IsReferenceType && t.NullableAnnotation == NullableAnnotation.Annotated)
        };
    }

    public bool Equals(PropModel? o) => o is not null && Name == o.Name && UnderlyingType == o.UnderlyingType && IsNullable == o.IsNullable;
    public override bool Equals(object? obj) => Equals(obj as PropModel);
    public override int GetHashCode() => Name.GetHashCode();
}
```

### 3. Подключение и использование

```xml
<!-- App.csproj -->
<ItemGroup>
  <ProjectReference Include="..\ReaderMapper.Generator\ReaderMapper.Generator.csproj"
                    OutputItemType="Analyzer" ReferenceOutputAssembly="false" />
</ItemGroup>
<PropertyGroup>
  <EmitCompilerGeneratedFiles>true</EmitCompilerGeneratedFiles>   <!-- увидеть .g.cs в obj/Generated -->
</PropertyGroup>
```

```csharp
using ReaderMapper;

[GenerateReaderMapper]
public sealed class Order
{
    public long OrderId { get; set; }
    public decimal Amount { get; set; }
    public string Currency { get; set; } = "";
    public string? Comment { get; set; }
}

foreach (Order o in OrderReaderMapper.Map(reader)) { /* ... */ }   // сгенерированный код, без reflection
```

Сгенерированный файл (примерно):

```csharp
public static class OrderReaderMapper
{
    public static IEnumerable<global::Order> Map(DbDataReader r)
    {
        int o0 = r.GetOrdinal("OrderId");
        int o1 = r.GetOrdinal("Amount");
        int o2 = r.GetOrdinal("Currency");
        int o3 = r.GetOrdinal("Comment");
        while (r.Read())
        {
            yield return new global::Order
            {
                OrderId = r.GetFieldValue<long>(o0),
                Amount = r.GetFieldValue<decimal>(o1),
                Currency = r.GetFieldValue<string>(o2),
                Comment = r.IsDBNull(o3) ? default : r.GetFieldValue<string>(o3),
            };
        }
    }
}
```

### 4. Тестирование и отладка

- **Snapshot-тесты**: `Verify.SourceGenerators` — прогнать генератор на строке кода и сравнить вывод с одобренным снимком.
- **Тест кэширования**: запустить `CSharpGeneratorDriver` дважды и проверить, что шаги имеют `IncrementalStepRunReason.Cached`/`Unchanged` (`trackIncrementalGeneratorSteps: true`).
- **Отладка**: `IsRoslynComponent` + профиль запуска «Roslyn Component» в Visual Studio, или `Debugger.Launch()` в `Initialize` (только локально).

## Грабли

> [!warning] Символы и синтаксис в модели
> `ISymbol`/`SyntaxNode` в модели ломают кэш и держат всю компиляцию в памяти → IDE тормозит. Модель = только строки, числа, bool и коллекции с value-equality.

> [!warning] `ISourceGenerator` (v1) и `ReportDiagnostic` вместо исключений
> Старый API пересчитывает всё на каждое изменение — не использовать. Исключение в генераторе = предупреждение CS8785 и **отсутствие** кода; ошибки пользователя сообщай через `Diagnostic`.

> [!warning] Генератор не видит код других генераторов
> Генераторы работают параллельно над исходной компиляцией. Если твой генератор полагается на тип, созданный другим генератором (например, STJ context), — он его не увидит.

> [!warning] Ссылки генератора на пакеты
> Генератор грузится внутрь компилятора; его зависимости нужно упаковать в `analyzers/dotnet/cs` NuGet-пакета, а версия `Microsoft.CodeAnalysis.CSharp` не должна быть новее компилятора у пользователей (иначе генератор не загрузится в старом SDK).

> [!warning] Interceptors — проверяй статус
> Interceptors используются BCL-генераторами, но их API и статус (экспериментальный/стабильный) менялся между SDK. Перед использованием в своём генераторе — актуальная документация Roslyn.

## Самопроверка

> [!question]- Почему source generator лучше Expression.Compile для Native AOT?
> Код появляется на этапе компиляции и компилируется AOT как обычный; в рантайме нет генерации кода. `Compile()` в AOT деградирует до интерпретатора.

> [!question]- Почему модель генератора должна быть equatable?
> Incremental pipeline сравнивает выход каждой стадии с прошлым запуском; если равны — следующие стадии пропускаются. Без value-equality кэш не срабатывает и генерация идёт на каждое нажатие клавиши.

> [!question]- Почему проект генератора таргетит `netstandard2.0`?
> Компилятор Roslyn запускается и в .NET Framework (Visual Studio/MSBuild), и в .NET; `netstandard2.0` загружается в обоих.

> [!question]- Назови 4 генератора BCL, которые стоит включить в API на .NET 8+.
> System.Text.Json source gen (`JsonSerializerContext`), `[GeneratedRegex]`, `[LoggerMessage]`, configuration binding generator (+ `[OptionsValidator]`, Request Delegate Generator для AOT).

## Задание

- [ ] Собрать `ReaderMapperGenerator`, подключить к консольному проекту, найти `.g.cs` в `obj/Generated`.
- [ ] Добавить `Diagnostic`: ошибка, если у класса нет публичного конструктора без параметров.
- [ ] Написать snapshot-тест через `Verify.SourceGenerators` и тест на кэширование шагов.
- [ ] В рабочем проекте найти логирование через `LogInformation($"...")` и перевести один горячий путь на `[LoggerMessage]`.
