# Threat modeling with STRIDE — how do you run it?

> [!success] Short answer (30 seconds)
> - Threat modeling answers four questions (Shostack): **What are we building? What can go wrong? What are we going to do about it? Did we do a good job?**
> - I draw a **data-flow diagram** with **trust boundaries**, then walk every element and every flow that crosses a boundary through **STRIDE**: **S**poofing, **T**ampering, **R**epudiation, **I**nformation disclosure, **D**enial of service, **E**levation of privilege. Each maps to a violated property: authentication, integrity, non-repudiation, confidentiality, availability, authorization.
> - Output is a **list of threats with mitigations, owners and tickets**, ranked by risk — not a document that sits in Confluence.
> - It happens at **design time** (cheapest to fix), is repeated when the architecture changes, and is time-boxed: a 60–90 minute session with dev, QA, ops and a security person.

---

## 1. STRIDE map

| Letter | Threat | Property violated | Typical .NET/cloud mitigation |
|---|---|---|---|
| S | Spoofing identity | Authentication | OIDC, MFA, mTLS, managed identity, validate `iss`/`aud` |
| T | Tampering with data | Integrity | TLS, signed tokens/messages, parameterized SQL, immutable storage |
| R | Repudiation | Non-repudiation | tamper-evident audit logs, user ID + correlation ID in every log |
| I | Information disclosure | Confidentiality | encryption at rest/in transit, least privilege, no secrets in logs, ProblemDetails without stack traces |
| D | Denial of service | Availability | rate limiting, quotas, timeouts, WAF, autoscaling, bulkheads |
| E | Elevation of privilege | Authorization | policy-based authZ, resource-level checks (IDOR), least-privilege IAM, sandboxing |

Rule of thumb for DFD elements (STRIDE-per-element): **external entities** → S, R; **processes** → all six; **data stores** → T, I, D (+R for logs); **data flows** → T, I, D.

---

## 2. Step by step on a real example

System: Umbraco site + .NET API + Azure SQL + Blob + an LLM provider for a support chatbot.

```mermaid
flowchart LR
  U((Visitor)) -->|HTTPS| FD[Front Door + WAF]
  subgraph Azure VNet [Trust boundary: our subscription]
    FD --> WEB[Umbraco web app]
    WEB --> API[Support API]
    API --> SQL[(Azure SQL)]
    API --> BLOB[(Blob - uploads)]
  end
  ED((Editor)) -->|Entra ID SSO| WEB
  API -->|HTTPS, API key| LLM[[External LLM API]]
```

1. **Scope and assets**: customer PII, editor accounts, uploaded files, LLM API key, availability of the site.
2. **Trust boundaries**: internet → Front Door; our VNet → external LLM; editor back office vs public site.
3. **Walk STRIDE per boundary crossing**, e.g.:
   - *S*: attacker reuses a stolen editor session → MFA, short session, conditional access.
   - *T*: uploaded file replaces another user's file → GUID blob names, per-user SAS, content-type validation.
   - *R*: editor denies publishing defacing content → Umbraco audit log + Entra sign-in logs shipped to a SIEM.
   - *I*: chatbot leaks other customers' tickets via **prompt injection** → retrieve only the current user's data (authorization before retrieval), output filtering.
   - *D*: chatbot endpoint used to burn LLM budget → per-user rate limit, token quota, max input size.
   - *E*: IDOR on `/api/tickets/{id}` → resource-based authorization check.
4. **Rate** (High/Medium/Low by impact × likelihood, or DREAD/CVSS if the org uses it), decide: **mitigate, transfer, accept (with an owner and a date), eliminate**.
5. **Track** mitigations as backlog items; add tests (security unit tests, ZAP in CI) so the mitigation stays.

```csharp
// D: rate limit the expensive endpoint (ASP.NET Core 7+)
builder.Services.AddRateLimiter(o => o.AddPolicy("chat", ctx =>
    RateLimitPartition.GetTokenBucketLimiter(
        ctx.User.FindFirstValue(ClaimTypes.NameIdentifier) ?? ctx.Connection.RemoteIpAddress!.ToString(),
        _ => new TokenBucketRateLimiterOptions
        {
            TokenLimit = 20, TokensPerPeriod = 5,
            ReplenishmentPeriod = TimeSpan.FromMinutes(1), QueueLimit = 0
        })));

// E: resource-based authorization against IDOR
app.MapGet("/api/tickets/{id:guid}", async (Guid id, ClaimsPrincipal user,
        IAuthorizationService authz, AppDbContext db) =>
{
    var ticket = await db.Tickets.FindAsync(id);
    if (ticket is null) return Results.NotFound();
    var ok = await authz.AuthorizeAsync(user, ticket, "TicketOwner");
    return ok.Succeeded ? Results.Ok(ticket) : Results.NotFound();   // 404, don't reveal existence
}).RequireRateLimiting("chat");
```

---

## 3. How it fits the delivery process

- **When**: new system, new trust boundary (new external integration, public endpoint, AI feature), major auth change. Lightweight delta reviews per epic.
- **Who**: the team that builds it. Security acts as facilitator, not owner — ownership is what makes it stick.
- **Tools**: whiteboard / Miro is fine; Microsoft Threat Modeling Tool, OWASP Threat Dragon, or threat-model-as-code in the repo next to the ADRs.
- **AI systems**: extend STRIDE with OWASP Top 10 for LLM Applications (prompt injection, sensitive information disclosure, excessive agency) and MITRE ATLAS ⚠️ check current list versions.

---

## Comparison table: methods

| Method | Focus | Best when |
|---|---|---|
| **STRIDE** | threat categories per DFD element | design reviews with developers; most common |
| PASTA | risk-centric, 7 stages, business impact | regulated orgs, formal risk process |
| LINDDUN | privacy threats (linkability, identifiability…) | PII-heavy systems, GDPR |
| Attack trees | one attacker goal decomposed | deep dive on a critical asset |
| DREAD | scoring threats | ranking (subjective; many teams use CVSS or H/M/L instead) |
| Kill chain / MITRE ATT&CK | attacker behaviour in operations | detection engineering, SOC |

---

## Pitfalls

> [!warning] Pitfall 1: boiling the ocean
> Modeling the whole enterprise in one session produces a huge diagram and no decisions. Scope to one feature or one boundary and time-box it.

> [!warning] Pitfall 2: a document, not a backlog
> If threats don't become tickets with owners, nothing changes. "Accepted risk" needs a named owner and a review date.

> [!warning] Pitfall 3: only external attackers
> Insiders, compromised CI pipelines, malicious dependencies and misconfigured IAM are often more likely than a clever outside attacker. Include the supply chain.

> [!warning] Pitfall 4: one-off exercise
> The model decays as the architecture changes. Re-run on new trust boundaries and keep the DFD next to the code/ADRs.

---

## Likely follow-up questions

- [ ] **What is a trust boundary?** A point where data or control passes between parts with different privilege or ownership (internet → app, app → third party, user → admin). Most threats live on these crossings.
- [ ] **How do you prioritize threats?** Impact × likelihood (H/M/L) or CVSS; fix high-impact, easy-to-exploit first; accept low risks explicitly.
- [ ] **How do you threat-model an LLM feature?** Treat the model and all retrieved content as untrusted input; add prompt injection, data exfiltration via tools, excessive agency, and cost DoS to the STRIDE pass.
- [ ] **How does it connect to OWASP ASVS?** STRIDE finds *what* can go wrong for this design; ASVS gives a baseline list of verifiable controls to make sure common ones aren't missed.
- [ ] **Who should attend?** The developers who build it, a tester, ops/platform, a security champion; the product owner for risk acceptance.
- [ ] **How do you measure that it worked?** Mitigations closed, pentest findings that were already in the model vs new ones, fewer security defects found late.

> [!note] .NET analogy in one sentence
> STRIDE is a code review checklist for the architecture diagram: six questions you ask at every arrow that crosses a boundary, before any `[Authorize]` attribute exists.

## Related in the vault

- [[Security Architecture — курс/02 — Threat Modeling и STRIDE|Security — threat modeling and STRIDE]]
- [[Security Architecture — курс/03 — OWASP Top 10 и API Security Top 10 для ASP.NET Core|OWASP Top 10 for ASP.NET Core]]
- [[Security Architecture — курс/04 — OWASP ASVS как чек-лист требований|OWASP ASVS]]
- [[Security Architecture — курс/12 — Security Review Checklist архитектора|Architect security review checklist]]
- [[Security Architecture — курс/00 — Оглавление|Security]]
- [[AI Education Plan]] (Этап 5 — AI Security)
- Sibling: [[OAuth 2.0 flows for SPAs, APIs and services]]
