---
title: "02 — Object Header and MethodTable"
status: not-started
difficulty: hands-on
estimated_hours: 2.0
week: 2
tags: [dotnet-internals, lab]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Лабораторная 02: Object Header and MethodTable

> [!summary] Цель
> Своими глазами увидеть устройство объекта в managed heap на x64: **object header** (4 байта значимых + 4 байта padding) → **MethodTable\*** (на него указывает ссылка) → поля в порядке, выбранном runtime. Пронаблюдать три состояния header'а — identity hash, thin lock, SyncBlock — сначала из самой программы (unsafe-чтение), затем в дампе через SOS (`dumpobj`, `dumpmt -md`, `syncblk`, `d`).

## Условия

- .NET 11 SDK, x64 (проверено: Windows 11 x64, runtime 11.0.1). На arm64 layout тот же по смыслу (64-битный), на x86 — header и указатели по 4 байта, все смещения другие.
- `dotnet-dump`: `dotnet tool install -g dotnet-dump` (проверено с 10.0.750501 — tools версии 10 работают с runtime 11).
- Release. Unsafe-чтение header'а — только для обучения: адрес объекта может измениться после любого GC.

## Код

`LayoutLab.csproj`:

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AllowUnsafeBlocks>true</AllowUnsafeBlocks>
  </PropertyGroup>
</Project>
```

`Program.cs`:

```csharp
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;

// --- 1. Размеры: value type vs reference type --------------------------------
Console.WriteLine($"Unsafe.SizeOf<SmallStruct>()  = {Unsafe.SizeOf<SmallStruct>()}");
Console.WriteLine($"Unsafe.SizeOf<PaddedStruct>() = {Unsafe.SizeOf<PaddedStruct>()}");
Console.WriteLine($"Marshal.SizeOf<PaddedStruct>()= {Marshal.SizeOf<PaddedStruct>()}  (interop layout)");
Console.WriteLine($"Unsafe.SizeOf<Payload>()      = {Unsafe.SizeOf<Payload>()}  (size of the REFERENCE, not the object)");

// --- 2. Четыре объекта с разным состоянием header ---------------------------
var plain   = new Payload { X = 1 };          // header пуст
var hashed  = new Payload { X = 2 };          // в header — identity hash
var locked  = new Payload { X = 3 };          // thin lock держит другой поток
var both    = new Payload { X = 4 };          // hash + lock -> sync block

_ = RuntimeHelpers.GetHashCode(hashed);
_ = RuntimeHelpers.GetHashCode(both);

var lockTaken = new ManualResetEventSlim();
var release   = new ManualResetEventSlim();
var holder = new Thread(() =>
{
    lock (locked)                              // Monitor.Enter -> thin lock в header
    lock (both)                                // header уже занят hash'ем -> inflate в SyncBlock
    {
        lockTaken.Set();
        release.Wait();
    }
}) { IsBackground = true, Name = "LockHolder" };
holder.Start();
lockTaken.Wait();

// --- 3. MethodTable pointer = первое слово объекта = TypeHandle.Value ----------
unsafe
{
    foreach (var (name, obj) in new[] { ("plain", plain), ("hashed", hashed), ("locked", locked), ("both", both) })
    {
        object o = obj;
        nint objRef = *(nint*)Unsafe.AsPointer(ref o);        // адрес объекта (может сдвинуться после GC!)
        nint mt     = *(nint*)objRef;                           // слово по адресу объекта = MethodTable*
        uint header = *(uint*)(objRef - 4);                     // header DWORD: 4 байта прямо перед MT (на x64 перед ним ещё 4 байта padding)
        Console.WriteLine($"{name,-7} obj=0x{objRef:X}  MT=0x{mt:X}  header=0x{header:X8}");
    }
}
Console.WriteLine($"typeof(Payload).TypeHandle.Value = 0x{typeof(Payload).TypeHandle.Value:X}");
Console.WriteLine($"LockHolder ManagedThreadId = {holder.ManagedThreadId}");
Console.WriteLine($"PID {Environment.ProcessId}. Take a dump, then press Enter to exit.");
Console.ReadLine();
release.Set();
GC.KeepAlive(plain); GC.KeepAlive(hashed);

#pragma warning disable CS0649 // поля нужны только для layout
struct SmallStruct  { public int A; public int B; }
struct PaddedStruct { public byte Flag; public long Value; public byte Flag2; }
sealed class Payload { public int X; public object? Ref; public long Stamp; }
```

## Команды

**Windows PowerShell** (два окна):

```powershell
# Окно 1
dotnet new console -n LayoutLab -f net11.0; cd LayoutLab   # заменить файлы
dotnet run -c Release                                       # НЕ нажимать Enter

# Окно 2 (PID и адреса — из вывода окна 1)
dotnet-dump collect -p <PID> -o layout.dmp
dotnet-dump analyze layout.dmp
> dumpheap -type Payload            # адреса и Size всех Payload
> dumpobj <addr plain>              # поля, их Offset и MT полей
> dumpmt -md <MT>                   # BaseSize, число методов, MethodDesc table
> dumpobj <addr both>
> syncblk                           # таблица SyncBlock'ов
> dd <addr both - 4> -c 4           # сырая память: header DWORD + MT (адрес вычисли руками!)
> dq <addr both - 8> -c 3
> objsize <addr plain>
> exit
```

**Linux (bash):**

```bash
dotnet run -c Release &          # или во втором терминале
dotnet-dump ps                    # найти PID
dotnet-dump collect -p <PID> -o layout.dmp
dotnet-dump analyze layout.dmp -c "dumpheap -type Payload" -c "syncblk" -c "exit"
```

## Ход эксперимента

1. **Размеры.** Вывод программы: `SmallStruct = 8`, `PaddedStruct = 24`, `Marshal.SizeOf<PaddedStruct> = 24`, `Unsafe.SizeOf<Payload> = 8`. Для класса `Unsafe.SizeOf<T>` возвращает размер *ссылки*. `PaddedStruct` раздут: `byte` (1) + 7 padding + `long` (8) + `byte` (1) + 7 padding — struct по умолчанию `LayoutKind.Sequential`, runtime не переставляет поля.
2. **Четыре объекта, одинаковый MT.** Все 4 строки показывают одинаковый `MT=0x7FF…` и он совпадает с `typeof(Payload).TypeHandle.Value`. Адреса объектов отличаются ровно на `0x28` (40 байт) — это размер экземпляра, объекты аллоцированы подряд в allocation context потока.
3. **Header.** Ожидаемая форма (значения hash/thread id у тебя будут другими):
   - `plain   header=0x00000000` — пустой header.
   - `hashed  header=0x0E1B46D2` — установлены биты `0x08000000` (IS_HASH_OR_SYNCBLKINDEX) и `0x04000000` (IS_HASHCODE), младшие 26 бит — сам identity hash.
   - `locked  header=0x00000004` — **thin lock**: младшие 10 бит = `ManagedThreadId` владельца (сравни со строкой `LockHolder ManagedThreadId = 4`), биты 10–15 — счётчик рекурсии.
   - `both    header=0x08000001` — бит IS_HASH_OR_SYNCBLKINDEX без IS_HASHCODE → младшие биты = **индекс SyncBlock** (1). Hash и lock не помещаются в одно слово, поэтому runtime «надул» (inflate) header в запись SyncBlock table, куда переехали и hash, и состояние монитора.
4. **dumpheap.** `dumpheap -type Payload` — 4 строки `Size 40` с тем же MT. Внимание: фильтр — подстрока, поэтому в список попадёт и `System.ValueTuple<System.String, Payload>[]` (массив из `foreach`). Точнее: `dumpheap -mt <MT>`.
5. **dumpobj.** Ключевая таблица `Fields`: `Ref` на Offset `8`, `Stamp` на `10`, `X` на `18` (hex). Порядок в исходнике был `X, Ref, Stamp` — runtime (auto layout для классов) ставит сначала ссылки (GC проще сканировать непрерывный блок указателей), затем поля по убыванию размера. Offset в SOS считается от адреса объекта, т.е. от MT-слова: `+0` MT, `+8` первое поле. Итог `8 header + 8 MT + 8 Ref + 8 Stamp + 4 X + 4 padding = 40`.
6. **dumpmt -md.** `BaseSize: 0x28`, `Has GC Pointers: true`, `Number of Methods: 5`, затем MethodDesc Table: 4 унаследованных метода `System.Object` (`Finalize`, `ToString`, `Equals`, `GetHashCode`) со слотами 0–3 и `Payload..ctor()` с пометкой `JIT` — колонка показывает, скомпилирован ли метод. Это и есть vtable: слоты унаследованы от `Object`, их MethodDesc'и принадлежат `System.Object`.
7. **syncblk.** Одна строка: `Index 1`, `MonitorHeld 1`, `Recursion 1`, owning thread (OS id) и `SyncBlock Owner` = адрес `both`. Index совпадает с младшими битами header'а `0x08000001`.
8. **Сырая память.** SOS не принимает выражения вида `addr-4` — вычти сам. `dd <both-4> -c 4` → `08000001 717b2c38 00007ffd 00000000`: header DWORD, затем две половины MT-указателя (little-endian). `dq <both-8> -c 3` → `0800000100000000 00007ffd717b2c38 …` — видно, что header занимает старшую половину 8-байтового слота.

### Вариации (меняй один фактор)

- **A. `System.Threading.Lock` (.NET 9+).** Замени `lock (locked)` на `private static readonly Lock _gate = new();` и `lock (_gate)`. Header у `locked` останется `0x00000000`: новый `Lock` хранит состояние в собственных полях и вообще не трогает header/SyncBlock.
- **B. Порядок полей в struct.** Объяви `PaddedStruct { long Value; byte Flag; byte Flag2; }` — размер станет 16. Затем верни порядок и добавь `[StructLayout(LayoutKind.Auto)]` — сравни `Unsafe.SizeOf` и посмотри, что `Marshal.SizeOf` для Auto-struct бросает исключение (не blittable для interop).
- **C. Строка и массив.** Добавь `var s = new string('x', 10); var arr = new int[10];` и в дампе сделай `dumpobj` + `dumpmt`: у массивов и строк есть `ComponentSize` (4 и 2), размер = `BaseSize + Length × ComponentSize` (с округлением до 8).

### Troubleshooting

- **`Unrecognized command or argument`** на `dd addr-8 …` — выражения не поддерживаются, адрес считай вручную (калькулятор в режиме hex).
- **Адреса в выводе программы и в дампе разные** — между печатью и дампом прошёл GC с compaction (в этой программе маловероятно). Доверяй `dumpheap`.
- **`dotnet-dump collect` — access denied (Linux)** — процесс должен принадлежать тому же пользователю; в контейнере нужен `SYS_PTRACE` или shared `/tmp` для diagnostic socket.
- **`locked` показывает 0** — поток `LockHolder` не успел войти в lock; код ждёт `lockTaken`, проверь, что не удалил это ожидание.
- **CS0227 Unsafe code** — забыт `<AllowUnsafeBlocks>`.

## Ожидаемый разбор

*Пример заполненного разбора (runtime 11.0.1, Windows x64):*

**Наблюдение.** Экземпляр `Payload` с тремя полями весит 40 байт, из них 16 — накладные расходы (header + MT), 4 — padding. Ссылка на объект указывает на MT-слово, header лежит *перед* ним (offset −4 значимые биты). Состояние header'а меняется без изменения размера объекта: пусто → hash (`0x0C…`) → thin lock (thread id) → SyncBlock index (`0x08000001`) + запись в `syncblk`.

**Механизм.** Каждый reference-объект CoreCLR = `[ObjHeader][MethodTable*][fields…]`. MethodTable — runtime-описание типа (BaseSize, флаги, vtable слоты, указатель на EEClass и модуль); ровно его возвращает `Type.TypeHandle.Value`, и именно через него выполняется `callvirt`, `isinst`, GC-сканирование. Header — 32-битное многоцелевое слово: thin lock (быстрый путь `Monitor.Enter` — CAS на header без аллокаций), identity hash (ленивый, пишется при первом `RuntimeHelpers.GetHashCode`/`object.GetHashCode`) или индекс SyncBlock, если нужно больше одного состояния либо есть contention/`Monitor.Wait`. SyncBlock живёт в неуправляемой таблице, поэтому `lock` на объект с уже вычисленным hash'ем дороже первого `lock` на «чистый» объект.

**Альтернативные объяснения.** Разница 40 байт между адресами — не доказательство размера (между объектами мог оказаться другой объект); подтверждение — `Size 40` в `dumpheap` и `BaseSize 0x28` в `dumpmt`.

**Практический вывод.** Минимальный объект на x64 — 24 байта даже без полей; миллион мелких DTO — это ~16 МБ одних заголовков. `lock(this)`/lock на объекты, которые кто-то хэширует (ключи словарей), провоцирует SyncBlock; в новом коде — `System.Threading.Lock`.

## Связи

- [[01 — CLR Architecture/Topics/object-header|Object Header]] · [[01 — CLR Architecture/Topics/methodtable|MethodTable]] · [[01 — CLR Architecture/Topics/methoddesc|MethodDesc]] · [[01 — CLR Architecture/Topics/type-system|Type System]]
- [[02 — Memory Management/Topics/object-memory-layout|Object Memory Layout]] · [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]] · [[02 — Memory Management/Topics/value-types-vs-reference-types|Value vs Reference Types]] · [[02 — Memory Management/Topics/unsafe-api|Unsafe API]]
- [[05 — Threading and Concurrency/Topics/monitor|Monitor]] · [[05 — Threading and Concurrency/Topics/system-threading-lock|System.Threading.Lock]]
- [[08 — Performance Engineering/Topics/dotnet-dump|dotnet-dump]] · [[08 — Performance Engineering/Topics/sos-debugging|SOS Debugging]]
- Прикладное: [[Метапрограммирование и Zero-Allocation в .NET — курс/05 — Reflection — устройство и цена|Reflection — устройство и цена]] (RuntimeTypeHandle/MethodTable со стороны API)
- Следующая лаба с дампами: [[06--diagnose-memory-leak|Лаба 06 — Diagnose Memory Leak]]
- [[00 — Dashboard]] · [[06 — Async Internals/00 — Async Internals]] · [[08 — Performance Engineering/00 — Performance Engineering]]

## Критерии завершения

- [ ] Код собирается и запускается; команды и версии сохранены.
- [ ] Результат повторён и ограничения описаны.
- [ ] Назван механизм и способ его прямой проверки.
- [ ] Расшифрованы все 4 значения header (пусто / hash / thin lock / SyncBlock index) и сверены с `syncblk`.
- [ ] По `dumpobj` объяснён порядок полей и размер 40 байт.
- [ ] Выполнена хотя бы одна вариация (A, B или C).
