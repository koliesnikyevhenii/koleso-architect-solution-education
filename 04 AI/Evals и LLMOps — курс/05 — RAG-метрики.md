[[04 — LLM-as-judge и калибровка|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Agent и trajectory evals]]

# Урок 5 — RAG-метрики

> [!summary] Коротко
> RAG ломается в двух местах: **retrieval** (не нашли нужное или принесли мусор) и **generation** (нашли, но ответили мимо или выдумали). Метрики должны это **разделять**, иначе чинишь не то. Retrieval: *context recall* (нашли ли всё нужное), *context precision* (сколько мусора и насколько высоко нужное), классические recall@k/MRR/nDCG. Generation: *faithfulness/groundedness* (только из контекста), *answer relevance* (ответ на вопрос), *correctness* (совпадает с эталоном). Подход Ragas — эти понятия; в .NET мы реализуем их сами поверх `Microsoft.Extensions.AI.Evaluation`, комбинируя ID-метрики, встроенные `GroundednessEvaluator`/`RetrievalEvaluator` и свои судьи.

## Цель

Построить для EvalLab полный набор RAG-метрик с разделением retrieval/generation, понимать формулы и ограничения каждой и уметь по их комбинации диагностировать, где сломан пайплайн.

## Термины

- **Context recall** — доля нужной информации (эталонных источников/фактов), которая попала в найденный контекст.
- **Context precision** — доля релевантных чанков среди найденных, с учётом ранга (релевантные выше — лучше).
- **Recall@k / Hit rate@k** — нашёлся ли хоть один (или какая доля) ожидаемых документов в top-k.
- **MRR** — средний обратный ранг первого релевантного результата.
- **nDCG@k** — качество ранжирования с убывающим весом позиции.
- **Faithfulness / groundedness** — доля утверждений ответа, подтверждённых контекстом.
- **Answer relevance** — насколько ответ адресует вопрос (а не соседнюю тему).
- **Answer correctness** — соответствие эталону (факты `must_include`, equivalence-судья).
- **Abstention accuracy** — правильно ли система отказывается, когда ответа нет.

## Теория

### Карта метрик

```mermaid
flowchart LR
    Q["Вопрос"] --> R["Retriever"]
    R --> C["Контекст<br/>top-k чанков"]
    C --> G["Generator<br/>Claude"]
    G --> A["Ответ + цитаты"]
    R -. "context recall<br/>context precision<br/>recall@k, MRR, nDCG" .- C
    C -. "faithfulness<br/>(ответ ↔ контекст)" .- A
    Q -. "answer relevance<br/>(ответ ↔ вопрос)" .- A
    A -. "correctness<br/>(ответ ↔ эталон)" .- E["Эталон golden set"]
```

### Как читать комбинации

| Context recall | Faithfulness | Correctness | Диагноз | Куда смотреть |
|---|---|---|---|---|
| Низкий | Высокий | Низкий | Модель честно ответила по неверному контексту | Chunking, hybrid, reranker, query rewrite, фильтры `culture` |
| Высокий | Низкий | Низкий | Нужное нашли, но модель выдумала/смешала | Промпт, инструкции цитирования, слишком много контекста (lost in the middle) |
| Высокий | Высокий | Низкий | Ответ верен по контексту, но эталон другой | Устаревший эталон или контент; противоречивые страницы |
| Высокий | Высокий | Высокий, но relevance низкая | Отвечает правду, но не на тот вопрос | Промпт, переформулировка запроса |
| Низкий | — | Отказ | Правильный отказ? Проверь `kind` кейса | Abstention-порог |

### Retrieval-метрики: ID-based vs LLM-based

- **ID-based** (детерминированные): у кейса есть `expected_sources` → считаем recall@k, MRR, nDCG по `contentKey`. Дёшево, стабильно, гоняется на каждом PR. Минус: нужна разметка источников, и считается «нашли документ», а не «нашли нужный абзац».
- **LLM-based** (Ragas-подход): судья решает для каждого чанка «релевантен ли он вопросу/эталону» (precision) и «какие утверждения эталона подтверждаются контекстом» (recall). Не требует ID, работает для синтетики и прод-семплов, но стоит токенов и требует калибровки.

Формулы (ID-based, для одного кейса; потом усредняем по набору и срезам):

- `recall@k = |relevant ∩ top_k| / |relevant|`
- `MRR = 1 / rank(first relevant)` (0, если не найден)
- `context precision@k (rank-aware) = (Σ_{i≤k} precision@i · rel_i) / (число релевантных в top-k)` — это Average Precision, она же «context precision» в духе Ragas.
- `nDCG@k = DCG@k / IDCG@k`, `DCG = Σ rel_i / log2(i+1)`.

### Generation-метрики

- **Faithfulness** = поддержанные утверждения / все утверждения (claim-level), либо бинарный судья из урока 4. Claim-level чувствительнее, бинарный — проще калибровать. Для гейтов — бинарный; для исследования — claim-level.
- **Answer relevance** — в Ragas считается через «сгенерируй вопросы по ответу и сравни embeddings с исходным»; на практике проще и надёжнее судья с рубрикой или встроенный `RelevanceEvaluator`.
- **Correctness** — `must_include`/`must_not_include` (код) + `EquivalenceEvaluator` или свой reference-guided судья.
- **Citation accuracy** — цитаты указывают на чанки, которые действительно подтверждают утверждение (а не просто присутствуют в контексте).

### Встроенные evaluators MEAI для RAG

| Evaluator | Что даёт | Нужен контекст |
|---|---|---|
| `GroundednessEvaluator` | Опора ответа на контекст (≈ faithfulness) | `GroundednessEvaluatorContext` (текст контекста) |
| `RetrievalEvaluator` | Качество найденных чанков для запроса (≈ LLM-based context precision) | `RetrievalEvaluatorContext` (список чанков) |
| `RelevanceEvaluator` | Answer relevance | — |
| `EquivalenceEvaluator` | Похожесть на эталон | `EquivalenceEvaluatorContext` (ground truth) |
| `CompletenessEvaluator` | Полнота относительно эталона | `CompletenessEvaluatorContext` |
| `GroundednessProEvaluator` (`.Safety`) | Groundedness через Azure AI Foundry | Azure-подписка |

⚠️ Сигнатуры конструкторов `*EvaluatorContext` сверить с текущей версией пакета; ниже — по документации пространства имён `Microsoft.Extensions.AI.Evaluation.Quality`.

## Практика

ID-based retrieval-метрики как чистые функции (их же можно покрыть unit-тестами):

```csharp
public static class RetrievalMetrics
{
    public static double RecallAtK(IReadOnlyList<string> ranked, IReadOnlySet<string> relevant, int k) =>
        relevant.Count == 0 ? 1 : ranked.Take(k).Distinct().Count(relevant.Contains) / (double)relevant.Count;

    public static double Mrr(IReadOnlyList<string> ranked, IReadOnlySet<string> relevant)
    {
        for (int i = 0; i < ranked.Count; i++)
            if (relevant.Contains(ranked[i])) return 1.0 / (i + 1);
        return 0;
    }

    public static double AveragePrecisionAtK(IReadOnlyList<string> ranked, IReadOnlySet<string> relevant, int k)
    {
        double hits = 0, sum = 0;
        for (int i = 0; i < Math.Min(k, ranked.Count); i++)
            if (relevant.Contains(ranked[i])) { hits++; sum += hits / (i + 1); }
        return hits == 0 ? 0 : sum / hits;
    }
}
```

Обёртка в `IEvaluator`, чтобы метрики попали в общий отчёт:

```csharp
public sealed class RetrievalIdEvaluator(int k = 5) : IEvaluator
{
    public IReadOnlyCollection<string> EvaluationMetricNames => ["Recall@k", "MRR", "Context precision@k"];

    public ValueTask<EvaluationResult> EvaluateAsync(IEnumerable<ChatMessage> messages, ChatResponse response,
        ChatConfiguration? cfg = null, IEnumerable<EvaluationContext>? ctx = null, CancellationToken ct = default)
    {
        var exp = ctx!.OfType<ExpectedSourcesContext>().Single();
        var ranked = ctx!.OfType<RankedSourcesContext>().Single().ContentKeys;   // contentKey найденных чанков по рангу
        var rel = exp.ContentKeys.ToHashSet();

        return ValueTask.FromResult(new EvaluationResult(
            new NumericMetric("Recall@k", RetrievalMetrics.RecallAtK(ranked, rel, k)),
            new NumericMetric("MRR", RetrievalMetrics.Mrr(ranked, rel)),
            new NumericMetric("Context precision@k", RetrievalMetrics.AveragePrecisionAtK(ranked, rel, k))));
    }
}
```

Сборка полного набора для одного кейса:

```csharp
IEvaluator[] evaluators =
[
    new RetrievalIdEvaluator(k: 5),                      // deterministic
    new MustIncludeEvaluator(),                          // deterministic: must_include / must_not_include
    new AbstentionEvaluator(),                           // deterministic
    new GroundednessEvaluator(),                         // MEAI judge
    new RetrievalEvaluator(),                            // MEAI judge (LLM-based precision)
    new RelevanceEvaluator(),                            // MEAI judge
    new FaithfulnessJudge(File.ReadAllText("evals/rubrics/faithfulness.v1.md")),   // свой, калиброванный
];

EvaluationResult r = await run.EvaluateAsync(messages, response, additionalContext:
[
    new ExpectedSourcesContext(c.ExpectedSources),
    new RankedSourcesContext(answer.Context.Select(x => x.ContentKey).ToList()),
    new RagContext(answer.Context.Select(x => x.Text).ToList()),
    new GroundednessEvaluatorContext(string.Join("\n---\n", answer.Context.Select(x => x.Text))),   // ⚠️ ctor
    new RetrievalEvaluatorContext(answer.Context.Select(x => x.Text)),                             // ⚠️ ctor
    new MustIncludeContext(c.MustInclude, c.MustNotInclude),
]);
```

Агрегация по срезам после прогона (из сохранённых результатов или собранных в памяти):

```csharp
var bySlice = results
    .SelectMany(r => r.Case.Slice.Select(s => (Slice: s, r.Faithful, r.RecallAt5)))
    .GroupBy(x => x.Slice)
    .Select(g => new { g.Key, N = g.Count(),
                       Faith = g.Average(x => x.Faithful ? 1.0 : 0), Recall5 = g.Average(x => x.RecallAt5) })
    .OrderBy(x => x.Faith);
```

Эксперимент «по одному параметру» (как в Этапе 2, День 29), но теперь с полным набором метрик: chunk size 300/600/1000 токенов × reranker on/off → таблица recall@5, precision@5, faithfulness, correctness, стоимость на запрос.

## Грабли

> [!warning] Только end-to-end метрика
> «Correctness 78%» не говорит, чинить ли retriever или промпт. Всегда пары retrieval + generation.

> [!warning] Recall по документу, а ответ в другом абзаце
> ID-based recall засчитает документ, даже если чанк из него — не тот абзац. Для длинных страниц Umbraco размечай `expected_chunks` или дополняй LLM-based context recall.

> [!warning] Faithfulness без проверки отказов
> Ответ «не знаю» всегда faithful. Система, которая отказывается на 40% вопросов, получит отличную faithfulness. Смотри вместе с abstention accuracy и correctness.

> [!warning] Перемешанные языки
> Вопрос на иврите, контент на английском, эталон на русском — судья путается. Кейсы и эталоны в одной `culture`, фильтр retrieval по `culture` — отдельно проверяемый инвариант.

> [!warning] Ragas-числа как стандарт
> Ragas-метрики — реализация через конкретные промпты; другая реализация (MEAI, твоя) даёт другие числа. Сравнивай только внутри одной реализации и версии судьи.

## 💡 Архитектор-угол

Таблица «комбинация метрик → диагноз → куда смотреть» — готовый **runbook качества RAG** для команды. В ADR «Managed vs DIY RAG» (Bedrock Knowledge Bases vs свой pgvector — см. Модуль 2 [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трека]]) сравнивай варианты одним и тем же харнессом: retrieval-метрики по ID + faithfulness + стоимость на 1000 вопросов. Managed-решение, которое нельзя прогнать через твой eval-набор, нельзя и выбрать обоснованно.

## Самопроверка

> [!question]- Context recall низкий, faithfulness высокая. Что чинить?
> Retrieval: модель честно отвечает по неверному/неполному контексту. Chunking, hybrid search, reranker, переформулировка запроса, фильтры метаданных.

> [!question]- Чем context precision отличается от recall@k?
> Recall@k — нашли ли нужное в top-k. Precision (rank-aware, AP) — сколько мусора среди найденного и насколько высоко стоят релевантные чанки. Можно иметь recall 1.0 и низкую precision (нужное на 5-м месте среди шума).

> [!question]- Почему высокая faithfulness не значит хороший RAG?
> Отказы и пустые ответы формально faithful; ответ может быть опорным, но неверным (устаревший контент) или не по вопросу. Нужны correctness, relevance и abstention accuracy.

> [!question]- Когда ID-based метрики, а когда LLM-based?
> ID-based — когда есть разметка источников (golden set), на каждом PR, дёшево и стабильно. LLM-based — для синтетики, прод-семплов без разметки и для оценки на уровне абзаца; дороже и требует калибровки.

> [!question]- Что такое citation accuracy и чем она отличается от наличия цитаты?
> Наличие — ответ ссылается хоть на что-то. Accuracy — цитируемый фрагмент действительно подтверждает конкретное утверждение. Проверяется судьёй по парам «утверждение — цитата».

## Задание

- [ ] Реализовать `RetrievalMetrics` + unit-тесты на формулы (ручные примеры).
- [ ] Обернуть в `RetrievalIdEvaluator`, подключить `GroundednessEvaluator`, `RetrievalEvaluator`, `RelevanceEvaluator` и свой `FaithfulnessJudge`.
- [ ] Прогнать golden v1, сохранить baseline в `evals/baseline.json` (метрики целиком и по срезам `culture`, `kind`, `source`).
- [ ] Эксперимент: 3 размера чанка × reranker on/off; таблица в `evals/experiments.md` с выводом и ADR-черновиком выбранной конфигурации.
- [ ] Найти минимум 3 кейса в каждой строке диагностической таблицы и записать, что ты исправил.
