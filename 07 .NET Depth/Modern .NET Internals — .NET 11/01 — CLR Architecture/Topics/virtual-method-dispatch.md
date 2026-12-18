---
title: "Virtual Method Dispatch"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Virtual Method Dispatch

> [!summary] Коротко
> Виртуальный вызов в CoreCLR — это **vtable lookup** по MethodTable объекта (2–3 загрузки + косвенный call). Вызов **интерфейса** сложнее: слот зависит от конкретного типа, поэтому CoreCLR использует **Virtual Stub Dispatch** (VSD: lookup → dispatch stub с мономорфным кешем → resolve stub с хеш-кешем), а NativeAOT и платформы без JIT — **cached interface dispatch**. JIT старается всё это убрать **девиртуализацией** (sealed, точный тип, guarded devirtualization по PGO). Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

| Вид вызова | IL | Механизм в CoreCLR | Цена (порядок) |
|---|---|---|---|
| Статический / невиртуальный instance | `call` / `callvirt` на невиртуальный | прямой call (через precode/indirection cell) + null-check | ~1 ns, инлайнится |
| Виртуальный (класс) | `callvirt` | `[obj]` → MT → vtable chunk → slot → `call` | +1–2 ns, мешает inlining |
| Интерфейсный | `callvirt` на метод интерфейса | VSD stub (мономорфный быстрый путь, полиморфный — хеш) | +1–5 ns, хуже при мегаморфизме |
| Generic virtual method (GVM) | `callvirt` на `virtual M<T>` | runtime lookup по (тип, метод, инстанциация) с кешем | дороже всех |
| Делегат | `callvirt Invoke` | `_methodPtr` + `_target` | ~как интерфейс |

⚠️ Цифры порядковые, зависят от CPU и предсказателя ветвлений; меряй сам.

## 2. Зачем это нужно

- Принимать решения про абстракции в hot path: интерфейс на каждый вызов в цикле по миллиону элементов vs generic-специализация vs sealed.
- Понимать, **почему `sealed` ускоряет** (JIT девиртуализирует и инлайнит), почему PGO даёт +10–30% на «интерфейсно-тяжёлом» коде.
- Понимать, что такое «мегаморфный call site» и почему DI-ориентированный код с десятком реализаций одного интерфейса в одном цикле медленнее.
- Production-симптом: в CPU-профиле много времени в `ResolveWorker`/`VSD_ResolveWorker` или resolve stubs ⚠️ имена — мегаморфные интерфейсные вызовы.

## 3. Как работает под капотом

**Vtable call** (x64):
```asm
mov  rax, [rcx]          ; MT* из объекта (одновременно null-check)
mov  rax, [rax+0x48]     ; vtable chunk
call [rax+0x20]          ; слот метода
```
Слот фиксирован для всей иерархии: override записывает свой код в слот родителя.

**Virtual Stub Dispatch** для интерфейсов (CoreCLR с JIT):
1. Call site изначально вызывает **lookup stub** (через indirection cell), который зовёт resolver: по (MT объекта, interface token) найти реализацию (interface map → vtable slot или MethodImpl).
2. Call site перепатчивается на **dispatch stub**: `if (obj->MT == expectedMT) jmp target; else jmp resolveStub` — мономорфный кеш.
3. Если промахов много — call site переходит на **resolve stub**: хеш-таблица (MT, token) → target, общая на процесс.
4. Каждый этап «поднимается» по счётчику промахов; backpatching cell'ов делает это без перекомпиляции.

**Cached interface dispatch** (NativeAOT, а в .NET 11 — и CoreCLR на платформах без JIT, например iOS): call site имеет **interface dispatch cell** с маленьким кешем (MT → target), растущим 1→2→4→…; промах → медленный резолвер. В .NET 11 NativeAOT перешёл на **shared dispatch helper**, патчащийся после прогрева, — меньше размер call site, выше throughput; GVM тоже используют dispatch cells.

**Девиртуализация (JIT)**:
- **Статическая**: тип известен точно (`new Foo().M()`, `sealed` класс/метод, `typeof(T)` value type в generic) → прямой вызов → inlining.
- **Guarded Devirtualization (GDV)**: по Dynamic PGO JIT знает, что в 95% случаев тип = `Foo`: `if (obj->MT == Foo.MT) Foo.M() /*inline*/ else obj->vcall()`. Работает для виртуальных, интерфейсных вызовов и делегатов.
- **.NET 11**: девиртуализация generic virtual methods (non-shared и shared без runtime lookup), default interface methods на generic-интерфейсах; результат `Activator.CreateInstance<T>()` считается точным типом.

## 4. История и сравнение платформ

- **.NET Framework 2.0+**: vtable + VSD — та же архитектура.
- **.NET Core 3.0 / .NET 5**: tiered compilation даёт место для профиля; **GDV** появился в .NET 5–6 (opt-in), Dynamic PGO по умолчанию с **.NET 8** — GDV стал массовым.
- **.NET 8–9**: GDV для делегатов, множественные guarded кандидаты ⚠️.
- **.NET 10**: девиртуализация array-интерфейсов (`IEnumerable<T>` на `T[]`) ⚠️ сверь со статьёй Toub «Performance improvements in .NET 10».
- **.NET 11**: GVM devirtualization, DIM на generic-интерфейсах, `Activator.CreateInstance<T>` exact type; cached interface dispatch на non-JIT платформах (до 200x на iOS-подобных сценариях); NativeAOT dispatch helper.
- **Java (HotSpot)** для сравнения: inline caches + class hierarchy analysis с деоптимизацией; CoreCLR деоптимизацию не делает — поэтому GDV всегда держит fallback-ветку.

## 5. Пример C# / IL

```csharp
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

BenchmarkRunner.Run<Dispatch>();

public interface IShape { double Area(); }
public sealed class Square(double s) : IShape { public double Area() => s * s; }
public sealed class Circle(double r) : IShape { public double Area() => Math.PI * r * r; }
public class Rect(double w, double h) : IShape { public virtual double Area() => w * h; }

[MemoryDiagnoser, DisassemblyDiagnoser(maxDepth: 2)]
public class Dispatch
{
    IShape[] mono = Enumerable.Range(0, 1024).Select(i => (IShape)new Square(i)).ToArray();
    IShape[] poly = Enumerable.Range(0, 1024).Select(i => i % 3 switch
        { 0 => (IShape)new Square(i), 1 => new Circle(i), _ => new Rect(i, 2) }).ToArray();
    Square[] exact = Enumerable.Range(0, 1024).Select(i => new Square(i)).ToArray();

    [Benchmark(Baseline = true)] public double Exact() { double s = 0; foreach (var x in exact) s += x.Area(); return s; }
    [Benchmark] public double Monomorphic() { double s = 0; foreach (var x in mono) s += x.Area(); return s; }
    [Benchmark] public double Polymorphic() { double s = 0; foreach (var x in poly) s += x.Area(); return s; }
}
```

Ожидаемое наблюдение: `Exact` ≈ `Monomorphic` (GDV + inline), `Polymorphic` заметно медленнее; в disassembly `Monomorphic` — сравнение MT с константой и заинлайненный `mulsd`. С `DOTNET_TieredPGO=0` разница Exact/Monomorphic вырастет.

## 6. Схема

```mermaid
flowchart TB
    CS["callvirt IShape.Area"] --> J{"JIT знает точный тип?"}
    J -- да / sealed --> D["Прямой call → inline"]
    J -- PGO: доминирующий тип --> G["GDV: if MT==Square → inline<br/>else → медленный путь"]
    J -- нет --> V["Interface dispatch"]
    G --> V
    V --> L["Lookup stub"] --> DS["Dispatch stub<br/>(мономорфный кеш)"] --> RS["Resolve stub<br/>(хеш MT+token)"]
    V -.NativeAOT / iOS.-> CD["Cached interface dispatch cell"]
```

## 7. Частые ошибки

- Делать вывод «интерфейсы медленные» по microbenchmark без PGO-прогрева.
- Не помечать `sealed` внутренние классы (CA1852) — теряешь бесплатную девиртуализацию.
- Абстрагировать **внутри** горячего цикла (`IComparer` на элемент) вместо generic-параметра со struct-реализацией (`TComparer : struct, IComparer<T>`) — последний даёт специализированный код без dispatch.
- Ожидать, что `AggressiveOptimization` поможет девиртуализации — он выключает PGO.
- Мерить NativeAOT и JIT одинаково: у AOT нет Dynamic PGO и GDV по профилю.

## 8. Применение в проектах

- **ASP.NET Core:** middleware pipeline, `IEndpointFilter`, `ILogger` — интерфейсные вызовы на каждом запросе; благодаря PGO и мономорфности в конкретном приложении цена обычно мала. Не жертвуй дизайном (DI, интерфейсы) ради наносекунд вне hot loops.
- **Микросервисы:** в высокочастотных обработчиках (парсинг сообщений, сериализация) — generic + struct-стратегии, sealed-типы; в остальном коде — интерфейсы ради тестируемости.
- **Umbraco:** `IPublishedContent`, property value converters — интерфейсный код; дорогим он становится только в больших циклах рендеринга (меню, листинги на тысячи узлов) — там кешируй результат, а не убирай интерфейсы.

> [!tip] Архитектору
> Интерфейсы — дешёвый инструмент дизайна в современном .NET благодаря PGO. Решение «убрать абстракцию ради скорости» принимай только для измеренного hot loop; правило по умолчанию — `sealed` + интерфейсы на границах.

## 9. Практическое задание

1. Запусти benchmark из п. 5 на `net11.0`; добавь `[SimpleJob(RuntimeMoniker.Net80)]` для сравнения версий.
2. Повтори с `DOTNET_TieredPGO=0` (через `[EnvironmentVariables]` в job) — объясни разницу.
3. `DOTNET_JitDisasm=Monomorphic DOTNET_JitStdOutFile=asm.txt` — найди guarded check `cmp [rax], <MT>`.
4. Сделай `Rect` `sealed` (и убери `virtual` у `Area` — иначе CS0549) и сравни `Polymorphic`.
5. Связать с [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] и [[11 — Practical Labs/09--dynamic-pgo-benchmark|Lab 09 — Dynamic PGO]].

## 10. Senior/Lead вопросы

- Почему интерфейсному вызову нужен stub, а виртуальному — нет?
- Как работает guarded devirtualization и почему у неё всегда есть fallback?
- Что нового в девиртуализации в .NET 11?
- Когда в архитектуре оправдано убрать интерфейс ради производительности?

## 11. Официальные источники

- [BOTR — Virtual Stub Dispatch](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/virtual-stub-dispatch.md)
- [Guarded devirtualization design](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/GuardedDevirtualization.md)
- [What's new in .NET 11 runtime — devirtualization, VM, NativeAOT](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Stephen Toub — Performance Improvements in .NET 8/9/10/11](https://devblogs.microsoft.com/dotnet/author/toub/)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[01 — CLR Architecture/Topics/generics-internals|Generics Internals]]
- [[04 — JIT Compiler/Topics/devirtualization|Devirtualization]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]] · [[04 — JIT Compiler/Topics/method-inlining|Inlining]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
