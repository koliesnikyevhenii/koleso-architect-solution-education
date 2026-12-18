# Design a URL shortener

> [!success] Short answer (30 seconds)
> - Two paths: **write** (`POST /urls` → generate a short code, store `code → longUrl`) and **read** (`GET /{code}` → **301/302 redirect**). Reads dominate (~100:1), so the read path must be **cached** (Redis + CDN) and the write path only needs to be correct.
> - The core problem is **generating unique, short codes**: a **counter / pre-allocated ID ranges encoded in Base62** (7 chars ≈ 3.5 trillion codes) avoids collisions; random codes or hashes need a uniqueness check.
> - Storage is a simple **key-value access pattern** → a key-value store (DynamoDB / Cosmos DB) or a single SQL table with a primary key on `code`; partition by `code` when it grows.
> - Extras: **302 vs 301** (analytics vs caching), expiration, custom aliases, abuse protection (malware URLs, rate limiting), and click analytics via an **async event stream**.

---

## 1. Requirements and numbers

**Functional:** create a short URL (optional custom alias, optional expiry); redirect; basic click stats.
**Non-functional:** redirect p99 < 50 ms at the origin, 99.99% availability on reads, codes must never collide, codes not guessable sequentially (nice to have).

From [[Back-of-envelope estimation]]: ~40 writes/s, ~4k reads/s average (peaks ~20k), ~3 TB over 5 years, cache of a few GB.

---

## 2. API

```csharp
app.MapPost("/api/urls", async (CreateUrlRequest req, IUrlService svc, CancellationToken ct) =>
{
    var mapping = await svc.CreateAsync(req, ct);
    return Results.Created($"/{mapping.Code}", mapping);
}).RequireRateLimiting("per-user");

app.MapGet("/{code:regex(^[0-9A-Za-z]{{4,10}}$)}", async (string code, IUrlResolver resolver, CancellationToken ct) =>
{
    var url = await resolver.ResolveAsync(code, ct);
    return url is null ? Results.NotFound() : Results.Redirect(url, permanent: false); // 302
});

public sealed record CreateUrlRequest(string LongUrl, string? CustomAlias, DateTimeOffset? ExpiresAt);
```

---

## 3. High-level design

```mermaid
flowchart LR
    U[Browser] --> CDN[CDN / edge cache]
    CDN --> LB[Load balancer]
    LB --> API[Stateless API<br/>ASP.NET Core]
    API --> R[(Redis<br/>code → url)]
    API --> DB[(KV store / SQL<br/>urls)]
    API -- click event --> Q[[Queue / stream]]
    Q --> W[Analytics worker] --> OLAP[(Analytics store)]
    API --> IDS[ID range allocator]
```

- **Read path:** CDN → API → Redis (cache-aside) → DB on miss. Most hot codes never reach the DB.
- **Write path:** validate URL → get next ID from the local range → Base62 → insert → return.
- **Analytics:** publish a `UrlClicked` event *after* responding (fire-and-forget into a channel/queue); never block the redirect on analytics.

---

## 4. Deep dive: generating codes

| Approach | How | Pros | Cons |
|---|---|---|---|
| Hash (MD5/SHA of URL) → take 7 chars | `Base62(hash)[..7]` | Same URL → same code (dedup) | Collisions → check + retry; dedup leaks between users |
| Random 7 chars | `RandomNumberGenerator` | Not guessable, stateless | Collision probability grows (birthday paradox) → insert-if-not-exists + retry |
| DB auto-increment → Base62 | `IDENTITY` | Simple, no collisions | Single writer, sequential = guessable |
| **Range allocation** → Base62 | Each instance leases 1,000 IDs from a counter (DB row / Redis `INCRBY`) | No collisions, no hot counter, fast | Gaps on restart (fine); sequential within a range |
| Snowflake-style 64-bit ID | timestamp + worker + sequence | Fully distributed | Longer codes (~11 chars) |

The common interview answer: **range allocation + Base62**, optionally **shuffled** (e.g. a reversible bit permutation / Feistel over the ID) so codes don't look sequential.

```csharp
public static class Base62
{
    private const string Alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";

    public static string Encode(long value)
    {
        Span<char> buffer = stackalloc char[11];        // 62^11 > 2^63
        int pos = buffer.Length;
        do { buffer[--pos] = Alphabet[(int)(value % 62)]; value /= 62; } while (value > 0);
        return new string(buffer[pos..]);
    }
}

public sealed class RangeIdAllocator(IDatabase redis)
{
    private const int RangeSize = 1_000;
    private long _next, _end;
    private readonly SemaphoreSlim _gate = new(1, 1);

    public async Task<long> NextAsync()
    {
        await _gate.WaitAsync();
        try
        {
            if (_next >= _end)
            {
                _end  = await redis.StringIncrementAsync("url:id-range", RangeSize); // atomic lease
                _next = _end - RangeSize;
            }
            return _next++;
        }
        finally { _gate.Release(); }
    }
}
```

**Capacity:** 62⁷ ≈ 3.5 × 10¹² codes. At 100M/month that lasts ~2,900 years.

**Custom aliases:** insert with a unique constraint; on conflict return 409. Reserve words (`api`, `admin`, …).

---

## 5. Deep dive: storage and caching

- **Schema:** `urls(code PK, long_url, owner_id, created_at, expires_at)`. Access pattern is "get by PK" → any KV store; SQL works fine up to several TB with a single PK index.
- **Partitioning:** hash of `code` → even spread; no cross-partition queries on the hot path. "List my URLs" goes to a secondary index or a separate read model.
- **Caching:** cache-aside in Redis with TTL (e.g. 24 h) + LRU eviction; negative caching (short TTL) for unknown codes to stop enumeration from hammering the DB.
- **CDN:** a **301** is cached by browsers and CDNs forever → cheapest, but you lose click analytics and can't change the target. A **302** (or 301 with `Cache-Control: max-age=…`) keeps control. State the trade-off.

---

## 6. Failures, abuse, operations

- **Redis down:** fall back to DB with a circuit breaker; the DB must survive cache-miss load for a while (or serve from CDN).
- **Abuse:** rate limit creation per user/IP (ASP.NET Core rate limiter, see [[Design a rate limiter]]); scan target URLs (Safe Browsing-type API) asynchronously; block phishing domains.
- **Expiry:** check `expires_at` on read; delete lazily + a periodic cleanup job.
- **Observability:** redirect latency p99, cache hit ratio, 404 rate (enumeration attack signal).

---

## Comparison table: key decisions

| Decision | Option chosen | Alternative | Why |
|---|---|---|---|
| Code generation | Range allocation + Base62 | Hash / random | No collision checks, scales horizontally |
| Store | KV / single-table SQL | Graph/document | Pure PK lookups |
| Redirect | 302 (or 301 + short max-age) | 301 permanent | Keep analytics and ability to change |
| Analytics | Async event stream | Synchronous DB update | Never slow down the hot path |
| Cache | Redis cache-aside + CDN | DB only | 100:1 read ratio |

---

## Pitfalls

> [!warning] Pitfall 1: a synchronous `UPDATE clicks = clicks + 1` on every redirect
> It turns the read path into a write path and creates a hot row for viral links. Emit an event and aggregate asynchronously.

> [!warning] Pitfall 2: hash truncation without a collision strategy
> Taking 7 characters of a hash *will* collide eventually. Either insert-if-absent and retry with a salt, or use IDs.

> [!warning] Pitfall 3: open redirect / phishing
> A shortener is a perfect phishing tool. Validate schemes (`http`/`https` only), scan targets, add abuse reporting.

> [!warning] Pitfall 4: 301 by default
> Permanent redirects are cached by browsers indefinitely: you can't change or disable the link later, and you lose analytics.

---

## Likely follow-up questions

- [ ] **How do you make codes non-guessable?** Use random codes (with collision retry) or apply a reversible permutation to sequential IDs; add rate limiting on 404s.
- [ ] **How do you handle a viral link (hot key)?** CDN caching, in-process `MemoryCache` in front of Redis, Redis read replicas; analytics aggregated in batches.
- [ ] **Should the same long URL return the same code?** Only per user, via a `(owner_id, long_url_hash)` index; global dedup leaks information and complicates deletion.
- [ ] **How would you go multi-region?** Global table (DynamoDB Global Tables / Cosmos DB multi-region), region-prefixed ID ranges to avoid conflicts, GeoDNS / Front Door.
- [ ] **SQL or NoSQL?** Either works; KV fits the access pattern and scales partitioning automatically; SQL is fine if the team knows it and size stays in single-node range.
- [ ] **How do you delete or disable a link?** Soft-delete flag + cache invalidation (delete the Redis key, purge CDN if 301 with long max-age).

## Related in the vault
- [[Архитектурное мышление и System Design — курс/11 — Kata — Umbraco-сайт на 1M пользователей и URL shortener|System Design course — Kata 11]]
- [[Caching Patterns — архитектура и согласованность]] · [[Redis — обучающий гайд]]
- [[Back-of-envelope estimation]] · [[Design a rate limiter]] · [[How do you approach a system design interview]]

> [!note] Analogy in one sentence
> A URL shortener is a giant `Dictionary<string, string>` exposed over HTTP: the hard parts are generating keys without collisions and keeping the hot entries in memory.
