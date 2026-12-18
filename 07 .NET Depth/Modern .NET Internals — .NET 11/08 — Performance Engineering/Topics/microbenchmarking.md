---
title: "Microbenchmarking"
status: not-started
difficulty: advanced
estimated_hours: 1
week: 8
tags: [dotnet-internals, performance-engineering, lesson]
last_reviewed: 2026-12-18
next_review: null
dotnet_version: ".NET 11"
---

# Microbenchmarking

> [!summary] Коротко
> Микробенчмарк измеряет **одну** операцию в искусственно стабильных условиях — и поэтому легко врёт. Эта заметка — о том, **какие механизмы CPU и runtime** искажают замер (JIT-оптимизации, tiering/PGO, кэши, branch predictor, выравнивание, частота CPU, GC) и как отличить реальную разницу от шума. Инструмент — [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]]; базовые ошибки — в [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|уроке 4 Метапрограммирования]]. Часть [[08 — Performance Engineering/00 — Performance Engineering]].

## 1. Что это такое

Эксперимент с гипотезой: «реализация B быстрее A на входе X в окружении E». Валидный микробенчмарк:
- изолирует ровно исследуемый код;
- воспроизводим (окружение, версии, данные с фиксированным seed);
- статистически осмыслен (распределение, CI, тест значимости);
- **репрезентативен** — входы и состояние похожи на prod (размеры, распределения, кэш-локальность).

Микро ≠ макро: микробенчмарк отвечает «сколько стоит операция», нагрузочный тест — «как ведёт себя система» (очереди, contention, GC под конкурентной нагрузкой, I/O).

## 2. Зачем это нужно

Решения уровня библиотеки/платформы (сериализатор, коллекция, `Span`-API, regex-движок, `ValueTask` vs `Task`) принимаются по микробенчмаркам. Ошибка в методологии = неверное решение, растиражированное на все сервисы. Типичный prod-симптом неверного микробенчмарка: «в бенчмарке x3, в проде 0 %» — потому что в проде доминирует I/O или данные не влезают в кэш.

## 3. Как работает под капотом

Искажающие механизмы:

| Механизм | Как искажает | Контрмера |
|---|---|---|
| **Dead code elimination / constant folding** | JIT удаляет вычисление без использования результата или сворачивает константы | возвращать результат, данные из полей |
| **Tiered compilation + OSR + Dynamic PGO** | первые вызовы — Tier-0; PGO специализирует код под наблюдаемые типы/ветки | прогрев (BDN делает), осознанно включать/выключать PGO |
| **Inlining / devirtualization** | в бенчмарке вызов мономорфен и инлайнится, в проде — полиморфен | разнообразить типы на входе, `[MethodImpl(NoInlining)]` только осознанно |
| **CPU caches (L1 ~32–48 KB, L2 ~1–2 MB, L3 общий)** | маленькие данные целиком в L1 | `[Params]` с размерами за пределами кэшей |
| **Branch predictor** | отсортированные/повторяющиеся данные идеально предсказуемы | случайные данные с seed |
| **Loop/code alignment** | ±10–20 % от смещения кода на 32-байтовой границе | .NET 6+ выравнивает циклы; смотреть разброс между прогонами |
| **Turbo boost / thermal throttling / power plan** | частота меняется во время прогона | питание от сети, High performance, повторы |
| **GC** | аллокации приводят к GC в случайных итерациях → бимодальное распределение | MemoryDiagnoser, смотреть гистограмму |
| **Hardware intrinsics** | разные пути для AVX2/AVX-512/Arm64 AdvSimd | фиксировать CPU, `DOTNET_EnableAVX512F=0` для сравнения ⚠️ имя переключателя сверить |

Статистика: сравнивать не средние, а распределения. BDN: `[StatisticalTestColumn]` ⚠️ (Mann–Whitney / Welch, порог, напр. 5 %), `MultimodalDistribution` warning, гистограмма в `-histogram` экспорте.

## 4. История и сравнение платформ

- **.NET Framework:** один JIT-tier, без PGO → микробенчмарки были «проще», но и код медленнее; NGen-код ≠ JIT-код.
- **.NET Core 3.0:** tiered compilation по умолчанию → прогрев стал обязательным для смысла замера.
- **.NET 6:** loop alignment, OSR (x64/arm64), Dynamic PGO opt-in; **.NET 7:** OSR по умолчанию; **.NET 8:** Dynamic PGO по умолчанию → бенчмарк, написанный на .NET 6, может дать другой вывод на .NET 8+.
- **.NET 8–11:** AVX-512 и Arm64 SVE ⚠️ пути — результат зависит от железа сильнее, чем раньше.

## 5. Пример C# / IL

Branch predictor и кэши в одном бенчмарке:

```csharp
[MemoryDiagnoser]
public class BranchBench
{
    private int[] _sorted = default!, _random = default!;
    [Params(1_000, 10_000_000)] public int N;

    [GlobalSetup]
    public void Setup()
    {
        var rnd = new Random(42);
        _random = Enumerable.Range(0, N).Select(_ => rnd.Next(256)).ToArray();
        _sorted = _random.Order().ToArray();
    }

    [Benchmark(Baseline = true)] public long Sorted() => Count(_sorted);
    [Benchmark] public long Random() => Count(_random);

    private static long Count(int[] a)
    {
        long s = 0;
        foreach (var x in a) if (x >= 128) s += x;   // JIT может превратить в cmov/branchless — проверь asm!
        return s;
    }
}
```

Ожидаемое наблюдение: если JIT сгенерировал условный переход — `Random` заметно медленнее (mispredict ~15–20 тактов); если `cmov`/branchless — разницы почти нет. На `N = 10M` (40 MB) оба упираются в память. Обязательно подтверди `[DisassemblyDiagnoser]` — иначе вывод — догадка.

## 6. Схема

```mermaid
flowchart LR
    H["Гипотеза + prod-контекст"] --> D["Данные: размеры, распределение, seed"]
    D --> B["BDN: jobs, runtimes, params"]
    B --> R["Результат: распределение + CI"]
    R --> C{"Разница > Error и стат. значима?"}
    C -->|нет| N["Нет эффекта — не оптимизировать"]
    C -->|да| M["Механизм: asm / allocations / counters"]
    M --> V["Проверка в макро: нагрузка + профиль"]
```

## 7. Частые ошибки

- Вывод без объяснения механизма («быстрее, потому что быстрее»).
- Один размер данных; один runtime; один CPU.
- Бенчмарк включает setup (создание коллекции, JSON-строки) в замер.
- Сравнение с разной семантикой (lazy LINQ без материализации vs `ToList()`).
- Игнорирование бимодальности (GC, alignment) — среднее ничего не значит.
- Микро-выигрыш 30 ns в методе, который вызывается после 30 ms SQL.

## 8. Применение в проектах

- **ASP.NET Core:** микробенчмарки только для кода, который **профиль** показал горячим (сериализация, маппинг, парсинг заголовков). Порядок: профиль → бенчмарк → фикс → профиль.
- **Микросервисы:** библиотечные решения (общий NuGet команды: логирование, маппер, клиент) — с бенчмарками в CI и бюджетом регрессии.
- **Umbraco:** бенчмарк своих расширений к `IPublishedContent` на реалистичном дереве (тысячи узлов), а не на трёх.

> [!tip] Архитектору
> Правило для команды: «оптимизация без профиля и без бенчмарка с объяснённым механизмом не принимается». Микробенчмарк — доказательство локального эффекта, а не системного.

## 9. Практическое задание

1. Запусти `BranchBench` на своём CPU с `[DisassemblyDiagnoser]`; определи: branch или cmov.
2. Сделай версию, где JIT точно оставит ветку (например, с вызовом в одной ветке), — сравни.
3. Добавь `N = 100_000` и `N = 1_000_000` — найди «ступеньки» L2/L3.
4. Запусти с `--runtimes net8.0 net11.0` и с `DOTNET_TieredPGO=0` — изменился ли вывод?
5. Включи статистический тест сравнения и запиши, что «значимо», а что нет.

## 10. Senior/Lead вопросы

- Почему бенчмарк, верный на .NET 6, может быть неверен на .NET 8+?
- Как кэш-иерархия меняет вывод о «быстрой» структуре данных?
- Когда разница «в пределах Error» и как это объяснить бизнесу?
- Как перейти от микро-выигрыша к доказательству системного эффекта?

## 11. Официальные источники

- [dotnet/performance — microbenchmark design guidelines](https://github.com/dotnet/performance/blob/main/docs/microbenchmark-design-guidelines.md)
- [BenchmarkDotNet — good practices](https://benchmarkdotnet.org/articles/guides/good-practices.html)
- [Performance Improvements in .NET (Toub)](https://devblogs.microsoft.com/dotnet/author/toub/)

## 12. Связанные заметки

- [[08 — Performance Engineering/00 — Performance Engineering]]
- [[08 — Performance Engineering/Topics/benchmarkdotnet|BenchmarkDotNet]] · [[08 — Performance Engineering/Topics/disassembly-diagnoser|Disassembly Diagnoser]]
- [[04 — JIT Compiler/Topics/branch-prediction|Branch Prediction]] · [[04 — JIT Compiler/Topics/cpu-cache|CPU Cache]] · [[04 — JIT Compiler/Topics/dynamic-pgo|Dynamic PGO]]
- [[Метапрограммирование и Zero-Allocation в .NET — курс/04 — BenchmarkDotNet как инженерный инструмент|Метапрограммирование: урок 4]]
- [[11 — Practical Labs/09--dynamic-pgo-benchmark]]
- [[00 — Dashboard]] · [[13 — Glossary/00 — Glossary]]

## 13. Критерии завершения

- [ ] Перечисляю механизмы искажения и контрмеры.
- [ ] Объяснил результат BranchBench через asm.
- [ ] Видел влияние размера данных на кэши.
- [ ] Использовал статистическое сравнение.
- [ ] Назначил review на +1/+3/+7/+14/+30 дней.
