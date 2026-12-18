---
title: "ref, in, out, scoped"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# ref, in, out, scoped

> [!summary] Коротко
> `ref`, `in`, `ref readonly`, `out` — на уровне IL **один и тот же тип: managed pointer `T&`**. Различия — в правилах компилятора (кто обязан инициализировать, можно ли писать) и в метаданных (`[In]`, `[Out]`, `IsReadOnlyAttribute`, `modreq`). `scoped` (C# 11) — не про передачу, а про **время жизни**: ограничивает, куда ссылка может «убежать». JIT-цена: доступ через указатель и *address-exposed* локалы, которые нельзя держать в регистрах. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> В публичных API: `in`/`ref readonly` — только для **больших readonly struct** (≥ 24–32 байт) на горячих путях; `ref`-возвраты — для коллекций/пулов без копирования (`CollectionsMarshal.GetValueRefOrAddDefault`). `scoped`/`[UnscopedRef]` — часть контракта библиотеки: их изменение — **breaking change** для вызывающего кода.

## 1. Что это такое

| Модификатор | Вызывающий | Вызываемый | Метаданные / IL |
|---|---|---|---|
| `ref T` | передаёт инициализированную переменную | может читать и писать | `T&` |
| `out T` | может передать неинициализированную | **обязан** присвоить до возврата | `T&` + `[Out]` |
| `in T` | можно передать значение (создастся временная копия) | только чтение | `T&` + `[In]` + `[IsReadOnly]` (+ `modreq(InAttribute)` в virtual/interface) |
| `ref readonly T` (C# 12) | ожидается переменная (предупреждение для rvalue) | только чтение | как `in`, но `[RequiresLocation]` |
| `scoped` (C# 11) | — | ссылку/ref struct нельзя вернуть или сохранить за пределы метода | `[ScopedRef]` |
| `[UnscopedRef]` | — | разрешает вернуть `ref` на `this`/`out`-параметр | атрибут |

Плюс **ref locals** (`ref var x = ref arr[i];`), **ref returns** (`ref T Find()`), **ref fields** (только в `ref struct`, C# 11).

## 2. Зачем это нужно

- Избежать копирования больших struct (`in`, ref returns).
- Возвращать несколько значений без аллокаций (`out`, `TryParse` pattern).
- Мутировать элемент коллекции «на месте»: `ref CollectionsMarshal.GetValueRefOrAddDefault(dict, key, out _)++` — одна операция хеширования вместо двух.
- Безопасно работать со `stackalloc`/span-параметрами: `scoped` говорит компилятору, что метод не сохранит переданный span.

## 3. Как работает под капотом

**Передача.** В машинном коде `ref`/`in`/`out` — указатель в регистре (`rdi`/`rcx`…). Если аргумент — локал, JIT вынужден положить его в память (stack slot) и взять адрес — локал становится **address-exposed**: его нельзя enregister, physical promotion struct отключается, каждое чтение — загрузка из памяти. Поэтому `ref` к маленькому `int` в hot loop может быть *медленнее* передачи по значению. Инлайнинг часто снимает эту проблему.

**`in` и defensive copy.** Вызов не-`readonly` члена на `in`-параметре не-`readonly` struct → компилятор копирует значение во временную переменную (иначе метод мог бы изменить «readonly» данные). Итог: `in` без `readonly struct` может давать **две** копии вместо одной. Правило: `in` только с `readonly struct`/`readonly`-членами.

**`in` с rvalue.** `M(in 42)`/`M(new Big())` — компилятор создаёт скрытый локал и передаёт его адрес. Поэтому C# 12 добавил `ref readonly` — сигнатура, которая явно требует переменную.

**GC.** Byref-параметры и ref locals репортятся GC как interior pointers (могут указывать в середину массива/объекта); при compact обновляются. Это работает только на стеке — отсюда невозможность ref-полей вне `ref struct`.

**Ref safety (escape rules).** У каждого ref-выражения два контекста: *ref-safe-context* (куда можно вернуть ссылку) и для ref struct — *safe-context* (куда можно скопировать значение). Правила C# 11:
- параметры `ref`/`in` — ref-safe-context = *caller-context* (можно вернуть `ref` на них);
- `out`-параметры и `this` в struct — **неявно `scoped`** (нельзя вернуть ссылку на них без `[UnscopedRef]`);
- `scoped Span<T> s` — значение нельзя вернуть или сохранить в поле `ref struct`, переданного извне → можно безопасно передать `stackalloc`.
Компилятор проверяет это статически; runtime ничего не проверяет — обход через `Unsafe.AsRef` даёт висячий указатель.

## 4. История и сравнение платформ

- **C# 1–6**: только `ref`/`out` параметры. **C# 7.0** — ref locals/returns. **C# 7.2** — `in`, `readonly struct`, `ref readonly` returns. **C# 7.3** — ref reassignment. **C# 11** — ref fields, `scoped`, `[UnscopedRef]`, `out`/`this` неявно scoped (breaking change для части кода!). **C# 12** — `ref readonly` параметры. **C# 13** — ref locals в async/iterator (не через await).
- **.NET 11 / C# 15** — изменений в ref safety нет; memory-safety preview переопределяет `unsafe` вокруг указателей, а не byrefs ⚠️.
- C++: `T&`/`const T&` без проверки lifetime; Rust: `&mut T`/`&T` + lifetimes — `scoped` по сути «анонимный короткий lifetime».

## 5. Пример C# / IL

```csharp
public readonly struct Matrix4 { public readonly double M11, M12, /* ... */ M44; } // 128 байт

static double Trace(in Matrix4 m) => m.M11 + m.M44;              // без копии 128 байт

static bool TryParsePoint(ReadOnlySpan<char> s, out int x, out int y)
{
    int comma = s.IndexOf(',');
    x = y = 0;
    return comma > 0 && int.TryParse(s[..comma], out x) && int.TryParse(s[(comma + 1)..], out y);
}

static void Count(Dictionary<string, int> counts, string word)
{
    ref int slot = ref CollectionsMarshal.GetValueRefOrAddDefault(counts, word, out _);
    slot++;                                                        // один lookup
}

static int SumFirst(scoped ReadOnlySpan<int> data) => data.IsEmpty ? 0 : data[0];

static int UseStack()
{
    Span<int> buf = stackalloc int[4] { 1, 2, 3, 4 };
    return SumFirst(buf);   // ОК: scoped гарантирует, что buf не убежит
}

ref struct Holder { public ref int Value; }                       // ref field (C# 11)
```

IL сигнатур: `Trace(valuetype Matrix4& m)` + `.param [1] .custom IsReadOnlyAttribute` + `[in]`; `TryParsePoint(..., [out] int32& x, [out] int32& y)`; `SumFirst(valuetype ReadOnlySpan`1<int32> data)` + `ScopedRefAttribute`. Тело `slot++`: `ldloc.0; dup; ldind.i4; ldc.i4.1; add; stind.i4`.

## 6. Схема

```mermaid
flowchart LR
    subgraph Caller["Caller frame"]
        V["локал Matrix4 (address-exposed)"]
        SB["stackalloc buf"]
    end
    subgraph Callee["Callee frame"]
        P1["in Matrix4& m"]
        P2["scoped ReadOnlySpan data"]
    end
    V -- "адрес (T&)" --> P1
    SB -- "ref + length" --> P2
    P2 -. "return / store в heap запрещено компилятором" .-x X["за пределы метода"]
```

## 7. Частые ошибки

- `in` для маленьких struct (`int`, `Guid`, 16-байтных) — дороже, чем по значению: указатель + address exposure.
- `in` для не-readonly struct → скрытые defensive copies.
- Переход на C# 11: методы struct, возвращающие `ref this` или ref на `out`-параметр, перестают компилироваться — нужен `[UnscopedRef]`.
- `ref` к элементу `List<T>` через `CollectionsMarshal.AsSpan(list)` и затем `list.Add(...)` → буфер перевыделился, ссылка указывает на старый массив (тихая потеря записи).
- `GetValueRefOrAddDefault` + модификация словаря до использования ссылки — тот же эффект.

## 8. Применение в проектах

- **ASP.NET Core:** `Utf8JsonReader` всегда передаётся `ref` в `JsonConverter<T>.Read(ref Utf8JsonReader …)` — иначе копия ref struct, и позиция не сдвинется у вызывающего. `TryParse(ReadOnlySpan<char>, out T)` в кастомных model binders / `IParsable<T>` для Minimal API.
- **Микросервисы:** агрегации в памяти (счётчики по ключу в consumer'е, rate limiter in-memory) через `GetValueRefOrAddDefault` — минус один хеш на событие.
- **Umbraco:** в обычном коде — `out` в `TryGetValue`/`TryParse`; `in`/`scoped` — в кастомных высоконагруженных компонентах (поиск, импорт).

## 9. Практическое задание

1. BenchmarkDotNet: передача struct 8/32/128 байт по значению vs `in` (readonly и non-readonly). `[DisassemblyDiagnoser]` — найти копирование и defensive copy.
2. `Dictionary<string,int>` счётчик слов: `TryGetValue + []=` vs `GetValueRefOrAddDefault` на 1 млн слов.
3. SharpLab: напиши struct-метод `public ref int GetRef() => ref _field;` — ошибка CS8170; добавь `[UnscopedRef]`.
4. `DOTNET_JitDisasm` для метода с `ref int` локалом в цикле — увидеть загрузку из `[rsp+..]` на каждой итерации vs вариант без ref.
5. Воспроизведи баг `CollectionsMarshal.AsSpan(list)` + `Add`.

## 10. Senior/Lead вопросы

- Почему `ref`, `in`, `out` неразличимы для JIT и чем они отличаются в метаданных?
- Что такое address-exposed локал и как это влияет на оптимизации?
- Зачем C# 11 сделал `out` и `this` неявно `scoped`?
- Когда добавление `scoped` к параметру публичного API — breaking change, а когда нет?

## 11. Официальные источники

- [Method parameters — ref, in, out, ref readonly](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/keywords/method-parameters)
- [Reference variables and scoped](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/statements/declarations#reference-variables)
- [Low-level struct improvements (C# 11 spec)](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/proposals/csharp-11.0/low-level-struct-improvements)
- [CollectionsMarshal.GetValueRefOrAddDefault](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.collectionsmarshal.getvaluereforadddefault)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/ref-struct|ref struct]] · [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Мета-курс, урок 1 (правила компилятора на практике)]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю все модификаторы через `T&` и метаданные.
- [ ] Знаю, когда `in` медленнее и почему.
- [ ] Понимаю ref-safe-context / safe-context и `scoped`.
- [ ] Применил `GetValueRefOrAddDefault` и знаю его ловушку.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
