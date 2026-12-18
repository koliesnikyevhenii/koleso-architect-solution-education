---
title: "Hardware Intrinsics"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Hardware Intrinsics

> [!summary] Коротко
> Hardware intrinsics — методы в `System.Runtime.Intrinsics.X86` / `.Arm` (`Popcnt`, `Lzcnt`, `Bmi2`, `Aes`, `Avx2`, `Avx512F`, `Avx10v1`, `AdvSimd`, `Crc32`, `Sve`, `Sve2`…), каждый из которых JIT заменяет **одной конкретной инструкцией** CPU. Свойство `IsSupported` — JIT-time константа. Это низкий уровень под кроссплатформенными `Vector128`/`BitOperations`; к нему спускаются, когда нужна инструкция без кроссплатформенного аналога. Шире — термин «JIT intrinsic»: любой метод с `[Intrinsic]`, который JIT распознаёт (`Unsafe.As`, `typeof(T) == typeof(int)`, `Math.BigMul`). Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

Три уровня:

| Уровень | Пример | Переносимость | Когда |
|---|---|---|---|
| Высокоуровневый API | `BitOperations.PopCount`, `span.IndexOf`, `TensorPrimitives.Sum` | везде, JIT/библиотека выбирают путь | по умолчанию |
| Кроссплатформенный SIMD | `Vector128.Equals`, `Vector256.Shuffle` | x64 + Arm64 | свой векторный алгоритм |
| Platform-specific | `Avx2.Shuffle`, `Bmi2.ParallelBitExtract`, `AdvSimd.Arm64.TransposeEven`, `Sve.CreateWhile…` | одна ISA | уникальная инструкция |

**Контракт:** вызов platform-specific метода, когда `IsSupported == false`, бросает `PlatformNotSupportedException` (в software-коде метод реализован как рекурсивный вызов самого себя: JIT его всегда подменяет, а если не может — бросает). Семантика каждой функции = семантика инструкции из Intel SDM / Arm ARM.

## 2. Зачем это нужно

- Доступ к инструкциям, которые не выражаются в C#: `pdep/pext` (BMI2), `aesenc`, `pclmulqdq` (CRC/GHASH), `crc32`, `vpermb`, SVE predicated loops.
- Реализация BCL: `BitOperations`, `Ascii`, `Base64`, `Crc32`/`XxHash` (System.IO.Hashing), `SearchValues`, `Guid`, `Utf8` — всё на интринсиках с fallback-лестницей.
- Объясняет, почему одна и та же операция в .NET может стоить 1 такт или 20 — зависит от CPU и выбранной ветки.

## 3. Как работает под капотом

1. **Обнаружение ISA.** При старте runtime (`EEJitManager::SetCpuInfo`) выполняет CPUID / читает `HWCAP` (Linux Arm64) / `IsProcessorFeaturePresent` (Windows Arm64) и формирует набор `InstructionSet_*`. Можно маскировать: `DOTNET_EnableAVX2=0`, `DOTNET_EnableHWIntrinsic=0` (всё выключить) ⚠️ точные имена по версиям; конфигурация `DOTNET_PreferredVectorBitWidth`.
2. **JIT-time folding.** `Avx2.IsSupported` → константа → неподходящие ветки удаляются до codegen.
3. **Importer → `GT_HWINTRINSIC`**: таблица `hwintrinsiclistxarch.h` / `hwintrinsiclistarm64.h` связывает метод с инструкцией, категорией (SIMD/скаляр/с immediate), флагами (commutative, может ли операнд быть в памяти — containment).
4. **Immediate-операнды.** Методы с `[ConstantExpected] byte control` (например, `Avx2.Shuffle`, `Sse41.Blend`) требуют константу; если передать переменную, JIT генерирует **jump table** по всем 256 значениям или вызывает fallback — медленно.
5. **Encoding:** на x64 JIT выбирает legacy SSE / VEX / EVEX кодирование; с AVX-512/AVX10 — EVEX с mask-регистрами `k0–k7` и embedded broadcast.
6. **R2R:** код с интринсиками выше target ISA образа не используется → JIT на целевой машине. В .NET 11 R2R target x64 = `x86-64-v3` → AVX2/BMI/FMA/LZCNT/MOVBE доступны R2R-коду.
7. **Не-SIMD JIT intrinsics:** `Math.BigMul` (в .NET 11 — один `mul r/m64` на x64), `BitOperations.RotateLeft` → `rol`, `Interlocked.Add` → `lock xadd`, `RuntimeHelpers.IsReferenceOrContainsReferences<T>()` → константа, `typeof(T) == typeof(int)` в generic-коде над value type → константа (основа «generic specialization» в BCL).

## 4. История и сравнение платформ

- **.NET Framework:** platform-specific интринсиков нет; только `Vector<T>` (4.6+) и редкие JIT intrinsics (`Math.Sqrt`).
- **.NET Core 3.0:** `System.Runtime.Intrinsics.X86` (SSE–AVX2, BMI, LZCNT, POPCNT, AES, PCLMULQDQ, FMA).
- **.NET 5:** `System.Runtime.Intrinsics.Arm` (AdvSimd, Aes, Crc32, Sha1/256, Dp, Rdm).
- **.NET 7:** `X86Serialize`, `AvxVnni`; кроссплатформенный Vector128 уменьшает потребность в platform-specific коде.
- **.NET 8:** AVX-512 (F, BW, CD, DQ, VL, VBMI), `[ConstantExpected]`.
- **.NET 9:** AVX10.1, Arm SVE (experimental, `[Experimental]`), `Sve.IsSupported`.
- **.NET 10:** AVX10.2 (выключен по умолчанию до появления железа).
- **.NET 11:** SVE2 (`ShiftRightLogicalNarrowingSaturate(Even|Odd)`), `AvxVnni.V512`, отдельная детекция `SVE_AES`, `SVE_SHA3`, `SVE_SM4`, `SHA3`, `SM4`; FP16 для `Half` (AVX10.1 / Arm FP16); исправление детекции AVX10; новый baseline x86-64-v2 (SSE4.2/POPCNT гарантированы — их `IsSupported` всегда `true`).
- **C/C++:** `<immintrin.h>`/`arm_neon.h` — тот же подход, но выбор ISA на этапе компиляции; .NET выбирает **в момент JIT** на конкретной машине — преимущество JIT над AOT.

## 5. Пример C# / IL

```csharp
using System.Numerics;
using System.Runtime.Intrinsics.X86;
using System.Runtime.Intrinsics.Arm;

// 1) Высокий уровень: переносимо, JIT выберет lzcnt / clz / fallback
static int Log2(uint v) => BitOperations.Log2(v);

// 2) Platform-specific: извлечь биты по маске (pext) — без кроссплатформенного аналога
static ulong ExtractBits(ulong value, ulong mask)
{
    if (Bmi2.X64.IsSupported) return Bmi2.X64.ParallelBitExtract(value, mask);   // 1 инструкция pext (⚠️ медленная на AMD до Zen 3)
    ulong res = 0; int bit = 0;                                                  // fallback
    for (ulong m = mask; m != 0; m &= m - 1)
        res |= ((value >> BitOperations.TrailingZeroCount(m)) & 1UL) << bit++;
    return res;
}

// 3) CRC32 аппаратно на обеих архитектурах
static uint Crc(uint crc, byte b) =>
    Sse42.IsSupported ? Sse42.Crc32(crc, b) :
    Crc32.IsSupported ? Crc32.ComputeCrc32C(crc, b) :     // Arm: crc32cb
    SoftwareCrc(crc, b);
static uint SoftwareCrc(uint crc, byte b) { /* table-based */ return crc ^ b; }
```

IL: `call uint64 [System.Runtime.Intrinsics]...Bmi2/X64::ParallelBitExtract(uint64, uint64)` — обычный call; подмена происходит только в JIT.

```bash
DOTNET_JitDisasm="ExtractBits Log2 Crc" dotnet run -c Release
# x64: pext rax, rcx, rdx ; lzcnt eax, ecx ; xor eax, 31 ; crc32 eax, cl
```

## 6. Схема

```mermaid
flowchart LR
    S["Runtime start: CPUID / HWCAP"] --> IS["InstructionSet flags (+ DOTNET_Enable* masks)"]
    IS --> J["JIT: IsSupported → const"]
    C["C#: Bmi2.X64.ParallelBitExtract"] --> J
    J --> T["hwintrinsiclist table: method → instruction"]
    T --> E["Emitter: legacy / VEX / EVEX encoding"]
    E --> N["pext rax, rcx, rdx"]
    J -.->|"IsSupported=false и нет ветки"| PNS["PlatformNotSupportedException"]
```

## 7. Частые ошибки

- Вызывать platform-specific API без `IsSupported`-лестницы → `PlatformNotSupportedException` на Arm64/Graviton.
- Передавать **неконстантный** control byte в `Shuffle`/`Blend` → jump table на 256 случаев.
- Писать `Sse2`-код в 2026 году, когда есть `Vector128` с той же производительностью на x64 и бесплатной поддержкой Arm64.
- Использовать `pext/pdep` на AMD до Zen 3 — микрокод, десятки тактов ⚠️.
- Тестировать только fallback-путь «потому что CI на другой машине» или только аппаратный — нужны оба (`DOTNET_EnableHWIntrinsic=0` в отдельном CI-джобе).

## 8. Применение в проектах

- **ASP.NET Core:** интринсики работают через BCL (Kestrel, STJ, `Ascii`, `Base64Url` в .NET 9). Свои — почти никогда; исключение: кастомные бинарные протоколы, хэши для шардинга/консистентного хэширования (`System.IO.Hashing.XxHash3` уже на интринсиках).
- **Микросервисы:** мультиархитектурные образы (amd64 + arm64) → CI должен прогонять тесты на обеих, иначе платформенно-специфичный код ломается только в проде.
- **Umbraco:** прямого применения нет; косвенно — через хэши/кодировки BCL.
- **Edge/robotics (Raspberry Pi, Jetson):** Arm64 AdvSimd/SVE; Pi 5 (Cortex-A76) — NEON без SVE ⚠️ — это важно для проектов из `09 Robotics & Edge AI/` с .NET на устройстве.

> [!tip] Архитектору
> Platform-specific интринсики — технический долг с привязкой к железу. Политика: в прикладном коде — только высокоуровневые API и `Vector128/256`; platform-specific — в изолированных библиотеках с тестами обоих путей и CI на целевых архитектурах.

## 9. Практическое задание

1. Сними asm `ExtractBits`, `Log2`, `Crc` на своей машине; запиши инструкции.
2. `DOTNET_EnableBMI2=0` ⚠️ и `DOTNET_EnableHWIntrinsic=0` — убедись, что пошёл fallback, и замерь BenchmarkDotNet-ом разницу.
3. Напиши unit-тест, сравнивающий аппаратный и fallback-путь на 10⁶ случайных входов (property-based), запусти его дважды — с и без `DOTNET_EnableHWIntrinsic=0`.
4. Посмотри исходник `BitOperations.Log2` на source.dot.net — выпиши лестницу `Lzcnt → ArmBase → X86Base.BitScanReverse → software`.

## 10. Senior/Lead вопросы

- Почему `IsSupported` проверка бесплатна в JIT-коде, но не в R2R?
- Чем `[ConstantExpected]` важен для производительности?
- Как организовать тестирование fallback-путей в CI?
- Почему JIT-подход «выбор ISA при старте» выигрывает у AOT в мультиархитектурных облаках и что делает Native AOT вместо этого (`IlcInstructionSet`)?

## 11. Официальные источники

- [System.Runtime.Intrinsics namespace](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.intrinsics)
- [Hardware intrinsics design notes](https://github.com/dotnet/runtime/blob/main/docs/design/features/hw-intrinsics.md)
- [What's new in .NET 11 runtime — Hardware intrinsics](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime#hardware-intrinsics-and-code-generation)
- [.NET 11 minimum hardware requirements](https://learn.microsoft.com/en-us/dotnet/core/compatibility/jit/11/minimum-hardware-requirements)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/simd|SIMD]] · [[04 — JIT Compiler/Topics/jit-improvements-in-net-6-11|JIT improvements .NET 6–11]]
- [[07 — Compilation and Deployment/Topics/native-aot|Native AOT]] · [[07 — Compilation and Deployment/Topics/readytorun|ReadyToRun]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Различаю три уровня API и выбираю нужный.
- [ ] Показал `PlatformNotSupportedException` и fallback-лестницу.
- [ ] Протестировал оба пути через `DOTNET_EnableHWIntrinsic=0`.
- [ ] Знаю, что изменил .NET 11 baseline для `IsSupported`.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
