---
title: "Exception Handling"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Exception Handling

> [!summary] Коротко
> Исключения в .NET реализованы по **двухпроходной** модели (ECMA-335, как SEH в Windows): **1-й проход** — поиск обработчика (`catch` с подходящим типом или `when`-фильтр, который **выполняется до раскрутки стека**), **2-й проход** — раскрутка с выполнением `finally`/`fault` и переход в `catch`. «Try» почти бесплатен (zero-cost: только таблицы EH-clauses в metadata и unwind info), а **throw** дорогой — порядка микросекунд и больше на каждый кадр стека. С **.NET 9** CoreCLR использует managed-реализацию EH, перенесённую из NativeAOT (в 2–4 раза быстрее throw/catch). Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- **EH clauses** — таблица в теле метода (IL): `try [start, length)`, handler `[start, length)`, вид: `catch <type token>`, `filter` (C# `when`), `finally`, `fault` (выполняется только при исключении — C# его не генерирует напрямую, но использует компилятор в iterators/async ⚠️).
- После JIT clauses превращаются в **native EH info**, привязанную к диапазонам машинного кода, плюс **unwind info** (на x64 Windows — стандартные `RUNTIME_FUNCTION`/`UNWIND_INFO`) и **GC info**.
- Исключение — обычный объект `System.Exception`, бросаемый IL-инструкцией `throw`; `rethrow` (C# `throw;`) сохраняет исходный stack trace.

## 2. Зачем это нужно

- Понимать **реальную цену исключений** и проектировать API без «исключений как управляющего потока» на горячем пути (парсинг, валидация, «not found»).
- Понимать, **почему `when`-фильтр лучше `catch { if … throw; }`**: фильтр выполняется в 1-м проходе, стек не раскручен — в дампе виден исходный кадр, а `throw;` после catch теряет кадры в crash dump.
- Production-симптом: всплеск CPU и p99 при деградации зависимости — каждый failed-запрос бросает 3–5 исключений через глубокие стеки middleware (`dotnet-counters`: `exception-count`).

## 3. Как работает под капотом

**Throw (CoreCLR .NET 9+):**
1. `throw` → JIT helper `IL_Throw` → создаётся/заполняется исключение, захватывается контекст регистров.
2. Управление переходит в **managed** код EH (`System.Runtime.EH.RhThrowEx` в CoreLib, порт из NativeAOT): `StackFrameIterator` идёт по кадрам (см. [[01 — CLR Architecture/Topics/stack-walking|Stack Walking]]).
3. **Pass 1**: для каждого кадра — найти EH clauses, покрывающие текущий IP; для `catch` — проверить тип (`isinst`), для `filter` — **вызвать фильтр** (он исполняется поверх нераскрученного стека). Параллельно набирается stack trace (append кадров в `_stackTrace`).
4. Не нашли — unhandled exception: событие `AppDomain.UnhandledException`, crash (`FailFast`), dump/crash report (в .NET 11 — опционально in-process crash report на Linux/macOS).
5. **Pass 2**: снова от места броска — вызвать все `finally`/`fault` до найденного кадра (funclets), затем передать управление в `catch`-funclet, после него — продолжить в «resume address» (после `try`).

**Funclets**: на x64/Arm64 JIT выносит тела `catch`/`finally`/`filter` в отдельные мини-функции (funclets), использующие фрейм родителя — это упрощает раскрутку.

**Стоимость** складывается из: захвата контекста, обхода **каждого** кадра (декодирование unwind/GC info, поиск в таблицах), построения stack trace (метаданные, иногда — чтение PDB для номеров строк при `ToString()`), выполнения finally, и first-chance-нотификаций (отладчик, ETW/EventPipe `ExceptionThrown_V1`, `AppDomain.FirstChanceException`).

**Async**: исключение в `async`-методе ловится state machine и кладётся в Task (`SetException`); при `await` — повторный throw через `ExceptionDispatchInfo.Throw()`, который **дописывает** stack trace (`--- End of stack trace from previous location ---`).

## 4. История и сравнение платформ

- **.NET Framework / CoreCLR до .NET 8**: EH реализован в C++ поверх Windows SEH (и эмуляции на Unix через `PAL_TRY`, C++ исключения) — медленный, особенно на Linux.
- **.NET 9**: новый managed EH (из NativeAOT) включён по умолчанию; throw/catch в 2–4 раза быстрее (по данным Microsoft). Откат — `DOTNET_LegacyExceptionHandling=1` / `System.Runtime.LegacyExceptionHandling` ⚠️ в .NET 10 старая реализация удалена — сверь.
- **.NET 10–11**: дальнейшие оптимизации ⚠️ (см. Toub «Performance Improvements in .NET 10/11»). Runtime Async в .NET 11 не меняет вид exception stack trace (он и раньше чистился через `ExceptionDispatchInfo`), меняет live stack traces.
- **Java**: похожая модель (таблицы исключений, zero-cost try), но без фильтров; **Go/Rust** — ошибки как значения, без исключений в обычном потоке.

## 5. Пример C# / IL

```csharp
static int ParseOrThrow(string s) => int.Parse(s);         // FormatException на мусоре
static bool TryParse(string s, out int v) => int.TryParse(s, out v);

try { Deep(20); }
catch (InvalidOperationException ex) when (Log(ex))        // фильтр: стек ещё не раскручен
{ }

static bool Log(Exception ex) { Console.WriteLine($"filter sees depth: {new System.Diagnostics.StackTrace().FrameCount}"); return true; }
static void Deep(int n) { try { if (n == 0) throw new InvalidOperationException(); Deep(n - 1); } finally { /* pass 2 */ } }
```

IL метода с `when`:
```
.try { ... leave.s END }
filter { isinst InvalidOperationException; ... call Log; endfilter }
{ pop; leave.s END }   // handler
```

Benchmark-ожидание (x64, .NET 11, ⚠️ меряй сам): `TryParse("abc")` — десятки наносекунд, `try { ParseOrThrow("abc") } catch {}` — порядка единиц микросекунд при мелком стеке и растёт линейно с глубиной. Фильтр печатает глубину ~20+ кадров — стек на момент фильтра не раскручен.

## 6. Схема

```mermaid
sequenceDiagram
    participant T as throw (кадр N)
    participant EH as Managed EH (.NET 9+)
    participant F as Кадры N..k
    participant C as catch в кадре k
    T->>EH: IL_Throw(exception)
    EH->>F: Pass 1: обход кадров, проверка clauses
    F-->>EH: filter/when вызван на живом стеке
    EH->>EH: найден обработчик в кадре k
    EH->>F: Pass 2: вызвать finally/fault N..k+1
    EH->>C: catch-funclet
    C-->>T: продолжение после try в кадре k
```

## 7. Частые ошибки

- `throw ex;` вместо `throw;` — обнуляет stack trace.
- Исключения как управляющий поток («not found», валидация) на горячем пути.
- `catch (Exception)` + логирование + `throw;` на каждом уровне — N записей в лог на одну ошибку и N повторных проходов.
- Побочные эффекты в `when`-фильтрах (они выполняются до finally внутренних кадров — порядок неочевиден).
- Ожидать, что `finally` выполнится при `StackOverflowException`, `Environment.FailFast` или kill процесса.
- Ловить `OperationCanceledException` как ошибку и отправлять в error-лог.

## 8. Применение в проектах

- **ASP.NET Core:** `IExceptionHandler` (.NET 8+) + `ProblemDetails` — одно место преобразования исключений в ответ; бизнес-ошибки — через `Result`/`TypedResults`, а не throw. Метрика `exception-count` и событие `Microsoft-Windows-DotNETRuntime/Exception` — в дашборд.
- **Микросервисы:** при отказе зависимости Polly/HttpClient бросают исключения на каждый вызов; при retry-шторме цена исключений становится заметной — используй circuit breaker и `Outcome` без throw в Polly v8.
- **Umbraco:** исключения в property value converters/рендеринге partials ловит Umbraco и логирует; при массовой ошибке на листинге (тысячи узлов) CPU уходит в throw/catch — смотри `exception-count` и Serilog-логи.
- Связанная заметка из vault: [[Стоимость исключений в коде]].

> [!tip] Архитектору
> Зафиксируй в guidelines: исключения — для исключительных ситуаций и нарушений контракта; ожидаемые ошибки — через результат. Метрика `exception-count` в RPS-масштабе — ранний сигнал деградации.

## 9. Практическое задание

1. BenchmarkDotNet: `TryParse` vs `try/catch ParseOrThrow` на глубине стека 1, 10, 50 (рекурсивная обёртка); `[SimpleJob(RuntimeMoniker.Net80)]` vs `net11.0` — увидишь эффект нового EH.
2. Запусти пример с фильтром; затем замени `when` на `catch { if (!Log(ex)) throw; }` и сравни глубину стека.
3. `dotnet-counters monitor -n App --counters System.Runtime[exception-count]` под нагрузкой (`bombardier`/`k6`) на endpoint, который бросает исключение.
4. `dotnet-trace collect -p <pid> --providers Microsoft-Windows-DotNETRuntime:0x8000:4` (Exception keyword ⚠️ проверь маску) → PerfView → Events `Exception/Start`.

## 10. Senior/Lead вопросы

- Почему try почти бесплатен, а throw дорогой?
- Чем фильтр исключения отличается от catch + rethrow для диагностики?
- Что изменилось в .NET 9 в реализации EH и почему это ускорило Linux-сервисы?
- Как бы ты построил обработку ошибок в API-слое, чтобы не платить за исключения на ожидаемых ошибках?

## 11. Официальные источники

- [BOTR — Exceptions](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/exceptions.md)
- [ECMA-335, Partition I §12.4.2 — Exception handling](https://ecma-international.org/publications-and-standards/standards/ecma-335/)
- [What's new in .NET 9 runtime — exception handling](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-9/runtime)
- [Best practices for exceptions](https://learn.microsoft.com/en-us/dotnet/standard/exceptions/best-practices-for-exceptions)
- [Handle errors in ASP.NET Core](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/error-handling)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/stack-walking|Stack Walking]]
- [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]]
- [[Стоимость исключений в коде]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
