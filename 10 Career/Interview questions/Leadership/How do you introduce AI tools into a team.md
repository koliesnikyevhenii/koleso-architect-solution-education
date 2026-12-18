# How do you introduce AI tools into a team?

> [!success] Short answer (30 seconds)
> - I treat it as a **change-management project with a hypothesis**, not a licence purchase: "agent-assisted delivery will cut cycle time on ticket type X by Y% without raising defect rate".
> - **Guardrails first**: data policy (what code/data may go to which provider), approved tools and accounts, permissions, and the rule that **a human owns every merged line**.
> - Run a **pilot** with 2–3 volunteers on real work, with a **baseline** measured before (cycle time, review time, defects, cost per PR).
> - Make the setup **shared and versioned** — `CLAUDE.md`, skills/commands, review rules in the repo — so knowledge isn't stuck in one person's prompts.
> - Scale only on evidence; keep measuring, and adapt the process (specs, review, tests) — the bottleneck moves from writing code to **reviewing and verifying** it.

---

## 1. What the interviewer is evaluating

| Signal | What they listen for |
|---|---|
| **Pragmatism** | Neither hype nor fear; a measured hypothesis. |
| **Risk management** | Data leakage, licences/IP, security of agent permissions, prompt injection. |
| **Measurement** | Baselines and metrics, not "people feel faster". |
| **People** | Skeptics and enthusiasts, juniors' learning, fear of replacement. |
| **Process change** | You know review, testing and specs must change too. |

---

## 2. Rollout framework

```mermaid
flowchart LR
  A[0. Policy & guardrails] --> B[1. Baseline metrics]
  B --> C[2. Pilot: 2-3 volunteers, 4-6 weeks]
  C --> D{Hypothesis confirmed?}
  D -->|Yes| E[3. Shared setup in repo + training]
  D -->|No| F[Adjust use case or stop]
  E --> G[4. Team-wide + continuous metrics]
  G --> H[5. Process redesign: specs, AI review, tests]
```

### 0. Guardrails (before anyone installs anything)

| Area | Decision to make |
|---|---|
| Data | Which repos/clients allow AI; enterprise accounts with no-training terms; no secrets/PII in prompts; client contract check |
| Tools | Approved list; company accounts, not personal ones; SSO |
| Permissions | Agent allowlists (no `git push`, no prod configs); sandbox; hooks blocking secret files |
| Ownership | The author is accountable for every line; AI use doesn't lower review standards |
| Security | Prompt injection via issues/docs/web; MCP servers only from a vetted list |

### 1. Baseline

Measure **before** the pilot: cycle time per ticket type, PR review time, change failure rate, defects found in QA, and later **cost per merged PR** (tokens/licences). Without a baseline, every result is an anecdote.

### 2. Pilot

- Volunteers, including **one skeptic** — their feedback is more valuable than a fan's.
- Real tickets of a defined type (e.g. "Umbraco backoffice extension", "API endpoint + tests", "migration scripts").
- Weekly 30-minute retro: what worked, what prompt/rule should be shared.

### 3. Shared, versioned setup

- `CLAUDE.md` / `AGENTS.md` in the repo — conventions, build/test commands, what not to touch.
- Shared skills/slash commands for recurring flows (plan → implement → verify).
- AI review in the PR **before** human review, tuned with a `REVIEW.md`.
- Spec-driven delivery: a spec and a phased plan before the agent writes code.

### 4. Measure continuously and adapt

The bottleneck moves to **review and verification**. Invest in tests, smaller PRs, and review checklists; otherwise you just produce more unreviewed code.

---

## 3. STAR template + worked example

```text
S — Team, stack, why AI now (pressure, curiosity, client demand).
T — My goal and the hypothesis.
A — Guardrails → baseline → pilot → shared setup → scale; how I handled skeptics.
R — Metrics before/after (honest, including what did NOT improve) + what's sustained.
```

> [!example] Example (⚠️ an illustration — replace with your own real story)
> **S** — A team of 6 .NET developers on several Umbraco client sites; individuals were already pasting code into personal chatbots, which was a data risk.
> **T** — Replace shadow usage with a safe, shared setup and test whether agentic coding speeds up typical tickets.
> **A** — Agreed a policy with management (company accounts, client-by-client opt-in, no secrets, deny-list for production configs via permissions). Measured six weeks of baseline cycle time per ticket type from Jira. Ran a 5-week pilot with three developers including the most skeptical senior. Turned the useful prompts into repo-level `CLAUDE.md` and plan/implement/verify commands. Added AI review on PRs before human review. Ran two internal demos where pilot members, not me, showed real tickets.
> **R** — Cycle time on small backoffice/API tickets went down noticeably; on large, ambiguous tickets there was little change — so the guidance now says "spec first, agent second" for those. Review became the bottleneck, so we cut PR size and added a review checklist. Estimates were recalibrated with an estimation log comparing estimate vs actual.

---

## 4. Approaches compared

| Approach | Outcome |
|---|---|
| Ban AI tools | Shadow usage with personal accounts — the worst data risk |
| Buy licences for all, no guidance | Uneven use, no measurable result, risky habits |
| Mandate usage with targets ("+30% velocity") | Gaming metrics, resentment, quality drop |
| **Guardrails → baseline → pilot → shared setup → scale** | Measurable, safe, knowledge spreads |

---

## 5. Pitfalls

> [!warning] No baseline
> Without "before" numbers you can't prove value — and you can't spot harm either.

> [!warning] Measuring lines of code or "% AI-written"
> Vanity metrics. Measure outcomes: cycle time, change failure rate, review time, cost per PR.

> [!warning] Review bottleneck ignored
> Agents produce code faster than humans review it. Without smaller PRs, AI pre-review and better tests, quality drops silently.

> [!warning] Juniors stop learning
> If juniors only accept agent output, they don't build judgement. Require them to explain the change in review; pair on agent sessions.

> [!warning] Over-broad agent permissions
> An agent with shell access and production credentials plus a prompt-injected issue is a security incident. Least privilege, allowlists, sandboxes.

> [!warning] Ignoring client contracts
> Agency work: some clients forbid sending their code to third parties. Check before enabling a repo.

---

## Likely follow-up questions

- [ ] **How do you handle developers who refuse to use it?** Don't force it; involve them in the pilot as critics, share evidence, and keep the rule "outcomes matter, not tools". Most skeptics convert when they see peers' real tickets.
- [ ] **How do you measure ROI?** Cycle time and review time per ticket type vs baseline, change failure rate, and cost per merged PR vs hours saved at blended rate.
- [ ] **What about code quality and security of AI-generated code?** Same review bar, AI pre-review, SAST/dependency scans in CI, tests per acceptance criterion; agents don't get prod credentials.
- [ ] **How does it change estimation?** Coding gets faster but deploys, environment steps, QA and client clarification don't. Re-calibrate with an estimate-vs-actual log.
- [ ] **Which tasks are best for agents?** Well-specified, pattern-following work with good tests: CRUD, extensions, migrations, test writing. Worst: ambiguous requirements, cross-cutting design.
- [ ] **How do you prevent knowledge silos in prompts?** Everything reusable goes into the repo: `CLAUDE.md`, skills, commands, review rules — reviewed like code.
- [ ] **How do you handle data privacy with clients?** Enterprise terms with no training on data, per-client opt-in, documented in the contract or a DPA, no PII/secrets in context.

## Related in the vault

- [[Claude Code и Agentic SDLC — курс/12 — Командный rollout и governance|Team rollout and governance]]
- [[Claude Code и Agentic SDLC — курс/11 — Метрики, стоимость и качество|Metrics, cost and quality]]
- [[Claude Code и Agentic SDLC — курс/05 — Hooks и permissions|Hooks and permissions]]
- [[Claude Code и Agentic SDLC — курс/07 — Spec-driven delivery|Spec-driven delivery]]
- [[How do you estimate a large project]] · [[How do you handle disagreement with a senior stakeholder]]
