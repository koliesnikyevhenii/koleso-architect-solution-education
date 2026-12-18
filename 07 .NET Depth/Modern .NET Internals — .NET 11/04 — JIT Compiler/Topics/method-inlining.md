---
title: "Method Inlining"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Method Inlining

> [!summary] Коротко
> Inlining — подстановка тела вызываемого метода в вызывающий. Это **главная «оптимизация-разблокировщик»** JIT: после неё работают constant folding, CSE, bounds check elimination, escape analysis, devirtualization. RyuJIT решает для каждого call site по эвристике (размер IL, «наблюдения» над IL, профиль PGO, бюджет времени JIT); `[MethodImpl(AggressiveInlining)]` и `NoInlining` — подсказки, не гарантии (кроме NoInlining). Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт:** C# и ECMA-335 не гарантируют inlining. Гарантировано только: `MethodImplOptions.NoInlining` — не инлайнить; поведение программы не меняется (кроме stack traces, `GetCallingAssembly`, `StackFrame`-based кода).

**Implementation:** `fgInline` после importer; для каждого `GT_CALL`-кандидата создаётся `InlineInfo`, IL callee прогоняется через **observer**, `InlinePolicy` (`DefaultPolicy` → `ExtendedDefaultPolicy` с .NET 7) принимает решение: `ALWAYS_INLINE` (IL ≤ 16 байт), `CANDIDATE` (оценка выгоды vs размера), `NEVER` (запрет). Результат решения кэшируется (раньше — пометкой `NoInlining` на методе; с .NET 10 неуспех по profitability больше не помечается навсегда).

## 2. Зачем это нужно

- Убирает стоимость вызова (≈1–5 ns: сохранение регистров по ABI, `call/ret`, prolog/epilog).
- **Главное — раскрывает контекст:** аргумент-константа становится константой внутри тела, `span.Length` известен, объект не «уходит» в вызов → может быть stack-allocated, интерфейсный вызов на известном типе → devirtualization.
- Без инлайнинга `Span<T>` indexer, `List<T>.Count`, `string.Length`, свойства-обёртки были бы катастрофически дороги — весь современный high-perf C# стоит на агрессивном inlining мелких методов.

## 3. Как работает под капотом

**Порог размера:** IL ≤ 16 байт → почти всегда инлайнится; до ~100 байт IL (`DEFAULT_MAX_INLINE_SIZE`) — по оценке выгоды; больше — только с `AggressiveInlining` (лимит выше, ⚠️ ~ сотни байт) или при горячем PGO-профиле caller'а (.NET 10 увеличил толерантность).

**Наблюдения (`InlineObservation`):** константные аргументы, использование аргумента в условиях (`arg feeds test`), наличие `throw` (метод с throw считается холодным — поэтому паттерн **ThrowHelper**), циклы (штраф), локалы-структуры, `ldsfld`, вызовы внутри.

**Бюджет:** у корневого метода есть бюджет времени JIT (оценка через размер IL); при его исчерпании инлайнинг прекращается — гигантские методы получают меньше инлайнов. Глубина ≤ ~20 ⚠️.

**Запреты (исторически; список сокращается):**
- virtual/interface вызов без девиртуализации;
- `NoInlining`, рекурсия, `localloc` (`stackalloc` с переменной длиной) ⚠️, `[MethodImpl(Synchronized)]`;
- **EH:** до .NET 10 любые `try` в callee запрещали inlining; **.NET 10** разрешил методы с `try/finally` (значит, `using`/`lock` больше не убивают inlining в ряде случаев); `try/catch` ⚠️ проверь в своей версии;
- R2R/crossgen2: inlining через границу **version bubble** запрещён (кроме нескольких разрешённых случаев с .NET 8 cross-module inlining ⚠️), т.к. код другой сборки может измениться при обновлении NuGet;
- shared generic с runtime lookup — разрешено в последних версиях, но дороже.

**.NET 10 / 11 нюансы:** инлайнинг методов, ставших девиртуализуемыми *после* предыдущего inlining (late devirtualization); уточнение типа return-temp'а после inlining → дальнейшая devirtualization; в .NET 11 — снятие ограничений на inlining runtime-async методов в crossgen2 и folding `string.Equals`/`SequenceEqual` констант после inlining.

## 4. История и сравнение платформ

- **.NET Framework JIT64/JIT32:** консервативная политика; методы со `struct`-параметрами и `throw` почти не инлайнились; `AggressiveInlining` появился в .NET 4.5.
- **.NET Core 2–3:** RyuJIT учится инлайнить с struct args; Span<T> становится zero-cost благодаря этому.
- **.NET 5–6:** лучшее inlining generic-кода, PGO-информированные решения (6, opt-in).
- **.NET 7:** `ExtendedDefaultPolicy` — больше наблюдений, учёт PGO.
- **.NET 8:** PGO по умолчанию → горячие call sites инлайнятся охотнее; cross-module inlining для R2R ⚠️.
- **.NET 10:** inlining методов с `try/finally`; profile-aware бюджет; инлайнер поощряет методы, возвращающие маленькие фиксированные массивы (для stack allocation).
- **.NET 11:** inlining runtime-async методов в crossgen2/composite R2R (await-less fast path); constant folding строковых сравнений после inlining.
- **Native AOT:** тот же JIT, inlining через сборки разрешён (вся программа — один «bubble»), но без PGO.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

static int Sum(ReadOnlySpan<int> s) { int t = 0; for (int i = 0; i < s.Length; i++) t += Clamp(s[i], 0, 100); return t; }

static int Clamp(int v, int min, int max)        // IL ~ 14 байт → ALWAYS_INLINE
    => v < min ? min : v > max ? max : v;

static void Validate(int v)
{
    if (v < 0) ThrowHelper.Negative(v);          // холодный вызов вынесен — Validate остаётся маленьким
}

static class ThrowHelper
{
    [DoesNotReturn, MethodImpl(MethodImplOptions.NoInlining)]
    public static void Negative(int v) => throw new ArgumentOutOfRangeException(nameof(v), v, null);
}
```

```bash
DOTNET_JitDisasm="Sum" DOTNET_JitStdOutFile=sum.asm dotnet run -c Release
```

В заголовке листинга .NET 8+ есть строка вида `; 1 inlinees with PGO data; 2 single block inlinees; 0 inlinees without PGO data` — это быстрый способ увидеть, сколько инлайнов произошло. В теле Tier1 не будет `call ...Clamp`, вместо него `cmp/cmovl/cmovg` (если JIT сделал if-conversion) или пара ветвлений.

Подробная причина отказа: ETW-события `MethodJitInliningFailed` (`FailReason`, например `"too many il bytes"`, `"has exception handling"`, `"target not direct"`) — `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x1000:5` (JitTracing keyword).

## 6. Схема

```mermaid
flowchart TD
    CS["Call site в caller"] --> D{"Direct call? (после devirt)"}
    D -- нет --> NO["Не инлайнить: callvirt / stub"]
    D -- да --> F{"NoInlining / рекурсия / вне version bubble?"}
    F -- да --> NO
    F -- нет --> S{"IL ≤ 16 байт?"}
    S -- да --> YES["ALWAYS_INLINE"]
    S -- нет --> O["Observer: const args, throw, loops, PGO weight"]
    O --> B{"Выгода > стоимость и бюджет JIT не исчерпан?"}
    B -- да --> YES
    B -- нет --> NO
    YES --> U["Импорт тела → const folding, CSE, BCE, escape analysis, devirt"]
```

## 7. Частые ошибки

- **`AggressiveInlining` на всё подряд.** Раздувает caller, съедает бюджет, ломает I-cache; может *запретить* инлайнинг других, более важных вызовов. Ставить только на маленькие горячие методы после замера.
- Большой метод с `throw new ...(string interpolation)` внутри → не инлайнится. Решение — ThrowHelper / `ArgumentOutOfRangeException.ThrowIfNegative` (.NET 8).
- Надеяться на inlining через интерфейс, когда в процессе несколько реализаций и нет PGO (Native AOT).
- Полагаться на `StackTrace`/`GetCallingAssembly`/`[CallerMemberName]`-подобное поведение через стек — inlining удаляет кадры (используй `NoInlining` там, где кадр нужен).
- В библиотеке, поставляемой как R2R, считать, что вызовы в чужие NuGet-пакеты будут заинлайнены — до Tier1 нет.

## 8. Применение в проектах

- **ASP.NET Core:** middleware-цепочка и DI — набор делегатов и интерфейсов; inlining происходит после GDV (PGO). Свои горячие helpers (парсинг заголовков, маппинг DTO) держи маленькими и без `try/catch` в теле.
- **Микросервисы:** библиотеки общего кода (shared kernel NuGet) в R2R-сервисе не инлайнятся до Tier1 — не делай критичные к latency мелкие методы `virtual` в shared-библиотеках без нужды.
- **Umbraco:** `IPublishedContent.Value<T>()` — generic + интерфейсы + converters; не ждать инлайнинга, кэшировать значения в view model.
- Практика по стоимости вызовов делегатов/рефлексии vs inlined — [[Метапрограммирование и Zero-Allocation в .NET — курс/06 — Reflection vs Compiled Delegates|Метапрограммирование 06]].

> [!tip] Архитектору
> Inlining — причина, по которой маленькие методы, value objects и `Span`-API «бесплатны». Хороший дизайн (мелкие методы, `sealed`, явные типы) совпадает с тем, что JIT лучше всего оптимизирует; `virtual`-всё и гигантские методы — нет.

## 9. Практическое задание

1. Сними asm `Sum` и найди строку с числом inlinees.
2. Добавь в `Clamp` `if (min > max) throw new ArgumentException($"{min}>{max}");` → проверь, инлайнится ли теперь; перенеси throw в ThrowHelper → снова проверь.
3. Оберни тело маленького метода в `try { } finally { }` и сравни .NET 9 vs .NET 11 (`dotnet run -f net9.0` с multi-target): ожидаемо в .NET 10+ inline проходит ⚠️ не для всех форм.
4. Собери события `MethodJitInliningFailed` через dotnet-trace на ASP.NET Core приложении, открой в PerfView (Events view) и выпиши топ-5 причин отказа.
5. BenchmarkDotNet: `Clamp` c `NoInlining` vs default на массиве 10k.

## 10. Senior/Lead вопросы

- Почему inlining называют «enabling optimization»? Приведи 3 оптимизации, которые без него не сработают.
- Почему R2R не может инлайнить через границу version bubble?
- Когда `AggressiveInlining` делает хуже?
- Что изменилось для `using`/`lock` в .NET 10 с точки зрения inlining?

## 11. Официальные источники

- [Inlining heuristics (JIT docs)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/inlining-plans.md) ⚠️ путь
- [What's new in .NET 10 runtime — Inlining improvements](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#inlining-improvements)
- [What's new in .NET 11 runtime](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [MethodImplOptions](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.compilerservices.methodimploptions)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [[02 — Memory Management/Topics/span-t|Span<T>]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser|DisassemblyDiagnoser]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Знаю пороги 16 / ~100 байт IL и основные блокеры.
- [ ] Получил причины отказа через ETW `MethodJitInliningFailed`.
- [ ] Применил ThrowHelper и увидел эффект в asm.
- [ ] Могу объяснить, почему inlining важнее, чем экономия `call`.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
