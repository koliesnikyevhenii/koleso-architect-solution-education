---
tags: [dotnet, performance, scalability, aspnetcore, efcore]
sources:
  - "We Hit 1M Users — Here's What Broke First in Our .NET System (Kerim Kara, Real World .NET, May 2026)"
  - "Designing High-Performance .NET APIs in 2026 (Medium, 2026)"
url: https://medium.com/real-world-net/we-hit-1m-users-heres-what-broke-first-in-our-net-system-68617da49a33
created: 2026-06-22
updated: 2026-06-22
---

# .NET Performance Tips

> Two complementary views: **Part A** = lessons learned the hard way at 1M users (what breaks, reactive). **Part B** = proactive design choices for fast APIs from day one.

# Part A — Scaling to 1M Users (what breaks first)

> [!abstract] Core idea
> Scale doesn't *create* problems — it *exposes* the weak spots already there. Small inefficiencies that are "fast enough" at 10k users become production incidents at 1M. Prepare early; it's a series of small disciplined decisions, not one big rewrite.

## 1. Database & EF Core queries
> [!tip] Query hygiene first
> - Add `AsNoTracking()` to **all** read-only queries.
> - Return **projection DTOs** (`.Select(...)`) instead of full entities — load only what the endpoint needs.
> - Drop unnecessary `.Include()` chains; they explode into huge joins.
> - Index based on **real query plans**, not guesses.
> - Separate **hot reads** (cache / read models) from normal reads.
> - Monitor slow queries, DB CPU, and connection-pool pressure.

## 2. Always paginate
> [!warning] Unlimited list endpoints are production risks
> - Every list endpoint needs a **default** and **max** page size from day one (`Math.Clamp(pageSize, 1, 100)`).
> - Large datasets → prefer **keyset / cursor-based** pagination over `Skip()` (Skip still scans rows).
> - Return metadata: `hasNextPage`, `pageSize`, `nextCursor`.

## 3. Cache intentionally
> [!tip] Caching moves complexity, it doesn't remove it
> - Define **cache categories**: static (long TTL), user-specific (short TTL), sensitive/fast-changing (don't cache).
> - Use one **central key builder** — always include tenant ID (multi-tenant leak risk otherwise).
> - Prevent **stampede**: lock + short local mem cache in front of Redis for hot keys; add **jitter** to TTLs so keys don't expire together.
> - Track hit rate, miss rate, Redis latency.

## 4. Background jobs are production workflows
> [!tip] "Background" ≠ "unimportant"
> - Separate **critical vs non-critical queues** (payments > analytics).
> - **Limit concurrency** per job type (avoid overloading DB / provider rate limits).
> - Break large jobs into **small chunks** (so a late failure doesn't redo everything).
> - Make jobs **idempotent** — check state before sending email / processing message ID.
> - Dashboards: queue length, processing time, retries, failed jobs.

## 5. External dependencies need resilience
> [!warning] Every dependency can become a thread-pool problem
> - Give **every** `HttpClient` a **timeout**; use typed clients via `IHttpClientFactory`.
> - **Exponential backoff** on retries (no retry storms).
> - **Circuit breakers** (Polly) — fail fast instead of waiting forever.
> - **Fallbacks**: a non-critical call (analytics, recommendations) must not fail the user request.
> - Move non-critical calls **out of the request path** into background jobs.

## 6. Logging is not free
> [!tip] Log useful events, not everything
> - Disable Debug logs in production; small structured payloads on hot paths.
> - Use **metrics** for request counts/durations; reserve logs for business events, warnings, errors.
> - **Sample** high-volume logs.
> - **Redact** tokens, emails, PII; don't log request bodies by default.
> - Add **correlation IDs** to connect logs across services.

## 7. Auth is a hot path at scale
> [!tip] Balance speed vs correctness
> - Don't hit the DB for permissions on every request — **cache with short TTL**.
> - Use **permission versioning** to invalidate stale cached permissions.
> - Keep tokens/cookies **small** (essential claims only — large cookies ship on every request).
> - **Centralize** authorization in ASP.NET Core authorization handlers/policies.
> - High-risk ops → still check DB; low-risk repeated checks → short-lived cache.

## 8. Deployment is part of system design
> [!tip] At scale, *how* you release matters as much as the code
> - **Zero-downtime** deploys with accurate **liveness** (`/health/live`) and **readiness** (`/health/ready`) checks.
> - **Expand-and-contract** DB migrations: add columns → deploy code → remove old later. Big backfills → background jobs.
> - Migrations must stay **backward-compatible** (old + new versions run together during rollout).
> - **Feature flags** to release code without enabling features — toggle off instead of full rollback.

## 9. Observability — you can't scale what you can't see
> [!tip] Three layers + business metrics
> - **Logs** (structured + correlation IDs), **metrics** (durations, error rates, queue length, cache hit rate, DB & dependency latency), **traces** (across services + workers).
> - Add **business metrics**: stuck orders, delayed emails, retrying payments, affected users.
> - Alert on **user impact**, not just infra (e.g. queue length *plus* old message age; 429 spikes; payment failure rate).
> - Organize dashboards by **user journey** (registration, checkout, payment...).

## 10. Boundaries before more servers
> [!warning] Horizontal scaling won't fix unclear architecture
> - More instances = more DB connections, cache traffic, workers — can make coupling *worse*.
> - Clean the **monolith** first: clear module boundaries, contracts between modules, reduce cross-module DB access, event-based comms where natural.
> - Don't split to microservices too early — distributed + unclear boundaries is worse.
> - Separate areas with different read patterns first (e.g. **reporting**, **notifications**).

---
> [!quote]
> "Scaling is not one big rewrite. It is a series of practical engineering decisions made before the system is under pressure." — Kerim Kara

---

# Part B — Designing High-Performance APIs from Day One

> [!info] Overlap note
> Caching (A§3), efficient queries / `AsNoTracking` (A§1), background processing (A§4), logging (A§6), and observability (A§9) are covered above — Part B adds only the **proactive design** angles below.

## B1. Minimal APIs over MVC
> [!tip] Less pipeline = faster startup, lower memory
> - Skip controllers/filters/model-binding overhead — matters most for **microservices & serverless** (cold start).
> - Avoid unnecessary middleware; use **lightweight DTOs**; return `Results.*` directly (no extra wrappers).
> ```csharp
> app.MapGet("/products/{id:int}", async (int id, IProductService svc) =>
>     await svc.GetByIdAsync(id) is { } p ? Results.Ok(p) : Results.NotFound());
> ```

## B2. Optimize JSON serialization (`System.Text.Json`)
> [!tip] Serialization runs on every request — treat it as a hot path
> - Default to `System.Text.Json` (faster, less memory than Newtonsoft).
> - Use **source generators** (`JsonSerializerContext`) → serialization metadata at compile time, no runtime reflection. Also AOT-friendly.
> - Set `DefaultIgnoreCondition`, camelCase; keep payloads lean, avoid deep object graphs.
> ```csharp
> [JsonSerializable(typeof(Product))]
> internal partial class AppJsonContext : JsonSerializerContext { }
> builder.Services.ConfigureHttpJsonOptions(o =>
>     o.SerializerOptions.TypeInfoResolver = AppJsonContext.Default);
> ```

## B3. Async-first everywhere
> [!warning] Blocking threads → thread-pool starvation under load
> - `async/await` on all I/O: DB, HTTP, file. Return `Task`/`ValueTask`.
> - **Never** `.Result` / `.Wait()` in web code (deadlocks + blocked threads).
> - Don't mix sync and async on the same path.

## B4. Built-in rate limiting
> [!tip] Performance ≠ only speed; stability under load matters
> - Use the built-in **rate limiter middleware** — strategies: fixed window, sliding window, token bucket.
> - Scope limits per **user / IP / API key**; protects backend, prevents abuse/DDoS, ensures fair use.
> ```csharp
> builder.Services.AddRateLimiter(o => o.AddFixedWindowLimiter("fixed", l => {
>     l.PermitLimit = 100; l.Window = TimeSpan.FromMinutes(1); l.QueueLimit = 2; }));
> app.UseRateLimiter();
> app.MapGet("/data", () => "ok").RequireRateLimiting("fixed");
> ```

## B5. `IHttpClientFactory` + connection pooling
> [!warning] `new HttpClient()` per request → socket exhaustion
> - Always use **typed/named clients** via `IHttpClientFactory` — reuses pooled connections.
> - Configure **timeouts**, retry policies, circuit breakers (Polly). Avoid long-running calls.
> - (Mirrors A§5 resilience, from the design side.)

## B6. Continuous monitoring & benchmarking
> [!tip] You can't improve what you don't measure
> - **OpenTelemetry** for traces + metrics (ASP.NET Core + HttpClient instrumentation); export to Prometheus / App Insights.
> - Track: response time, error rate, throughput, resource usage.
> - **BenchmarkDotNet** (`[MemoryDiagnoser]`) for micro-benchmarks; **k6 / JMeter** for load tests — run regularly to catch regressions.
> ```csharp
> builder.Services.AddOpenTelemetry()
>     .WithTracing(t => { t.AddAspNetCoreInstrumentation(); t.AddHttpClientInstrumentation(); })
>     .WithMetrics(m => m.AddAspNetCoreInstrumentation());
> ```

---
> [!quote]
> "Performance is not a one-time task. It is a continuous process." — *Designing High-Performance .NET APIs in 2026*
