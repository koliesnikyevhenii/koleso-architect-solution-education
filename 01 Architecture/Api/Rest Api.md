## Mistake 1: No Idempotency on Write Operations

**The Problem:** A mobile client submits a payment. The network drops before the response arrives. The client retries. Your server processes the payment twice. The user is charged twice. There is no way to detect this from the server side.

```csharp
// ❌ No idempotency — every retry creates a new order
[HttpPost("/orders")]
public async Task<ActionResult<OrderResponse>> CreateOrder(
    [FromBody] CreateOrderRequest request)
{
    var order = await _orderService.CreateAsync(request);
    return CreatedAtAction(nameof(GetOrder), new { id = order.Id },
        OrderResponse.From(order));

    // Client retried because network timed out?
    // Two orders created. Two charges processed. No way to know.
}
```

**What Senior Engineers Do:** Require a client-generated idempotency key on every write operation. Store the result of the first execution and return it for every duplicate — without running the logic again.

> [!warning] The naive version races
> A common first attempt is *check-then-act*: `FindResultAsync(key)` → if nothing found, create the order → `SaveAsync(key, response)`. Two retries that arrive at the same time (client timeout + load-balancer retry) **both** see "no record", **both** create an order, and the client is charged twice — exactly the bug idempotency was supposed to prevent. The check and the claim of the key must be **one atomic operation**, and the database is the only component that can make it atomic across all API instances.

**Correct pattern:** atomically *claim* the key with an `INSERT` guarded by a **unique constraint**, do the work, then store the response on the same row. A concurrent duplicate either fails the insert (→ gets the stored response, or `409 Conflict` while the first request is still running) or finds the completed row. The order itself is written in the **same transaction** as the completed idempotency record, so there is never an order without a record or a record pointing at nothing.

```sql
CREATE TABLE idempotency_keys (
    key            varchar(100) NOT NULL,
    client_id      varchar(100) NOT NULL,          -- keys are scoped per caller
    request_hash   char(64)     NOT NULL,          -- SHA-256 of the request body
    status         varchar(20)  NOT NULL,          -- 'in_progress' | 'completed'
    response_code  int          NULL,
    response_body  jsonb        NULL,
    created_at     timestamptz  NOT NULL DEFAULT now(),
    expires_at     timestamptz  NOT NULL,
    CONSTRAINT pk_idempotency PRIMARY KEY (client_id, key)  -- the uniqueness guarantee
);
```

```csharp
// ✅ Idempotency key prevents duplicate processing — race-free
[HttpPost("/orders")]
public async Task<IActionResult> CreateOrder(
    [FromHeader(Name = "Idempotency-Key")] string? idempotencyKey,
    [FromBody] CreateOrderRequest request,
    CancellationToken ct)
{
    if (string.IsNullOrWhiteSpace(idempotencyKey))
        return Problem(statusCode: 400, title: "Idempotency-Key header is required");

    var clientId = User.FindFirstValue("client_id") ?? "anonymous";
    var requestHash = RequestHasher.Sha256(request);

    // 1. Atomically claim the key: INSERT ... ON CONFLICT DO NOTHING.
    //    Exactly one concurrent request gets "claimed == true".
    var claimed = await _idempotency.TryClaimAsync(clientId, idempotencyKey, requestHash, ct);

    if (!claimed)
    {
        var existing = await _idempotency.GetAsync(clientId, idempotencyKey, ct);

        if (existing!.RequestHash != requestHash)      // same key, different payload = client bug
            return Problem(statusCode: 422, title: "Idempotency-Key reused with a different request");

        if (existing.Status == IdempotencyStatus.InProgress)   // first request still running
            return Problem(statusCode: 409, title: "Request with this Idempotency-Key is in progress");

        // Completed: replay the stored response byte-for-byte, same status code
        return new ContentResult
        {
            StatusCode  = existing.ResponseCode,
            Content     = existing.ResponseBody,
            ContentType = "application/json"
        };
    }

    try
    {
        // 2. Do the work and complete the key in ONE transaction
        await using var tx = await _db.Database.BeginTransactionAsync(ct);

        var order = await _orderService.CreateAsync(request, ct);
        var response = OrderResponse.From(order);

        await _idempotency.CompleteAsync(clientId, idempotencyKey,
            responseCode: StatusCodes.Status201Created,
            responseBody: JsonSerializer.Serialize(response), ct);

        await tx.CommitAsync(ct);

        return CreatedAtAction(nameof(GetOrder), new { id = order.Id }, response);
    }
    catch
    {
        // 3. Business failure: release the claim so the client may retry with the same key.
        //    (Alternative: store 4xx responses as "completed" so they replay too.)
        await _idempotency.ReleaseAsync(clientId, idempotencyKey, CancellationToken.None);
        throw;
    }
}
```

```csharp
// Idempotency store — the unique primary key (client_id, key) does the hard work
public sealed class IdempotencyStore(AppDbContext db)
{
    public async Task<bool> TryClaimAsync(string clientId, string key, string requestHash, CancellationToken ct)
    {
        // PostgreSQL. SQL Server equivalent: INSERT ... WHERE NOT EXISTS (... WITH (UPDLOCK, HOLDLOCK))
        // or plain INSERT + catch the unique-violation (error 2627/2601).
        var rows = await db.Database.ExecuteSqlInterpolatedAsync($"""
            INSERT INTO idempotency_keys (client_id, key, request_hash, status, expires_at)
            VALUES ({clientId}, {key}, {requestHash}, 'in_progress', now() + interval '24 hours')
            ON CONFLICT (client_id, key) DO NOTHING
            """, ct);
        return rows == 1;   // 1 = we own the key; 0 = someone already claimed it
    }

    public Task<IdempotencyRecord?> GetAsync(string clientId, string key, CancellationToken ct) =>
        db.IdempotencyKeys.AsNoTracking()
          .SingleOrDefaultAsync(x => x.ClientId == clientId && x.Key == key, ct);

    public Task CompleteAsync(string clientId, string key, int responseCode, string responseBody, CancellationToken ct) =>
        db.IdempotencyKeys
          .Where(x => x.ClientId == clientId && x.Key == key)
          .ExecuteUpdateAsync(s => s
              .SetProperty(x => x.Status, IdempotencyStatus.Completed)
              .SetProperty(x => x.ResponseCode, responseCode)
              .SetProperty(x => x.ResponseBody, responseBody), ct);

    public Task ReleaseAsync(string clientId, string key, CancellationToken ct) =>
        db.IdempotencyKeys
          .Where(x => x.ClientId == clientId && x.Key == key && x.Status == IdempotencyStatus.InProgress)
          .ExecuteDeleteAsync(ct);
}
```

Details that make it production-grade:

- **Scope keys per client** (`client_id, key`) — one client can't collide with or replay another client's responses.
- **Hash the request body** — the same key with a different payload is a client bug → `422`, not a silent replay.
- **Store the full response** (status code + body), not just a DTO — the retry gets exactly what the first call returned (`201`, not `200`).
- **Stuck `in_progress` rows** (process crashed mid-request): treat rows older than a lease timeout as abandoned and allow a reclaim, or let a cleanup job delete them. Expired rows (`expires_at`) are purged by a background job.
- **Downstream side effects** (payment provider, emails) must be idempotent too: pass the same key on to Stripe, publish events through an outbox — see [[Idempotency]] and [[Transactional Outbox]].
- An in-memory or Redis-only "seen keys" cache is not enough for money: a Redis `SET key NX` is atomic, but the order write and the key write are then in two systems with no shared transaction.

**Why This Matters:**

- Mobile clients and load balancers retry failed requests — without idempotency, retries are dangerous
- The client generates the key, so the server never needs to distinguish a retry from a new request
- Identical key + identical request = same response, zero reprocessing
- Stripe, PayPal, and every major payment API require idempotency keys — it is an industry standard for write operations

## Mistake 2: Using PUT When You Mean PATCH

**The Problem:** PUT replaces an entire resource. If a client sends a PUT request with only the fields it wants to change, every field not included in the request is silently set to null. Partial updates require partial replacement — that is what PATCH exists for.

```csharp
// ❌ PUT replaces everything — missing fields become null
[HttpPut("/users/{id}")]
public async Task<ActionResult<UserResponse>> UpdateUser(
    long id,
    [FromBody] UpdateUserRequest request)
{
    // Client sends only { "email": "new@email.com" }
    // username, phone, address → all set to null silently
    var user = await _userService.UpdateAsync(id, request);
    return Ok(UserResponse.From(user));
}
```

**What Senior Engineers Do:** Use PATCH with a JSON merge patch for partial updates. Only the fields present in the request are modified. Missing fields stay exactly as they were.

```csharp
// ✅ PATCH updates only what the client sends
[HttpPatch("/users/{id}")]
[Consumes("application/merge-patch+json")]
public async Task<ActionResult<UserResponse>> PatchUser(
    long id,
    [FromBody] JsonElement patch)
{
    // Load current state
    var existing = await _userService.FindByIdAsync(id);
    var current = UserRequest.From(existing);

    // Apply only the fields present in the patch
    var patched = ApplyMergePatch(patch, current);

    var user = await _userService.UpdateAsync(id, patched);
    return Ok(UserResponse.From(user));
}

private UserRequest ApplyMergePatch(JsonElement patch, UserRequest target)
{
    // Serialize current state, overlay the patch fields (RFC 7396), deserialize back
    var node = JsonSerializer.SerializeToNode(target)!.AsObject();

    foreach (var property in patch.EnumerateObject())
        node[property.Name] = JsonSerializer.Deserialize<JsonNode>(property.Value.GetRawText());

    return node.Deserialize<UserRequest>()!;
}
```

Client sends only what changed:

```http
PATCH /users/42
Content-Type: application/merge-patch+json

{ "email": "new@email.com" }
```

```
// username, phone, address — untouched. Only email updated.
```

> **Note:** ASP.NET Core also ships `JsonPatchDocument<T>` (RFC 6902, `application/json-patch+json`) for explicit op-based patches. Use merge patch (RFC 7396) when clients send a partial object; use JSON Patch when they send a list of operations.

**Why This Matters:**

- PUT and PATCH are semantically different — using PUT for partial updates is incorrect REST
- `application/merge-patch+json` is the RFC 7396 standard content type for partial updates
- Clients send minimal payloads — no need to fetch the full resource before updating one field
- Accidental data loss from missing fields becomes structurally impossible

## Mistake 3: No Concurrency Control on Updates

**The Problem:** Two clients load the same resource simultaneously. Both modify it. The first saves successfully. The second saves over it — silently overwriting the first client's change. No error is thrown. Data is permanently lost.

```csharp
// ❌ Last write wins — first client's changes silently overwritten
[HttpPut("/products/{id}")]
public async Task<ActionResult<ProductResponse>> UpdateProduct(
    long id,
    [FromBody] UpdateProductRequest request)
{
    // Client A loaded version 1, changed price to $20
    // Client B loaded version 1, changed stock to 50
    // Client A saves → version 2, price $20, stock original
    // Client B saves → version 2, price original, stock 50
    // Client A's price change is gone. No error. No warning.
    var product = await _productService.UpdateAsync(id, request);
    return Ok(ProductResponse.From(product));
}
```

**What Senior Engineers Do:** Use ETags for optimistic concurrency. The server sends an ETag with every response. Clients must include it in updates. If the resource has changed since the client loaded it, the server rejects the update with 412.

```csharp
// ✅ ETag-based concurrency — stale updates rejected cleanly
[HttpGet("/products/{id}")]
public async Task<ActionResult<ProductResponse>> GetProduct(long id)
{
    var product = await _productService.FindByIdAsync(id);

    // Sends ETag: "5" in the response header
    Response.Headers.ETag = $"\"{product.Version}\"";

    return Ok(ProductResponse.From(product));
}

[HttpPut("/products/{id}")]
public async Task<ActionResult<ProductResponse>> UpdateProduct(
    long id,
    [FromHeader(Name = "If-Match")] string ifMatch,
    [FromBody] UpdateProductRequest request)
{
    var product = await _productService.FindByIdAsync(id);
    var currentETag = $"\"{product.Version}\"";

    // Client's ETag doesn't match current version — resource changed since they loaded it
    if (currentETag != ifMatch)
    {
        // 412 — "Someone else changed this. Reload and try again."
        return StatusCode(StatusCodes.Status412PreconditionFailed);
    }

    var updated = await _productService.UpdateAsync(id, request);
    return Ok(ProductResponse.From(updated));
}
```

> [!warning] The `If-Match` comparison alone is also check-then-act
> Between `FindByIdAsync` and `UpdateAsync` another request can still slip in. The comparison must be enforced **by the database in the write itself**: pass the client's version into EF Core as the original concurrency token (`entry.Property(p => p.Version).OriginalValue = clientVersion;`) so the generated `UPDATE ... WHERE Id = @id AND Version = @clientVersion` affects 0 rows on conflict → catch `DbUpdateConcurrencyException` → return `412`. The early comparison above is just a cheap fast-path.

**Why This Matters:**

- Lost updates are silent in every API without concurrency control — ETag makes them visible
- 412 Precondition Failed gives clients a clear signal to reload and resolve the conflict
- `product.Version` maps directly to EF Core's `[Timestamp]` / `IsRowVersion()` concurrency token — zero extra infrastructure
- GitHub, Google Drive, and every collaborative API use ETags — clients already know how to handle them

## Mistake 4: No Field Selection — Always Sending Everything

**The Problem:** A mobile client loading a user list needs only `id` and `name`. Your API returns 15 fields, including address, preferences, and metadata. Every field is serialized, transmitted, and parsed — even the ones that are immediately discarded.

```csharp
// ❌ All fields returned regardless of what the client needs
[HttpGet("/users")]
public async Task<ActionResult<IEnumerable<UserResponse>>> GetUsers(
    [FromQuery] PageRequest page)
{
    var users = await _userService.FindAllAsync(page);
    return Ok(users.Select(UserResponse.From));
    // Mobile client needs 2 fields. Gets 15. 13 fields wasted on every request.
}
```

**What Senior Engineers Do:** Accept a `fields` query parameter. Return only the requested fields. Clients get lean payloads; bandwidth and parse time drop dramatically.

```csharp
// ✅ Sparse fieldsets — clients request exactly what they need
[HttpGet("/users")]
public async Task<ActionResult<IEnumerable<Dictionary<string, object>>>> GetUsers(
    [FromQuery] PageRequest page,
    [FromQuery] string? fields = null)
{
    var users = await _userService.FindAllAsync(page);
    var requested = fields?.Split(',', StringSplitOptions.RemoveEmptyEntries
                                       | StringSplitOptions.TrimEntries)
                           .ToHashSet(StringComparer.OrdinalIgnoreCase);

    var response = users.Select(user =>
    {
        var full = new Dictionary<string, object>
        {
            ["id"]        = user.Id,
            ["name"]      = user.Name,
            ["email"]     = user.Email,
            ["role"]      = user.Role,
            ["createdAt"] = user.CreatedAt
        };

        // Return only requested fields — or all fields if none specified
        if (requested is null || requested.Count == 0)
            return full;

        return full.Where(e => requested.Contains(e.Key))
                   .ToDictionary(e => e.Key, e => e.Value);
    });

    return Ok(response);
}
```

Client requests only what it needs:

```http
GET /users?fields=id,name
```

```json
[{ "id": 1, "name": "Alice" }, { "id": 2, "name": "Bob" }]
```

```
// 2 fields. Not 15.
```

**Why This Matters:**

- Mobile clients on slow connections download only what they render — response size drops by 80%+
- A single endpoint serves multiple clients with different field requirements — no endpoint proliferation
- The pattern is the foundation of GraphQL — REST can implement it with one query parameter
- `fields` being optional means existing clients who don't send it still receive the full response

## Mistake 5: No API Versioning — Breaking Clients on Every Change

**The Problem:** You ship a v1 API. Mobile apps, partner integrations, and scheduled jobs all depend on it. Six months later you rename a field, drop a property, or change a response shape. Every deployed client breaks at once — and you cannot force users to upgrade an installed mobile app overnight. The "V1 removal = surprise outage" problem.

```csharp
// ❌ No versioning — every contract change is a breaking change for live clients
[ApiController]
[Route("/users")]
public class UsersController : ControllerBase
{
    [HttpGet("{id}")]
    public async Task<ActionResult<UserResponse>> GetUser(long id)
    {
        var user = await _userService.FindByIdAsync(id);
        // You rename "name" → "fullName" to be clearer.
        // Every client still reading "name" gets null. No warning. No migration path.
        return Ok(UserResponse.From(user));
    }
}
```

**What Senior Engineers Do:** Version the API from day one and run versions side by side. New clients adopt v2; existing clients keep working against v1 until they migrate. Use the `Asp.Versioning.Mvc` package to make the version an explicit, first-class part of the contract.

```csharp
// Register versioning once at startup
builder.Services.AddApiVersioning(options =>
{
    options.DefaultApiVersion = new ApiVersion(1, 0);
    options.AssumeDefaultVersionWhenUnspecified = true;
    options.ReportApiVersions = true; // Adds "api-supported-versions" / "api-deprecated-versions" headers
    options.ApiVersionReader = new UrlSegmentApiVersionReader();
    // Or combine strategies:
    // options.ApiVersionReader = ApiVersionReader.Combine(
    //     new UrlSegmentApiVersionReader(),
    //     new HeaderApiVersionReader("X-Api-Version"),
    //     new MediaTypeApiVersionReader("v"));
}).AddMvc();
```

```csharp
// ✅ Two versions live at once — old clients keep working, new clients adopt the new shape
[ApiController]
[ApiVersion("1.0", Deprecated = true)] // Signalled in response headers; still served
[ApiVersion("2.0")]
[Route("/v{version:apiVersion}/users")]
public class UsersController : ControllerBase
{
    // GET /v1/users/42 — legacy shape, unchanged for existing clients
    [HttpGet("{id}")]
    [MapToApiVersion("1.0")]
    public async Task<ActionResult<UserResponseV1>> GetUserV1(long id)
    {
        var user = await _userService.FindByIdAsync(id);
        return Ok(UserResponseV1.From(user)); // exposes "name"
    }

    // GET /v2/users/42 — new shape, opt-in
    [HttpGet("{id}")]
    [MapToApiVersion("2.0")]
    public async Task<ActionResult<UserResponseV2>> GetUserV2(long id)
    {
        var user = await _userService.FindByIdAsync(id);
        return Ok(UserResponseV2.From(user)); // exposes "fullName"
    }
}
```

Clients pick the contract they were built against:

```http
GET /v1/users/42
```

```json
{ "id": 42, "name": "Alice" }
```

```http
GET /v2/users/42
```

```json
{ "id": 42, "fullName": "Alice" }
```

The deprecation is advertised, not hidden:

```http
HTTP/1.1 200 OK
api-supported-versions: 1.0, 2.0
api-deprecated-versions: 1.0
```

> **Note:** URL-segment versioning (`/v1/...`) is the most visible and cache-friendly approach. Header (`X-Api-Version`) or media-type (`Accept: application/json;v=2`) versioning keeps URLs clean and is considered more RESTful. Pick one convention and apply it consistently — the worst version strategy is an inconsistent one.

**Why This Matters:**

- A deployed mobile app cannot be upgraded on your schedule — old versions must keep working until clients migrate on theirs
- Running v1 and v2 side by side turns a "surprise outage" into a planned, opt-in migration
- `ReportApiVersions` advertises supported and deprecated versions in headers — clients get warned before removal, not after
- Stripe, GitHub, and Twilio version their APIs explicitly — it is the contract that makes a public API safe to evolve

## From Good API to Contract-Grade API

The difference between a good API and a contract-grade API is not whether it works — it is whether it handles the conditions real distributed systems create: retries, concurrent edits, partial updates, bandwidth constraints, and evolving contracts.

**Before:**

```csharp
[HttpPost("/orders")]
public async Task<ActionResult<OrderResponse>> CreateOrder(
    [FromBody] CreateOrderRequest request)
{
    var order = await _orderService.CreateAsync(request);
    return StatusCode(StatusCodes.Status201Created, OrderResponse.From(order));
    // Retry = duplicate order. Concurrent edit = lost update.
    // Mobile payload = 15 fields. V1 removal = surprise outage.
}
```

**After:**

```csharp
[HttpPost("/orders")]
public async Task<ActionResult<OrderResponse>> CreateOrder(
    [FromHeader(Name = "Idempotency-Key")] string key,   // Retry-safe
    [FromBody] CreateOrderRequest request,
    CancellationToken ct)
{
    // Atomic claim via unique (client_id, key) — concurrent duplicates can't both pass
    if (!await _idempotency.TryClaimAsync(clientId, key, requestHash, ct))
        return await ReplayStoredResponseAsync(clientId, key, requestHash, ct); // 201 replay / 409 / 422

    await using var tx = await _db.Database.BeginTransactionAsync(ct);
    var response = OrderResponse.From(await _orderService.CreateAsync(request, ct));
    await _idempotency.CompleteAsync(clientId, key, 201, JsonSerializer.Serialize(response), ct);
    await tx.CommitAsync(ct);                              // order + stored response commit together

    return StatusCode(StatusCodes.Status201Created, response);

    // PATCH for partial updates — no accidental null overwrites
    // ETag on reads — concurrent edits return 412, not silent corruption
    // ?fields=id,name — mobile gets 2 fields, not 15
}
```
