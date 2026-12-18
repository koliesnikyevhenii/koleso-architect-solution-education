---
title: "Native Interop"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Native Interop

> [!summary] Коротко
> Native interop — набор механизмов перехода между managed и native кодом: P/Invoke (`DllImport`/`LibraryImport`), function pointers (`delegate* unmanaged`), reverse P/Invoke (`[UnmanagedCallersOnly]`, делегаты-колбэки), COM (built-in, `ComWrappers`, COM source generator), загрузка библиотек (`NativeLibrary`) и экспорт функций из Native AOT. Каждый переход — смена **GC-режима потока** (cooperative ↔ preemptive), маршалинг данных и правила владения памятью. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> Interop — это **граница надёжности**: ошибка в нативном коде роняет весь процесс (нет изоляции исключений), а нативные зависимости делают артефакт RID-специфичным. Перед решением «вызываем C/C++ библиотеку in-process» сравните с sidecar-процессом/gRPC: изоляция сбоев и независимый деплой часто важнее микросекунд.

## 1. Что это такое

| Механизм | Направление | Где |
|---|---|---|
| `[DllImport]` | managed → native, стаб генерирует runtime | все версии |
| `[LibraryImport]` | managed → native, стаб генерирует source generator | .NET 7+ |
| `delegate* unmanaged[Cdecl]<int,int>` | managed → native по указателю | C# 9 / .NET 5+ |
| `Marshal.GetDelegateForFunctionPointer` | managed → native через делегат | все |
| `[UnmanagedCallersOnly]` | native → managed (без делегата) | .NET 5+ |
| `Marshal.GetFunctionPointerForDelegate` | native → managed через делегат | все |
| Built-in COM (`[ComImport]`, RCW/CCW) | двусторонний COM | Windows, не AOT |
| `ComWrappers` / `[GeneratedComInterface]` | COM без runtime magic | .NET 5+ / .NET 8+ |
| `NativeLibrary.Load/TryGetExport/SetDllImportResolver` | загрузка и разрешение | .NET Core 3.0+ |
| Native AOT `NativeLib=Shared` + `UnmanagedCallersOnly(EntryPoint=...)` | .NET как нативная библиотека | .NET 7+ |
| C++/CLI | смешанные сборки | только Windows, не AOT |

## 2. Зачем это нужно

- Вызов ОС API (Win32, libc, `io_uring` ⚠️), драйверов, SDK устройств (камеры, PLC, ESP32 через serial-библиотеки), высокопроизводительных C-библиотек (SQLite, libsodium, ONNX Runtime, llama.cpp).
- Встраивание .NET-логики в нативные приложения (Native AOT shared library).
- Симптомы: `DllNotFoundException` в контейнере (нет `.so` или его зависимостей, `ldd`), `EntryPointNotFoundException` (name mangling C++), `AccessViolationException`/падение процесса без managed-стека, deadlock GC при долгом нативном вызове с `SuppressGCTransition`, утечки нативной памяти, невидимые в GC-метриках.

## 3. Как работает под капотом

**GC-режимы потока.** Managed-поток в **cooperative** режиме: GC может начать сборку только когда все такие потоки дойдут до safe point. Перед нативным вызовом стаб переводит поток в **preemptive** (`Thread::m_fPreemptiveGCDisabled = 0`) — GC может идти параллельно, нативный код не трогает managed-объекты (кроме запиненных). После возврата — обратный переход с проверкой «не идёт ли GC suspension» (`g_TrapReturningThreads`) — если идёт, поток ждёт. Стоимость перехода — единицы–десятки наносекунд ⚠️.

**`[SuppressGCTransition]`** (.NET 5+) убирает переходы для очень коротких нативных функций (без блокировок, колбэков и syscall'ов дольше ~1 µs) — иначе GC будет ждать нативный код (рост пауз всего процесса).

**Маршалинг:**
- **Blittable** типы (`int`, `double`, `IntPtr`, struct'ы только из blittable полей с `LayoutKind.Sequential`) передаются как есть; массивы blittable — пинятся.
- **Non-blittable** (`string`, `bool`, `char`, массивы ссылок, классы) — копируются/конвертируются стабом; `bool` по умолчанию 4-байтный Win32 `BOOL`!
- Владение памятью: кто аллоцировал, тот освобождает (`CoTaskMemAlloc`/`Marshal.FreeCoTaskMem`, `NativeMemory.Alloc/Free`).

**SafeHandle** — managed-обёртка с ref-count'ом и critical finalizer: гарантирует закрытие хэндла и защищает от handle-recycling атак (стаб делает `DangerousAddRef/Release` вокруг вызова).

**Загрузка библиотек:** `NativeLibrary`/P/Invoke пробуют варианты имени (`foo`, `foo.dll`, `libfoo.so`, `libfoo.dylib`), пути: директория приложения, `deps.json` (`runtimes/<rid>/native/`), системные пути (`LD_LIBRARY_PATH`, PATH). `DllImportSearchPath` и `SetDllImportResolver` переопределяют поиск.

**Native AOT:** стабы генерируются на этапе компиляции; `DirectPInvoke` + `NativeLibrary` items позволяют статически слинковать `.lib/.a` в бинарник (без `dlopen`).

## 4. История и сравнение платформ

- **.NET Framework:** P/Invoke + мощный built-in COM interop, C++/CLI (mixed mode), CAS-проверки `SuppressUnmanagedCodeSecurity`.
- **.NET Core 1–3:** кроссплатформенный P/Invoke, COM только на Windows, `NativeLibrary` (3.0).
- **.NET 5:** function pointers, `UnmanagedCallersOnly`, `SuppressGCTransition`, `ComWrappers`.
- **.NET 6:** `NativeMemory`.
- **.NET 7:** `LibraryImport` source generator, `DisableRuntimeMarshalling`, Native AOT exports.
- **.NET 8:** COM source generator (`[GeneratedComInterface]`).
- **.NET 11:** исправлен маршалинг массивов к нативному коду; WebAssembly: прямой маршалинг `float[]`/`Span<float>` в JS ([runtime what's new](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)).

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;

// Function pointer на экспорт нативной библиотеки — без делегата и без маршалинга
// На Linux "libc.so" часто linker script — грузим версионированное имя glibc
nint lib = NativeLibrary.Load(OperatingSystem.IsWindows() ? "kernel32" : "libc.so.6");
nint export = NativeLibrary.GetExport(lib, OperatingSystem.IsWindows() ? "GetCurrentProcessId" : "getpid");

unsafe
{
    var getPid = (delegate* unmanaged<int>)export;
    Console.WriteLine($"pid via fnptr = {getPid()} / Environment = {Environment.ProcessId}");
}

// Reverse P/Invoke: функция, которую может вызвать натив (адрес передаётся как колбэк)
unsafe
{
    delegate* unmanaged<int, int> cb = &Callbacks.Twice;
    Console.WriteLine($"callback ptr = 0x{(nint)cb:X}");
}

static class Callbacks
{
    [UnmanagedCallersOnly]
    public static int Twice(int x) => x * 2; // нельзя вызывать из managed напрямую
}
```

Требуется `<AllowUnsafeBlocks>true</AllowUnsafeBlocks>`. Наблюдение: `DOTNET_JitDisasm=<Main>$` ⚠️ покажет вызов через указатель, обрамлённый inline-фреймом и переходом GC-режима (inlined P/Invoke transition: запись в `InlinedCallFrame`, сброс флага preemptive, проверка trap после call). Форма зависит от ОС/арх/версии.

## 6. Схема

```mermaid
sequenceDiagram
    participant M as Managed code (cooperative)
    participant S as Stub / inlined transition
    participant N as Native function
    participant GC as GC
    M->>S: call with args
    S->>S: marshal args, pin buffers, SafeHandle AddRef
    S->>S: switch to preemptive mode
    S->>N: native call
    GC-->>GC: may run during native call
    N-->>S: return
    S->>S: back to cooperative, wait if GC suspension pending
    S->>S: unmarshal results, Release handles, GetLastError
    S-->>M: return
```

## 7. Частые ошибки

- `bool` без `[MarshalAs]` при нативном `bool`(1 байт) — мусор в старших байтах.
- Передать делегат как колбэк и не удержать ссылку — GC соберёт делегат, натив вызовет мёртвый thunk → краш.
- Запинить буфер (`fixed`) и отдать указатель нативу, который использует его **после** возврата.
- `SuppressGCTransition` на функции, которая может блокироваться — паузы GC всего процесса.
- Забыть нативные зависимости для нужного RID в образе (Alpine/musl vs glibc) — `DllNotFoundException`.
- Ловить `AccessViolationException` — в .NET Core это не перехватывается (corrupted state), процесс падает.

## 8. Применение в проектах

- **ASP.NET Core:** interop в hot path запросов — только к проверенным библиотекам; долгие нативные вызовы не блокируют GC, но **блокируют поток ThreadPool** — выноси в выделенные потоки/очереди.
- **Микросервисы:** нативная зависимость фиксирует RID и базовый образ; ML-инференс (ONNX Runtime) или обработка видео часто лучше вынести в отдельный сервис для изоляции сбоев и масштабирования на GPU-узлах.
- **Umbraco:** обработка изображений (ImageSharp — managed, без interop; SkiaSharp/libvips — native) ⚠️; SQLite (native `e_sqlite3`) в dev-окружениях. Для edge/robotics-проектов vault — serial/GPIO через `System.Device.Gpio` (P/Invoke в libgpiod).

## 9. Практическое задание

1. Запусти пример на Windows и Linux (WSL/контейнер); сравни имена библиотек.
2. Бенчмарк: `Environment.ProcessId` (кэш), `DllImport getpid`, `LibraryImport getpid`, function pointer, `[SuppressGCTransition]` — с `[DisassemblyDiagnoser]`.
3. Напиши C-библиотеку (`gcc -shared -fPIC`) с колбэком; вызови её с `UnmanagedCallersOnly`-функцией; затем с делегатом, который не удерживаешь, + `GC.Collect()` в цикле → воспроизведи краш.
4. `dotnet-trace collect --providers Microsoft-Windows-DotNETRuntime:0x2000:5` ⚠️ (Interop keyword) — найди события генерации IL-стабов.

## 10. Senior/Lead вопросы

- Что происходит с GC-режимом потока при P/Invoke и почему это важно для пауз?
- Когда допустим `SuppressGCTransition`?
- Как вы примете решение: in-process interop vs отдельный нативный сервис?
- Как обеспечить нативные зависимости для разных RID в CI/CD?

## 11. Официальные источники

- [Native interoperability overview](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/)
- [Native interop best practices](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/best-practices)
- [Native library loading](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/native-library-loading)
- [ComWrappers / COM source generation](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/comwrappers-source-generation)
- [Native AOT: native libraries / exports](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/interop)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/p-invoke]] · [[07 — Compilation and Deployment/Topics/libraryimport]]
- [[02 — Memory Management/Topics/native-memory]] · [[02 — Memory Management/Topics/managed-and-unmanaged-resources]] · [[02 — Memory Management/Topics/unsafe-api]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу перечислить механизмы interop и когда какой выбрать.
- [ ] Объясняю GC-переходы и SafeHandle.
- [ ] Воспроизвёл баг с собранным делегатом-колбэком.
- [ ] Сформулировал критерии «in-process interop vs отдельный сервис».
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
