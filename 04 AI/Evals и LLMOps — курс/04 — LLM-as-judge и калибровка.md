[[03 — Golden sets|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — RAG-метрики]]

# Урок 4 — LLM-as-judge и калибровка

> [!summary] Коротко
> LLM-as-judge — модель, которая оценивает ответ другой модели по **рубрике**. Это единственный масштабируемый способ мерить смысл: корректность, полноту, faithfulness, тон. Но судья — тоже LLM: у него есть **систематические смещения** (позиция, длина, «своя» модель, уверенный тон) и шум. Поэтому судья — это компонент, который надо **проектировать** (узкие бинарные критерии, обоснование до вердикта, структурированный вывод) и **калибровать** против людей (agreement, kappa, confusion matrix), прежде чем доверять ему гейты.

## Цель

Уметь писать рубрики, выбирать между pointwise и pairwise оценкой, знать смещения судьи и способы их гасить, и измерять согласие судьи с человеком на размеченной выборке.

## Термины

- **Rubric** — явные критерии и шкала (например, «1 — противоречит источнику … 5 — полностью подтверждено»).
- **Pointwise** — оценка одного ответа по шкале/бинарно.
- **Pairwise** — сравнение двух ответов (A vs B), вердикт «A лучше / B лучше / ничья».
- **Reference-guided judge** — судья видит эталон и сравнивает с ним.
- **Position bias** — в pairwise судья предпочитает первый (или второй) вариант.
- **Verbosity bias** — длинные ответы получают выше оценки.
- **Self-preference bias** — судья завышает ответы своей же модели/семейства.
- **Agreement / Cohen's kappa (κ)** — согласие судьи и человека с поправкой на случайное совпадение.
- **TPR / TNR судьи** — доля правильно пойманных «плохих» и правильно пропущенных «хороших» ответов.

## Теория

### Pointwise vs pairwise

| | Pointwise | Pairwise |
|---|---|---|
| Вопрос судье | «Насколько ответ соответствует критерию?» | «Какой из двух лучше по критерию?» |
| Когда | Регрессионные гейты, абсолютные пороги, мониторинг | Выбор между промптами/моделями, A/B, тонкие различия |
| Плюсы | Один вызов на ответ, абсолютная шкала | Чувствительнее к разнице, стабильнее для «вкусовых» критериев |
| Минусы | Шкала «плывёт», 1–10 почти бессмысленна | Position bias, O(n²) при многих вариантах, нет абсолютного уровня |

Практическое правило: **бинарные pass/fail по узким критериям** для гейтов; pairwise — для исследований «какой вариант лучше».

### Как выглядит хорошая рубрика

Плохо: «Оцени качество ответа от 1 до 10».
Хорошо — один критерий, бинарный исход, определения и примеры граничных случаев:

```text
Критерий: FAITHFULNESS (опора на контекст)
PASS — каждое фактическое утверждение ответа подтверждается фрагментами <context>.
       Общие связки и вежливые фразы не считаются утверждениями.
FAIL — есть хотя бы одно утверждение, которого нет в <context> или которое ему противоречит
       (цифры, даты, условия, имена).
Граничные случаи:
- Ответ «в документах этого нет» при пустом контексте → PASS.
- Округление «около 2 недель» при «14 дней» → PASS. «Месяц» при «14 дней» → FAIL.
Сначала выпиши утверждения ответа и для каждого — подтверждающий фрагмент или «нет».
Затем вердикт.
```

Принципы:
1. **Один критерий — один судья** (или один вызов со структурой по критериям). Смешанная «общая оценка» не калибруется.
2. **Рассуждение до вердикта** (claims → evidence → verdict). На моделях с adaptive thinking это происходит и внутри, но явный список утверждений даёт объяснимость в отчёте.
3. **Structured output**: `{claims:[…], verdict:"pass|fail", reason:"…"}` — парсится надёжно.
4. **Few-shot из калибровочного набора** — 2–4 размеченных человеком примера, особенно граничных.
5. **Судья сильнее или другой, чем SUT**: SUT `claude-sonnet-5-5` → судья `claude-opus-5-5` (или модель другого провайдера для кросс-проверки self-preference).

### Смещения и что с ними делать

| Смещение | Как проявляется | Митигация |
|---|---|---|
| Position | В pairwise чаще выигрывает A | Прогонять обе перестановки; засчитывать победу только при согласии, иначе ничья |
| Verbosity | Длинное = «полнее» | В рубрике: «длина не является достоинством»; отдельная метрика лаконичности |
| Self-preference | Судья Claude любит стиль Claude | Судья из другого семейства для контрольной выборки; калибровка против людей |
| Authority/tone | Уверенный тон проходит | Требовать доказательство (цитату контекста) для каждого утверждения |
| Leniency drift | Со временем/версией судьи оценки мягчеют | Фиксировать версию модели судьи и промпта; калибровка при апгрейде |

### Калибровка: можно ли верить судье

```mermaid
flowchart LR
    A["Выборка 50–100 ответов<br/>(стратифицированная)"] --> B["Разметка людьми<br/>2 разметчика"]
    B --> C["Agreement людей<br/>κ ≥ 0.6?"]
    C -- нет --> R["Уточнить критерий/рубрику"]
    R --> B
    C -- да --> D["Прогон судьи"]
    D --> E["Confusion matrix<br/>судья vs человек"]
    E --> F{"TPR и TNR ≥ 0.85?"}
    F -- нет --> G["Правка рубрики,<br/>few-shot граничных"]
    G --> D
    F -- да --> H["Судья допущен к гейту<br/>версия зафиксирована"]
```

Важно: если **люди не согласны между собой** (κ < 0.6), проблема в критерии, а не в судье. Сначала договорись, что такое «хорошо».

Почему TPR/TNR, а не accuracy: если 90% ответов хорошие, судья «всегда PASS» даёт accuracy 0.9 и ловит 0% проблем. Важно, чтобы судья ловил плохие ответы (TPR по классу FAIL) и не шумел на хороших (TNR).

### Встроенные судьи MEAI

`RelevanceEvaluator`, `CompletenessEvaluator`, `GroundednessEvaluator`, `EquivalenceEvaluator` и др. — готовые промпты-рубрики с числовой шкалой и `Interpretation` (Good/Unacceptable…). Удобно для старта и отчётов; для гейтов на важных критериях пиши **свой** `IEvaluator` с рубрикой под домен и калибруй его. ⚠️ Шкала встроенных evaluators (обычно 1–5) и пороги интерпретации — сверить с документацией текущей версии.

## Практика

Свой бинарный судья faithfulness как `IEvaluator` со structured output:

```csharp
// Контекст RAG, который передаём судье (используется и в уроке 5)
public sealed class RagContext(IReadOnlyList<string> chunks)
    : EvaluationContext("RAG context", string.Join("\n---\n", chunks))   // ⚠️ ctor EvaluationContext
{
    public IReadOnlyList<string> Chunks { get; } = chunks;
}

public sealed record ClaimCheck(string Claim, string? Evidence, bool Supported);
public sealed record FaithVerdict(ClaimCheck[] Claims, string Verdict, string Reason);

public sealed class FaithfulnessJudge(string rubric) : IEvaluator
{
    public const string MetricName = "Faithfulness (binary)";
    public IReadOnlyCollection<string> EvaluationMetricNames => [MetricName];

    public async ValueTask<EvaluationResult> EvaluateAsync(
        IEnumerable<ChatMessage> messages, ChatResponse modelResponse,
        ChatConfiguration? chatConfiguration = null,
        IEnumerable<EvaluationContext>? additionalContext = null,
        CancellationToken ct = default)
    {
        var ctx = additionalContext?.OfType<RagContext>().Single()
                  ?? throw new InvalidOperationException("RagContext required");
        var judge = chatConfiguration!.ChatClient;

        var prompt = $"""
            {rubric}
            <question>{messages.Last().Text}</question>
            <context>{string.Join("\n---\n", ctx.Chunks)}</context>
            <answer>{modelResponse.Text}</answer>
            """;
        var res = await judge.GetResponseAsync<FaithVerdict>(prompt, cancellationToken: ct);
        var v = res.Result;
        bool pass = v.Verdict.Equals("pass", StringComparison.OrdinalIgnoreCase);

        var m = new BooleanMetric(MetricName, pass, v.Reason);
        m.Interpretation = new(pass ? EvaluationRating.Good : EvaluationRating.Unacceptable, failed: !pass);
        m.AddDiagnostics(EvaluationDiagnostic.Informational(          // ⚠️ имя API диагностики — сверить
            string.Join("\n", v.Claims.Select(c => $"{(c.Supported ? "✔" : "✘")} {c.Claim}"))));
        return new EvaluationResult(m);
    }
}
```

> [!note] Детерминизм судьи
> На моделях Claude 5 параметры `temperature`/`top_p` убраны (запрос с ними получает 400), «temperature 0» как способ стабилизации недоступен. Стабильность судьи достигается узкой бинарной рубрикой, structured output, кэшированием ответов судьи (MEAI response caching) и, при необходимости, голосованием 3 прогонов. Не ставь `ChatOptions.Temperature` для Claude 5 — ⚠️ проверь, пробрасывает ли адаптер это поле.

Pairwise с перестановкой против position bias:

```csharp
public async Task<string> CompareAsync(IChatClient judge, string q, string a, string b, CancellationToken ct)
{
    async Task<string> Ask(string first, string second) =>
        (await judge.GetResponseAsync<PairVerdict>(PairPrompt(q, first, second), cancellationToken: ct)).Result.Winner; // "1"|"2"|"tie"

    var ab = await Ask(a, b);
    var ba = await Ask(b, a);
    return (ab, ba) switch
    {
        ("1", "2") => "A",
        ("2", "1") => "B",
        _          => "tie"     // судья противоречит себе → не засчитываем
    };
}
```

Калибровка: Cohen's kappa и TPR/TNR.

```csharp
public static (double Kappa, double Tpr, double Tnr) Calibrate(IReadOnlyList<(bool HumanPass, bool JudgePass)> rows)
{
    double n = rows.Count;
    double tp = rows.Count(r => !r.HumanPass && !r.JudgePass);   // «положительный» класс = FAIL (ловим проблемы)
    double tn = rows.Count(r =>  r.HumanPass &&  r.JudgePass);
    double fp = rows.Count(r =>  r.HumanPass && !r.JudgePass);
    double fn = rows.Count(r => !r.HumanPass &&  r.JudgePass);

    double po = (tp + tn) / n;
    double pHumanFail = (tp + fn) / n, pJudgeFail = (tp + fp) / n;
    double pe = pHumanFail * pJudgeFail + (1 - pHumanFail) * (1 - pJudgeFail);
    return ((po - pe) / (1 - pe), tp / (tp + fn), tn / (tn + fp));
}
```

## Грабли

> [!warning] Шкала 1–10 «на всё»
> Судья выдаёт 7 и 8 почти случайно; разница между ними не значит ничего. Бинарные узкие критерии или 3-уровневая шкала с определениями.

> [!warning] Судья = SUT
> Sonnet оценивает Sonnet — self-preference и общие слепые пятна (если модель не знает, что выдумала, она не заметит этого и как судья). Судья сильнее и/или из другого семейства на контрольной выборке.

> [!warning] Никто не проверил судью
> Гейт на некалиброванном судье блокирует хорошие PR и пропускает плохие. Минимум 50 размеченных людьми ответов перед тем, как судья станет блокирующим.

> [!warning] Тихий апгрейд судьи
> Сменил `claude-opus-5-5` на новую модель — оценки сдвинулись, baseline больше не сравним. Версия судьи и рубрики — часть «версии метрики»; при смене — перекалибровка и новый baseline.

> [!warning] Судья видит лишнее
> Если судья faithfulness видит эталонный ответ, он начинает оценивать корректность, а не опору на контекст. Каждому критерию — только нужные ему входы.

## 💡 Архитектор-угол

Судья — это **ML-компонент с собственным SLA**: версия, рубрика, калибровочный набор, метрики согласия, владелец. Опиши его в ADR так же, как описываешь внешнюю зависимость: «Judge-Faithfulness v2: claude-opus-5-5, рубрика `rubrics/faithfulness.v2.md`, κ = 0.78, TPR 0.91, TNR 0.88 на 80 ответах (разметка 2026-12), перекалибровка при смене модели или раз в квартал». Для заказчика это превращает «AI проверяет AI» из магии в процесс с цифрами.

## Самопроверка

> [!question]- Когда pairwise лучше pointwise?
> Когда нужно выбрать лучший из вариантов (промпт A vs B, модель X vs Y) или критерий «вкусовой» и абсолютная шкала нестабильна. Pairwise чувствительнее к различиям, но не даёт абсолютного уровня и требует борьбы с position bias.

> [!question]- Как бороться с position bias?
> Прогонять обе перестановки (A,B) и (B,A); засчитывать победу только при согласованном вердикте, иначе ничья. Плюс рандомизация порядка в больших прогонах.

> [!question]- Почему accuracy судьи — плохая метрика калибровки?
> При дисбалансе классов (большинство ответов хорошие) тривиальный судья «всегда PASS» имеет высокую accuracy, но не ловит проблем. Нужны TPR по классу FAIL, TNR и kappa.

> [!question]- Что делать, если два человека-разметчика не согласны между собой?
> Критерий неоднозначен. Уточнить определение, добавить граничные примеры, переразметить. Калибровать судью против несогласных людей бессмысленно.

> [!question]- Как стабилизировать судью на Claude 5, если temperature недоступна?
> Узкая бинарная рубрика, явный порядок рассуждений, structured output, few-shot граничных случаев, кэширование вердиктов, голосование нескольких прогонов для спорных кейсов.

## Задание

- [ ] Написать рубрики `evals/rubrics/faithfulness.v1.md` и `correctness.v1.md` (с граничными случаями).
- [ ] Реализовать `FaithfulnessJudge` и `CorrectnessJudge` (reference-guided) как `IEvaluator`, судья — `claude-opus-5-5`.
- [ ] Разметить вручную 40 ответов EvalLab (pass/fail по обоим критериям), посчитать κ, TPR, TNR судей; записать в `evals/judges.md`.
- [ ] Итерировать рубрику, пока TPR и TNR ≥ 0.85; зафиксировать версию судьи.
- [ ] Реализовать `CompareAsync` с перестановкой и сравнить два варианта system prompt RAG на 20 кейсах.
