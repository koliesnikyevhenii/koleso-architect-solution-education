# OAuth 2.0 flows for SPAs, APIs and services — which flow where?

> [!success] Short answer (30 seconds)
> - **User + browser app (SPA, MVC, mobile)** → **Authorization Code + PKCE**. For SPAs the current best practice is a **BFF (Backend-for-Frontend)**: the backend does the code flow, keeps tokens server-side and gives the browser only an `HttpOnly` `SameSite` cookie.
> - **Service to service, no user** → **Client Credentials** (prefer a certificate / private-key JWT or workload identity over a shared secret).
> - **API calling another API on behalf of the user** → **Token Exchange (RFC 8693)** or Entra **On-Behalf-Of**, producing a down-scoped token with the right audience.
> - **Devices without a browser** → **Device Authorization Grant**. **Implicit** and **Resource Owner Password** are deprecated in OAuth 2.1 — never use them for new work.
> - OAuth is **authorization** (delegated access); **OpenID Connect** adds **authentication** (ID token, user identity) on top.

---

## 1. Roles and tokens

| Term | Meaning |
|---|---|
| Resource owner | the user |
| Client | the app asking for access (SPA, BFF, daemon) |
| Authorization server | Entra ID, Keycloak, Auth0, Cognito… issues tokens |
| Resource server | your API; validates access tokens |
| Access token | short-lived (minutes), audience = one API, has scopes/roles |
| Refresh token | long-lived, gets new access tokens; must be stored safely, rotated |
| ID token (OIDC) | who the user is — for the client, **never** sent to APIs |

---

## 2. Authorization Code + PKCE (and the BFF)

```mermaid
sequenceDiagram
  participant B as Browser
  participant BFF as BFF (ASP.NET Core)
  participant AS as Authorization server
  participant API as Resource API
  B->>BFF: GET /login
  BFF->>B: 302 to AS /authorize (code_challenge = SHA256(verifier), state, nonce)
  B->>AS: user logs in, consents
  AS->>B: 302 to BFF /signin-oidc?code=...
  B->>BFF: code
  BFF->>AS: POST /token (code + code_verifier + client auth)
  AS->>BFF: access + refresh + id token
  BFF->>B: Set-Cookie (HttpOnly, Secure, SameSite)
  B->>BFF: GET /api/orders (cookie)
  BFF->>API: GET /orders (Bearer access token)
```

**How PKCE works inside**: the client creates a random `code_verifier`, sends only its hash (`code_challenge`) on `/authorize`, and the raw verifier on `/token`. An attacker who intercepts the `code` cannot redeem it without the verifier. That's why PKCE is now required for **all** clients, including confidential ones.

**Why BFF over a "pure" SPA with tokens in JS**: any XSS can read tokens from memory/localStorage and exfiltrate them; with a BFF, XSS can at most make requests while the page is open, and tokens never reach the browser. Cost: a backend component and CSRF protection (SameSite + anti-forgery header).

```csharp
// BFF: cookie session + OIDC code flow (ASP.NET Core 8+)
builder.Services.AddAuthentication(o =>
{
    o.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
    o.DefaultChallengeScheme = OpenIdConnectDefaults.AuthenticationScheme;
})
.AddCookie(o =>
{
    o.Cookie.HttpOnly = true;
    o.Cookie.SecurePolicy = CookieSecurePolicy.Always;
    o.Cookie.SameSite = SameSiteMode.Strict;
})
.AddOpenIdConnect(o =>
{
    o.Authority = cfg["Auth:Authority"];
    o.ClientId = cfg["Auth:ClientId"];
    o.ClientSecret = cfg["Auth:ClientSecret"];   // or client assertion with a certificate
    o.ResponseType = "code";                      // PKCE is on by default for code flow
    o.SaveTokens = true;                          // tokens stay server-side in the auth ticket
    o.Scope.Add("orders.read");
    o.Scope.Add("offline_access");
});
// Proxy /api/* to downstream APIs with the user's token (e.g. YARP + token transform, or Duende.BFF)
```

---

## 3. The resource server (API)

```csharp
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(o =>
    {
        o.Authority = cfg["Auth:Authority"];    // metadata + signing keys via discovery/JWKS
        o.Audience  = "api://orders";            // reject tokens issued for other APIs
        o.TokenValidationParameters.ValidateLifetime = true;
    });

builder.Services.AddAuthorizationBuilder()
    .AddPolicy("orders.read", p => p.RequireClaim("scp", "orders.read")); // claim name varies by IdP ⚠️

app.MapGet("/orders", GetOrders).RequireAuthorization("orders.read");
```

**How validation works inside**: the API downloads the IdP's discovery document and JWKS once (cached, rotated), verifies the JWT signature locally, then checks `iss`, `aud`, `exp`/`nbf` and scopes. No call to the IdP per request — which is why tokens must be short-lived (revocation is weak) or introspected if you need instant revocation.

---

## 4. Client Credentials and Token Exchange

```csharp
// Daemon / service-to-service: token cached and refreshed by a handler
builder.Services.AddHttpClient<BillingClient>(c => c.BaseAddress = new("https://billing"))
    .AddHttpMessageHandler<ClientCredentialsTokenHandler>();   // e.g. Duende.AccessTokenManagement ⚠️

// In Azure/AWS prefer workload identity — no secret at all:
var credential = new DefaultAzureCredential();   // managed identity in Azure
var token = await credential.GetTokenAsync(new(["api://billing/.default"]), ct);
```

- **Client Credentials** has no user: the token says "service X", so authorize by **app roles**, not user scopes.
- **Token Exchange / OBO**: the API receives a user token for `aud=orders`, exchanges it at the IdP for a token with `aud=billing` and narrower scopes. Never forward the same token to every downstream service — that makes every service able to impersonate the user everywhere.

---

## Comparison table

| Scenario | Flow | Client type | Tokens in browser? | Notes |
|---|---|---|---|---|
| SPA (recommended) | Code + PKCE via **BFF** | confidential (BFF) | no, cookie only | needs CSRF protection |
| SPA without backend | Code + PKCE in browser | public | yes (memory) | refresh token rotation, strict CSP; higher XSS risk |
| Server-rendered web app | Code + PKCE | confidential | no | classic OIDC |
| Mobile / desktop | Code + PKCE, system browser | public | n/a | never embedded webview |
| Service → service | Client Credentials | confidential | n/a | cert / workload identity > secret |
| API → API for a user | Token Exchange / OBO | confidential | n/a | down-scope, new audience |
| TV / CLI | Device Authorization | public | n/a | user approves on another device |
| ❌ Implicit / ROPC | — | — | — | removed in OAuth 2.1 |

---

## Pitfalls

> [!warning] Pitfall 1: tokens in localStorage
> Any XSS (including a compromised npm dependency) reads them. Use a BFF, or at least in-memory storage + rotation + strict CSP.

> [!warning] Pitfall 2: not validating the audience
> An API that accepts any token signed by the IdP accepts tokens meant for other apps. Always set `Audience`.

> [!warning] Pitfall 3: using the ID token as an access token
> The ID token is for the client to learn who logged in; its audience is the client. APIs must accept only access tokens.

> [!warning] Pitfall 4: long-lived access tokens "for convenience"
> JWTs can't be revoked easily. Keep them short (5–60 min) and use refresh token rotation with reuse detection.

> [!warning] Pitfall 5: client secrets in config files
> Rotate, store in Key Vault / Secrets Manager, or eliminate them with certificates, `private_key_jwt` or workload identity federation.

---

## Likely follow-up questions

- [ ] **Why was Implicit flow deprecated?** Tokens in the URL fragment leak via history, referrers and logs, and there is no sender binding. Code + PKCE works in browsers now that CORS is universal.
- [ ] **What does PKCE protect against?** Authorization code interception/injection: a stolen code is useless without the `code_verifier`.
- [ ] **What is DPoP?** Demonstrating Proof-of-Possession (RFC 9449): tokens bound to a client key, so a stolen token can't be replayed by someone else. mTLS-bound tokens are the server-side alternative.
- [ ] **OAuth vs OIDC vs SAML?** OAuth = delegated authorization; OIDC = identity layer on OAuth (JSON/JWT, modern apps); SAML = older XML-based SSO, common in enterprise federation.
- [ ] **Scopes vs roles?** Scopes = what the client is allowed to do on the user's behalf; roles = what the user (or app) is. APIs usually check both.
- [ ] **How do you revoke access immediately?** Short token lifetime + revoke refresh tokens; for instant cut-off use introspection (opaque tokens) or a deny-list check on `jti`/session.
- [ ] **How do you secure a BFF against CSRF?** `SameSite=Strict/Lax` cookies plus a custom header (e.g. `X-CSRF: 1`) that cross-site forms can't send, and no CORS for other origins.

> [!note] .NET analogy in one sentence
> OAuth is the valet key, OIDC is the driving licence: the valet key (access token) opens only the car you meant, and the BFF is the valet desk that keeps the key so it never sits in the browser's pocket.

## Related in the vault

- [[OAuth 2.0, OpenID Connect (OIDC) и SAML 2.0]]
- [[Security Architecture — курс/05 — Identity Architecture — OAuth 2.1, OIDC, BFF, DPoP|Security — identity architecture, BFF, DPoP]]
- [[Windows Auth и Kerberos — курс/08 — Keycloak и .NET|Keycloak and .NET]]
- [[Windows Auth и Kerberos — курс/00 — Оглавление|Windows Auth and Kerberos course]]
- [[Azure для архитектора — курс/03 — Entra ID, managed identity, workload identity federation|Azure — Entra ID and workload identity]]
- [[AWS для архитектора (SAA) — курс/02 — IAM глубоко|AWS — IAM]]
- [[Security Architecture — курс/00 — Оглавление|Security]]
- Sibling: [[Threat modeling with STRIDE]]
