---
title: "Unsafe API"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Unsafe API

> [!summary] Коротко
> «Unsafe» в .NET — это три слоя: (1) **`unsafe`-код C#** с указателями (`*`, `&`, `fixed`); (2) **`System.Runtime.CompilerServices.Unsafe`** — byref-арифметика и реинтерпретация типов *без* указателей и без `unsafe`-контекста, реализованная как JIT-интринсики; (3) **`MemoryMarshal`/`CollectionsMarshal`/`[UnsafeAccessor]`** — «чёрные ходы» во внутренности BCL. Все три отключают гарантии type safety и bounds checking: ошибка — не исключение, а порча памяти/GC hole. В **C# 15 (.NET 11)** стартовал preview нового memory-safety model, который переносит `unsafe` на операции доступа к памяти. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Unsafe-код — **зона повышенного аудита**: держите его в отдельных маленьких типах/сборках, с тестами и fuzzing, а бизнес-код — без `AllowUnsafeBlocks`. C# 15 memory-safety rules (`requires-unsafe`, `MemorySafetyRulesAttribute`) делают эту границу видимой для ревьюеров — заложите в стандарты кода, когда фича выйдет из preview.

## 1. Что это такое

| API | Что делает | Проверки |
|---|---|---|
| `Unsafe.As<T>(object)` | считать объект типом T без cast-проверки | нет |
| `Unsafe.As<TFrom, TTo>(ref TFrom)` | реинтерпретировать byref | нет |
| `Unsafe.Add(ref T, n)` / `Subtract` / `ByteOffset` | арифметика byref | нет границ |
| `Unsafe.AsRef<T>(void*)`, `AsPointer` | мост указатель ↔ byref | нет |
| `Unsafe.ReadUnaligned/WriteUnaligned` | невыровненное чтение | нет |
| `Unsafe.SizeOf<T>()`, `SkipInit`, `IsNullRef`, `NullRef` | служебные | — |
| `Unsafe.BitCast<TFrom, TTo>` (.NET 8) | побитовая конверсия значений одного размера | размер проверяется |
| `MemoryMarshal.GetArrayDataReference(arr)` (.NET 5) | `ref` на первый элемент без bounds/covariance check | нет |
| `MemoryMarshal.Cast<TFrom,TTo>(span)`, `AsBytes`, `CreateSpan` | реинтерпретация span | только для unmanaged |
| `CollectionsMarshal.AsSpan(list)`, `GetValueRefOrAddDefault`, `SetCount` (.NET 8) | доступ к внутренностям коллекций | нет защиты от мутаций |
| `[UnsafeAccessor]` (.NET 8) | доступ к private членам без reflection | проверка при JIT |

## 2. Зачем это нужно

- Писать код уровня BCL: векторизованные алгоритмы, парсеры, сериализаторы — без лишних bounds checks и копий.
- Бинарные протоколы: читать struct из `ReadOnlySpan<byte>` (`MemoryMarshal.Read<T>`), писать без промежуточных массивов.
- Высокопроизводительный доступ к private-полям в source-generated коде (STJ, мапперы) вместо reflection.

## 3. Как работает под капотом

**`Unsafe` как интринсики.** Изначально `System.Runtime.CompilerServices.Unsafe.dll` был написан **на чистом IL** (C# не мог выразить `ldarg.0; ret` для `As`). С .NET Core 3.0/5 класс в CoreLib, методы помечены `[Intrinsic]`, JIT заменяет их одной-двумя инструкциями или вообще ничем: `Unsafe.As<T>(o)` → no-op (тот же регистр), `Unsafe.Add(ref r, i)` → `lea rax, [rdi+rsi*4]`.

**Чем опасно для GC.** Byref, полученный через `Unsafe.Add`, указывающий **за пределы объекта**, GC не сможет сопоставить с владельцем → при compact он не будет обновлён или (хуже) GC примет мусор за ссылку. Это *GC hole* — крэш спустя минуты, в другом месте. `Unsafe.As<Foo>(barObject)` с последующим доступом к полям → чтение чужих полей; запись ссылки в поле, где GC ожидает int (или наоборот), — порча heap, `ExecutionEngineException`/fail-fast при следующем GC (`DOTNET_GCStress` помогает поймать).

**`MemoryMarshal.GetArrayDataReference`** — `ref arr[0]` без проверки `arr.Length > 0` и без проверки ковариантности (для `object[]`, фактически `string[]`, запись не-строки пройдёт молча!).

**`CollectionsMarshal.AsSpan(list)`** — span над внутренним `_items`; `list.Add` может перевыделить массив → span смотрит на старые данные. `SetCount` (.NET 8) — меняет `Count` без инициализации элементов.

**`[UnsafeAccessor]`** (.NET 8): `extern` метод с атрибутом; JIT при компиляции подставляет прямой доступ к полю/методу/конструктору указанного имени. Работает в Native AOT (в отличие от reflection) и проверяется на этапе JIT/ILC. Практика — в [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|Мета-курс, урок 5]]. .NET 10 добавил поддержку generic-параметров и `[UnsafeAccessorType]` для недоступных типов ⚠️ проверь детали.

**C# 15 memory safety (preview, .NET 11 SDK).** Включается `<LangVersion>preview</LangVersion>` + feature flag `updated-memory-safety-rules`:
- *pointer relaxations*: объявить указатель, взять `&x`, `fixed`, `stackalloc` → указатель, `sizeof` — **без** `unsafe`; разыменование (`*p`, `p->f`, `p[i]`, вызов function pointer) — только в `unsafe`;
- `unsafe` на члене = *requires-unsafe*: вызывающий обязан быть в `unsafe`-контексте (аудит «течёт» к вызывающему);
- `unsafe(expr)` — unsafe-контекст для одного выражения (инициализаторы полей, `catch` filters);
- `safe` — контекстное ключевое слово для `extern`-членов и полей в explicit/extended layout;
- сборка помечается `MemorySafetyRulesAttribute`.
Важно: модель касается **указателей**; методы класса `Unsafe` и `MemoryMarshal` по-прежнему вызываются из safe-кода ⚠️ — следи за развитием дизайна (возможна разметка BCL как requires-unsafe в будущих версиях).

## 4. История и сравнение платформ

- **.NET Framework** — только `unsafe`/`fixed`/`Marshal.*`; `Unsafe` доступен через NuGet (IL-сборка).
- **.NET Core 2.0–3.0** — `System.Runtime.CompilerServices.Unsafe` в BCL; **.NET 5** — `GetArrayDataReference`, `SkipLocalsInit`; **.NET 6** — `NativeMemory`, `CollectionsMarshal.GetValueRefOrAddDefault`; **.NET 7** — ref fields делают часть `Unsafe`-трюков ненужной; **.NET 8** — `Unsafe.BitCast`, `UnsafeAccessor`, `CollectionsMarshal.SetCount`.
- **.NET 11 / C# 15** — memory-safety preview (официальный what's-new C# 15).
- Rust: `unsafe` блоки/функции — модель C# 15 (*requires-unsafe*, аудит у вызывающего) явно движется к этому подходу.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;

// Сумма без bounds checks (и без защиты!)
static int SumUnchecked(int[] data)
{
    ref int start = ref MemoryMarshal.GetArrayDataReference(data);
    int sum = 0;
    for (nint i = 0; i < data.Length; i++)
        sum += Unsafe.Add(ref start, i);
    return sum;
}

// Чтение заголовка протокола из байт
[StructLayout(LayoutKind.Sequential, Pack = 1)]
readonly struct Header { public readonly ushort Type; public readonly uint Length; }
static Header ParseHeader(ReadOnlySpan<byte> bytes) => MemoryMarshal.Read<Header>(bytes); // проверяет длину ≥ 6, endianness — ваша

// Доступ к private полю без reflection (.NET 8+)
static class ListAccess
{
    [UnsafeAccessor(UnsafeAccessorKind.Field, Name = "_items")]
    public static extern ref int[] Items(List<int> list);
}

// GC hole: НЕ ДЕЛАТЬ
static ref int Beyond(int[] a) => ref Unsafe.Add(ref MemoryMarshal.GetArrayDataReference(a), a.Length + 100);
```

JIT для `SumUnchecked` даёт цикл без `cmp/jae` проверок; современный JIT для обычного `for (i < data.Length) sum += data[i]` даёт **тот же код** (BCE) — проверь перед тем, как писать unsafe.

## 6. Схема

```mermaid
flowchart TB
    SAFE["Safe C#: bounds/type checks"] --> U1["Unsafe.* (intrinsics, byref)"]
    SAFE --> U2["MemoryMarshal / CollectionsMarshal"]
    SAFE --> U3["unsafe { pointers }"]
    U1 --> RISK["нет проверок → corruption / GC hole"]
    U2 --> RISK
    U3 --> RISK
    C15["C# 15 preview: requires-unsafe, unsafe(expr), safe"] -. "делает границу явной" .-> U3
```

## 7. Частые ошибки

- Писать `Unsafe.Add`-циклы там, где JIT уже убрал bounds checks — риск без выигрыша.
- `Unsafe.As<T>(object)` на объекте неправильного типа (например, после рефакторинга) — тихая порча.
- `MemoryMarshal.Cast<byte, int>` с невыровненным началом на Arm — fault; endianness протокола игнорируется.
- `CollectionsMarshal.AsSpan` + мутация списка.
- `[UnsafeAccessor]` к private-членам сторонних библиотек — ломается при обновлении пакета (`MissingFieldException` в runtime).
- Отсутствие `DOTNET_GCStress`/fuzz-тестов для unsafe-кода.

## 8. Применение в проектах

- **ASP.NET Core:** сам фреймворк (Kestrel, STJ, роутинг) широко использует `Unsafe`/`MemoryMarshal`; вашему коду обычно достаточно Span API. Допустимо в кастомных форматтерах/протоколах при доказанном профилем выигрыше.
- **Микросервисы:** `MemoryMarshal.Read<T>` для бинарных протоколов IoT/телеметрии; `[UnsafeAccessor]` в source-generated мапперах вместо reflection (совместимо с Native AOT).
- **Umbraco:** не рекомендуется в бизнес-коде; если сторонний пакет использует `UnsafeAccessor` к внутренностям Umbraco — риск при каждом апгрейде CMS.

## 9. Практическое задание

1. BenchmarkDotNet + `[DisassemblyDiagnoser]`: `SumUnchecked` vs обычный `for` vs `foreach` vs `data.AsSpan().Sum()` (.NET 8+ векторизованный `Enumerable.Sum`) — сравни asm и время.
2. Включи в отдельном проекте C# 15 preview (`<LangVersion>preview</LangVersion>`, `<Features>updated-memory-safety-rules</Features>` ⚠️ точное имя флага сверь с docs) — убери `unsafe` у `fixed` и посмотри, какие строки всё ещё требуют `unsafe`.
3. Воспроизведи GC hole: сохрани byref за пределами массива, вызови `GC.Collect()` с `DOTNET_GCStress=0xC` (debug/checked runtime желателен ⚠️) — наблюдай падение.
4. `[UnsafeAccessor]` к `_items` у `List<int>` — проверь в Native AOT публикации.

## 10. Senior/Lead вопросы

- Почему `Unsafe` изначально был IL-сборкой и что делает JIT с его методами сейчас?
- Что такое GC hole и почему его так трудно диагностировать?
- Как C# 15 memory-safety меняет ответственность между автором и вызывающим?
- Когда `[UnsafeAccessor]` лучше reflection и когда хуже?

## 11. Официальные источники

- [Unsafe class](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.unsafe)
- [MemoryMarshal](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.memorymarshal)
- [UnsafeAccessorAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.unsafeaccessorattribute)
- [What's new in C# 15 — Memory safety (preview)](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-15)
- [Unsafe code, pointer types — updated memory safety model](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/unsafe-code)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/native-memory|Native Memory]] · [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/memory-alignment|Alignment]]
- [[07 — Compilation and Deployment/Topics/reflection-internals|Reflection Internals]] · [[04 — JIT Compiler/Topics/bounds-check-elimination|BCE]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|Мета-курс, урок 5 — UnsafeAccessor на практике]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Различаю три слоя unsafe и их риски.
- [ ] Показал, что JIT даёт одинаковый asm для safe-цикла и `Unsafe.Add`.
- [ ] Понимаю GC hole.
- [ ] Знаю, что меняет C# 15 memory-safety preview.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
