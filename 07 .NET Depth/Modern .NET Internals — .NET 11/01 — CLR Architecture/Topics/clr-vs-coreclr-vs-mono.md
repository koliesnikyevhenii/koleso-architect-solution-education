---
title: "CLR vs CoreCLR vs Mono"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CLR vs CoreCLR vs Mono

> [!summary] Коротко
> «CLR» — это и **спецификация** (ECMA-335 называет её VES — Virtual Execution System), и конкретные **реализации**: CLR 4.x в .NET Framework, CoreCLR в современном .NET, Mono (исторически — Xamarin/Unity/WASM) и NativeAOT runtime. Все они исполняют один и тот же IL, но различаются JIT/AOT, GC, загрузкой сборок и поддерживаемыми платформами. В .NET 11 CoreCLR стал единственным runtime для .NET MAUI на мобильных платформах; Mono остаётся для WebAssembly (браузер). Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

**Контракт** задаёт ECMA-335 (CLI): формат сборок и metadata, набор инструкций CIL, Common Type System, правила верификации и семантику VES (загрузка типов, вызовы, исключения, GC как «managed memory»). Всё, что сверх этого — implementation detail конкретного runtime.

| Runtime | Где живёт | Генерация кода | GC | Сегодня |
|---|---|---|---|---|
| **CLR 4.x** (`clr.dll`) | .NET Framework 4.8.x, Windows-only | JIT (RyuJIT x64 с 4.6), NGen | тот же дизайн, что в CoreCLR (общий предок) | maintenance, только security-фиксы |
| **CoreCLR** (`coreclr.dll` / `libcoreclr.so`) | .NET Core 1.0 → .NET 11 | RyuJIT + tiered compilation + Dynamic PGO, ReadyToRun; в .NET 10–11 — **интерпретатор** для платформ без JIT (iOS) | generational, Workstation/Server, regions (с .NET 7) | основной runtime сервера, десктопа и (с .NET 11) MAUI mobile |
| **Mono** | Xamarin, Unity (старые версии), Blazor WASM | Mini JIT, LLVM AOT, интерпретатор | SGen | в .NET 11 — WebAssembly (браузер); для MAUI удалён |
| **NativeAOT** | `PublishAot=true` | ILCompiler (тот же RyuJIT как backend) → native exe | тот же GC, что CoreCLR | серверы, CLI, функции, контейнеры |

## 2. Зачем это нужно

- Понимать, **какое поведение переносимо**: `lock`, GC-гарантии, `Volatile` — контракт; layout объекта, размер заголовка, порог tier-up — деталь CoreCLR.
- Правильно читать статьи и benchmarks: результат, снятый на .NET Framework 4.8 (нет tiering, нет PGO, нет `Span`-оптимизаций), ничего не говорит о .NET 11.
- Принимать решения о миграции: legacy-сервис на .NET Framework нельзя «просто перекомпилировать» — AppDomains, Remoting, WCF server, `System.Web` в CoreCLR отсутствуют.
- Production-симптом, который эта модель объясняет: «на старом сервере всё было быстрее/медленнее после переезда» — меняются JIT (tiering), GC-конфигурация (Server GC + container limits) и загрузка сборок (TPA вместо GAC).

## 3. Как работает под капотом

Общая архитектура CoreCLR (по BOTR):

1. **Host** (`dotnet` muxer → `hostfxr` → `hostpolicy`) читает `*.runtimeconfig.json` и `*.deps.json`, выбирает версию shared framework (roll-forward), строит **TPA list** (Trusted Platform Assemblies) и вызывает `coreclr_initialize`.
2. **VM** (`src/coreclr/vm`) — загрузчик сборок (Binder), type loader (строит `MethodTable`/`EEClass`), stubs и precode, exception handling, stack walking, interop, threading.
3. **JIT** (`clrjit.dll`) — отдельная библиотека за интерфейсом JIT-EE (`ICorJitInfo`). Тот же JIT используется в crossgen2 (ReadyToRun) и ILCompiler (NativeAOT) — поэтому оптимизации JIT «бесплатно» переходят в AOT.
4. **GC** (`gc.cpp`, может грузиться как standalone `clrgc.dll`) — общается с VM через `IGCToCLR`/`IGCHeap`.
5. **System.Private.CoreLib** — managed-часть runtime, тесно связанная с VM (FCalls, QCalls).

Mono исторически имел собственный type loader, JIT и SGen GC; общими с CoreCLR были только библиотеки (с .NET 5 — единый `dotnet/runtime` репозиторий). NativeAOT использует отдельный минимальный runtime (`src/coreclr/nativeaot`, наследник CoreRT) без JIT и без загрузки IL во время выполнения.

## 4. История и сравнение платформ

- **2002 — .NET Framework 1.0**: CLR 1.0, Windows-only, GAC, AppDomains, CAS.
- **2004–2016 — Mono**: open-source реализация CLI для Linux/macOS, затем мобильные платформы (Xamarin), Unity.
- **2016 — .NET Core 1.0**: CoreCLR (форк CLR без AppDomains/CAS/Remoting), cross-platform, side-by-side установка.
- **.NET 5 (2020)**: объединение — один SDK, один BCL; Mono остаётся runtime для mobile/WASM.
- **.NET 7**: NativeAOT для консольных приложений; GC regions.
- **.NET 9**: exception handling CoreCLR переписан на managed-модель из NativeAOT (см. [[01 — CLR Architecture/Topics/exception-handling|Exception Handling]]).
- **.NET 11 (GA 2026-11-10, STS)**: .NET MAUI на Android/iOS/Mac Catalyst/tvOS работает на **CoreCLR** (с Preview 6 Mono-путь для MAUI удалён); на Apple-платформах не-AOT код исполняет **интерпретатор CoreCLR**; cached interface dispatch для платформ без JIT (до 200x на interface-heavy коде). Blazor WebAssembly по-прежнему на Mono; CoreCLR-on-WASM развивается (WebCIL V1, проходит libraries test suite) ⚠️ статус «production для браузера» не объявлен. Минимальные требования к CPU подняты до `x86-64-v2` / Arm64 + LSE на Windows.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;
using System.Runtime;

Console.WriteLine(RuntimeInformation.FrameworkDescription);   // ".NET 11.0.x"
Console.WriteLine(RuntimeInformation.RuntimeIdentifier);      // "win-x64"
Console.WriteLine(RuntimeInformation.ProcessArchitecture);
Console.WriteLine($"Mono: {Type.GetType("Mono.RuntimeStructs") is not null}");
Console.WriteLine($"Dynamic code: {System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported}");
Console.WriteLine($"Compiled (JIT available): {System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeCompiled}");
Console.WriteLine($"Server GC: {GCSettings.IsServerGC}, latency: {GCSettings.LatencyMode}");
Console.WriteLine(typeof(object).Assembly.Location); // путь к System.Private.CoreLib.dll ("" в NativeAOT/single-file)
```

Ожидаемое наблюдение: под `dotnet run` — `IsDynamicCodeCompiled = true`; после `dotnet publish -p:PublishAot=true` — `IsDynamicCodeSupported = false`, `Assembly.Location` пустой. Один и тот же IL, разные runtime-профили.

## 6. Схема

```mermaid
flowchart TB
    IL["IL + metadata (ECMA-335)"] --> F["CLR 4.x<br/>.NET Framework"]
    IL --> C["CoreCLR<br/>JIT + tiering + PGO"]
    IL --> M["Mono<br/>WASM (браузер)"]
    IL --> A["ILCompiler → NativeAOT<br/>без JIT"]
    C --> R2R["ReadyToRun<br/>(crossgen2)"]
    C --> I["Интерпретатор<br/>iOS / MAUI (.NET 11)"]
    J["RyuJIT"] -.backend.-> C
    J -.backend.-> R2R
    J -.backend.-> A
```

## 7. Частые ошибки

- Говорить «CLR гарантирует 24 байта на пустой объект» — это CoreCLR x64, не CLI.
- Сравнивать .NET Framework и .NET 11 microbenchmark'ом без учёта tiering (первые вызовы — Tier0).
- Считать, что NativeAOT = «тот же CoreCLR, только быстрее стартует»: нет JIT, нет `Reflection.Emit`, ограниченный reflection, trimming.
- Полагать, что Mono «умер»: в .NET 11 он всё ещё исполняет Blazor WASM.
- Путать версию runtime и версию C#: C# 15 — язык (Roslyn), .NET 11 — runtime + BCL.

## 8. Применение в проектах

- **ASP.NET Core:** выбор между JIT (максимальный steady-state throughput благодаря Dynamic PGO) и NativeAOT (startup, память, размер образа) — архитектурное решение, не флаг сборки. Для долгоживущих API JIT обычно выигрывает по throughput.
- **Микросервисы:** для scale-to-zero/serverless важен cold start → R2R или NativeAOT; базовый образ `mcr.microsoft.com/dotnet/runtime-deps` для AOT. Требование `x86-64-v2` в .NET 11 — проверь старые on-prem хосты.
- **Umbraco:** Umbraco 13 работает на .NET 8 (LTS, поддержка .NET 8 закончилась 2026-11-10 ⚠️ сверь политику Umbraco), Umbraco 15–17 — на .NET 9/10. Umbraco опирается на reflection, Razor runtime compilation и сканирование типов — **NativeAOT для него не применим**; миграция с Umbraco 8 (.NET Framework) — это смена runtime, а не только CMS.

> [!tip] Архитектору
> Runtime — это часть deployment-контракта: фиксируй в ADR выбранный профиль (JIT / R2R / NativeAOT / WASM), версию (LTS vs STS) и следствия для reflection, плагинов, startup и поддержки.

## 9. Практическое задание

1. Создай `dotnet new console -f net11.0`, вставь код из п. 5.
2. Запусти `dotnet run -c Release`, затем `dotnet publish -c Release -r win-x64 -p:PublishAot=true` и запусти exe. Сравни вывод.
3. `dotnet --list-runtimes` и `dotnet --info` — найди shared frameworks и путь к `Microsoft.NETCore.App`, открой папку и найди `coreclr.dll`, `clrjit.dll`, `System.Private.CoreLib.dll`.
4. Установи `DOTNET_gcServer=1` и повтори запуск — что изменилось в выводе GC?
5. Запиши в заметку: какие строки вывода — контракт, какие — деталь runtime.

## 10. Senior/Lead вопросы

- Почему RyuJIT один, а runtime несколько? Что это даёт NativeAOT и ReadyToRun?
- Какие API .NET Framework не существуют в CoreCLR и чем их заменять (AppDomain → AssemblyLoadContext/процессы, Remoting → gRPC)?
- Когда NativeAOT хуже JIT по throughput и почему (нет Dynamic PGO)?
- Что изменилось для мобильных .NET-приложений в .NET 11 и почему интерпретатор нужен на iOS?

## 11. Официальные источники

- [BOTR — Introduction to the CLR](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/intro-to-clr.md)
- [ECMA-335 (CLI)](https://ecma-international.org/publications-and-standards/standards/ecma-335/)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [.NET MAUI moves to CoreCLR in .NET 11](https://devblogs.microsoft.com/dotnet/dotnet-maui-moves-to-coreclr-in-dotnet-11/)
- [CoreCLR progress and Mono timeline for .NET MAUI](https://devblogs.microsoft.com/dotnet/coreclr-progress-and-mono-timeline-dotnet-maui/)
- [.NET Runtime source](https://github.com/dotnet/runtime)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]]
- [[07 — Compilation and Deployment/Topics/jit-vs-aot|JIT vs AOT]] · [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]] · [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]]
- [[04 — JIT Compiler/Topics/ryujit-architecture|RyuJIT Architecture]]
- [[How .Net Actually Works]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
