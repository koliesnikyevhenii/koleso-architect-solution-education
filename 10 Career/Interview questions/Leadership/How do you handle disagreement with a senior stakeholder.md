# How do you handle disagreement with a senior stakeholder?

> [!success] Short answer (30 seconds)
> - First I make sure I **understand their goal** — most disagreements are about different constraints (deadline, budget, risk appetite), not about who is right.
> - Then I move the conversation **from opinions to options**: two or three alternatives with cost, risk and time for each, in *their* terms (money, dates, customer impact), ideally written down as a short ADR or one-pager.
> - I **disagree in private, early, and with data**; if they still decide differently and it's their call, I **disagree and commit** — I record the risk and the trigger that would make us revisit, and then I execute it fully.
> - I escalate only for safety, legal, security or ethics issues — and I tell them before I escalate.

---

## 1. What the interviewer is evaluating

| Signal | What they listen for |
|---|---|
| **Influence without authority** | You persuade with options and evidence, not rank or volume. |
| **Empathy for business constraints** | You can say what the stakeholder was optimising for. |
| **Courage** | You actually said "no" or "not like this" to someone senior. |
| **Maturity** | You can lose an argument and still deliver well — no passive resistance. |
| **Judgement on escalation** | You know which hills are worth dying on. |

Architects spend most of their time in exactly this situation: they rarely have formal power over product owners, sales or the client's CTO.

---

## 2. STAR template (fill-in skeleton)

```text
S — Who the stakeholder was (role, not name), what was at stake, the deadline.
T — What I believed and why it mattered (risk to the business, not to my pride).
A — 1. How I learned their underlying goal (question I asked).
    2. The options I prepared, with numbers.
    3. Where and how I raised it (1:1 first, then the decision meeting).
    4. The outcome of the discussion: they agreed / we found a third option / I committed to their choice.
    5. How I protected the project afterwards (risk log, trigger, monitoring).
R — What happened, in numbers + what the relationship looked like afterwards.
```

---

## 3. Worked example (⚠️ an illustration — replace with your own real story)

> [!example] Example: "Launch without the load test"
> **S** — A client's marketing director wanted a redesigned Umbraco site live two weeks earlier to coincide with a TV campaign. The plan already had no slack.
> **T** — As tech lead I believed cutting the load test and the uSync rehearsal on staging would risk an outage at exactly the moment traffic peaks.
> **A** — I asked what "launch" actually had to mean for the campaign. The real goal was: *the campaign landing pages and the lead form must be live and fast on the date.* The rest of the site could follow.
> I prepared three options on one page: (A) full launch early, no load test — high outage risk at peak; (B) launch on the original date — misses the campaign; (C) launch only the campaign section early on the new stack behind the CDN, with a focused load test on those pages (1 day), the rest of the site two weeks later. For each: effort, risk, what the client sees.
> I sent it to the director the day before the steering meeting and walked through it 1:1, so nobody was surprised in front of their boss.
> **R** — They chose C. The campaign pages handled the TV spike (cache hit ratio above 95% at the CDN), the full site launched on the original date, and the director later brought us into the next campaign's planning from day one.

Alternative ending to prepare: they chose A anyway. Then: "I wrote the risk into the decision log with their name as decision owner, added a rollback plan and extra monitoring for launch day, and was on call myself." That is disagree-and-commit.

---

## 4. Frameworks to name

- **Interests vs positions** (*Getting to Yes*): the position is "launch two weeks early"; the interest is "be visible during the campaign". Solve for the interest.
- **Disagree and commit**: argue fully before the decision; after it, execute as if it was your idea. No "I told you so".
- **Options, not objections**: never bring only a "no". Bring 2–3 options, including one that gives them most of what they want.
- **Speak their currency**:

| Your concern | Translated for the stakeholder |
|---|---|
| "No load test" | "A 30% chance the site is slow or down during the TV ad you paid for" |
| "Tech debt" | "Each new feature here costs ~40% more and ships later" |
| "Security risk" | "A breach notification, a fine, a headline" |

- **RACI / decision rights**: know who is the **decider**. If it's theirs, your job is to inform the decision well, not to win it.
- **Escalation ladder**: 1:1 → decision meeting with options → written risk acceptance → escalation (only for safety, legal, security, ethics), and always announced.

```mermaid
flowchart LR
  A[Understand goal] --> B[Options with cost/risk]
  B --> C[1:1 pre-wire]
  C --> D{Decision}
  D -->|Agreed| E[Execute]
  D -->|Overruled| F[Record risk + trigger] --> E
  D -->|Safety/legal/security| G[Escalate openly]
```

---

## 5. Weak vs strong answer

| | Weak | Strong |
|---|---|---|
| Framing | "They didn't understand technology" | "They were optimising for X; I for Y" |
| Tactic | Argue louder, appeal to best practice | Options with numbers in business terms |
| Venue | Confronted them in a big meeting | Pre-wired 1:1, then the meeting |
| If overruled | Complied reluctantly, or "told you so" later | Committed, recorded the risk, built a safety net |
| Outcome | "I was right in the end" | Business outcome + a better relationship |

---

## 6. Pitfalls

> [!warning] Telling a story where you "won"
> A story about beating the stakeholder sounds political. The best stories end in a third option or in committing to their decision well.

> [!warning] No real disagreement
> "We discussed and agreed" is not a disagreement. The interviewer wants tension and how you handled it.

> [!warning] Technical purity as the argument
> "It's not clean architecture" persuades nobody senior. Translate into money, time, risk or customers.

> [!warning] Escalating over their head without warning
> It destroys trust for years. If you must escalate, tell them first: "I disagree enough that I want X to look at this too."

> [!warning] Disagree-and-commit as silence
> Committing doesn't mean hiding the risk. Record it, with an owner and a trigger, so it can be revisited without blame.

---

## Likely follow-up questions

- [ ] **What if you were sure they were wrong and it was going to fail?** Make the risk explicit and written, propose the cheapest mitigation, and if it isn't safety/legal/security, commit and monitor. If it is, escalate openly.
- [ ] **How do you disagree with your own manager?** Same process: understand their constraint, options, private first. Managers usually have context I lack, so I ask for it.
- [ ] **Tell me about a time you were the one who was wrong.** Have one ready — it shows you listen. Link to [[Tell me about a technical decision you reversed]].
- [ ] **How do you handle a stakeholder who keeps changing requirements?** Make the cost of change visible (re-estimate each change), agree a change process, and protect a stable scope for the current increment.
- [ ] **How do you build trust with a new senior stakeholder?** Deliver small things reliably, learn their goals, never surprise them in public.
- [ ] **What's your view on "the customer is always right"?** They own the *what* and the priority; I own the *how* and must make risks visible. Neither side wins by default.

## Related in the vault

- [[Архитектурное мышление и System Design — курс/13 — Architecture review и коммуникация|Architecture review and communication]]
- [[Архитектурное мышление и System Design — курс/08 — Trade-off analysis|Trade-off analysis]]
- [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records|ADR — recording a decision and its risks]]
- [[Архитектурное мышление и System Design — курс/01 — Роль архитектора|The architect's role]]
- [[Tell me about a technical decision you reversed]] · [[How do you estimate a large project]]
