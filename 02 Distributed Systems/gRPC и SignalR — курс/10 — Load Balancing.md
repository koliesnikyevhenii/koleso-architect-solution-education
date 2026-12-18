[[09 — gRPC-Web|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Authentication, TLS и mTLS]]

# Урок 10 — Load Balancing

> [!summary] Коротко
> gRPC держит **одно долгое HTTP/2-соединение**, по которому мультиплексирует все вызовы. **L4-балансировщик** (TCP: k8s `ClusterIP`, AWS NLB) выбирает backend **один раз — при открытии соединения**, поэтому весь трафик клиента приклеивается к одному pod. Решения: **L7 proxy** (Envoy, Linkerd/Istio, YARP, ALB) балансирует каждый вызов; **client-side load balancing** в `Grpc.Net.Client` (resolver + `round_robin`) держит соединения ко всем адресам сам. Плюс встроенные **retry** и **hedging** политики.

## Цель

Понять, почему «gRPC не балансируется», выбрать между proxy и client-side LB, настроить `DnsResolverFactory` + `RoundRobinConfig`, retry/hedging через service config, и не устроить retry storm.

## Термины

- **L4 LB** — балансирует TCP-соединения; не видит HTTP/2 stream'ы.
- **L7 LB / proxy** — терминирует HTTP/2 и распределяет **запросы** (stream'ы) по backend'ам.
- **Client-side LB** — клиент сам знает список адресов и выбирает для каждого вызова.
- **Resolver** — источник адресов (`dns:///`, `static:///`, свой — Consul, k8s API).
- **LB policy** — `pick_first` (по умолчанию) или `round_robin`.
- **Subchannel** — соединение к одному адресу внутри `GrpcChannel`.
- **Service config** — `ServiceConfig` с `LoadBalancingConfigs` и `MethodConfigs` (retry/hedging).
- **Lookaside / xDS** — LB-решения от внешней control plane (Envoy xDS, proxyless gRPC в Istio/Traffic Director).

## Теория

### Проблема

```mermaid
flowchart LR
    C1[Dashboard pod 1] -->|1 TCP conn, 1000 RPS| SVC[k8s Service ClusterIP — L4]
    C2[Dashboard pod 2] -->|1 TCP conn, 1000 RPS| SVC
    SVC --> A1[Api pod A — 2000 RPS 🔥]
    SVC -.-> A2[Api pod B — 0 RPS]
    SVC -.-> A3[Api pod C — 0 RPS]
```

И даже после scale-out новые pod'ы простаивают: существующие соединения никуда не переезжают.

### Три решения

```mermaid
flowchart TB
    subgraph P[1. L7 proxy / service mesh]
      c1[client] --> e[Envoy / Linkerd sidecar / YARP] --> b1[pod A] & b2[pod B] & b3[pod C]
    end
    subgraph CS[2. Client-side LB]
      c2[client: resolver dns:/// + round_robin] --> d1[pod A] & d2[pod B] & d3[pod C]
    end
    subgraph X[3. Proxyless xDS]
      c3[client] -. конфиг .- cp[control plane xDS]
      c3 --> x1[pod A] & x2[pod B]
    end
```

| | L7 proxy / mesh | Client-side LB | xDS proxyless |
|---|---|---|---|
| Сложность для кода | 0 | Настройка канала | Библиотека xDS (в .NET ограничено) |
| Доп. хоп / latency | Да (sidecar) | Нет | Нет |
| Обнаружение адресов | Proxy | DNS (headless service) / свой resolver | Control plane |
| Health-aware | Да | Частично (по ошибкам соединения) | Да |
| Мультиязычность | Одинаково для всех | Каждый язык настраивает сам | — |
| Когда | Есть mesh / ingress, много языков | Мало хопов, нужна минимальная latency, нет mesh | Крупные платформы (GCP, Istio proxyless) |

## Практика

### Client-side LB в .NET

```csharp
builder.Services.AddSingleton<ResolverFactory>(
    _ => new DnsResolverFactory(refreshInterval: TimeSpan.FromSeconds(30))); // перечитывать DNS

builder.Services
    .AddGrpcClient<RobotService.RobotServiceClient>(o =>
        o.Address = new Uri("dns:///fleet-api-headless.fleet.svc.cluster.local:5000"))
    .ConfigureChannel(c =>
    {
        c.Credentials = ChannelCredentials.Insecure;   // h2c внутри кластера (или SecureSsl + https-схема ниже)
        c.ServiceConfig = new ServiceConfig
        {
            LoadBalancingConfigs = { new RoundRobinConfig() }
        };
    });
```

- Схема `dns:///` — resolver делает DNS-запрос и получает **все A-записи**; для этого в k8s нужен **headless Service** (`clusterIP: None`, урок 13).
- `RoundRobinConfig` — вызовы распределяются по subchannel'ам; без него `pick_first` = всё на первый адрес.
- `refreshInterval` — новые pod'ы подхватываются периодически; при ошибке соединения resolver тоже перечитывает адреса.
- `static:///` + `StaticResolverFactory` — фиксированный список (тесты, VM без DNS).

### Retry policy

```csharp
var retry = new MethodConfig
{
    Names = { MethodName.Default },                 // все методы канала
    RetryPolicy = new RetryPolicy
    {
        MaxAttempts = 3,                            // включая первую попытку
        InitialBackoff = TimeSpan.FromMilliseconds(200),
        MaxBackoff = TimeSpan.FromSeconds(2),
        BackoffMultiplier = 2,
        RetryableStatusCodes = { StatusCode.Unavailable }
    }
};
c.ServiceConfig = new ServiceConfig { LoadBalancingConfigs = { new RoundRobinConfig() }, MethodConfigs = { retry } };
c.MaxRetryAttempts = 5;           // верхний предел на канал
c.MaxRetryBufferSize = 16 * 1024 * 1024;
c.MaxRetryBufferPerCallSize = 1024 * 1024;
```

Правила встроенного retry:
- повторяет, только пока **ответ не начат** (ни заголовков, ни сообщений) — стримы после первого сообщения не ретраятся;
- все попытки — в пределах **одного deadline**;
- backoff с jitter встроен;
- server pushback: сервер может вернуть trailer `grpc-retry-pushback-ms` (или отказаться от ретраев отрицательным значением).

### Hedging — параллельные попытки

```csharp
var hedging = new MethodConfig
{
    Names = { new MethodName { Service = "fleet.v1.RobotService", Method = "GetRobot" } },
    HedgingPolicy = new HedgingPolicy
    {
        MaxAttempts = 2,
        HedgingDelay = TimeSpan.FromMilliseconds(150),   // ~p95 latency
        NonFatalStatusCodes = { StatusCode.Unavailable }
    }
};
```

Через 150 мс без ответа уходит вторая копия на (возможно) другой backend; побеждает первая. **Только для идемпотентных чтений.** Retry и hedging на одном методе одновременно не задаются. Подробнее о хеджинге и retry budget: [[Distributed Systems Resilience — курс/00 — Оглавление|Distributed Systems Resilience — курс]].

### L7 через YARP (если нужен свой gateway на .NET)

```json
"ReverseProxy": {
  "Routes": { "fleet": { "ClusterId": "fleet-api", "Match": { "Path": "/fleet.v1.RobotService/{**rest}" } } },
  "Clusters": {
    "fleet-api": {
      "LoadBalancingPolicy": "PowerOfTwoChoices",
      "HttpRequest": { "Version": "2", "VersionPolicy": "RequestVersionExact" },
      "Destinations": { "a": { "Address": "http://api-a:5000" }, "b": { "Address": "http://api-b:5000" } }
    }
  }
}
```

YARP балансирует **каждый запрос** (stream), а не соединение. Kestrel YARP-а должен слушать HTTP/2.

### Подстраховка для L4: ротация соединений

Если ни proxy, ни client-side LB нет: на сервере ограничить жизнь соединения, чтобы клиенты периодически переподключались и перераспределялись (в Kestrel нет прямого «max connection age» как в grpc-go; обходные пути — `GOAWAY` при деплое, `PooledConnectionLifetime` на клиенте):

```csharp
new SocketsHttpHandler { PooledConnectionLifetime = TimeSpan.FromMinutes(5) }
```

Это не балансировка, а «размазывание» — для стримов не помогает.

## Грабли

> [!warning] `dns:///` на обычный ClusterIP Service
> DNS вернёт один виртуальный IP → round robin «по одному адресу» = нет балансировки. Нужен headless Service.

> [!warning] Retry для неидемпотентных методов
> `MethodName.Default` + `Unavailable` ретраит и «создать миссию». `Unavailable` может прийти после того, как сервер всё сделал (обрыв на ответе). Retry policy — только на идемпотентные методы или с ключом идемпотентности.

> [!warning] Retry на каждом уровне
> Dashboard ×3 → Api ×3 → Maps ×3 = 27 вызовов на одну ошибку Maps. Retry на одном уровне (обычно ближе к краю) + retry budget.

> [!warning] Долгие стримы и балансировка
> Даже с L7 существующая подписка остаётся на своём pod. Новые pod'ы получают только новые стримы. Для равномерности — переподключение стримов (лимит длительности сессии + клиент переподключается).

> [!warning] Hedging для дорогих операций
> Удваивает нагрузку в худший момент (когда backend и так медленный). Ограничивать `MaxAttempts = 2` и задержкой ≈ p95.

> [!tip] .NET-аналогия
> Client-side LB ≈ `HttpClient` с собственным списком базовых адресов и round robin, встроенный в канал. Retry policy ≈ Polly retry внутри `HttpMessageHandler`, но знающий семантику gRPC (не ретраить начатый стрим).

## 💡 Архитектор-угол

- **Решение по LB — платформенное**, не на уровне сервиса. Есть mesh (Linkerd/Istio) → gRPC балансируется из коробки, код не трогаем. Нет mesh → client-side LB + headless Service — стандарт для .NET-сервисов.
- Retry/hedging через service config удобно, но прячет поведение в конфиге канала. Альтернатива — `Microsoft.Extensions.Http.Resilience` (Polly v8) на `AddGrpcClient(...).AddStandardResilienceHandler()` — единый стиль с REST; не включать оба механизма одновременно.
- Метрики: распределение RPS по pod'ам — первое, что смотреть после внедрения gRPC. Перекос 90/5/5 — признак L4.

## Самопроверка

> [!question]- Почему после scale-out с 1 до 3 pod новые pod'ы не получают трафик?
> Клиенты уже держат HTTP/2-соединения к первому pod; L4 балансирует только новые соединения, а их не открывают.

> [!question]- Что нужно для client-side LB в Kubernetes?
> Headless Service (все pod IP в DNS), адрес `dns:///…`, `RoundRobinConfig`, периодический refresh resolver'а.

> [!question]- Ретраится ли server stream, оборвавшийся после 10 сообщений?
> Нет — встроенный retry работает только до получения первого ответа. Восстановление — на приложении.

> [!question]- Когда hedging лучше retry?
> Для идемпотентных чтений с «хвостом» latency (p99 ≫ p50): не ждём таймаута, а параллельно спрашиваем другой backend после ~p95.

## Задание

- [ ] Поднять 3 экземпляра `Fleet.Api` (разные порты) и клиент со `static:///` + `RoundRobinConfig`; по trailer `x-served-by` убедиться в распределении.
- [ ] То же без `RoundRobinConfig` — увидеть `pick_first`.
- [ ] Включить retry на `GetRobot` для `Unavailable`, убить один экземпляр под нагрузкой — ошибок у клиента быть не должно.
- [ ] Hedging для `GetRobot` с искусственной задержкой на одном экземпляре — сравнить p99.
