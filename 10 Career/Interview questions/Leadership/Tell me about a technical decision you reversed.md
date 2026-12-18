# Tell me about a technical decision you reversed

> [!success] Short answer (30 seconds)
> - Pick a **real decision you owned** (not one someone else got wrong), that was **reasonable with what you knew then**, and that you **reversed because of new evidence**.
> - Tell it in STAR: the context and constraints → the decision and *why it made sense* → the **signal** that showed it was wrong (metric, incident, cost, team feedback) → how you reversed it **cheaply and safely** (ADR superseded, flag, strangler, communication) → the result in numbers.
> - End with the **lesson turned into a mechanism**: "now every decision of this type gets a review date / a fitness function / a spike first". That last sentence is what separates an architect from a developer telling a war story.

---

## 1. What the interviewer is really evaluating

| Signal | What they listen for |
|---|---|
| **Ownership** | "I decided", "I was wrong" — not "the team" or "management made us". |
| **Judgement under uncertainty** | The original decision was defensible: you name the trade-off you accepted. |
| **Feedback loops** | You *noticed* — via a metric, an incident, a review — instead of being told. |
| **Cost awareness** | You know what the reversal cost and how you kept it small (one-way vs two-way door). |
| **Communication** | How you told stakeholders and the team without blame or drama. |
| **Learning → system** | The lesson became a process change, not just "I learned a lot". |

The hidden question: *"Will this person dig in on a bad decision to save face, or reverse fast and cheaply?"*

---

## 2. STAR template (fill-in skeleton)

```text
S — Situation   Project, team size, constraints (deadline, budget, scale).        1–2 sentences
T — Task        The decision I owned and what it had to achieve.                 1 sentence
A — Action      (a) What I chose and the trade-off I accepted.
                (b) The signal that told me it was wrong — be specific, with a number.
                (c) How I reversed it: options considered, the cheapest safe path,
                    how I communicated it (ADR "Superseded by", demo, stakeholder note). 60% of the time
R — Result      Measurable outcome after the reversal + the mechanism I added
                so the same mistake is caught earlier next time.                 1–2 sentences
```

Aim for **2 minutes**. Spend most of the time on Action (b) and (c) — the reversal, not the original mistake.

---

## 3. Worked example (⚠️ an illustration — replace with your own real story)

> [!example] Example: a separate search microservice for an Umbraco site
> **S** — An Umbraco 13 site for a public-sector client, ~40k content nodes, team of 5 .NET developers, release every two weeks.
> **T** — I owned the search architecture. The client wanted faceted search and "future-proof scaling".
> **A** — I chose a separate .NET search service on Elasticsearch fed by Umbraco publish notifications through RabbitMQ, instead of the built-in Examine/Lucene index. Trade-off I accepted: more moving parts in exchange for independent scaling.
> Three months in, the signals were clear: (1) **~30% of search-related bugs** were index drift — the event was lost or processed out of order after bulk publishes; (2) the ops cost of an extra cluster was ~**$600/month** for traffic Examine could serve; (3) load tests showed peak search QPS was **~20**, far below what justified a separate service.
> I wrote a one-page comparison (keep + fix with outbox and reindex job / move back to Examine with a custom index / hybrid), estimated each, and proposed going back to Examine behind the **same `ISearchService` interface** so the UI didn't change. I put the new implementation behind a feature flag, ran both in parallel on staging for a sprint and compared results with a script, then switched over and decommissioned the cluster.
> I told the client in the sprint review: "we over-engineered this for a scale you don't have; here's the saving and the stability gain". The old ADR got status *Superseded by ADR-014*.
> **R** — Search-related bugs dropped to near zero over the next quarter; infrastructure cost went down; the release pipeline lost a step. **Mechanism:** any new infrastructure component now needs a load figure from back-of-envelope estimation in its ADR and a review date three months out.

Why this example works: the original decision was *defensible*, the signal is *quantified*, the reversal was *cheap* (abstraction + flag + parallel run), and the lesson became a *rule*.

---

## 4. Frameworks to name

- **One-way vs two-way doors** (Bezos): reversible decisions should be made fast; irreversible ones slowly. A good reversal story often shows you *designed* the decision as a two-way door (interface, flag).
- **ADR lifecycle**: `Proposed → Accepted → Deprecated / Superseded by ADR-N`. You never delete the old ADR — the history is the point.
- **Sunk cost fallacy**: the money already spent is irrelevant; compare only future costs of each option.
- **Reversal playbook**:

```mermaid
flowchart LR
  A[Signal: metric / incident / cost] --> B[Confirm with data]
  B --> C[Options + cost of each]
  C --> D[Decide + new ADR]
  D --> E[Reverse behind abstraction / flag]
  E --> F[Parallel run, then cut over]
  F --> G[Lesson → mechanism]
```

- **Review date in the ADR**: "Revisit on 2027-03-01 or when QPS > 500" turns a gut feeling into a scheduled check.

---

## 5. Weak vs strong answer

| | Weak answer | Strong answer |
|---|---|---|
| Whose decision | Someone else's; "I inherited it" | Mine, and I say so |
| Why it was made | "It seemed like a good idea" | Named trade-off with the constraints of the time |
| Signal | "It just didn't work" | A number: bug share, latency, cost, lead time |
| Reversal | Big-bang rewrite | Cheapest safe path: abstraction, flag, parallel run |
| Communication | Not mentioned | Stakeholders told early, framed in business terms, no blame |
| Ending | "I learned a lot" | "Now we do X so it's caught at week 2, not month 3" |
| Length | 6 minutes of backstory | ~2 minutes, most of it on the reversal |

---

## 6. Pitfalls

> [!warning] Picking a trivial decision
> "I switched from Newtonsoft to System.Text.Json" is a refactor, not a decision with consequences. Choose something with cost, risk and stakeholders.

> [!warning] Blaming others
> "The PM pushed us" or "the previous lead chose it" signals low ownership. If it was a shared decision, describe *your* part in it.

> [!warning] A story with no reversal cost
> If reversing was free, the interviewer learns nothing about how you manage risk. Mention what it cost and how you minimised it.

> [!warning] Reversing too late with no explanation why
> If the signal was visible for six months, expect "why didn't you see it earlier?" Have an honest answer and the mechanism you added.

> [!warning] Inventing or inflating numbers
> Interviewers probe. Use approximate but honest figures ("roughly a third of search bugs") and know where they came from.

---

## Likely follow-up questions

- [ ] **How did you know it was the wrong decision and not just a bad implementation?** I separated the two: fixing the implementation (outbox, reindex job) was one of the options I costed. It still left a component the load didn't justify, so the problem was the decision itself.
- [ ] **What would you do differently from the start?** Write the load estimate into the ADR and start with the simplest option behind an interface, with an explicit trigger for when to split it out.
- [ ] **How did the team react?** Relief mostly — they owned the bugs. I made it clear the decision was mine, so nobody felt their work was being judged.
- [ ] **How did you convince the client/manager to pay for the reversal?** Framed it as cost and risk: the monthly saving and the bug trend versus the one-off cost of switching, with a payback period.
- [ ] **Have you ever reversed a decision and then regretted reversing it?** Have one honest answer ready; if not, explain how the parallel run reduces that risk.
- [ ] **How do you stop decisions from being reversed back and forth?** ADRs with context and review triggers; a reversal needs new evidence, not a new opinion.
- [ ] **What's a decision you were right not to reverse despite pressure?** Have a second story: you held a position with data and kept the trade-off visible.

## Related in the vault

- [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records|ADR — lifecycle and "Superseded by"]]
- [[Архитектурное мышление и System Design — курс/08 — Trade-off analysis|Trade-off analysis]]
- [[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки|Back-of-envelope estimation]]
- [[Миграции и модернизация — курс/02 — Strangler Fig и Branch by Abstraction|Branch by Abstraction — how to reverse cheaply]]
- [[CI-CD, Platform Engineering и SRE — курс/11 — Postmortem и learning from incidents|Postmortems and learning from incidents]]
- [[How do you handle disagreement with a senior stakeholder]] · [[How do you manage tech debt]]
