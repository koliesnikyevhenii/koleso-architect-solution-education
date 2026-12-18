[[00 — Оглавление|Оглавление]] · Следующий: [[02 — Connection Pooling]]

# Урок 1 — Анатомия HTTP-вызова в .NET

> [!summary] Коротко
> `HttpClient` — это лишь фасад. Работу делает цепочка **`HttpMessageHandler`**: сначала твои `DelegatingHandler` (логирование, auth, resilience), в конце — **primary handler** `SocketsHttpHandler`, который держит **пул соединений** и говорит с сокетами. Почти все «загадочные» проблемы HTTP в .NET (исчерпание портов, устаревший DNS, зависания) живут в нижней части этой цепочки, а не в коде вызова.

## Цель

Нарисовать путь запроса от `await http.GetAsync(...)` до TCP-пакета и обратно и знать, где в нём каждая настройка и каждая стратегия.

## Термины

- **`HttpMessageInvoker` / `HttpClient`** — фасад; `HttpClient` добавляет `BaseAddress`, `DefaultRequestHeaders`, `Timeout`.
- **`HttpMessageHandler`** — абстракция «отправь запрос, верни ответ» (`SendAsync`).
- **`DelegatingHandler`** — handler с `InnerHandler`, звено цепочки (аналог middleware в ASP.NET Core, только для исходящих запросов).
- **Primary handler** — последний handler цепочки, реально отправляющий запрос. По умолчанию на .NET Core 2.1+ — `SocketsHttpHandler` (`HttpClientHandler` — обёртка над ним).
- **Origin / authority** — `scheme://host:port`; ключ пула соединений.
- **Connection pool** — набор соединений на один origin внутри одного `SocketsHttpHandler`.
- **HTTP/1.1, HTTP/2, HTTP/3** — один запрос на соединение за раз / multiplexing многих потоков по одному TCP / multiplexing поверх QUIC (UDP).

## Теория

### Цепочка

```mermaid
flowchart LR
    C["твой код<br/>await http.GetAsync()"] --> HC["HttpClient<br/>(Timeout, BaseAddress)"]
    HC --> D1["DelegatingHandler<br/>Logging"]
    D1 --> D2["DelegatingHandler<br/>Resilience (Polly)"]
    D2 --> D3["DelegatingHandler<br/>Auth / HeaderPropagation"]
    D3 --> SH["SocketsHttpHandler<br/>(primary)"]
    SH --> POOL["Connection pool<br/>per origin"]
    POOL --> DNS[(DNS)]
    POOL --> TCP["Socket → TCP → TLS"]
```

Ответ идёт обратно по той же цепочке. Поэтому **порядок handler'ов важен**: retry, стоящий снаружи логирования, залогирует одну попытку, а внутри — каждую.

### Что делает `SocketsHttpHandler` на один запрос

1. Находит пул для origin (`https://partner.local:443`).
2. Берёт **свободное живое соединение**. Если его нет и лимит `MaxConnectionsPerServer` не достигнут — открывает новое:
   DNS-резолв → TCP connect (`ConnectTimeout`) → TLS handshake → (ALPN выбирает HTTP/2).
3. Пишет запрос, читает заголовки ответа.
4. Отдаёт `HttpResponseMessage`. **Соединение возвращается в пул**, только когда тело дочитано или ответ disposed.

### Где живут ключевые настройки

| Настройка | Уровень | Урок |
|---|---|---|
| `Timeout` | `HttpClient` | 6 |
| Retry / CB / Hedging / Rate limiter | `DelegatingHandler` (Polly) | 7–13 |
| `PooledConnectionLifetime`, `PooledConnectionIdleTimeout` | `SocketsHttpHandler` | 2, 4 |
| `MaxConnectionsPerServer`, `EnableMultipleHttp2Connections` | `SocketsHttpHandler` | 2 |
| `ConnectTimeout` | `SocketsHttpHandler` | 6 |
| `HandlerLifetime` | `IHttpClientFactory` | 5 |

### HTTP/1.1 vs HTTP/2 для пула

- **HTTP/1.1**: одно соединение обслуживает один запрос за раз → под нагрузкой пул растёт до десятков соединений.
- **HTTP/2**: одно соединение несёт много параллельных stream'ов (лимит задаёт сервер, часто 100) → пул обычно из 1 соединения; при превышении лимита запросы **ждут в очереди**, если не включено `EnableMultipleHttp2Connections`.
- **HTTP/3**: QUIC/UDP, в .NET 8+ поддерживается при наличии `msquic` (на Windows 11 есть).

### `HttpClient` vs `HttpMessageHandler`: кто дорогой

Создать `HttpClient` — дёшево. **Дорог handler**: в нём пул, сокеты, TLS-сессии. Все проблемы уроков 3–4 — это проблемы **времени жизни handler'а**, а не клиента.

## Практика (C#)

Посмотреть цепочку своими глазами — handler, который пишет в консоль:

```csharp
sealed class TraceHandler(string name) : DelegatingHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(
        HttpRequestMessage request, CancellationToken ct)
    {
        Console.WriteLine($"→ {name} {request.Method} {request.RequestUri} (v{request.Version})");
        var sw = Stopwatch.StartNew();
        var response = await base.SendAsync(request, ct);
        Console.WriteLine($"← {name} {(int)response.StatusCode} v{response.Version} {sw.ElapsedMilliseconds} ms");
        return response;
    }
}

var primary = new SocketsHttpHandler
{
    PooledConnectionLifetime = TimeSpan.FromMinutes(2),
    ConnectTimeout = TimeSpan.FromSeconds(5),
};

var pipeline = new TraceHandler("outer") { InnerHandler = new TraceHandler("inner") { InnerHandler = primary } };
using var http = new HttpClient(pipeline) { BaseAddress = new Uri("https://localhost:7002") };

await http.GetAsync("/items/1");
```

Увидеть открытие соединений — подписка на события сети (EventSource `System.Net.Http`) или:

```powershell
dotnet-counters monitor -n ShopApi --counters System.Net.Http
# .NET 8+: метрики http.client.open_connections, http.client.connection.duration,
#          http.client.request.duration, http.client.request.time_in_queue
```

## Грабли

> [!warning] Ответ не disposed = соединение занято
> `var json = await (await http.GetAsync(url)).Content.ReadAsStringAsync()` — ок, тело дочитано. А `var r = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead)` без чтения тела и без `Dispose` держит соединение до GC. Под нагрузкой пул «пустеет» и запросы встают в очередь.

> [!warning] `HttpClientHandler` на .NET Framework ≠ на .NET Core
> На .NET Framework под капотом `HttpWebRequest` + `ServicePointManager` (лимит 2 соединения на хост по умолчанию в non-ASP.NET!). Советы этого курса — про .NET Core/5+. Legacy-код на Framework проверяй отдельно.

## 💡 Lead-угол

На code review первый вопрос к любому `HttpClient`: **«кто владеет handler'ом и сколько он живёт?»** Ответ должен быть одним из двух: «`IHttpClientFactory`» или «singleton с `SocketsHttpHandler` и `PooledConnectionLifetime`». Всё остальное — дефект.

## Самопроверка

> [!question]- Что дорого создавать — `HttpClient` или handler? Почему?
> Handler: он владеет пулом соединений, сокетами и TLS-сессиями. `HttpClient` — тонкая обёртка.

> [!question]- Когда соединение возвращается в пул?
> Когда тело ответа полностью прочитано или `HttpResponseMessage` disposed.

> [!question]- Чем пул под HTTP/2 отличается от HTTP/1.1?
> HTTP/2 мультиплексирует много запросов в одном соединении — пул обычно из одного соединения, лимит — число concurrent streams сервера. HTTP/1.1 — запрос на соединение за раз, пул растёт под нагрузкой.

> [!question]- Где в цепочке должен стоять retry относительно логирования, чтобы видеть каждую попытку?
> Снаружи: логирующий handler должен быть **внутри** (ближе к primary), тогда каждая попытка retry проходит через него.

## Задание

- [ ] Поднять лабораторию `HttpLab` (ShopApi + PartnerApi со «сломом по заказу»).
- [ ] Собрать цепочку из двух `TraceHandler` и увидеть порядок вызовов.
- [ ] Запустить `dotnet-counters` и посмотреть `http.client.open_connections` при 1 и при 50 параллельных запросах по HTTP/1.1 и HTTP/2.
