# Choosing compute on AWS or Azure for ASP.NET Core — how do you decide?

> [!success] Short answer (30 seconds)
> - I pick the **highest level of abstraction that still meets the requirements**, because every step down (PaaS → containers → Kubernetes → VMs) adds operational work the team must own.
> - Defaults for ASP.NET Core: a web app or API → **Azure App Service** / **AWS App Runner or ECS on Fargate**; several containerized services → **Azure Container Apps** / **ECS Fargate**; event-driven, spiky, short work → **Azure Functions** / **AWS Lambda** (Native AOT for cold starts); many services with a platform team → **AKS / EKS**; legacy .NET Framework or Windows-only dependencies → **VMs or Windows containers**.
> - Deciding factors: **traffic shape**, **statefulness and execution time**, **cold-start tolerance**, **team skills and ops capacity**, **networking/compliance needs** (private endpoints, VNet), **portability**, and **cost model** (always-on vs per-request).

---

## 1. The abstraction ladder

```
More control, more ops                                          Less ops, more constraints
VMs (EC2 / Azure VM) → Kubernetes (EKS / AKS) → Serverless containers (ECS Fargate, Container Apps, App Runner)
                     → PaaS web (App Service, Elastic Beanstalk) → Functions (Lambda / Azure Functions)
```

| Need | AWS | Azure |
|---|---|---|
| Classic web app/API, minimal ops | App Runner ⚠️ (check current status/regions), Elastic Beanstalk | **App Service** (Linux, slots, autoscale) |
| Containers without managing a cluster | **ECS on Fargate** | **Container Apps** (KEDA scaling, Dapr, scale-to-zero) |
| Full Kubernetes | EKS | AKS |
| Event-driven functions | **Lambda** (+ API Gateway) | **Azure Functions** (isolated worker model) |
| Full OS control / Windows / .NET Framework | EC2 | Virtual Machines / VM Scale Sets |
| Long batch jobs | AWS Batch, ECS tasks, Step Functions | Container Apps Jobs, Azure Batch, Durable Functions |

---

## 2. How the main options work inside

**App Service**: your app runs in a worker on an App Service Plan (the plan = the VMs you pay for, shared by all apps on it). Deployment slots give blue/green swaps with warm-up; built-in autoscale, managed certificates, VNet integration for outbound, private endpoints for inbound. Great default for one to a handful of .NET apps; less so for dozens of microservices.

**ECS Fargate / Container Apps**: you hand over a container image and CPU/memory; the platform schedules it on hidden infrastructure. Container Apps is Kubernetes + KEDA under the hood without exposing the API, so it scales on HTTP concurrency, queue length or cron, including **to zero**.

**Lambda / Functions**: the platform starts an execution environment per concurrent request, reuses it while warm and freezes it between calls. You pay per invocation and duration. Cold start = runtime init + your DI container + JIT — which is why **Native AOT** and trimming matter for .NET on Lambda.

```csharp
// Same Minimal API, hosted three ways

// 1) App Service / Container Apps / ECS: plain Kestrel in a container
var builder = WebApplication.CreateSlimBuilder(args);          // .NET 8+, AOT-friendly
builder.Services.AddHealthChecks();
var app = builder.Build();
app.MapGet("/orders/{id:int}", (int id) => Results.Ok(new { id }));
app.MapHealthChecks("/healthz");
app.Run();

// 2) AWS Lambda behind API Gateway: one extra line (Amazon.Lambda.AspNetCoreServer.Hosting)
builder.Services.AddAWSLambdaHosting(LambdaEventSource.HttpApi);

// 3) Container image, chiseled + non-root, built by the SDK — no Dockerfile needed
// dotnet publish -c Release /t:PublishContainer -p:ContainerBaseImage=mcr.microsoft.com/dotnet/aspnet:8.0-jammy-chiseled
```

Keeping the app **stateless, configured from environment, with health checks and OpenTelemetry** keeps the hosting choice reversible.

---

## 3. Decision checklist

1. **Execution model**: request/response under a few seconds → any; long-running or WebSockets/SignalR → not Lambda (or use API Gateway WebSockets / Azure SignalR Service); background processing → Container Apps Jobs / ECS tasks / Functions with queues.
2. **Traffic shape**: steady → always-on (App Service, Fargate); spiky or idle most of the day → scale-to-zero (Functions, Lambda, Container Apps).
3. **Latency SLO**: strict p99 → avoid cold starts (pre-provisioned concurrency, Premium/Flex plans ⚠️, min replicas ≥ 1).
4. **Number of services and team**: 1–5 services → PaaS; 10+ services with a platform team → Kubernetes may pay off.
5. **Networking & compliance**: private-only APIs, VNet injection, data residency, Windows auth/Kerberos → narrows options.
6. **Portability**: containers + OpenTelemetry keep you multi-cloud-capable; functions bind you to triggers/bindings of one cloud.
7. **Cost**: model it with real traffic — per-request pricing wins at low/spiky load, reserved/always-on compute wins at steady high load. (Prices change; use the calculators, don't memorize.)
8. **Existing estate**: where the data, identity (Entra ID vs IAM Identity Center) and the team's experience already are.

---

## Comparison table

| | App Service | Container Apps / ECS Fargate | AKS / EKS | Functions / Lambda | VMs |
|---|---|---|---|---|---|
| Unit of deploy | code or container | container | container + manifests | function / container | anything |
| Ops burden | low | low–medium | high (upgrades, add-ons, networking) | lowest | highest |
| Scale to zero | no | yes (Container Apps); ECS needs scheduling | with KEDA/Karpenter tuning | yes | no |
| Cold start | no (always on) | possible at zero | no | yes — mitigate with AOT / provisioned | no |
| Long-running / WebSockets | yes | yes | yes | limited (execution time limit) | yes |
| Portability | medium | high (containers) | high | low | high |
| Good for | most .NET web apps | microservices without K8s | large platforms, many teams | events, glue, spiky APIs | legacy, Windows, special OS needs |

---

## Pitfalls

> [!warning] Pitfall 1: Kubernetes by default
> AKS/EKS for three services means the team now owns cluster upgrades, ingress, cert management, network policies and node security. Choose it for a platform, not for an app.

> [!warning] Pitfall 2: Lambda with a fat DI container
> Reflection-heavy startup (big EF Core model, AutoMapper scanning) makes cold starts seconds long. Use Native AOT / `CreateSlimBuilder`, trim dependencies, or provisioned concurrency.

> [!warning] Pitfall 3: in-memory state on scale-out platforms
> In-memory sessions, `IMemoryCache` as source of truth, local files — break with multiple instances, scale-to-zero and deployment slots. Use Redis/HybridCache, blob storage, and Data Protection keys in shared storage.

> [!warning] Pitfall 4: ignoring outbound networking
> SNAT port exhaustion on App Service / NAT gateways when every request creates `new HttpClient()`. Use `IHttpClientFactory` and connection pooling.

> [!warning] Pitfall 5: comparing list prices instead of total cost
> Engineer time to run a cluster usually dominates compute cost at small scale.

---

## Likely follow-up questions

- [ ] **App Service vs Container Apps?** App Service for a few web apps with slots and simple ops; Container Apps for several containerized services, event-driven scaling (KEDA), scale-to-zero, Dapr.
- [ ] **When does Kubernetes make sense?** Many services and teams, a platform team, need for portability, custom operators/sidecars, or consolidation of a big estate.
- [ ] **How do you reduce .NET cold starts on Lambda?** Native AOT, `CreateSlimBuilder`, source-generated JSON, fewer dependencies, SnapStart for .NET ⚠️ verify availability, provisioned concurrency for strict SLOs.
- [ ] **Where does a .NET Framework app go?** Windows VMs or Windows containers (App Service Windows, ECS/AKS Windows nodes) while planning a migration to modern .NET.
- [ ] **How do you deploy without downtime?** App Service slots swap; Container Apps revisions with traffic splitting; ECS rolling/blue-green via CodeDeploy; K8s rolling updates + readiness probes.
- [ ] **How do you stay cloud-portable?** Containers, OpenTelemetry, config via environment, provider-agnostic libraries (`Microsoft.Extensions.*`, Aspire for local orchestration), IaC per cloud.
- [ ] **How do you pick between AWS and Azure for a .NET shop?** Usually not a technical question: existing contracts, identity (Entra ID), data location and team skills decide; both run ASP.NET Core well.

> [!note] .NET analogy in one sentence
> Choosing compute is like choosing between `BackgroundService`, `Task.Run` and a raw `Thread`: the higher abstraction does most of the work for you, and you only drop lower when you can name what it can't do.

## Related in the vault

- [[AWS для архитектора (SAA) — курс/04 — Compute — EC2, ECS, EKS, Lambda|AWS — compute]]
- [[AWS для архитектора (SAA) — курс/08 — Serverless .NET — Lambda, Native AOT, API Gateway|AWS — serverless .NET]]
- [[AWS для архитектора (SAA) — курс/12 — Стоимость и FinOps|AWS — cost and FinOps]]
- [[Azure для архитектора — курс/02 — App Service глубоко|Azure — App Service deep dive]]
- [[Azure для архитектора — курс/06 — Integration — Service Bus, Event Grid, Functions, Container Apps|Azure — Functions and Container Apps]]
- [[Azure для архитектора — курс/01 — Mapping AWS ↔ Azure для архитектора|AWS ↔ Azure mapping]]
- [[CI-CD, Platform Engineering и SRE — курс/04 — Progressive delivery — blue-green, canary, feature flags, slots|Progressive delivery]] · [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|SRE]]
- [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP (SNAT, IHttpClientFactory)]]
- Sibling: [[Monolith vs microservices vs modular monolith]], [[Multi-region and DR — RTO and RPO]]
