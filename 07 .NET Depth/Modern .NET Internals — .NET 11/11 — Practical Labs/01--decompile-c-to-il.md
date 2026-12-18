---
title: "01 — Decompile C# to IL"
status: not-started
difficulty: hands-on
estimated_hours: 1.5
week: 1
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 01: Decompile C# to IL

> [!summary] Цель
> Увидеть, во что Roslyn «опускает» (lowering) восемь типовых конструкций C#: арифметику, boxing, constrained generic, virtual call, `foreach`, closure, string interpolation и `async`. Сравнить Debug и Release IL, а для `async` — классическую state machine с **Runtime Async** .NET 11 (`<Features>runtime-async=on</Features>`). Итог — умение за 2 минуты ответить «что реально скомпилировалось» по любому куску кода.

## Условия

- .NET 11 SDK (проверено на SDK 11.0.101 / runtime 11.0.1, Windows x64). `dotnet --list-sdks` должен показать `11.0.x`.
- `ilspycmd` — CLI-версия ILSpy: `dotnet tool install -g ilspycmd` (или `dotnet tool update -g ilspycmd`). Лаба проверялась на 10.1; для корректного декомпилирования runtime-async метода нужна свежая версия (см. Troubleshooting).
- Опционально: [SharpLab](https://sharplab.io) — режимы *IL*, *C#* (lowered) и *JIT Asm* в браузере. ⚠️ Версия runtime/Roslyn на SharpLab может отставать от .NET 11 — сверь в выпадающем списке веток.
- Записать: OS, архитектуру, `dotnet --info | Select-String Version`, версию ilspycmd.

## Код

`IlLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <RootNamespace>IlLab</RootNamespace>
    <!-- Вариант C: раскомментируй, чтобы получить Runtime Async -->
    <!-- <Features>runtime-async=on</Features> -->
  </PropertyGroup>
</Project>
```

`Program.cs`:

```csharp
using IlLab;

Console.WriteLine(Samples.Add(2, 3));
Console.WriteLine(Samples.BoxIt(42));
Console.WriteLine(Samples.Max(3, 7));
Console.WriteLine(Samples.Describe(new Dog()));
Console.WriteLine(Samples.SumList([1, 2, 3]));
Console.WriteLine(Samples.MakeAdder(10)(5));
Console.WriteLine(Samples.Greet("IL", 11));
Console.WriteLine(await Samples.DelayedDoubleAsync(21));

namespace IlLab
{
    public abstract class Animal { public abstract string Sound(); }
    public sealed class Dog : Animal { public override string Sound() => "Woof"; }

    public static class Samples
    {
        // 1. Базовая арифметика: ldarg / add / ret
        public static int Add(int a, int b) => a + b;

        // 2. Boxing: int -> object даёт инструкцию box
        public static object BoxIt(int value) => value;

        // 3. Generic с constraint: в IL — !!T и constrained. callvirt
        public static T Max<T>(T a, T b) where T : IComparable<T>
            => a.CompareTo(b) >= 0 ? a : b;

        // 4. Virtual dispatch: callvirt
        public static string Describe(Animal animal) => animal.Sound();

        // 5. foreach по List<T>: struct Enumerator + try/finally
        public static int SumList(List<int> items)
        {
            var sum = 0;
            foreach (var item in items) sum += item;
            return sum;
        }

        // 6. Closure: compiler-generated display class <>c__DisplayClass
        public static Func<int, int> MakeAdder(int delta) => x => x + delta;

        // 7. String interpolation: DefaultInterpolatedStringHandler (C# 10+)
        public static string Greet(string name, int version) => $"Hello, {name} on .NET {version}";

        // 8. async: state machine (или runtime-async, если включён)
        public static async Task<int> DelayedDoubleAsync(int x)
        {
            await Task.Delay(10);
            return x * 2;
        }
    }
}
```

Ожидаемый вывод программы: `5`, `42`, `7`, `Woof`, `6`, `15`, `Hello, IL on .NET 11`, `42`.

## Команды

**Windows PowerShell:**

```powershell
mkdir C:\labs; cd C:\labs
dotnet new console -n IlLab -f net11.0; cd IlLab
# заменить IlLab.csproj и Program.cs кодом выше
dotnet build -c Release
dotnet build -c Debug
dotnet run -c Release --no-build

# IL всей сборки -> файл (ilspycmd -il печатает весь модуль; -t для IL фактически не сужает вывод)
ilspycmd -il bin\Release\net11.0\IlLab.dll > rel.il
ilspycmd -il bin\Debug\net11.0\IlLab.dll   > dbg.il
Select-String -Path rel.il -Pattern '\bbox\b|constrained\.|callvirt|DisplayClass|d__7'

# «Опущенный» C#: декомпиляция с низкой версией языка показывает, во что развернулся сахар
ilspycmd -lv CSharp4 -t IlLab.Samples bin\Release\net11.0\IlLab.dll
```

**Linux / macOS (bash):**

```bash
dotnet new console -n IlLab -f net11.0 && cd IlLab
dotnet build -c Release && dotnet build -c Debug
ilspycmd -il bin/Release/net11.0/IlLab.dll > rel.il
ilspycmd -il bin/Debug/net11.0/IlLab.dll   > dbg.il
grep -nE '\bbox\b|constrained\.|callvirt|DisplayClass|d__7' rel.il
diff <(grep -c nop rel.il) <(grep -c nop dbg.il)
ilspycmd -lv CSharp4 -t IlLab.Samples bin/Release/net11.0/IlLab.dll
```

**Runtime Async (вариант C):** раскомментировать `<Features>`, затем обязательно чистая пересборка — `Remove-Item -Recurse bin,obj; dotnet build -c Release` (bash: `rm -rf bin obj`).

## Ход эксперимента

1. **Baseline.** Собери Release, сохрани `rel.il`. Найди `.method public hidebysig static int32 Add` — ожидаемое тело ровно `ldarg.0 / ldarg.1 / add / ret`, `Code size: 4`. Это эталон «IL — стековая машина»: аргументы кладутся на evaluation stack, `add` снимает два и кладёт результат.
2. **Boxing.** В `BoxIt` ищи `box [System.Runtime]System.Int32`. Это единственная инструкция, ради которой метод существует: аллокация объекта в heap + копия значения. Обрати внимание: в `Main` вызов `Console.WriteLine(Samples.BoxIt(42))` идёт в перегрузку `WriteLine(object)`.
3. **Constrained generic.** В `Max<T>` — `ldarga.s a` (адрес, а не значение!), затем `constrained. !!T` + `callvirt IComparable<!!T>::CompareTo`. Префикс `constrained.` позволяет одному IL работать и для reference, и для value types: для `T=int` JIT вызовет `Int32.CompareTo` напрямую, без box. Сравни с вызывающей стороной: `call !!0 IlLab.Samples::Max<int32>(!!0, !!0)`.
4. **Virtual call.** `Describe`: `callvirt instance string IlLab.Animal::Sound()`. Roslyn эмитит `callvirt` для любых instance-вызовов на reference type — и для невиртуальных — ради бесплатной null-проверки. Девиртуализация (Dog — `sealed`) делается позже, в JIT (лаба 08), а не в IL.
5. **foreach.** `SumList`: локал типа `valuetype List`1/Enumerator<int32>` (struct — без аллокации), цикл `MoveNext/get_Current`, блок `.try … finally` с `constrained. … callvirt IDisposable::Dispose()`. Сравни с `foreach` по `IEnumerable<int>` — там был бы `class IEnumerator`1` и аллокация enumerator'а.
6. **Closure.** Найди nested type `<>c__DisplayClass5_0` с полем `.field public int32 delta` и методом `<MakeAdder>b__0`. Захваченная переменная превращается в поле heap-объекта: одна аллокация display class + одна аллокация `Func<int,int>` на каждый вызов `MakeAdder`.
7. **Interpolation.** `Greet`: `DefaultInterpolatedStringHandler::.ctor(int32, int32)` с аргументами `16, 2` (длина литералов и число «дыр»), `AppendLiteral`, `AppendFormatted(string)` и `AppendFormatted<int32>(!!0)` — generic-перегрузка, поэтому `int` **не боксится** (до C# 10 был `string.Format(object…)` с box).
8. **async (классика).** Nested type `'<DelayedDoubleAsync>d__7'` `extends System.ValueType implements IAsyncStateMachine`, поля `<>1__state`, `<>t__builder` (`AsyncTaskMethodBuilder`1<int32>`), `x`, `<>u__1` (`TaskAwaiter`). Сам `DelayedDoubleAsync` — это «стартер»: `Create()` → `state = -1` → `Start(ref sm)` → `get_Task()`. Логика — в `MoveNext`: `brfalse` по state, `get_IsCompleted`, `AwaitUnsafeOnCompleted`, `leave`.
9. **Debug vs Release.** В `dbg.il` найди `nop` (в Release их 0, в Debug — десятки), лишние `stloc/ldloc` для каждой временной переменной (в `SumList` в Debug 4 локала вместо 3) и главное: в Debug state machine — **`extends System.Object`** (class, ради Edit-and-Continue), в Release — **`System.ValueType`** (struct, боксится в heap только при первом реальном suspend).
10. **Lowered C#.** `ilspycmd -lv CSharp4` покажет `DelayedDoubleAsync` как явное создание `<DelayedDoubleAsync>d__7 stateMachine = default(...)`, а `Greet` — как ручную работу с `DefaultInterpolatedStringHandler`. Это быстрее, чем читать IL, когда нужен только ответ «что сгенерировал компилятор».

### Вариации (меняй один фактор)

- **A. Optimize.** `dotnet build -c Release -p:Optimize=false` — IL снова получает `nop` и лишние локалы, хотя конфигурация «Release». Вывод: важен флаг `Optimize`, а не имя конфигурации.
- **B. Static lambda.** Замени `x => x + delta` на `static x => x * 2` (без захвата). В IL появится singleton `<>c` с кэшированным делегатом в поле `<>9__…` — делегат создаётся один раз, а не на каждый вызов.
- **C. Runtime Async.** Включи `<Features>runtime-async=on</Features>` и пересобери начисто. Ожидаемо: тип `<DelayedDoubleAsync>d__7` **исчезает**, заголовок метода `cil managed flags(2000)` (бит `MethodImplOptions.Async` = `0x2000`), тело — линейное: `ldc.i4.s 10 / call Task::Delay / call AsyncHelpers::Await(Task) / ldarg.0 / ldc.i4.2 / mul / ret`. Состояние приостановки больше не описано в IL — его сохраняет runtime/JIT. Top-level `Main` тоже теряет `<<Main>$>d__0`.

### Troubleshooting

- **`ilspycmd: command not found`** — глобальные tools лежат в `%USERPROFILE%\.dotnet\tools` (`~/.dotnet/tools`); добавь в `PATH` или перезапусти терминал.
- **`You are not using the latest version of the tool`** — безвредно, но для Runtime Async обнови: старый ILSpy (10.1) декомпилирует runtime-async метод в C# с ошибкой `//IL_0010: Expected O, but got I4` и некорректным `return (Task<int>)(x * 2)`. IL-режим (`-il`) при этом корректен.
- **Вариант C «не сработал», d__7 на месте** — инкрементальная сборка взяла старый `obj`. Удали `bin` и `obj`. Обратное тоже верно: после выключения флага пересобери, иначе будешь анализировать устаревшую сборку.
- **`-t IlLab.Samples` вместе с `-il` выводит всю сборку** — так ведёт себя проверенная версия ilspycmd; фильтруй `Select-String`/`grep` или открой `.il` в редакторе.
- **SharpLab показывает другой IL** — там может быть другой Roslyn/LangVersion и Debug по умолчанию; переключи *Release*.

## Ожидаемый разбор

*Пример заполненного разбора (на SDK 11.0.101, x64):*

**Наблюдение.** Из восьми методов только `BoxIt` содержит `box`. `Max<T>` использует `constrained.` вместо `box`, `Greet` — generic `AppendFormatted<int32>`. `MakeAdder` породил класс `<>c__DisplayClass5_0`. `DelayedDoubleAsync` в Release — struct state machine с `MoveNext` на ~150 байт IL; при `runtime-async=on` — 16 байт IL без отдельного типа. В Debug: 33 `nop`, state machine — class.

**Механизм.** Roslyn — не оптимизирующий компилятор: он делает *lowering* (сахар → явные конструкции: closure → display class, `foreach` → enumerator + try/finally, `async` → state machine, `$"..."` → handler) и почти не оптимизирует. `Optimize=true` убирает только `nop` и лишние локалы для отладчика. Все «настоящие» оптимизации (инлайнинг, девиртуализация `Dog.Sound`, удаление box в constrained-вызове) делает JIT на этапе IL → native. Поэтому IL отвечает на вопрос «что попросили сделать», а не «что исполнится».

**Runtime Async.** В .NET 11 (preview-фича, opt-in) компилятор помечает метод флагом `Async` и вызывает `AsyncHelpers.Await`; JIT сам генерирует продолжение, а аллокация state machine/`Task` происходит только при реальной приостановке. Это меняет то, что мы видим в IL и в stack trace, но не публичный контракт `Task<int>`.

**Альтернативные объяснения.** Отсутствие `box` в IL не гарантирует отсутствие аллокации (например, `ArrayList.Add(int)` боксит на стороне вызывающего, а `Enum.HasFlag` в IL боксит, но JIT убирает). Проверка — лаба 03 (`[MemoryDiagnoser]`).

**Доп. эксперимент.** Тот же код в SharpLab в режиме *JIT Asm*: в `Max<int>` не должно быть вызова `CORINFO_HELP_BOX` / `NEWSFAST`.

## Связи

- [[01 — CLR Architecture/Topics/cil-il-msil|CIL / IL / MSIL]] · [[01 — CLR Architecture/Topics/roslyn-compiler|Roslyn Compiler]] · [[01 — CLR Architecture/Topics/metadata|Metadata]]
- [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]] · [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]] · [[02 — Memory Management/Topics/boxing-and-unboxing|Boxing and Unboxing]]
- [[06 — Async Internals/Topics/iasyncstatemachine|IAsyncStateMachine]] · [[06 — Async Internals/Topics/movenext|MoveNext]] · [[06 — Async Internals/Topics/runtime-async-in-net-11|Runtime Async in .NET 11]] · [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler-generated vs Runtime Async]]
- [[04 — JIT Compiler/Topics/il-to-native-code|IL to Native Code]] — продолжение в [[08--jit-assembly|Лабе 08]]; boxing под нагрузкой — [[03--boxing-cost|Лаба 03]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit|IL Emit — пишем IL руками]] · [[Метапрограммирование и Zero-Allocation в .NET — курс/09 — Source Generators|Source Generators]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Для каждого из 8 методов записана ключевая IL-инструкция/тип (`add`, `box`, `constrained.`, `callvirt`, `Enumerator`, `DisplayClass`, `DefaultInterpolatedStringHandler`, `d__N`).
- [ ] Debug vs Release: найдены `nop` и class vs struct state machine.
- [ ] Runtime Async: показано исчезновение `d__7` и появление `flags(2000)` / `AsyncHelpers.Await`.
