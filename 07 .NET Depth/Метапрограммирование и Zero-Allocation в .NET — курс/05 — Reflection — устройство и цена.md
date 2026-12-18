[[04 — BenchmarkDotNet как инженерный инструмент|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Reflection vs Compiled Delegates]]

# Урок 5 — Reflection: устройство и цена

> [!summary] Коротко
> **Reflection** — доступ к метаданным типов (`Type`, `PropertyInfo`, `MethodInfo`) и вызов членов «по описанию». Он универсален, но дорог по трём причинам: **поиск** членов (строки, массивы `GetProperties()`), **вызов** через общий механизм (`object[]` аргументов, **boxing** value-типов, проверки) и **несовместимость с trimming/Native AOT** без аннотаций. Правило: reflection допустим **один раз при старте/первом обращении** для построения быстрого кода (делегаты, урок 6–9), но не в hot path. В .NET 8+ есть быстрые альтернативы: `MethodInvoker`, `ConstructorInvoker`, `[UnsafeAccessor]`.

## Цель

Понимать, из чего складывается стоимость reflection, уметь её измерить, кэшировать метаданные и знать современные API, которые заменяют медленные вызовы.

## Термины

- **Metadata** — таблицы сборки с описанием типов и членов ([[metadata]], [[reflection-internals]]).
- **`Type`, `MemberInfo`, `PropertyInfo`, `MethodInfo`, `ConstructorInfo`** — объекты-описатели.
- **`BindingFlags`** — фильтры поиска (`Public | Instance | DeclaredOnly`).
- **Late-bound invoke** — `MethodInfo.Invoke(obj, object[] args)`, `PropertyInfo.GetValue/SetValue`.
- **`Activator.CreateInstance`** — создание объекта по `Type`.
- **`MethodInvoker` / `ConstructorInvoker`** (.NET 8) — переиспользуемые быстрые invoker'ы без `object[]`.
- **`[UnsafeAccessor]`** (.NET 8) — доступ к private-членам без reflection, через `extern`-метод, который рантайм связывает напрямую.
- **`[DynamicallyAccessedMembers]`, `[RequiresUnreferencedCode]`, `[RequiresDynamicCode]`** — аннотации для trimming/AOT-анализатора.

## Теория

### Из чего складывается цена

```mermaid
flowchart LR
    A["typeof(Order).GetProperty('Amount')"] -->|"поиск по строке,<br/>аллокация массивов"| B[PropertyInfo]
    B -->|"GetValue(obj)"| C["Проверки: тип объекта,<br/>доступность, аргументы"]
    C --> D["Вызов getter"]
    D -->|"decimal → object"| E["Boxing: аллокация 24+ байт"]
```

| Операция | Порядок цены (ориентир) | Аллокации |
|---|---|---|
| Прямое обращение `o.Amount` | ~0.3 нс | 0 |
| Делегат `Func<Order, decimal>` | ~1 нс | 0 |
| `PropertyInfo.GetValue(o)` (.NET 8+) | ~10–30 нс | boxing для value-типов |
| `GetProperty("Amount")` без кэша | ~50–150 нс | возможно |
| `Activator.CreateInstance(type)` | ~10–40 нс | объект |
| `MethodInfo.Invoke` с аргументами | ~20–60 нс | `object[]` + boxing |

Порядки величин — проверь сам бенчмарком (урок 4). Важна не абсолютная цифра, а **x10–x100 на каждый вызов** и аллокации, которые на миллионах строк превращаются в GC.

### Что улучшилось в новых .NET

- **.NET 7**: `Invoke` после нескольких вызовов переключается на сгенерированный IL-стаб — заметно быстрее, чем в .NET Framework.
- **.NET 8**: `MethodInvoker.Create(methodInfo)` / `ConstructorInvoker.Create(ctorInfo)` — вызов с аргументами без `object[]` (перегрузки до 4 аргументов + `Span<object?>`).
- **.NET 8**: `[UnsafeAccessor]` — доступ к private полям/методам/конструкторам с производительностью прямого вызова и **совместимостью с AOT** (сериализаторы, тесты, мапперы на закрытые поля).
- **.NET 9/10**: `[UnsafeAccessor]` расширен (generics; в .NET 10 — `[UnsafeAccessorType]` для типов, недоступных при компиляции). Проверь детали в docs для своей версии.

### Reflection и trimming/AOT

- Trimmer удаляет неиспользуемые члены. `Type.GetType("MyApp.Order")` и `GetProperties()` по «неизвестному» типу могут ничего не найти в опубликованном приложении.
- Аннотация `[DynamicallyAccessedMembers(PublicProperties)]` на параметре `Type`/generic говорит trimmer'у сохранить свойства.
- Чтение метаданных и вызов существующих методов в Native AOT **работают**; не работает **создание нового кода** (Emit, `Expression.Compile` компилирует → интерпретирует) — урок 10.

## Практика (C#)

Кэш метаданных — reflection один раз на тип:

```csharp
public static class TypeAccessorCache<T>
{
    // Статический generic-класс = отдельный кэш на каждый T, без словаря и блокировок
    public static readonly PropertyInfo[] Properties =
        typeof(T).GetProperties(BindingFlags.Public | BindingFlags.Instance)
                 .Where(p => p.CanWrite)
                 .ToArray();
}
```

Наивный маппер `DbDataReader → T` на reflection (точка отсчёта для уроков 6–9):

```csharp
public static class ReflectionMapper
{
    public static IEnumerable<T> Map<
        [DynamicallyAccessedMembers(DynamicallyAccessedMemberTypes.PublicProperties |
                                    DynamicallyAccessedMemberTypes.PublicParameterlessConstructor)] T>(DbDataReader reader)
        where T : new()
    {
        var props = TypeAccessorCache<T>.Properties;
        var ordinals = props.Select(p => reader.GetOrdinal(p.Name)).ToArray();   // один раз

        while (reader.Read())
        {
            var item = new T();
            for (int i = 0; i < props.Length; i++)
            {
                object value = reader.GetValue(ordinals[i]);       // boxing
                props[i].SetValue(item, value is DBNull ? null : value);  // late-bound вызов
            }
            yield return item;
        }
    }
}
```

.NET 8 `ConstructorInvoker` / `MethodInvoker`:

```csharp
ConstructorInfo ctor = typeof(Order).GetConstructor(Type.EmptyTypes)!;
ConstructorInvoker create = ConstructorInvoker.Create(ctor);
object order = create.Invoke();                     // быстрее Activator.CreateInstance

MethodInfo setter = typeof(Order).GetProperty("Amount")!.SetMethod!;
MethodInvoker set = MethodInvoker.Create(setter);
set.Invoke(order, 99.5m);                           // без object[] (boxing decimal всё равно есть)
```

`[UnsafeAccessor]` — доступ к private без reflection (AOT-совместимо):

```csharp
public sealed class Order
{
    private decimal _amountCache;
    private Order(long id) { /* ... */ }
}

public static class OrderAccessors
{
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "_amountCache")]
    public static extern ref decimal AmountCache(Order order);

    [UnsafeAccessor(UnsafeAccessorKind.Constructor)]
    public static extern Order Create(long id);
}

var o = OrderAccessors.Create(42);
OrderAccessors.AmountCache(o) = 99.5m;              // как обычное присваивание поля
```

## Грабли

> [!warning] `GetProperties()` в цикле
> Каждый вызов возвращает **новый массив**. В hot path — гарантированные аллокации. Кэшируй.

> [!warning] Порядок `GetProperties()` не гарантирован
> Спецификация не обещает порядок объявления. Не маппь «по индексу свойства» — только по имени/атрибуту.

> [!warning] Кэш на `Dictionary<Type, …>` без потокобезопасности
> Мапперы вызываются из многих потоков. `ConcurrentDictionary.GetOrAdd` или статический generic-кэш (`Cache<T>`).

> [!warning] Reflection «работает локально, падает после publish»
> Trimming удалил свойства/конструктор. Включи анализаторы (`<IsTrimmable>true</IsTrimmable>`, `<IsAotCompatible>true</IsAotCompatible>`) и не игнорируй предупреждения IL2026/IL3050.

> [!warning] `[UnsafeAccessor]` — хрупкий контракт
> Имя private-поля — не публичный API. После обновления библиотеки поле переименуют — получишь `MissingFieldException` в рантайме. Только для своего кода или с тестами.

## Самопроверка

> [!question]- Почему `PropertyInfo.GetValue` для `decimal`-свойства аллоцирует?
> Возвращает `object` → значение `decimal` упаковывается (boxing) в кучу на каждый вызов.

> [!question]- Зачем статический generic-класс `TypeAccessorCache<T>` вместо `ConcurrentDictionary<Type, …>`?
> Рантайм создаёт отдельный экземпляр статических полей для каждого `T`, инициализация потокобезопасна (type initializer), доступ — без хеширования и блокировок.

> [!question]- Работает ли reflection в Native AOT?
> Чтение метаданных и вызов существующих членов — да, если trimmer их сохранил (аннотации). Генерация нового кода (Emit) — нет; `Expression.Compile` деградирует до интерпретации.

> [!question]- Когда `[UnsafeAccessor]` лучше reflection?
> Нужен доступ к private-члену в hot path или в AOT-приложении (сериализатор, маппер на private-поля, тесты). Цена — как прямой вызов, связывание при JIT/AOT-компиляции.

## Задание

- [ ] Реализовать `ReflectionMapper` и замерить на 100 000 строк (`DataTable.CreateDataReader()` как источник) — время и `Allocated`. Это baseline для уроков 6–9.
- [ ] Сравнить `Activator.CreateInstance<T>()`, `new T()`, `ConstructorInvoker` и прямой `new Order()`.
- [ ] Включить `<IsAotCompatible>true</IsAotCompatible>` в тестовом проекте и посмотреть, какие предупреждения выдаёт `ReflectionMapper` без аннотаций.
