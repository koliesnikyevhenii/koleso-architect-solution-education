# How do you optimize LLM cost and latency?

> [!success] Short answer (30 seconds)
> - **Measure first:** tokens in/out, cost and p50/p95 latency **per feature and per tenant**, via tracing. Most cost hides in long prompts (RAG context, chat history, tool schemas) and agent loops.
> - Biggest levers, roughly in order: **right-size the model** (routing/cascades: small model first), **cut tokens** (shorter context, fewer/rerank chunks, summarize history, cap output), **caching** (prompt/prefix caching, semantic or exact response cache), **batch** for offline work, **streaming** for perceived latency, and **parallelize** independent calls.
> - Latency = time-to-first-token (driven by input size, queueing, region) + output tokens × per-token time. Output tokens are the slow and expensive part — ask for less.
> - Every optimization must pass the **eval suite**: cheaper but worse is a regression.

---

## 1. Where the money and time go

```
request cost ≈ input_tokens × in_price + output_tokens × out_price (+ cache reads/writes)
latency      ≈ network + queue + TTFT(input size) + output_tokens / tokens_per_second
agent cost   ≈ Σ over steps (growing context each step!)  → quadratic-ish growth
```

Output tokens are typically several times more expensive than input tokens and dominate latency ⚠️ (check current pricing for your provider/model).

---

## 2. The levers

| Lever | Saves | Cost of using it |
|---|---|---|
| **Model routing / cascade** — cheap model for easy cases, escalate on low confidence | 50–90% on routable traffic | Router quality, extra eval work |
| **Prompt / prefix caching** — stable system prompt + tools + docs first, variable part last | Big input-cost and TTFT cut on repeated prefixes | Prompt structure discipline; cache TTL ⚠️ provider-specific |
| **Response cache** — exact (hash of normalized prompt) or semantic (embedding similarity) | 100% on hits | Staleness, wrong hits on semantic cache, per-user data leakage |
| **Context diet** — rerank to fewer chunks, trim history, summarize, compress tool schemas | Input tokens, TTFT | Risk of dropping needed context |
| **Output control** — max tokens, concise format, structured output, no "explain your reasoning" unless needed | Output tokens, latency | Less verbose answers |
| **Batch API** — async jobs (classification, enrichment) | ~50% on many providers ⚠️ | Hours of latency |
| **Streaming** | Perceived latency (TTFT matters to users) | Harder validation/guardrails on partial output |
| **Parallel calls** — independent sub-tasks, speculative execution | Wall-clock latency | More tokens |
| **Provisioned throughput / reserved capacity** | Predictable latency, cost at high steady volume | Commitment, pay when idle |
| **Self-hosted / small open models** | Per-token cost at scale, data residency | Ops, GPUs, quality gap |
| **Avoid the LLM** — rules, classical ML, search for deterministic parts | Everything | — |

---

## 3. .NET sketch: routing + caching with Microsoft.Extensions.AI

```csharp
// Pipeline: cache → telemetry → provider
IChatClient Build(IChatClient provider, IDistributedCache cache, ILoggerFactory lf) =>
    new ChatClientBuilder(provider)
        .UseDistributedCache(cache)          // exact-match response cache (keyed by messages + options)
        .UseOpenTelemetry()                  // tokens, latency, model per span
        .UseLogging(lf)
        .Build();

public sealed class RoutedChat(
    [FromKeyedServices("small")] IChatClient small,
    [FromKeyedServices("large")] IChatClient large)
{
    public async Task<ChatResponse> AskAsync(IList<ChatMessage> messages, CancellationToken ct)
    {
        var opts = new ChatOptions { MaxOutputTokens = 400, Temperature = 0 };

        // 1) try the small model with structured output that includes self-reported confidence
        var first = await small.GetResponseAsync<TriageResult>(messages, opts, cancellationToken: ct);
        if (first.TryGetResult(out var r) && r.Confidence >= 0.8 && r.Category != "complex")
            return first;

        // 2) escalate only the hard tail
        return await large.GetResponseAsync(messages, opts, ct);
    }
}

public sealed record TriageResult(string Category, string Answer, double Confidence);
```

Self-reported confidence is weak; better routers use a classifier trained on your eval results or a verifier step. Measure **escalation rate** and quality on both paths.

**Prompt-cache-friendly layout:**
```
[system prompt — static]  [tool definitions — static]  [reference docs — rarely change]
[conversation history — grows]  [current user message — changes every time]
```
Put anything that changes per request (timestamps, user name, request IDs) at the **end**, or the prefix cache misses every time.

---

## 4. Agents: the cost multiplier

- Each agent step re-sends the whole growing context → cost grows faster than linearly with steps.
- Controls: max steps / max tokens / max $ per task; compact or summarize history between steps; delegate sub-tasks to sub-agents with **small isolated contexts**; prefer a deterministic workflow when the path is known (see [[When to use agents vs workflows]]).
- Track **cost per successful task**, not per call.

---

## 5. FinOps for LLMs

- Tag every call with feature, tenant, environment, prompt version (OTel attributes → dashboards).
- Budgets and alerts per tenant; rate limits and quotas at an **LLM gateway** (YARP / APIM / LiteLLM-style) that also centralizes keys, retries, fallbacks between providers/regions.
- Unit economics: cost per conversation / per document vs revenue or time saved.

---

## Pitfalls

> [!warning] Pitfall 1: optimizing without evals
> Switching to a smaller model "because it looks fine" silently drops accuracy on the long tail. Gate every change.

> [!warning] Pitfall 2: semantic cache leaking data
> Two users ask similar questions; user B gets user A's personalized answer. Scope caches by tenant/user and cache only non-personal answers.

> [!warning] Pitfall 3: dynamic content at the top of the prompt
> `"Current time: 12:03:17"` as the first line kills prefix caching for everything after it.

> [!warning] Pitfall 4: unbounded agent loops
> A tool error that the agent keeps retrying can burn hundreds of calls. Always cap steps and spend.

> [!warning] Pitfall 5: ignoring retries in cost
> Retries on 429/5xx plus hedging can double token spend in incidents. Count them, use retry budgets.

---

## Likely follow-up questions

- [ ] **TTFT vs throughput — which matters?** For chat UX, TTFT (stream early). For batch/back-office, total throughput and cost per item.
- [ ] **How does prompt caching work inside?** The provider reuses the computed attention state (KV cache) for an identical prefix, so those input tokens are cheaper and faster; any change in the prefix invalidates everything after it.
- [ ] **Exact vs semantic cache?** Exact = hash of normalized input, safe, low hit rate. Semantic = nearest-neighbour by embedding with a threshold, higher hit rate, risk of wrong answers — use for FAQ-like traffic only.
- [ ] **When do you self-host?** High, steady volume, strict residency/air-gap, or a small model is good enough. Include GPU, ops and eval costs in TCO.
- [ ] **How do you reduce RAG cost?** Fewer, better chunks via reranking; shorter chunks; cache embeddings; smaller model for query rewriting.
- [ ] **Fallbacks between providers?** Gateway with health-based routing; keep prompts provider-agnostic via `IChatClient`; eval each fallback model, since outputs differ.
- [ ] **How do you estimate cost before launch?** Requests/day × avg input/output tokens (measured on the golden set) × price, plus agent step multiplier and retry overhead; then add a margin.

> [!note] Analogy
> Treat tokens like database I/O: you profile the slow queries, add indexes (caching), stop doing `SELECT *` (context diet), and send simple lookups to a read replica (the small model).

## Related in the vault
- [[Evals и LLMOps — курс/11 — Cost и latency engineering|Cost and latency engineering]] · [[Evals и LLMOps — курс/07 — Tracing и OpenTelemetry GenAI|Tracing]]
- [[Трек — Amazon Bedrock (.NET Solution Architect)]] (М4: inference cost, caching, batch, Provisioned Throughput)
- [[Трек — Local LLM (Ollama & LM Studio)]] (self-hosting TCO, YARP gateway)
- [[AWS для архитектора (SAA) — курс/12 — Стоимость и FinOps|AWS FinOps]] · [[CI-CD, Platform Engineering и SRE — курс/12 — FinOps basics|FinOps basics]]
- [[Этап 4 — AI Architecture]]
- Siblings: [[When to use agents vs workflows]] · [[Fine-tuning vs RAG vs prompting]] · [[Design a RAG system for enterprise documents]]
