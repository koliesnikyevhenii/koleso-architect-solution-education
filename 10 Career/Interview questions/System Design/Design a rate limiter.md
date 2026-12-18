# Design a rate limiter

> [!success] Short answer (30 seconds)
> - A rate limiter caps **how many requests a client (user, API key, IP, tenant) can make per time window** and returns **429 Too Many Requests** with `Retry-After` when exceeded. It protects capacity, cost and fairness.
> - Algorithms: **fixed window** (simple, bursty at edges), **sliding window log / counter** (accurate), **token bucket** (allows bursts up to a capacity, then a steady refill rate — the usual default), **leaky bucket / concurrency limit** (smooths output).
> - For **one instance** use ASP.NET Core's built-in `Microsoft.AspNetCore.RateLimiting` (.NET 7+). For a **cluster** the counters must be shared: **Redis + an atomic Lua script**, or enforce at the **gateway** (API Management, API Gateway, YARP, Envoy).
> - Architect concerns: **where** to enforce (edge vs service), **fail open vs fail closed** when Redis is down, per-tenant quotas, and clear headers so clients can back off.

---

## 1. Requirements

**Functional:** limit by key (user ID, API key, IP, tenant, endpoint); different policies per plan (free 100/min, pro 1,000/min); return 429 + headers.
**Non-functional:** adds < 1–2 ms latency; works across N instances; accurate enough (small overshoot is OK); highly available — the limiter must not become the outage.

---

## 2. Algorithms

| Algorithm | How it works | Pros | Cons |
|---|---|---|---|
| Fixed window | Counter per key per minute, reset at boundary | O(1) memory, trivial in Redis (`INCR` + `EXPIRE`) | 2× burst at the window edge |
| Sliding window log | Store timestamps of each request, count last N sec | Exact | Memory O(requests) |
| Sliding window counter | Weighted mix of current + previous window | Near-exact, O(1) | Approximation |
| **Token bucket** | Bucket of capacity C, refilled at R tokens/s; a request takes a token | Allows controlled bursts, smooth average | Two parameters to tune |
| Leaky bucket | Queue drained at fixed rate | Smooth output to a fragile backend | Adds latency/queueing |
| Concurrency limiter | Max N in-flight requests | Protects against slow requests | Doesn't limit rate itself |

```
Token bucket, capacity 10, refill 1 token/s

t=0   [##########] 10 tokens → burst of 10 requests allowed
t=0   [          ]  0 tokens → 11th request → 429, Retry-After: 1
t=5   [#####     ]  5 tokens → 5 more allowed
```

---

## 3. Single instance: built-in ASP.NET Core limiter

```csharp
builder.Services.AddRateLimiter(options =>
{
    options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;

    options.AddPolicy("per-api-key", httpContext =>
    {
        var key = httpContext.Request.Headers["X-Api-Key"].ToString();
        return RateLimitPartition.GetTokenBucketLimiter(
            partitionKey: string.IsNullOrEmpty(key) ? "anonymous" : key,
            factory: _ => new TokenBucketRateLimiterOptions
            {
                TokenLimit = 100,                                // bucket capacity (burst)
                TokensPerPeriod = 100,
                ReplenishmentPeriod = TimeSpan.FromMinutes(1),
                QueueLimit = 0,                                  // reject instead of queueing
                AutoReplenishment = true
            });
    });

    options.OnRejected = (ctx, _) =>
    {
        if (ctx.Lease.TryGetMetadata(MetadataName.RetryAfter, out var retryAfter))
            ctx.HttpContext.Response.Headers.RetryAfter = ((int)retryAfter.TotalSeconds).ToString();
        return ValueTask.CompletedTask;
    };
});

app.UseRateLimiter();
app.MapGet("/api/orders", ...).RequireRateLimiting("per-api-key");
```

Limitation: counters live **in memory of each instance**. With 4 instances behind a round-robin balancer, a client effectively gets ~4× the limit. Fine for coarse self-protection, wrong for billing-grade quotas.

---

## 4. Distributed: Redis with an atomic script

```mermaid
flowchart LR
    C[Client] --> GW[API gateway / ASP.NET Core middleware]
    GW -->|EVALSHA token_bucket key| R[(Redis cluster)]
    R -->|allowed / remaining / retryAfter| GW
    GW -->|allowed| S[Service]
    GW -->|denied| X[429 + Retry-After]
```

The check-and-decrement must be **atomic**, otherwise two instances read "1 token left" and both proceed. A Lua script runs atomically inside Redis:

```lua
-- KEYS[1] = bucket key; ARGV = capacity, refill_per_sec, now_ms, cost
local b = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local capacity, rate, now, cost = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
local tokens = tonumber(b[1]) or capacity
local ts = tonumber(b[2]) or now
tokens = math.min(capacity, tokens + (now - ts) / 1000 * rate)
local allowed = tokens >= cost
if allowed then tokens = tokens - cost end
redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity / rate * 1000) * 2)
return { allowed and 1 or 0, tokens }
```

```csharp
public sealed class RedisTokenBucket(IDatabase redis, TimeProvider clock)
{
    private static readonly LuaScript Script = LuaScript.Prepare(/* script above with @params */ "...");

    public async Task<bool> TryAcquireAsync(string key, int capacity, double perSecond)
    {
        var result = (RedisResult[])(await redis.ScriptEvaluateAsync(Script, new
        {
            key = (RedisKey)$"rl:{key}", capacity, rate = perSecond,
            now = clock.GetUtcNow().ToUnixTimeMilliseconds(), cost = 1
        }))!;
        return (int)result[0] == 1;
    }
}
```

Notes: use **Redis server time** or a synchronised clock to avoid skew between instances ⚠️; use hash tags (`rl:{tenant}`) in Redis Cluster so one key maps to one slot.

---

## 5. Where to enforce

| Layer | Good for | Tools |
|---|---|---|
| Edge / WAF / CDN | IP floods, bots, DDoS-ish traffic | Cloudflare, AWS WAF rate rules, Azure Front Door WAF |
| API gateway | Per API key / plan quotas, monetised APIs | AWS API Gateway usage plans, Azure API Management, YARP + limiter, Envoy |
| Service middleware | Per-endpoint protection, expensive operations | `Microsoft.AspNetCore.RateLimiting`, Redis |
| Outbound client | Respect a partner's quota | Polly rate limiter / `RateLimiter` in `HttpClient` pipeline |

Usually **layered**: coarse IP limits at the edge, plan quotas at the gateway, per-operation limits (e.g. "LLM calls per user per day") in the service.

---

## 6. Failure handling and operations

- **Redis unavailable:** **fail open** (let traffic through, rely on local limiter as a backstop) for most APIs; **fail closed** for costly/abusable operations (LLM calls, SMS sending). Wrap Redis calls in a short timeout + circuit breaker.
- **Hot keys:** one huge tenant hammers one Redis shard → local pre-aggregation (allow a small local budget, sync periodically).
- **Headers:** `Retry-After`, and optionally `RateLimit-Limit` / `RateLimit-Remaining` / `RateLimit-Reset` (IETF draft ⚠️ header names still evolving).
- **Metrics:** 429 rate per policy/tenant, limiter latency, Redis errors; alert on sudden 429 spikes (could be a client bug or an attack).

---

## Comparison table: local vs distributed

| | In-memory (built-in) | Redis-backed | Gateway-managed |
|---|---|---|---|
| Accuracy across N instances | ~N× overshoot | Accurate | Accurate (per gateway design) |
| Latency added | ~0 | ~0.5–1 ms | Depends, usually small |
| Ops cost | None | Redis HA to run | Managed service cost |
| Flexibility | Code | Code | Config, per-plan quotas |
| Best for | Self-protection | Business quotas in your own API | Public/monetised APIs |

---

## Pitfalls

> [!warning] Pitfall 1: non-atomic read-then-write
> `GET counter` → check → `SET counter+1` from two instances = both pass. Use `INCR`, Lua scripts or Redis functions.

> [!warning] Pitfall 2: limiting by IP only
> Corporate NAT puts thousands of users behind one IP, and attackers rotate IPs. Prefer authenticated identity / API key, IP only as a coarse layer.

> [!warning] Pitfall 3: the limiter becomes a single point of failure
> If every request blocks on Redis and Redis goes down, the whole API is down. Decide fail-open/fail-closed explicitly and add timeouts.

> [!warning] Pitfall 4: no client guidance
> Returning 429 without `Retry-After` causes immediate retries — you created a retry storm. Clients should back off with jitter.

---

## Likely follow-up questions

- [ ] **Token bucket vs leaky bucket?** Token bucket allows bursts up to capacity then enforces an average rate; leaky bucket smooths output to a constant rate by queueing.
- [ ] **How do you limit expensive operations differently?** Use a **cost** per request (an LLM call costs 10 tokens, a GET costs 1) or a separate policy per endpoint.
- [ ] **How do you do quotas per month (billing)?** That's metering, not rate limiting: count usage events durably (DB/stream), aggregate, and enforce with a cached "quota exceeded" flag.
- [ ] **How do you test it?** Unit-test the algorithm with a fake `TimeProvider`; load-test with k6 to see 429s at the expected threshold across several instances.
- [ ] **What's the difference between rate limiting and throttling / load shedding?** Rate limiting is per-client fairness; load shedding drops work when the *server* is overloaded, regardless of who sends it.
- [ ] **How does a client respect rate limits?** Honour `Retry-After`, exponential backoff with jitter, client-side limiter for known quotas.

## Related in the vault
- [[Resilient HTTP Communication в .NET — курс/11 — Rate Limiting|Resilient HTTP course — 11 Rate Limiting]] (client quota + ASP.NET Core limiter)
- [[Distributed Systems Resilience — курс/07 — Bulkhead Isolation и Load Shedding|Resilience — Bulkhead and load shedding]] · [[Distributed Systems Resilience — курс/04 — Exponential Backoff и Jitter|Backoff and jitter]]
- [[Redis — обучающий гайд]] · [[Distributed Locks]]
- [[Design a URL shortener]] · [[How do you approach a system design interview]]

> [!note] Analogy in one sentence
> A rate limiter is a `SemaphoreSlim` for the whole internet: the built-in one guards one process, the Redis one guards the cluster.
