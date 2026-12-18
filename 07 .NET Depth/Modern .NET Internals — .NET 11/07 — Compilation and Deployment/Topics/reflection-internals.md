---
title: "Reflection Internals"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Reflection Internals

> [!summary] Коротко
> Reflection — managed-фасад над runtime-структурами: `RuntimeType` оборачивает `TypeHandle`/`MethodTable`, `RuntimeMethodInfo` — `MethodDesc`, а имена, атрибуты и сигнатуры читаются из metadata. Дорогие части — поиск членов (строки, фильтры, кэш `RuntimeTypeCache`), разбор custom attributes (десериализация blob + конструктор) и вызов (`object[]`, boxing, проверки). С .NET 7/8 вызов идёт через сгенерированные IL-стабы (`MethodInvoker`), а `[UnsafeAccessor]` (.NET 8) убирает reflection из горячего пути совсем. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Reflection в **старте** (сканирование сборок, DI-регистрация, маппинг) — главный враг cold start и Native AOT. Reflection в **горячем пути** — враг throughput. Архитектурное правило: reflection допустим один раз при инициализации с кэшированием результата в делегатах/таблицах, а для AOT-сервисов — заменяется source generators.

## 1. Что это такое

Объектная модель `System.Reflection`: `Assembly` → `Module` → `Type` (`RuntimeType`) → `MemberInfo` (`RuntimeMethodInfo`, `RuntimeFieldInfo`, `RuntimePropertyInfo`, `RuntimeConstructorInfo`). Вызывающий код видит контракт «получить метаданные и вызвать член по описанию». Implementation detail: какие кэши, как генерируется вызов, когда бросается `TargetInvocationException`.

Связанные API: `RuntimeTypeHandle`/`RuntimeMethodHandle` (тонкие handle'ы на runtime-структуры), `MethodInvoker`/`ConstructorInvoker` (.NET 8), `[UnsafeAccessor]` (.NET 8; generics — .NET 9 ⚠️), `MetadataLoadContext` (инспекция без исполнения), `Type.GetType(string)` (парсинг имён — тоже reflection).

## 2. Зачем это нужно

Понимать цену фреймворков: DI-контейнеры, MVC model binding, сериализаторы, ORM, AutoMapper, MediatR-сканирование — всё это reflection при старте и/или на запрос.

Симптомы:
- Старт ASP.NET Core/Umbraco 5–15 с, в трассе — `GetTypes()`, `GetCustomAttributes`, `Assembly.Load`.
- Аллокации `object[]` и boxing в горячем пути (`PropertyInfo.GetValue` на каждую строку выборки).
- `ReflectionTypeLoadException` при `GetTypes()` из-за отсутствующей зависимости в плагине.
- В Native AOT — `MissingMetadataException`/пустые результаты `GetProperties()`.

## 3. Как работает под капотом

**Тип:** `typeof(T)` компилируется в `ldtoken T` + `Type.GetTypeFromHandle` — JIT превращает это в загрузку константы `RuntimeType` (объект живёт в frozen/pinned heap, один на тип). `obj.GetType()` читает `MethodTable*` из заголовка объекта и получает связанный `RuntimeType` (через `LoaderAllocator`, кэшированный указатель `m_ExposedClassObject` ⚠️).

**Поиск членов:** `RuntimeType.GetMethods(flags)` → `RuntimeTypeCache` (ленивый, создаётся на первом обращении, хранится через weak GCHandle в `RuntimeType`). Кэш содержит `MemberInfoCache<T>` по видам членов: при первом запросе runtime перечисляет `MethodDesc`'ы через `MethodTable`/metadata и создаёт объекты `RuntimeMethodInfo`. Каждый `GetMethods()` возвращает **копию массива** (аллокация). `GetMethod(name)` фильтрует по имени (case-sensitive сравнение или hash для `IgnoreCase` ⚠️).

**Custom attributes:** хранятся в metadata-таблице `CustomAttribute` как (parent token, constructor token, value blob). `GetCustomAttributes()` каждый раз: находит строки таблицы → разбирает blob (fixed args + named args) → **создаёт новые экземпляры** через вызов конструктора + сеттеров. Дорого; `IsDefined()` дешевле (без создания экземпляров).

**Вызов:**
- .NET Framework / до .NET 7: `RuntimeMethodHandle.InvokeMethod` → native `ReflectionInvocation` → валидация аргументов, копирование в стек, `CallDescrWorker`. Исключения оборачиваются в `TargetInvocationException` (отключается `BindingFlags.DoNotWrapExceptions`, .NET Core 2.1+ ⚠️).
- **.NET 7+:** `MethodBase.Invoke` использует `MethodInvoker`-механизм: первые вызовы — интерпретируемый путь, затем runtime **эмитит IL-стаб** (DynamicMethod) под конкретную сигнатуру — в разы быстрее ⚠️ (Toub: «Performance Improvements in .NET 7»). Если `IsDynamicCodeSupported == false` (Native AOT) — используются заранее сгенерированные стабы.
- **.NET 8:** публичные `MethodInvoker.Create(MethodBase)` / `ConstructorInvoker.Create(...)` с перегрузками `Invoke(object? target, object? arg1, ...)` без `object[]` — меньше аллокаций.
- **`[UnsafeAccessor]` (.NET 8):** `extern` метод с атрибутом; JIT/ILC подставляет прямой доступ к приватному полю/методу (как обычный `call`/`ldflda`) — без reflection, совместимо с AOT и trimming.

**Generic через reflection:** `MakeGenericType`/`MakeGenericMethod` → runtime ищет/создаёт инстанциацию (загрузка типа, `MethodTable`, возможно JIT кода) — дорого и недоступно в AOT для невиданных value-type аргументов.

## 4. История и сравнение платформ

- **.NET Framework:** reflection invoke через native, `ReflectionPermission`/CAS, `Assembly.ReflectionOnlyLoad` (в Core удалён → `MetadataLoadContext`).
- **.NET Core 2.x–6:** постепенные оптимизации кэшей, `DoNotWrapExceptions`.
- **.NET 7:** IL-стабы для `Invoke` — крупнейшее ускорение reflection invoke.
- **.NET 8:** `MethodInvoker`/`ConstructorInvoker`, `[UnsafeAccessor]`, frozen `RuntimeType` объекты.
- **.NET 9–10:** `[UnsafeAccessor]` с generics, `UnsafeAccessorType` для недоступных типов ⚠️ (уточни версию по docs).
- **.NET 11:** `Assembly.GetCallingAssembly()` в Native AOT при наличии stack trace data.
- **Native AOT:** reflection ограничен сохранённой metadata; трим-анализ решает, что сохранить.

## 5. Пример C# / IL

```csharp
using System.Reflection;
using System.Runtime.CompilerServices;

var user = new User();
PropertyInfo pi = typeof(User).GetProperty(nameof(User.Name))!;

// 1) Классический reflection: object[] + boxing для value types
pi.SetValue(user, "Ann");

// 2) .NET 8: MethodInvoker без object[]
MethodInvoker setter = MethodInvoker.Create(pi.SetMethod!);
setter.Invoke(user, "Bob");

// 3) Делегат — один раз на старте, дальше обычный вызов
var setName = pi.SetMethod!.CreateDelegate<Action<User, string>>();
setName(user, "Cid");

// 4) UnsafeAccessor: доступ к приватному полю без reflection (JIT генерирует прямой доступ)
Accessors.Secret(user) = 42;
Console.WriteLine($"{user.Name} {Accessors.Secret(user)}");

class User { public string? Name { get; set; } private int _secret; }

static class Accessors
{
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "_secret")]
    public static extern ref int Secret(User u);
}
```

Наблюдение (BenchmarkDotNet, `[MemoryDiagnoser]`): (1) аллоцирует `object[]` и медленнее всех; (2) без `object[]`; (3) и (4) — на уровне прямого вызова. Для (4) `DOTNET_JitDisasm="<Main>$"` покажет `mov dword ptr [rcx+offset], 42` без вызовов ⚠️ (форма зависит от инлайнинга). Абсолютные числа зависят от CPU и версии — не переносить.

## 6. Схема

```mermaid
flowchart LR
    T["typeof(T) / GetType()"] --> RT["RuntimeType ↔ MethodTable"]
    RT --> C["RuntimeTypeCache: lazy MemberInfoCache"]
    C --> MI["RuntimeMethodInfo ↔ MethodDesc"]
    MD["Metadata tables: TypeDef, MethodDef, CustomAttribute blobs"] --> C
    MI --> INV{"Invoke path"}
    INV --> S1["first calls: interpreted"]
    INV --> S2["then emitted IL stub (.NET 7+)"]
    INV --> S3["AOT: precompiled stub"]
    UA["UnsafeAccessor"] --> DIRECT["direct field/method access in JIT/ILC code"]
```

## 7. Частые ошибки

- Вызывать `GetCustomAttributes` / `GetProperties` на каждый запрос без кэша.
- Кэшировать `MethodInfo`, но вызывать через `Invoke` в горячем пути — кэшируйте **делегат**.
- `Assembly.GetTypes()` без обработки `ReflectionTypeLoadException` (используй `ex.Types.Where(t => t != null)`).
- `BindingFlags.IgnoreCase` и широкие фильтры в горячем пути.
- Использовать reflection для приватных членов чужих библиотек — ломается при обновлении; `[UnsafeAccessor]` также хрупок, но хотя бы быстр и AOT-совместим.

## 8. Применение в проектах

- **ASP.NET Core:** Minimal API с RDG, STJ source generation, `[LoggerMessage]` убирают reflection из старта; MVC и model binding — reflection + кэш `ModelMetadata`.
- **Микросервисы:** сканирование сборок для регистрации handlers (MediatR, MassTransit consumers) — заметная часть старта; source-generated регистрация (Scrutor-аналоги на SG, `Mediator` SG) ⚠️ ускоряет.
- **Umbraco:** `TypeLoader` сканирует сборки для композеров, property editors, контроллеров — главная статья холодного старта; кэширует результаты ⚠️ (детали зависят от версии Umbraco). Свои плагины не должны делать reflection на запрос (например, в property value converters).

Практика по стоимости и альтернативам — [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|урок 05]] и [[Метапрограммирование и Zero-Allocation в .NET — курс/06 — Reflection vs Compiled Delegates|урок 06]] курса Метапрограммирование.

## 9. Практическое задание

1. BenchmarkDotNet: `PropertyInfo.GetValue`, `MethodInvoker`, `CreateDelegate`, `[UnsafeAccessor]`, прямой доступ — с `[MemoryDiagnoser]`; запусти на `net8.0` и `net11.0` (`[SimpleJob(RuntimeMoniker.Net80)]`, `...Net11_0` ⚠️ имя moniker).
2. Отдельно: `GetCustomAttributes<T>()` vs `IsDefined` vs кэш в `static readonly`.
3. `dotnet-trace collect (по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)` ⚠️ на старте своего API: найди в PerfView/SpeedScope долю `System.Reflection` и `RuntimeType`.
4. Запиши, что из этого убирается source generator'ом.

## 10. Senior/Lead вопросы

- Почему `GetCustomAttributes` дорог, а `IsDefined` дешевле?
- Что изменилось в .NET 7 в `MethodBase.Invoke` и почему первые вызовы медленнее?
- Чем `[UnsafeAccessor]` отличается от reflection с точки зрения JIT и trimming?
- Как убрать reflection из старта сервиса с 300 handler'ами?

## 11. Официальные источники

- [Performance Improvements in .NET 7 — Reflection](https://devblogs.microsoft.com/dotnet/performance_improvements_in_net_7/)
- [Performance Improvements in .NET 8](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [UnsafeAccessorAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.unsafeaccessorattribute)
- [MethodInvoker](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.methodinvoker)
- [Source: RuntimeType.CoreCLR.cs](https://source.dot.net/#System.Private.CoreLib/src/System/RuntimeType.CoreCLR.cs)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/assembly-metadata]] · [[07 — Compilation and Deployment/Topics/trimming]] · [[07 — Compilation and Deployment/Topics/source-generators]]
- [[01 — CLR Architecture/Topics/methodtable]] · [[01 — CLR Architecture/Topics/methoddesc]] · [[01 — CLR Architecture/Topics/metadata]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|Метапрограммирование — урок 05]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/06 — Reflection vs Compiled Delegates|урок 06]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Связываю `RuntimeType`/`RuntimeMethodInfo` с `MethodTable`/`MethodDesc`.
- [ ] Объясняю три пути invoke (native/IL stub/AOT stub) и `UnsafeAccessor`.
- [ ] Замерил варианты на двух версиях runtime.
- [ ] Нашёл reflection в старте реального сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
