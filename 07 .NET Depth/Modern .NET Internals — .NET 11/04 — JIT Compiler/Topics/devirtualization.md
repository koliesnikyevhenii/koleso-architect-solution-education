---
title: "Devirtualization"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Devirtualization

> [!summary] Коротко
> Devirtualization — замена `callvirt` (через vtable или interface dispatch) на прямой `call` известного метода, который затем можно заинлайнить. JIT делает это **безусловно**, когда может доказать точный тип (`sealed`, `new T()`, exact-type после inlining, value types в generic-коде), и **условно** (guarded devirtualization), когда PGO показал доминирующий тип. .NET 10 добавил девиртуализацию array interface методов, .NET 11 — generic virtual methods, default interface methods на generic-интерфейсах и `Activator.CreateInstance<T>()`. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

Виды вызовов в CoreCLR:
- **Virtual (class):** `mov rax,[obj]` (MethodTable) → `mov rax,[rax+chunkOffset]` → `call [rax+slot]` — 2–3 зависимые загрузки + косвенный переход (см. [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]]).
- **Interface:** **Virtual Stub Dispatch (VSD)** — call site зовёт indirection cell → lookup stub → (после нескольких вызовов) dispatch stub с проверкой одного MT → при полиморфизме resolve stub с хэш-кэшем. С .NET 9/10 ⚠️ CoreCLR частично перешёл на **cached interface dispatch** для некоторых платформ; NativeAOT в .NET 11 использует dispatch helper с patchable cells.
- **Delegate:** `call [delegate+_methodPtr]` с `this = _target`.
- **Generic virtual method (GVM):** runtime lookup через хэш-таблицу — самый дорогой вид.

**Девиртуализация** = JIT доказал целевой метод → `call target` (или inline).

**Контракт:** никакой; наблюдаемое поведение не меняется. Design-time рычаги: `sealed` типы/методы, `readonly`/exact-type поля, value-type generics.

## 2. Зачем это нужно

Сам indirect call стоит лишь ~1–3 ns, но **главное — он блокирует inlining** и всё, что за ним (escape analysis, constant folding, BCE). Интерфейсный вызов в горячем цикле = нет векторизации, нет stack allocation enumerator'а, нет hoisting. `foreach` по `IEnumerable<T>`, за которым массив, до .NET 10 стоил аллокацию enumerator'а + 2 interface calls на элемент.

## 3. Как работает под капотом

**Безусловная (static) девиртуализация** — в importer и повторно после inlining (late devirtualization, `impDevirtualizeCall`):
1. JIT знает *exact type* объекта: `new C()`, результат `typeof`/`GetType()`-сравнения, `sealed` класс/метод, `final`-override, value type (`T : struct` → для каждой инстанциации свой код, вызовы через constrained на `T` — прямые).
2. Спрашивает VM `resolveVirtualMethod(baseMethod, exactClass)` → получает реализацию.
3. Заменяет call → direct; boxed value type (`((IComparable)5).CompareTo`) — может ещё и убрать box (unboxed entry).
4. После inlining тип return-temp уточняется (.NET 10) → цепочка девиртуализаций.

**Guarded devirtualization (GDV)** — с PGO:
```text
if (obj->MethodTable == LikelyClass) { inlined LikelyClass::M(obj) } else { obj->M() /* virtual */ }
```
Для делегатов guard сравнивает `_methodPtr` (delegate GDV, .NET 7). Для `Equals`/`GetHashCode` в `Dictionary` с `EqualityComparer<T>.Default` — отдельная intrinsic-девиртуализация (`EqualityComparer<T>.Default` распознаётся JIT как exact type).

**.NET 10 — array interface devirtualization:** массивы реализуют `IList<T>`/`IEnumerable<T>` через особый механизм (`SZArrayHelper`), раньше JIT не умел их девиртуализировать. Теперь `IEnumerable<int> e = array; foreach (...)` девиртуализируется, enumerator инлайнится и может быть stack-allocated (conditional escape analysis).

**.NET 11:** девиртуализация **generic virtual methods** (non-shared и shared без runtime lookup), **default interface methods** на generic-интерфейсах, exact type для `Activator.CreateInstance<T>()` (пример в What's new сворачивается до `Console.WriteLine("test")`).

## 4. История и сравнение платформ

- **.NET Framework:** почти нет девиртуализации, кроме `sealed` вызовов в простых случаях; VSD уже был.
- **.NET Core 2.0:** RyuJIT получил devirtualization по `sealed`/exact type (Andy Ayers).
- **.NET Core 3.0:** `EqualityComparer<T>.Default` devirtualization — `Dictionary<TKey,…>` с value-type ключами ускорился.
- **.NET 5:** больше случаев late devirtualization.
- **.NET 6:** GDV по PGO (opt-in).
- **.NET 7:** delegate GDV; multi-guess эксперименты.
- **.NET 8:** PGO по умолчанию → GDV повсеместно.
- **.NET 10:** array interfaces, return-type propagation, conditional escape analysis для enumerator'ов («de-abstraction» epic #108913).
- **.NET 11:** GVM, DIM на generic interfaces, `Activator.CreateInstance<T>()`.
- **Native AOT:** whole-program view → ILC знает, что у интерфейса **одна** реализация во всей программе, и девиртуализирует безусловно (sealed-by-analysis) — компенсация отсутствия PGO.

## 5. Пример C# / IL

```csharp
using System.Runtime.CompilerServices;

int[] data = Enumerable.Range(0, 1024).ToArray();
for (int i = 0; i < 200; i++) { SumEnumerable(data); SumSealed(new Adder()); }

[MethodImpl(MethodImplOptions.NoInlining)]
static int SumEnumerable(IEnumerable<int> items)   // IL: callvirt IEnumerable`1::GetEnumerator, IEnumerator`1::get_Current, IEnumerator::MoveNext
{
    int s = 0;
    foreach (var x in items) s += x;
    return s;
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int SumSealed(IOp op) => op.Apply(2, 3);   // op — интерфейс, но если вызов заинлайнен с new Adder() → exact type

interface IOp { int Apply(int a, int b); }
sealed class Adder : IOp { public int Apply(int a, int b) => a + b; }
```

```bash
DOTNET_JitDisasm="SumEnumerable" DOTNET_JitStdOutFile=dv.asm dotnet run -c Release   # net11.0
# сравни с net9.0 (multi-target <TargetFrameworks>net9.0;net11.0</TargetFrameworks>, dotnet run -f net9.0)
```

Ожидаемо: в .NET 9 — `call CORINFO_HELP_NEWSFAST` (enumerator `SZGenericArrayEnumerator`) + interface calls в цикле, PGO-guard по enumerator type. В .NET 10/11 — guard по `int[]` MethodTable, внутри — обычный цикл по массиву без аллокации; fallback — старый путь.

## 6. Схема

```mermaid
flowchart TD
    C["callvirt / interface call"] --> E{"Exact type известен? sealed / new / value-type T / after inlining"}
    E -- да --> R["resolveVirtualMethod → direct call"]
    R --> I["inline → const folding, BCE, escape analysis"]
    E -- нет --> P{"PGO class profile: доминирующий тип?"}
    P -- да --> G["GDV: if MT == Likely → inlined body else virtual"]
    P -- нет --> V["virtual dispatch: vtable / VSD stub / GVM lookup"]
    G --> I
```

## 7. Частые ошибки

- Считать, что `sealed` — «микрооптимизация без смысла». Это безусловная девиртуализация на всех tier'ах, в R2R и AOT, без guard. Анализатор CA1852 (.NET 7+) предлагает `sealed` для internal-типов.
- Передавать `IEnumerable<T>` в горячие методы, когда это всегда `List<T>`/массив — до .NET 10 это аллокация + интерфейсы; даже в .NET 11 — guard-зависимость от PGO. Для hot path принимай `ReadOnlySpan<T>`.
- Generic virtual methods (`virtual void Handle<T>(T msg)`) в горячем пути — самый дорогой dispatch; до .NET 11 не девиртуализировались вообще.
- Доверять SharpLab без PGO: он не покажет GDV.

## 8. Применение в проектах

- **ASP.NET Core:** `IOptions<T>.Value`, `ILogger<T>`, `IServiceProvider` — интерфейсы с одной реализацией → GDV после прогрева. Свои сервисы: делай реализации `sealed` (бесплатный выигрыш, особенно в Native AOT/R2R).
- **Микросервисы / MediatR-подобные pipeline:** `IPipelineBehavior<TReq,TRes>` — generic interfaces; многие реализации → полиморфные call sites, GDV не сработает. Source-generated mediator (Mediator by martinothamar) убирает dispatch.
- **Umbraco:** композиции, `IContentFinder`, notification handlers — коллекции интерфейсов (полиморфизм по определению). Не пытайся девиртуализировать — минимизируй число вызовов на запрос (кэш).

> [!tip] Архитектору
> «Стоимость абстракции» в .NET 8–11 — это не стоимость интерфейса, а стоимость **полиморфного call site**. Мономорфные абстракции (одна реализация в процессе) почти бесплатны; плагинные/полиморфные — нет. Учитывай это при выборе между plugin-архитектурой и compile-time композицией (source generators).

## 9. Практическое задание

1. Multi-target `net9.0;net10.0;net11.0`, сними asm `SumEnumerable` в каждом — запиши наличие `CORINFO_HELP_NEWSFAST` и число interface calls.
2. BenchmarkDotNet: `SumEnumerable(int[])` vs `SumSpan(ReadOnlySpan<int>)` с `[MemoryDiagnoser]` на трёх runtime (`[SimpleJob(RuntimeMoniker.Net90)]`, `Net10_0`, `Net11_0` ⚠️ имена moniker'ов проверь в своей версии BDN).
3. Убери `sealed` у `Adder` и добавь вторую реализацию `IOp` — проверь, остался ли direct call в `SumSealed` после inlining.
4. Пример из What's new .NET 11 с `Activator.CreateInstance<Impl>()` — сними asm и убедись, что всё свернулось до вызова `Console.WriteLine`.

## 10. Senior/Lead вопросы

- Чем отличаются static devirtualization и GDV по стоимости и надёжности?
- Почему массивы реализуют generic-интерфейсы «особо» и что это давало до .NET 10?
- Как Native AOT компенсирует отсутствие PGO в девиртуализации?
- Почему CA1852 (seal internal types) — разумное правило для всей кодовой базы?

## 11. Официальные источники

- [What's new in .NET 10 runtime — Array interface devirtualization](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-10/runtime#array-interface-method-devirtualization)
- [What's new in .NET 11 runtime — Devirtualization improvements](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [.NET 10 de-abstraction epic dotnet/runtime#108913](https://github.com/dotnet/runtime/issues/108913)
- [BOTR — Virtual Stub Dispatch](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/virtual-stub-dispatch.md)
- [Guarded devirtualization design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/GuardedDevirtualization.md)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/method-inlining|Method Inlining]] · [[04 — JIT Compiler/Topics/escape-analysis|Escape Analysis]]
- [[01 — CLR Architecture/Topics/virtual-method-dispatch|Virtual Method Dispatch]] · [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю 4 вида dispatch и их стоимость.
- [ ] Сравнил `foreach` по `IEnumerable<int>`-массиву на .NET 9 / 10 / 11.
- [ ] Показал эффект `sealed` в asm.
- [ ] Могу оценить стоимость полиморфного call site в архитектурном решении.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
