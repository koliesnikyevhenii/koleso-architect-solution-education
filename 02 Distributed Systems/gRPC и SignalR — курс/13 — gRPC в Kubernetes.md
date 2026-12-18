[[12 — Версионирование контрактов|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — SignalR — Hubs, transports и протокол]]

# Урок 13 — gRPC в Kubernetes

> [!summary] Коротко
> В Kubernetes gRPC требует четырёх решений: **балансировка** (headless Service + client-side LB или service mesh — обычный `ClusterIP` не балансирует HTTP/2), **вход снаружи** (Gateway API `GRPCRoute` / ingress с `backend-protocol: GRPC`), **health probes** (нативные `grpc`-пробы по `grpc.health.v1`), **graceful shutdown** долгих стримов (preStop, `ApplicationStopping`, `terminationGracePeriodSeconds`). Плюс observability: метрики и трейсы по методам.

## Цель

Развернуть `Fleet.Api` и `Fleet.Dashboard` в кластер (kind/k3d локально): manifests для Service/Deployment с gRPC-пробами, headless Service для client-side LB, внешний доступ через Gateway API, корректное завершение стримов при rolling update.

## Термины

- **ClusterIP Service** — виртуальный IP, kube-proxy балансирует **соединения** (L4).
- **Headless Service** (`clusterIP: None`) — DNS отдаёт IP всех ready pod'ов.
- **`grpc` probe** — нативная liveness/readiness/startup проба kubelet через `grpc.health.v1.Health/Check` (stable с k8s 1.27).
- **Gateway API** — преемник Ingress: `Gateway`, `HTTPRoute`, **`GRPCRoute`** (GA с v1.1).
- **`appProtocol`** — подсказка протокола порта (`kubernetes.io/h2c`, `grpc`) для mesh/gateway.
- **preStop hook** — команда/задержка перед SIGTERM.
- **`terminationGracePeriodSeconds`** — сколько ждать после SIGTERM до SIGKILL (дефолт 30).
- **Service mesh** — Linkerd/Istio: sidecar или ambient, L7-балансировка gRPC, mTLS, ретраи, метрики.

## Теория

```mermaid
flowchart LR
    U[Оператор / партнёр] --> GW[Gateway: GRPCRoute + HTTPRoute, TLS]
    GW --> DSVC[Service fleet-dashboard]
    GW --> ASVC[Service fleet-api — для внешнего gRPC]
    DSVC --> D1[dashboard pod] & D2[dashboard pod]
    D1 & D2 -->|dns:/// + round_robin| HL[headless fleet-api-headless]
    HL --> A1[api pod] & A2[api pod] & A3[api pod]
    KL[kubelet] -. grpc probe :5000 .-> A1
```

### Балансировка: выбор

| Вариант | Что настроить | Комментарий |
|---|---|---|
| Mesh (Linkerd/Istio) | Включить injection / ambient | gRPC балансируется по запросам автоматически, плюс mTLS и метрики. Лучший вариант, если mesh уже есть |
| Client-side LB | Headless Service + `dns:///` + `RoundRobinConfig` (урок 10) | Без mesh, минимум хопов. DNS TTL/refresh задерживают появление новых pod'ов |
| Обычный ClusterIP | — | Трафик клиента прилипает к одному pod. Годится, только если клиентов много и они равномерны |

### Graceful shutdown

```mermaid
sequenceDiagram
    participant K as Kubernetes
    participant P as api pod
    participant C as Клиенты
    K->>P: pod Terminating: убран из Endpoints (асинхронно!)
    K->>P: preStop: sleep 5s (ждём, пока клиенты/прокси узнают)
    K->>P: SIGTERM
    P->>P: ApplicationStopping → health NOT_SERVING, завершаем стримы
    P->>C: GOAWAY + trailers Unavailable на стримах
    C->>C: переподключение к другим pod
    P->>P: Kestrel ждёт активные unary до ShutdownTimeout
    K->>P: SIGKILL после terminationGracePeriodSeconds
```

Без этого при каждом деплое клиенты получают пачку `Unavailable`, а бессрочные стримы задерживают остановку на весь grace period.

## Практика

### Kestrel в контейнере

```csharp
builder.WebHost.ConfigureKestrel(k =>
{
    k.ListenAnyIP(5000, o => o.Protocols = HttpProtocols.Http2);   // gRPC h2c + probes
    k.ListenAnyIP(8080, o => o.Protocols = HttpProtocols.Http1);   // /metrics, /healthz для HTTP
});
builder.Services.Configure<HostOptions>(o => o.ShutdownTimeout = TimeSpan.FromSeconds(25));
builder.Services.AddGrpcHealthChecks()
    .AddCheck<DbHealthCheck>("db", tags: ["ready"]);
```

```csharp
app.MapGrpcHealthChecksService();

// При остановке — завершить бессрочные стримы, чтобы клиенты сразу переподключились
var lifetime = app.Services.GetRequiredService<IHostApplicationLifetime>();
lifetime.ApplicationStopping.Register(() => app.Services.GetRequiredService<TelemetryHub>().CompleteAll());
```

`TelemetryHub.CompleteAll()` закрывает каналы подписчиков → методы `WatchTelemetry` выходят → клиенты получают завершение стрима и переподключаются (урок 4).

### Deployment + Services

```yaml
apiVersion: apps/v1
kind: Deployment
metadata: { name: fleet-api, namespace: fleet }
spec:
  replicas: 3
  selector: { matchLabels: { app: fleet-api } }
  template:
    metadata: { labels: { app: fleet-api } }
    spec:
      terminationGracePeriodSeconds: 40
      containers:
        - name: api
          image: registry.local/fleet-api:1.4.0
          ports:
            - { name: grpc, containerPort: 5000 }
            - { name: http, containerPort: 8080 }
          readinessProbe:
            grpc: { port: 5000 }          # grpc.health.v1, service "" = общий статус
            periodSeconds: 5
          livenessProbe:
            grpc: { port: 5000 }
            periodSeconds: 10
            failureThreshold: 3
          lifecycle:
            preStop:
              sleep: { seconds: 5 }       # нативный sleep (k8s 1.30+); иначе exec: ["sleep","5"]
          resources:
            requests: { cpu: 200m, memory: 256Mi }
---
apiVersion: v1
kind: Service
metadata: { name: fleet-api, namespace: fleet }
spec:
  selector: { app: fleet-api }
  ports: [{ name: grpc, port: 5000, targetPort: grpc, appProtocol: kubernetes.io/h2c }]
---
apiVersion: v1
kind: Service
metadata: { name: fleet-api-headless, namespace: fleet }
spec:
  clusterIP: None                       # DNS → IP всех ready pod
  selector: { app: fleet-api }
  ports: [{ name: grpc, port: 5000, targetPort: grpc, appProtocol: kubernetes.io/h2c }]
```

Клиент в `fleet-dashboard`: `dns:///fleet-api-headless.fleet.svc.cluster.local:5000` + `RoundRobinConfig` + `DnsResolverFactory(refreshInterval: 15s)`.

> [!note] Health и distroless-образы
> Нативная `grpc`-проба kubelet избавляет от `grpc_health_probe` бинарника в образе. Проба вызывает `Check` с `service: ""` — общий статус; per-service статусы можно отдавать для конкретных сервисов.

### Внешний вход: Gateway API

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: GRPCRoute
metadata: { name: fleet-api, namespace: fleet }
spec:
  parentRefs: [{ name: public-gw, namespace: infra }]
  hostnames: ["grpc.fleet.example.com"]
  rules:
    - matches:
        - method: { service: fleet.v1.RobotService }
      backendRefs: [{ name: fleet-api, port: 5000 }]
```

Gateway (Envoy Gateway, Istio, Cilium, NGINX Gateway Fabric…) терминирует TLS с ALPN `h2` и балансирует **каждый вызов** по pod'ам.

> [!warning] ingress-nginx
> Классический путь — Ingress с аннотацией `nginx.ingress.kubernetes.io/backend-protocol: "GRPC"`. Проект ingress-nginx объявлен к выводу из поддержки (retirement в 2026) — для новых кластеров выбирайте Gateway API. Перепроверь статус перед решением.

### Мониторинг

- Метрики ASP.NET Core / gRPC через OpenTelemetry → Prometheus: длительность по `rpc.method`, коды `rpc.grpc.status_code`, активные стримы (свой gauge).
- Алерты: доля `Unavailable`/`DeadlineExceeded`, перекос RPS между pod'ами (признак L4), рост активных стримов.
- Linkerd/Istio дают golden metrics по gRPC без кода.

### Локальный стенд

```bash
kind create cluster --name fleet
kubectl create ns fleet
docker build -t registry.local/fleet-api:dev ./Fleet.Api && kind load docker-image registry.local/fleet-api:dev --name fleet
kubectl apply -f k8s/
kubectl -n fleet port-forward svc/fleet-api 5000:5000
grpcurl -plaintext localhost:5000 grpc.health.v1.Health/Check
```

`kubectl port-forward` идёт в **один** pod — для проверки балансировки используйте клиент внутри кластера.

## Грабли

> [!warning] Rolling update рвёт стримы с ошибками
> Нет preStop/`ApplicationStopping`-логики → клиенты видят обрыв посреди стрима. Сервер должен сам завершить стримы и клиенты — переподключиться.

> [!warning] Readiness = liveness
> Проверка БД в liveness → БД моргнула → kubelet перезапускает все pod'ы. Liveness — «процесс жив», readiness — «готов принимать трафик» (с зависимостями).

> [!warning] HPA по CPU при долгих стримах
> Новые pod'ы не получают существующие стримы → нагрузка не перераспределяется. Ограничивать длительность стримов или масштабировать по метрике активных стримов.

> [!warning] Порт Http1AndHttp2 без TLS
> Probes и клиенты по h2c не договорятся (урок 2). Отдельный Http2-порт.

> [!warning] DNS-кеш клиента
> `DnsResolverFactory` без `refreshInterval` узнаёт о новых pod'ах только при ошибках. Задайте refresh.

> [!tip] .NET-аналогия
> `grpc.health.v1` ≈ `MapHealthChecks("/healthz")`, только по gRPC-протоколу; `ApplicationStopping` ≈ `CancellationToken` всего приложения, на который надо подписать долгие операции.

## 💡 Архитектор-угол

- Внедрение gRPC в k8s — повод решить вопрос **mesh**: он закрывает балансировку, mTLS (урок 11), ретраи и метрики одной платформенной сущностью.
- Внешний gRPC наружу кластера — через Gateway API; для партнёров — JSON transcoding на том же сервисе (урок 9).
- Стандарт «gRPC-ready» для сервиса: Http2-порт, `grpc.health.v1`, graceful shutdown стримов, OTel, deadline-интерсептор, headless Service. Оформить чек-листом/Helm-чартом.

## Самопроверка

> [!question]- Зачем два Service — обычный и headless?
> Обычный — для Gateway/внешнего входа и клиентов без client-side LB; headless — чтобы DNS отдавал все pod IP для `dns:///` + round robin.

> [!question]- Что делает preStop sleep и почему он нужен даже с graceful shutdown в приложении?
> Удаление pod из Endpoints распространяется асинхронно; задержка даёт клиентам/прокси перестать слать новые вызовы до того, как приложение начнёт останавливаться.

> [!question]- Чем нативная `grpc`-проба лучше exec `grpc_health_probe`?
> Не нужен бинарник в образе (distroless), меньше накладных расходов; использует стандартный `grpc.health.v1`.

> [!question]- Почему HPA может не помочь сервису с долгими стримами?
> Новые pod'ы получают только новые стримы; старые остаются на перегруженных pod'ах.

## Задание

- [ ] Собрать образы `Fleet.Api`/`Fleet.Dashboard`, развернуть в kind с манифестами выше.
- [ ] Проверить распределение вызовов по pod'ам с обычным Service и с headless + round robin.
- [ ] `kubectl rollout restart deploy/fleet-api` под нагрузкой — добиться отсутствия ошибок у unary-клиентов и быстрого переподключения стримов.
- [ ] (Опционально) Поставить Linkerd и сравнить без client-side LB.
