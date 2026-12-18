# Fine-tuning vs RAG vs prompting — how do you choose?

> [!success] Short answer (30 seconds)
> - They solve **different problems**. **Prompting** (instructions, few-shot, structured output) shapes behaviour cheaply and instantly. **RAG** gives the model **knowledge** it doesn't have — private, fresh, permissioned, citable. **Fine-tuning** changes **behaviour/form** baked into the weights: style, format, a narrow task, or a smaller cheaper model matching a big one.
> - Order of escalation: **prompt engineering + evals → RAG if knowledge is missing → fine-tuning only if a measured gap remains** (consistency, latency/cost at scale, a very specialized format).
> - Fine-tuning is a poor way to add facts: it's slow to update, can't cite, can't respect permissions, and still hallucinates.
> - They combine: a fine-tuned small model *with* RAG and a good prompt is a common end state.

---

## 1. What each one changes

```
           ┌──────────────── context window ────────────────┐
Prompting: │ instructions + examples + output schema        │ → changes the request
RAG:       │ + retrieved documents (per query, per user)    │ → changes the knowledge in the request
           └────────────────────────────────────────────────┘
Fine-tune:  weights of the model                              → changes the model itself
```

---

## 2. Decision table

| Need | Prompting | RAG | Fine-tuning |
|---|---|---|---|
| Follow a format / tone | ✅ first try | — | ✅ if prompts aren't consistent enough |
| Answer from private / changing documents | ❌ | ✅ | ❌ (stale, no citations) |
| Respect per-user permissions | — | ✅ (filter at retrieval) | ❌ impossible |
| Cite sources | — | ✅ | ❌ |
| Narrow classification/extraction at huge volume | ✅ start | — | ✅ small model, cheaper/faster |
| Domain jargon / unusual language | partially (glossary in prompt) | partially | ✅ |
| Teach a new skill/reasoning the base model lacks | ❌ | ❌ | ⚠️ limited; usually choose a stronger model |
| Time to first version | hours | days–weeks | weeks + data labeling |
| Update cost | edit prompt | re-index docs | retrain + re-eval |
| Ops burden | low | medium (pipelines, index) | high (data, training, hosting, versions) |

---

## 3. How it works inside

**Prompting.** In-context learning: the model conditions on instructions and examples at inference time. Limits: context size, cost per token for long prompts, and adherence degrades with very long instructions.

**RAG.** Retrieval puts relevant text into the context; the model's job becomes reading comprehension rather than recall. Quality depends on retrieval (chunking, hybrid search, reranking). See [[Design a RAG system for enterprise documents]].

**Fine-tuning.**
- **Supervised fine-tuning (SFT)** on input → ideal output pairs (hundreds to thousands of high-quality examples).
- **Parameter-efficient (LoRA/QLoRA)**: train small adapter matrices instead of all weights — cheaper, adapters can be swapped per task.
- **Preference tuning (DPO/RLHF-style)**: teach "A is better than B" for tone/safety.
- **Distillation**: generate outputs with a large model, fine-tune a small one to imitate it on your narrow task — the most common business case.
- Availability of fine-tuning for a specific hosted model varies by provider (Bedrock, Azure, others) ⚠️ check current docs.

---

## 4. .NET angle: keep the choice swappable

```csharp
// The application depends on IChatClient; which approach sits behind it is configuration.
builder.Services.AddKeyedChatClient("extract", sp =>
    useFineTuned
        ? CreateClient(endpoint: cfg["FineTuned:Endpoint"], model: cfg["FineTuned:Model"])  // distilled small model
        : CreateClient(endpoint: cfg["Base:Endpoint"],      model: cfg["Base:Model"]))      // big model + few-shot
    .UseOpenTelemetry();

public sealed class InvoiceExtractor([FromKeyedServices("extract")] IChatClient chat)
{
    public async Task<Invoice?> ExtractAsync(string text, CancellationToken ct)
    {
        var r = await chat.GetResponseAsync<Invoice>(
            $"Extract the invoice fields.\n{text}",
            new ChatOptions { Temperature = 0 }, cancellationToken: ct);
        return r.TryGetResult(out var inv) ? inv : null;   // structured output, validated by schema
    }
}
```

The same golden set decides: run both variants through the eval harness ([[How do you evaluate an LLM feature]]) and compare accuracy, p95 latency and cost per 1,000 documents.

---

## 5. A practical decision path

```mermaid
flowchart TD
  A[Define task + golden set] --> B[Best model + good prompt + structured output]
  B --> C{Meets quality?}
  C -- yes --> D[Optimize cost: smaller model, caching]
  C -- no --> E{Failure = missing/fresh/private knowledge?}
  E -- yes --> F[Add RAG] --> C
  E -- no --> G{Failure = format/style consistency, or cost/latency at scale?}
  G -- yes --> H[Fine-tune / distill a model, keep RAG if needed] --> C
  G -- no --> I[Decompose task, workflow, or stronger model]
```

---

## Pitfalls

> [!warning] Pitfall 1: fine-tuning to "teach our documents"
> The model memorizes a snapshot imperfectly, can't cite, can't forget deleted data (GDPR), and leaks across permissions. Use RAG for knowledge.

> [!warning] Pitfall 2: skipping prompt engineering
> Teams jump to fine-tuning before trying a strong prompt, examples and structured output. Often that closes the gap at zero cost.

> [!warning] Pitfall 3: low-quality training data
> A few hundred inconsistent examples teach inconsistency. Data quality beats quantity; review samples by hand.

> [!warning] Pitfall 4: fine-tuned model becomes an orphan
> Base models are deprecated; your tuned version must be re-trained and re-evaluated on a new base. Budget for that lifecycle.

> [!warning] Pitfall 5: RAG when the question needs aggregation
> "Total refunds by region last quarter" is a SQL question — use tools/text-to-SQL, not chunk retrieval.

---

## Likely follow-up questions

- [ ] **When is fine-tuning clearly worth it?** High-volume narrow task where a distilled small model matches the big one at a fraction of cost/latency, or strict output style that prompts can't hold.
- [ ] **How much data do you need?** For SFT on a narrow task, often hundreds to a few thousand curated examples; measure with a held-out set.
- [ ] **What is LoRA?** Low-rank adapters: train small matrices added to frozen weights; cheap to train, store and swap.
- [ ] **Can RAG and fine-tuning combine?** Yes — fine-tune for format and for "how to use retrieved context", RAG for the facts.
- [ ] **Long context instead of RAG?** Possible for small, stable corpora; costs more per call, slower, no permission filtering, and recall in very long contexts degrades. RAG still wins at enterprise scale.
- [ ] **How do you handle data privacy in fine-tuning?** Anonymize training data, check provider data-use terms, keep the tuned model in your account/region, and remember you can't easily "delete" a person from weights.
- [ ] **What about embeddings fine-tuning?** Tuning the embedding model (or using a domain one) can improve retrieval on jargon-heavy corpora — measure recall@k before and after.

> [!note] Analogy
> Prompting is giving an employee clear instructions, RAG is giving them access to the company wiki, fine-tuning is sending them to a months-long training course. You don't send someone on a course to learn this week's price list.

## Related in the vault
- [[Этап 2 — RAG Engineer]] · [[Этап 4 — AI Architecture]] · [[AI Education Plan]]
- [[Трек — Amazon Bedrock (.NET Solution Architect)]] · [[Трек — Local LLM (Ollama & LM Studio)]]
- [[Evals и LLMOps — курс/03 — Golden sets|Golden sets]] · [[Evals и LLMOps — курс/08 — Prompt и model version management|Prompt and model versioning]]
- [[Архитектура данных — курс/12 — pgvector vs vector store для RAG|pgvector vs vector store]]
- Siblings: [[Design a RAG system for enterprise documents]] · [[LLM cost and latency optimization]] · [[How do you evaluate an LLM feature]]
