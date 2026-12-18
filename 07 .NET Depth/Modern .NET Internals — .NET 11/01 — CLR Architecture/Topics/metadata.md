---
title: "Metadata"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Metadata

> [!summary] Коротко
> Metadata (ECMA-335 Partition II) — бинарная реляционная база внутри каждой сборки: таблицы типов, методов, полей, ссылок, атрибутов, плюс heap'ы строк, блобов (сигнатур) и GUID. Именно metadata делает .NET самоописываемым: runtime строит типы, JIT разрешает вызовы, reflection отвечает на вопросы, а компилятор подключает сборку как reference — всё без заголовочных файлов. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

Сборка — это PE/COFF-файл, в котором CLI header указывает на **metadata root** со стримами:

| Stream | Содержимое |
|---|---|
| `#~` | сжатые таблицы (≈45 видов): `Module`, `TypeRef`, `TypeDef`, `Field`, `MethodDef`, `Param`, `InterfaceImpl`, `MemberRef`, `CustomAttribute`, `StandAloneSig`, `PropertyMap`, `MethodImpl`, `AssemblyRef`, `GenericParam`, `MethodSpec`, `TypeSpec`… |
| `#Strings` | имена (UTF-8, null-terminated) |
| `#US` | user strings — литералы `ldstr` (UTF-16) |
| `#Blob` | сигнатуры методов/полей/locals, значения custom attributes, public keys |
| `#GUID` | MVID модуля и т. п. |

**Token** = 1 байт номера таблицы + 3 байта номера строки: `0x06000012` — 18-я строка `MethodDef`, `0x0A000005` — `MemberRef`, `0x70000001` — строка в `#US`, `0x2B…` — `MethodSpec` (инстанцированный generic-метод).

**Def vs Ref**: `TypeDef`/`MethodDef` — объявлены в этой сборке; `TypeRef`/`MemberRef` — ссылаются на другие сборки через `AssemblyRef` (имя + версия + public key token). Это и есть граф зависимостей, который разрешает binder.

## 2. Зачем это нужно

- Понимать, откуда берутся `MissingMethodException`, `TypeLoadException`, `FileLoadException` (несовпадение версии в `AssemblyRef` и реальной сборки) — это ошибки разрешения metadata-ссылок.
- Reflection, сериализаторы, DI-контейнеры, ORMs, ASP.NET Core model binding — все читают metadata; цена reflection = цена разбора таблиц + построения runtime-структур.
- Trimming и NativeAOT удаляют неиспользуемые строки таблиц; без аннотаций (`[DynamicallyAccessedMembers]`) reflection ломается.
- Production-симптом: после обновления NuGet-пакета — `MissingMethodException` в runtime при успешной сборке: transitive dependency собрана против другой версии.

## 3. Как работает под капотом

1. При загрузке сборки runtime мапит файл в память (memory-mapped, без копирования) и создаёт `IMDInternalImport` — read-only доступ к таблицам. Таблицы отсортированы и сжаты: ширина индекса 2 или 4 байта в зависимости от размера таблиц; кодированные индексы (`TypeDefOrRef`, `HasCustomAttribute`) упаковывают тег таблицы в младшие биты.
2. **Type loader** при первом обращении к типу читает `TypeDef` + его поля/методы и строит `MethodTable` + `EEClass` (см. [[01 — CLR Architecture/Topics/methodtable|MethodTable]]). Metadata — «холодное» описание; MethodTable — «горячая» runtime-структура.
3. **JIT** получает token из IL и через JIT-EE интерфейс (`resolveToken`) просит VM разрешить его в `CORINFO_METHOD_HANDLE` (= `MethodDesc*`) — в этот момент может запуститься загрузка зависимой сборки.
4. **Reflection** (`Type.GetMethods()`) строит `RuntimeMethodInfo` поверх `MethodDesc`, кеширует их в `RuntimeTypeCache`. Custom attributes каждый раз **десериализуются из blob'а** и создают новые объекты — поэтому `GetCustomAttribute` дорогой и его надо кешировать.
5. **System.Reflection.Metadata** (`MetadataReader`, `PEReader`) — managed-читалка тех же таблиц без загрузки сборки в runtime: используется Roslyn, crossgen2, ILLink, анализаторами.

## 4. История и сравнение платформ

- Формат metadata стабилен с .NET 2.0 (добавились `GenericParam`, `MethodSpec`, `GenericParamConstraint`).
- **Portable PDB** (.NET Core) использует тот же формат таблиц для отладочной информации, вместо Windows-only PDB.
- **Reference assemblies** (`ref/`) — сборки только с metadata (тела методов = `throw null`), используются компилятором; `ProduceReferenceAssembly` ускоряет инкрементальную сборку.
- **.NET 9**: `PersistedAssemblyBuilder` — снова можно сохранить сгенерированную `Reflection.Emit` сборку на диск.
- **.NET 11**: ReadyToRun-образы теперь содержат специализированные `EqualityComparer<T>.Default`/`Comparer<T>.Default` (раньше R2R не видел их через reflection и откатывался на JIT) — пример того, как AOT-компиляторы «читают» metadata заранее.
- **.NET Framework**: тот же формат; сборки `netstandard2.0` грузятся в обоих мирах.

## 5. Пример C# / IL

```csharp
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

using var fs = File.OpenRead(typeof(Program).Assembly.Location);
using var pe = new PEReader(fs);
MetadataReader md = pe.GetMetadataReader();

foreach (var h in md.TypeDefinitions)
{
    var t = md.GetTypeDefinition(h);
    Console.WriteLine($"0x{MetadataTokens.GetToken(h):X8} {md.GetString(t.Namespace)}.{md.GetString(t.Name)}");
    foreach (var mh in t.GetMethods())
        Console.WriteLine($"   0x{MetadataTokens.GetToken(mh):X8} {md.GetString(md.GetMethodDefinition(mh).Name)}");
}
foreach (var ar in md.AssemblyReferences)
{
    var r = md.GetAssemblyReference(ar);
    Console.WriteLine($"ref {md.GetString(r.Name)} {r.Version}");
}
```

Ожидаемое наблюдение: токены `0x02xxxxxx` для типов и `0x06xxxxxx` для методов, `<Module>` как первый TypeDef, ссылки на `System.Runtime` (facade), а не на `System.Private.CoreLib` — компилятор видит reference assemblies, runtime перенаправляет через type forwarding.

## 6. Схема

```mermaid
flowchart LR
    PE["PE file"] --> CLI["CLI header"]
    CLI --> MR["Metadata root"]
    MR --> T["#~ tables<br/>TypeDef / MethodDef / MemberRef / AssemblyRef"]
    MR --> S["#Strings"]
    MR --> B["#Blob (signatures)"]
    MR --> U["#US (literals)"]
    T -->|type loader| MT["MethodTable + EEClass"]
    T -->|resolveToken| JIT["JIT → MethodDesc"]
    T -->|RuntimeTypeCache| R["Reflection"]
```

## 7. Частые ошибки

- Вызывать `GetCustomAttributes()` в hot path без кеша.
- Считать, что `AssemblyVersion` и версия NuGet-пакета — одно и то же (binder сравнивает `AssemblyVersion`).
- Полагаться на порядок `GetMethods()`/`GetFields()` — он не гарантирован.
- Удивляться, что после trimming reflection «не находит» тип — строки удалены из таблиц.
- Использовать `Assembly.Load` + reflection только чтобы прочитать атрибуты сборки — для инструментов есть `MetadataReader` без загрузки.

## 8. Применение в проектах

- **ASP.NET Core:** startup = в основном metadata-работа (сканирование контроллеров, атрибутов маршрутов, DI-регистраций). Source generators (RDG, STJ, options validation) переносят эту работу в compile time и делают приложение trim/AOT-safe.
- **Микросервисы:** binding redirects больше не нужны, но **diamond dependency** между пакетами остаётся — фиксируй версии через Central Package Management и проверяй `dotnet list package --include-transitive`.
- **Umbraco:** `TypeLoader` Umbraco сканирует сборки в поисках composers, property editors, controllers и кеширует результат (`umbraco/Data/TEMP/TypesCache`) ⚠️ путь кеша зависит от версии; большое число пакетов = дольше холодный старт.

> [!tip] Архитектору
> Metadata — это «контракт версии» между сервисами внутри процесса. Решения про Central Package Management, публичные NuGet-пакеты команды и breaking changes (удаление/переименование public API) — это решения про metadata-совместимость.

## 9. Практическое задание

1. Запусти код из п. 5 на своём проекте; найди `MemberRef` на `Console.WriteLine`.
2. `ildasm /metadata=raw App.dll` (Windows SDK) или ILSpy → «Metadata» view — сравни токены с выводом программы.
3. Benchmark: `typeof(Foo).GetCustomAttribute<MyAttr>()` vs закешированное статическое поле — `[MemoryDiagnoser]`, сравни `Allocated`.
4. Опубликуй с `-p:PublishTrimmed=true` и посмотри размер/таблицы сборки до и после.

## 10. Senior/Lead вопросы

- Что такое token и как JIT превращает его в вызов?
- Почему ссылки идут на `System.Runtime`, а тип живёт в `System.Private.CoreLib`?
- Чем `MetadataReader` лучше `Assembly.LoadFrom` для инструментов?
- Как ты диагностируешь `MissingMethodException` после обновления пакета?

## 11. Официальные источники

- [ECMA-335, Partition II — Metadata](https://ecma-international.org/publications-and-standards/standards/ecma-335/)
- [System.Reflection.Metadata](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.metadata)
- [BOTR — Type loader](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/type-loader.md)
- [What's new in .NET 11 runtime (R2R comparers)](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/cil-il-msil|CIL]] · [[01 — CLR Architecture/Topics/assembly-loading|Assembly Loading]]
- [[07 — Compilation and Deployment/Topics/assembly-metadata|Assembly Metadata (deployment)]] · [[07 — Compilation and Deployment/Topics/reflection-internals|Reflection Internals]] · [[07 — Compilation and Deployment/Topics/trimming|Trimming]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|Reflection — устройство и цена]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
