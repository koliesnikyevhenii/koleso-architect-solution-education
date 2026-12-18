# How do you manage tech debt?

> [!success] Short answer (30 seconds)
> - I treat tech debt like financial debt: **some is deliberate and fine**; the problem is debt that's **invisible and unpriced**.
> - I make it visible in a **debt register** next to the backlog, each item with its **interest** (what it costs us now: slower features, incidents, onboarding time) and the **cost to fix**.
> - I prioritise by **interest × how often we touch that code**, not by how ugly it is. Debt in code nobody changes can wait forever.
> - I pay it down **continuously**: a fixed capacity share (typically 15–20%), the boy-scout rule on every ticket, and debt bundled into feature work that touches the same area. Big items get an ADR and a business case.
> - I **stop new debt** with guardrails: architecture tests, analyzers, Definition of Done, and review.

---

## 1. What the interviewer is evaluating

| Signal | What they listen for |
|---|---|
| **Business framing** | You can explain debt in cost and risk, not "the code is messy". |
| **Prioritisation** | You have a method; not everything gets fixed. |
| **Sustainability** | A continuous mechanism, not a heroic "refactoring sprint" once a year. |
| **Prevention** | Guardrails that stop debt accumulating. |
| **Negotiation** | How you get product owners to give capacity. |

---

## 2. Frameworks

### Fowler's tech-debt quadrant

| | **Deliberate** | **Inadvertent** |
|---|---|---|
| **Prudent** | "We ship now and fix the import later — logged, with a date." | "Now we know how we should have designed it." |
| **Reckless** | "No time for tests." | "What's layering?" |

Prudent-deliberate debt is a valid tool. Reckless debt is a process or skills problem — fix the cause, not just the code.

### Interest vs principal

- **Principal** = cost to fix.
- **Interest** = recurring cost of *not* fixing: extra hours per feature, incident rate, slow builds, onboarding time.
- Prioritise by **interest × change frequency**. Use git history: files with high churn *and* high complexity are your hotspots (Adam Tornhill, *Your Code as a Crime Scene*).

```text
            high change frequency
                    │
   refactor NOW     │   hot spot: biggest payback
   (cheap, frequent)│   (complex + often changed)
 ───────────────────┼──────────────────── complexity →
   ignore           │   leave alone unless
                    │   it breaks (rarely touched)
```

### Debt register (one line per item)

| ID | Area | Symptom / interest | Fix + estimate | Trigger | Owner |
|---|---|---|---|---|---|
| TD-07 | Order import | +2 days per new partner; 3 incidents/quarter | Replace with outbox + idempotent consumer, 8 days | Before next partner onboarding | Lead |

### Paying it down

- **Continuous**: 15–20% capacity per sprint; boy-scout rule; "touch it, improve it".
- **Bundled**: when a feature touches a hot spot, the estimate includes the refactor ("refactor first, then feature").
- **Big items**: ADR + business case + incremental plan (Strangler Fig, Branch by Abstraction). Never "stop the world".

---

## 3. Preventing new debt — guardrails in code

Architecture tests make rules executable, so reviews don't have to catch every violation. Example with **NetArchTest**:

```csharp
[Fact]
public void Domain_must_not_depend_on_infrastructure()
{
    var result = Types.InAssembly(typeof(Order).Assembly)
        .That().ResideInNamespace("Shop.Domain")
        .ShouldNot().HaveDependencyOnAny("Shop.Infrastructure", "Microsoft.EntityFrameworkCore")
        .GetResult();

    Assert.True(result.IsSuccessful, string.Join(", ", result.FailingTypeNames ?? []));
}

[Fact]
public void Modules_talk_only_through_contracts()
{
    var result = Types.InAssembly(typeof(BillingModule).Assembly)
        .ShouldNot().HaveDependencyOn("Shop.Catalog.Internal")
        .GetResult();

    Assert.True(result.IsSuccessful);
}
```

Other guardrails: `TreatWarningsAsErrors` + analyzers in `Directory.Build.props`, Dependabot/Renovate for dependency debt, a Definition of Done ("tests, docs, ADR if a decision was made"), and a ratchet: the number of warnings or `// TODO` may go down, never up.

---

## 4. STAR template + worked example

```text
S — System, team, how debt showed up (symptoms with numbers).
T — My goal: reduce the interest without stopping feature delivery.
A — Made it visible (register, hotspot analysis) → priced it → negotiated capacity
    → paid down incrementally → added guardrails.
R — Before/after metric (lead time, incident rate, estimate accuracy) + how it's sustained.
```

> [!example] Example (⚠️ an illustration — replace with your own real story)
> **S** — An agency's main Umbraco client site: every new page type took ~5 days, and regressions after releases were common. The PO saw "the team is slow".
> **T** — Show the cause and get capacity without a feature freeze.
> **A** — I ran a git churn × complexity analysis: 70% of changes went through three files — a 3,000-line view-model builder and two controllers. I put five items in a debt register with interest in days per feature. I proposed 20% capacity for one quarter, bundled with the next three features that touched those files. I added NetArchTest rules and an analyzer baseline so the builder couldn't grow back.
> **R** — New page types dropped to ~2 days; release regressions fell sharply; the PO kept the 15% allocation afterwards because the effect was visible on their own velocity chart.

---

## 5. Approaches compared

| Approach | Pros | Cons | When |
|---|---|---|---|
| Fixed capacity share (15–20%) | Predictable, continuous | Can be spent on low-value items | Default |
| Boy-scout rule | Zero process | Doesn't fix big structural debt | Always, in addition |
| Bundled with features | Easy to justify, touches hot spots | Inflates feature estimates | Hot spots |
| Dedicated refactoring sprint | Focus | Business sees zero value; debt regrows | Rarely; only with a clear outcome |
| Big rewrite | Clean slate | Highest risk, second-system effect | Almost never — prefer Strangler Fig |

---

## 6. Pitfalls

> [!warning] Calling everything tech debt
> Missing features, bugs and "I'd have written it differently" aren't debt. Debt is a design shortcut with an ongoing cost. Diluting the term loses the PO's trust.

> [!warning] Arguing aesthetics
> "This code is ugly" gets no capacity. "Each partner integration costs 2 extra days and caused 3 incidents" does.

> [!warning] The "refactoring sprint" trap
> One big clean-up without guardrails — the debt returns within months, and the business remembers a sprint with no features.

> [!warning] Fixing cold code
> Rewriting an ugly module nobody touches has zero return. Follow churn, not smell.

> [!warning] The big rewrite
> "We'll rewrite it in .NET 10 from scratch" — the classic way to have two systems and no features for a year. Strangle incrementally.

---

## Likely follow-up questions

- [ ] **How do you convince a PO to give you time?** Price the interest in their terms (days per feature, incidents, missed dates), show a small first win, and bundle debt with features they want.
- [ ] **How do you measure tech debt?** Proxies: lead time and change failure rate (DORA), estimate inflation in hot areas, churn × complexity, incident count per component. No single number.
- [ ] **Is all tech debt bad?** No. Prudent, deliberate debt with a payback plan is a legitimate trade-off for time-to-market.
- [ ] **How do you stop new debt?** Architecture tests, analyzers, Definition of Done, ADRs for shortcuts, and review focused on design not style.
- [ ] **When would you approve a rewrite?** When the platform is end-of-life with no upgrade path, or incremental change costs more than replacement — and even then via Strangler Fig.
- [ ] **How do you handle dependency/version debt (e.g. Umbraco or .NET major versions)?** Treat upgrades as a recurring scheduled activity, stay within one LTS behind, automate with Renovate/Dependabot.
- [ ] **What about AI-generated code and debt?** Agents can produce debt faster; the same guardrails apply, plus `CLAUDE.md` rules and AI review before human review.

## Related in the vault

- [[Архитектурное мышление и System Design — курс/10 — Fitness functions и architecture tests|Fitness functions and architecture tests]]
- [[Миграции и модернизация — курс/07 — Оценка и roadmap модернизации|Modernisation assessment and roadmap]]
- [[Миграции и модернизация — курс/02 — Strangler Fig и Branch by Abstraction|Strangler Fig and Branch by Abstraction]]
- [[Миграции и модернизация — курс/05 — Мажорные апгрейды Umbraco|Major Umbraco upgrades]]
- [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records|ADR]]
- [[Tell me about a technical decision you reversed]] · [[How do you estimate a large project]]
