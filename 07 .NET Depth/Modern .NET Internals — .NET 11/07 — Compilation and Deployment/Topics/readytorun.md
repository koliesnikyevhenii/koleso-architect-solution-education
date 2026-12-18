---
title: "ReadyToRun"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ReadyToRun

> [!summary] Коротко
> ReadyToRun (R2R) — формат сборки, в которой рядом с IL лежит предкомпилированный нативный код. Runtime использует этот код вместо первичной JIT-компиляции, а tiered compilation позже заменяет горячие методы на Tier1 с PGO. R2R сохраняет полную совместимость (IL остаётся, JIT доступен) и поэтому является «безопасным» способом ускорить старт. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> R2R — дефолтный рычаг для холодного старта **без** ограничений Native AOT. Он подходит для Umbraco, MVC, EF Core-приложений. Цена — размер сборок (≈2–3× IL ⚠️) и чуть более слабый код до перехода в Tier1. Включайте для сервисов, где важны старт и время до readiness.

## 1. Что это такое

R2R-сборка — обычный PE/COFF файл с CLI-заголовком и метаданными, плюс **ManagedNativeHeader** → `READYTORUN_HEADER` с секциями:
- **MethodDefEntryPoints** — таблица «MethodDef token → RVA нативного кода»;
- **InstanceEntryPoints** — hashtable для generic-инстанциаций, скомпилированных внутри образа;
- **ImportSections** — indirection cells (fixups) на всё внешнее: MethodTable'ы, поля, статические базы, методы других сборок, helper'ы runtime;
- **RuntimeFunctions / UnwindInfo / GCInfo / EH info**;
- **ManifestMetadata**, **InliningInfo**, **ProfileDataInfo** и др.

Ключевая идея — **version resilience**: код не «впаивает» смещения полей и layout типов из *других* сборок, а обращается к ним через fixup-ячейки, которые runtime заполняет при первом использовании. Поэтому R2R-сборка остаётся валидной после servicing-обновления фреймворка (в отличие от NGen-образа .NET Framework).

## 2. Зачем это нужно

- Сокращает время старта: меньше методов проходит через JIT. Весь shared framework (`System.Private.CoreLib`, ASP.NET Core) уже поставляется R2R — поэтому «пустой» сервис стартует быстро даже без `PublishReadyToRun`.
- Для приложения `PublishReadyToRun=true` компилирует **ваши** сборки и NuGet-зависимости.
- Симптомы, которые объясняет R2R: «после обновления базового образа на машине без AVX2 старт стал медленнее» (R2R-код отвергнут из-за ISA, см. ниже); «в dotnet-counters всё ещё тысячи JIT-методов» (generic-инстанциации через границу bubble, лямбды, rejit в Tier1).

## 3. Как работает под капотом

**Загрузка метода:**
1. При подготовке `MethodDesc` к первому вызову runtime ищет код в R2R-образе (`ReadyToRunInfo::GetEntryPoint`).
2. Проверяет **fixups** метода: каждую ячейку импорта нужно разрешить (загрузить тип, проверить layout). Если fixup не может быть удовлетворён (например, layout типа из другой сборки изменился и проверка `Check_TypeLayout` / `Verify_FieldOffset` не прошла) — код **отвергается**, метод уходит в JIT.
3. Код публикуется как entry point; включается call counting. После порога метод попадает в очередь tiering: с .NET 8 сначала **Tier1-instrumented** (сбор PGO для R2R-кода), затем **Tier1**.

**Version bubble:** по умолчанию bubble = одна сборка. Инлайнинг через границу bubble запрещён (кроме методов, помеченных `[NonVersionable]` в CoreLib — `Span<T>` indexer, `String.Length` и т.п.). `Composite` R2R (`PublishReadyToRunComposite`) объединяет несколько сборок (или весь фреймворк + приложение при self-contained) в один bubble → больше инлайнинга, общие generic-инстанциации, но образ теряет version resilience внутри bubble и требует совместного обновления.

**Generic'и:** инстанциация `List<MyStruct>` компилируется в образ, где объявлен `MyStruct` или в одном bubble. Инстанциации, «принадлежащие» нескольким bubble'ам без общего владельца, остаются JIT'у.

**Отказ от R2R-кода целиком:** если образ скомпилирован против несовместимой версии фреймворка (major version bubble), или ISA-проверка не проходит — runtime игнорирует нативный код. Переменная `DOTNET_ReadyToRun=0` отключает использование R2R полностью (удобно для экспериментов).

**ISA в .NET 11:** R2R target для Windows/Linux x64 поднят до `x86-64-v3` (AVX2, BMI1/2, FMA, LZCNT, MOVBE), JIT/AOT minimum — `x86-64-v2`. На CPU уровня v2 методы, чьё R2R-тело зависит от v3, перекомпилируются JIT'ом → дополнительный overhead старта. Arm64 Windows — `armv8.2-a + RCPC`, Linux — `armv8.0-a + LSE`. Источник: [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime).

**.NET 11:** `Comparer<T>.Default`/`EqualityComparer<T>.Default` специализируются прямо в R2R-образе (раньше reflection вынуждал JIT), до 20× на операциях коллекций по данным Microsoft; снято ограничение на инлайнинг runtime-async методов в crossgen2.

## 4. История и сравнение платформ

- **.NET Framework: NGen** — полностью нативный образ в машинном кэше, fragile: зависит от точных версий всех сборок, инвалидация при обновлениях, сервис `mscorsvw.exe` пересобирает образы в фоне. Нет tiering → NGen-код живёт вечно.
- **.NET Core 1.0–2.x:** R2R-формат для framework, crossgen1 (C++).
- **.NET Core 3.0:** `PublishReadyToRun` для приложений + tiered compilation → R2R-код заменяется на Tier1.
- **.NET 5/6:** crossgen2, composite mode, кросс-компиляция.
- **.NET 8:** instrumented tier для горячих R2R-методов (Dynamic PGO применим к R2R-коду).
- **.NET 11:** повышение ISA target, специализация default comparers, partial R2R для MAUI/macios.

## 5. Пример C# / IL

```csharp
// Program.cs — посмотрим, какие методы пришли из R2R, а какие джитились
using System.Runtime.CompilerServices;

for (int i = 0; i < 100; i++) Hot(i);
Console.WriteLine(Generic<DateOnly>.Describe());

[MethodImpl(MethodImplOptions.NoInlining)]
static int Hot(int x) => x * 2 + 1;

static class Generic<T> { public static string Describe() => typeof(T).Name; }
```

```powershell
dotnet publish -c Release -r win-x64 -p:PublishReadyToRun=true -o out/r2r
$env:DOTNET_JitStdOutFile="jit.txt"; $env:DOTNET_JitDisasmSummary="1"
./out/r2r/App.exe
Get-Content jit.txt | Select-String "Hot|Generic"
```

Ожидаемое наблюдение: в `JitDisasmSummary` нет строки `Hot [Tier0]` (код взят из R2R), но после 30+ вызовов (если программа живёт дольше задержки tiering) появится `Hot [Instrumented Tier1]` / `[Tier1]`. Для `Generic<DateOnly>` — зависит от того, смог ли crossgen2 положить инстанциацию в образ. Формат вывода зависит от версии JIT. Содержимое образа: `dotnet tool install -g R2RDump` ⚠️ (инструмент из dotnet/runtime, может требовать сборки из исходников) или ILSpy (показывает R2R-секцию с дизассемблером).

## 6. Схема

```mermaid
flowchart LR
    C["First call of method"] --> L{"Code in R2R image?"}
    L -- no --> T0["JIT Tier0"]
    L -- yes --> F{"Fixups resolved and ISA ok?"}
    F -- no --> T0
    F -- yes --> R["Use R2R code"]
    R --> CC["Call counting"]
    T0 --> CC
    CC --> TI["Tier1 instrumented"]
    TI --> T1["Tier1 with PGO"]
```

## 7. Частые ошибки

- Ждать, что R2R уберёт JIT полностью — generic'и, лямбды в чужих bubble'ах, dynamic code и rejit в Tier1 всё равно джитятся.
- Публиковать без RID: R2R требует `-r <rid>` (код платформенно-специфичен).
- Включать composite для приложения с независимым обновлением зависимостей — теряется version resilience.
- Не учитывать рост размера образа контейнера и время `docker pull` при холодном масштабировании — иногда выигрыш старта съедается загрузкой слоя.
- Отключать tiering (`DOTNET_TieredCompilation=0`) в R2R-приложении: R2R-код используется, но **никогда не заменяется** на Tier1 с PGO — steady state хуже, а методы без R2R-кода сразу компилируются полной оптимизацией (медленнее старт). Проверяй через JitDisasmSummary.

## 8. Применение в проектах

- **ASP.NET Core:** `PublishReadyToRun=true` в Dockerfile publish-стадии; измерь время до первого 200 OK и readiness. Часто даёт −20…−40% старта ⚠️ на крупных приложениях с большим кодом приложения.
- **Микросервисы:** R2R + `TieredPGO` по умолчанию — лучший компромисс для сервисов с автоскейлингом, которые всё же нуждаются в полном фреймворке (EF Core, MVC, reflection).
- **Umbraco:** самый реалистичный способ ускорить старт CMS-хоста (много сборок Umbraco + плагины). Комбинировать с прогревом кэшей контента и Examine-индексов в фоне.

## 9. Практическое задание

1. Возьми реальный API (или Umbraco-сайт локально). Опубликуй с `PublishReadyToRun=false` и `true`.
2. Для каждого: `dotnet-counters monitor --counters System.Runtime -- ./App` (или `-n App`) — запиши число JIT-компилированных методов и JIT time за первые 30 с; время до первого ответа.
3. Запусти R2R-вариант с `DOTNET_ReadyToRun=0` — убедись, что эффект исчез.
4. Сравни размер папки publish.
5. Опционально: `-p:PublishReadyToRunComposite=true` с `--self-contained` — размер/старт.

## 10. Senior/Lead вопросы

- Как R2R остаётся корректным после патча фреймворка, а NGen — нет?
- Почему горячий метод в R2R-приложении через минуту всё равно перекомпилируется?
- Что изменилось в .NET 11 с ISA target и как это проявится на старом железе в датацентре?
- Когда composite R2R оправдан, а когда вреден?

## 11. Официальные источники

- [ReadyToRun deployment overview](https://learn.microsoft.com/en-us/dotnet/core/deploying/ready-to-run)
- [BOTR: ReadyToRun Overview](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/readytorun-overview.md)
- [ReadyToRun format](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/readytorun-format.md)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/crossgen2]] · [[07 — Compilation and Deployment/Topics/jit-vs-aot]]
- [[04 — JIT Compiler/Topics/tiered-compilation]] · [[04 — JIT Compiler/Topics/dynamic-pgo]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю fixups, version bubble и почему R2R version-resilient.
- [ ] Показал на JitDisasmSummary, какие методы пришли из R2R, а какие JIT.
- [ ] Измерил эффект `PublishReadyToRun` на реальном сервисе.
- [ ] Знаю ISA-изменения .NET 11 и их влияние.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
