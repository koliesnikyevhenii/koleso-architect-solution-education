---
title: "dotnet-gcdump"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# dotnet-gcdump

> [!summary] Коротко
> dotnet-gcdump снимает **граф managed-кучи** (типы, количество, размеры, ссылки) через EventPipe — без полного дампа памяти, без значений полей и обычно в разы меньше по размеру. Идеальный первый шаг для «память растёт»: два снимка → diff → тип, который растёт → путь к корню. Тема главы [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

CLI: `collect -p <PID> [-o file.gcdump] [--timeout]`, `ps`, `report <file|--process-id>` (печатает таблицу типов в консоль). Артефакт `.gcdump` открывается в **Visual Studio** (Managed Memory, сравнение двух снимков), **PerfView** (Heap Snapshot, Diff) и dotMemory ⚠️ (поддержка формата зависит от версии).

Контракт: **что** держит память в managed-куче — типы и граф ссылок. **Не** содержит: значения строк/полей, стеки потоков, native-память, неуправляемые буферы.

## 2. Зачем это нужно

- Рост `dotnet.gc.last_collection.heap.size` / working set в prod, а full dump снимать нельзя (размер, секреты, заморозка).
- Нужно отделить «managed-утечка» от «native/фрагментация»: если gcdump показывает стабильную кучу, а RSS растёт — копай native (`eeheap`, `lm`, native allocators) или фрагментацию.
- Быстрый ответ на ревью: «сколько памяти съедает наш кэш на реальных данных».

## 3. Как работает под капотом

1. Тул открывает EventPipe-сессию с `Microsoft-Windows-DotNETRuntime` keywords `GCHeapDump (0x100000)` + `GC` + `GCHeapAndTypeNames`/`Type` и инициирует **индуцированную blocking gen2 GC** (`GCHeapCollect`).
2. Во время mark-фазы GC эмитит события `GCBulkNode` / `GCBulkEdge` / `GCBulkRootEdge` / `BulkType` — объекты, рёбра и корни пачками.
3. Тул (TraceEvent `DotNetHeapDumpGraphReader`) собирает граф, при большой куче **сэмплирует** его (ограничение на число узлов ⚠️ порядок ~10 млн — сверить) с пересчётом масштаба, и пишет `.gcdump`.
4. Стоимость: пауза **полного blocking GC** + накладные расходы на события — на куче 10+ GB это секунды. Это всё ещё дешевле Full dump, но **не бесплатно**: снимать вне пикового трафика или на одном инстансе за LB.

## 4. История и сравнение платформ

- **.NET Framework:** PerfView «Take Heap Snapshot» через ETW (тот же принцип GCHeapDump) — только Windows.
- **.NET Core 3.1:** появился `dotnet-gcdump` поверх EventPipe — кросс-платформенно.
- **.NET 5+:** VS открывает `.gcdump`; `dotnet-monitor` отдаёт `/gcdump` по HTTP.
- **.NET 7+:** GC regions не меняют формат gcdump (граф объектов, а не сегменты).
- ⚠️ Изменения в .NET 10–11 не подтверждены; сверить release notes `dotnet/diagnostics`.

## 5. Пример C# / IL

Утечка через событие (классика: подписчик живёт столько же, сколько издатель-singleton):

```csharp
public sealed class PriceFeed                       // singleton
{
    public event EventHandler<decimal>? PriceChanged;
}

public sealed class QuoteWidget                     // scoped/transient
{
    private readonly byte[] _buffer = new byte[16 * 1024];
    public QuoteWidget(PriceFeed feed) => feed.PriceChanged += OnPrice;   // нет отписки!
    private void OnPrice(object? s, decimal p) { /* ... */ }
}

app.MapGet("/quote", (IServiceProvider sp) =>
{
    using var scope = sp.CreateScope();
    scope.ServiceProvider.GetRequiredService<QuoteWidget>();
    return "ok";
});
```

```bash
dotnet-gcdump collect -p <PID> -o before.gcdump
# 2 минуты нагрузки на /quote
dotnet-gcdump collect -p <PID> -o after.gcdump
dotnet-gcdump report after.gcdump | head -20
```

Ожидаемое наблюдение: в diff (PerfView: открыть `after`, Diff → baseline `before`, или VS «Compare with baseline») растут `QuoteWidget`, `byte[]` и `EventHandler<Decimal>`/делегаты; путь к корню: static/singleton `PriceFeed` → `PriceChanged` (multicast delegate invocation list) → `QuoteWidget`.

## 6. Схема

```mermaid
sequenceDiagram
    participant T as dotnet-gcdump
    participant R as Runtime (EventPipe)
    participant GC as GC
    T->>R: session: GCHeapDump + Type keywords
    R->>GC: induced blocking gen2
    GC-->>R: GCBulkNode / Edge / RootEdge / BulkType
    R-->>T: events stream
    T->>T: build graph (sample if huge)
    T-->>T: write .gcdump
    Note over T: VS / PerfView: types, counts, sizes, paths to root, diff
```

## 7. Частые ошибки

- Один снимок — нет тренда. Минимум два (лучше три) под одинаковой нагрузкой.
- Снимок сразу после старта: «рост» — это прогрев кэшей и JIT.
- Не знать про паузу gen2 → снимать на всех инстансах в час пик.
- Ожидать увидеть содержимое строк/ключей кэша — для этого нужен `Heap` dump.
- Путать sampled-итоги с точными при больших кучах (counts масштабированы).
- Искать native-утечку в gcdump.

## 8. Применение в проектах

- **ASP.NET Core:** типовые находки — подписки на события singleton-ов, `IMemoryCache` без `SizeLimit`, кэширование `HttpResponseMessage`/`Stream`, static `ConcurrentDictionary` с ключом от пользовательского ввода, захват scoped-сервиса в singleton.
- **Микросервисы:** `dotnet-monitor` collection rule «heap size > X → gcdump» + egress в storage; сравнение gcdump между релизами как memory regression check.
- **Umbraco:** размер published content cache на реальной БД, дубли `IPublishedContent` в собственных статических кэшах, Examine/Lucene объекты; проверка, не держат ли notification handlers scope.

> [!tip] Архитектору
> gcdump — дешёвый способ получить **факты о памяти** для capacity planning (сколько весит кэш на 1 млн записей) и для решения «in-process кэш vs Redis». Закладывай его в нагрузочные тесты, а не только в инциденты.

## 9. Практическое задание

1. Добавь пример §5 в тестовый API; `dotnet-counters monitor` на `dotnet.gc.last_collection.heap.size`.
2. Сними `before.gcdump`, дай нагрузку `bombardier -c 50 -d 120s http://localhost:5000/quote`, сними `after.gcdump`.
3. Diff в PerfView или VS: найди тип-лидер роста и путь к корню.
4. Почини (`IDisposable` + отписка или weak event), повтори — heap size должен стабилизироваться.
5. Замерь паузу: `dotnet-trace --profile gc-collect` во время `collect` и найди индуцированный gen2 (Reason = Induced).

## 10. Senior/Lead вопросы

- Почему gcdump вызывает GC и какой это GC?
- Что gcdump не покажет и какой инструмент тогда нужен?
- Как отличить утечку от прогрева кэша?
- Как безопасно снять gcdump в prod-кластере?

## 11. Официальные источники

- [dotnet-gcdump](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-gcdump)
- [Debug a memory leak](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/debug-memory-leak)
- [dotnet/diagnostics](https://github.com/dotnet/diagnostics) · [PerfView](https://github.com/microsoft/perfview)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]] · [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/perfview|PerfView]]
- [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/weak-references|Weak References]]
- [[11 — Practical Labs/06--diagnose-memory-leak]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Нашёл утечку по diff двух gcdump.
- [ ] Объясняю механизм (induced gen2 + bulk events) и его цену.
- [ ] Знаю, когда gcdump недостаточно.
- [ ] Встроил снимок кучи в нагрузочный тест.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
