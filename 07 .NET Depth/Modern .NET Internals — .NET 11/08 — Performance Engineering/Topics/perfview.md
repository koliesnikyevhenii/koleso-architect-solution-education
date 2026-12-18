---
title: "PerfView"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# PerfView

> [!summary] Коротко
> PerfView — бесплатный профайлер Microsoft (автор — Vance Morrison) на базе ETW и библиотеки TraceEvent. Уродливый UI, но самый глубокий анализ .NET-трасс: CPU и Thread Time стеки с группировкой/фолдингом, GC Stats, JIT Stats, аллокации, heap snapshots с diff, StartStop-активности запросов. Открывает и `.nettrace` из `dotnet-trace` с Linux. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Один `PerfView.exe` (xcopy, Windows). Источники:
- **Collect** (ETW): kernel (CPU samples, context switches, disk/file I/O, network) + CLR-провайдеры → `.etl.zip` (с merge символов JIT).
- **Open**: `.etl`, `.nettrace`, `.gcdump`, `.dmp` (heap из дампа).

Ключевые представления: **CPU Stacks**, **Thread Time (with StartStop Activities) Stacks**, **GCStats**, **JITStats**, **GC Heap Alloc Ignore Free (Coarse Sampling)**, **Heap Snapshot** + **Diff**, **Events** (сырые события с фильтрами), **Any Stacks**.

## 2. Зачем это нужно

Когда `dotnet-trace report` и speedscope мало: нужно сгруппировать стеки по модулям (`GroupPats`), сфолдить мелочь (`Fold%`), исключить ожидания, сравнить два профиля (regression), посмотреть каждую GC с причиной, поколением и паузой (GCStats), понять почему старт медленный (JITStats + loader). Стандарт де-факто в команде .NET runtime: Toub-посты и GC-разборы Maoni Stephens делаются в PerfView.

## 3. Как работает под капотом

- **ETW**: kernel-сессия + user-сессия; CPU sample от kernel profiler (по умолчанию ~1 ms, `/CpuSampleMSec`), стеки ядра и user-mode раскручиваются ETW (stack walking, для x64 — по frame pointers/unwind). JIT-методы резолвятся по CLR rundown (`MethodLoadVerbose`, `MethodILToNativeMap`).
- **TraceEvent** парсит события в модель `TraceLog` → `StackSource` → дерево вызовов. Все представления — один и тот же движок стеков с фильтрами: `IncPats`/`ExcPats` (включить/исключить), `GroupPats` (свернуть `System.*` в одно имя), `FoldPats`/`Fold%` (сложить мелкие узлы в родителя).
- **Thread Time** использует CSwitch + ReadyThread события: каждый промежуток потока помечается `CPU_TIME` или `BLOCKED_TIME` с причиной ожидания; «with StartStop Activities» привязывает время к `Activity` (ASP.NET Core запрос, `HttpClient` вызов) — видно, где запрос ждал, даже через `await`.
- **Heap Snapshot**: GCHeapDump-события → граф → dominator-подобный «spanning tree» для retained size.

## 4. История и сравнение платформ

- Внутренний инструмент CLR-команды с ~2010, открыт на GitHub (`microsoft/perfview`), развивается до сих пор.
- **.NET Framework / .NET на Windows:** ETW-сбор, полная картина (kernel + CLR).
- **Linux:** сбор `dotnet-trace`/`collect-linux` (или исторический `perfcollect`) → анализ `.nettrace` в PerfView на Windows; часть представлений (BLOCKED_TIME) без kernel-событий недоступна.
- Альтернативы: WPR/WPA (Windows Performance Toolkit), VS Profiler, dotTrace, speedscope (только flame graph), Ultra.

## 5. Пример C# / IL

Профилируем StartStop-активности ASP.NET Core:

```csharp
app.MapGet("/order/{id:int}", async (int id, HttpClient http, AppDb db) =>
{
    var order = await db.Orders.FindAsync(id);                       // SQL
    var price = await http.GetFromJsonAsync<decimal>($"http://pricing/{id}"); // HTTP
    return Results.Ok(new { order, price });
});
```

```text
PerfView.exe /ThreadTime /MaxCollectSec:60 /AcceptEULA collect order.etl
PerfView.exe /nogui /AcceptEULA /CircularMB:500 /StopOnPerfCounter:"Processor:% Processor Time:_Total>90" collect
PerfView.exe /GCCollectOnly /nogui collect gc.etl         # только GC, минимальный overhead, можно часами
```

Workflow: `Thread Time (with StartStop Activities)` → `ByName` → `IncPats: Activity` → раскрой `Microsoft-AspNetCore-Hosting/Request` → видно `BLOCKED_TIME` в `SqlClient` vs `HttpClient`. Для `.nettrace`: Open → «Thread Time (with StartStop Activities)» тоже есть ⚠️ (зависит от включённых провайдеров).

## 6. Схема

```mermaid
flowchart LR
    C1["PerfView collect (ETW kernel + CLR)"] --> E[".etl.zip"]
    C2["dotnet-trace (Linux/контейнер)"] --> N[".nettrace"]
    C3["dotnet-gcdump"] --> G[".gcdump"]
    E & N & G --> T["TraceEvent → TraceLog"]
    T --> V1["CPU / Thread Time Stacks<br/>GroupPats, FoldPats, Diff"]
    T --> V2["GCStats / JITStats"]
    T --> V3["Heap Snapshot + Diff"]
    T --> V4["Events view"]
```

## 7. Частые ошибки

- Не дать завершиться merge/rundown → `?!` вместо имён.
- Смотреть CPU Stacks при проблеме ожидания — нужен Thread Time.
- Не использовать `GroupPats`/`Fold%` → тонуть в тысячах кадров фреймворка.
- Долгий полный сбор на prod-сервере → гигабайты; для долгих наблюдений `/CircularMB` + триггер `/StopOn...`.
- Забыть про символы нативных модулей (`_NT_SYMBOL_PATH`).
- Сравнивать профили без Diff (`Diff` в меню стеков против baseline).

## 8. Применение в проектах

- **ASP.NET Core:** Thread Time с активностями — лучший способ увидеть, на что запрос тратит wall-clock (БД, HTTP, lock, GC-паузы). GCStats: Pause Time, % GC, причины (AllocSmall, LOH, Induced).
- **Микросервисы (Linux):** собирай `dotnet-trace`, анализируй в PerfView на рабочей машине; GCStats из `.nettrace` с профилем `gc-collect` работает.
- **Umbraco (часто Windows/IIS):** PerfView прямо на сервере (xcopy) — `/ThreadTime` во время медленного publish; JITStats при медленном старте после деплоя (много сборок пакетов, ModelsBuilder).

> [!tip] Архитектору
> PerfView — инструмент доказательной аналитики: Diff двух профилей «релиз N vs N+1» превращает «стало медленнее» в конкретный метод. Полезно иметь в команде хотя бы одного человека, кто им свободно владеет.

## 9. Практическое задание

1. Скачай PerfView с GitHub Releases, `PerfView.exe /ThreadTime collect` на эндпоинте §5 под нагрузкой 30 s.
2. Thread Time (with StartStop Activities): найди доли SQL vs HTTP vs CPU одного запроса.
3. CPU Stacks: в `GroupPats` выбери предустановку `[group module entries]` (свернуть фреймворк до модулей), `Fold% = 1`, затем `Diff` против baseline-профиля.
4. GCStats: найди самую долгую паузу и её причину.
5. Открой `.nettrace` с Linux-контейнера и `.gcdump`-ы из темы [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] — сделай Diff.

## 10. Senior/Lead вопросы

- Чем CPU Stacks отличается от Thread Time и когда какой?
- Что делает rundown и merge при сборе ETW?
- Как PerfView связывает время с HTTP-запросом через `await`?
- Как собрать трассу только на момент проблемы (триггеры)?

## 11. Официальные источники

- [microsoft/perfview](https://github.com/microsoft/perfview) · встроенный PerfView User's Guide (Help)
- [Vance Morrison — PerfView tutorial videos (Channel 9 / YouTube)](https://learn.microsoft.com/en-us/shows/perfview-tutorial/) ⚠️ ссылка могла измениться
- [TraceEvent library](https://github.com/microsoft/perfview/blob/main/documentation/TraceEvent/TraceEventLibrary.md)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/cpu-profiling|CPU Profiling]] · [[08 — Performance Engineering/Topics/eventpipe|EventPipe]] · [[08 — Performance Engineering/Topics/dotnet-trace|dotnet-trace]]
- [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]] · [[04 — JIT Compiler/Topics/tiered-compilation|Tiered Compilation]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Собрал ETW-трассу и открыл `.nettrace` с Linux.
- [ ] Использую IncPats/ExcPats/GroupPats/Fold и Diff.
- [ ] Прочитал GCStats и JITStats своего сервиса.
- [ ] Разложил wall-clock одного запроса по активностям.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
