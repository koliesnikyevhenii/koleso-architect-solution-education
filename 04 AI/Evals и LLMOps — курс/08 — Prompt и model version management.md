[[07 — Tracing и OpenTelemetry GenAI|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Regression gates в CI]]

# Урок 8 — Prompt и model version management

> [!summary] Коротко
> Промпт и выбор модели — это **конфигурация поведения продукта**, и её надо версионировать так же строго, как код и схему БД. Версия LLM-фичи = `(prompt template vN, model ID, параметры: effort/max_tokens/tools, retrieval config, judge version)`. Любое изменение этого кортежа проходит evals (урок 9), выкатывается через **canary** или **A/B** с онлайн-метриками и откатывается переключением метки, а не деплоем. Prompt registry — хранилище версий с метками `production`/`staging`; на старте это просто папка в репозитории, а Langfuse/Bedrock Prompt Management — когда промпты должны менять не только разработчики.

## Цель

Спроектировать для EvalLab управление версиями промптов и моделей: формат хранения, метки окружений, связь с трейсами и evals, A/B и canary-выкатку, процедуру апгрейда модели.

## Термины

- **Prompt template** — текст с переменными (`{question}`, `{context}`), инструкциями и примерами.
- **Prompt registry** — хранилище версий промптов с метаданными (автор, дата, ссылка на eval-отчёт) и метками.
- **Label / alias** — указатель на версию: `production → v7`, `staging → v8`. Откат = перевод метки.
- **Model pinning** — фиксация конкретного ID модели (`claude-sonnet-5-5`), а не «последней».
- **A/B test** — параллельно две версии на разных долях трафика, сравнение онлайн-метрик со статистикой.
- **Canary** — новая версия на 1–10% трафика с автоматическими критериями отката.
- **Shadow mode** — новая версия получает копию трафика, ответы пользователю не показываются, только оцениваются.
- **Feature flag** — переключатель версии на уровне пользователя/тенанта (например, через Azure App Configuration / AWS AppConfig).

## Теория

### Что версионируем

```mermaid
flowchart LR
    subgraph Release["LLM-фича: rag-answer@2026.12.3"]
      P["Prompt template<br/>rag-answer v8"]
      M["Model<br/>claude-sonnet-5-5"]
      O["Options<br/>effort=low, max_tokens=1200"]
      R["Retrieval config<br/>k=6, hybrid, rerank"]
      J["Judge<br/>faithfulness v2 / opus-5-5"]
    end
    Release --> E["Eval report<br/>golden v3"]
    Release --> T["Трейсы:<br/>gen_ai.prompt.version"]
```

Изменение **любого** элемента — новая версия фичи. Удобно хранить «манифест» фичи одним файлом.

### Где хранить: варианты

| Вариант | Плюсы | Минусы | Когда |
|---|---|---|---|
| Файлы в репозитории (`prompts/rag-answer/v8.md` + манифест) | Ревью в PR, evals в CI, история в git, ноль инфраструктуры | Изменение = деплой (или sync в конфиг) | Старт, команда разработчиков |
| Конфиг-сервис (AWS AppConfig / Azure App Configuration) | Переключение меток без деплоя, feature flags, постепенная выкатка | Нужен sync из репозитория, свой аудит | Прод: canary и откат по метке |
| Langfuse Prompt Management | UI для не-разработчиков, метки, связь с трейсами и оценками | Ещё одна зависимость в рантайме (кэшируй!) | Промпты правят PM/контент |
| Amazon Bedrock Prompt Management ⚠️ | Нативно в AWS, версии, связка с Bedrock Flows | Привязка к Bedrock | AWS-проекты на Bedrock |

Практичный гибрид: **источник истины — репозиторий** (PR + evals), CI публикует утверждённую версию в конфиг-сервис/registry, рантайм читает по метке и кэширует.

### Правила для промптов

1. **Неизменяемость версий**: v7 никогда не редактируется; правка = v8.
2. **Метаданные**: автор, причина, ссылка на eval-отчёт и baseline, совместимые модели.
3. **Шаблон отделён от кода**: никаких промптов в string-литералах по всему коду — иначе их не версионировать и не оценить.
4. **Стабильный префикс** для prompt caching (урок 11): изменяемое (вопрос, контекст) — в конце.
5. **Связь с трейсами**: `gen_ai.prompt.name`/`version` в каждом вызове (урок 7).

### Апгрейд модели — отдельный процесс

Новая модель — это не «поменять строку». Чек-лист:
1. Прочитать migration guide провайдера (у Claude 5: нет `temperature`, adaptive thinking, другие effort-дефолты, нельзя форсировать `tool_choice`).
2. Прогнать полный golden set + capability set; сравнить по срезам; отдельно — стоимость и латентность.
3. Перекалибровать судью, если меняется и он.
4. Shadow или canary 5–10% → online-метрики (урок 10) → 50% → 100%.
5. Старая версия остаётся доступной меткой до конца окна отката. ⚠️ Следи за датами retirement моделей у провайдера/в Bedrock — они задают крайний срок миграции.

### A/B vs canary vs shadow

| | Цель | Риск для пользователя | Метрики |
|---|---|---|---|
| Shadow | Проверить без риска | Нет | Online judge, латентность, стоимость |
| Canary | Безопасно выкатить | Малый, с автооткатом | Ошибки, отказы, 👎-rate, judge-семпл |
| A/B | Выбрать лучший вариант | Половина видит худший | Бизнес-метрики (решён ли вопрос, эскалации) со статистической значимостью |

Для A/B нужны **достаточные выборки**: чтобы заметить разницу 👍-rate 70% vs 73%, нужны тысячи оценённых диалогов на вариант. На небольшом сайте A/B по фидбеку пользователей часто статистически бессилен — тогда опирайся на offline-evals + canary.

## Практика

Структура в репозитории:

```text
prompts/
  rag-answer/
    v7.md
    v8.md
    manifest.json        # метки и метаданные
evals/
  reports/rag-answer-v8-golden-v3.html
```

`manifest.json`:

```json
{
  "name": "rag-answer",
  "labels": { "production": 7, "staging": 8 },
  "versions": {
    "7": { "model": "claude-sonnet-5-5", "effort": "low", "maxTokens": 1200,
           "author": "yk", "created": "2026-11-20", "eval": "evals/reports/rag-answer-v7-golden-v2.html" },
    "8": { "model": "claude-sonnet-5-5", "effort": "low", "maxTokens": 1200,
           "author": "yk", "created": "2026-12-10", "eval": "evals/reports/rag-answer-v8-golden-v3.html",
           "change": "Явное правило: цитировать contentKey после каждого утверждения" }
  }
}
```

Registry с кэшем и выбором варианта по пользователю (детерминированный хэш — один пользователь всегда в одной группе):

```csharp
public sealed record PromptVersion(string Name, int Version, string Template, string Model, string Effort, int MaxTokens);

public interface IPromptRegistry
{
    ValueTask<PromptVersion> GetAsync(string name, string label, CancellationToken ct = default);
}

public sealed class CanaryPromptSelector(IPromptRegistry registry, IOptionsMonitor<CanaryOptions> opts)
{
    public async ValueTask<PromptVersion> SelectAsync(string name, string userId, CancellationToken ct)
    {
        var o = opts.CurrentValue;                          // { "rag-answer": { "CandidateLabel": "staging", "Percent": 10 } }
        if (o.Rollouts.TryGetValue(name, out var r) && Bucket(userId) < r.Percent)
            return await registry.GetAsync(name, r.CandidateLabel, ct);
        return await registry.GetAsync(name, "production", ct);
    }

    static int Bucket(string userId) =>
        (int)(BinaryPrimitives.ReadUInt32LittleEndian(SHA256.HashData(Encoding.UTF8.GetBytes(userId))) % 100);
}
```

Применение версии к вызову Claude через MEAI (effort — провайдер-специфичный параметр):

```csharp
var pv = await selector.SelectAsync("rag-answer", userId, ct);
var options = new ChatOptions
{
    ModelId = pv.Model,
    MaxOutputTokens = pv.MaxTokens,
    AdditionalProperties = new() { ["prompt.version"] = pv.Version }   // для PromptTagChatClient (урок 7)
};
// ⚠️ Как передать output_config.effort через IChatClient-адаптер Anthropic (RawRepresentationFactory /
//    AdditionalProperties) — сверить с README anthropic-sdk-csharp; иначе — отдельные клиенты на каждый effort.
var res = await chat.GetResponseAsync(Render(pv.Template, question, chunks), options, ct);
```

Автооткат canary — правило мониторинга (урок 10): если на группе `staging` за 30 минут 👎-rate или доля отказов выше production на X п.п., или ошибки > 2% — `Percent = 0` в конфиге (вручную или через автоматизацию).

## Грабли

> [!warning] Промпт правят «на горячую» в проде
> Правка текста в UI registry без evals — это деплой без тестов. Метка `production` переводится только на версию с приложенным eval-отчётом.

> [!warning] Модель «latest»
> Алиас «последняя модель» меняет поведение без твоего ведома. Pin конкретного ID, апгрейд — осознанный процесс с evals.

> [!warning] Registry в критическом пути без кэша
> Если каждый запрос ходит в Langfuse/AppConfig за промптом, его недоступность кладёт фичу. Кэш в памяти + fallback на последнюю известную/зашитую версию.

> [!warning] A/B без расчёта выборки
> Объявить победителя по 200 оценкам — шум. Считай необходимый размер выборки заранее или используй последовательные тесты; иначе — offline-evals + canary.

> [!warning] Пользователь прыгает между вариантами
> Случайный выбор версии на каждый запрос ломает многоходовый диалог и портит метрики. Детерминированный бакет по пользователю/сессии.

## 💡 Архитектор-угол

Для заказчика это ответ на «а если новая версия бота начнёт нести чушь?» — **откат за минуту переключением метки**, без деплоя, с трейсами, показывающими, какая версия что ответила. Опиши в ADR модель владения: кто может менять промпты (разработчики через PR; контент-команда — через registry только в `staging`), кто переводит `production`, какие evals обязательны. Это же снимает конфликт «маркетинг хочет поменять тон» vs «разработка боится регрессий»: тон меняется через тот же процесс с human eval на 30 ответах.

## Самопроверка

> [!question]- Что входит в «версию» LLM-фичи?
> Промпт-шаблон, ID модели, параметры (effort, max tokens, tools), конфигурация retrieval, версия судьи для оценки. Изменение любого — новая версия, требующая evals.

> [!question]- Почему версии промптов должны быть неизменяемыми?
> Чтобы метрики, трейсы и eval-отчёты однозначно ссылались на конкретный текст; откат возвращал ровно то, что работало; аудит был возможен.

> [!question]- Чем canary отличается от A/B?
> Canary — безопасная выкатка новой версии на малую долю с автооткатом по защитным метрикам. A/B — эксперимент для выбора лучшего варианта по целевой метрике со статистической значимостью.

> [!question]- Что нужно сделать перед апгрейдом модели, кроме смены ID?
> Изучить migration guide (параметры, поведение), прогнать golden + capability наборы по срезам, сравнить стоимость/латентность, перекалибровать судью при необходимости, shadow/canary, держать старую версию до конца окна отката.

> [!question]- Почему бакет canary выбирается хэшем пользователя?
> Стабильность: пользователь всегда в одной группе, диалоги не ломаются, метрики групп сравнимы.

## Задание

- [ ] Вынести промпт RAG из кода в `prompts/rag-answer/v1.md` + `manifest.json`; реализовать `FileSystemPromptRegistry` с кэшем.
- [ ] Добавить `CanaryPromptSelector` с настройкой процента в `appsettings`/AppConfig.
- [ ] Сделать v2 промпта (правило цитирования), прогнать evals v1 vs v2, приложить отчёт к манифесту.
- [ ] Проверить в трейсах, что `gen_ai.prompt.version` различается для групп canary.
- [ ] Написать `docs/runbooks/model-upgrade.md` — чек-лист апгрейда модели по этому уроку.
