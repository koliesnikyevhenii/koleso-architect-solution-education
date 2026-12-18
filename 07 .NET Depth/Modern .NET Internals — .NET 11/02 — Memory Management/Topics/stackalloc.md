---
title: "stackalloc"
status: not-started
difficulty: advanced
estimated_hours: 0.75
week: 2
tags: [dotnet-internals, memory-management, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# stackalloc

> [!summary] Коротко
> `stackalloc T[n]` выделяет буфер **в текущем stack frame** (IL-инструкция `localloc`): аллокация = сдвиг `rsp`, освобождение — автоматически при возврате из метода, GC не участвует. Безопасная форма — присвоение в `Span<T>`. Цена и риски: обнуление буфера (если нет `[SkipLocalsInit]`), stack probes для больших размеров, **невозможность освободить до выхода из метода** (опасно в циклах) и `StackOverflowException`, который нельзя поймать. Часть темы [[02 — Memory Management/00 — Memory Management]].

> [!tip] Архитектору
> Внедряйте в команде один шаблон: **«маленький — на стеке, большой — из пула»** с жёстким порогом (256–1024 байт) и запретом `stackalloc` от непроверенного внешнего размера. Это правило для code review и анализатора, а не повод переписывать бизнес-код.

## 1. Что это такое

```csharp
Span<byte> buf = stackalloc byte[256];                // safe, C# 7.2+
Span<int> nums = stackalloc[] { 1, 2, 3 };           // с инициализатором
unsafe { byte* p = stackalloc byte[64]; }            // классическая форма с указателем
```

Тип элемента — только **unmanaged** (без ссылок: примитивы, enum, указатели, struct без ссылочных полей). Буфер живёт до возврата из метода, а не до конца блока `{}`.

## 2. Зачем это нужно

- Временные буферы для форматирования/парсинга (`int.TryFormat`, `Utf8Formatter`, хеши, Base64) без heap.
- Небольшие рабочие массивы в алгоритмах (стек индексов, таблица для radix sort).
- Interop: передать указатель на временную структуру/строку в native-функцию.

## 3. Как работает под капотом

**IL.** `stackalloc int[n]` → `ldarg n; conv.u; ldc.i4.4; mul.ovf.un; localloc`. С `Span`: затем `newobj Span<int>::.ctor(void*, int32)`.

**JIT.**
1. Методы с `localloc` получают **frame pointer** (`rbp`-frame), т.к. `rsp` меняется динамически.
2. **Обнуление**: если у метода есть флаг `.locals init` (C# ставит его всегда, если не указан `[SkipLocalsInit]`), JIT обнуляет буфер (`rep stosb`/векторные store'ы). Для 4 KB это заметные наносекунды; `[module: SkipLocalsInit]` (C# 9 / .NET 5, требует `AllowUnsafeBlocks`) убирает обнуление — буфер содержит мусор.
3. **Stack probing**: для размеров ≥ страницы (4 KB) JIT/helper «касается» каждой страницы по порядку, чтобы сработал guard page и ОС закоммитила стек; иначе прыжок через guard page = access violation. Поэтому `stackalloc` 1 МБ — это ещё и 256 касаний памяти.
4. **Константный маленький размер** JIT может превратить в обычный фиксированный слот frame (без динамического `localloc`) ⚠️ зависит от версии; методы с динамическим `localloc` исторически **не инлайнятся** ⚠️ в новых версиях ограничение ослаблено для константных размеров — проверяй disasm.
5. Освобождение — эпилог метода (`mov rsp, rbp`). В цикле каждая итерация сдвигает `rsp` дальше → рост стека до выхода из метода.

**Проверка переполнения.** Runtime перехватывает stack overflow и **завершает процесс** (fail-fast) — catch невозможен. `RuntimeHelpers.TryEnsureSufficientExecutionStack()` позволяет заранее проверить запас (≈ 64/128 KB ⚠️).

## 4. История и сравнение платформ

- **C# 1.0** — `stackalloc` только в `unsafe`, только с указателем.
- **C# 7.2 / .NET Core 2.1** — присвоение в `Span<T>` без `unsafe`.
- **C# 8** — `stackalloc` в nested expressions (`Foo(stackalloc byte[8])`).
- **C# 9 / .NET 5** — `[SkipLocalsInit]`.
- **C# 12 / .NET 8** — collection expressions `Span<int> s = [1, 2, 3];` — компилятор использует `[InlineArray]` на стеке, а не `localloc`.
- **C# 15 (.NET 11) memory-safety preview** — конверсия `stackalloc` в указатель больше **не требует `unsafe`-контекста** (разыменование — требует). Включается `<LangVersion>preview</LangVersion>`.
- **.NET 10** — JIT сам размещает маленькие non-escaping массивы на стеке (escape analysis) — частично снимает нужду в ручном `stackalloc` для фиксированных массивов.
- C: `alloca()`/VLA — те же риски, без проверок границ. Go решает «стек или heap» автоматически, ручного аналога нет.

## 5. Пример C# / IL

```csharp
using System.Buffers;

static string ToHex(ReadOnlySpan<byte> data)
{
    const int StackLimit = 256;
    char[]? rented = null;
    int len = data.Length * 2;
    Span<char> chars = len <= StackLimit
        ? stackalloc char[StackLimit]                      // константный размер — дружелюбнее к JIT
        : (rented = ArrayPool<char>.Shared.Rent(len));
    try
    {
        Convert.TryToHexString(data, chars, out int written); // .NET 9+ API ⚠️ проверь наличие
        return new string(chars[..written]);
    }
    finally
    {
        if (rented is not null) ArrayPool<char>.Shared.Return(rented);
    }
}

// АНТИПАТТЕРН: stackalloc в цикле — стек растёт на каждой итерации
static void Bad(IEnumerable<string> items)
{
    foreach (var s in items)
    {
        Span<char> tmp = stackalloc char[s.Length]; // размер от входа + цикл
        s.AsSpan().CopyTo(tmp);
    }
}
```

`stackalloc char[StackLimit]` с константой (а не `[len]`) — распространённый BCL-приём: фиксированный размер frame, меньше probing, предсказуемый стек.

## 6. Схема

```mermaid
flowchart TB
    subgraph Stack["Thread stack (растёт вниз)"]
        RET["return address / saved rbp"]
        LOC["фиксированные локалы"]
        SA["localloc буфер 256 B (rsp сдвинут)"]
        GUARD["guard page → commit по probing"]
    end
    SA --> Z{"SkipLocalsInit?"}
    Z -- "нет" --> ZERO["обнуление буфера"]
    Z -- "да" --> RAW["мусор в буфере"]
    RET -. "эпилог: mov rsp, rbp → буфер освобождён" .-> SA
```

## 7. Частые ошибки

- Размер из входных данных без верхнего предела (длина строки из запроса, длина файла) → злоумышленник роняет процесс одним запросом.
- `stackalloc` внутри цикла или рекурсии.
- `[SkipLocalsInit]` и чтение до записи → утечка мусора со стека (в т.ч. данных прошлых вызовов) в ответ/лог.
- Вернуть span на `stackalloc` из метода (компилятор не даст; через `Unsafe`/`MemoryMarshal.CreateSpan` — даст и всё сломается).
- `stackalloc` в `async`-методе — нельзя держать через `await` (до C# 13 — вообще нельзя; с C# 13 — только между await'ами).

## 8. Применение в проектах

- **ASP.NET Core:** форматирование ETag/хешей, `Guid.TryFormat` в заголовки, проверка HMAC подписи webhook'ов (`HMACSHA256.HashData(key, body, stackalloc byte[32])`) — без аллокаций на запрос.
- **Микросервисы:** генерация ключей кеша/идемпотентности (`string.Create` + `stackalloc` для промежуточного хеша), парсинг коротких бинарных заголовков сообщений.
- **Umbraco:** генерация slug/URL-сегментов и хешей медиа-файлов в кастомных `IUrlSegmentProvider` — порог 256 символов, длинное — через пул.

## 9. Практическое задание

1. BenchmarkDotNet: `ToHex` для 16/128/4096 байт — вариант `stackalloc` + пул vs `Convert.ToHexString` vs `new char[]`. `[MemoryDiagnoser]`.
2. Добавь `[SkipLocalsInit]` и сравни время для буфера 1024 — увидеть цену обнуления.
3. `DOTNET_JitDisasm="ToHex"` — найди обнуление (`vmovdqu ymmword ptr [rbp-...]` серия или `rep stosd`) и stack probe для большого буфера.
4. Напиши `Bad` и вызови с 10 000 строк по 1000 символов → поймай падение процесса (exit code `0xC00000FD` на Windows / `SIGSEGV`-обработку на Linux) — убедись, что `try/catch` не помогает.

## 10. Senior/Lead вопросы

- Почему буфер `stackalloc` живёт до конца метода, а не блока?
- Что делает stack probing и почему без него `stackalloc` 1 МБ мог бы упасть?
- Чем рискует `[SkipLocalsInit]` с точки зрения безопасности?
- Когда в .NET 10+ ручной `stackalloc` уже не нужен благодаря escape analysis?

## 11. Официальные источники

- [stackalloc expression — C# reference](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/operators/stackalloc)
- [SkipLocalsInitAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.skiplocalsinitattribute)
- [What's new in C# 15 — Memory safety (preview)](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/csharp-15)
- [ECMA-335 — localloc](https://www.ecma-international.org/publications-and-standards/standards/ecma-335/)

## 12. Связанные заметки

- [[02 — Memory Management/00 — Memory Management]]
- [[02 — Memory Management/Topics/stack-vs-heap|Stack vs Heap]] · [[02 — Memory Management/Topics/span-t|Span<T>]] · [[02 — Memory Management/Topics/arraypool-t|ArrayPool<T>]]
- [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP, урок 2 — паттерн stackalloc/пул на практике]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю `localloc`, обнуление и probing.
- [ ] Применяю шаблон «стек до порога, иначе пул».
- [ ] Измерил цену обнуления и `[SkipLocalsInit]`.
- [ ] Знаю изменения C# 7.2 → 12 → 15 preview.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
