# When do you use agents vs workflows?

> [!success] Short answer (30 seconds)
> - A **workflow** is LLM calls inside a **path you defined in code** (chain, router, parallel fan-out, evaluator loop). An **agent** lets the **LLM decide the path**: which tool to call next and when it's done, in a loop.
> - Default to the **simplest thing that works**: a single well-prompted call → a workflow → an agent only when the steps can't be known in advance and the value justifies the extra cost, latency and risk.
> - Agents fit **open-ended tasks with many possible paths** and cheap, verifiable feedback (coding with tests, research, troubleshooting). Workflows fit **known business processes** that need predictability, audit and SLAs.
> - In production you usually combine them: a **durable workflow orchestrates**, and agents are bounded steps inside it, with human approval on risky actions.

---

## 1. The spectrum

```mermaid
flowchart LR
  A[Single LLM call] --> B[Prompt chain]
  B --> C[Router]
  C --> D[Parallel / fan-out]
  D --> E[Orchestrator–workers]
  E --> F[Evaluator–optimizer loop]
  F --> G[Autonomous agent]
  style A fill:#d4f7d4
  style G fill:#f7d4d4
```

Left → right: more flexibility, but more cost, latency, non-determinism, and harder testing.

| Pattern | Who decides the path | Example |
|---|---|---|
| Prompt chain | Code (fixed steps) | Extract → validate → draft → translate |
| Router | LLM picks a branch, code defines branches | Classify ticket → billing / tech / sales prompt |
| Parallelization | Code | Check 5 policies in parallel, vote/aggregate |
| Orchestrator–workers | LLM splits work dynamically, workers are bounded | Multi-file code change, multi-source research |
| Evaluator–optimizer | Loop until a grader passes | Draft → critique → revise (max N) |
| Agent | LLM chooses tools and stops by itself | "Investigate why order 123 failed" |

---

## 2. Decision criteria

| Question | Leans workflow | Leans agent |
|---|---|---|
| Are the steps known in advance? | Yes | No, they depend on what's discovered |
| Need for audit / compliance / SLA | High | Low–medium |
| Cost of a wrong action | High (money, data, customers) | Low or reversible |
| Is there an automatic check of success? | Not needed | Yes (tests, validators) — agents need feedback |
| Latency budget | Tight | Minutes acceptable |
| Volume | High (cost per call matters) | Lower, high value per task |
| Team maturity with evals/tracing | Any | Required |

Rule of thumb: if you can draw the flowchart, build the flowchart.

---

## 3. .NET sketch: workflow vs agent

**Workflow (router + chain) — the path is code:**
```csharp
public sealed class TicketWorkflow(IChatClient llm, IKbSearch kb, ITicketApi tickets)
{
    public async Task HandleAsync(Ticket t, CancellationToken ct)
    {
        var triage = await llm.GetResponseAsync<Triage>(
            $"Classify: {t.Subject}\n{t.Body}", cancellationToken: ct);         // step 1: LLM classifies

        switch (triage.Result.Category)                                          // code decides
        {
            case "refund" when triage.Result.Amount > 100:
                await tickets.AssignAsync(t.Id, "finance-team", ct); return;     // humans, by policy
            case "how-to":
                var articles = await kb.SearchAsync(t.Body, top: 5, ct);         // step 2: retrieve
                var draft = await llm.GetResponseAsync(
                    $"Draft a reply using only:\n{articles}\nTicket: {t.Body}", cancellationToken: ct);
                await tickets.SaveDraftAsync(t.Id, draft.Text, ct); return;      // step 3: draft, human sends
            default:
                await tickets.AssignAsync(t.Id, "tier-1", ct); return;
        }
    }
}
public sealed record Triage(string Category, decimal? Amount);
```

**Agent — the LLM picks tools in a loop, bounded:**
```csharp
var agent = new ChatClientBuilder(provider)
    .UseFunctionInvocation(configure: f => f.MaximumIterationsPerRequest = 8)   // ⚠️ check option name
    .UseOpenTelemetry()
    .Build();

var options = new ChatOptions
{
    Tools =
    [
        AIFunctionFactory.Create(diag.GetOrder),         // read-only tools
        AIFunctionFactory.Create(diag.GetPaymentLogs),
        AIFunctionFactory.Create(diag.SearchIncidents),
    ]
};

var result = await agent.GetResponseAsync(
    "Investigate why order 123 failed. Return root cause and evidence.", options, ct);
```

For multi-agent / long-running agents, look at Microsoft Agent Framework (successor to Semantic Kernel agents + AutoGen) ⚠️ check current status, or provider runtimes like Bedrock AgentCore.

---

## 4. How it works inside — the agent loop

```
loop (until model returns final answer OR limits hit):
    response = LLM(system + history + tool schemas)
    if response has tool_calls:
        for each call: validate args → authorize → execute → append result to history
    else: return response
```

Consequences:
- Context grows every step → cost and latency grow, quality drops on long horizons ("context rot").
- Errors compound: 95% per-step accuracy over 10 steps ≈ 60% end-to-end.
- Non-determinism: the same input can take different paths — test with trajectory evals over many runs.

---

## 5. Production architecture: workflow outside, agents inside

- A **durable orchestrator** (Temporal, Step Functions, Durable Functions, n8n, or a .NET saga) owns state, retries, timeouts, human approvals and audit.
- Agent steps are **bounded activities**: limited tools, step/cost caps, typed output validated before the workflow continues.
- **Human-in-the-loop** gates for irreversible actions; idempotency keys on side-effecting tools (agents retry!).
- Observability: one trace per task with spans per LLM call and tool call.

---

## Pitfalls

> [!warning] Pitfall 1: agent for a known process
> Using an autonomous agent for "invoice → validate → post to ERP" gives you random failures and no audit trail. That's a workflow.

> [!warning] Pitfall 2: no stop conditions
> Agents without max steps, cost limits and timeouts loop on tool errors and burn budget.

> [!warning] Pitfall 3: too many tools
> 50 overlapping tools confuse the model. Fewer, well-described, orthogonal tools; or route to specialized sub-agents.

> [!warning] Pitfall 4: side-effecting tools without idempotency
> The loop may call `CreateRefund` twice. Idempotency keys and approval for writes.

> [!warning] Pitfall 5: multi-agent by default
> Multi-agent systems multiply tokens and coordination failures. Use them for genuinely parallel, separable work.

---

## Likely follow-up questions

- [ ] **What's the definition of an agent?** An LLM that dynamically directs its own process and tool use in a loop, deciding when the task is complete.
- [ ] **How do you test an agent?** Trajectory evals: task success, correct tools and arguments, no forbidden actions, steps/cost within budget — over many runs because of non-determinism.
- [ ] **Single agent vs multi-agent?** Start with one agent and good tools. Multi-agent (orchestrator + sub-agents with isolated contexts) helps for parallel research or large tasks, at a multiple of token cost.
- [ ] **Where does MCP fit?** It standardizes how tools/data are exposed to agents; it doesn't decide workflow vs agent. Tool security still applies.
- [ ] **How do you make agents safe?** Least-privilege tools on the user's identity, read-only by default, HITL for writes, sandboxing for code execution, prompt-injection defenses.
- [ ] **How do you handle long-running agent tasks?** Run them inside a durable workflow with checkpoints; persist state outside the LLM context.
- [ ] **What's the evaluator–optimizer pattern?** One call generates, another critiques against criteria, loop until pass or N iterations — useful when quality criteria are clear.

> [!note] Analogy
> A workflow is a BPMN diagram where some boxes are LLM calls; an agent is an employee with a goal and a toolbox. You don't hire a freelancer to run a conveyor belt — and you don't draw a flowchart for an investigation.

## Related in the vault
- [[Этап 3B — AI Agents]] · [[Этап 3 — MCP-трек (.NET Lead)]] · [[Этап 4 — AI Architecture]]
- [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n and workflow orchestration]] (durable execution, HITL, agent patterns)
- [[Claude Code и Agentic SDLC — курс/04 — Subagents и делегирование|Subagents]] · [[Claude Code и Agentic SDLC — курс/10 — Claude Agent SDK|Claude Agent SDK]]
- [[Evals и LLMOps — курс/06 — Agent и trajectory evals|Agent and trajectory evals]]
- [[Durable Execution]] · [[Saga Pattern]] · [[Idempotency]]
- [[Трек — Amazon Bedrock (.NET Solution Architect)]] (М3: Bedrock Agents vs AgentCore)
- Siblings: [[How do you defend against prompt injection]] · [[LLM cost and latency optimization]] · [[How do you evaluate an LLM feature]]
