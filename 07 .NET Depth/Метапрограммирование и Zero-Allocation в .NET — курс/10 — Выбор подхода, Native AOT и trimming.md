[[09 — Source Generators|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Практикум и итоговый тест]]

# Урок 10 — Выбор подхода, Native AOT и trimming

> [!summary] Коротко
> Пять способов «работать с типом, который библиотека не знает» отличаются тем, **когда создаётся код**: никогда (reflection), в рантайме из готовых методов (делегаты), в рантайме новый код (Expression/Emit), на этапе компиляции (Source Generators). С приходом **Native AOT** и **trimming** (serverless, контейнеры, мобильные, CLI) runtime codegen стал техническим долгом: правильный выбор по умолчанию в 2026 году — **source generator**, с reflection/делегатами как запасным путём. Архитектор оценивает не только скорость вызова, но и стартовое время, размер, AOT-совместимость, отлаживаемость и стоимость поддержки.

## Цель

Уметь выбрать технику метапрограммирования под требования, оценить AOT-готовность библиотек и проекта, и сформулировать это в ADR.

## Термины

- **Native AOT** — публикация в нативный бинарник без JIT ([[native-aot]], [[jit-vs-aot]]).
- **Trimming** — удаление неиспользуемого кода при публикации ([[trimming]]).
- **`IsAotCompatible` / `IsTrimmable`** — свойства MSBuild, включающие анализаторы в библиотеке.
- **IL2026 / IL2075 / IL3050** — предупреждения: `RequiresUnreferencedCode`, непроаннотированный reflection, `RequiresDynamicCode`.
- **Feature switch** — `RuntimeFeature.IsDynamicCodeSupported`, `[FeatureSwitchDefinition]` — ветвление на «быстрый путь с codegen» и «AOT-путь».
- **Startup time / TTFR** — время до первого ответа; критично для serverless и масштабирования.

## Теория

### Когда создаётся код

```mermaid
timeline
    title Когда появляется код маппера
    Компиляция : Source Generator — .g.cs в сборке
    Старт / первое обращение : Delegates — CreateDelegate из готовых методов
                             : Expression.Compile — новый IL через DynamicMethod
                             : IL Emit — новый IL напрямую
    Каждый вызов : Reflection — GetValue/SetValue/Invoke
```

### Матрица выбора

| Критерий | Reflection | Delegates | Expression.Compile | IL Emit | Source Generator |
|---|---|---|---|---|---|
| Скорость вызова | 🐢 | ⚡ | ⚡⚡ | ⚡⚡ | ⚡⚡ (как руками) |
| Стоимость старта | низкая | низкая | **высокая** (компиляция) | средняя | **нулевая** |
| Аллокации в hot path | boxing, `object[]` | нет (generic-мост) | нет | нет | нет |
| Native AOT | ✅ с аннотациями | ✅ (осторожно с `MakeGenericType` по struct) | 🐢 интерпретация | ❌ | ✅ |
| Trimming | ⚠️ аннотации | ⚠️ аннотации | ⚠️ | ⚠️ | ✅ |
| Типы, известные только в рантайме (плагины, динамические схемы) | ✅ | ✅ | ✅ | ✅ | ❌ |
| Отладка и читаемость | ✅ | ✅ | средне | ❌ | ✅ (обычный C#) |
| Сложность реализации | низкая | средняя | средняя | высокая | высокая (но один раз) |

### Как это делают известные библиотеки

| Библиотека | Подход | AOT-путь |
|---|---|---|
| System.Text.Json | Reflection + кэш делегатов/Emit | Source gen (`JsonSerializerContext`) |
| Dapper | IL Emit | Dapper.AOT (source gen + interceptors) |
| AutoMapper | Expression Trees | ❌ → альтернатива Mapperly (source gen) |
| EF Core | Expression Trees (запросы, shaper'ы) | Precompiled queries / compiled models (развивается; проверь статус в docs) |
| ASP.NET Core Minimal API | Reflection + Expression | Request Delegate Generator |
| Microsoft.Extensions.DependencyInjection | Reflection, Expression/IL в некоторых режимах | Работает в AOT (reflection по аннотированным конструкторам) |
| CsvHelper | Expression Trees | ограниченно |
| Sylvan.Data (`GetRecords<T>`) | Генерация биндера в рантайме (кэшируется) | проверь README для AOT-сценариев |

### Дерево решений

```mermaid
flowchart TD
    A{Типы известны<br/>на этапе компиляции?} -->|Да| B{Нужен AOT/trimming<br/>или быстрый старт?}
    A -->|Нет: плагины,<br/>динамическая схема| C{Hot path?}
    B -->|Да| SG[Source Generator<br/>или готовый: STJ, Mapperly, LoggerMessage]
    B -->|Нет| D{Есть готовая библиотека<br/>с source gen?}
    D -->|Да| SG
    D -->|Нет| E[Expression Trees + кэш<br/>или делегаты]
    C -->|Да| F{AOT нужен?}
    F -->|Нет| E
    F -->|Да| G[Delegates / generic-мост<br/>+ аннотации trimming]
    C -->|Нет| H[Reflection + кэш метаданных]
```

## Практика (C#)

Включить анализаторы в библиотеке:

```xml
<PropertyGroup>
  <IsAotCompatible>true</IsAotCompatible>        <!-- включает trim + AOT + single-file анализаторы -->
  <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  <WarningsAsErrors>$(WarningsAsErrors);IL2026;IL2067;IL2075;IL3050</WarningsAsErrors>
</PropertyGroup>
```

Проверить приложение на AOT-совместимость:

```bash
dotnet publish -c Release -r win-x64 -p:PublishAot=true
# все предупреждения IL2xxx/IL3xxx — список несовместимостей; запусти бинарник и прогони тесты
```

Двойной путь в собственной библиотеке:

```csharp
public static class MapperFactory
{
    public static Func<DbDataReader, T> Create<
        [DynamicallyAccessedMembers(DynamicallyAccessedMemberTypes.PublicProperties |
                                    DynamicallyAccessedMemberTypes.PublicParameterlessConstructor)] T>(DbDataReader reader)
        where T : new()
    {
        // 1. Сгенерированный маппер, если тип помечен атрибутом и генератор зарегистрировал его
        if (GeneratedMappers.TryGet<T>(out var generated)) return generated;

        // 2. Быстрый runtime codegen, если доступен
        if (RuntimeFeature.IsDynamicCodeSupported)
            return ExpressionMapperFactory.Build<T>(reader);

        // 3. AOT-fallback: делегаты/reflection
        return DelegateMapperFactory.Build<T>(reader);
    }
}
```

> [!note] Аннотация `[RequiresDynamicCode]`
> Если в методе есть ветка с `Expression.Compile`/Emit, анализатор потребует пометить его `[RequiresDynamicCode]` или доказать недостижимость через feature switch. `RuntimeFeature.IsDynamicCodeSupported` распознаётся AOT-компилятором как константа `false`, и ветка вырезается.

Шаблон ADR:

```markdown
# ADR-NNN: Маппинг DbDataReader → DTO в сервисе импорта
## Контекст
Импорт 10–50 млн строк/сутки; сервис публикуется как контейнер; планируем Native AOT для быстрого старта (KEDA scale-to-zero).
## Решение
Source generator (Mapperly / свой генератор) для DTO; Sylvan/ADO.NET как источник; без AutoMapper в hot path.
## Альтернативы
Expression Trees + кэш (быстро, но AOT → интерпретация); Dapper (Emit) → Dapper.AOT.
## Последствия
+ Нулевая стоимость старта, AOT, читаемый код в obj/Generated. − Время на генератор и snapshot-тесты; DTO должны быть известны при компиляции.
```

## Грабли

> [!warning] «Отключим предупреждения IL2026, всё работает»
> Работает в Debug/JIT. После `PublishAot`/`PublishTrimmed` — `MissingMethodException` в проде на редком пути. Предупреждения trimming — это ошибки, отложенные до рантайма.

> [!warning] AutoMapper / reflection-сериализация в hot path «потому что привычно»
> На больших объёмах дают и CPU, и GC, и холодный старт. Для DTO с известными типами — source gen (Mapperly, STJ context).

> [!warning] Source generator ради 3 классов
> Генератор — это отдельный проект, тесты, версия Roslyn, поддержка. Для пары типов рукописный маппер дешевле всего.

> [!warning] Микробенчмарк вызова без учёта старта
> Expression Trees выигрывают в steady state, но в serverless с частыми холодными стартами компиляция сотен деревьев съедает секунды. Мерь оба сценария (урок 4, `RunStrategy.ColdStart`).

## Самопроверка

> [!question]- Почему source generator не подходит для плагинной системы?
> Генератор видит только код, который компилируется вместе с ним. Типы из плагинов, загружаемых в рантайме, ему неизвестны — нужен runtime-подход (делегаты/expressions/reflection).

> [!question]- Как библиотека может быть быстрой на JIT и корректной в AOT одновременно?
> Ветвление по `RuntimeFeature.IsDynamicCodeSupported` (AOT вырезает ветку codegen) + аннотации trimming + по возможности source gen как основной путь.

> [!question]- Что означает предупреждение IL3050?
> Вызов метода с `[RequiresDynamicCode]` — он генерирует код в рантайме и может не работать (или работать медленно) в Native AOT.

> [!question]- Какие метрики сравнить, выбирая между Expression Trees и Source Generator для сервиса?
> Время вызова (steady state), время первого вызова и старта процесса, аллокации, размер публикации, AOT-совместимость, стоимость поддержки.

## Задание

- [ ] Опубликовать консольный проект с `ReflectionMapper`, `ExpressionMapper` и сгенерированным маппером через `PublishAot=true`; выписать все предупреждения и проверить, что реально работает в бинарнике.
- [ ] Для рабочего проекта составить таблицу: какие библиотеки используют reflection/Emit и есть ли у них source-gen-режим.
- [ ] Написать ADR по шаблону для одного решения в своём проекте.
