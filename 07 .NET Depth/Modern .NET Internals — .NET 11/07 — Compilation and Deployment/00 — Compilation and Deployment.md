---
title: "Compilation and Deployment"
status: not-started
difficulty: senior
estimated_hours: 19
week: 7
tags: [dotnet-internals, compilation-and-deployment]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Неделя 7. Compilation and Deployment

> [!summary] Фокус недели
> Понять весь путь от `.cs` до работающего процесса: что делает компилятор (Roslyn + source generators), что лежит в сборке (IL + metadata), что происходит на publish (ILLink trimming, crossgen2 R2R, ILC Native AOT, single-file, self-contained) и какие механизмы рантайма зависят от этого выбора (JIT, reflection, dynamic code, native interop). Итог — умение обосновать режим публикации для конкретного сервиса в ADR.

## Результат недели

К концу недели объясни архитектуру раздела без конспекта, покажи код/trace, назови trade-offs в ASP.NET Core и ответь на вопросы Senior/Lead. Конкретно:
- нарисовать спектр **JIT → ReadyToRun → Native AOT** и объяснить, что меняется в startup, steady state, памяти, размере и допустимых API;
- найти и исправить trim/AOT-предупреждения в реальном проекте;
- выбрать режим деплоя для трёх профилей: долгоживущий API, scale-to-zero consumer/serverless, CLI-инструмент;
- объяснить, почему reflection/emit/expression trees — «враги» AOT и чем их заменяют source generators.

> [!warning] Уровень утверждений
> Deployment режим — набор компромиссов по старту, размеру, совместимости и динамическому коду. Проверяй реальные ограничения trimming/AOT на **опубликованном** бинарнике, а не на `dotnet run`. Числа (МБ, мс, %) в заметках — ориентиры с ⚠️; меряй на своём железе и workload.

> [!tip] Архитектору
> Главный вопрос главы — не «какой режим быстрее», а «**какой профиль нагрузки и какая модель обновлений** у сервиса». Долгоживущий API под нагрузкой: JIT + Dynamic PGO (+ R2R для старта). Scale-to-zero и serverless: R2R или Native AOT. CLI и sidecar: Native AOT. CMS/монолит с плагинами (Umbraco): только JIT/R2R. Решение фиксируется в ADR вместе с ограничениями на библиотеки.

## Учебные темы

- [ ] [[07 — Compilation and Deployment/Topics/jit-vs-aot|JIT vs AOT]]
- [ ] [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]]
- [ ] [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]]
- [ ] [[07 — Compilation and Deployment/Topics/crossgen2|Crossgen2]]
- [ ] [[07 — Compilation and Deployment/Topics/trimming|Trimming]]
- [ ] [[07 — Compilation and Deployment/Topics/single-file-deployment|Single File Deployment]]
- [ ] [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent|Self-contained vs Framework-dependent]]
- [ ] [[07 — Compilation and Deployment/Topics/reflection-internals|Reflection Internals]]
- [ ] [[07 — Compilation and Deployment/Topics/source-generators|Source Generators]]
- [ ] [[07 — Compilation and Deployment/Topics/dynamic-code-generation|Dynamic Code Generation]]
- [ ] [[07 — Compilation and Deployment/Topics/expression-trees|Expression Trees]]
- [ ] [[07 — Compilation and Deployment/Topics/assembly-metadata|Assembly Metadata]]
- [ ] [[07 — Compilation and Deployment/Topics/native-interop|Native Interop]]
- [ ] [[07 — Compilation and Deployment/Topics/p-invoke|P/Invoke]]
- [ ] [[07 — Compilation and Deployment/Topics/libraryimport|LibraryImport]]

## Модель раздела

```mermaid
flowchart LR
    subgraph BUILD["Build time"]
      SRC["C# source"] --> ROS["Roslyn"]
      SG["Source generators / interceptors"] --> ROS
      ROS --> IL["IL + metadata assembly"]
    end
    subgraph PUBLISH["Publish time"]
      IL --> TRIM["ILLink trimming"]
      TRIM --> R2R["crossgen2 → R2R"]
      IL --> ILC["ILC → Native AOT exe"]
      R2R --> PKG["Package: FDD / self-contained / single-file / container"]
      TRIM --> PKG
      IL --> PKG
    end
    subgraph RUN["Run time"]
      PKG --> HOST["apphost → hostfxr → hostpolicy → coreclr"]
      HOST --> JIT["JIT tiers + Dynamic PGO"]
      HOST --> REFL["Reflection / Emit / Expression.Compile"]
      HOST --> INTEROP["P/Invoke / LibraryImport / COM"]
      ILC --> NRT["NativeAOT runtime: no JIT, no emit"]
    end
```

Логика главы: **чем больше работы переносится из Run time в Build/Publish time, тем быстрее старт и тем меньше свободы в рантайме.** Source generators — механизм, который переносит reflection/emit в build time и тем самым делает AOT возможным.

| Угол анализа | Что записать |
|---|---|
| Контракт | Какие API гарантированно работают в выбранном режиме (`IsDynamicCodeSupported`, trim-аннотации) |
| Реализация | Кто делает работу: Roslyn, ILLink, crossgen2, ILC, host, JIT, VM |
| Наблюдение | `DOTNET_JitDisasmSummary`, `dotnet-counters` (JIT), binlog publish, `.mstat`/sizoscope, `COREHOST_TRACE`, ILSpy |
| Production | Время до readiness, RSS, размер образа, `docker pull` при масштабировании, процесс патчинга runtime |

## Порядок чтения

1. **Карта:** [[07 — Compilation and Deployment/Topics/assembly-metadata|Assembly Metadata]] → [[07 — Compilation and Deployment/Topics/jit-vs-aot|JIT vs AOT]] — что лежит в сборке и спектр режимов.
2. **Упаковка и хостинг:** [[07 — Compilation and Deployment/Topics/self-contained-vs-framework-dependent|Self-contained vs FDD]] → [[07 — Compilation and Deployment/Topics/single-file-deployment|Single File]].
3. **Предкомпиляция:** [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]] → [[07 — Compilation and Deployment/Topics/crossgen2|Crossgen2]].
4. **Динамика в рантайме (что ломает AOT):** [[07 — Compilation and Deployment/Topics/reflection-internals|Reflection]] → [[07 — Compilation and Deployment/Topics/dynamic-code-generation|Dynamic Code]] → [[07 — Compilation and Deployment/Topics/expression-trees|Expression Trees]].
5. **Закрытый мир:** [[07 — Compilation and Deployment/Topics/trimming|Trimming]] → [[07 — Compilation and Deployment/Topics/source-generators|Source Generators]] → [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]].
6. **Граница с нативом:** [[07 — Compilation and Deployment/Topics/native-interop|Native Interop]] → [[07 — Compilation and Deployment/Topics/p-invoke|P/Invoke]] → [[07 — Compilation and Deployment/Topics/libraryimport|LibraryImport]].

Перекрытие с курсом **Метапрограммирование и Zero-Allocation**: здесь — механика рантайма («как это сделано»), там — прикладная практика на сквозном примере маппера `DbDataReader → T`. Рекомендуемая связка: тема Internals → соответствующий урок курса.

| Тема Internals | Урок курса Метапрограммирование |
|---|---|
| Reflection Internals | [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена\|05 — Reflection]], [[Метапрограммирование и Zero-Allocation в .NET — курс/06 — Reflection vs Compiled Delegates\|06 — Compiled Delegates]] |
| Expression Trees | [[Метапрограммирование и Zero-Allocation в .NET — курс/07 — Expression Trees и Expression.Compile\|07 — Expression Trees]] |
| Dynamic Code Generation | [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit\|08 — IL Emit]] |
| Source Generators | [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators\|09 — Source Generators]] |
| Native AOT, Trimming | [[Метапрограммирование и Zero-Allocation в .NET — курс/10 — Выбор подхода, Native AOT и trimming\|10 — Native AOT и trimming]] |

## Ключевые числа и дефолты (.NET 11)

| Параметр | Значение | Комментарий |
|---|---|---|
| Порог tiering | 30 вызовов, задержка 100 мс | `DOTNET_TC_CallCountThreshold`, `TC_CallCountingDelayMs` |
| Dynamic PGO | включён по умолчанию с .NET 8 | для JIT и R2R-кода (instrumented tier) |
| ISA baseline JIT/AOT x64 | `x86-64-v2` (.NET 11) | старое железо без SSE4.2/POPCNT не запустится |
| R2R target x64 Windows/Linux | `x86-64-v3` (.NET 11) | на v2-CPU часть R2R-кода отвергается → JIT |
| R2R target Arm64 | Windows `armv8.2-a + RCPC`, Linux `armv8.0-a + LSE` | Apple M1 без изменений |
| `-r <rid>` подразумевает self-contained? | нет, с .NET 8 | нужен явный `--self-contained` |
| Roll-forward по умолчанию | `Minor` (+ последний patch) | `RollForward` / `DOTNET_ROLL_FORWARD` |
| `TrimMode` по умолчанию | `full` (с .NET 7) | только self-contained |
| Native AOT optimized publish | `UseOptimizedPublish=false` в .NET 11 | по умолчанию true с .NET 12 |
| Размер R2R-сборки | ≈2–3× IL ⚠️ | зависит от кода |
| Hello world Native AOT | ≈1–2 МБ ⚠️; Minimal API ≈ 10 МБ ⚠️ | с `InvariantGlobalization`, `Size` |
| Поддержка | .NET 10 — LTS; .NET 11 — STS (GA 2026-11-10) | выбор TFM для сервисов |

Источники .NET 11: [runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime), [SDK what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk) (проверено 2026-12-18).

## Матрица решений по деплою

| Профиль | Рекомендация | Почему |
|---|---|---|
| Долгоживущий API под постоянной нагрузкой | FDD на `aspnet` образе, JIT + PGO, опционально R2R | лучший steady state, патчи runtime через базовый образ |
| Автоскейлинг с частыми холодными стартами | R2R (+ прогрев) | быстрее старт без ограничений AOT |
| Scale-to-zero / Lambda / Functions | Native AOT, если стек совместим; иначе R2R | холодный старт = latency и деньги |
| CLI / sidecar / agent на хостах | Native AOT или single-file + trimming | один файл, мгновенный старт, нет зависимости от runtime |
| Монолит/CMS с плагинами (Umbraco) | FDD + R2R | reflection, сканирование, Razor — AOT невозможен |
| Нативные зависимости (ML, медиа, железо) | RID-специфичный publish, CI-матрица RID | `.so`/`.dll` под каждую платформу |

## Что архитектор должен знать vs deep-dive

| Must know (архитектор/лид) | Deep-dive (по необходимости) |
|---|---|
| Спектр JIT/R2R/AOT и их trade-offs | Формат R2R-секций, fixups, version bubble |
| Что запрещено в AOT и как это ловит CI (IL2xxx/IL3xxx) | Алгоритм ILC dependency graph, `.mstat`-анализ |
| FDD vs SCD как модель патчинга, roll-forward | Probing hostfxr/hostpolicy, `deps.json` |
| Source generators как замена reflection; цена для IDE | Incremental pipeline, interceptors |
| Reflection/emit/expression trees: цена старта и AOT | `RuntimeTypeCache`, `LambdaCompiler`, `DynamicScope` |
| Binary breaking changes и package validation | Таблицы metadata и кодирование токенов |
| Interop как граница надёжности; LibraryImport как стандарт | IL-стабы, GC-переходы, custom marshallers |

## Практика

Лабораторные из [[11 — Practical Labs/00 — Practical Labs]], относящиеся к главе:
- [[11 — Practical Labs/14--native-aot-vs-jit]] — **основная**: размер, старт, RSS и steady state JIT vs R2R vs Native AOT (расширена в п. 9 [[07 — Compilation and Deployment/Topics/jit-vs-aot]]).
- [[11 — Practical Labs/01--decompile-c-to-il]] — metadata, токены, IL (для [[07 — Compilation and Deployment/Topics/assembly-metadata]]).
- [[11 — Practical Labs/08--jit-assembly]] — `DOTNET_JitDisasm` для P/Invoke-переходов и `UnsafeAccessor`.
- [[11 — Practical Labs/09--dynamic-pgo-benchmark]] — почему JIT + PGO выигрывает steady state у AOT.

Мини-проект недели: взять один свой сервис, опубликовать FDD / R2R / (если возможно) Native AOT, собрать таблицу метрик и написать ADR «режим публикации». Фиксируй версии SDK, runtime, ОС, архитектуру CPU, конфигурацию и команду запуска. Не превращай один замер в универсальное утверждение.

## Ошибки и анти-паттерны

- Принимать деталь CoreCLR за гарантию C#.
- Объяснять performance без контролируемого эксперимента.
- Переносить вывод между .NET Framework, разными версиями .NET и архитектурами CPU без проверки.
- Оптимизировать до определения горячего пути.
- Подавлять IL2026/IL3050 вместо исправления; тестировать AOT через `dotnet run`.
- Выбирать Native AOT «потому что быстрее», не проверив steady state и совместимость зависимостей.
- Self-contained без процесса регулярной пересборки под патчи runtime.

## Применение

- **ASP.NET Core:** Minimal API + `CreateSlimBuilder` + STJ source gen + RDG — путь к AOT; MVC/Razor — JIT/R2R. Измеряй время до readiness и первые запросы после деплоя.
- **Микросервисы:** startup, контейнерные лимиты, размер образа, scale-to-zero; платформенные библиотеки команды — `IsAotCompatible`; LTS vs STS как политика обновления.
- **Umbraco:** FDD/R2R, прогрев кэшей; reflection-сканирование (`TypeLoader`) — главная статья старта; AOT/trimming неприменимы к CMS-хосту, но применимы к вспомогательным утилитам и webhook-сервисам.

## Вопросы Senior/Lead

- Как проверить это утверждение в конкретном runtime и что будет опровергающим результатом?
- Где граница между публичным контрактом и implementation detail?
- Какое production-измерение подтвердит, что механизм влияет на пользовательскую задержку?
- Для 30 микросервисов с разными профилями: какую политику публикации и проверки AOT-совместимости вы внедрите?
- Как связаны source generators, trimming и Native AOT в одну стратегию?

## Источники

- [runtime](https://github.com/dotnet/runtime) · [BOTR](https://github.com/dotnet/runtime/tree/main/docs/design/coreclr/botr) (ReadyToRun overview/format, type loader, CLR ABI)
- [roslyn](https://github.com/dotnet/roslyn) (incremental generators, interceptors)
- [designs](https://github.com/dotnet/designs) (single-file design)
- [Deploying .NET apps](https://learn.microsoft.com/en-us/dotnet/core/deploying/) · [Native AOT](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/) · [Trimming](https://learn.microsoft.com/en-us/dotnet/core/deploying/trimming/trim-self-contained) · [ReadyToRun](https://learn.microsoft.com/en-us/dotnet/core/deploying/ready-to-run)
- [Native interop](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime) · [SDK](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/sdk)
- [Stephen Toub — Performance Improvements in .NET N](https://devblogs.microsoft.com/dotnet/author/toub/)
- [learn (ru)](https://learn.microsoft.com/ru-ru/dotnet/)

## Связанные заметки

- [[00 — Dashboard]]
- [[04 — JIT Compiler/00 — JIT Compiler]] · [[01 — CLR Architecture/00 — CLR Architecture]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление|Курс: Метапрограммирование и Zero-Allocation в .NET]]

## Критерии завершения

- [ ] Объясняю тему и ограничения реализации без заметки.
- [ ] Выполнил лабораторную и сохранил условия эксперимента.
- [ ] Сопоставил с .NET Framework и современным .NET.
- [ ] Ответил на вопросы Senior/Lead и записал пробелы.
- [ ] Написал ADR «режим публикации» для своего сервиса.
- [ ] Запланировал повторение через 1, 3, 7, 14 и 30 дней.
