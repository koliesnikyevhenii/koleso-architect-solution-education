---
title: "CIL, IL, MSIL"
status: not-started
difficulty: advanced
estimated_hours: 1.0
week: 1
tags: [dotnet-internals, clr-architecture, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# CIL, IL, MSIL

> [!summary] Коротко
> CIL (Common Intermediate Language, ECMA-335 Partition III), он же IL, исторически MSIL, — стековый байт-код .NET. Это **не** то, что исполняет CPU: JIT (или crossgen2/ILCompiler) переводит IL в машинный код. IL — переносимый контракт между любым .NET-компилятором и любым runtime; знание его формы позволяет видеть аллокации, boxing, виртуальные вызовы и исключения ещё до профилирования. Часть [[01 — CLR Architecture/00 — CLR Architecture]].

## 1. Что это такое

- **Три имени — одна вещь**: MSIL (маркетинговое имя Microsoft до стандартизации), CIL (имя в ECMA-335), IL (разговорное).
- **Стековая машина**: инструкции снимают операнды с evaluation stack и кладут результат обратно. Локальные переменные и аргументы — отдельные пронумерованные слоты.
- **Типизированность**: каждый слот стека имеет тип (int32, int64, native int, F, O — object ref, & — managed pointer). Верификатор и JIT проверяют согласованность.
- **Метаданные вместо строк**: `call`, `newobj`, `ldfld` содержат 4-байтовый **token**, ссылающийся на строку таблицы metadata (`MethodDef`, `MemberRef`, `MethodSpec`…).
- **Тело метода** = заголовок (tiny/fat: `maxstack`, размер кода, `localsSig` token, флаг `InitLocals`) + код + таблица EH-clauses.

## 2. Зачем это нужно

- IL — **единственный надёжный источник правды** о том, что сделал компилятор: `box`, `newobj` closure, `callvirt` vs `call`, `constrained.` префикс, `stelem.ref` с проверкой ковариантности.
- Понимание IL необходимо для IL Emit / `DynamicMethod`, анализа source generators, работы с Mono.Cecil (weaving: Fody, обфускаторы, APM-агенты).
- Production-симптом: «аллокации растут, а в коде нет `new`» — в IL видно `box` или `newobj` display class.

## 3. Как работает под капотом

Категории инструкций (≈220 опкодов, большинство 1 байт, расширенные — префикс `0xFE`):

| Группа | Примеры | Комментарий |
|---|---|---|
| Загрузка/сохранение | `ldarg.0`, `ldloc.s`, `stloc`, `ldc.i4.5`, `ldstr`, `ldnull` | короткие формы экономят байты |
| Арифметика | `add`, `mul`, `add.ovf`, `conv.i8`, `conv.ovf.u1` | `.ovf` = `checked` |
| Поля/объекты | `ldfld`, `stfld`, `ldsfld`, `newobj`, `newarr`, `ldelem`, `ldelema` | `ldelema` даёт `&` |
| Вызовы | `call`, `callvirt`, `calli`, `ldftn`, `ldvirtftn`, префиксы `constrained.`, `tail.` | C# использует `callvirt` даже для невиртуальных instance-методов ради null-check |
| Типы | `box`, `unbox.any`, `castclass`, `isinst`, `initobj`, `sizeof` | |
| Управление | `br`, `brtrue`, `beq`, `switch`, `ret`, `throw`, `rethrow`, `leave`, `endfinally` | выход из `try` только через `leave` |

JIT импортирует IL в своё промежуточное представление (GenTree/IR), «разворачивая» стек в дерево выражений: стековая природа IL **никак не отражается** на итоговом машинном коде — это формат обмена, а не модель исполнения. Отсюда следствие: количество IL-инструкций слабо коррелирует со скоростью, но сильно — с решениями инлайнера (лимит по размеру IL, по умолчанию ~16 байт IL инлайнится «всегда», до ~100 байт — по эвристикам; `[MethodImpl(AggressiveInlining)]` снимает часть ограничений ⚠️ точные пороги меняются между версиями).

Префикс `constrained.` — важная деталь generics: `constrained. !!T callvirt Object::ToString()` позволяет вызвать метод на `T` без boxing, если `T` — value type, переопределяющий метод.

## 4. История и сравнение платформ

- IL почти не менялся с .NET 2.0 (generics добавили `ldelem <T>`, `unbox.any`, `constrained.`, `readonly.`).
- Новые фичи языка выражаются через **metadata и атрибуты**, а не новые опкоды: `ref` fields (.NET 7) — новая сигнатура `ELEMENT_TYPE_BYREF` в поле; `static abstract` (.NET 7) — `constrained.` + `call` на интерфейсный метод; default interface methods (.NET Core 3.0) — тела методов в интерфейсах.
- **.NET 11 Runtime Async**: компилятор помечает async-методы и вставляет вызовы `AsyncHelpers.Await` вместо генерации state machine — снова без новых опкодов ⚠️ точная форма IL см. в [[06 — Async Internals/Topics/compiler-generated-async-vs-runtime-async|Compiler-generated vs Runtime Async]].
- **Mono/WASM**: тот же IL, упакованный в WebCIL (обёртка, не PE) для браузеров; в .NET 11 по умолчанию WebCIL V1 для CoreCLR-WASM сборок.
- **.NET Framework**: IL совместим — сборка `netstandard2.0` грузится в обоих runtime; несовместимость появляется на уровне API и metadata-фич.

## 5. Пример C# / IL

```csharp
static string Describe<T>(T value) => value.ToString();   // generic
static string DescribeObj(object value) => value.ToString();
static object BoxIt(int x) => x;
```

```
// Describe<T>
ldarga.s   value
constrained. !!T
callvirt   instance string [System.Runtime]System.Object::ToString()
ret
// BoxIt
ldarg.0
box        [System.Runtime]System.Int32
ret
```

Ожидаемое наблюдение: `Describe<int>` **не** аллоцирует (JIT специализирует код для `int`, `constrained.` превращается в прямой вызов `Int32.ToString`), `DescribeObj(5)` и `BoxIt` — аллоцируют 24 байта (x64) на boxing.

## 6. Схема

```mermaid
flowchart LR
    CS["C# / F# / VB"] -->|Roslyn / fsc| IL["CIL + tokens<br/>(PE: .text + metadata)"]
    IL -->|import| IR["JIT IR (GenTree)"]
    IR --> OPT["Оптимизации<br/>inline, CSE, BCE"]
    OPT --> ASM["x64 / Arm64 код"]
    IL -->|crossgen2| R2R["ReadyToRun код"]
    IL -->|ILCompiler| AOT["NativeAOT бинарь"]
```

## 7. Частые ошибки

- Оценивать скорость по числу IL-инструкций.
- Думать, что `callvirt` = виртуальный вызов: для `sealed`/невиртуального метода JIT вызывает напрямую (+ null-check).
- Читать IL из Debug-сборки и делать выводы о Release (лишние `nop`, `stloc/ldloc`).
- Генерировать IL Emit без `leave` из `try` или с неверным `maxstack` → `InvalidProgramException` только во время JIT.
- Забывать, что NativeAOT не поддерживает `Reflection.Emit` в runtime.

## 8. Применение в проектах

- **ASP.NET Core:** проверять hot-path middleware/фильтры на `box` (enum в логировании, `struct` через интерфейс) и closures в `MapGet` лямбдах.
- **Микросервисы:** IL-weaving агенты (APM, AOP) меняют IL при загрузке через профайлер API — учитывай влияние на startup и совместимость с R2R/NativeAOT.
- **Umbraco:** композиции и property value converters вызываются на каждом рендеринге — `object`-ориентированные API (`GetValue()` → `object`) дают boxing для value types; типизированный `Value<T>()` + ModelsBuilder уменьшают это.

> [!tip] Архитектору
> Если команда спорит «аллоцирует ли это», правильный ответ — IL (SharpLab) + `MemoryDiagnoser`, а не мнение. Делай это частью code review для hot path.

## 9. Практическое задание

1. В SharpLab (режим IL, Release) разбери три метода из п. 5; найди `constrained.` и `box`.
2. Локально: `dotnet build -c Release`, затем `dotnet tool install -g ilspycmd` и `ilspycmd -il bin/Release/net11.0/App.dll > app.il`.
3. Добавь BenchmarkDotNet с `[MemoryDiagnoser]`: `Describe<int>(42)` vs `DescribeObj(42)` — сравни `Allocated`.
4. `DOTNET_JitDisasm=Describe* dotnet run -c Release` — увидишь отдельные тела для `int` и для `__Canon` (если вызвать и с `string`).
5. Дополнительно — [[11 — Practical Labs/01--decompile-c-to-il|Lab 01]] и [[11 — Practical Labs/03--boxing-cost|Lab 03]].

## 10. Senior/Lead вопросы

- Почему C# эмитит `callvirt` для невиртуальных instance-методов?
- Зачем нужен `constrained.` и что было бы без него?
- Почему выход из `try` — только `leave`, а не `br`?
- Как новые фичи C# добавляются без новых опкодов?

## 11. Официальные источники

- [ECMA-335, Partition III — CIL Instruction Set](https://ecma-international.org/publications-and-standards/standards/ecma-335/)
- [ECMA-335 augments (изменения после 6-й редакции)](https://github.com/dotnet/runtime/blob/main/docs/design/specs/Ecma-335-Augments.md)
- [System.Reflection.Emit.OpCodes](https://learn.microsoft.com/en-us/dotnet/api/system.reflection.emit.opcodes)
- [BOTR — RyuJIT overview (импорт IL)](https://github.com/dotnet/runtime/blob/main/docs/design/coreclr/jit/ryujit-overview.md)

## 12. Связанные заметки

- [[01 — CLR Architecture/00 — CLR Architecture]] · [[01 — CLR Architecture/Topics/roslyn-compiler|Roslyn Compiler]] · [[01 — CLR Architecture/Topics/metadata|Metadata]]
- [[04 — JIT Compiler/Topics/il-to-native-code|IL to Native Code]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/08 — Runtime Code Generation — DynamicMethod и IL Emit|IL Emit — практический урок]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Могу объяснить контракт и механизм.
- [ ] Проверил хотя бы одно наблюдение инструментом.
- [ ] Записал различия между версиями без неподтверждённых обобщений.
- [ ] Могу применить вывод к production-кейсу и назвать ограничения.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
