[[07 — Expression Trees и Expression.Compile|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Source Generators]]

# Урок 8 — Runtime Code Generation: DynamicMethod и IL Emit

> [!summary] Коротко
> **Reflection.Emit** — генерация инструкций CIL прямо в рантайме: `DynamicMethod` + `ILGenerator` дают метод, который JIT компилирует как обычный. Это самый низкий уровень метапрограммирования: Expression Trees сами компилируются через него. Так исторически работают **Dapper** (материализация строк), прокси Castle DynamicProxy/Moq, старые сериализаторы. Даёт полный контроль (любой IL, доступ к private через `skipVisibility`), но код хрупкий, сложно отлаживается и **не работает в Native AOT**. В 2026 году новый код почти всегда пишут на Source Generators или Expression Trees; Emit нужно **уметь читать**.

## Цель

Понимать стековую модель CIL, уметь написать простой `DynamicMethod`, прочитать IL, который генерирует Dapper-подобный маппер, и знать, когда Emit оправдан.

## Термины

- **CIL / IL** — стековый промежуточный язык .NET ([[cil-il-msil]]).
- **Evaluation stack** — инструкции кладут значения в стек и снимают их (`ldarg`, `call`, `stfld`).
- **`DynamicMethod`** — лёгкий метод, собираемый GC, без сборки; можно привязать к типу (`owner`) и пропустить проверки видимости.
- **`ILGenerator`** — `Emit(OpCodes.X, …)`, `DeclareLocal`, `DefineLabel`/`MarkLabel`.
- **`AssemblyBuilder` / `TypeBuilder`** — генерация целых типов (прокси, реализации интерфейсов).
- **`PersistedAssemblyBuilder`** (.NET 9) — сохранение сгенерированной сборки на диск.
- **`RuntimeFeature.IsDynamicCodeSupported`** — можно ли генерировать код (false в Native AOT).
- **`InvalidProgramException`** — JIT отверг некорректный IL (несбалансированный стек и т.п.).

## Теория

### Стековая модель: `o.Amount = r.GetDecimal(3)`

```mermaid
sequenceDiagram
    participant IL as IL-инструкции
    participant S as Evaluation stack
    IL->>S: ldloc.0  → [order]
    IL->>S: ldarg.0  → [order, reader]
    IL->>S: ldc.i4.3 → [order, reader, 3]
    IL->>S: callvirt GetDecimal → [order, decimal]
    IL->>S: callvirt set_Amount → []
```

### Уровни генерации кода в рантайме

| Уровень | API | Когда |
|---|---|---|
| Метод | `DynamicMethod` | Быстрые аксессоры/мапперы (Dapper) |
| Тип | `AssemblyBuilder` → `TypeBuilder` | Прокси, реализация интерфейса на лету (DynamicProxy, Refit в старых версиях) |
| Дерево | Expression Trees | То же, что метод, но безопаснее и читаемее |

### Emit vs Expression Trees

| | IL Emit | Expression Trees |
|---|---|---|
| Выразительность | Любой IL (в т.ч. то, что C# не умеет) | Подмножество (нет типов, ограниченные конструкции) |
| Безопасность | Ошибка = `InvalidProgramException` в рантайме | Ошибки типов ловятся при построении дерева |
| Читаемость | Низкая | Средняя |
| Скорость построения | Быстрее | Медленнее (`Compile` сам строит IL) |
| Native AOT | ❌ | 🐢 интерпретация |
| Генерация целых типов | ✅ | ❌ |

## Практика (C#)

Простейший `DynamicMethod`: `int Add(int a, int b)`:

```csharp
using System.Reflection.Emit;

var dm = new DynamicMethod("Add", typeof(int), [typeof(int), typeof(int)]);
ILGenerator il = dm.GetILGenerator();
il.Emit(OpCodes.Ldarg_0);
il.Emit(OpCodes.Ldarg_1);
il.Emit(OpCodes.Add);
il.Emit(OpCodes.Ret);

var add = dm.CreateDelegate<Func<int, int, int>>();
Console.WriteLine(add(2, 3));   // 5
```

Dapper-подобный маппер `DbDataReader → T` (только non-nullable свойства, для понимания):

```csharp
public static Func<DbDataReader, T> BuildEmitMapper<T>(DbDataReader reader) where T : new()
{
    if (!RuntimeFeature.IsDynamicCodeSupported)
        throw new PlatformNotSupportedException("IL Emit недоступен (Native AOT)");

    var dm = new DynamicMethod($"Map_{typeof(T).Name}", typeof(T), [typeof(DbDataReader)],
                               typeof(T).Module, skipVisibility: true);
    ILGenerator il = dm.GetILGenerator();
    LocalBuilder item = il.DeclareLocal(typeof(T));

    il.Emit(OpCodes.Newobj, typeof(T).GetConstructor(Type.EmptyTypes)!);   // new T()
    il.Emit(OpCodes.Stloc, item);

    foreach (var prop in typeof(T).GetProperties().Where(p => p.CanWrite))
    {
        int ordinal = reader.GetOrdinal(prop.Name);
        MethodInfo getter = typeof(DbDataReader).GetMethod(nameof(DbDataReader.GetFieldValue))!
                                                .MakeGenericMethod(prop.PropertyType);

        il.Emit(OpCodes.Ldloc, item);           // [item]
        il.Emit(OpCodes.Ldarg_0);               // [item, reader]
        il.Emit(OpCodes.Ldc_I4, ordinal);       // [item, reader, ordinal]
        il.Emit(OpCodes.Callvirt, getter);      // [item, value]
        il.Emit(OpCodes.Callvirt, prop.SetMethod!); // []
    }

    il.Emit(OpCodes.Ldloc, item);
    il.Emit(OpCodes.Ret);
    return dm.CreateDelegate<Func<DbDataReader, T>>();
}
```

Как смотреть IL:

- Своего обычного кода — **ILSpy** / dotPeek / sharplab.io (вкладка IL): напиши вручную то, что хочешь сгенерировать, и скопируй IL.
- Сгенерированного — `PersistedAssemblyBuilder` (.NET 9) → сохранить `.dll` → открыть в ILSpy.

Защита при работе в разных режимах публикации:

```csharp
Func<DbDataReader, T> mapper = RuntimeFeature.IsDynamicCodeSupported
    ? BuildEmitMapper<T>(reader)
    : DelegateMapperFactory.Build<T>(reader);   // fallback из урока 6 (AOT-friendly)
```

## Как это делает Dapper (для чтения исходников)

- Ключ кэша — SQL + тип + **сигнатура колонок** ридера; значение — `Func<DbDataReader, object>` из `DynamicMethod`.
- Для каждой колонки — `ldarg reader; ldc.i4 index; callvirt get_Item` → проверка `DBNull` → unbox/конверсия → `callvirt set_Prop`.
- Поддержка конструкторов с параметрами, `enum`, `Nullable<>`, type handlers — всё в IL.
- Для Native AOT существует **Dapper.AOT** — тот же API через Source Generator (урок 9/10).

## Грабли

> [!warning] `InvalidProgramException: Common Language Runtime detected an invalid program`
> Несбалансированный стек, не тот тип на стеке, забытый `Ret`, `call` вместо `callvirt`. Лечение: написать эталон на C#, сравнить IL в ILSpy построчно.

> [!warning] Value-типы: `box`/`unbox.any`/`ldloca`
> Для `struct` вызов метода экземпляра требует адрес (`ldloca`), чтение из `object` — `unbox.any`. Пропуск — повреждённые данные или исключение.

> [!warning] Утечки при `AssemblyBuilder`
> Сборки с `AssemblyBuilderAccess.Run` не выгружаются (только `RunAndCollect` или collectible `AssemblyLoadContext`). Генерация нового типа на каждый запрос = рост памяти навсегда.

> [!warning] Native AOT и trimming
> `RuntimeFeature.IsDynamicCodeSupported == false` → `PlatformNotSupportedException`. Анализатор выдаёт IL3050 (`RequiresDynamicCode`). Нужен AOT-путь.

## Самопроверка

> [!question]- Почему Dapper исторически выбрал IL Emit, а не Expression Trees?
> Dapper появился, когда Expression Trees не умели блоки/присваивания (до .NET 4.0) и компилировались медленнее; Emit давал полный контроль и скорость построения.

> [!question]- Что делает `skipVisibility: true` в `DynamicMethod`?
> Отключает проверки доступа JIT: сгенерированный код может вызывать private/internal члены (например, private setters).

> [!question]- Чем `DynamicMethod` удобнее `TypeBuilder` для мапперов?
> Не нужна динамическая сборка и тип; метод собирается GC, когда делегат больше не используется.

> [!question]- Как библиотеке с Emit поддержать Native AOT?
> Проверять `RuntimeFeature.IsDynamicCodeSupported` и иметь альтернативный путь: reflection/делегаты или (лучше) Source Generator, генерирующий тот же код на этапе компиляции.

## Задание

- [ ] Реализовать `BuildEmitMapper<T>` и добавить поддержку `string?`/`int?` (проверка `IsDBNull` через `Brtrue`/метки).
- [ ] Написать тот же маппинг на C# вручную, открыть IL в sharplab.io и сравнить со своим.
- [ ] Прочитать в исходниках Dapper метод генерации десериализатора (`GetTypeDeserializerImpl`) и найти, где формируется ключ кэша.
