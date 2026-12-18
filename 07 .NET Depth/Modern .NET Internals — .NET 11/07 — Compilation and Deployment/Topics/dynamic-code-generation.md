---
title: "Dynamic Code Generation"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Dynamic Code Generation

> [!summary] Коротко
> Динамическая генерация кода — создание IL в рантайме (`DynamicMethod`, `AssemblyBuilder`/`TypeBuilder`) с последующей JIT-компиляцией. Runtime хранит такой код в отдельных loader heaps, `DynamicMethod` собирается GC, а коллектибельные сборки выгружаются вместе со своим `AssemblyLoadContext`. Механизм лежит под Dapper, Castle DynamicProxy, `Regex(Compiled)`, STJ reflection-emit режимом и `Expression.Compile()` — и недоступен в Native AOT. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Dynamic codegen даёт скорость «как у написанного руками кода» для данных, известных только в рантайме, но стоит **старта (JIT на каждый метод)** и **закрывает путь к Native AOT**. При выборе библиотек (ORM, mapper, mocking, proxy) это скрытое архитектурное ограничение — фиксируйте его.

## 1. Что это такое

Три уровня API:
- **`DynamicMethod`** (LCG, Lightweight Code Generation, .NET 2.0) — один статический метод без типа/сборки; `GetILGenerator()` → `Emit(...)` → `CreateDelegate<T>()`. Можно привязать к `Module`/`Type` и указать `skipVisibility: true` для доступа к приватным членам.
- **`AssemblyBuilder.DefineDynamicAssembly`** → `ModuleBuilder` → `TypeBuilder` → полноценные типы (прокси, реализации интерфейсов). Доступ `Run` или `RunAndCollect` (коллектибельная).
- **`PersistedAssemblyBuilder`** (.NET 9) — сохранение сгенерированной сборки на диск (`Save`), вернувшаяся из .NET Framework возможность ⚠️ (проверь namespace `System.Reflection.Emit`).

Индикаторы: `RuntimeFeature.IsDynamicCodeSupported` (можно ли вообще эмитить) и `IsDynamicCodeCompiled` (будет ли код JIT-компилирован, а не интерпретирован).

## 2. Зачем это нужно

- Генерировать оптимальные материализаторы/сериализаторы под конкретный тип и схему данных (Dapper: `DbDataReader → T`).
- Прокси/AOP: Castle DynamicProxy (Moq, NSubstitute, EF Core lazy-loading proxies, старые интерцепторы DI).
- Компилируемые DSL: правила, формулы, `Regex` с `RegexOptions.Compiled`.

Симптомы: старт сервиса растёт с числом типов/запросов (каждый маппер — JIT); рост `Loader heap`/`JIT`-памяти, если генерировать код на каждый вызов без кэша; утечка сборок при некорректной `RunAndCollect`; `PlatformNotSupportedException` в AOT.

## 3. Как работает под капотом

**DynamicMethod:**
1. `ILGenerator` пишет IL в managed буфер; токены — не metadata-токены, а индексы в `DynamicScope` (таблица объектов: `RuntimeMethodHandle`, `RuntimeFieldHandle`, строки).
2. `CreateDelegate` → runtime создаёт `DynamicMethodDesc` в специальном `LCGMethodResolver` ⚠️, код JIT-компилируется при первом вызове (не tiered: dynamic methods компилируются сразу оптимизированно ⚠️ — зависит от версии), код живёт в `HostCodeHeap`.
3. Коллекция: `DynamicMethod` достижим только через делегат; когда делегат собран GC, resolver освобождает код (LCG не держит сборку).
4. Отладка: нет PDB, в стеках — `DynamicClass.lambda_method` / имя метода; `sos !DumpIL` на `DynamicMethodDesc`.

**AssemblyBuilder (RunAndCollect):** сборка принадлежит коллектибельному `LoaderAllocator`; все её типы, MethodTables и JIT-код выгружаются, когда не осталось ссылок на объекты/типы/делегаты. Одна «живая» ссылка (статический кэш, `ConditionalWeakTable` в чужом коде, event subscription) удерживает всё.

**Стоимость:** JIT одного метода — десятки–сотни микросекунд ⚠️; эмит IL + создание типа через `TypeBuilder.CreateType()` — миллисекунды для крупных прокси ⚠️. Отсюда правило: **генерировать один раз на ключ** (тип + схема) и кэшировать делегат в `ConcurrentDictionary`/статическом generic-кэше (`static class Cache<T> { public static readonly Func<...> Fn; }`).

**Native AOT:** `IsDynamicCodeSupported == false`; `DynamicMethod`/`AssemblyBuilder` бросают `PlatformNotSupportedException`. Библиотеки проверяют флаг и откатываются на reflection (STJ) или интерпретатор (`Expression.Compile`). Регекс в AOT — интерпретатор или `[GeneratedRegex]`.

## 4. История и сравнение платформ

- **.NET Framework 1.0:** `Reflection.Emit` + `AssemblyBuilder` с сохранением на диск (`AssemblyBuilderAccess.RunAndSave`).
- **.NET 2.0:** `DynamicMethod` (LCG) — собираемый GC код без сборки.
- **.NET 4.0:** `RunAndCollect`.
- **.NET Core 1–8:** `Save` удалён (нет записи сборок на диск); Emit поддержан на CoreCLR; Mono — свой Emit.
- **.NET 7+:** сам runtime использует emit для reflection invoke stubs.
- **.NET 9:** `PersistedAssemblyBuilder`.
- **Native AOT (.NET 7+):** emit недоступен; альтернатива — source generators.

## 5. Пример C# / IL

```csharp
using System.Reflection;
using System.Reflection.Emit;

// Генерируем: static int GetId(Order o) => o.Id;
static Func<T, int> BuildGetter<T>(string prop)
{
    PropertyInfo pi = typeof(T).GetProperty(prop)!;
    var dm = new DynamicMethod($"get_{prop}", typeof(int), [typeof(T)],
                               typeof(T).Module, skipVisibility: true);
    ILGenerator il = dm.GetILGenerator();
    il.Emit(OpCodes.Ldarg_0);
    il.Emit(OpCodes.Callvirt, pi.GetMethod!);
    il.Emit(OpCodes.Ret);
    return dm.CreateDelegate<Func<T, int>>();
}

var getId = GetterCache<Order>.Id;           // генерация один раз на тип
Console.WriteLine(getId(new Order { Id = 7 }));
Console.WriteLine($"DynamicCodeSupported={System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported}");

static class GetterCache<T> { public static readonly Func<T, int> Id = BuildGetter<T>("Id"); }
class Order { public int Id { get; set; } }
```

IL, который мы эмитим: `ldarg.0; callvirt instance int32 Order::get_Id(); ret` — ровно то, что Roslyn сгенерировал бы для лямбды `o => o.Id`. Наблюдение: `DOTNET_JitStdOutFile=jit.txt` + `DOTNET_JitDisasmSummary=1` покажет компиляцию `get_Id` (dynamic method) — проверь, с каким тиром.

## 6. Схема

```mermaid
flowchart LR
    APP["Library: Dapper / Proxy / Regex"] --> IL["ILGenerator: IL bytes + DynamicScope tokens"]
    IL --> DM["DynamicMethod / TypeBuilder.CreateType"]
    DM --> RES["Resolver / collectible LoaderAllocator"]
    RES --> JIT["JIT on first call → HostCodeHeap"]
    JIT --> DEL["Delegate cached by key"]
    DEL --> GC{"Delegate / ALC unreachable?"}
    GC -- yes --> FREE["Code and types unloaded"]
    AOT["Native AOT: IsDynamicCodeSupported=false"] -.-> X["PlatformNotSupportedException / fallback"]
```

## 7. Частые ошибки

- Генерировать код на каждый вызов (нет кэша) — рост JIT-времени и памяти, «утечка» в loader heap.
- Ошибка в IL → `InvalidProgramException` только при первом вызове; нет компиляторной проверки. Проверяй через `ILVerify`/тесты.
- Кэш делегатов в статическом словаре держит коллектибельные типы → ALC не выгружается.
- Использовать `RegexOptions.Compiled` для одноразовых регексов — стоимость компиляции больше выигрыша; для известных паттернов — `[GeneratedRegex]`.
- Не учитывать AOT-несовместимость при выборе библиотеки.

## 8. Применение в проектах

- **ASP.NET Core:** Dapper, Castle-прокси в DI (декораторы через interception), EF Core change-tracking proxies — все используют emit. Для AOT-сервисов — Dapper.AOT ⚠️, SG-декораторы.
- **Микросервисы:** правило-движки (pricing, routing rules) компилировать в делегаты при загрузке конфигурации, а не интерпретировать на запрос; кэш по версии правил.
- **Umbraco:** emit используется косвенно (NPoco/EF Core, сериализация); для собственных расширений достаточно скомпилированных expression trees с кэшем.

Практика: [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit|урок 08 курса Метапрограммирование]] (маппер `DbDataReader → T` через IL Emit, как в Dapper).

## 9. Практическое задание

1. Реализуй `BuildGetter`, сравни в BenchmarkDotNet с `PropertyInfo.GetValue`, `CreateDelegate`, прямым доступом.
2. Отдельный бенчмарк «холодной» стоимости: `[IterationSetup]`-free замер генерации 1000 разных `DynamicMethod` (Stopwatch) — оцени µs на метод.
3. Создай `AssemblyBuilder` с `RunAndCollect` в отдельном `AssemblyLoadContext(isCollectible: true)`, сохрани ссылку на тип в статике — убедись через `WeakReference` + `GC.Collect()`, что выгрузка не происходит; убери ссылку — происходит.
4. Опубликуй с `PublishAot=true`, проверь предупреждения IL3050 и поведение.

## 10. Senior/Lead вопросы

- Как `DynamicMethod` собирается GC и почему ему не нужна сборка?
- Что удерживает коллектибельную сборку от выгрузки?
- Как библиотеки деградируют в Native AOT и как это обнаружить заранее?
- Когда emit оправдан сегодня, если есть source generators?

## 11. Официальные источники

- [DynamicMethod](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.emit.dynamicmethod)
- [Collectible assemblies](https://learn.microsoft.com/en-us/dotnet/fundamentals/reflection/collectible-assemblies)
- [PersistedAssemblyBuilder](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.emit.persistedassemblybuilder)
- [RuntimeFeature.IsDynamicCodeSupported](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.runtimefeature.isdynamiccodesupported)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/expression-trees]] · [[07 — Compilation and Deployment/Topics/reflection-internals]] · [[07 — Compilation and Deployment/Topics/native-aot]]
- [[01 — CLR Architecture/Topics/assemblyloadcontext]] · [[01 — CLR Architecture/Topics/cil-il-msil]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit|Метапрограммирование — урок 08]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю жизненный цикл DynamicMethod и коллектибельных сборок.
- [ ] Замерил «холодную» и «горячую» стоимость emit.
- [ ] Знаю, какие библиотеки моего стека используют emit и что с ними в AOT.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
