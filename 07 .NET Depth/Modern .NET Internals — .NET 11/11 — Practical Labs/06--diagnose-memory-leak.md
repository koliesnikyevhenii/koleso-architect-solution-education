---
title: "06 — Diagnose Memory Leak"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 6
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 06: Diagnose Memory Leak

> [!summary] Цель
> Пройти полный цикл диагностики managed-утечки так, как это делается в проде: **симптом** (растущий live set после GC) → **что занимает память** (`dotnet-gcdump report`, `dumpheap -stat`) → **кто держит** (`gcroot`: цепочка от корня до объекта) → **фикс и проверка**. Классика жанра — static event: подписчик, не сделавший `-=`, живёт вечно, потому что publisher хранит делегат, а делегат — ссылку на подписчика.

## Условия

- .NET 11 SDK, Release. Tools: `dotnet tool install -g dotnet-dump`, `dotnet-gcdump`, `dotnet-counters` (проверено с 10.0.750501 на runtime 11.0.1, Windows x64).
- Утечка = рост **retained live set** (того, что переживает полную сборку), а не рост working set: working set может расти из-за GC budget, фрагментации или native-памяти.
- Дамп содержит всю память процесса — на реальном сервисе в нём будут токены и PII; храни и удаляй как секрет.

## Код

Базовый код — **без изменений** (основной сценарий лабы):

```csharp
// Top-level statements не могут объявлять event — событие живёт в статическом классе.
for (var i = 0; i < 100_000; i++)
{
    var subscriber = new Subscriber();
    Publisher.Changed += subscriber.OnChanged; // без -= каждый subscriber удерживается static-root'ом
}
GC.Collect(); GC.WaitForPendingFinalizers(); GC.Collect();
Console.WriteLine($"Live after GC: {GC.GetTotalMemory(false):N0} bytes; PID {Environment.ProcessId}");
Console.ReadLine(); // держим процесс живым для dotnet-dump collect

static class Publisher { public static event Action? Changed; }
sealed class Subscriber { private readonly byte[] _payload = new byte[1024]; public void OnChanged() { } }
```

`LeakLab.csproj` — стандартный console `net11.0`. При сборке будет предупреждение `CS0067: The event 'Publisher.Changed' is never used` — оно ожидаемо (событие ни разу не вызывается), на эксперимент не влияет.

Дополнительный проект для вариаций — **растущая утечка и фикс** (`LeakFix`, отдельная папка):

```csharp
// Вариант «растущая утечка» + флаг fix: dotnet run -c Release -- [fix]
var fix = args.Length > 0 && args[0] == "fix";
Console.WriteLine($"PID {Environment.ProcessId}, fix={fix}");
for (var second = 1; ; second++)
{
    for (var i = 0; i < 2_000; i++)
    {
        var subscriber = new Subscriber();
        Publisher.Changed += subscriber.OnChanged;
        Publisher.Raise();                                  // «используем» подписчика
        if (fix) Publisher.Changed -= subscriber.OnChanged; // симметричная отписка
    }
    // forceFullCollection: true -> полная сборка перед замером = размер retained live set (только для лабы!)
    var live = GC.GetTotalMemory(forceFullCollection: true);
    Console.WriteLine($"{second,3}s  live={live / 1024 / 1024,4} MB  gen2 GCs={GC.CollectionCount(2)}");
    Thread.Sleep(1000);
}

static class Publisher
{
    public static event Action? Changed;
    public static void Raise() => Changed?.Invoke();
}
sealed class Subscriber { private readonly byte[] _payload = new byte[1024]; public void OnChanged() { } }
```

## Команды

**Windows PowerShell:**

```powershell
dotnet new console -n LeakLab -f net11.0; cd LeakLab       # вставить код
dotnet run -c Release                                       # ждать строку "Live after GC", Enter НЕ нажимать
# второе окно:
dotnet-gcdump collect -p <PID> -o leak.gcdump               # лёгкий снимок графа объектов
dotnet-gcdump report leak.gcdump
dotnet-dump collect -p <PID> -o leak.dmp                    # полный дамп
dotnet-dump analyze leak.dmp
> dumpheap -stat                    # что занимает heap (сортировка по TotalSize, внизу — самое большое)
> dumpheap -type Subscriber         # адреса экземпляров (Ctrl+C, если список длинный)
> gcroot <адрес любого Subscriber>  # путь от корня
> dumpobj <адрес System.Action из цепочки>   # поле _target = Subscriber
> exit
```

**Linux (bash):**

```bash
dotnet run -c Release &
dotnet-dump ps
dotnet-gcdump collect -p <PID> -o leak.gcdump && dotnet-gcdump report leak.gcdump | head -20
dotnet-dump collect -p <PID> -o leak.dmp
dotnet-dump analyze leak.dmp -c "dumpheap -stat" -c "exit" | tail -15
```

**Растущая утечка (вариации):** `cd LeakFix; dotnet run -c Release` и параллельно `dotnet-counters monitor -p <PID> --counters System.Runtime`.

## Ход эксперимента

1. **Симптом.** Цикл подписки идёт **десятки секунд** — это само по себе находка: каждый `+=` вызывает `Delegate.Combine`, который копирует весь invocation list в новый массив → 100 000 подписок = O(n²) копирований. Затем: `Live after GC: ~114 000 000 bytes`. 100 000 × (1024 B payload + накладные) ≈ 110 MB пережили полную сборку — это retained set, не мусор.
2. **gcdump report.** Таблица `Object Bytes | Count | Type`: ищи `System.Byte[]` с Count ≈ **100 001** и строку с одним огромным массивом ~1 MB — в .NET 11 это `System.Delegate+Wrapper[]` (invocation list мультикаст-делегата). ⚠️ Внутренний тип invocation list зависит от версии runtime: в более старых версиях там `System.Object[]`. Строка `GC Heap bytes` в шапке ≈ 114 MB.
3. **dumpheap -stat.** Внизу (самое крупное): `System.Byte[]` ~100 000 шт. / ~105 MB, `System.Action` 100 001 шт. × 56 B, `Subscriber` 100 000 × 24 B, `System.Delegate+Wrapper[]` 1 шт. ~1 MB. Читается так: «сто тысяч одинаковых Subscriber со своими байтами + столько же делегатов + один гигантский массив» — подпись утечки через событие.
4. **gcroot.** Ожидаемая форма:
   ```
   HandleTable:
       000002b0f0bc13e8 (strong handle)
             -> 02b0f2c00028     System.Object[]
             -> 02b0fe163b68     System.Action (static variable: …)
             -> 02b0f58e00f0     System.Delegate+Wrapper[]
             -> 02b0f4c89b10     System.Action
             -> 02b0f4c896e0     Subscriber
   Found 1 unique roots.
   ```
   Корень — strong handle на `Object[]`, где runtime хранит ссылочные static-поля; дальше — значение `Publisher.Changed` (мультикаст `Action`) → его invocation list → конкретный `Action` → `_target` = Subscriber. ⚠️ Подпись `static variable: …` в проверенной версии SOS указала **неверное** имя поля (`System.String.s_systemDirectory`) — доверяй цепочке типов, а имя статика проверяй через `dumpobj` на `Object[]`/делегате.
5. **dumpobj на Action.** Поля `_target` (адрес Subscriber), `_methodPtr`, у мультикаста — `_invocationList`/`_invocationCount`. Это и есть механизм удержания: делегат на instance-метод = (target, method).
6. **Растущая утечка + counters.** В `LeakFix` без флага: `live` растёт линейно (~2 MB/с — 2000 подписчиков × ~1 KB), `gen2 GCs` растёт. В `dotnet-counters` — `dotnet.gc.last_collection.heap.size` для `gen2` растёт ступеньками и не возвращается. С `fix`: `live` стоит на месте около 0 MB.

### Вариации (меняй один фактор)

- **A. Отписка.** `dotnet run -c Release -- fix` в `LeakFix` — live set плоский. Это и есть фикс: подписка в конструкторе/`OnInitialized` ↔ отписка в `Dispose`/`OnDisposed`.
- **B. Лямбда вместо метода.** Подпиши `Publisher.Changed += () => subscriber.OnChanged();`. Утечка сохранится, но цепочка `gcroot` станет длиннее: `Action → <>c__DisplayClass… → Subscriber` (closure из [[01--decompile-c-to-il|Лабы 01]]). Отписаться от такой лямбды уже нельзя, не сохранив делегат в переменную.
- **C. Weak event.** Храни в publisher `List<WeakReference<Subscriber>>` (или `ConditionalWeakTable`) вместо делегатов — в дампе `gcroot` по Subscriber вернёт `Found 0 unique roots`, и полная сборка их уберёт. Цена — проверка `TryGetTarget` при каждом вызове и «тихо пропавшие» подписчики.
- **D. Утечка не там.** Замени `byte[1024]` на `Marshal.AllocHGlobal(1024)` без освобождения: process memory растёт, а `GC Heap bytes` в gcdump — нет. Native-утечку gcdump не видит; нужен `dotnet-counters` (`dotnet.process.memory.working_set` vs `dotnet.gc.last_collection.memory.committed_size`) и native-инструменты.

### Troubleshooting

- **Программа «зависла» на старте** — это O(n²) `+=`, подожди (на быстрой машине ~30 с). Для итераций уменьши число до 20 000.
- **`gcroot` долго думает** — первый вызов строит кэш корней (`Caching GC roots, this may take a while`), последующие — быстрые.
- **`dumpheap -type Subscriber` выводит 100 000 строк** — используй `dumpheap -type Subscriber -short | Select-Object -First 5` в обычном shell после `-c`, либо `dumpheap -stat`.
- **`Found 0 unique roots`** на объекте из `dumpheap` без `-live` — объект уже мёртв (ждёт сборки). Бери адреса из `dumpheap -live` или после полной сборки.
- **Дамп огромный** — `dotnet-dump collect --type Heap` (только managed heap и нужное для SOS) или сразу `dotnet-gcdump`.

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, Windows x64):*

**Наблюдение.** После полной сборки живы ~114 MB: 100 000 `Subscriber`, 100 001 `byte[]`, 100 001 `Action`, 1 массив-invocation list ~1 MB. `gcroot` от любого Subscriber даёт ровно один корень — strong handle на хранилище static-полей → `Publisher.Changed`. С отпиской live set не растёт.

**Механизм.** GC собирает только недостижимое. Static-поля — корни на всё время жизни AppDomain/ALC (их хранилище удерживается strong handle'ом runtime). `event` — это приватное поле-делегат + `add/remove`; `+=` создаёт новый мультикаст-делегат, invocation list которого содержит делегаты с `_target` = подписчик. Пока publisher жив (а static — жив всегда), жив весь граф: подписчик → его payload. Сборщик здесь ни при чём — это логическая утечка: код держит ссылку, которая ему не нужна.

**Альтернативные объяснения.** Большой working set без роста live set — не утечка (GC budget, фрагментация LOH, Server GC). Рост `GC Heap bytes` между двумя gcdump при стабильной нагрузке — утечка; сравнивай **два** снимка с интервалом (PerfView умеет diff двух `.gcdump`).

**Где это встречается.** ASP.NET Core: singleton-сервис с событием, на который подписываются scoped-сервисы; `IOptionsMonitor.OnChange` без `Dispose` возвращённого токена; static `ConcurrentDictionary` как «кэш» без вытеснения; `MemoryCache` без лимита; таймеры (`System.Threading.Timer` держит callback). Umbraco: подписка на notifications/события в компоненте, который пересоздаётся.

## Связи

- [[03 — Garbage Collector/Topics/memory-leaks|Memory Leaks]] · [[03 — Garbage Collector/Topics/gc-roots|GC Roots]] · [[03 — Garbage Collector/Topics/weak-references|Weak References]] · [[03 — Garbage Collector/Topics/idisposable-and-iasyncdisposable|IDisposable и IAsyncDisposable]]
- [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/dotnet-gcdump|dotnet-gcdump]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]] · [[08 — Performance Engineering/Topics/memory-profiling|Memory Profiling]] · [[08 — Performance Engineering/Topics/dotnet-counters|dotnet-counters]] · [[08 — Performance Engineering/Topics/production-performance-troubleshooting|Production Troubleshooting]]
- [[02 — Memory Management/Topics/native-memory|Native Memory]] (вариация D)
- Прикладное: в курсах Метапрограммирование/HPDP отдельного урока по утечкам нет; ближайшее — владение буферами в [[Метапрограммирование и Zero-Allocation в .NET — курс/02 — Memory, владение буферами и ReadOnlySequence|Memory и владение буферами]]
- Соседние лабы: [[02--object-header-and-methodtable|02 — SOS и layout]] · [[05--gc-generations|05 — GC Generations]] · [[15--profile-asp-net-core-api|15 — Profile ASP.NET Core API]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Найдена и записана цепочка `gcroot` root → Publisher.Changed → invocation list → Action → Subscriber.
- [ ] Объяснено, почему цикл подписки работает O(n²).
- [ ] Фикс (вариация A) подтверждён плоским live set; выполнена ещё одна вариация (B, C или D).
