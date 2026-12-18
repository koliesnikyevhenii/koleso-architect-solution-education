---
title: "JIT vs AOT"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# JIT vs AOT

> [!summary] Коротко
> В .NET нет бинарного выбора «JIT или AOT» — есть спектр: чистый JIT с tiered compilation и Dynamic PGO → ReadyToRun (предкомпилированный код + JIT как запасной путь и оптимизатор горячих методов) → Native AOT (весь код скомпилирован заранее, JIT в процессе отсутствует). Каждая точка спектра меняет startup, steady-state throughput, память, размер и то, разрешён ли динамический код. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Выбор точки спектра — это решение о **профиле нагрузки**: долгоживущий API под постоянной нагрузкой почти всегда выигрывает от JIT + PGO; scale-to-zero, serverless, CLI и sidecar — от R2R или Native AOT. Решение фиксируется в ADR вместе с ограничениями по reflection/dynamic code.

## 1. Что это такое

**JIT (Just-In-Time)** — RyuJIT компилирует IL метода в машинный код при первом вызове. С .NET Core 3.0 включена **tiered compilation**: сначала Tier0 (быстро, почти без оптимизаций), затем после ~30 вызовов (или горячего цикла через OSR) — Tier1 с полной оптимизацией. С .NET 8 **Dynamic PGO** включён по умолчанию: между Tier0 и Tier1 стоит instrumented tier, собирающий профиль (типы на виртуальных вызовах, частоты ветвей), и Tier1 использует его для guarded devirtualization, раскладки hot/cold блоков и инлайнинга.

**AOT (Ahead-Of-Time)** в .NET имеет две формы:
- **ReadyToRun (R2R)** — crossgen2 кладёт нативный код *рядом* с IL в ту же сборку. Runtime использует его вместо Tier0, но JIT остаётся: для того, что R2R не смог предкомпилировать, и для перекомпиляции горячих методов в Tier1.
- **Native AOT** — ILC компилирует всё приложение + runtime в один нативный исполняемый файл. JIT'а нет; `RuntimeFeature.IsDynamicCodeSupported == false`.

Контракт для вызывающего кода одинаков (семантика C# не меняется), но **доступные возможности разные**: `Reflection.Emit`, `Assembly.LoadFrom`, `MakeGenericType` с value-type аргументами, `Expression.Compile()` в IL — только там, где есть JIT.

## 2. Зачем это нужно

Симптомы, которые объясняет эта модель:
- Pod в Kubernetes стартует 2–4 с, readiness probe падает, HPA добавляет реплики слишком медленно → цена JIT на старте (тысячи методов Tier0).
- Первые запросы после деплоя медленные (p99 «холодных» запросов в разы выше) → JIT + загрузка типов + заполнение кэшей.
- После перехода на Native AOT throughput на CPU-bound эндпоинтах упал на 5–20% ⚠️ (зависит от workload) → нет Dynamic PGO, статический код не знает реальных типов.
- Lambda/Azure Functions на consumption plan: холодный старт доминирует в счёте и latency.

## 3. Как работает под капотом

```text
JIT-путь:   Method call → Precode/stub → JIT (Tier0) → код в loader heap
                         → call counting (30) → Tier0-instrumented → Tier1 (PGO)
R2R-путь:   Method call → поиск в R2R-образе (fixups) → готовый код
                         → call counting → Tier1-instrumented (.NET 8+) → Tier1 (PGO)
Native AOT: Method call → прямой call на код, сгенерированный ILC; всё решено на этапе сборки
```

Ключевые механизмы:
- **Call counting** — runtime подменяет entry point метода на счётчик вызовов; после порога (по умолчанию 30, `DOTNET_TC_CallCountThreshold`) и задержки (`TC_CallCountingDelayMs`, 100 мс — пока идут новые Tier0-компиляции, апгрейды откладываются) метод ставится в очередь фоновой перекомпиляции.
- **OSR (On-Stack Replacement)** — метод с циклом в Tier0 может «перепрыгнуть» в оптимизированную версию посреди выполнения (с .NET 7 включён на x64/Arm64).
- **R2R-код** оптимизирован, но консервативно: нет кросс-сборочного инлайнинга вне version bubble, обращения к чужим типам/полям — через indirection cells, набор инструкций CPU — фиксированный baseline (в .NET 11 для Windows/Linux x64 — `x86-64-v3`, см. [[07 — Compilation and Deployment/Topics/readytorun]]).
- **Native AOT** — whole-program: ILC видит весь граф, может девиртуализировать sealed/единственные реализации, удаляет недостижимый код, но не знает реального распределения типов в рантайме (static PGO через `.mibc` возможен, но редко используется).

Стоимость JIT: порядка десятков–сотен микросекунд на метод Tier0 ⚠️ (сильно зависит от размера IL). Пустой ASP.NET Core Minimal API джитит несколько тысяч методов на старте; из-за того, что framework поставляется R2R, реально джитится меньше — в основном код приложения и generic-инстанциации.

## 4. История и сравнение платформ

- **.NET Framework:** только полноценный JIT (без тиров) + **NGen** — генерация нативных образов в машинный кэш (`C:\Windows\assembly\NativeImages_*`), хрупкая: любая смена зависимости инвалидирует образ.
- **.NET Core 1–2:** crossgen1 (C++, требовал runtime), R2R-формат для фреймворка. Tiered compilation — opt-in в 2.1.
- **.NET Core 3.0:** tiered compilation по умолчанию, `PublishReadyToRun` для приложений.
- **.NET 5–6:** crossgen2 (managed, кросс-таргетинг), composite R2R; OSR и Dynamic PGO — opt-in.
- **.NET 7:** Native AOT для консольных приложений (наследник CoreRT); OSR по умолчанию.
- **.NET 8:** Dynamic PGO по умолчанию; Native AOT для ASP.NET Core (Minimal API, gRPC, Worker).
- **.NET 10 (LTS):** file-based apps (`dotnet run app.cs`) публикуются Native AOT по умолчанию ⚠️.
- **.NET 11:** ISA baseline JIT/AOT поднят до `x86-64-v2`, R2R target — `x86-64-v3`; Native AOT — новый helper для interface dispatch; CLI `dotnet` сам стартует через Native AOT host (opt-out `DOTNET_CLI_ENABLEAOT=false`). Источник: [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime), [SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk).
- **Mono** (мобильные/WASM исторически) имеет собственные AOT/интерпретатор/JIT режимы — отдельная реализация, выводы CoreCLR на неё не переносить.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;
using System.Diagnostics;

var sw = Stopwatch.StartNew();
Console.WriteLine($"DynamicCodeSupported = {RuntimeFeature.IsDynamicCodeSupported}");
Console.WriteLine($"DynamicCodeCompiled  = {RuntimeFeature.IsDynamicCodeCompiled}");

// Горячий метод с виртуальным вызовом — сюда Dynamic PGO вставит guarded devirtualization
Shape s = Environment.TickCount % 2 == 0 ? new Circle() : new Square();
double sum = 0;
for (int i = 0; i < 50_000_000; i++) sum += s.Area();
Console.WriteLine($"{sum} in {sw.ElapsedMilliseconds} ms");

abstract class Shape { public abstract double Area(); }
sealed class Circle : Shape { public override double Area() => 3.14; }
sealed class Square : Shape { public override double Area() => 1.0; }
```

Наблюдение: под JIT (`dotnet run -c Release`) `IsDynamicCodeCompiled = True`; в Native AOT оба флага `False`. В JIT-асме Tier1 (`DOTNET_JitDisasm=Area` / `DOTNET_JitStdOutFile`) у вызывающего цикла видно `cmp [rax], <MethodTable Circle>` + прямой инлайн — guarded devirtualization (форма зависит от версии JIT и архитектуры). В AOT-бинарнике вызов остаётся виртуальным, если ILC не доказал единственность реализации.

## 6. Схема

```mermaid
flowchart LR
    IL["IL + metadata"] --> J0["JIT Tier0"]
    IL --> R2R["R2R code (crossgen2)"]
    IL --> ILC["ILC whole-program"]
    J0 --> Ji["Tier0 instrumented"]
    R2R --> Ji1["Tier1 instrumented"]
    Ji --> T1["Tier1 + Dynamic PGO"]
    Ji1 --> T1
    ILC --> NA["Native executable: no JIT"]
    T1 --> SS["Лучший steady state"]
    NA --> CS["Лучший cold start, меньше RSS"]
    R2R --> MID["Быстрый старт + PGO позже"]
```

## 7. Частые ошибки

- Считать Native AOT «быстрее всегда». Он быстрее **стартует** и меньше потребляет памяти; в steady state JIT + PGO часто равен или быстрее.
- Отключать tiered compilation (`TieredCompilation=false`) «для скорости» — старт ухудшится, PGO пропадёт.
- Мерить startup в Debug или через `dotnet run` (в замер попадает MSBuild).
- Не учитывать, что R2R-код *заменяется* на Tier1 под нагрузкой — бенчмарк на 10 секунд и прод на 10 часов показывают разное.
- Переносить выводы с x64 на Arm64 (Graviton/Ampere) без повторного замера.

## 8. Применение в проектах

- **ASP.NET Core:** долгоживущий монолит/API — JIT + R2R фреймворка по умолчанию; `PublishReadyToRun` даёт выигрыш на старте за счёт размера образа. Native AOT — только если все зависимости AOT-совместимы (STJ source gen, без EF Core lazy proxies, без AutoMapper reflection).
- **Микросервисы:** для scale-to-zero (KEDA, Azure Container Apps, Knative) и Lambda — R2R или Native AOT; для сервисов с постоянной нагрузкой разница на старте амортизируется.
- **Umbraco:** Native AOT невозможен (сканирование типов, плагины, Razor runtime compilation, EF Core/NPoco с reflection). Реальный рычаг — R2R + прогрев (warm-up endpoint, readiness probe после построения кэшей).

## 9. Практическое задание

1. `dotnet new webapiaot -n Spectrum -f net11.0` (шаблон с `CreateSlimBuilder` и `PublishAot=true` в csproj).
2. Опубликуй три варианта под `linux-x64` или `win-x64`:
   ```powershell
   dotnet publish -c Release -r win-x64 -o out/jit
   dotnet publish -c Release -r win-x64 -p:PublishReadyToRun=true -p:PublishAot=false -o out/r2r
   dotnet publish -c Release -r win-x64 -p:PublishAot=true -o out/aot
   ```
3. Для каждого: время до первого успешного `GET /todos` (скрипт с `Stopwatch` + цикл `Invoke-WebRequest`), RSS после 1000 запросов, размер папки, RPS через `bombardier`/`wrk` за 60 с.
4. Для JIT-варианта: `dotnet-counters monitor -n Spectrum --counters System.Runtime` — смотри число скомпилированных JIT методов и время JIT; повтори с `DOTNET_TieredPGO=0` и `DOTNET_ReadyToRun=0`.
5. Запиши таблицу и вывод: где пересекаются кривые «старт vs throughput». См. также [[11 — Practical Labs/14--native-aot-vs-jit]].

## 10. Senior/Lead вопросы

- Почему Native AOT может проигрывать JIT в steady state, и какой механизм это объясняет?
- Что произойдёт с R2R-кодом горячего метода через минуту нагрузки?
- Какие возможности платформы теряются в Native AOT и как это проверить на этапе сборки (IL3050, IL2026)?
- Как вы примете решение JIT vs R2R vs AOT для 40 микросервисов с разным профилем нагрузки?

## 11. Официальные источники

- [Tiered compilation / BOTR](https://github.com/dotnet/runtime/blob/main/docs/design/features/tiered-compilation.md)
- [Native AOT deployment](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/)
- [ReadyToRun](https://learn.microsoft.com/en-us/dotnet/core/deploying/ready-to-run)
- [Performance Improvements in .NET 8 (Dynamic PGO)](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [The Book of the Runtime](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[04 — JIT Compiler/Topics/tiered-compilation]] · [[04 — JIT Compiler/Topics/dynamic-pgo]] · [[04 — JIT Compiler/Topics/on-stack-replacement]]
- [[07 — Compilation and Deployment/Topics/native-aot]] · [[07 — Compilation and Deployment/Topics/readytorun]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming|Метапрограммирование — урок 10: выбор подхода и Native AOT]]
- [[00 — Dashboard]]
- [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу нарисовать спектр JIT → R2R → Native AOT и объяснить переходы между тирами.
- [ ] Замерил startup/RSS/RPS трёх вариантов на одной машине и записал условия.
- [ ] Объясняю, почему PGO даёт преимущество JIT в steady state.
- [ ] Могу аргументировать выбор режима для конкретного сервиса в ADR.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
