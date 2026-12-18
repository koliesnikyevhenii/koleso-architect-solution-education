---
title: "Roslyn Compiler"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Roslyn Compiler

> [!summary] Коротко
> Roslyn (`Microsoft.CodeAnalysis`) — компилятор C# и VB, написанный на C# и открытый как API. Он превращает исходники в **IL + metadata + PDB**, а заодно служит платформой для analyzers, code fixes, source generators и IDE. Runtime ничего не знает о C#: всё, что «сахар» (`async`, `foreach`, лямбды, `using`, pattern matching, records), Roslyn раскладывает в обычный IL ещё до запуска. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

Контракт Roslyn: вход — набор `SyntaxTree` + ссылки на сборки (`MetadataReference`) + `CSharpCompilationOptions` (LangVersion, Nullable, Optimize, Deterministic); выход — PE-файл (сборка) с IL и ECMA-335 metadata, portable PDB и диагностики. Всё это доступно программно через `CSharpCompilation`.

Ключевые объекты API:

- **SyntaxTree / SyntaxNode / SyntaxToken / Trivia** — неизменяемое полное (full-fidelity) дерево: пробелы и комментарии сохраняются, поэтому код можно восстановить байт-в-байт.
- **Compilation** — набор деревьев + ссылок, точка входа в семантику.
- **SemanticModel** — ответы «какой символ здесь», «какой тип у выражения», «какое преобразование применено».
- **ISymbol** (`INamedTypeSymbol`, `IMethodSymbol`…) — модель объявлений, одинаковая для исходников и metadata.
- **IOperation** — языко-независимое представление семантики (используется analyzers).

## 2. Зачем это нужно

- Понимать, **сколько стоит синтаксис**: лямбда с захватом = класс-closure + аллокация; `foreach` по `List<T>` = struct enumerator без аллокаций, по `IEnumerable<T>` = boxing enumerator; `params` = массив (или с C# 13 — `params Span<T>`).
- Читать IL и stack traces с `<>c__DisplayClass`, `<Main>b__0_0`, `<Foo>d__3` — это имена, которые сгенерировал Roslyn.
- Строить инструменты: свои analyzers (архитектурные правила команды), source generators (вместо reflection — путь к NativeAOT).
- Производственный симптом: «неожиданная аллокация в hot path» почти всегда видна в lowering Roslyn раньше, чем в профайлере.

## 3. Как работает под капотом

Pipeline компиляции:

1. **Parsing** — lexer → parser → `SyntaxTree` (по файлу, параллельно).
2. **Declaration** — построение declaration table и символов (namespace, типы, члены) без тел методов.
3. **Binding** — для каждого тела метода `Binder` строит **BoundTree** (связанное дерево: все имена разрешены, overload resolution выполнен, неявные преобразования вставлены явно). Здесь же flow analysis: definite assignment, nullable-анализ.
4. **Lowering** — серия переписываний BoundTree в «простой» C#: `LocalRewriter` (foreach, using, `?.`, interpolated strings, pattern matching), `LambdaRewriter` (closures → display classes), `IteratorRewriter` и `AsyncRewriter` (state machines), `StateMachineRewriter`.
5. **Emit** — `CodeGenerator` выдаёт IL (с peephole-оптимизациями в Release: удаление лишних `nop`, ветвлений, временных локалов), `MetadataWriter` пишет таблицы и потоки, параллельно пишется PDB.

Roslyn делает **очень мало оптимизаций** — константное сворачивание, удаление недостижимого кода, выбор `switch`-стратегии (jump table / бинарный поиск / хеш строк). Инлайнинг, удаление bounds checks, девиртуализация — работа JIT. Поэтому Debug и Release IL отличаются в основном «отладочными» `nop` и сохранением локалов, а не архитектурно.

Analyzers и source generators запускаются внутри того же процесса компилятора (VBCSCompiler — долгоживущий compiler server, который переиспользуется MSBuild между сборками). Incremental generators (`IIncrementalGenerator`) строят pipeline с кешированием по равенству значений — это критично для времени сборки и IDE.

## 4. История и сравнение платформ

- **До 2015**: `csc.exe` написан на C++, закрыт, API не было; IDE имела свой парсер.
- **2015 (VS 2015, C# 6)**: Roslyn открыт, IDE и компилятор используют один код.
- **C# 9 / .NET 5**: source generators (v1), **C# 10 / .NET 6** — incremental generators.
- **C# 12 / .NET 8**: interceptors (experimental), primary constructors, collection expressions.
- **C# 13 / .NET 9**: `params` collections, `allows ref struct`, новый `System.Threading.Lock` распознаётся `lock`-оператором.
- **C# 14 / .NET 10**: extension members, `field` keyword, null-conditional assignment.
- **C# 15 / .NET 11** — язык по умолчанию для `net11.0` ⚠️ состав фич сверь с «What's new in C# 15». В .NET 11 Roslyn также генерирует suspension-aware IL для Runtime Async (`<Features>runtime-async=on</Features>`; библиотеки самого runtime уже собраны так) — см. [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]].
- **.NET Framework**: Roslyn тот же, но runtime старый — новые фичи, требующие runtime-поддержки (default interface methods, `ref` fields, static abstract members), на .NET Framework недоступны, хотя `LangVersion` можно поднять.

## 5. Пример C# / IL

```csharp
static Func<int, int> MakeAdder(int delta) => x => x + delta;   // захват
static int Sum(List<int> items) { int s = 0; foreach (var i in items) s += i; return s; }
```

Lowering (упрощённо, Release):

```csharp
[CompilerGenerated]
sealed class <>c__DisplayClass0_0 { public int delta; internal int <MakeAdder>b__0(int x) => x + delta; }

static Func<int,int> MakeAdder(int delta)
{
    var c = new <>c__DisplayClass0_0();     // аллокация closure
    c.delta = delta;
    return new Func<int,int>(c.<MakeAdder>b__0); // аллокация делегата
}
// foreach по List<T> → List<int>.Enumerator (struct), try/finally только если enumerator IDisposable
```

IL-фрагмент `MakeAdder` (форма стабильна, имена генерируемых типов — нет):

```
newobj     instance void Program/'<>c__DisplayClass0_0'::.ctor()
dup
ldarg.0
stfld      int32 Program/'<>c__DisplayClass0_0'::delta
ldftn      instance int32 Program/'<>c__DisplayClass0_0'::'<MakeAdder>b__0'(int32)
newobj     instance void class [System.Runtime]System.Func`2<int32,int32>::.ctor(object, native int)
ret
```

Ожидаемое наблюдение: две аллокации на каждый вызов `MakeAdder`; лямбда **без** захвата кешируется в статическом поле `<>c.<>9__0_0` и аллоцируется один раз.

## 6. Схема

```mermaid
flowchart LR
    S["*.cs"] --> P["Parser<br/>SyntaxTree"]
    P --> D["Declarations<br/>Symbols"]
    D --> B["Binder<br/>BoundTree + flow analysis"]
    B --> L["Lowering<br/>closures, foreach, async, iterators"]
    L --> E["Emit<br/>IL + metadata + PDB"]
    G["Source Generators"] -.добавляют SyntaxTree.-> D
    A["Analyzers"] -.читают Symbols/IOperation.-> B
```

## 7. Частые ошибки

- Считать, что `Release` в Roslyn «оптимизирует код» — основная оптимизация в JIT.
- Писать analyzer/generator на `ISyntaxReceiver` (v1) — медленно в IDE; используй `IIncrementalGenerator` и value-equatable модели.
- Протаскивать `Compilation`/`ISymbol` в модели incremental pipeline — ломает кеширование.
- Путать `LangVersion` с возможностями runtime: синтаксис скомпилируется, а runtime-фича (например, `ref` field) — нет.
- Разбирать производительность по декомпилированному C# из ILSpy: он «обратно-сахарит» и скрывает аллокации; смотри IL.

## 8. Применение в проектах

- **ASP.NET Core:** Minimal API Request Delegate Generator, `System.Text.Json` source generation, `LoggerMessage`, `[GeneratedRegex]`, configuration binding generator — все работают на Roslyn и убирают reflection из startup/hot path.
- **Микросервисы:** собственные analyzers как исполняемые архитектурные правила (запрет `HttpClient` без фабрики, запрет sync-over-async) в общем NuGet-пакете команды; `Deterministic` + SourceLink для воспроизводимых сборок.
- **Umbraco:** ModelsBuilder генерирует строго типизированные модели (`InMemoryAuto` использует Roslyn **в runtime**, что влияет на startup и память; `SourceCodeAuto/Manual` — на этапе сборки). Razor views компилируются Razor SDK через Roslyn.

> [!tip] Архитектору
> Roslyn — твой рычаг для «architecture as code»: analyzers и source generators переводят соглашения команды из wiki в ошибки компиляции и убирают reflection, блокирующий NativeAOT.

## 9. Практическое задание

1. В [SharpLab](https://sharplab.io) вставь `MakeAdder` и `Sum`, переключи вывод на **C#** (lowered) и **IL**; сравни лямбду с захватом и без.
2. Замени `List<int>` на `IEnumerable<int>` в `Sum` — найди `callvirt GetEnumerator` и `IDisposable`.
3. Локально: `dotnet build -c Release`, открой DLL в ILSpy/`ildasm`, найди `<>c__DisplayClass`.
4. Напиши 20-строчный console-скрипт с `CSharpSyntaxTree.ParseText` + `CSharpCompilation.Create(...).Emit(stream)` и выведи диагностики — ты собрал сборку без MSBuild.
5. Подключи Metaprogramming-урок про генераторы и сравни: [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|Source Generators — практика]].

## 10. Senior/Lead вопросы

- Какие оптимизации делает Roslyn, а какие только JIT? Почему так разделено?
- Почему incremental generator должен иметь value-equatable модели?
- Что из C# 13–15 требует поддержки runtime, а что — чистый сахар?
- Как бы ты внедрил командное архитектурное правило через analyzer и как раскатить его без поломки всех репозиториев (severity, `.editorconfig`)?

## 11. Официальные источники

- [dotnet/roslyn — Overview / docs](https://github.com/dotnet/roslyn/tree/main/docs)
- [The .NET Compiler Platform SDK](https://learn.microsoft.com/en-us/dotnet/csharp/roslyn-sdk/)
- [Incremental generators spec](https://github.com/dotnet/roslyn/blob/main/docs/features/incremental-generators.md)
- [What's new in C#](https://learn.microsoft.com/en-us/dotnet/csharp/whats-new/)
- [SharpLab](https://sharplab.io)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/cil-il-msil|CIL, IL, MSIL]]
- [[07 — Compilation and Deployment/Topics/source-generators|Source Generators (internals)]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|Source Generators — практический урок]]
- [[11 — Practical Labs/01--decompile-c-to-il|Lab 01 — Decompile C# to IL]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
