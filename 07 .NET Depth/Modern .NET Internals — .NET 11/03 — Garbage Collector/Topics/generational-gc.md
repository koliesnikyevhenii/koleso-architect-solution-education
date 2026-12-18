---
title: "Generational GC"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 3
tags: [dotnet-internals, garbage-collector, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Generational GC

> [!summary] Коротко
> Generational GC опирается на **weak generational hypothesis**: большинство объектов умирает молодыми. Поэтому кучу делят по возрасту и часто собирают только молодую часть. Цена — **write barrier + card table**, которые отслеживают ссылки «старое → молодое». Часть главы [[03 — Garbage Collector/00 — Garbage Collector]].

## 1. Что это такое

Generational GC — стратегия, в которой:
- объекты получают «возраст» = число пережитых сборок (в CoreCLR: поколения 0, 1, 2);
- **эфемерная сборка** (gen0 или gen0+gen1) обходит только молодые объекты, а старые считает живыми;
- чтобы не пропустить молодой объект, на который ссылается **только** старый, runtime ведёт **remembered set** — в CoreCLR это **card table**.

Контракт для кода: никакого. Поколение объекта — implementation detail, хотя и доступное через `GC.GetGeneration(obj)`.

## 2. Зачем это нужно

Без поколений каждая сборка обходит весь живой граф: при 4 ГБ живых данных в Umbraco-кеше это сотни миллисекунд на каждый GC. С поколениями gen0 GC обходит только объекты, созданные с прошлой сборки (обычно единицы–десятки МБ), плюс «грязные» карты. Типичное соотношение в здоровом веб-сервисе: gen0 : gen1 : gen2 ≈ 100 : 10 : 1.

Production-симптом, который объясняет модель: «**mid-life crisis**» — объекты живут достаточно долго, чтобы попасть в gen2, и сразу после умирают (кеш на 30 секунд, буферы длинных запросов, сессии). Они раздувают gen2 и вызывают дорогие full GC.

## 3. Как работает под капотом

**Почему гипотеза работает в .NET**: временные строки, DTO, LINQ-итераторы, closures, `Task`, буферы сериализации — живут в пределах запроса.

**Write barrier.** JIT заменяет каждую запись ссылки в поле/элемент массива на heap на вызов helper'а:

```text
obj.Child = child   →   call CORINFO_HELP_ASSIGN_REF   ; rdi=&obj.Child, rsi=child (x64 SysV)
```

Helper: (1) записывает ссылку; (2) если `child` лежит в эфемерном диапазоне (или, с regions, в более молодом поколении — точность зависит от выбранного варианта барьера), (3) выставляет байт в **card table**, соответствующий адресу `&obj.Child`. Карта покрывает небольшое окно памяти (сотни байт на 64-bit ⚠️), карты группируются в **card bundles** для быстрого пропуска чистых областей.

**Ephemeral GC mark phase:** корни (стеки, handles, statics) + все объекты в «грязных» картах старших поколений считаются источниками ссылок. GC сканирует только эти окна, а не весь gen2.

**Варианты барьера.** Runtime на x64 динамически переключает реализацию барьера (precise/imprecise, с проверкой региона или без) в зависимости от конфигурации GC; в .NET 10 то же сделано для Arm64 (10 специализированных вариантов, GC pause −8…−20% по данным Microsoft). В .NET 11 JIT доказывает, что пишет в heap/не в heap, для целых struct copies (dotnet/runtime#128238) и выбирает более дешёвый барьер.

**Где барьера нет**: запись в локальную переменную, в поле struct на стеке, запись `null`, запись value type без ссылок. Поэтому «struct с ссылками внутри массива» дороже на запись, чем массив int.

## 4. История и сравнение платформ

- **.NET Framework / CoreCLR**: 3 поколения с первого дня; card table; с .NET 7 regions позволили «повышать» регион целиком (promotion in place) вместо копирования ⚠️.
- **JVM (G1, ZGC generational с JDK 21)**: те же идеи, но remembered sets per region и load barriers в ZGC; полезно для сравнения на собеседованиях архитектора.
- **Go**: не generational (concurrent mark-sweep, non-moving) — поэтому Go так чувствителен к heap size и опирается на escape analysis.
- **.NET 9–10 escape analysis** (object stack allocation для boxes, малых массивов, делегатов) уменьшает нагрузку на gen0, но не отменяет поколений.

## 5. Пример C# / IL

```csharp
// dotnet run -c Release
var old = new Holder();                        // будет повышен в gen2
GC.Collect(); GC.Collect();                    // демонстрация, не production
Console.WriteLine($"old: gen{GC.GetGeneration(old)}");   // 2

for (int i = 0; i < 1_000_000; i++)
{
    var tmp = new byte[64];                    // умирает молодым — gen0 GC почти бесплатен
    if (i % 100_000 == 0) old.Items.Add(tmp);  // старый → молодой: write barrier + card
}
Console.WriteLine($"gen0={GC.CollectionCount(0)} gen1={GC.CollectionCount(1)} gen2={GC.CollectionCount(2)}");

class Holder { public List<byte[]> Items = new(); }
```

Посмотри asm `List<T>.Add` / `old.Items.Add` через `DOTNET_JitDisasm=Main` (или SharpLab, x64, Release) — найди `CORINFO_HELP_ASSIGN_REF` или `CORINFO_HELP_ARRADDR_ST` (store в массив ссылок с covariance check). Ожидание: gen0 сборок много, gen2 — ровно 2 (от `GC.Collect`).

## 6. Схема

```mermaid
flowchart LR
    subgraph Gen2["gen2 (старые)"]
        O["Holder.Items[]"]
    end
    subgraph Gen0["gen0 (молодые)"]
        Y1["byte[] (живой)"]
        Y2["byte[] (мусор)"]
    end
    O -- "ссылка" --> Y1
    WB["write barrier"] -- "пометить карту" --> CT["card table"]
    CT -- "ephemeral GC сканирует<br/>только грязные карты" --> O
    R["Roots: стеки, handles"] --> Gen0
```

## 7. Частые ошибки

- Думать, что старые объекты «бесплатны». Каждая запись ссылки на молодой объект в старый — грязная карта, которую ephemeral GC будет сканировать. Большие долгоживущие мутирующие графы (кеш, в который постоянно пишут новые объекты) делают gen0 GC дорогим.
- Делать объекты «средней жизни»: кеш с TTL 1–5 минут, пул, который растёт и сбрасывается — это прямой путь к gen2-мусору.
- Пытаться удерживать объекты в gen0 «руками» — управлять этим нельзя; можно только меньше аллоцировать или жить дольше процесса (пулы, статические данные).
- Оценивать GC по числу сборок, а не по **pause time** и **% time in GC**.

## 8. Применение в проектах

- **ASP.NET Core**: per-request аллокации — идеальный случай гипотезы; проблемы начинаются, когда request-данные попадают в долгоживущие структуры (static, singleton, `IMemoryCache`).
- **Микросервисы**: consumers RabbitMQ/Kafka с batch-буферами на минуты → mid-life crisis. Решение: стриминг, пулы, короткие батчи.
- **Umbraco**: content cache обновляется при публикации — новые объекты повисают на старом графе (card marking), и в момент массовой публикации растут gen1/gen2. Проверь `GC.CollectionCount(2)` до/после массового publish.

> [!tip] Архитектору
> Дизайн жизненного цикла данных (request-scoped vs cache vs process-lifetime) важнее микрооптимизаций: выбирай «очень коротко» или «навсегда», избегай «средне».

## 9. Практическое задание

1. Запусти пример; затем замени `byte[64]` на объекты, которые хранятся в `Queue<T>` и удаляются через 50 000 итераций (эмуляция mid-life). Сравни `gen1/gen2` и `% time in GC`.
2. `dotnet-counters monitor -n App System.Runtime --refresh-interval 1` — смотри `dotnet.gc.collections` по поколениям.
3. Посмотри write barrier в asm (SharpLab, Release) для `obj.Field = x` vs `structLocal.Field = x`.
4. Вывод: в каком сценарии gen2 растёт и почему.

## 10. Senior/Lead вопросы

- Объясни card table и почему без неё ephemeral GC невозможен.
- Когда generational hypothesis не работает и что тогда делать (пример из своего проекта)?
- Почему запись ссылки дороже записи `int`, и где JIT этот барьер убирает?
- Как escape analysis в .NET 9–11 соотносится с поколениями?

## 11. Официальные источники

- [Fundamentals of GC — Generations](https://learn.microsoft.com/en-us/dotnet/standard/garbage-collection/fundamentals#generations)
- [BOTR — Garbage Collection Design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/garbage-collection.md)
- [What's new in .NET 10 runtime — Arm64 write barriers](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime)
- [Performance Improvements in .NET 11 — Write Barriers and GC](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-11/)

## 12. Связанные заметки

- [[03 — Garbage Collector/Topics/generation-0-1-2|Generation 0, 1, 2]] · [[03 — Garbage Collector/Topics/gc-architecture|GC Architecture]]
- [[11 — Practical Labs/05--gc-generations|Лаба 05 — GC Generations]]
- [[03 — Garbage Collector/00 — Garbage Collector]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю гипотезу поколений, write barrier и card table.
- [ ] Нашёл write barrier в asm и случай, когда его нет.
- [ ] Воспроизвёл mid-life crisis и увидел рост gen2.
- [ ] Могу назвать архитектурные паттерны, ломающие гипотезу.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
