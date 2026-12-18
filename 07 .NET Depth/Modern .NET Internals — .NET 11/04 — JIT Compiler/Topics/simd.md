---
title: "SIMD"
status: not-started
difficulty: advanced
estimated_hours: 1.25
week: 4
tags: [dotnet-internals, jit-compiler, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# SIMD

> [!summary] Коротко
> SIMD в .NET — это **JIT intrinsics**: типы `Vector<T>`, `Vector64/128/256/512<T>` выглядят как обычные структуры с методами, но JIT распознаёт их и генерирует векторные инструкции (SSE/AVX/AVX-512 на x64, AdvSimd/SVE на Arm64), а свойства `IsHardwareAccelerated`/`Count` сворачивает в **константы во время JIT**, удаляя мёртвые ветки. Автовекторизации нет: векторизует либо библиотека (BCL), либо ты. Здесь — механика; практика алгоритмов — в [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP 06 — SIMD и векторизация]]. Часть темы [[04 — JIT Compiler/00 — JIT Compiler]].

## 1. Что это такое

**Контракт API:** `System.Numerics.Vector<T>` (размер зависит от машины), `System.Runtime.Intrinsics.Vector128<T>` и т.д. (фиксированный размер), кроссплатформенные операции (`+`, `Equals`, `LoadUnsafe`, `ExtractMostSignificantBits`, `Shuffle`…). Гарантия: результат одинаков на любой платформе, даже без hardware acceleration (тогда работает **software fallback** — обычный C#-код, медленно).

**Implementation:** методы помечены `[Intrinsic]`; importer (`hwintrinsic*.cpp`, `simd*.cpp`) превращает вызов в `GT_HWINTRINSIC`-узел; lowering выбирает инструкцию для текущей ISA (с учётом VEX/EVEX-кодирования); LSRA распределяет XMM/YMM/ZMM или V-регистры.

## 2. Зачем это нужно

- Обработка 16/32/64 байт за инструкцию: `IndexOf`, `SequenceEqual`, UTF-8 валидация, Base64, `string.Split`, JSON reader, хэши — в BCL всё векторизовано; отсюда большая часть «бесплатных» ускорений .NET каждого релиза.
- Для своего кода — 4–16× на вычислительных ядрах (поиск, агрегаты, преобразования байтов), если данные в памяти подряд.
- Понимание механики нужно, чтобы: не платить software fallback, правильно выбрать ширину вектора, не ловить AVX-512 frequency throttling, читать asm BCL-методов.

## 3. Как работает под капотом

1. **Константы на JIT-время.** `Vector256.IsHardwareAccelerated`, `Vector<byte>.Count`, `Avx2.IsSupported` — JIT подставляет `true/false` или число по CPU, на котором идёт компиляция (CPUID при старте runtime). Ветки `if (Vector512.IsHardwareAccelerated) {...} else if (Vector256...)` после JIT превращаются в **одну** ветку без проверок. В R2R-коде так нельзя → crossgen2 компилирует под target ISA (в .NET 11 для x64 Windows/Linux — `x86-64-v3`, т.е. AVX2), а методы, зависящие от более широкой ISA, переJIT-ятся.
2. **`Vector<T>` размер:** на x64 с AVX2 — 32 байта; с AVX-512 по умолчанию **остаётся 32** (чтобы не менять поведение и не ловить throttling) ⚠️ настраивается `DOTNET_PreferredVectorBitWidth`; на Arm64 — 16 байт (NEON). Поэтому для явного контроля используют `Vector128/256/512`.
3. **Регистры и ABI:** `Vector128<T>` передаётся в XMM-регистре (SysV/Windows x64 ⚠️ различаются для struct-возврата), `Vector256` — YMM. При вызовах не-инлайненных методов возможен spill на стек и **upper-half save/restore** YMM — поэтому векторные helpers должны инлайниться.
4. **Software fallback:** если ISA нет, `Vector128.Add` вызывает обычный C#-метод поэлементно — в 10–50× медленнее. Проверка `IsHardwareAccelerated` обязательна.
5. **Cost model (.NET 11):** обновлены стоимости FP/SIMD операций (раньше отражали x87-эпоху) → JIT лучше решает о hoisting и CSE вокруг SIMD-кода.
6. **AVX-512 throttling:** на части Intel (Skylake-X и др.) тяжёлые 512-битные инструкции снижают частоту ядра; .NET 8+ учитывает это в эвристике `Vector512.IsHardwareAccelerated` ⚠️ детали per-CPU.

## 4. История и сравнение платформ

- **.NET Framework 4.6 + System.Numerics.Vectors:** `Vector<T>` с RyuJIT x64 (SSE2/AVX2) — первая SIMD-поддержка.
- **.NET Core 3.0:** `System.Runtime.Intrinsics.X86` (platform-specific), `Vector128/256`.
- **.NET 5:** `Arm.AdvSimd`.
- **.NET 7:** **кроссплатформенные** операции на `Vector128/256` (`+`, `Equals`, `Load`, `Shuffle`…) — один код для x64 и Arm64; BCL массово переписан.
- **.NET 8:** `Vector512<T>`, AVX-512 (F/BW/CD/DQ/VL), `TensorPrimitives` (System.Numerics.Tensors).
- **.NET 9:** AVX10.1, Arm SVE (experimental), `Vector128.Shuffle` улучшения.
- **.NET 10:** AVX10.2 (выключен по умолчанию — нет железа), больше SVE.
- **.NET 11:** API **lane construction**: `CreateGeometricSequence`, `CreateAlternatingSequence`, `Zip/Unzip`, `Concat*`, `Reverse` для всех векторных типов; быстрее `Dot` на AVX (mul+permute+add вместо `vdpps`); Arm64 `IndexOf/Count` без `ExtractMostSignificantBits` (5–50%); `Vector<T>` by-reference при SVE; FP16 для `Half`.
- **Java:** Vector API (incubator с JDK 16) — тот же подход «API + JIT intrinsics»; **C++** — автовекторизация + intrinsics.

## 5. Пример C# / IL

```csharp
using System.Numerics;
using System.Runtime.Intrinsics;

static int CountByte(ReadOnlySpan<byte> data, byte value)
{
    int count = 0, i = 0;
    if (Vector256.IsHardwareAccelerated && data.Length >= Vector256<byte>.Count)
    {
        var target = Vector256.Create(value);
        ref byte start = ref System.Runtime.InteropServices.MemoryMarshal.GetReference(data);
        for (; i <= data.Length - Vector256<byte>.Count; i += Vector256<byte>.Count)
        {
            var v = Vector256.LoadUnsafe(ref start, (nuint)i);
            uint mask = Vector256.Equals(v, target).ExtractMostSignificantBits();
            count += BitOperations.PopCount(mask);
        }
    }
    for (; i < data.Length; i++) if (data[i] == value) count++;   // хвост
    return count;
}
```

На практике — `data.Count(value)` (`MemoryExtensions.Count`, .NET 8) уже векторизован; свой код пиши только когда BCL нет.

Ожидаемый x64 (AVX2) asm внутреннего цикла:

```asm
vmovdqu  ymm1, ymmword ptr [rdx+rax]
vpcmpeqb ymm1, ymm1, ymm0
vpmovmskb ecx, ymm1
popcnt   ecx, ecx
add      r8d, ecx
```

На Arm64 тот же C#: `ld1`/`cmeq` + эмуляция movemask (именно эту эмуляцию .NET 11 убрал из горячих BCL-путей).

```bash
DOTNET_JitDisasm="CountByte" dotnet run -c Release
DOTNET_EnableAVX2=0 DOTNET_JitDisasm="CountByte" dotnet run -c Release   # ветка Vector256 исчезнет целиком
```

## 6. Схема

```mermaid
flowchart TD
    CS["C#: Vector256.Equals(v, t)"] --> IMP["Importer: [Intrinsic] → GT_HWINTRINSIC"]
    IMP --> K{"IsHardwareAccelerated? (CPUID при старте)"}
    K -- "false: ветка удалена / fallback C#" --> SW["Software fallback (медленно)"]
    K -- true --> LOW["Lowering: выбор инструкции по ISA"]
    LOW --> X["x64: SSE/AVX2/AVX-512 (VEX/EVEX)"]
    LOW --> A["Arm64: AdvSimd / SVE"]
    X --> RA["LSRA: XMM/YMM/ZMM"]
    A --> RA2["LSRA: V0–V31 / Z-регистры"]
```

## 7. Частые ошибки

- Нет проверки `IsHardwareAccelerated` → software fallback на ARM-сервере/старом CPU, код в 10× медленнее скалярного.
- Векторизовать короткие массивы (< 32–64 элементов) — накладные расходы на хвост и setup больше выигрыша.
- Не обработать хвост (`Length % Count`) или читать за границей через `LoadUnsafe` — memory corruption без исключения.
- Использовать `Vector<T>` и ожидать один размер везде — 16 на Arm64, 32 на x64.
- Бенчмаркать на dev-машине с AVX-512 и деплоить на облачные инстансы без него (или наоборот: Graviton).
- Писать свой SIMD там, где есть `SearchValues<T>`, `IndexOfAny`, `TensorPrimitives`.

## 8. Применение в проектах

- **ASP.NET Core:** Kestrel/HTTP парсинг, System.Text.Json, `Utf8` валидация уже векторизованы — главный «рычаг» здесь: использовать `ReadOnlySpan<byte>`/UTF-8 API, а не строки.
- **Микросервисы:** выбор инстансов (x64 AVX-512 vs Graviton NEON/SVE) влияет на BCL-производительность; при миграции на ARM — регрессионные бенчмарки горячих путей. Векторизованная обработка данных — [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP 06]].
- **Umbraco:** Examine/Lucene.NET поиск — свои реализации, SIMD не используется напрямую; эффект косвенный через BCL (строки, UTF-8).
- **AI/embeddings:** косинусное сходство векторов (RAG без векторной БД, кэш семантики) → `TensorPrimitives.CosineSimilarity` — использует SIMD и даже FP16 в .NET 11.

> [!tip] Архитектору
> SIMD-зависимость делает производительность функцией **железа**. Фиксируй ISA целевых инстансов в NFR, держи бенчмарки на целевой архитектуре и учитывай, что .NET 11 поднял baseline (x86-64-v2) — старые on-prem машины могут не запустить сервис вообще.

## 9. Практическое задание

1. Запусти `CountByte` и `MemoryExtensions.Count` на 1 МБ массиве в BenchmarkDotNet (+ `[DisassemblyDiagnoser]`).
2. Повтори с `DOTNET_EnableAVX2=0`, `DOTNET_EnableAVX512F=0` ⚠️ (имена: `DOTNET_EnableAVX512F` в .NET 8–9, в .NET 10+ возможны изменения) — сравни.
3. Если есть доступ к Arm64 (Apple Silicon/Graviton) — тот же бенчмарк, сравни ratio к скалярной версии.
4. Попробуй .NET 11 `Vector128.CreateGeometricSequence(1, 2)` и `Vector128.Zip` — посмотри, во что они компилируются.
5. Наблюдение: на AVX2 ожидаемо 10–20× к скалярному циклу; с выключенным AVX2 — Vector128 путь (если добавить), иначе скаляр.

## 10. Senior/Lead вопросы

- Почему `IsHardwareAccelerated` не стоит ничего в рантайме, но мешает R2R?
- Чем `Vector<T>` отличается от `Vector256<T>` по контракту и когда что выбирать?
- Как .NET 11 baseline/R2R target изменения влияют на SIMD-код?
- Когда писать свой SIMD, а когда — нет?

## 11. Официальные источники

- [SIMD-accelerated types in .NET](https://learn.microsoft.com/en-us/dotnet/standard/simd)
- [Vectorization guidelines (dotnet/runtime)](https://github.com/dotnet/runtime/blob/main/docs/coding-guidelines/vectorization-guidelines.md)
- [What's new in .NET 11 runtime — SIMD lane construction, hardware intrinsics](https://learn.microsoft.com/en-us/dotnet/core/whats-new/dotnet-11/runtime)
- [Performance Improvements in .NET 8 — Vectorization](https://devblogs.microsoft.com/dotnet/performance-improvements-in-net-8/)

## 12. Связанные заметки

- [[04 — JIT Compiler/00 — JIT Compiler]] · [[04 — JIT Compiler/Topics/hardware-intrinsics|Hardware Intrinsics]] · [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]] · [[04 — JIT Compiler/Topics/loop-optimizations|Loop Optimizations]]
- [[High-Performance Data Processing в .NET — курс/06 — SIMD и векторизация|HPDP 06 — SIMD и векторизация]] · [[02 — Memory Management/Topics/memory-alignment|Memory Alignment]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Объясняю путь `Vector256.Equals` от C# до `vpcmpeqb`.
- [ ] Показал удаление ветки при выключенной ISA.
- [ ] Знаю, как `Vector<T>` выбирает размер на x64/Arm64.
- [ ] Могу сформулировать NFR по ISA для сервиса.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
