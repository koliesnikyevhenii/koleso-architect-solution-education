---
title: "Single File Deployment"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Single File Deployment

> [!summary] Коротко
> Single-file — это **упаковка**, а не компиляция: apphost + все управляемые сборки (и опционально нативные библиотеки/контент) склеиваются в один исполняемый файл с манифестом бандла. С .NET 5+ управляемые сборки загружаются прямо из бандла (memory-mapped), без распаковки на диск. Код при этом остаётся IL (+R2R, если включён) и исполняется обычным CoreCLR с JIT. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Single-file — инструмент **дистрибуции** (CLI, агенты на хостах клиентов, утилиты для Ops), а не оптимизации. В контейнере он почти ничего не даёт: образ и так является «одним артефактом».

## 1. Что это такое

```powershell
dotnet publish -c Release -r win-x64 -p:PublishSingleFile=true --self-contained true
```

Результат: `App.exe` (+ `App.pdb`, если не `DebugType=embedded`). Варианты:
- **framework-dependent single-file** (`--self-contained false`) — бандл содержит только сборки приложения; нужен установленный runtime.
- **self-contained single-file** — внутри весь runtime; нативные части runtime (`coreclr`, `clrjit`, `hostfxr`, `hostpolicy`) **статически слинкованы** в специальный хост `singlefilehost` (с .NET 6 на Windows/Linux/macOS ⚠️ — проверяй список исключений, например `mscordaccore` для отладки).

Свойства:

| Свойство | Эффект |
|---|---|
| `IncludeNativeLibrariesForSelfExtract` | включить нативные библиотеки приложения в бандл (они будут **распакованы** во временную папку при старте) |
| `IncludeAllContentForSelfExtract` | поведение .NET Core 3.x: распаковать всё |
| `EnableCompressionInSingleFile` | сжатие (только self-contained); сборки распаковываются **в память** при старте |
| `DebugType=embedded` | PDB внутри сборок |

## 2. Зачем это нужно

- Распространять CLI/агент одним файлом (скачал → запустил), без zip с сотней dll.
- Подписывать один артефакт (Authenticode/notarization), проще инвентаризация на хостах клиента.
- Симптомы непонимания: `Assembly.Location` возвращает пустую строку → падает код, ищущий `appsettings.json` рядом со сборкой; антивирус блокирует распаковку нативных dll в `%TEMP%`; на read-only FS (Kubernetes `readOnlyRootFilesystem`) не удаётся распаковать нативные библиотеки.

## 3. Как работает под капотом

**Сборка бандла** (`GenerateBundle` task, `Microsoft.NET.HostModel.Bundle.Bundler`):
1. Копирует `singlefilehost`/`apphost` как основу исполняемого файла.
2. Дописывает в конец файлы (выравнивание сборок для memory-mapping), затем **манифест**: заголовок (версия формата, число файлов), записи `(offset, size, compressedSize, type, relativePath)`, смещения `deps.json`/`runtimeconfig.json`.
3. Патчит в apphost **placeholder-сигнатуру** — 8-байтное поле со смещением заголовка бандла (так хост узнаёт, что он бандл, и где манифест).

**Запуск:**
1. Хост читает смещение заголовка, отображает файл в память, парсит манифест.
2. `hostpolicy` строит TPA (trusted platform assemblies) из записей манифеста — пути вида виртуальных.
3. CoreCLR при загрузке сборки получает её через **bundle probe** callback: (offset, size) внутри файла → PE-образ загружается из отображения без копирования (если не сжат).
4. Нативные библиотеки (если включены) и контент с `ExcludeFromSingleFile=false` → распаковка в `DOTNET_BUNDLE_EXTRACT_BASE_DIR` (по умолчанию `%TEMP%/.net/<app>/<hash>` ⚠️).

**API-последствия** (анализатор выдаёт IL3000/IL3001/IL3002):
- `Assembly.Location` → `""`; используй `AppContext.BaseDirectory` (папка exe).
- `Assembly.GetFile(s)`, `Module.FullyQualifiedName` (`<Unknown>`), `Assembly.CodeBase` — не работают как раньше.
- `Environment.GetCommandLineArgs()[0]` — путь к exe.

## 4. История и сравнение платформ

- **.NET Framework:** нет. Аналоги — ILMerge, Costura.Fody (сборки как ресурсы + `AssemblyResolve`).
- **.NET Core 3.0/3.1:** single-file = самораспаковывающийся архив: всё распаковывалось во временную папку при первом запуске (медленно, проблемы с правами).
- **.NET 5:** сборки исполняются из бандла без распаковки; на Linux — статический хост; на Windows нативные библиотеки ещё рядом.
- **.NET 6:** статический `singlefilehost` на всех ОС, сжатие, анализатор IL3000, framework-dependent single-file.
- **.NET 11:** `dotnet publish` больше не удаляет нативные DLL при повторных single-file публикациях (исправление SDK, [What's new SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)).
- **Native AOT** — тоже «один файл», но другого рода: нет IL, нет JIT, нет бандла.

## 5. Пример C# / IL

```csharp
using System.Reflection;

Console.WriteLine($"Location      = '{Assembly.GetExecutingAssembly().Location}'"); // '' в single-file, IL3000
Console.WriteLine($"BaseDirectory = '{AppContext.BaseDirectory}'");
Console.WriteLine($"ProcessPath   = '{Environment.ProcessPath}'");

// Правильный способ найти конфиг рядом с exe
var config = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
Console.WriteLine(File.Exists(config) ? "config found" : "config missing");
```

Наблюдение: запусти через `dotnet run` (обычная сборка) и опубликованный single-file — `Location` отличается. Во время публикации анализатор выдаёт `IL3000` для первой строки.

## 6. Схема

```mermaid
flowchart LR
    subgraph EXE["App.exe"]
      H["singlefilehost: hostfxr + hostpolicy + coreclr + clrjit"]
      A["managed assemblies: IL or R2R"]
      N["native libs: optional, extracted"]
      M["bundle manifest + header"]
    end
    H -->|"placeholder offset"| M
    M --> TPA["TPA list from manifest"]
    TPA --> LOAD["CoreCLR loads PE from memory-mapped file"]
    N --> TMP["extract to DOTNET_BUNDLE_EXTRACT_BASE_DIR"]
```

## 7. Частые ошибки

- Путать single-file с Native AOT и ждать быстрого старта — старт как у обычного self-contained (или хуже при сжатии).
- Включать `EnableCompressionInSingleFile` для серверного приложения — каждая загрузка = распаковка в память, растёт RSS и время старта.
- Хранить состояние/логи рядом со сборкой через `Assembly.Location`.
- Забыть про `readOnlyRootFilesystem` и временную папку распаковки в контейнере — нужен `emptyDir` для `DOTNET_BUNDLE_EXTRACT_BASE_DIR`, если есть нативные библиотеки.
- Ожидать, что плагины через `AssemblyLoadContext.LoadFromAssemblyPath` будут внутри бандла — они загружаются только с диска.

## 8. Применение в проектах

- **ASP.NET Core:** в контейнерах обычно не нужен. Полезен для on-prem установки сервиса как Windows Service/systemd unit одним файлом.
- **Микросервисы:** internal CLI (миграции БД, replay outbox, админ-утилиты) — single-file self-contained + trimming или сразу Native AOT.
- **Umbraco:** сам CMS-хост — нет (views, `wwwroot`, App_Plugins — контент на диске). Подходит для вспомогательных утилит (экспорт контента, uSync CLI-обёртки).

## 9. Практическое задание

1. Опубликуй консоль из примера в 4 вариантах: FD single-file, SC single-file, SC + `EnableCompressionInSingleFile`, SC + `PublishTrimmed`.
2. Запиши размер, время старта (`Measure-Command { ./App.exe }` ×10, медиана), RSS.
3. Добавь NuGet с нативной библиотекой (например, `Microsoft.Data.Sqlite`) с `IncludeNativeLibrariesForSelfExtract=true` — найди папку распаковки (Process Explorer / `ls $env:TEMP/.net`).
4. Открой exe в hex-редакторе / ILSpy (умеет открывать бандлы) и найди манифест.

## 10. Senior/Lead вопросы

- Почему в .NET 5+ сборки не распаковываются, а нативные библиотеки — распаковываются?
- Как single-file влияет на диагностику (дампы, символы, `dotnet-dump analyze`)?
- Когда single-file + trimming лучше Native AOT для CLI-инструмента?

## 11. Официальные источники

- [Single-file deployment](https://learn.microsoft.com/en-us/dotnet/core/deploying/single-file/overview)
- [Single-file design (dotnet/designs)](https://github.com/dotnet/designs/blob/main/accepted/2020/single-file/design.md)
- [Bundler / host docs в dotnet/runtime](https://github.com/dotnet/runtime/tree/main/docs/design/features) ⚠️
- [What's new in .NET 11 SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent]] · [[07 — Compilation and Deployment/Topics/trimming]] · [[07 — Compilation and Deployment/Topics/native-aot]]
- [[01 — CLR Architecture/Topics/assembly-loading]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю структуру бандла и загрузку сборок из memory-mapped файла.
- [ ] Знаю API, которые ломаются в single-file, и замены.
- [ ] Измерил 4 варианта публикации.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
