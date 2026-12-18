---
title: "LibraryImport"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 7
tags: [dotnet-internals, compilation-and-deployment, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# LibraryImport

> [!summary] Коротко
> `[LibraryImport]` (.NET 7+) — P/Invoke, в котором маршалинг генерирует **source generator** в compile time: на `static partial` метод генератор пишет C#-реализацию (конвертация аргументов, пиннинг, освобождение, last error), а внутри вызывает приватный `[DllImport]` с **полностью blittable** сигнатурой. Runtime не генерирует IL-стабы → быстрее первый вызов, AOT-совместимость, читаемый и отлаживаемый маршалинг. Часть темы [[07 — Compilation and Deployment/00 — Compilation and Deployment]].

> [!tip] Архитектору
> `LibraryImport` — стандарт для нового interop-кода и обязательное условие для Native AOT-совместимых библиотек с нативными вызовами. Политика: анализатор `SYSLIB1054` как warning → error в shared-библиотеках, миграция `DllImport` при касании кода.

## 1. Что это такое

```csharp
internal static partial class Native
{
    [LibraryImport("kernel32", EntryPoint = "GetFileAttributesW",
                   StringMarshalling = StringMarshalling.Utf16, SetLastError = true)]
    internal static partial uint GetFileAttributes(string path);
}
```

Требования: метод `static partial`, тип `partial`, `<AllowUnsafeBlocks>true</AllowUnsafeBlocks>` (генерируемый код использует указатели). Параметры атрибута: `EntryPoint`, `StringMarshalling` (`Utf8`, `Utf16`, `Custom` + `StringMarshallingCustomType`), `SetLastError`. Нет `CharSet`, `CallingConvention` (вместо него `[UnmanagedCallConv(CallConvs = [typeof(CallConvCdecl)])]`), `PreserveSig`, `BestFitMapping`.

Генератор — часть SDK (`Microsoft.Interop.LibraryImportGenerator`), работает на `ForAttributeWithMetadataName`.

## 2. Зачем это нужно

- **Native AOT/trimming:** маршалинг — обычный C#, ILC видит всё; runtime-генерация стабов не нужна.
- **Startup:** нет JIT-компиляции IL-стабов при первом вызове (полезно для CLI и serverless).
- **Корректность:** неоднозначные случаи — ошибки компиляции, а не тихий runtime-дефолт (например, `bool` требует явного `[MarshalAs(UnmanagedType.Bool | U1)]`; `string` — явного `StringMarshalling`).
- **Отладка:** можно шагнуть в сгенерированный код, увидеть копирования и аллокации.
- **Расширяемость:** собственные маршаллеры через `[CustomMarshaller]` вместо `ICustomMarshaler` (который требовал reflection).

## 3. Как работает под капотом

Для примера выше генератор (`obj/.../generated/Microsoft.Interop.LibraryImportGenerator/...LibraryImports.g.cs`) создаёт примерно:

```csharp
internal static partial uint GetFileAttributes(string path)
{
    int __lastError;
    uint __retVal;
    // Pin: UTF-16 string can be passed without copy
    fixed (void* __path_native = &global::System.Runtime.InteropServices.Marshalling.Utf16StringMarshaller.GetPinnableReference(path))
    {
        global::System.Runtime.InteropServices.Marshal.SetLastSystemError(0);
        __retVal = __PInvoke((ushort*)__path_native);
        __lastError = global::System.Runtime.InteropServices.Marshal.GetLastSystemError();
    }
    global::System.Runtime.InteropServices.Marshal.SetLastPInvokeError(__lastError);
    return __retVal;

    [DllImport("kernel32", EntryPoint = "GetFileAttributesW", ExactSpelling = true)]
    static extern unsafe uint __PInvoke(ushort* __path_native);
}
```
(упрощено; точный текст зависит от версии SDK)

Механика:
1. **Сигнатура внутреннего `DllImport` blittable** → JIT использует inlined P/Invoke-переход без IL-стаба (см. [[07 — Compilation and Deployment/Topics/p-invoke]]). Для гарантии генератор опирается на модель `DisableRuntimeMarshalling`-совместимых типов.
2. **Маршаллеры** — типы с атрибутом `[CustomMarshaller(managedType, MarshalMode, marshallerType)]`. Формы:
   - *stateless*: `ConvertToUnmanaged`/`ConvertToManaged`/`Free` (статические);
   - *stateful*: экземпляр с `FromManaged`, `ToUnmanaged`, `FromUnmanaged`, `ToManaged`, `Free`, опционально `BufferSize` + `Span<byte>` буфер в стеке (`stackalloc` для коротких строк — без аллокаций).
   - режимы `MarshalMode.ManagedToUnmanagedIn/Out/Ref`, `UnmanagedToManaged*`, `ElementIn/Out` (для массивов).
3. Встроенные маршаллеры: `Utf8StringMarshaller` (stateful `ManagedToUnmanagedIn` с stack-буфером ~256 байт ⚠️), `Utf16StringMarshaller`, `ArrayMarshaller<T, TUnmanaged>`, `SafeHandleMarshaller<T>`, `BStrStringMarshaller`.
4. `[MarshalUsing(typeof(MyMarshaller))]` на параметре/возврате выбирает маршаллер; `[NativeMarshalling]` на типе — маршаллер по умолчанию для типа.
5. Неподдерживаемые сценарии (например, `StringBuilder`, `[In, Out]` на классе с нестандартной семантикой) → диагностика `SYSLIB1051`, генератор оставляет fallback на runtime-маршалинг ⚠️ или требует переписать.

## 4. История и сравнение платформ

- **.NET Framework / Core до 6:** только `DllImport` + runtime IL-стабы; для AOT (.NET Native) — compile-time стабы внутри toolchain.
- **.NET 6:** `DllImportGenerator` в экспериментах (`runtimelab`).
- **.NET 7:** `LibraryImport` GA, `DisableRuntimeMarshalling`, анализатор `SYSLIB1054` (code fix конвертирует `DllImport`), BCL переведена на `LibraryImport`.
- **.NET 8:** `[GeneratedComInterface]`/`[GeneratedComClass]` — тот же подход для COM.
- **.NET 9–11:** улучшения генератора и маршаллеров ⚠️ (точные изменения — в release notes interop).
- **Native AOT:** `DllImport` тоже работает (ILC генерирует стабы), но `LibraryImport` даёт единообразие с JIT-режимом и меньше сюрпризов.

## 5. Пример C# / IL

```csharp
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.Marshalling;

internal static partial class Libc
{
    // UTF-8 строка: короткие пути маршалятся через stack-буфер без аллокаций
    [LibraryImport("libc", EntryPoint = "access", StringMarshalling = StringMarshalling.Utf8, SetLastError = true)]
    internal static partial int Access(string path, int mode);
}

internal static partial class Kernel32
{
    [LibraryImport("kernel32", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]                 // без этого — ошибка компиляции генератора
    internal static partial bool SetConsoleTitleW([MarshalAs(UnmanagedType.LPWStr)] string title);
}

// Собственный маршаллер: managed DateTime ↔ native unix time (long)
[CustomMarshaller(typeof(DateTime), MarshalMode.Default, typeof(UnixTimeMarshaller))]
internal static class UnixTimeMarshaller
{
    public static long ConvertToUnmanaged(DateTime managed) => new DateTimeOffset(managed).ToUnixTimeSeconds();
    public static DateTime ConvertToManaged(long unmanaged) => DateTimeOffset.FromUnixTimeSeconds(unmanaged).UtcDateTime;
}
```

Наблюдение: `<EmitCompilerGeneratedFiles>true</EmitCompilerGeneratedFiles>` → читай сгенерированный код; убери `[return: MarshalAs]` у `bool` → диагностика генератора. Возьми старый `DllImport` в проекте → `SYSLIB1054` + code fix в IDE.

## 6. Схема

```mermaid
flowchart LR
    DECL["static partial + LibraryImport"] --> GEN["LibraryImportGenerator at compile time"]
    GEN --> CS["Generated C#: marshallers, pin, SetLastSystemError"]
    CS --> INNER["private DllImport with blittable signature"]
    INNER --> JIT["JIT: inlined P/Invoke transition, no IL stub"]
    INNER --> ILC["Native AOT: direct call"]
    CM["CustomMarshaller types"] --> GEN
```

## 7. Частые ошибки

- Забыть `AllowUnsafeBlocks` или `partial` — непонятные ошибки компиляции.
- Не указать `StringMarshalling` — генератор потребует явного выбора; не выбирай `Utf16` для Unix API.
- Копировать `CharSet`/`CallingConvention` из старого кода — у `LibraryImport` их нет, нужен `UnmanagedCallConv`.
- Писать stateful-маршаллер без `Free` — утечки нативной памяти.
- Считать, что `LibraryImport` быстрее «на каждом вызове» всегда: для уже blittable сигнатур разница с `DllImport` минимальна; выигрыш — старт, AOT, корректность.

## 8. Применение в проектах

- **ASP.NET Core:** если сервис идёт в Native AOT и использует нативные библиотеки (крипто-HSM SDK, кодеки) — все обёртки на `LibraryImport`.
- **Микросервисы:** общий пакет interop-обёрток с `IsAotCompatible=true` + CI-матрица RID; кастомные маршаллеры для доменных типов (время, идентификаторы).
- **Umbraco:** редко напрямую; актуально для edge/robotics и IoT-утилит vault (`System.Device.Gpio`, serial) при публикации в Native AOT на Raspberry Pi (linux-arm64).

## 9. Практическое задание

1. Возьми пример из [[07 — Compilation and Deployment/Topics/p-invoke]] и переведи все `DllImport` на `LibraryImport` через code fix SYSLIB1054.
2. Прочитай сгенерированный код; найди stack-буфер в `Utf8StringMarshaller`.
3. BenchmarkDotNet: первый вызов (холодный, отдельный процесс — `[SimpleJob(RunStrategy.ColdStart)]`) и steady-state для `DllImport` со строкой vs `LibraryImport`.
4. Опубликуй с `PublishAot=true`: 0 предупреждений, работа на win-x64 и linux-x64.
5. Напиши stateful-маршаллер для структуры со строкой внутри и проверь отсутствие утечек (`dotnet-counters` + нативная память процесса).

## 10. Senior/Lead вопросы

- Почему внутренний `DllImport`, сгенерированный `LibraryImport`, не требует IL-стаба?
- Чем stateless-маршаллер отличается от stateful и когда нужен второй?
- Как `LibraryImport` помогает Native AOT и startup?
- Как организовать миграцию большого legacy-слоя `DllImport`?

## 11. Официальные источники

- [P/Invoke source generation](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/pinvoke-source-generation)
- [Custom marshalling with source generation](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/custom-marshalling-source-generation)
- [Tutorial: custom marshallers](https://learn.microsoft.com/en-us/dotnet/standard/native-interop/tutorial-custom-marshaller)
- [SYSLIB1054–1057 diagnostics](https://learn.microsoft.com/en-us/dotnet/fundamentals/syslib-diagnostics/syslib1054-1057)
- [LibraryImportGenerator source](https://github.com/dotnet/runtime/tree/main/src/libraries/System.Runtime.InteropServices/gen)

## 12. Связанные заметки

- [[07 — Compilation and Deployment/00 — Compilation and Deployment]]
- [[07 — Compilation and Deployment/Topics/p-invoke]] · [[07 — Compilation and Deployment/Topics/native-interop]] · [[07 — Compilation and Deployment/Topics/source-generators]] · [[07 — Compilation and Deployment/Topics/native-aot]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю, что генерирует `LibraryImport` и почему внутренняя сигнатура blittable.
- [ ] Мигрировал `DllImport` и прочитал сгенерированный код.
- [ ] Написал custom marshaller.
- [ ] Проверил работу в Native AOT на двух RID.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
