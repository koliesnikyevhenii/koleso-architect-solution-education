---
title: "Modern .NET Internals — Dashboard"
status: not-started
difficulty: advanced
estimated_hours: 163
week: null
tags: [dotnet-internals, learning-plan, dashboard]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Modern .NET Internals — .NET 11

> [!summary] Цель
> За ~15 недель (10–12 ч/нед) обновить модель CLR/runtime, опираясь на опыт .NET Lead и CLR via C#. Фокус — не синтаксис C#, а то, что реально происходит в runtime, JIT, GC, async и production.

## Результат обучения

- [ ] Объяснить путь от C# до IL, загрузки типа и машинного кода.
- [ ] Разбирать layout объектов, GC-поведение и allocation hot paths.
- [ ] Читать JIT disassembly, traces, dumps и счётчики runtime.
- [ ] Обосновывать выбор между async-моделями, pooling, JIT/AOT и deployment options.
- [ ] Перенести знания на ASP.NET Core, микросервисы и Umbraco.
- [ ] Отличать гарантии API от деталей конкретной реализации и preview-функций.

## План на 8 недель

Расчёт (обновлено 2026-12-18, после дописывания всех тем): **≈163 ч** с лабораторными — ≈138 ч тем + ≈25 ч лаб. При 10–12 ч/нед это ~15 недель: «Неделя» ниже = раздел, на большинство уходит 2 календарные недели. Минимальный путь архитектора — блоки «must know» в каждом обзоре главы (≈40–50 ч).

| Неделя | Раздел | Оценка | Фокус |
|---|---|---:|---|
| 1 | [[01 — CLR Architecture/00 — CLR Architecture]] | 18 ч | загрузка, metadata, типы, dispatch, EH |
| 2 | [[02 — Memory Management/00 — Memory Management]] | 19 ч | layout, byref-like, pooling, native memory |
| 3 | [[03 — Garbage Collector/00 — Garbage Collector]] | 17 ч | поколения, roots, LOH/POH, диагностика |
| 4 | [[04 — JIT Compiler/00 — JIT Compiler]] | 23 ч | tiering, PGO, оптимизации и disassembly |
| 5 | [[05 — Threading and Concurrency/00 — Threading and Concurrency]] | 20 ч | ThreadPool, синхронизация, memory model |
| 6 | [[06 — Async Internals/00 — Async Internals]] | 25 ч | state machine, continuations, Runtime Async (preview в .NET 11) |
| 7 | [[07 — Compilation and Deployment/00 — Compilation and Deployment]] | 19 ч | AOT, R2R, trimming, interop |
| 8 | [[08 — Performance Engineering/00 — Performance Engineering]] | 22 ч | измерения, профилирование, production case |

## Навигация

- [[09 — Interview Questions/00 — Interview Questions]]
- [[10 — Resources/00 — Resources]]
- [[11 — Practical Labs/00 — Practical Labs]]
- [[12 — Whats New in .NET 11/00 — Whats New in .NET 11]]
- [[13 — Glossary/00 — Glossary]]

## Общий прогресс

Разделы завершены: **0 / 8**. Обновляй чек-листы ниже вручную; Dataview в Vault не найден.

- [ ] Неделя 1 — CLR Architecture
- [ ] Неделя 2 — Memory Management
- [ ] Неделя 3 — Garbage Collector
- [ ] Неделя 4 — JIT Compiler
- [ ] Неделя 5 — Threading and Concurrency
- [ ] Неделя 6 — Async Internals
- [ ] Неделя 7 — Compilation and Deployment
- [ ] Неделя 8 — Performance Engineering

## Практические задания

См. [[11 — Practical Labs/00 — Practical Labs]] — 15 воспроизводимых лабораторных. Начни с IL, object layout и async state machine; заверши профилированием ASP.NET Core.

## Повторение

При завершении темы впиши дату в её `last_reviewed`, затем создай даты повторения `+1, +3, +7, +14, +30 дней` в своём календаре или чек-листе. Это интервалы от фактического завершения темы, не заранее зашитые даты.

| Интервал | Действие |
|---|---|
| +1 день | Воспроизвести модель по памяти за 5 минут |
| +3 дня | Ответить на вопросы собеседования без заметки |
| +7 дней | Выполнить мини-практику или прочитать disassembly/trace |
| +14 дней | Объяснить trade-offs на примере production |
| +30 дней | Повторить ошибочные вопросы и обновить `next_review` |

## Повторение материала

- [ ] Что происходит с локальными переменными после `await`?
- [ ] Чем allocation в managed heap отличается от native allocation?
- [ ] Когда GC compaction невозможна или дорога?
- [ ] Как доказать, что узкое место — CPU, а не I/O или contention?
- [ ] Какие утверждения о Runtime Async в .NET 11 являются preview и как его opt-in?

## Книги и опорные материалы

- Jeffrey Richter, *CLR via C#* — историческая база и модель CLR.
- Konrad Kokosa, *Pro .NET Memory Management* — memory/GC.
- Joseph Albahari, *C# in a Nutshell* — справочник языка и runtime API.
- Stephen Cleary, *Concurrency in C# Cookbook* — async/concurrency patterns.
- [[10 — Resources/00 — Resources]] — проверенные primary sources.


## Связанные заметки в репозитории

- [[How .Net Actually Works]] — существующая короткая заметка, оставить как входную ссылку.
- [[dotnet-performance-tips-1m-users]] — практические аспекты производительности ASP.NET Core.
- [[Race condition]] — полезно для недели 5.
- [[HttpClient Best Practices в Minimal API]] — HTTP/I/O и производительность веб-слоя.
