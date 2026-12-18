---
title: "Self-contained vs Framework-dependent"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Self-contained vs Framework-dependent

> [!summary] Коротко
> Framework-dependent (FDD) приложение несёт только свой код и полагается на shared framework, установленный на машине или в базовом образе; host находит его по `runtimeconfig.json` с правилами roll-forward. Self-contained (SCD) несёт runtime с собой: полная изоляция версий, но патчи безопасности приходят только с пересборкой. Это решение о **модели обновлений и ответственности за патчи**, а не о производительности. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> В контейнерах вопрос сводится к «кто патчит runtime»: FDD на `aspnet` образе — патч = пересборка образа на новом базовом теге (можно автоматизировать Renovate/Dependabot); SCD на `runtime-deps` — патч = пересборка приложения с новым SDK. Для on-prem/клиентских серверов FDD позволяет Ops патчить runtime централизованно (Microsoft Update), SCD — изолирует от чужих обновлений.

## 1. Что это такое

| Режим | Команда | Что в папке | Запуск |
|---|---|---|---|
| FDD portable | `dotnet publish` (без RID) | `App.dll`, `App.deps.json`, `App.runtimeconfig.json` | `dotnet App.dll` |
| FDD executable | `dotnet publish -r linux-x64` (с .NET 8 по умолчанию не self-contained) | + `apphost` (`App` / `App.exe`) | `./App` |
| Self-contained | `dotnet publish -r linux-x64 --self-contained` | + весь `Microsoft.NETCore.App` (+ `AspNetCore.App`), `hostfxr`, `hostpolicy`, `coreclr` | `./App` |

**Shared frameworks:** `Microsoft.NETCore.App` (BCL + runtime), `Microsoft.AspNetCore.App`, `Microsoft.WindowsDesktop.App`. Лежат в `<dotnet-root>/shared/<name>/<version>/`.

## 2. Зачем это нужно

- Определяет, как приходят **CVE-патчи** runtime (ежемесячный Patch Tuesday).
- Определяет **размер** артефакта: FDD — единицы МБ, SCD — ~70+ МБ без trimming ⚠️.
- Определяет **совместимость**: FDD + roll-forward может запустить приложение на более новом patch/minor runtime, чем при сборке.
- Симптомы: «You must install or update .NET to run this application» (host не нашёл подходящий framework); приложение на сервере клиента внезапно начало работать на другом patch runtime после Windows Update; SCD-сервис полгода живёт с уязвимым runtime, потому что его никто не пересобирал.

## 3. Как работает под капотом

Цепочка хостинга (FDD):
1. **apphost** / **dotnet (muxer)** — находит `hostfxr`. apphost ищет `dotnet` root: рядом (app-local), `DOTNET_ROOT[_X64]`, зарегистрированное место (Windows registry `HKLM\SOFTWARE\dotnet\Setup\InstalledVersions\<arch>\InstallLocation`, Linux `/etc/dotnet/install_location`), затем дефолт (`C:\Program Files\dotnet`, `/usr/share/dotnet` или `/usr/lib/dotnet`).
2. **hostfxr** читает `App.runtimeconfig.json`: `framework name + version` и `rollForward`. Выбирает версию framework:
   - `LatestPatch` — та же major.minor, последний patch;
   - `Minor` (**по умолчанию**) — та же major.minor, иначе ближайший старший minor; всегда берётся последний patch;
   - `Major`, `LatestMinor`, `LatestMajor`, `Disable`.
   Переопределение: свойство `RollForward` в csproj, `--roll-forward` у muxer'а, `DOTNET_ROLL_FORWARD`. `DOTNET_ROLL_FORWARD_TO_PRERELEASE=1` — разрешить preview.
3. **hostpolicy** читает `App.deps.json` (граф зависимостей, RID-специфичные ассеты), строит **TPA** (trusted platform assemblies), пути probing нативных библиотек, передаёт их в `coreclr_initialize` как properties.
4. **CoreCLR** стартует, загружает `System.Private.CoreLib`, затем `Main`.

В **SCD** шаг 1 находит `hostfxr` рядом с приложением, `runtimeconfig.json` содержит `includedFrameworks` — resolution не нужен, roll-forward не применяется.

**RID:** с .NET 8 SDK использует только **portable RIDs** (`linux-x64`, `linux-musl-x64` для Alpine, `linux-arm64`, `win-x64`, `osx-arm64`); distro-специфичные (`ubuntu.22.04-x64`) не поддерживаются по умолчанию. Указание `-r` с .NET 8 больше **не подразумевает** `--self-contained` (breaking change .NET 8 SDK).

## 4. История и сравнение платформ

- **.NET Framework:** «framework-dependent» единственный режим: одна машинная копия CLR 4.x, in-place обновления (4.5 → 4.8.1 заменяли 4.0), side-by-side только между 2.0 и 4.0. Конфигурация `<supportedRuntime>` в app.config.
- **.NET Core 1.x–2.x:** FDD portable + SCD; roll-forward только по patch.
- **.NET Core 3.0:** apphost для FDD по умолчанию, `rollForward` политики, single-file.
- **.NET 6:** предупреждение NETSDK1179 при `-r` без явного `--self-contained`.
- **.NET 8:** RID не подразумевает self-contained; portable RIDs only; chiseled-образы.
- **.NET 11:** SDK-инсталляторы на Linux/macOS дедуплицируются симлинками (−18…26% размера); контейнеры через Podman multi-arch, `SOURCE_DATE_EPOCH` для воспроизводимых образов ([SDK what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)). .NET 11 — STS, поддержка 24 месяца; .NET 10 — LTS.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;

Console.WriteLine($"Runtime     : {RuntimeInformation.FrameworkDescription}");
Console.WriteLine($"RID         : {RuntimeInformation.RuntimeIdentifier}");
Console.WriteLine($"CoreLib at  : {typeof(object).Assembly.Location}");
Console.WriteLine($"Self-contained? {Path.GetDirectoryName(typeof(object).Assembly.Location) == AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar)}");
```

`App.runtimeconfig.json` для FDD:

```json
{
  "runtimeOptions": {
    "tfm": "net11.0",
    "rollForward": "LatestPatch",
    "frameworks": [
      { "name": "Microsoft.NETCore.App", "version": "11.0.0" },
      { "name": "Microsoft.AspNetCore.App", "version": "11.0.0" }
    ],
    "configProperties": { "System.GC.Server": true }
  }
}
```

Наблюдение: FDD печатает `CoreLib at : C:\Program Files\dotnet\shared\Microsoft.NETCore.App\11.0.x\...` — x = последний установленный patch, а не версия сборки. SCD — путь внутри папки приложения. `DOTNET_ROLL_FORWARD=Disable` + отсутствие точной версии → ошибка хоста. Трассировка выбора: `$env:COREHOST_TRACE=1; $env:COREHOST_TRACEFILE="host.txt"`.

## 6. Схема

```mermaid
flowchart TB
    S["apphost / dotnet muxer"] --> FX["hostfxr"]
    FX --> RC{"runtimeconfig: includedFrameworks?"}
    RC -- "yes: self-contained" --> HP["hostpolicy: deps.json → TPA"]
    RC -- "no: framework-dependent" --> RES["resolve framework in dotnet root by rollForward"]
    RES --> HP
    HP --> CLR["coreclr_initialize + Main"]
    ROOT["DOTNET_ROOT / registry / install_location / default"] --> RES
```

## 7. Частые ошибки

- SCD-сервисы без регулярной пересборки → устаревший runtime с CVE. Нужен pipeline «пересобрать на новом SDK каждый Patch Tuesday».
- `rollForward: Major` «чтобы не ломалось» — приложение тихо запускается на новом major с breaking changes.
- `linux-x64` образ на Alpine (нужен `linux-musl-x64`) или distro-RID после .NET 8.
- Считать, что SCD быстрее — производительность идентична; отличие только в размере/патчах (и возможности trimming/AOT).
- Забыть, что `Microsoft.AspNetCore.App` — отдельный shared framework: базовый образ `runtime` не запустит веб-приложение FDD.

## 8. Применение в проектах

- **ASP.NET Core:** FDD + образ `mcr.microsoft.com/dotnet/aspnet:11.0` (или `:10.0` LTS) — стандарт; слой runtime кэшируется и шарится между сервисами на узле. SCD + `runtime-deps` — когда нужен trimming/AOT или нестандартная версия runtime.
- **Микросервисы:** выбирайте LTS (.NET 10) для сервисов с редкими релизами, STS (.NET 11) — только при регулярном цикле обновления; автоматизируйте обновление тегов базовых образов.
- **Umbraco:** FDD на `aspnet` образе или на IIS/App Service с установленным Hosting Bundle; версия .NET определяется поддерживаемой матрицей Umbraco (обычно LTS) ⚠️ — проверяй перед переходом на STS.

## 9. Практическое задание

1. Опубликуй одно приложение FDD и SCD для `win-x64`; сравни размер и число файлов.
2. Установи два patch-runtime (или используй `dotnet-install.ps1` в отдельный root) и с `COREHOST_TRACE=1` посмотри, какой выбирается при `LatestPatch`, `Minor`, `Disable`.
3. Собери два Docker-образа: FDD на `aspnet:11.0`, SCD на `runtime-deps:11.0`; `docker history` — какие слои шарятся между двумя сервисами.
4. Опиши в ADR модель патчинга для своей команды.

## 10. Senior/Lead вопросы

- Как host выбирает версию framework и что такое roll-forward по умолчанию?
- Как вы гарантируете своевременный патч runtime для SCD-сервисов?
- Почему в Kubernetes FDD может экономить диск/сеть на узлах?
- Какие риски у `rollForward: LatestMajor`?

## 11. Официальные источники

- [.NET application publishing overview](https://learn.microsoft.com/en-us/dotnet/core/deploying/)
- [Framework-dependent apps roll forward](https://learn.microsoft.com/en-us/dotnet/core/versions/selection)
- [Host design (dotnet/runtime)](https://github.com/dotnet/runtime/blob/main/docs/design/features/host-components.md) ⚠️
- [.NET RID catalog](https://learn.microsoft.com/en-us/dotnet/core/rid-catalog)
- [.NET 8 breaking change: RID-specific apps not self-contained](https://learn.microsoft.com/en-us/dotnet/core/compatibility/sdk/8.0/runtimespecific-app-default)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/single-file-deployment]] · [[07 — Compilation and Deployment/Topics/trimming]]
- [[01 — CLR Architecture/Topics/assembly-loading]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю цепочку apphost → hostfxr → hostpolicy → coreclr.
- [ ] Знаю политики roll-forward и поведение по умолчанию.
- [ ] Проверил выбор runtime через COREHOST_TRACE.
- [ ] Сформулировал модель патчинга runtime для своих сервисов.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
