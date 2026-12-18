---
title: "Assembly Metadata"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Assembly Metadata

> [!summary] Коротко
> .NET-сборка — PE/COFF файл с CLI-заголовком, который указывает на блок **metadata** (ECMA-335): сжатые таблицы (TypeDef, MethodDef, Field, MemberRef, CustomAttribute, ...) и heaps (`#Strings`, `#US`, `#Blob`, `#GUID`). IL ссылается на всё через 4-байтовые **токены** (таблица + строка). Runtime, Roslyn, ILLink, crossgen2 и ILC читают одни и те же таблицы; reflection — лишь объектный фасад над ними. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Metadata — это **контракт бинарной совместимости** между сборками: что считается breaking change (изменение сигнатуры, удаление члена, смена `struct`/`class`), как работают reference assemblies, детерминированные сборки и версионирование NuGet-пакетов. Это знание нужно при проектировании shared-библиотек и плагинных систем.

## 1. Что это такое

Структура файла:
```text
DOS header → PE header → Optional header (Data Directories)
  └─ CLI Header (IMAGE_COR20_HEADER): runtime version, flags (ILONLY, 32BITREQUIRED…),
     EntryPointToken, Metadata RVA/size, Resources, StrongNameSignature, ManagedNativeHeader (R2R)
Sections: .text (IL bodies + metadata + resources), .rsrc, .reloc
Metadata root: signature 0x424A5342 ("BSJB"), version string ("v4.0.30319"), streams:
  #~      — сжатые таблицы (или #- для несжатых/EnC)
  #Strings — UTF-8 имена (идентификаторы)
  #US     — UTF-16 строковые литералы (ldstr)
  #Blob   — сигнатуры, значения атрибутов, константы
  #GUID   — MVID и др.
```

**Токен** = `(table << 24) | row`: `0x02xxxxxx` TypeDef, `0x01` TypeRef, `0x04` Field, `0x06` MethodDef, `0x0A` MemberRef, `0x1B` TypeSpec, `0x2B` MethodSpec, `0x70` — строка из `#US`.

Таблицы ссылаются друг на друга индексами (ширина 2 или 4 байта в зависимости от размера таблиц) — например, TypeDef хранит *начальный* индекс своих полей и методов (FieldList/MethodList), а не список.

## 2. Зачем это нужно

- Понимать, **что такое binary breaking change**: вызов компилируется в `call 0x0A000012` (MemberRef: родитель + имя + сигнатура-blob). Если в новой версии библиотеки сигнатура изменилась (даже добавлен опциональный параметр) — `MissingMethodException` у старых потребителей без перекомпиляции.
- Плагинные системы и инспекция без загрузки (`MetadataLoadContext`), анализ зависимостей в CI, SBOM.
- Симптомы: `MissingMethodException`/`TypeLoadException` после обновления NuGet в одном проекте; `FileLoadException` из-за версии в AssemblyRef; огромный размер сборки из-за ресурсов; неустойчивые билды (разные бинарники при одинаковом коде) без `Deterministic`.

## 3. Как работает под капотом

**Чтение в runtime:** CoreCLR отображает файл в память (`PEImage`, `MapViewOfFile`/`mmap`), находит metadata и создаёт `MDInternalRO` (read-only, zero-copy доступ к таблицам) ⚠️ (класс-имплементация; публичный интерфейс — `IMDInternalImport`). Для Edit-and-Continue и profiler rewriting — RW-вариант (`RegMeta`).

**Связь с type system:** при загрузке типа `ClassLoader` читает строку TypeDef (флаги, extends, поля, методы), вычисляет layout, создаёт `MethodTable`/`EEClass` и `MethodDesc`-чанки. Резолвинг TypeRef/MemberRef → поиск AssemblyRef → `AssemblyLoadContext` → загрузка другой сборки → поиск TypeDef по имени (через hash-таблицу `AvailableClasses` ⚠️).

**IL body:** MethodDef.RVA → заголовок (tiny: 1 байт, size < 64, maxstack 8; fat: 12 байт с `MaxStack`, `LocalVarSigTok`, флагом extra sections для EH) → IL байты → таблица EH-клауз.

**Custom attributes:** строка (Parent coded index, Type = ctor MethodDef/MemberRef, Value = blob: prolog `0x0001`, fixed args, named args).

**MVID** (GUID модуля) меняется при каждой компиляции (детерминированно от содержимого при `Deterministic=true`, по умолчанию в SDK) — используется для кэшей (R2R component validation, incremental build, EnC).

**Reference assemblies** (`ProduceReferenceAssembly`, по умолчанию true с .NET 5 SDK ⚠️): metadata без IL-тел (`throw null`) — MSBuild пересобирает зависимые проекты, только если изменился публичный контракт.

**Portable PDB** — тоже ECMA-335-подобный формат metadata (таблицы Document, MethodDebugInformation, LocalScope) — может быть встроен (`DebugType=embedded`).

## 4. История и сравнение платформ

- **.NET Framework 1.0 (ECMA-335, 2002):** формат практически не изменился за 20+ лет — поэтому netstandard-сборки читаются .NET 11.
- **.NET Framework:** strong naming проверялся и влиял на binding (GAC, binding redirects, publisher policy).
- **.NET Core / .NET 5+:** strong name **не проверяется** (только как часть identity), нет GAC, нет binding redirects — `AssemblyLoadContext` берёт версию из deps.json; более высокая версия удовлетворяет запросу более низкой.
- **System.Reflection.Metadata** (2015+) — managed zero-copy reader/writer; используется Roslyn, ILLink (через Cecil — свой ридер), crossgen2/ILC, ILSpy.
- **.NET 9:** `PersistedAssemblyBuilder` пишет metadata через `MetadataBuilder` ⚠️.

## 5. Пример C# / IL

```csharp
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

using var fs = File.OpenRead(typeof(Program).Assembly.Location);
using var pe = new PEReader(fs);
MetadataReader md = pe.GetMetadataReader();

Console.WriteLine($"MVID: {md.GetGuid(md.GetModuleDefinition().Mvid)}");
Console.WriteLine($"Tables: TypeDef={md.TypeDefinitions.Count}, MethodDef={md.MethodDefinitions.Count}, MemberRef={md.MemberReferences.Count}");

foreach (TypeDefinitionHandle th in md.TypeDefinitions)
{
    TypeDefinition t = md.GetTypeDefinition(th);
    foreach (MethodDefinitionHandle mh in t.GetMethods())
    {
        MethodDefinition m = md.GetMethodDefinition(mh);
        int token = MetadataTokens.GetToken(mh);
        Console.WriteLine($"0x{token:X8} {md.GetString(t.Name)}::{md.GetString(m.Name)} RVA=0x{m.RelativeVirtualAddress:X}");
    }
}

foreach (AssemblyReferenceHandle ar in md.AssemblyReferences)
{
    var r = md.GetAssemblyReference(ar);
    Console.WriteLine($"ref {md.GetString(r.Name)} {r.Version}");
}

partial class Program;
```

Наблюдение: токены методов идут подряд `0x06000001…`; ILSpy (вкладка Metadata) или `ildasm /tokens` покажут то же. В IL вызова `Console.WriteLine` будет `call 0x0A00000X` — MemberRef на `System.Console` из AssemblyRef `System.Console`/`System.Runtime` (reference facade). Требуется NuGet `System.Reflection.Metadata` только для netstandard; в .NET 11 — в BCL.

## 6. Схема

```mermaid
flowchart TB
    PE["PE/COFF file"] --> CLI["CLI header: EntryPointToken, Metadata RVA, ManagedNativeHeader"]
    CLI --> ROOT["Metadata root BSJB"]
    ROOT --> TBL["#~ tables: TypeDef, MethodDef, Field, TypeRef, MemberRef, AssemblyRef, CustomAttribute"]
    ROOT --> HEAPS["#Strings, #US, #Blob, #GUID"]
    IL["IL body: call 0x0A000012"] --> TBL
    TBL --> LOADER["ClassLoader → MethodTable / MethodDesc"]
    TBL --> REFL["Reflection objects"]
    TBL --> TOOLS["Roslyn, ILLink, crossgen2, ILC, ILSpy"]
```

## 7. Частые ошибки

- Считать добавление опционального параметра или смену `int` → `long` в публичном методе non-breaking: это **binary breaking** (новая сигнатура в MemberRef).
- Менять `const` в библиотеке: значение впаяно в IL потребителей (`ldc.i4`) — потребители видят старое до перекомпиляции. Для публичных «констант» — `static readonly`.
- Ожидать, что strong name защищает от подмены в .NET Core.
- Загружать сборки для анализа через `Assembly.LoadFrom` (исполняет инициализацию, блокирует файл, засоряет ALC) вместо `MetadataLoadContext`/`MetadataReader`.
- Игнорировать `PackageValidation`/`ApiCompat` в NuGet-пакетах.

## 8. Применение в проектах

- **ASP.NET Core:** shared-библиотеки контрактов — включай `EnablePackageValidation` с baseline-версией → CI ловит binary breaking changes.
- **Микросервисы:** контракты сообщений в общих NuGet — версионируй по SemVer с учётом binary compatibility; reference assemblies ускоряют incremental build монорепо.
- **Umbraco:** пакеты для Umbraco собираются против конкретной major-версии; binary breaking changes между minor Umbraco — частая причина `MissingMethodException` в плагинах ⚠️. Плагинный анализ (что за композеры в сборке) — через `MetadataLoadContext`.

## 9. Практическое задание

1. Запусти пример на своей сборке; найди токен `Main` и сравни с `ildasm /tokens` / ILSpy.
2. Создай библиотеку v1 с методом `Calc(int x)`, приложение, использующее её; выпусти v2 с `Calc(int x, int y = 0)`, подмени DLL без пересборки приложения → `MissingMethodException`. Повтори с `const` vs `static readonly`.
3. Включи `EnablePackageValidation` + `PackageValidationBaselineVersion` — посмотри ошибки `CP0002`.
4. Сравни размер `obj/ref/*.dll` (reference assembly) и основной сборки.

## 10. Senior/Lead вопросы

- Что такое токен и как IL ссылается на метод из другой сборки?
- Почему добавление опционального параметра — binary breaking change?
- Чем binding в .NET Core отличается от .NET Framework (GAC, redirects, strong name)?
- Как вы защитите shared-пакеты команды от случайных binary breaking changes?

## 11. Официальные источники

- [ECMA-335 (CLI specification)](https://www.ecma-international.org/publications-and-standards/standards/ecma-335/)
- [ECMA-335 augments in dotnet/runtime](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Ecma-335-Augments.md)
- [System.Reflection.Metadata](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.metadata)
- [Package validation](https://learn.microsoft.com/en-us/dotnet/fundamentals/apicompat/package-validation/overview)
- [BOTR: Type Loader](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-loader.md)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[01 — CLR Architecture/Topics/metadata]] · [[01 — CLR Architecture/Topics/cil-il-msil]] · [[01 — CLR Architecture/Topics/assembly-loading]]
- [[07 — Compilation and Deployment/Topics/reflection-internals]] · [[07 — Compilation and Deployment/Topics/readytorun]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу нарисовать структуру PE → CLI header → metadata streams.
- [ ] Читаю токены и понимаю, на какую таблицу они указывают.
- [ ] Воспроизвёл binary breaking change и `const`-ловушку.
- [ ] Настроил package validation для shared-библиотеки.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
