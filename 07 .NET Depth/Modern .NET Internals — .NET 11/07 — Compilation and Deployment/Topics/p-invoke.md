---
title: "P/Invoke"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# P/Invoke

> [!summary] Коротко
> P/Invoke (`[DllImport]`) — объявление `static extern` метода, который runtime при первом вызове связывает с экспортом нативной библиотеки. Между вызывающим кодом и нативной функцией runtime вставляет **IL-стаб маршалинга** (генерируется в рантайме и JIT'ится) или, для blittable-сигнатур, **inline-переход** прямо в код вызывающего. Цена первого вызова — загрузка библиотеки + генерация стаба; цена каждого — маршалинг + GC-переход. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Для нового кода стандарт — `[LibraryImport]` (AOT-совместимо, маршалинг виден в исходниках). Знать механику `DllImport` нужно для аудита существующих обёрток (их много в legacy и NuGet) и понимания, почему «тонкая» интероп-обёртка может стоить микросекунды на вызов.

## 1. Что это такое

```csharp
[DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);
```

Метаданные: метод с флагом `pinvokeimpl` и строкой в таблице **ImplMap** (имя модуля из ModuleRef, имя точки входа, флаги CharSet/CallConv/SetLastError/BestFitMapping). Тела IL нет. Параметры `DllImport`: `EntryPoint`, `CharSet` (по умолчанию `Ansi`), `CallingConvention` (по умолчанию `Winapi` = stdcall на x86 Windows, иначе платформенный), `SetLastError`, `ExactSpelling`, `PreserveSig`.

Контракт: семантика маршалинга (что копируется, что пинится, кто освобождает). Implementation detail: форма стаба, inlining перехода, кэширование.

## 2. Зачем это нужно

- Понимать стоимость и поведение существующих обёрток (Win32, libc, SQLite, OpenSSL в `System.Security.Cryptography.Native`).
- Отлаживать: `EntryPointNotFoundException` (ExactSpelling/суффиксы A/W, C++ mangling), неправильный `CharSet` (кракозябры), потерянный `GetLastError` (вызов `Marshal.GetLastWin32Error` без `SetLastError=true` или после другого вызова).
- Симптомы производительности: высокий CPU в `IL_STUB_PInvoke` в профиле; первые вызовы медленные (загрузка + генерация стаба).

## 3. Как работает под капотом

**Первый вызов:**
1. Метод имеет `NDirectMethodDesc`; его entry point указывает на `NDirectImportThunk`.
2. Runtime разрешает библиотеку (`NDirect::LoadNativeLibrary`): callbacks `SetDllImportResolver` → `AssemblyLoadContext.LoadUnmanagedDll` → probing (варианты имени, `deps.json`, папка приложения, `DllImportSearchPath`) → `AssemblyLoadContext.ResolvingUnmanagedDll` event. Хэндл кэшируется.
3. Поиск экспорта (`GetProcAddress`/`dlsym`); на Windows при `CharSet.Unicode`/`Auto` без `ExactSpelling` пробуется суффикс `W`/`A`.
4. Если сигнатура требует маршалинга — генерируется **IL-стаб** (`ILStubClass.IL_STUB_PInvoke`): IL на маршалинг аргументов (конвертация строк, пиннинг, `SafeHandle.DangerousAddRef`), `calli` на нативный адрес, обратный маршалинг, `SetLastError`-обработка. Стаб JIT'ится и кэшируется по сигнатуре (`ILStubCache`).

**Каждый вызов:**
- **Inlined P/Invoke:** если сигнатура blittable и не требует стаба (и метод вызывающего не в try-регионе ряда видов ⚠️), JIT встраивает переход прямо в вызывающий метод: заполнение `InlinedCallFrame` (для stack walk'а), переключение GC-режима, `call [indirection cell]`, возврат режима + проверка `g_TrapReturningThreads`. Без отдельного стаба.
- Иначе — вызов через IL-стаб (сам стаб также содержит inline-переход).

**Маршалинг по умолчанию (`DllImport`, runtime marshalling):**

| Managed | Native по умолчанию |
|---|---|
| `string` (CharSet.Ansi) | `char*` ANSI на Windows, **UTF-8 на Unix**, копия |
| `string` (CharSet.Unicode) | `wchar_t*` UTF-16; на Windows может пиниться без копии |
| `bool` | 4-байтный `BOOL` (`UnmanagedType.Bool`) |
| `char` | 1-байт ANSI (при CharSet.Ansi) |
| `int[]` | указатель на запиненный массив (In по умолчанию; Out требует `[Out]`) |
| `StringBuilder` | буфер с копированием туда-обратно (дорого) |
| `ref struct`/`ref T` (blittable) | указатель на пиненную память |
| class с `StructLayout` | копия (по умолчанию In) |

`[assembly: DisableRuntimeMarshalling]` (.NET 7) — запрещает runtime-маршалинг non-blittable типов: всё должно быть blittable (или обработано `LibraryImport`), плюс отключаются некоторые проверки ⚠️.

**Native AOT / R2R:** в AOT стабы генерируются ILC заранее; в R2R стабы для blittable-сигнатур могут быть предкомпилированы ⚠️, остальные генерируются в рантайме.

## 4. История и сравнение платформ

- **.NET Framework 1.0:** P/Invoke + CAS (`SuppressUnmanagedCodeSecurity` для ускорения — убирал stack walk проверки прав).
- **.NET Framework 2.0:** IL-стабы частично, `SafeHandle`.
- **.NET Framework 4.0+:** IL-стабы для всех P/Invoke на x64 ⚠️.
- **.NET Core:** кроссплатформенность, ANSI = UTF-8 на Unix, `NativeLibrary`, удалён CAS.
- **.NET 5:** `SuppressGCTransition`, function pointers как альтернатива.
- **.NET 7:** `LibraryImport`, `DisableRuntimeMarshalling`, анализатор SYSLIB1054 «используйте LibraryImport».
- **.NET 11:** исправлены ошибки маршалинга массивов ([runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)).

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;

static class Native
{
    // Blittable сигнатура → inlined P/Invoke, без IL-стаба
    [DllImport("kernel32", ExactSpelling = true)]
    public static extern uint GetCurrentThreadId();

    // Non-blittable: строка + SetLastError → IL-стаб с маршалингом
    [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)]
    public static extern uint GetFileAttributesW(string path);

    // Очень короткая функция без блокировок: можно убрать GC-переход
    [DllImport("kernel32", ExactSpelling = true), SuppressGCTransition]
    public static extern uint GetTickCount();
}

Console.WriteLine(Native.GetCurrentThreadId());
uint attrs = Native.GetFileAttributesW(@"C:\does-not-exist");
if (attrs == uint.MaxValue)
    Console.WriteLine($"error {Marshal.GetLastPInvokeError()}"); // 2 = ERROR_FILE_NOT_FOUND
Console.WriteLine(Native.GetTickCount());
```

IL вызывающего — обычный `call uint32 Native::GetCurrentThreadId()`; метаданные метода — `pinvokeimpl("kernel32" winapi)`. Наблюдение: `$env:DOTNET_JitDisasm="<Main>$"`, `$env:DOTNET_JitStdOutFile="jit.txt"` — для `GetCurrentThreadId` виден inline-переход (запись фрейма, `call [...]`, проверка trap), для `GetFileAttributesW` — вызов `IL_STUB_PInvoke`; `DOTNET_JitDisasm=IL_STUB*` ⚠️ покажет сам стаб. Для `GetTickCount` — вызов без переключения режима.

## 6. Схема

```mermaid
flowchart TB
    CALL["call extern method"] --> FIRST{"First call?"}
    FIRST -- yes --> LOAD["Resolve library: resolver → ALC → probing"]
    LOAD --> EXP["dlsym / GetProcAddress, A/W suffix"]
    EXP --> BL{"Blittable signature?"}
    BL -- yes --> INL["JIT inlines transition into caller"]
    BL -- no --> STUB["Generate IL_STUB_PInvoke → JIT → ILStubCache"]
    FIRST -- no --> BL2{"Inlined?"}
    BL2 -- yes --> INL
    BL2 -- no --> STUB
    INL --> NAT["Native code in preemptive mode"]
    STUB --> NAT
```

## 7. Частые ошибки

- `Marshal.GetLastWin32Error()` без `SetLastError = true` — значение от случайного предыдущего вызова runtime. С .NET 6 — `Marshal.GetLastPInvokeError()`.
- `CharSet` по умолчанию `Ansi` для Windows API с `W`-версиями — потеря Unicode.
- `StringBuilder` для выходных строк в горячем пути — двойные копии; используй `Span<char>`/`char*` буфер.
- C++ функции без `extern "C"` — mangled имена, `EntryPointNotFoundException`.
- 32/64-бит несоответствие (`long` в C на Windows = 32 бита, на Linux x64 = 64 бита) — используй `CLong`/`CULong` (.NET 6) или `nint`.
- `[In, Out]` по умолчанию не применяется к массивам/классам — изменения из натива не видны.

## 8. Применение в проектах

- **ASP.NET Core:** криптография, сжатие (`System.IO.Compression.Native`), сокеты — уже P/Invoke внутри BCL; свои P/Invoke в запросах — только blittable и короткие.
- **Микросервисы:** обёртки над нативными SDK (ML, медиа, железо) — изолируй в одном проекте с тестами на каждый RID, CI-матрицей `win-x64`/`linux-x64`/`linux-arm64`.
- **Umbraco:** редко нужен напрямую; встречается в пакетах обработки изображений и в Windows-специфичных интеграциях (IIS, Windows Auth — через BCL) ⚠️.

## 9. Практическое задание

1. Запусти пример; сними JIT disasm и найди inline-переход vs вызов стаба.
2. BenchmarkDotNet: `GetCurrentThreadId` через `DllImport`, `LibraryImport`, function pointer, `SuppressGCTransition`, `Environment.CurrentManagedThreadId` (managed) — `[DisassemblyDiagnoser]`.
3. Объяви ту же функцию с `bool` без `MarshalAs` против 1-байтового C `bool` (своя C-библиотека) — воспроизведи ошибку.
4. Через `dotnet-trace` с Interop keyword ⚠️ найди события `ILStubGenerated` при первых вызовах.

## 10. Senior/Lead вопросы

- Когда JIT встраивает P/Invoke-переход, а когда нужен IL-стаб?
- Почему `bool` и `string` — источники ошибок при маршалинге?
- Что делает `SetLastError=true` и почему нельзя вызвать `GetLastError` напрямую через P/Invoke?
- Как проверить, что ваш P/Invoke корректен на всех целевых RID?

## 11. Официальные источники

- [Platform Invoke (P/Invoke)](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/pinvoke)
- [Type marshalling](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/type-marshalling)
- [Disabled runtime marshalling](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/disabled-marshalling)
- [BOTR: CLR ABI / P/Invoke](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/botr/clr-abi.md)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/native-interop]] · [[07 — Compilation and Deployment/Topics/libraryimport]]
- [[02 — Memory Management/Topics/native-memory]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю путь первого вызова: resolve → export → stub.
- [ ] Показал в disasm inlined transition и IL-стаб.
- [ ] Знаю таблицу маршалинга по умолчанию и её ловушки.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
