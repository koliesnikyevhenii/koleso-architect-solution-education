---
title: "Crossgen2"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Crossgen2

> [!summary] Коротко
> Crossgen2 — managed AOT-компилятор, который производит ReadyToRun-код. Он делит инфраструктуру с ILC (Native AOT): собственная реализация type system, граф зависимостей и RyuJIT, подключённый через JIT-EE интерфейс. В отличие от crossgen1 он не загружает runtime, поэтому умеет кросс-компилировать под любую ОС/архитектуру и поддерживает composite-образы и static PGO (`.mibc`). Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Знать crossgen2 нужно не для ежедневной работы, а для решений о **сборочном конвейере**: где идёт R2R-компиляция (CI-агент под Windows, образ под linux-arm64), сколько она добавляет ко времени сборки и можно ли подложить профиль (static PGO) для критичного старта.

## 1. Что это такое

Crossgen2 — консольный компилятор (`crossgen2.dll` / с .NET 8 поставляется как single-file/AOT-бинарник ⚠️) из пакета `microsoft.netcore.app.crossgen2.<host-rid>`. MSBuild задача `PrepareForPublish` → `_PrepareForReadyToRunCompilation` → `ReadyToRunCompiler` вызывает его для каждой сборки при `PublishReadyToRun=true`.

Вход: IL-сборка(и) + reference-сборки (`-r`). Выход: R2R-сборка, в которой IL и metadata сохранены, а добавлен нативный код и R2R-заголовок.

```text
crossgen2 MyApp.dll -o out/MyApp.dll -r <framework-dir>/*.dll \
  --targetos:linux --targetarch:x64 -O [--composite] [--inputbubble] [--mibc profile.mibc]
```
(точные имена флагов проверяй `crossgen2 --help` в своей версии ⚠️)

## 2. Зачем это нужно

- Понимать, **почему publish с R2R медленный** (crossgen2 компилирует каждый метод с оптимизациями — минуты на крупных решениях) и как это распараллелить/кэшировать.
- Собирать R2R для **другой платформы**: на Windows-агенте собрать образ под `linux-arm64` (crossgen1 так не умел).
- Использовать **static PGO**: собрать трассу старта (`dotnet-trace` + `dotnet-pgo create-mibc`), передать `.mibc` → crossgen2 раскладывает горячий код плотнее и лучше инлайнит. Так Microsoft компилирует сам фреймворк.
- Понимать структуру ошибок/предупреждений R2R-публикации (NETSDK1094/1095 — нет пакета/RID ⚠️).

## 3. Как работает под капотом

1. **Type system** (`ILCompiler.TypeSystem`) — managed-модель типов, методов, generic-инстанциаций, layout'а; читает метаданные через `System.Reflection.Metadata`. Не загружает CoreCLR.
2. **Dependency analysis** — граф узлов (метод → callees → типы → fixups); для R2R корнями являются *все* методы сборки (а не только достижимые, как в ILC), плюс generic-инстанциации, видимые в коде.
3. **Кодогенерация**: для каждого метода crossgen2 реализует `ICorJitInfo` (JIT-EE интерфейс), загружает `clrjit_<os>_<arch>.dll` *целевой* платформы и вызывает `compileMethod`. JIT в режиме R2R знает, что не может «впаивать» адреса: просит у «EE» fixup-ячейки и генерирует косвенные обращения.
4. **Version bubble**: решает, что можно инлайнить и где хранить инстанциации. `--inputbubble` расширяет bubble на все входные сборки.
5. **Object writer** собирает PE-файл: копирует IL/metadata, добавляет секции R2R. С .NET 11 есть `WasmObjectWriter` для CoreCLR-on-WASM (WebCIL V1).

Отличие от ILC: та же инфраструктура, но **режим «открытого мира»** — ничего не удаляется, всё, что нельзя скомпилировать надёжно, оставляется JIT'у; generic'и и layout'ы внешних типов проверяются в рантайме через fixups.

**.NET 11:** снято ограничение на инлайнинг runtime-async методов при R2R (включая composite); MSBuild-хук для *partial R2R* (используется MAUI/macios для Debug-сборок XAML); сам SDK пропускает crossgen для сборок, существующих только в `DotnetTools/`. Источники: [runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime), [SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk).

## 4. История и сравнение платформ

- **.NET Framework: ngen.exe** — запускал полноценный CLR на целевой машине и генерировал fragile-образы.
- **crossgen1 (.NET Core 1–3.1)** — C++, загружал `coreclr` хоста, поэтому мог компилировать только под платформу хоста; один bubble на сборку.
- **crossgen2 (.NET 5 preview → по умолчанию в .NET 6)** — managed, кросс-таргетинг, composite, `--mibc`, большая общая кодовая база с NativeAOT.
- **ILC (Native AOT)** — «брат» crossgen2 на той же инфраструктуре, но закрытый мир и собственный runtime.
- **Mono AOT compiler** (`mono-aot-cross`) — отдельная реализация для Mono.

## 5. Пример C# / IL

MSBuild-уровень (что реально используют в проектах):

```xml
<PropertyGroup>
  <RuntimeIdentifier>linux-x64</RuntimeIdentifier>
  <PublishReadyToRun>true</PublishReadyToRun>
  <!-- Composite: приложение + (при self-contained) фреймворк в одном bubble -->
  <PublishReadyToRunComposite>false</PublishReadyToRunComposite>
  <!-- Символы нативного кода для профайлеров (perf map / .r2rmap) -->
  <PublishReadyToRunEmitSymbols>true</PublishReadyToRunEmitSymbols>
</PropertyGroup>
<ItemGroup>
  <!-- Исключить сборку из R2R (например, редко используемый плагин) -->
  <PublishReadyToRunExclude Include="Contoso.RarelyUsed.dll" />
</ItemGroup>
```

Наблюдение: `dotnet publish -bl` → в MSBuild binlog (MSBuild Structured Log Viewer) найди задачу `Crossgen2` / `ReadyToRunCompiler` — увидишь точную командную строку (`.rsp`-файл) и время на каждую сборку. Сравни размер `MyApp.dll` до/после (IL-only vs R2R).

## 6. Схема

```mermaid
flowchart LR
    IN["IL assemblies + references"] --> TS["ILCompiler.TypeSystem: managed type model"]
    TS --> DA["Dependency graph: all methods + instantiations"]
    DA --> JEE["JIT-EE interface implemented by crossgen2"]
    JEE --> JIT["clrjit for TARGET os/arch"]
    JIT --> FX["Code with fixup cells"]
    MIBC["optional .mibc static PGO"] --> DA
    FX --> OW["Object writer: PE + R2R header"]
    OW --> OUT["R2R assembly: IL + metadata + native code"]
```

## 7. Частые ошибки

- Публиковать R2R без RID или с RID, для которого не скачан crossgen2-пакет в офлайн-CI.
- Ожидать детерминированного выигрыша от `--mibc` без собственной трассы — профиль должен отражать **ваш** сценарий старта.
- Путать crossgen2 и ILC: crossgen2 не удаляет код и не даёт AOT-предупреждений; ILC — да.
- Не кэшировать результат publish в Docker multi-stage — R2R-компиляция повторяется на каждый билд.

## 8. Применение в проектах

- **ASP.NET Core:** R2R в publish-стадии Dockerfile; используй `--platform`-aware build, crossgen2 кросс-компилирует под `linux-arm64` прямо на x64-агенте (без QEMU для этой стадии).
- **Микросервисы:** вынеси R2R только в release-пайплайн; PR-сборки без R2R экономят минуты CI.
- **Umbraco:** у Umbraco много сборок — время R2R-публикации заметно; `PublishReadyToRunExclude` для редко используемых пакетов уменьшит размер.

## 9. Практическое задание

1. `dotnet publish -c Release -r linux-arm64 -p:PublishReadyToRun=true -bl` на x64-машине. Открой `msbuild.binlog`, найди вызов crossgen2 и его `.rsp`.
2. Скопируй командную строку и вызови crossgen2 вручную из `~/.nuget/packages/microsoft.netcore.app.crossgen2.<host-rid>/<ver>/tools/` для одной сборки.
3. Опционально (static PGO): собери трассу старта `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x1F000080018:5 -- ./App` ⚠️ (точные keywords см. docs `dotnet-pgo`), затем `dotnet-pgo create-mibc` и передай `--mibc`. Сравни старт.

## 10. Senior/Lead вопросы

- Почему crossgen2 может компилировать под другую ОС, а crossgen1 не мог?
- Чем режим «открытого мира» crossgen2 отличается от закрытого мира ILC в терминах графа зависимостей?
- Как встроить static PGO в CI и стоит ли оно того для вашего сервиса?

## 11. Официальные источники

- [crossgen2 в dotnet/runtime](https://github.com/dotnet/runtime/tree/main/src/coreclr/tools/aot/crossgen2)
- [BOTR: ReadyToRun Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/readytorun-overview.md)
- [ReadyToRun deployment](https://learn.microsoft.com/en-us/dotnet/core/deploying/ready-to-run)
- [dotnet-pgo](https://github.com/dotnet/runtime/blob/main/docs/design/features/DotNet-Tools-Pgo.md) ⚠️ (путь может отличаться)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/readytorun]] · [[07 — Compilation and Deployment/Topics/native-aot]]
- [[04 — JIT Compiler/Topics/ryujit-architecture]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю, как crossgen2 использует RyuJIT через JIT-EE интерфейс.
- [ ] Нашёл вызов crossgen2 в binlog и запустил его вручную.
- [ ] Знаю разницу crossgen2 vs ILC vs NGen.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
