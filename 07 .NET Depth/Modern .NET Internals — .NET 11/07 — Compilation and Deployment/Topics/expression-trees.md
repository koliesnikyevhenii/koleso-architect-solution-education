---
title: "Expression Trees"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Expression Trees

> [!summary] Коротко
> Expression tree — неизменяемое дерево объектов `System.Linq.Expressions.Expression`, описывающее код как данные. C#-компилятор строит его из лямбды через цепочку фабричных вызовов **при каждом выполнении** выражения; `Compile()` превращает дерево в `DynamicMethod` + замыкание (`Closure`) и JIT'ит его, а при отсутствии dynamic code (Native AOT) — интерпретирует. Деревья — фундамент LINQ-провайдеров (EF Core) и быстрых делегатов без ручного IL. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Деревья выражений — это **два разных инструмента**: (1) «код как данные» для трансляции (EF Core → SQL, фильтры API → запросы), (2) генератор делегатов. Цена первого — построение и кэширование запросов в ORM, второго — `Compile()` (миллисекунды) и AOT-деградация в интерпретатор. Оба нужно учитывать в latency-бюджете.

## 1. Что это такое

`Expression<Func<Order, bool>> f = o => o.Total > 100;` — компилятор **не** генерирует метод, а генерирует код, строящий дерево:

```csharp
ParameterExpression o = Expression.Parameter(typeof(Order), "o");
var f = Expression.Lambda<Func<Order, bool>>(
    Expression.GreaterThan(
        Expression.Property(o, (MethodInfo)MethodBase.GetMethodFromHandle(ldtoken get_Total)),
        Expression.Constant(100m)),
    o);
```

Узлы (`BinaryExpression`, `MemberExpression`, `MethodCallExpression`, `ConstantExpression`, `ParameterExpression`, `LambdaExpression`, `BlockExpression`, ...) неизменяемы; модификация — через `ExpressionVisitor`, создающий новое дерево.

Ограничения C#-лямбд в деревьях: нет statement-тела (`{ ... }`), `async`, присваиваний, локальных функций и т.д. — только выражения (через API можно строить `Block`, `Loop`, `Assign`).

## 2. Зачем это нужно

- **Трансляция:** EF Core/LINQ провайдеры разбирают дерево и строят SQL/запросы к Elasticsearch/OData.
- **Генерация быстрых делегатов** без ручного IL: геттеры/сеттеры, материализаторы, валидаторы, маппинг (AutoMapper, Mapster), `ExpressionCompiler` в правилах.
- Симптомы: в EF Core растёт CPU/аллокации на «query compilation» при динамически собираемых запросах (каждый новый shape — новая компиляция и запись в кэше); `Compile()` в горячем пути даёт миллисекунды на запрос; в AOT-сервисе маппер вдруг в 10–100× медленнее ⚠️ (интерпретатор).

## 3. Как работает под капотом

**Построение:** фабрики валидируют типы (`Expression.Add` проверяет операторы, ищет `op_Addition`), выделяют объекты узлов. Для захваченных переменных компилятор создаёт `Expression.Field(Expression.Constant(closureObj), field)` — поэтому каждое выполнение `Where(o => o.Total > limit)` строит **новое дерево** с новой константой-замыканием.

**`Compile()` (по умолчанию, если `IsDynamicCodeSupported`):**
1. `LambdaCompiler` делает анализ переменных (`VariableBinder`): какие захвачены вложенными лямбдами → `StrongBox<T>` / hoisted locals.
2. Создаёт `DynamicMethod` с первым параметром `System.Runtime.CompilerServices.Closure` (содержит `Constants` — массив объектов, не выражаемых в IL: ссылки, делегаты, `MethodInfo` и т.п.; и `Locals` для hoisted переменных).
3. Эмитит IL обходом дерева; константы-примитивы — `ldc.*`, остальные — `ldarg.0; ldfld Constants; ldc.i4 idx; ldelem.ref; castclass`.
4. `CreateDelegate(typeof(TDelegate), closure)` — делегат, привязанный к замыканию; JIT при первом вызове.

**`Compile(preferInterpretation: true)` или AOT:** `LightCompiler` переводит дерево в массив инструкций интерпретатора (`Instruction` объекты, стековая машина) — без JIT, быстрый «старт», медленное выполнение, boxing value types.

**EF Core:** `QueryCompiler` вычисляет ключ кэша по **структуре** дерева (параметризуя константы из замыканий в SQL-параметры) → кэш `IMemoryCache` скомпилированных `Func<QueryContext, ...>`. Отсюда `EF.CompileQuery` — пропуск даже этапа хеширования/поиска.

## 4. История и сравнение платформ

- **.NET 3.5 (2007):** Expression trees ради LINQ to SQL/LINQ providers.
- **.NET 4.0:** расширенное API (DLR: `Block`, `Loop`, `Assign`, `Dynamic`), `dynamic` в C# построен на DLR call sites.
- **.NET Core:** интерпретатор `System.Linq.Expressions.Interpreter` для платформ без JIT (iOS/UWP).
- **.NET 7+:** `Compile()` в Native AOT → интерпретатор (`[RequiresDynamicCode]`-предупреждения на части API).
- **C# 12–14:** новые языковые конструкции (collection expressions и др.) в expression trees часто **не поддерживаются** — ограничения API застыли ⚠️.

## 5. Пример C# / IL

```csharp
using System.Linq.Expressions;

// Сеттер, который сложно написать без reflection: Action<T, object>
static Action<T, object?> BuildSetter<T>(string name)
{
    var target = Expression.Parameter(typeof(T), "t");
    var value  = Expression.Parameter(typeof(object), "v");
    var prop   = Expression.Property(target, name);
    var body   = Expression.Assign(prop, Expression.Convert(value, prop.Type));
    return Expression.Lambda<Action<T, object?>>(body, target, value).Compile();
}

var setTotal = Setters<Order>.Total;   // Compile один раз
var order = new Order();
setTotal(order, 250m);
Console.WriteLine(order.Total);

// Антипаттерн: дерево строится заново при каждом вызове метода
static bool Expensive(IEnumerable<Order> src, decimal limit)
{
    Expression<Func<Order, bool>> pred = o => o.Total > limit; // новые объекты-узлы каждый раз
    return src.AsQueryable().Any(pred);
}

static class Setters<T> { public static readonly Action<T, object?> Total = BuildSetter<T>("Total"); }
class Order { public decimal Total { get; set; } }
```

Наблюдение: SharpLab (C# → «C#» режим) для `Expensive` покажет фабричные вызовы `Expression.Parameter/Property/GreaterThan` внутри метода. BenchmarkDotNet + `[MemoryDiagnoser]`: `BuildSetter` ≈ сотни µs–мс (Compile + JIT) ⚠️, вызов делегата — наносекунды; `Compile(preferInterpretation: true)` — быстрее построение, медленнее вызов.

## 6. Схема

```mermaid
flowchart LR
    L["C# lambda as Expression"] --> F["Factory calls at runtime: new nodes each execution"]
    F --> T["Immutable tree"]
    T --> V["ExpressionVisitor: rewrite / translate"]
    V --> SQL["EF Core: SQL + parameters, cached by shape"]
    T --> C{"IsDynamicCodeSupported?"}
    C -- yes --> LC["LambdaCompiler → DynamicMethod(Closure, ...) → JIT"]
    C -- no --> INT["LightCompiler → interpreter instructions"]
    LC --> D["Delegate bound to Closure"]
    INT --> D
```

## 7. Частые ошибки

- `Compile()` на каждый запрос — самый частый перф-баг с деревьями; кэшируй делегаты по ключу.
- Строить EF-запросы с переменными через `Expression.Constant(value)` вместо замыкания — каждый запрос с новым значением = новый shape → промахи кэша и разные SQL-планы.
- Ожидать одинаковой скорости в Native AOT — там интерпретатор.
- Использовать `Expression.Convert` без учёта boxing/unboxing value types (`Nullable<T>`!) — `InvalidCastException`.
- Ловить `NotSupportedException` от EF Core при методах, которые провайдер не умеет транслировать (client evaluation).

## 8. Применение в проектах

- **ASP.NET Core:** динамические фильтры/сортировки в API (OData, GraphQL Hot Chocolate) → деревья → EF Core. Ограничивай допустимые поля (whitelist) и кэшируй.
- **Микросервисы:** правила/спецификации (Specification pattern) как `Expression<Func<T,bool>>` — одинаковые для SQL и in-memory; горячие предикаты компилируй один раз.
- **Umbraco:** ядро работает через NPoco, чей SQL builder принимает деревья (`Sql().Where<TDto>(x => x.NodeId == id)`) и разбирает их на каждый вызов; EF Core доступен для собственных таблиц пакетов (с v12 ⚠️). Для Examine/Lucene используй его query API, не LINQ-провайдеры.

Практика: [[Метапрограммирование и Zero-Allocation в .NET — курс/07 — Expression Trees и Expression.Compile|урок 07 курса Метапрограммирование]] (маппер через `Expression.Compile` + кэш).

## 9. Практическое задание

1. Бенчмарк: построение дерева, `Compile()`, `Compile(true)`, вызов полученных делегатов, прямой вызов.
2. SharpLab: посмотри lowering `Expression<Func<Order,bool>>` с захваченной переменной — найди класс замыкания и `Expression.Constant(closure)`.
3. EF Core + SQLite: выполни 1000 раз запрос с замыканием и с `Expression.Constant` — сравни `dotnet-counters monitor Microsoft.EntityFrameworkCore` (метрика compiled query cache hit rate ⚠️).
4. Опубликуй маппер с `PublishAot` — измерь деградацию.

## 10. Senior/Lead вопросы

- Что генерирует C#-компилятор для лямбды, присвоенной `Expression<...>`?
- Как `LambdaCompiler` передаёт в IL объекты, которые нельзя выразить константой?
- Как EF Core кэширует запросы и что ломает кэш?
- Что происходит с `Compile()` в Native AOT?

## 11. Официальные источники

- [Expression trees (C#)](https://learn.microsoft.com/en-us/dotnet/csharp/advanced-topics/expression-trees/)
- [System.Linq.Expressions source](https://github.com/dotnet/runtime/tree/main/src/libraries/System.Linq.Expressions)
- [EF Core: query caching and parameterization](https://learn.microsoft.com/en-us/ef/core/performance/advanced-performance-topics#dynamically-constructed-queries)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/dynamic-code-generation]] · [[07 — Compilation and Deployment/Topics/reflection-internals]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/07 — Expression Trees и Expression.Compile|Метапрограммирование — урок 07]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю lowering лямбды в фабричные вызовы и роль `Closure`.
- [ ] Знаю разницу Compile vs интерпретатор и где применяется каждый.
- [ ] Нашёл/исключил Compile в горячем пути реального кода.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
