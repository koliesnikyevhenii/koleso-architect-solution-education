# How do you estimate a large project?

> [!success] Short answer (30 seconds)
> - I **decompose** the scope into pieces small enough to reason about (epics → features of 1–5 days), and I list **assumptions and unknowns** explicitly.
> - I estimate each piece as a **range** (three-point: optimistic / most likely / pessimistic), and I **cross-check top-down** against similar past projects (reference-class forecasting) — never one number from one method.
> - I add the work that's usually forgotten: environments, deployments, data migration, QA rounds, client feedback cycles, project management — and a **risk buffer** sized by uncertainty, not a flat 20%.
> - I present it as a **range with confidence** ("80% likely between 14 and 19 weeks"), say what would narrow it (a spike, a discovery phase), and **re-estimate** at milestones as the cone of uncertainty narrows.
> - Afterwards I compare estimate vs actual and **calibrate**.

---

## 1. What the interviewer is evaluating

| Signal | What they listen for |
|---|---|
| **Method** | Decomposition, ranges, two independent methods. |
| **Honesty about uncertainty** | You don't promise a single date at day one. |
| **Completeness** | Non-coding work, integration, risk. |
| **Stakeholder handling** | Estimate ≠ target ≠ commitment; you negotiate scope, not the estimate. |
| **Learning loop** | You track actuals and improve. |

---

## 2. Frameworks

### Estimate vs target vs commitment (Steve McConnell)

- **Estimate** — a prediction with uncertainty ("14–19 weeks").
- **Target** — a business wish ("live by March").
- **Commitment** — a promise to deliver *defined scope* by a date, made after comparing the two.

When target < estimate, you negotiate **scope, team or date** — not the estimate.

### Cone of uncertainty

```text
 4x ┤╲
    │  ╲
 2x ┤    ╲___
    │        ╲___
 1x ┼────────────────────────── actual
    │        ___╱
0.5x┤    ___╱
    │  ╱
0.25┤╱
    └──┬────────┬─────────┬──────────┬──────►
     idea   requirements  design    build
```

At the idea stage the real effort can be 0.25x–4x the estimate. A discovery phase or spike is how you buy narrower ranges.

### Three-point estimate (PERT)

```text
E  = (O + 4M + P) / 6
SD ≈ (P − O) / 6
Project: sum E; combined SD = sqrt(sum of SD²)
```

A small calculator for the range:

```csharp
public sealed record Item(string Name, double O, double M, double P);

static (double Expected, double P80) Estimate(IEnumerable<Item> items)
{
    var e  = items.Sum(i => (i.O + 4 * i.M + i.P) / 6);
    var sd = Math.Sqrt(items.Sum(i => Math.Pow((i.P - i.O) / 6, 2)));
    return (e, e + 0.84 * sd);   // ≈ 80th percentile, assuming rough normality
}
```

Note: summing variances assumes independent items; real risks are correlated (one bad integration slows many items), so keep an explicit risk buffer for systemic risks.

### Reference-class forecasting (top-down)

Take 3–5 completed projects of similar type and compare actual effort: "the last three Umbraco migrations of this size took 9, 12 and 16 weeks." If bottom-up says 7 weeks, the gap is a finding — something is missing from the decomposition.

### Checklist of commonly forgotten work

| Category | Examples |
|---|---|
| Environments & DevOps | CI/CD, infra, secrets, per-environment config, uSync/content sync |
| Data | Migration scripts, rehearsals, content freeze, validation |
| Integration | Third-party APIs, SSO, test accounts, waiting for the other side |
| Quality | QA rounds, bug fixing (often 20–30% of dev), performance, accessibility, security testing |
| People & process | Client feedback cycles, demos, PM, code review, onboarding |
| Go-live | Cutover plan, hypercare |

---

## 3. STAR template + worked example

```text
S — Size and type of project, what was unknown, who wanted the number and when.
T — What I had to produce (range for a bid / plan for a roadmap).
A — Decomposition → three-point + reference class → forgotten work → risk buffer
    → presented as a range with assumptions → discovery to narrow → re-estimated.
R — Estimate vs actual, and what I changed in our estimation practice.
```

> [!example] Example (⚠️ an illustration — replace with your own real story)
> **S** — An agency bid: migrate a client's site from Umbraco 8 to a current version with a redesign, ~25 templates, 3 integrations (CRM, search, SSO). Sales wanted one number in a week.
> **T** — Give a number we could commit to without losing money.
> **A** — I split the scope into ~60 items, estimated each with three points with two seniors independently, and compared: big disagreements showed hidden unknowns (the SSO integration had no documentation). Bottom-up gave ~11 weeks; three past Umbraco migrations of similar size took 12–16 weeks — so I looked for what was missing and added content migration rehearsals, two client feedback rounds and QA. I proposed a **paid 2-week discovery** for SSO and content mapping, and quoted the build as a range: 13–17 weeks, with assumptions listed.
> **R** — Discovery found that SSO needed a custom member provider; the post-discovery estimate was 15 weeks and the project landed at ~16. Afterwards I started an **estimate-vs-actual log** per ticket type to calibrate future bids.

---

## 4. Approaches compared

| Method | Strength | Weakness | Use for |
|---|---|---|---|
| Expert single number | Fast | Optimism bias, no uncertainty | Never alone |
| Bottom-up decomposition | Detailed, reveals scope | Misses integration/systemic work; slow | Main method after discovery |
| Three-point / PERT | Expresses uncertainty | Inputs still guesses | Every line item |
| Reference class (analogy) | Corrects optimism | Needs historical data | Sanity check, early bids |
| Planning poker / wideband Delphi | Surfaces disagreement | Needs team time | Team-level backlog |
| #NoEstimates / throughput forecasting | Based on real flow data | Needs stable team and small items | Ongoing delivery, Monte Carlo |

---

## 5. Pitfalls

> [!warning] Single-point estimates
> "12 weeks" will be heard as a commitment. Always give a range and its assumptions.

> [!warning] Estimating only the coding
> In agency and CMS work, non-coding work (environments, content, QA, client cycles) is often 40–50% of the total. With AI agents writing code faster, that share grows.

> [!warning] Anchoring
> If sales says "the client budget is 10 weeks" before you estimate, your numbers drift towards 10. Estimate first, then compare with the target.

> [!warning] Padding silently
> Hidden multipliers destroy trust when discovered. Make the risk buffer explicit and tie it to named risks.

> [!warning] Never re-estimating
> The first estimate is the least accurate. Re-estimate at milestones and communicate changes early.

---

## Likely follow-up questions

- [ ] **The business needs a single date — what do you say?** Give the date at a stated confidence ("80% by 15 May"), list the assumptions, and offer scope options to hit an earlier date.
- [ ] **How do you estimate something you've never done?** Spike or discovery first; until then a wide range; look for any reference class, even partial.
- [ ] **How do you handle scope creep?** Every change gets a re-estimate and a trade-off ("this adds 1–2 weeks or replaces X"), recorded in a change log.
- [ ] **Story points or hours?** Points for team-level relative sizing and velocity; hours/weeks ranges for commercial bids and cross-team plans. Don't convert one into the other naively.
- [ ] **How do AI coding agents change estimates?** Coding effort shrinks, but review, deploys, environment steps, QA and client clarification don't. Estimate them separately and calibrate with actuals.
- [ ] **How do you know if your estimates are good?** Track estimate vs actual per work type; look at the ratio distribution and bias, not single misses.
- [ ] **What do you do when you're behind?** Tell stakeholders early, re-plan with options (cut scope, add time, add people carefully — Brooks's law), never silently compress QA.

## Related in the vault

- [[Миграции и модернизация — курс/07 — Оценка и roadmap модернизации|Modernisation estimation and roadmap]]
- [[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки|Back-of-envelope estimation]]
- [[Claude Code и Agentic SDLC — курс/11 — Метрики, стоимость и качество|Agent metrics, cost and quality]]
- [[How do you manage tech debt]] · [[How do you introduce AI tools into a team]]
