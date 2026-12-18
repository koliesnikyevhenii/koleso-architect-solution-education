# 00 — Interview bank index

> [!summary]
> Question bank for the move **.NET Team Lead → Solution Architect + AI expert**. One note per question, each with a 30-second answer, a deep explanation, pitfalls and follow-ups (format: vault `CLAUDE.md` → "Interview questions"). This index lists every note, gives a **drilling order** for an architect interview loop and a **6-session mock-interview plan**.
>
> Back to the program: [[ROADMAP|роадмап репозитория]]

---

## 1. All notes

### System Design (6)
| # | Note | Course to go deeper |
|---|---|---|
| SD1 | [[How do you approach a system design interview]] | [[Архитектурное мышление и System Design — курс/04 — Метод System Design\|System Design — 04 Method]] |
| SD2 | [[Back-of-envelope estimation]] | [[Архитектурное мышление и System Design — курс/03 — Back-of-envelope оценки\|03 Back-of-envelope]] |
| SD3 | [[Design a URL shortener]] | [[Архитектурное мышление и System Design — курс/11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener\|Kata 11]] |
| SD4 | [[Design a rate limiter]] | [[Resilient HTTP Communication в .NET — курс/11 — Rate Limiting\|Resilient HTTP — 11]] |
| SD5 | [[Design a notification system]] | [[Архитектурное мышление и System Design — курс/12 — Kata — Notification platform и RAG platform\|Kata 12]] |
| SD6 | [[Design a CMS-backed website for 1M users]] | [[Архитектурное мышление и System Design — курс/11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener\|Kata 11]] |

### Distributed Systems (6)
| # | Note | Course to go deeper |
|---|---|---|
| DS1 | [[CAP vs PACELC]] | [[Архитектура данных — курс/03 — Модели согласованности, CAP и PACELC\|Data — 03]] |
| DS2 | [[Consistency models in practice]] | [[Архитектура данных — курс/00 — Оглавление\|Data architecture]] |
| DS3 | [[Exactly-once delivery — myth or reality]] | [[Event-Driven Architecture и брокеры — курс/06 — Delivery semantics\|EDA — 06]] |
| DS4 | [[Outbox vs CDC]] | [[Transactional Outbox]] · [[Архитектура данных — курс/07 — CDC и интеграция данных\|Data — 07 CDC]] |
| DS5 | [[Saga orchestration vs choreography]] | [[Saga Pattern]] · [[Durable Execution]] |
| DS6 | [[How do you choose between Kafka, RabbitMQ and a cloud queue]] | [[Event-Driven Architecture и брокеры — курс/14 — Выбор брокера и ADR\|EDA — 14]] |

### AI System Design (6)
| # | Note | Course to go deeper |
|---|---|---|
| AI1 | [[Design a RAG system for enterprise documents]] | [[Этап 2 — RAG Engineer]] · [[Архитектура данных — курс/12 — pgvector vs vector store для RAG\|Data — 12]] |
| AI2 | [[How do you evaluate an LLM feature]] | [[Evals и LLMOps — курс/00 — Оглавление\|Evals]] |
| AI3 | [[How do you defend against prompt injection]] | [[Этап 5 — AI Security]] · [[Security Architecture — курс/00 — Оглавление\|Security]] |
| AI4 | [[LLM cost and latency optimization]] | [[Evals и LLMOps — курс/11 — Cost и latency engineering\|Evals — 11]] |
| AI5 | [[When to use agents vs workflows]] | [[Этап 3B — AI Agents]] · [[n8n и Workflow Orchestration — курс/00 — Оглавление\|n8n]] |
| AI6 | [[Fine-tuning vs RAG vs prompting]] | [[Этап 4 — AI Architecture]] |

### Cloud and Security (5)
| # | Note | Course to go deeper |
|---|---|---|
| CS1 | [[Monolith vs microservices vs modular monolith]] | [[DDD и модульный монолит — курс/00 — Оглавление\|DDD and modular monolith]] |
| CS2 | [[Multi-region and DR — RTO and RPO]] | [[AWS для архитектора (SAA) — курс/11 — Resilience и Disaster Recovery\|AWS — 11 DR]] |
| CS3 | [[OAuth 2.0 flows for SPAs, APIs and services]] | [[Security Architecture — курс/05 — Identity Architecture — OAuth 2.1, OIDC, BFF, DPoP\|Security — 05]] |
| CS4 | [[Threat modeling with STRIDE]] | [[Security Architecture — курс/02 — Threat Modeling и STRIDE\|Security — 02]] |
| CS5 | [[Choosing compute on AWS or Azure for ASP.NET Core]] | [[AWS для архитектора (SAA) — курс/04 — Compute — EC2, ECS, EKS, Lambda\|AWS — 04]] · [[Azure для архитектора — курс/02 — App Service глубоко\|Azure — 02]] |

### Leadership (5)
| # | Note | Course to go deeper |
|---|---|---|
| L1 | [[Tell me about a technical decision you reversed]] | [[Архитектурное мышление и System Design — курс/06 — ADR — Architecture Decision Records\|ADR]] |
| L2 | [[How do you handle disagreement with a senior stakeholder]] | [[Архитектурное мышление и System Design — курс/13 — Architecture review и коммуникация\|Architecture review]] |
| L3 | [[How do you manage tech debt]] | [[Миграции и модернизация — курс/00 — Оглавление\|Migrations and modernisation]] |
| L4 | [[How do you introduce AI tools into a team]] | [[Claude Code и Agentic SDLC — курс/12 — Командный rollout и governance\|Agentic SDLC — 12]] |
| L5 | [[How do you estimate a large project]] | журнал оценок (оценка vs факт) |

### Caching (1, existing)
- [[Caching Interview Questions — Senior Lead Architect]] — a multi-question note in `02 Distributed Systems/Caching/`

### C# core (10, existing)
- [[Abstract class vs interface]] · [[Array vs List vs ArrayList]] · [[Dictionary and GetHashCode]] · [[Tuple vs ValueTuple]] · [[Records and record structs]] · [[Anonymous types]] · [[Indexers]] · [[Deconstruction]] · [[Operator overloading]] · [[Immutable types]]

### OOP (2, existing)
- [[Cohesion vs coupling]] · [[Composition over inheritance]]

**Total: 41 notes** (28 architect-level + 13 existing .NET/OOP/caching).

---

## 2. Recommended drilling order for an architect interview

An architect loop usually has: **system design (1–2 rounds)**, **deep technical / distributed systems**, **AI/LLM design** (for AI-heavy roles), **cloud & security**, **behavioural/leadership**, and sometimes a short **.NET depth** screen. Drill in this order — each block reuses the previous one:

| Step | Block | Notes | Why this order |
|---|---|---|---|
| 1 | Method | SD1, SD2 | The framework and the numbers are used in every other design answer |
| 2 | Classic katas | SD3, SD4, SD6, SD5 | Small → large; SD6 is your home turf (Umbraco), SD5 introduces async/EDA |
| 3 | Distributed core | DS1 → DS2 → DS3 → DS4 → DS5 → DS6 | Theory first (CAP, consistency), then delivery guarantees, then patterns, then the broker choice that combines them |
| 4 | Architecture styles & cloud | CS1, CS5, CS2 | Monolith/microservices framing, then where it runs, then how it survives a region loss |
| 5 | Security | CS3, CS4 | Identity flows + threat modelling; both are reused in AI3 |
| 6 | AI system design | AI1 → AI2 → AI3 → AI4 → AI5 → AI6 | RAG is the canonical AI design; evals and security make it production-grade; cost, agents and the "which technique" question close the block |
| 7 | Leadership | L1 → L5 | Prepare **your own** STAR stories (the notes give skeletons); rehearse aloud |
| 8 | .NET depth refresh | C# core, OOP, Caching | 1–2 evenings before a loop that includes a coding/.NET screen |

> [!tip] Spaced repetition
> After the first pass, re-drill only the **30-second answers** (the `[!success]` callouts) once a week, and the **follow-up checkboxes** you couldn't answer. Untick the checkboxes before each new interview season.

---

## 3. Mock-interview plan (6 sessions)

Format for each session: **60–75 min**, a partner (colleague, or Claude acting as interviewer with the instruction "interview me, don't help, then grade by the rubric") + a timer + a whiteboard (Excalidraw / Miro). Record yourself; review the recording for 15 minutes after.

| # | Session | Content | Rubric focus | Prep notes |
|---|---|---|---|---|
| 1 | **System design warm-up** | 45 min: URL shortener *or* rate limiter; 15 min: back-of-envelope drills (3 quick estimates) | Structure, clarifying questions, numbers → decisions | SD1–SD4 |
| 2 | **System design — home turf** | 50 min: "CMS-backed site for 1M users", interviewer adds a twist at 25 min (multi-region / headless / campaign spike) | Caching layers, trade-offs, handling changes mid-design | SD6, CS2, CS5 |
| 3 | **Distributed systems deep dive** | 50 min: notification system, then rapid-fire 15 min on CAP/PACELC, exactly-once, outbox vs CDC, saga | Failure modes, idempotency, broker choice justified | SD5, DS1–DS6 |
| 4 | **AI system design** | 45 min: enterprise RAG; 20 min: "how do you evaluate it / defend it / cut its cost" | Evals-first thinking, security, cost model | AI1–AI6 |
| 5 | **Cloud, security & architecture styles** | 30 min: "split our monolith?" debate; 30 min: threat-model a feature with STRIDE + choose OAuth flows | ADR-style reasoning, security as a quality attribute | CS1–CS5 |
| 6 | **Behavioural + full loop rehearsal** | 30 min: 4 leadership questions with your STAR stories; 30 min: one surprise design question from any block | Concise stories with measurable results; composure | L1–L5 + random |

### Scoring rubric (1–4 per row, after each session)
| Dimension | 1 | 4 |
|---|---|---|
| Requirements & scoping | Jumped into boxes | NFRs written, assumptions stated |
| Quantification | No numbers | Estimates drive decisions |
| Trade-offs | One option | 2+ options, explicit cost, "what would change my mind" |
| Depth | Box-level only | Deep dive into the hardest part |
| Reliability & security | Ignored | Failure modes, idempotency, threat model |
| Communication | Monologue | Agenda, check-ins, clear summary |

Track the scores in a table below and repeat the weakest session type before a real loop.

| Date | Session | Scores (6 rows) | Weakest area → action |
|---|---|---|---|
| | | | |
