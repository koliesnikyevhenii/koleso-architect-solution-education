---
title: "Stack Walking"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Stack Walking

> [!summary] Коротко
> Stack walking — способность runtime пройти по кадрам стека потока: от текущего IP к вызывающим, отличая managed-кадры (JIT/R2R-код с GC info и unwind info) от native и от переходных кадров (`Frame`-объекты на границах managed↔native). На нём держатся **GC** (поиск корней-ссылок в кадрах), **исключения** (два прохода), **`StackTrace`/`Environment.StackTrace`**, **security-проверки** в прошлом, **профайлеры и отладчики**, `dotnet-stack`, а в .NET 11 — живые стеки Runtime Async. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- **Кадр (frame)** managed-метода описывается: адресом возврата, значением SP/FP, и метаданными JIT — **unwind info** (как восстановить регистры вызывающего) и **GC info** (в каких регистрах/слотах стека в данной точке живые ссылки).
- **Explicit `Frame`s** (C++ объекты runtime, связанные в список от `Thread::m_pFrame`): `InlinedCallFrame` (P/Invoke), `HelperMethodFrame` (вызовы runtime helper'ов), `TransitionFrame`, `FuncEvalFrame`, `ResumableFrame`… Они позволяют пройти через участки, где нет managed unwind info.
- **`StackFrameIterator`** (VM) объединяет оба механизма: виртуально раскручивает managed-кадры по unwind info, а на границах перескакивает через explicit frames.
- Managed API: `System.Diagnostics.StackTrace`, `StackFrame`, `Exception.StackTrace`, `[CallerMemberName]` (последний — compile time, стек не трогает).

## 2. Зачем это нужно

- **GC**: чтобы найти корни, GC приостанавливает потоки (в safe points) и для каждого обходит стек, перечисляя живые ссылки по GC info — **это часть цены GC-паузы**, растущая с глубиной стеков и числом потоков.
- **Исключения**: оба прохода — stack walk.
- **Диагностика**: `dotnet-stack report -p <pid>`, `clrstack`/`clrstack -all` в SOS, sampling-профайлеры (EventPipe `SampleProfiler` делает стек-снимки потоков с частотой ~1 мс ⚠️).
- Production-симптом: долгие GC suspend при тысячах потоков (thread-per-request legacy, `Task.Run` + блокировки); дорогое логирование с `new StackTrace(true)` в hot path.

## 3. Как работает под капотом

1. **Начальный контекст**: для текущего потока — из текущих регистров; для приостановленного — из контекста, сохранённого при suspend (поток остановлен в **safe point**: в fully-interruptible коде — на любой инструкции, в partially-interruptible — только в точках вызовов; при необходимости runtime ставит **return address hijack**, чтобы поймать поток на выходе из метода).
2. **Поиск метода по IP**: `ExecutionManager::FindCodeRange` → **code header** (через «nibble map» в code heap JIT'а или R2R-таблицы) → `MethodDesc`, начало метода, GC info, EH info.
3. **Virtual unwind**: по unwind info вычислить SP/IP вызывающего (на x64 Windows используется формат ОС; на Unix — собственная реализация CoreCLR по похожим данным ⚠️).
4. **Explicit frame**: если IP указывает в native код runtime — взять следующий `Frame` из цепочки потока и продолжить от сохранённого им контекста.
5. **Funclets** (catch/finally): итератор понимает, что funclet и «родитель» — один логический кадр.
6. **Inlining**: заинлайненный метод **не имеет кадра** — в stack trace его нет (если только не включены отладочные данные о инлайнинге ⚠️). Поэтому trace Release-сборки «пропускает» методы.
7. **Stack trace для исключений** строится во время 1-го прохода: сохраняются пары (IP, MethodDesc); символизация (имена, строки из PDB) — **лениво**, при `ex.StackTrace`/`ToString()`. Поэтому `ToString()` исключения дорогой.

**Async**: у compiler-generated async «логического» стека нет — после первого `await` реальный стек начинается с ThreadPool `MoveNext`. Отладчик/`dotnet-dump` реконструируют async-цепочки по state machine-объектам в heap (`dumpasync`). В **.NET 11 Runtime Async** (opt-in `<Features>runtime-async=on</Features>`; библиотеки runtime уже собраны так) live stack trace показывает реальную цепочку async-методов: 5 кадров вместо 13 в примере из release notes.

## 4. История и сравнение платформ

- **.NET Framework**: stack walk для CAS (Code Access Security) — каждая demand-проверка шла по стеку; это одна из причин отказа от CAS в .NET Core.
- **.NET Core 3.0+**: `EventPipe` + `dotnet-trace`/`dotnet-stack` — кроссплатформенные стек-снимки.
- **.NET 9**: managed EH использует новый managed `StackFrameIterator`-интерфейс ⚠️.
- **.NET 11**: live stack traces Runtime Async; async profiler инструментирует и runtime-async, и state-machine методы с единой моделью событий; `Assembly.GetCallingAssembly()` работает в NativeAOT при наличии stack trace data; in-process crash report (Linux/macOS: `DOTNET_EnableCrashReport=1`) пишет managed stack trace перед падением.
- **NativeAOT**: stack trace data можно урезать (`StackTraceSupport=false`) ради размера — тогда стеки без имён методов.

## 5. Пример C# / IL

```csharp
using System.Diagnostics;
using System.Runtime.CompilerServices;

A();

[MethodImpl(MethodImplOptions.NoInlining)] static void A() => B();
static void B() => C();                                   // может быть заинлайнен в A
[MethodImpl(MethodImplOptions.NoInlining)] static void C()
{
    var st = new StackTrace(fNeedFileInfo: false);
    foreach (var f in st.GetFrames())
        Console.WriteLine($"{f.GetMethod()?.DeclaringType?.Name}.{f.GetMethod()?.Name} il:{f.GetILOffset()}");
    Console.WriteLine(Environment.StackTrace.Length);
    Console.ReadLine(); // dotnet-stack report -p <pid>
}
```

Ожидаемое наблюдение: в **Debug** видны A → B → C; в **Release** `B` может отсутствовать (inlined в `A`). `dotnet-stack report -p <pid>` покажет те же кадры извне процесса.

## 6. Схема

```mermaid
flowchart TB
    S["Контекст потока (IP, SP)"] --> Q{"IP в managed коде?"}
    Q -- да --> CH["Code header → MethodDesc<br/>GC info, EH info"]
    CH --> U["Virtual unwind по unwind info"]
    U --> S
    Q -- нет --> EF["Explicit Frame из Thread::m_pFrame<br/>(InlinedCallFrame, HelperMethodFrame)"]
    EF --> S
    CH --> GC["GC: перечислить живые ссылки"]
    CH --> EH["EH: проверить clauses"]
    CH --> TR["StackTrace / профайлер"]
```

## 7. Частые ошибки

- `new StackTrace(true)` или `ex.ToString()` в hot path (логирование каждого запроса).
- Полагаться на stack trace для бизнес-логики (`GetCallingAssembly`, «кто меня вызвал») — inlining меняет результат; используй `[CallerMemberName]`.
- Удивляться «пропавшим» методам в Release-стеке — это inlining/tail calls.
- Тысячи потоков → долгие GC suspend и дорогие stack walks; проблема архитектуры (блокирующий I/O), а не GC.
- Пытаться читать async-цепочку из `clrstack` вместо `dumpasync`.

## 8. Применение в проектах

- **ASP.NET Core:** зависания и ThreadPool starvation диагностируются `dotnet-stack report` / `dotnet-dump` + `clrstack -all` — видно, где стоят потоки (`.Result`, `Wait`, `lock`).
- **Микросервисы:** sampling-профилирование в production (`dotnet-trace` с `(по умолчанию dotnet-common + dotnet-sampled-thread-time; старый профиль `cpu-sampling` удалён)`, continuous profiling в APM) — это stack walking с частотой ~1 кГц; накладные расходы небольшие, но не нулевые.
- **Umbraco:** зависание backoffice/фоновых задач — `dotnet-dump` + `clrstack -all` + `dumpasync`; глубокие стеки рендеринга (вложенные partials/block list) увеличивают цену исключений и GC-сканирования.

> [!tip] Архитектору
> Глубина стека и число потоков — архитектурные параметры: async I/O вместо thread-per-request уменьшает и GC-паузы, и цену диагностики. Закладывай в runbook сервиса команды `dotnet-stack`/`dotnet-dump` для «зависших» инстансов.

## 9. Практическое задание

1. Запусти пример в Debug и Release, сравни кадры; добавь `[MethodImpl(NoInlining)]` к `B`.
2. Пока процесс ждёт `ReadLine`: `dotnet-stack report -p <pid>`.
3. `dotnet-dump collect -p <pid>` → `dotnet-dump analyze` → `clrstack -a` (аргументы и локалы), `clrstack -all`.
4. Async: напиши цепочку из трёх `async`-методов с `await Task.Delay(100_000)`, сними дамп и выполни `dumpasync`; затем включи `<Features>runtime-async=on</Features>` (.NET 11) и сравни `new StackTrace()` внутри самого глубокого метода.
5. Сделай [[11 — Practical Labs/10--threadpool-starvation|Lab 10 — ThreadPool Starvation]] — там stack walking основной инструмент.

## 10. Senior/Lead вопросы

- Как GC находит ссылки в регистрах и на стеке? Что такое safe point и hijack?
- Почему в Release stack trace «теряет» методы?
- Почему `ex.ToString()` дороже самого throw в некоторых сценариях?
- Что изменил Runtime Async в .NET 11 для live stack traces и почему exception stack traces не изменились?

## 11. Официальные источники

- [BOTR — Stackwalking](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/stackwalking.md)
- [BOTR — Threading (suspension, safe points)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/threading.md)
- [dotnet-stack](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/dotnet-stack)
- [What's new in .NET 11 runtime — live stack traces, crash report](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/exception-handling|Exception Handling]] · [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]]
- [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[06 — Async Internals/Topics/async-stack-traces|Async Stack Traces]]
- [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
