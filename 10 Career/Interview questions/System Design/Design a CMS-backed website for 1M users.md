# Design a CMS-backed website for 1M users

> [!success] Short answer (30 seconds)
> - First quantify: 1M **monthly** users ≈ 15M page views/month ≈ **~6 page views/s on average, ~100+/s at campaign peaks**. That is a **caching problem, not a compute problem**.
> - Design: **CDN in front of everything** (HTML with short TTL + `stale-while-revalidate`, static assets/media with long TTL), **2+ stateless front-end instances** behind a load balancer, a **separate back-office instance** for editors, one **SQL primary** (+ replica/geo-backup), **media in blob storage**, and a **search index** (Examine/Lucene locally or a hosted search for larger sites).
> - The hard parts are **cache invalidation on publish**, **keeping each instance's content cache and search index in sync**, **personalised or form pages that can't be cached**, and **zero-downtime deploys** with content + schema (uSync) changes.
> - Headless option: CMS exposes a **Delivery API**, a Next/Nuxt front end renders with **ISR/SSG** at the edge — better scalability and front-end freedom, more moving parts.

---

## 1. Requirements and numbers

**Functional:** marketing/content pages, multilingual, search, forms, member login area (small %), editors publish several times a day.
**Non-functional:** TTFB p95 < 300 ms at the edge, 99.9% availability, publish visible within ~1 minute, survive a campaign spike (TV ad, newsletter) of 20× normal, GDPR (forms = PII), WCAG.

| Estimate | Value |
|---|---|
| Page views/month | 1M × ~3 visits × ~5 pages ≈ 15M |
| Average | ~6 req/s HTML |
| Peak (campaign ×20) | ~120 req/s HTML, plus assets |
| Origin load with 90% CDN hit ratio | ~10–15 req/s at peak |
| Content size | 10–50k nodes, DB a few GB; media 50–500 GB |

**Conclusion:** two modest front-end instances are enough for load; we run more for **availability and deploys**, not throughput. See [[Back-of-envelope estimation]].

---

## 2. Architecture (coupled Umbraco-style)

```mermaid
flowchart LR
    U[Visitors] --> CDN[CDN + WAF<br/>Front Door / CloudFront / Cloudflare]
    CDN --> LB[Load balancer]
    LB --> F1[Front-end instance 1<br/>subscriber]
    LB --> F2[Front-end instance 2<br/>subscriber]
    E[Editors] --> BO[Back-office instance<br/>scheduling publisher]
    F1 & F2 & BO --> SQL[(SQL primary<br/>+ geo backup)]
    F1 & F2 & BO --> BLOB[(Blob storage<br/>media)]
    F1 & F2 --> R[(Redis / distributed cache<br/>optional)]
    BO -. cache instructions .-> SQL
    F1 & F2 -. poll instructions, rebuild local cache + index .-> SQL
    F1 --> FORMS[[Queue → CRM]]
```

### Key ideas
- **Separate the back office from public traffic.** Editors' heavy operations (publishing large trees, media uploads, index rebuilds) don't hurt visitors; the back-office instance can be locked down by IP/SSO.
- **Load-balanced CMS:** in Umbraco, one **SchedulingPublisher** server (back office, scheduled tasks) and N **Subscriber** servers. On publish, the publisher writes **cache instructions** into the DB; subscribers poll and refresh their **local published-content cache** and **Examine indexes**. ⚠️ Since Umbraco 15 the published content cache is built on `HybridCache`; check the current load-balancing docs for the exact settings.
- **Media in blob storage** (Azure Blob / S3) with the image processor cache also shared or on the CDN — never on local disk of one instance.
- **Search:** Examine (Lucene) per instance is fine for tens of thousands of nodes; use `SyncTempEnvDirectoryFactory`-style local index storage on cloud app services ⚠️ or move to a hosted search (Azure AI Search, Elasticsearch/OpenSearch) for large sites, faceting or multi-site.

---

## 3. Deep dive: caching layers

| Layer | What | TTL / invalidation |
|---|---|---|
| Browser | CSS/JS with hashed filenames, images | 1 year, immutable |
| CDN — static/media | `/media/*`, `/assets/*` | Long TTL; URL changes on new version |
| CDN — HTML | Anonymous pages | Short TTL (60–300 s) + `stale-while-revalidate`; **purge by URL/tag on publish** |
| App output cache | Rendered page per URL + culture | ASP.NET Core Output Caching with tags, evicted on publish notification |
| CMS content cache | Published content in memory | Refreshed by cache instructions |
| Data cache | External API data (stock, prices) | Cache-aside, minutes |

```csharp
// ASP.NET Core output caching (.NET 7+) with tag-based eviction on publish
builder.Services.AddOutputCache(o =>
    o.AddBasePolicy(p => p.Expire(TimeSpan.FromMinutes(5)).Tag("content")));

app.UseOutputCache();

// Umbraco notification handler: evict on publish and purge the CDN
public sealed class PurgeOnPublish(IOutputCacheStore cache, ICdnPurger cdn)
    : INotificationAsyncHandler<ContentPublishedNotification>
{
    public async Task HandleAsync(ContentPublishedNotification n, CancellationToken ct)
    {
        await cache.EvictByTagAsync("content", ct);                      // coarse but safe
        await cdn.PurgeAsync(n.PublishedEntities.Select(e => e.Key), ct); // map keys → URLs ⚠️ per CDN API
    }
}
```

Note: in a load-balanced setup, local output caches on **every** instance must be evicted — either via the CMS cache-refresher mechanism (runs on all servers) or a shared output-cache store (Redis).

**Uncacheable pages** (logged-in members, personalised blocks): keep the page shell cacheable and load personalised fragments client-side or via edge includes; never vary the CDN cache by cookie blindly.

---

## 4. Deep dive: deployments and content/schema changes

- **Blue-green / slot swap** for code; warm-up the new slot (prime caches, build indexes) before the swap.
- **Schema changes** (document types, data types) shipped with **uSync** (or similar) as part of the deploy; content stays in the environment's DB. Order: deploy code + uSync to staging → verify → production.
- **DB migrations** must be backward compatible during the swap (expand → migrate → contract).
- **Content freeze** during major CMS upgrades; plan rollback via DB snapshot.

---

## 5. Headless alternative

```mermaid
flowchart LR
    U[Visitors] --> EDGE[Edge / CDN<br/>Next.js or Nuxt with ISR]
    EDGE -->|revalidate| DAPI[CMS Delivery API]
    E[Editors] --> BO[CMS back office]
    BO -- webhook on publish --> EDGE
    DAPI --> SQL[(DB)]
```

- Front end pre-renders pages (SSG) and re-generates them on demand (ISR) when a **publish webhook** arrives.
- Pros: front-end team independence, edge performance, origin almost idle. Cons: preview, forms, personalisation and SEO routing must be rebuilt; two deployables; more expensive skill mix.

---

## Comparison table: coupled vs headless

| | Coupled CMS (Razor) | Headless (Delivery API + SSR/ISR) |
|---|---|---|
| Time to market | Fast, one codebase | Slower, two apps + contract |
| Scaling | CDN + few instances | Edge-rendered, origin barely used |
| Preview / editor experience | Built-in | Must be implemented |
| Front-end freedom | Razor + JS | Any framework (Vue/Nuxt, React/Next) |
| Ops complexity | Lower | Higher (2 pipelines, webhooks, cache coherence) |
| Best for | Marketing sites, small team | Multi-channel, app + web, strong FE team |

---

## Pitfalls

> [!warning] Pitfall 1: scaling instances instead of caching
> Ten front-end instances without a CDN costs more and is slower than two instances behind a CDN. The first lever is always cache hit ratio.

> [!warning] Pitfall 2: running scheduled tasks and the back office on every instance
> Duplicate scheduled publishing, index rebuild storms, conflicting media processing. Exactly one scheduling publisher.

> [!warning] Pitfall 3: media on local disk
> Works on one server, breaks on two (missing files) and on redeploy. Use blob storage from day one.

> [!warning] Pitfall 4: CDN caching personalised or form pages
> Leaking one user's data or CSRF tokens to another user. Mark them `Cache-Control: private, no-store` and keep cached pages anonymous.

> [!warning] Pitfall 5: forgetting the publish → visible latency
> Editors publish and "nothing changes" because CDN TTL is 1 day. Agree an SLA (e.g. < 1 min) and implement purge.

---

## Likely follow-up questions

- [ ] **What's the bottleneck at 10M users?** Still caching: CDN hit ratio, origin for uncacheable pages, search queries, and the DB during publish storms; move search to a hosted service, add read replicas, more subscribers.
- [ ] **How do you keep Examine indexes consistent across instances?** Each subscriber rebuilds/updates its local index from cache instructions; for large or multi-site setups use a central search service updated from publish events.
- [ ] **How do forms work at scale?** Accept the submission, store it, push to a queue, integrate with CRM asynchronously; add CAPTCHA/rate limiting; treat PII with retention rules.
- [ ] **How do you do DR?** SQL geo-replication or point-in-time restore, blob GRS, infra as code to recreate the stack in another region; CDN can serve stale content while origin recovers.
- [ ] **When would you go headless?** Multiple channels (web + app + kiosks), a strong front-end team, or edge rendering needs; not for a single marketing site with a small team.
- [ ] **How do you handle a traffic spike from a TV campaign?** Pre-warm CDN, raise TTLs temporarily, scale out front ends in advance, freeze non-urgent publishing, load-test beforehand.

## Related in the vault
- [[Архитектурное мышление и System Design — курс/11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener|System Design course — Kata 11 (Umbraco 1M)]]
- [[DDD и модульный монолит — курс/13 — DDD для CMS-проектов|DDD for CMS projects]] · [[Миграции и модернизация — курс/05 — Мажорные апгрейды Umbraco|Major Umbraco upgrades]]
- [[dotnet-performance-tips-1m-users]] · [[Caching Patterns — архитектура и согласованность]] · [[FusionCache vs HybridCache — глубокое сравнение]]
- [[CI-CD, Platform Engineering и SRE — курс/04 — Progressive delivery — blue-green, canary, feature flags, slots|Blue-green and slots]]
- [[Back-of-envelope estimation]] · [[How do you approach a system design interview]]

> [!note] Analogy in one sentence
> A CMS site for 1M users is a newspaper: the printing press (CMS) runs a few times a day, the newsstands (CDN) serve everyone — the hard part is getting yesterday's edition off the stands quickly.
