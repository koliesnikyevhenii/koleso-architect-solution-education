[[05 — Reflection — устройство и цена|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Expression Trees и Expression.Compile]]

# Урок 6 — Reflection vs Compiled Delegates

> [!summary] Коротко
> Главный приём быстрых библиотек: **reflection один раз → типизированный делегат навсегда**. `MethodInfo.CreateDelegate<Func<Order, decimal>>()` превращает getter в делегат, вызов которого стоит ~1 нс и не упаковывает значение. Чтобы избавиться от `object` и boxing полностью, используют **generic-мост**: через `MakeGenericType` создают типизированный объект-«аксессор» для каждого свойства, а дальше весь код работает со строгими типами. Этот подход **не генерирует код** — поэтому полностью работает в Native AOT (при сохранённых метаданных).

## Цель

Уметь создавать open/closed делегаты из `MethodInfo`, строить безбоксинговые аксессоры через generic-мост, кэшировать их и измерять выигрыш относительно reflection.

## Термины

- **Delegate** — объект-ссылка на метод (`Func<>`, `Action<>`), вызов почти как виртуальный.
- **Closed delegate** — привязан к конкретному объекту (`obj.Method`): `Func<decimal>`.
- **Open instance delegate** — объект передаётся первым параметром: `Func<Order, decimal>` из getter'а.
- **`MethodInfo.CreateDelegate<TDelegate>()`** (.NET 5) — типизированное создание делегата.
- **Generic bridge** — переход из мира `Type` (runtime) в мир `T` (compile-time) через `MakeGenericType`/`MakeGenericMethod` один раз.
- **`DbDataReader.GetFieldValue<T>(ordinal)`** — типизированное чтение без boxing (для поддерживаемых провайдером типов).

## Теория

### Эволюция одного вызова

```mermaid
flowchart TB
    R["prop.GetValue(o)<br/>object, boxing, проверки<br/>~10–30 нс"] --> D["Func&lt;Order, decimal&gt; getter = prop.GetMethod.CreateDelegate(...)<br/>~1 нс, без boxing"]
    D --> G["PropertyAccessor&lt;Order, decimal&gt;<br/>generic-мост: всё типизировано,<br/>reader.GetFieldValue&lt;decimal&gt;"]
    G --> DIRECT["o.Amount = reader.GetDecimal(i)<br/>рукописный код ~0.3 нс"]
```

### Сравнение подходов

| Подход | Цена создания | Цена вызова | Boxing | AOT |
|---|---|---|---|---|
| `PropertyInfo.SetValue` | дёшево | высокая | да | ✅ (метаданные) |
| `CreateDelegate` + `Action<T, object>` | дёшево | низкая | да (на `object`) | ✅ |
| Generic-мост `Action<T, TProp>` | дёшево | низкая | **нет** | ✅ ( `MakeGenericType` по value-типам — осторожно, см. грабли) |
| Expression Trees (урок 7) | дорого (компиляция) | минимальная, всё в одном делегате | нет | 🐢 интерпретация |
| Source Generator (урок 9) | 0 в рантайме | как рукописный | нет | ✅ |

### Почему делегат на свойство не всегда идеален

Маппер из делегатов вызывает **по делегату на каждое поле каждой строки**: 10 млн строк × 6 полей = 60 млн непрямых вызовов. Expression Trees и генераторы делают **один** вызов на строку, внутри которого — прямой код всех присваиваний. Отсюда разница в 2–3 раза между делегатами и compiled expression на больших объёмах.

## Практика (C#)

Open instance delegate из getter/setter:

```csharp
PropertyInfo p = typeof(Order).GetProperty(nameof(Order.Amount))!;

Func<Order, decimal> get = p.GetMethod!.CreateDelegate<Func<Order, decimal>>();
Action<Order, decimal> set = p.SetMethod!.CreateDelegate<Action<Order, decimal>>();

var o = new Order();
set(o, 99.5m);
decimal a = get(o);       // ~ как прямой вызов, без boxing
```

Generic-мост: маппер `DbDataReader → T` без reflection и boxing в цикле:

```csharp
public abstract class ColumnBinder<T>
{
    public abstract void Bind(T target, DbDataReader reader);

    public static ColumnBinder<T> Create(PropertyInfo prop, int ordinal)
    {
        // Единственная reflection-операция: закрыть generic по типу свойства
        var binderType = typeof(ColumnBinder<,>).MakeGenericType(typeof(T), prop.PropertyType);
        return (ColumnBinder<T>)Activator.CreateInstance(binderType, prop, ordinal)!;
    }
}

public sealed class ColumnBinder<T, TProp> : ColumnBinder<T>
{
    private readonly Action<T, TProp> _set;
    private readonly int _ordinal;
    private readonly bool _nullable = default(TProp) is null;   // ссылочный или Nullable<>

    public ColumnBinder(PropertyInfo prop, int ordinal)
    {
        _set = prop.SetMethod!.CreateDelegate<Action<T, TProp>>();
        _ordinal = ordinal;
    }

    public override void Bind(T target, DbDataReader reader)
    {
        if (_nullable && reader.IsDBNull(_ordinal)) { _set(target, default!); return; }
        _set(target, reader.GetFieldValue<TProp>(_ordinal));   // типизированно, без object
    }
}

public static class DelegateMapper
{
    public static IEnumerable<T> Map<T>(DbDataReader reader) where T : class, new()
    {
        var binders = typeof(T).GetProperties(BindingFlags.Public | BindingFlags.Instance)
            .Where(p => p.CanWrite)
            .Select(p => ColumnBinder<T>.Create(p, reader.GetOrdinal(p.Name)))
            .ToArray();                                         // один раз на вызов Map

        while (reader.Read())
        {
            var item = new T();
            foreach (var b in binders) b.Bind(item, reader);   // виртуальный вызов + делегат
            yield return item;
        }
    }
}
```

Кэш делегатов на уровне приложения:

```csharp
public static class Accessors<T>
{
    private static readonly ConcurrentDictionary<string, Func<T, object?>> Getters = new();

    public static Func<T, object?> Getter(string name) => Getters.GetOrAdd(name, static n =>
    {
        var p = typeof(T).GetProperty(n) ?? throw new MissingMemberException(typeof(T).Name, n);
        // generic-мост и для «нетипизированного» доступа: boxing только на выходе
        var m = typeof(Accessors<T>).GetMethod(nameof(Wrap), BindingFlags.NonPublic | BindingFlags.Static)!
                                     .MakeGenericMethod(p.PropertyType);
        return (Func<T, object?>)m.Invoke(null, [p])!;
    });

    private static Func<T, object?> Wrap<TProp>(PropertyInfo p)
    {
        var typed = p.GetMethod!.CreateDelegate<Func<T, TProp>>();
        return x => typed(x);
    }
}
```

## Грабли

> [!warning] Open delegate для `struct`
> Getter значимого типа принимает `this` по ссылке; `Func<MyStruct, int>` из него создать нельзя (исключение). Нужен свой делегат `delegate TProp RefGetter<T, TProp>(ref T target)` или expression tree.

> [!warning] `MakeGenericType` по value-типам в Native AOT
> AOT-компилятор должен заранее сгенерировать код для `ColumnBinder<Order, decimal>`. Если такую инстанциацию нельзя вывести статически — `[RequiresDynamicCode]`-предупреждение и возможный сбой в рантайме. Для ссылочных типов используется общий shared-код и проблем нет. Источник правды — предупреждения анализатора AOT.

> [!warning] `GetFieldValue<T>` и несовпадение типов
> Колонка `int` в БД, свойство `long` → `InvalidCastException`. Генерируй конверсию или проверяй `reader.GetFieldType(ordinal)` при построении биндера (fail fast при старте, а не на миллионной строке).

> [!warning] Создание делегатов на каждый вызов `Map`
> Если `Map` вызывается тысячи раз в секунду (API), построение биндеров само становится hot path. Кэшируй по ключу (тип + набор колонок ридера).

## Самопроверка

> [!question]- Чем open instance delegate отличается от closed?
> Open принимает экземпляр первым параметром (`Func<Order, decimal>`) и годится для любого объекта; closed привязан к одному экземпляру (`Func<decimal>`).

> [!question]- Как generic-мост избавляет от boxing?
> Reflection используется только для `MakeGenericType(typeof(T), prop.PropertyType)`; дальше `ColumnBinder<T, TProp>` работает со строго типизированными `Action<T, TProp>` и `GetFieldValue<TProp>` — `object` нигде не появляется.

> [!question]- Почему маппер на делегатах обычно медленнее compiled expression?
> Делегатный маппер делает отдельный косвенный вызов на каждое поле; compiled expression — один делегат на всю строку, внутри которого JIT может инлайнить и оптимизировать прямые присваивания.

> [!question]- Почему подход с делегатами дружелюбнее к AOT, чем Expression.Compile?
> Он не создаёт новый IL: делегаты ссылаются на уже скомпилированные методы. Нужны только сохранённые метаданные и заранее известные generic-инстанциации.

## Задание

- [ ] Реализовать `DelegateMapper` и сравнить с `ReflectionMapper` из урока 5 (время, `Allocated`).
- [ ] Добавить проверку совместимости типов колонок и свойств при построении биндеров.
- [ ] Попробовать сделать open delegate для свойства `struct` и разобраться с исключением.
