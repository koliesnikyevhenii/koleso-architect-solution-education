---
title: "Escape Analysis"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Escape Analysis

> [!summary] Коротко
> Escape analysis определяет, может ли объект пережить метод, в котором создан (сохранён в поле/статик, передан в не-заинлайненный вызов, возвращён). Если не может — JIT размещает его **на стеке** вместо GC heap, а затем часто разбирает на отдельные поля в регистрах (object → scalars). В CoreCLR это развивается с .NET 9 (боксы), .NET 10 (маленькие массивы value/reference types, поля локальных struct, делегаты, conditional escape для enumerator'ов). Closures (`DisplayClass`) пока на heap. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт C#:** `new` для класса создаёт объект с identity; *где* он лежит — не специфицировано. Гарантии: GC не соберёт живой объект, семантика ссылок сохраняется. Поэтому JIT вправе разместить объект на стеке, если никто не сможет наблюдать разницу.

**Implementation:** фаза `ObjectAllocator` (`objectalloc.cpp`) после inlining: строит граф связей «local → local/field», помечает escape-точки, для non-escaping `GT_ALLOCOBJ`/`GT_NEWARR` заменяет helper-аллокацию (`CORINFO_HELP_NEWSFAST`, `CORINFO_HELP_NEWARR_1_VC`) на stack slot с MethodTable-указателем; ссылки на него становятся `TYP_I_IMPL`/byref вместо GC ref (меньше GC tracking).

## 2. Зачем это нужно

- Каждая аллокация = ~10–20 ns на bump pointer + давление на Gen0 → чаще GC → stop-the-world паузы и write barriers (см. [[03 — Garbage Collector/00 — Garbage Collector]]).
- Stack allocation снимает аллокацию **и** открывает дальнейшие оптимизации: promotion полей в регистры, удаление объекта целиком, constant folding.
- Это главный инструмент «de-abstraction» в .NET 10: `foreach` через `IEnumerable<T>` по массиву, лямбды в LINQ-подобном коде, `params`-массивы, боксинг в generic-коде.

## 3. Как работает под капотом

Объект **escape'ит**, если:
1. сохранён в поле heap-объекта или static;
2. передан аргументом в **не заинлайненный** вызов (JIT не видит, что callee с ним делает) — поэтому escape analysis целиком зависит от [[04 — JIT Compiler/Topics/method-inlining|inlining]] и [[04 — JIT Compiler/Topics/devirtualization|devirtualization]];
3. возвращён из метода;
4. захвачен другим объектом, который сам escape'ит;
5. адрес взят в форме, которую анализ не отслеживает.

Дополнительные ограничения (⚠️ могут ослабляться по версиям): размер объекта/массива ограничен (константный размер, небольшой — порог `JitObjectStackAllocationSize` ⚠️ ~ сотни байт); аллокация в цикле — только если объект не живёт между итерациями; финализируемые типы — нет; объекты с GC-ссылками внутри — поддерживаются с ограничениями (стековые объекты с ref-полями должны репортиться GC).

**Conditional escape (.NET 10):** объект escape'ит только на одной ветке (например, в fallback-ветке GDV). JIT клонирует путь: на fast-ветке (guard прошёл) enumerator stack-allocated, на slow — heap. Так `foreach` по `IEnumerable<T>`, за которым `T[]`, становится безаллокационным.

**После stack allocation:** если поля объекта используются только напрямую, physical promotion раскладывает его по регистрам → объекта как такового в коде нет.

**Что видно:** в asm пропадает `call CORINFO_HELP_NEWSFAST`/`NEWARR`, вместо него `mov [rsp+..], <MethodTable>` и обнуление стека (`vxorps` + `vmovdqu`).

## 4. История и сравнение платформ

- **.NET Framework:** нет escape analysis.
- **.NET Core 2.x–3.0:** прототип `ObjectStackAllocation` (Egor Bogatov/Eugene Rozenfeld), выключен по умолчанию (`DOTNET_JitObjectStackAllocation=1`).
- **.NET 8:** ⚠️ ограниченно включён для простых объектов без GC-полей.
- **.NET 9:** stack allocation **боксов** (`object o = 42` не уходящий из метода, box в `Equals`/generic-коде).
- **.NET 10:** маленькие fixed-size массивы value types и reference types; escape analysis для полей локальных struct; делегаты (`Func` stack-allocated, closure — ещё heap); conditional escape для enumerator'ов массивов; инлайнер поощряет методы, возвращающие маленькие массивы.
- **.NET 11:** в What's new отдельных пунктов про escape analysis нет ⚠️; новые devirtualization (GVM, `Activator.CreateInstance<T>`) расширяют область применения косвенно.
- **Java HotSpot C2:** escape analysis + scalar replacement с 2009 (Java 6u23) — .NET догоняет.
- **Go:** escape analysis на уровне компилятора, решения видны через `-gcflags=-m`.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

Console.WriteLine(Dist(3, 4) + SumArray() + Box(5) + WithLambda(10));

[MethodImpl(MethodImplOptions.NoInlining)]
static double Dist(double x, double y)
{
    var p = new Point(x, y);          // class! не escape'ит → stack + promotion → нет объекта вообще
    return Math.Sqrt(p.X * p.X + p.Y * p.Y);
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int SumArray()
{
    int[] a = { 1, 2, 3 };            // .NET 10+: stack-allocated
    int s = 0; foreach (var v in a) s += v; return s;
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Box(int v)
{
    object o = v;                     // .NET 9+: box на стеке, если Equals заинлайнен/девиртуализирован
    return o.Equals(5) ? 1 : 0;
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int WithLambda(int k)
{
    Func<int, int> f = x => x + k;    // .NET 10: Func на стеке, DisplayClass (closure) — heap
    return f(1);
}

sealed class Point(double x, double y) { public double X = x; public double Y = y; }
```

IL для `Dist`: `newobj instance void Point::.ctor(float64, float64)` — в IL это всегда heap-аллокация; решение принимает JIT.

```bash
DOTNET_JitDisasm="Dist SumArray Box WithLambda" DOTNET_JitStdOutFile=ea.asm dotnet run -c Release
grep -n "CORINFO_HELP_NEW" ea.asm
```

## 6. Схема

```mermaid
flowchart TD
    A["newobj / newarr / box"] --> I["После inlining + devirtualization"]
    I --> G["Connection graph: local → field / arg / return"]
    G --> Q{"Escape? field/static, non-inlined call, return"}
    Q -- да --> H["Heap: CORINFO_HELP_NEW*"]
    Q -- только на cold-ветке --> C["Conditional escape: clone path (.NET 10)"]
    C --> S
    Q -- нет --> S["Stack slot + MethodTable ptr"]
    S --> P["Physical promotion → поля в регистрах"]
    P --> Z["Объект исчезает из кода"]
```

## 7. Частые ошибки

- Ожидать stack allocation объекта, переданного в `NoInlining`/большой/виртуальный метод — он escape'ит.
- Ожидать stack allocation в Tier0 или Debug — escape analysis работает только в оптимизированном коде.
- Логировать/передавать объект в `ILogger` «только в debug-ветке» — escape на любой ветке (кроме conditional-случаев) отменяет оптимизацию.
- Заменять `class` на `struct` «вместо escape analysis» без замера: struct копируется, большие struct дороже; но для гарантированного отсутствия аллокации struct/`ref struct`/`stackalloc` по-прежнему надёжнее, чем надежда на JIT (особенно в R2R/AOT без PGO).
- Путать с C# `stackalloc` и `ref struct`: это **языковые гарантии**, escape analysis — **оптимизация без гарантий**.

## 8. Применение в проектах

- **ASP.NET Core:** мелкие временные объекты в middleware (DTO-обёртки, `params object[]` в логировании, лямбды в LINQ на коротких коллекциях) — часть исчезает в .NET 10+. Проверяй `[MemoryDiagnoser]` до/после апгрейда runtime — это бесплатный выигрыш при миграции .NET 8 → 10/11.
- **Микросервисы:** снижение Gen0-аллокаций = меньше GC-пауз под нагрузкой → лучше p99. Метрика: `dotnet-counters` `gc-heap-alloc-rate` (`alloc-rate`) до/после апгрейда.
- **Umbraco:** горячие пути рендера с LINQ по `Children()` — closures остаются на heap (.NET 10), так что ручная оптимизация (циклы вместо LINQ в hot path) ещё актуальна.
- Гарантированный zero-allocation дизайн — [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Span и ReadOnlySpan изнутри]].

> [!tip] Архитектору
> Escape analysis снижает стоимость «чистого» ООП-кода, но это **недетерминированная** оптимизация (зависит от inlining, tier, версии). Для SLO-критичных путей требуй языковые гарантии (`Span`, `ref struct`, пулы); для остального кода — просто обновляй runtime и измеряй alloc rate.

## 9. Практическое задание

1. Сними asm четырёх методов на `net9.0`, `net10.0`, `net11.0` — заполни таблицу «метод × версия × есть ли `CORINFO_HELP_NEW*`».
2. Убери `NoInlining` с метода, принимающего `Point`, и проверь, что объект перестал escape'ить.
3. BenchmarkDotNet `[MemoryDiagnoser]`: `SumArray` и `foreach` по `IEnumerable<int>` (массив) на .NET 9 vs .NET 10 — ожидаемо `Allocated` падает до 0 B в .NET 10.
4. ASP.NET Core API: `dotnet-counters monitor --counters System.Runtime[alloc-rate]` под одинаковой нагрузкой на .NET 8 и .NET 10/11 — запиши разницу.

## 10. Senior/Lead вопросы

- Почему escape analysis бесполезен без inlining?
- Чем conditional escape отличается от обычного и зачем он нужен GDV?
- Почему closure (`DisplayClass`) сложнее stack-allocate, чем `Func`?
- Когда полагаться на escape analysis, а когда требовать `ref struct`/`Span`?

## 11. Официальные источники

- [What's new in .NET 10 runtime — Stack allocation, Escape analysis](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#stack-allocation)
- [What's new in .NET 9 runtime — Object stack allocation for boxes](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)
- [Object stack allocation design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/object-stack-allocation.md)
- [De-abstraction epic dotnet/runtime#108913](https://github.com/dotnet/runtime/issues/108913)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]]
- [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]] · [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing]] · [[02 — Memory Management/Topics/stackalloc|stackalloc]] · [[02 — Memory Management/Topics/ref-struct|ref struct]]
- [[11 — Practical Labs/03--boxing-cost|Lab 03 — Boxing cost]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Перечисляю 5 причин escape.
- [ ] Заполнил таблицу версий .NET 9/10/11 для четырёх примеров.
- [ ] Показал исчезновение аллокации в `[MemoryDiagnoser]`.
- [ ] Различаю языковые гарантии и JIT-оптимизацию.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
