[[01 — Protocol Buffers и бинарная сериализация|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Unary RPC]]

# Урок 2 — HTTP/2 и multiplexing

> [!summary] Коротко
> gRPC — это **соглашение поверх HTTP/2**: каждый вызов = один HTTP/2 **stream**, метод = путь `/fleet.v1.RobotService/GetRobot`, тело = последовательность protobuf-сообщений с 5-байтным префиксом, а результат (`grpc-status`) приходит в **trailers**. HTTP/2 даёт **multiplexing** — сотни параллельных вызовов по одному TCP-соединению, — и именно это ломает классическую L4-балансировку (урок 10).

## Цель

Понимать, что происходит на проводе при gRPC-вызове, какие лимиты HTTP/2 влияют на .NET-клиент и сервер (streams per connection, flow control, keepalive), и уметь настроить Kestrel и `SocketsHttpHandler` под gRPC.

## Термины

- **Connection** — одно TCP(+TLS)-соединение.
- **Stream** — логический двунаправленный канал внутри connection с ID (нечётные — от клиента). Один gRPC-вызов = один stream.
- **Frame** — единица передачи: `HEADERS`, `DATA`, `SETTINGS`, `PING`, `RST_STREAM`, `GOAWAY`, `WINDOW_UPDATE`…
- **Multiplexing** — фреймы разных stream'ов перемешиваются в одном соединении.
- **HPACK** — сжатие заголовков (повторяющиеся `:path`, `content-type` → индексы в таблице).
- **Flow control** — окна приёма на уровне stream и connection; получатель шлёт `WINDOW_UPDATE`.
- **`SETTINGS_MAX_CONCURRENT_STREAMS`** — сколько активных stream'ов сервер разрешает на одном соединении (Kestrel по умолчанию 100).
- **Trailers** — заголовки **после** тела; там `grpc-status`, `grpc-message`.
- **ALPN** — согласование протокола в TLS handshake (`h2`); **h2c** — HTTP/2 без TLS («prior knowledge»).
- **`GOAWAY`** — «новых stream'ов на это соединение не открывай» (graceful shutdown).

## Теория

### HTTP/1.1 vs HTTP/2

| | HTTP/1.1 | HTTP/2 |
|---|---|---|
| Формат | Текст | Бинарные фреймы |
| Параллелизм | 1 запрос на соединение за раз (pipelining мёртв) → пулы по 6+ соединений | Много stream'ов в одном соединении |
| Заголовки | Каждый раз целиком | HPACK |
| Server push / trailers | Trailers почти никто не поддерживает | Trailers — штатно (gRPC без них не работает) |
| Head-of-line blocking | На уровне HTTP | Убран на HTTP-уровне, остался на TCP (потеря пакета тормозит все stream'ы) |

HTTP/3 (QUIC, UDP) убирает и TCP HOL; в .NET gRPC поверх HTTP/3 поддерживается, но в продакшене внутри кластеров пока почти везде HTTP/2.

### Анатомия unary-вызова

```mermaid
sequenceDiagram
    participant C as Client (stream 5)
    participant S as Server
    C->>S: HEADERS :method POST, :path /fleet.v1.RobotService/GetRobot,<br/>content-type application/grpc, te trailers, grpc-timeout 2S
    C->>S: DATA [0][00 00 00 04][0A 02 72 37]  END_STREAM
    S->>C: HEADERS :status 200, content-type application/grpc
    S->>C: DATA [0][len][Robot bytes]
    S->>C: HEADERS (trailers) grpc-status 0  END_STREAM
```

**Length-Prefixed Message**: `1 байт` флаг сжатия + `4 байта` длина (big-endian) + protobuf. Поэтому в одном stream можно слать много сообщений — это и есть streaming (уроки 4–6).

> [!note] HTTP-статус почти всегда 200
> Ошибка бизнеса (`NotFound`) — это `:status 200` + trailer `grpc-status: 5`. Не-200 HTTP означает, что сломалось что-то до gRPC (прокси, 404 маршрута, 503 балансировщика) — клиент превратит это в `Unavailable`/`Internal`/`Unimplemented`.

### Multiplexing и его цена

```mermaid
flowchart LR
    subgraph TCP[Одно TCP-соединение]
      S1[stream 1: GetRobot]
      S3[stream 3: WatchTelemetry — живёт часами]
      S5[stream 5: GetRobot]
      S7[stream 7: Teleop]
    end
    C[GrpcChannel] --> TCP --> P[Pod A]
```

- ➕ Нет handshake на каждый вызов, меньше сокетов, меньше latency.
- ➖ L4-балансировщик (k8s `ClusterIP`, AWS NLB) распределяет **соединения**, а не вызовы → весь трафик клиента уходит на один pod (урок 10).
- ➖ Лимит **100 stream'ов** на соединение: если 100 долгих стримов открыты, 101-й вызов **ждёт в очереди** клиента. Лечение — `EnableMultipleHttp2Connections = true`.
- ➖ Flow control: медленный читатель стрима не даёт отправителю слать дальше — это **backpressure** (хорошо), но маленькие окна на high-latency линках режут throughput.

### Keepalive

Долгий стрим без трафика рвут NAT/балансировщики (idle timeout 60–350 с). HTTP/2 `PING`-фреймы держат соединение и быстро обнаруживают «мёртвый» peer.

## Практика

### Kestrel: эндпоинты под gRPC

```csharp
builder.WebHost.ConfigureKestrel(k =>
{
    // TLS + ALPN: HTTP/1.1 и HTTP/2 на одном порту (браузеры, REST, gRPC)
    k.ListenAnyIP(5001, o => { o.UseHttps(); o.Protocols = HttpProtocols.Http1AndHttp2; });

    // h2c внутри кластера: без TLS HTTP/2 возможен ТОЛЬКО если порт = Http2-only
    k.ListenAnyIP(5000, o => o.Protocols = HttpProtocols.Http2);

    k.Limits.Http2.MaxStreamsPerConnection = 100;              // дефолт
    k.Limits.Http2.InitialConnectionWindowSize = 1024 * 1024;  // окна flow control
    k.Limits.Http2.InitialStreamWindowSize = 768 * 1024;
    k.Limits.Http2.KeepAlivePingDelay = TimeSpan.FromSeconds(30);
    k.Limits.Http2.KeepAlivePingTimeout = TimeSpan.FromSeconds(20);
});
```

То же через `appsettings.json`: `"Kestrel": { "EndpointDefaults": { "Protocols": "Http2" } }`.

### Клиент: `SocketsHttpHandler` под gRPC

```csharp
var handler = new SocketsHttpHandler
{
    EnableMultipleHttp2Connections = true,            // > 100 одновременных вызовов
    PooledConnectionIdleTimeout = Timeout.InfiniteTimeSpan,
    KeepAlivePingDelay = TimeSpan.FromSeconds(60),
    KeepAlivePingTimeout = TimeSpan.FromSeconds(30),
    KeepAlivePingPolicy = HttpKeepAlivePingPolicy.WithActiveRequests
};

using var channel = GrpcChannel.ForAddress("https://fleet-api:5001", new GrpcChannelOptions
{
    HttpHandler = handler
});
```

> [!tip] Channel — singleton
> `GrpcChannel` держит соединения и дорог в создании; создавать на каждый вызов = то же, что `new HttpClient()` на каждый запрос. Клиенты-стабы (`RobotServiceClient`) — дешёвые, их можно создавать сколько угодно. В DI это решает `AddGrpcClient` (урок 3).

### Посмотреть фреймы

```bash
# grpcurl покажет заголовки и trailers
grpcurl -v -plaintext -d '{"robotId":"r7"}' localhost:5000 fleet.v1.RobotService/GetRobot

# Kestrel: логи фреймов
# appsettings.Development.json → "Microsoft.AspNetCore.Server.Kestrel.Http2": "Trace"
```

Wireshark умеет декодировать HTTP/2 и даже gRPC/protobuf, если дать ему `.proto` и (для TLS) `SSLKEYLOGFILE`.

## Грабли

> [!warning] «HTTP_1_1_REQUIRED» / вызов висит / `Protocol error`
> Клиент идёт h2c на порт, где Kestrel ждёт `Http1AndHttp2` без TLS. Без TLS нет ALPN → Kestrel выбирает HTTP/1.1. Нужен отдельный Http2-only порт.

> [!warning] 101-й стрим «зависает»
> Не баг сервера — очередь на клиенте из-за `MaxConcurrentStreams`. Включить `EnableMultipleHttp2Connections` или ограничить число долгих стримов.

> [!warning] Прокси без поддержки trailers / HTTP/2 до бэкенда
> Старые L7-прокси терминируют HTTP/2 и идут в бэкенд по HTTP/1.1 → gRPC ломается. Проверять: nginx `grpc_pass`, Envoy, YARP (HTTP/2 к destination), ALB с target group protocol version `gRPC`.

> [!warning] Стрим рвётся через N минут тишины
> Idle timeout балансировщика/NAT. Keepalive pings с обеих сторон или heartbeat-сообщения внутри стрима (как `Heartbeat` в Fleet).

> [!tip] .NET-аналогия
> HTTP/2 connection ≈ пул из одного соединения в `SocketsHttpHandler`, в котором каждый `SendAsync` — отдельный stream. Flow control ≈ bounded `Channel<T>`: писатель ждёт, пока читатель освободит место.

## 💡 Архитектор-угол

- gRPC требует **сквозного HTTP/2** через всю инфраструктуру: CDN, WAF, API Gateway, ingress, sidecar. Проверка инфраструктуры — первый пункт ADR про внедрение gRPC.
- Мультиплексирование меняет модель ёмкости: считать надо не «соединения», а «одновременные stream'ы на соединение × соединения».
- HTTP/3 стоит рассматривать для мобильных клиентов в плохих сетях (gRPC-Web/Connect), не для east-west внутри дата-центра.

## Самопроверка

> [!question]- Почему `grpc-status` в trailers, а не в первом HEADERS?
> Ответ стримящего метода известен только в конце: сервер мог отправить 1000 сообщений и затем упасть. Статус нельзя знать заранее — поэтому он идёт после тела.

> [!question]- Что значат 5 байт перед каждым protobuf-сообщением в DATA?
> 1 байт — флаг сжатия, 4 байта — длина сообщения. Позволяют разрезать поток DATA на отдельные сообщения (фреймы HTTP/2 и границы сообщений не совпадают).

> [!question]- Клиент держит 120 подписок `WatchTelemetry` через один канал. Что увидит 101-я?
> Будет ждать свободный stream (лимит 100 на соединение), пока не включить `EnableMultipleHttp2Connections`.

> [!question]- Почему HTTP/2 без TLS работает в кластере, но не «из коробки» на порту с HTTP/1.1?
> Без TLS нет ALPN, протокол не согласовать; клиент использует «prior knowledge» h2c, сервер должен слушать порт строго как Http2.

## Задание

- [ ] Поднять пустой ASP.NET Core с двумя эндпоинтами: `5001` (TLS, Http1AndHttp2) и `5000` (h2c).
- [ ] `curl --http2-prior-knowledge -v http://localhost:5000/` и `curl --http2 -v https://localhost:5001/ -k` — сравнить, что согласовалось.
- [ ] Включить Trace-логи Kestrel HTTP/2 и найти в них `HEADERS`, `DATA`, `WINDOW_UPDATE` после урока 3.
