# How do you evaluate an LLM feature?

> [!success] Short answer (30 seconds)
> - LLM output is **non-deterministic and open-ended**, so unit tests aren't enough. You evaluate with a **golden set** (real inputs + expected properties), **automated graders** (code checks, LLM-as-judge calibrated against humans) and **online signals** (feedback, task success, cost, latency).
> - Start from the **failure modes** that matter for the business, not from generic metrics. Define them as rubrics before writing prompts — "eval-driven development".
> - Evals run in three places: **offline** during development, as a **regression gate in CI** on every prompt/model change, and **online** in production with tracing and sampling.
> - For RAG, measure **retrieval** and **generation** separately; for agents, measure the **trajectory** (tool calls), not only the final answer.

---

## 1. The eval pyramid

```
            ┌───────────────────┐
            │ Human review      │  small, expensive, ground truth for calibration
            ├───────────────────┤
            │ LLM-as-judge      │  rubric-based, scalable, must be calibrated
            ├───────────────────┤
            │ Code-based checks │  JSON schema, regex, exact match, length, tool called?
            └───────────────────┘
       + Online: thumbs, edits, task completion, escalation rate, cost, p95 latency
```

Prefer the cheapest grader that catches the failure: if a regex can check it, don't ask a judge model.

---

## 2. Step by step

1. **Define success with stakeholders.** "Support answer is correct, cites a KB article, doesn't promise refunds, is under 150 words."
2. **Collect a golden set** — 50–300 real (anonymized) inputs, including edge cases and adversarial ones. Label expected facts / sources / allowed actions, not exact text.
3. **Error analysis first:** run the feature, read 50–100 outputs by hand, cluster failures (hallucinated policy, wrong tone, missing citation). These clusters become your metrics.
4. **Build graders** per failure mode: code checks + LLM-as-judge with a narrow binary rubric ("Does the answer contain a claim not supported by the sources? yes/no + reason").
5. **Calibrate the judge** against ~100 human labels; track agreement (precision/recall or Cohen's kappa). Re-calibrate when you change the judge model.
6. **Gate in CI:** on prompt/model/retriever changes run the suite; fail if a key metric drops beyond a threshold vs baseline.
7. **Monitor online:** tracing (OpenTelemetry GenAI conventions), sample production traffic into the judge, feed bad cases back into the golden set.

---

## 3. .NET sketch: a minimal eval harness

```csharp
public sealed record EvalCase(string Id, string Input, string[] MustMention, string[] ForbiddenClaims);

public sealed class Evaluator(IChatClient sut, IChatClient judge)
{
    public async Task<EvalResult> RunAsync(EvalCase c, CancellationToken ct)
    {
        var sw = Stopwatch.StartNew();
        var answer = await sut.GetResponseAsync(c.Input, cancellationToken: ct);
        sw.Stop();

        // 1) cheap code-based checks
        bool mentionsAll = c.MustMention.All(m => answer.Text.Contains(m, StringComparison.OrdinalIgnoreCase));

        // 2) LLM-as-judge with a binary rubric + structured output
        var verdict = await judge.GetResponseAsync<JudgeVerdict>(
            $"""
            Rubric: does the ANSWER make any of these forbidden claims: {string.Join("; ", c.ForbiddenClaims)}?
            Return violated=true/false and a one-sentence reason.
            ANSWER: {answer.Text}
            """, cancellationToken: ct);

        return new EvalResult(c.Id, mentionsAll, !verdict.Result.Violated,
            sw.Elapsed, answer.Usage?.TotalTokenCount);
    }
}

public sealed record JudgeVerdict(bool Violated, string Reason);
```

Run it from xUnit or a console app in the pipeline; store results per run (prompt version + model version + dataset version) so you can diff runs. Microsoft also ships `Microsoft.Extensions.AI.Evaluation` packages with quality evaluators and reporting ⚠️ (check current API).

---

## 4. What to measure by feature type

| Feature | Offline metrics | Online signals |
|---|---|---|
| Classification / extraction | accuracy, F1, schema validity | correction rate by humans |
| RAG Q&A | recall@k, MRR (retrieval); faithfulness, answer relevance, citation accuracy (generation) | thumbs, "no answer" rate, escalations |
| Summarization | coverage of key facts, no unsupported claims, length | edits before sending |
| Agent / tool use | task success, correct tool + args, steps, cost per task, unsafe-action rate | completion rate, human takeover |
| Chat / support | rubric scores (policy, tone), safety | CSAT, deflection, re-contact |
| All | p50/p95 latency, tokens, cost per request | same, per tenant/feature |

---

## 5. LLM-as-judge — how it works inside

- The judge gets the **input, output, optional reference/sources, and a rubric**, and returns a structured verdict.
- Known biases: **position bias** (prefers first option in pairwise), **verbosity bias**, **self-preference** (likes its own model family). Mitigate: binary/narrow rubrics, swap order, use a different model family, require a reason before the verdict.
- A judge is a model too: version it, calibrate it, and keep a small human-labeled set to detect drift.

---

## Pitfalls

> [!warning] Pitfall 1: "vibe checks" only
> Trying five prompts in a playground and shipping. Without a fixed dataset you can't tell whether a new prompt fixed one case and broke ten.

> [!warning] Pitfall 2: generic metrics nobody acts on
> BLEU/ROUGE or a 1–10 "helpfulness" score rarely correlate with business failure. Use binary, failure-specific checks.

> [!warning] Pitfall 3: uncalibrated judge
> If the judge agrees with humans 60% of the time, its dashboard is noise. Measure agreement first.

> [!warning] Pitfall 4: golden set leaks into prompts
> Tuning few-shot examples on the same cases you evaluate on = overfitting. Keep a held-out split.

> [!warning] Pitfall 5: model upgrades without re-running evals
> Provider model updates change behaviour. Pin versions, re-run the suite, then switch.

---

## Likely follow-up questions

- [ ] **How big should the golden set be?** Start with 50–100 well-chosen cases; grow from production failures. Coverage of failure modes matters more than size.
- [ ] **How do you evaluate without ground truth?** Reference-free rubrics (groundedness vs provided sources, policy compliance), pairwise comparison between versions, and human spot checks.
- [ ] **How do you make CI evals stable with non-determinism?** Temperature 0 where possible, multiple runs for flaky cases, thresholds with tolerance, compare to a baseline rather than absolute.
- [ ] **What's trajectory evaluation?** Checking an agent's sequence of tool calls (right tools, right args, no unsafe action, bounded steps), not just the final answer.
- [ ] **How do you evaluate safety?** A red-team set (prompt injection, jailbreaks, PII extraction) run as a separate suite with zero-tolerance gates.
- [ ] **Who owns evals?** The feature team, with domain experts labeling. An architect sets the platform: dataset storage, tracing, CI gate, dashboards.
- [ ] **Online vs offline disagree?** Trust online signals, then find which production cases the golden set misses and add them.

> [!note] Analogy
> Evals are the test suite of a probabilistic system: code checks are unit tests, LLM-as-judge is an integration test that itself needs testing, and production monitoring is your APM.

## Related in the vault
- [[Evals и LLMOps — курс/00 — Оглавление|Evals and LLMOps course]]: [[Evals и LLMOps — курс/03 — Golden sets|Golden sets]] · [[Evals и LLMOps — курс/04 — LLM-as-judge и калибровка|LLM-as-judge]] · [[Evals и LLMOps — курс/05 — RAG-метрики|RAG metrics]] · [[Evals и LLMOps — курс/06 — Agent и trajectory evals|Agent evals]] · [[Evals и LLMOps — курс/07 — Tracing и OpenTelemetry GenAI|Tracing]] · [[Evals и LLMOps — курс/09 — Regression gates в CI|CI gates]]
- [[Этап 4 — AI Architecture]] · [[AI Education Plan]]
- Siblings: [[Design a RAG system for enterprise documents]] · [[When to use agents vs workflows]] · [[How do you defend against prompt injection]]
