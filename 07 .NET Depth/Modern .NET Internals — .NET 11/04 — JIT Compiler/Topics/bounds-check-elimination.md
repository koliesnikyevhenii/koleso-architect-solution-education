---
title: "Bounds Check Elimination"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Bounds Check Elimination

> [!summary] Коротко
> Каждый доступ `array[i]` / `span[i]` / `string[i]` по контракту CLI проверяет `(uint)i < (uint)length` и бросает `IndexOutOfRangeException`. JIT удаляет проверку, когда **доказал** её истинность через assertion propagation, value numbering и range analysis (`optRangeCheck`). Канонический `for (i = 0; i < a.Length; i++) a[i]` — без проверки; многие «умные» формы — с проверкой. .NET 11 добавил устранение для `i + cns < len`, `values[^1]` и после `!span.IsEmpty`. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт (ECMA-335 `ldelem`/`stelem`):** доступ вне границ → `IndexOutOfRangeException`. Это гарантия **memory safety** — её нельзя убрать «флагом компилятора» (в отличие от C++). JIT может удалить проверку только если доказал, что она никогда не сработает.

**В IR:** `GT_BOUNDS_CHECK(index, length)` → при неудаче jump на общий **throw block** (`CORINFO_HELP_RNGCHKFAIL`) в конце метода. В asm x64 это выглядит как:

```asm
cmp   ecx, dword ptr [rdx+08h]   ; index vs array.Length
jae   G_M_RNGCHKFAIL             ; unsigned compare: ловит и отрицательный index
mov   eax, dword ptr [rdx+rcx*4+10h]
```

## 2. Зачем это нужно

- Сама проверка дешёвая (cmp+jae, хорошо предсказывается, ~0.3–1 такт), **но**: блокирует векторизацию и unrolling, мешает LICM и loop cloning, увеличивает код в горячих циклах, добавляет зависимость по загрузке `Length`.
- В tight loops (парсинг, хэширование, математика) BCE даёт 10–40% разницы; в бизнес-коде — незаметна.
- Понимание BCE объясняет, почему `Span<T>` + `for` по `span.Length` — идиома high-perf C#.

## 3. Как работает под капотом

1. **Assertions.** Условия ветвлений и прошлые проверки порождают утверждения: `i < a.Length` в заголовке цикла, `i >= 0` из инициализации. **Assertion propagation** (global, по VN) переносит их в блоки, где они истинны.
2. **Value numbering** позволяет понять, что `a.Length` в условии и в проверке — одно значение (если `a` не переприсваивается; поэтому для полей класса JIT часто копирует в local — сам или ты должен это сделать).
3. **Range check phase (`rangecheck.cpp`)**: для индекса вычисляется диапазон (`[0, a.Length-1]`) через анализ монотонности индуктивной переменной; если диапазон внутри `[0, len)` — проверка удаляется.
4. **Loop cloning**: если доказать нельзя (`for (i = start; i < end; i++) a[i]`), JIT может клонировать цикл: fast-вариант без проверок под условием `start >= 0 && end <= a.Length`, иначе slow-вариант с проверками.
5. **Константы:** `a[0]` после `if (a.Length > 0)` / `a.Length >= 3` и `a[2]` — удаляется; повторные проверки одного индекса — CSE.
6. **Трюк «hoisted check»:** `_ = a[n - 1];` перед циклом (или `if ((uint)n > (uint)a.Length) throw`) даёт JIT assertion `n <= a.Length` → проверки в цикле до `n` исчезают.

**.NET 11 (What's new):** устранение для `i + cns < len` (типично при обработке пар/окон `a[i]`, `a[i+1]`), больше случаев для `values[^1]`, использование assertion `length != 0` из `!span.IsEmpty` для `span[0]`, удаление избыточных `checked`-контекстов (тот же механизм range analysis).

## 4. История и сравнение платформ

- **.NET Framework JIT64:** базовые случаи `for (i < a.Length)`; ничего для `Span` (его не было).
- **.NET Core 2.1:** `Span<T>` — JIT обучен его intrinsic indexer'у и `Length` как массиву.
- **.NET Core 3.0–5:** улучшения для `string`, `(uint)i < (uint)len` паттерна, constant index.
- **.NET 7:** loop cloning для большего числа форм, BCE для `Span` slicing ⚠️.
- **.NET 8:** улучшения для «i < span.Length-1» и в обратных циклах ⚠️.
- **.NET 9:** loop opts (IV widening, downward counting) косвенно помогают BCE.
- **.NET 11:** `i + cns < len`, `[^1]`, empty-span guard, redundant checked context removal.
- **Java HotSpot** — схожий range check elimination + loop predication; **C/C++** проверок нет вовсе; **Rust** — как .NET, удаляет по доказательству (LLVM).

## 5. Пример C# / IL

```csharp
static int SumGood(int[] a)          // проверка удалена
{
    int s = 0;
    for (int i = 0; i < a.Length; i++) s += a[i];
    return s;
}

static int SumBad(int[] a, int n)    // n неизвестно → проверка в цикле (или loop cloning)
{
    int s = 0;
    for (int i = 0; i < n; i++) s += a[i];
    return s;
}

static int SumHoisted(int[] a, int n)
{
    if ((uint)n > (uint)a.Length) throw new ArgumentOutOfRangeException(nameof(n));
    ReadOnlySpan<int> span = a.AsSpan(0, n);   // проверка один раз
    int s = 0;
    for (int i = 0; i < span.Length; i++) s += span[i];
    return s;
}

static int Pairs(ReadOnlySpan<int> v)  // .NET 11: i + 1 < v.Length → обе проверки удалены
{
    int s = 0;
    for (int i = 0; i + 1 < v.Length; i++) s += v[i] * v[i + 1];
    return s;
}
```

IL для `a[i]`: `ldarg.0; ldloc.1; ldelem.i4` — проверки в IL нет, её вставляет JIT.

```bash
DOTNET_JitDisasm="SumGood SumBad SumHoisted Pairs" DOTNET_JitStdOutFile=bce.asm dotnet run -c Release
grep -c RNGCHKFAIL bce.asm
```

Ищи `CORINFO_HELP_RNGCHKFAIL` и `cmp ... jae` внутри цикла. Для `SumBad` возможны **два** цикла (cloning).

## 6. Схема

```mermaid
flowchart LR
    IL["ldelem / span indexer"] --> BC["GT_BOUNDS_CHECK(idx, len)"]
    BC --> VN["Value numbering: len одинаковый?"]
    VN --> AP["Assertion prop: i < len, i >= 0"]
    AP --> RC["Range check: диапазон IV ⊂ [0,len)?"]
    RC -- да --> DEL["Удалить проверку"]
    RC -- нет --> CL{"Loop cloning возможен?"}
    CL -- да --> FAST["fast loop без проверок + slow loop"]
    CL -- нет --> KEEP["cmp + jae → RNGCHKFAIL"]
```

## 7. Частые ошибки

- Итерация по **полю** класса (`for (...; i < _items.Length; ...) _items[i]`): JIT не уверен, что поле не изменится (другой поток, вызов внутри цикла) → копируй в local / span.
- `for (int i = 0; i < count; i++) list[i]` для `List<T>` — внутри `List` своя проверка `(uint)index >= (uint)_size` + проверка массива; используй `CollectionsMarshal.AsSpan(list)` в горячем коде (осторожно: нельзя менять список во время итерации).
- Обратный цикл `for (i = a.Length - 1; i >= 0; i--)` — исторически хуже распознавался ⚠️ (улучшено в .NET 8+), проверь asm.
- `unsafe`/`Unsafe.Add` «чтобы убрать проверки» — теряешь memory safety ради 1 инструкции, которую JIT часто убрал бы сам. Сначала asm, потом решение.
- Мерить BCE в Debug — там нет оптимизаций.

## 8. Применение в проектах

- **ASP.NET Core:** custom парсинг заголовков/токенов, base64/hex, хэширование ключей кэша — работай со `ReadOnlySpan<byte>` и каноническими циклами. Практика zero-allocation парсинга — [[Метапрограммирование и Zero-Allocation в .NET — курс/03 — Zero-allocation parsing|Метапрограммирование 03 — Zero-allocation parsing]].
- **Микросервисы:** сериализация/десериализация (System.Text.Json уже оптимизирован), сжатие, CSV-импорт — см. [[High-Performance Data Processing в .NET — курс/02 — Память без аллокаций — Span, пулы, строки|HPDP 02]].
- **Umbraco:** редко узкое место; уместно в кастомных импорт-джобах и генерации slug/URL для тысяч узлов.

> [!tip] Архитектору
> BCE — пример того, как .NET сохраняет memory safety почти бесплатно. Аргумент для code review и архитектурных правил: запрещать `unsafe` в прикладном коде, а high-perf писать через `Span<T>` + канонические циклы и проверять asm/бенчмарком.

## 9. Практическое задание

1. Сними asm четырёх методов выше, посчитай `RNGCHKFAIL` и `cmp/jae` в теле цикла.
2. Скомпилируй `Pairs` под `net10.0` и `net11.0` — ожидаемо в .NET 10 одна проверка для `v[i + 1]` остаётся, в .NET 11 — нет.
3. Перепиши `SumGood` через поле класса `_a` и сравни asm.
4. BenchmarkDotNet (`[DisassemblyDiagnoser(maxDepth: 1)]`): `SumBad` vs `SumHoisted` на 10 000 элементов — ожидаемо разница заметна, если JIT не сделал cloning и векторизацию.
5. Запиши, какой из вариантов JIT векторизовал (если ни один — это нормально: автовекторизации в RyuJIT нет, см. [[04 — JIT Compiler/Topics/simd|SIMD]]).

## 10. Senior/Lead вопросы

- Почему проверка использует **unsigned** сравнение?
- Почему JIT хуже удаляет проверки для полей, чем для locals?
- Что такое loop cloning и какую цену он имеет (размер кода)?
- Когда допустим `Unsafe.Add`/`MemoryMarshal.GetReference` вместо индексатора — и как это ревьюить?

## 11. Официальные источники

- [What's new in .NET 11 runtime — Bounds check elimination](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime#jit-improvements)
- [JIT source — rangecheck.cpp, assertionprop.cpp](https://github.com/dotnet/runtime/tree/main/src/coreclr/jit)
- [Performance Improvements in .NET 8 — Bounds checking](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)
- [ECMA-335 ldelem](https://ecma-international.org/publications-and-standards/standards/ecma-335/)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/loop-optimizations|Loop Optimizations]] · [[04 — JIT Compiler/Topics/simd|SIMD]]
- [[02 — Memory Management/Topics/span-t|Span<T>]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/01 — Span и ReadOnlySpan изнутри|Span и ReadOnlySpan изнутри]]
- [[11 — Practical Labs/08--jit-assembly|Lab 08 — JIT Assembly]] · [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Узнаю bounds check в asm x64 и Arm64 (`cmp/b.hs`).
- [ ] Знаю 4 формы, где JIT не может доказать границы, и как их переписать.
- [ ] Сравнил .NET 10 vs .NET 11 на `i + 1 < len`.
- [ ] Могу объяснить, почему `unsafe` ради BCE — обычно плохая сделка.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
