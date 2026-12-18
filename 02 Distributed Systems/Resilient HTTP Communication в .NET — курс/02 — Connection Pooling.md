[[01 — Анатомия HTTP-вызова в .NET|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Socket Exhaustion]]

# Урок 2 — Connection Pooling

> [!summary] Коротко
> Открыть HTTPS-соединение — это DNS + TCP handshake + TLS handshake: десятки–сотни миллисекунд и заметный CPU. **Пул соединений** в `SocketsHttpHandler` переиспользует их между запросами. Твоя задача — задать пулу **время жизни**, **таймаут простоя** и **лимит размера**, и не мешать ему (не плодить handler'ы, вовремя освобождать ответы).

## Цель

Понимать, как живёт соединение в пуле, какие ручки есть у `SocketsHttpHandler`, и уметь по метрикам понять, что пул — узкое место.

## Термины

- **Pool per origin** — у каждого handler'а свой набор пулов, по одному на `scheme+host+port` (+ прокси).
- **`PooledConnectionLifetime`** — сколько соединение может прожить с момента создания (по умолчанию — бесконечно).
- **`PooledConnectionIdleTimeout`** — сколько свободное соединение лежит в пуле до закрытия (по умолчанию 1 мин ⚠️).
- **`MaxConnectionsPerServer`** — лимит соединений на origin (по умолчанию `int.MaxValue`).
- **`EnableMultipleHttp2Connections`** — разрешить больше одного HTTP/2-соединения, когда исчерпаны stream'ы.
- **`ConnectTimeout`** — лимит на установку соединения (по умолчанию бесконечно → упирается в `HttpClient.Timeout`).
- **Keep-alive** — HTTP/1.1 держит соединение открытым после ответа; без него пула нет.
- **Time in queue** — сколько запрос ждал свободного соединения.

## Теория

### Жизненный цикл соединения

```mermaid
stateDiagram-v2
    [*] --> Connecting: нет свободного + лимит не достигнут
    Connecting --> Busy: DNS + TCP + TLS ok
    Connecting --> [*]: ConnectTimeout / ошибка
    Busy --> Idle: ответ дочитан / disposed
    Idle --> Busy: новый запрос к тому же origin
    Idle --> [*]: PooledConnectionIdleTimeout
    Idle --> [*]: PooledConnectionLifetime истёк
    Busy --> [*]: сервер закрыл / Connection: close / ошибка
```

Важно: `PooledConnectionLifetime` **не рвёт** активный запрос — соединение просто не берут повторно после истечения срока.

### Ручки и рекомендуемые значения

| Свойство | Default | Типичное значение | Зачем |
|---|---|---|---|
| `PooledConnectionLifetime` | ∞ | 2–15 мин | DNS refresh, балансировка ([[04 — DNS Refresh\|урок 4]]) |
| `PooledConnectionIdleTimeout` | 1 мин ⚠️ | 30 с–2 мин | меньше, чем idle-timeout сервера / LB |
| `MaxConnectionsPerServer` | ∞ | 20–200 для HTTP/1.1 | bulkhead, защита партнёра |
| `ConnectTimeout` | ∞ | 2–5 с | быстрый отказ на недоступном хосте |
| `EnableMultipleHttp2Connections` | false | true для gRPC/высокой нагрузки | не стоять в очереди за stream'ами |
| `KeepAlivePingDelay` / `KeepAlivePingTimeout` | выкл. | 30–60 с | HTTP/2 ping для долгих соединений через NAT |

### Почему idle timeout клиента должен быть меньше, чем у сервера

Сервер (Kestrel, IIS, nginx, Azure LB ~4 мин) тоже закрывает простаивающие соединения. Если сервер закрыл соединение, а клиент ещё считает его живым — следующий запрос получит `IOException: connection reset` / «The response ended prematurely». .NET частично лечит это (повтор на новом соединении, если запрос точно не был отправлен), но правило простое: **клиент закрывает раньше сервера**.

### Пул и нагрузка (HTTP/1.1)

По закону Литтла: `соединений ≈ RPS × latency`. 500 RPS × 200 мс = ~100 одновременных соединений. Если `MaxConnectionsPerServer = 50` — половина запросов **ждёт в очереди** (растёт `http.client.request.time_in_queue`). Это не баг, а bulkhead — но осознанный.

### Пул и HTTP/2

Одно соединение, лимит concurrent streams от сервера (часто 100). 101-й параллельный запрос ждёт, если `EnableMultipleHttp2Connections = false`. Для gRPC-клиентов под нагрузкой — включай.

## Практика (C#)

Singleton-клиент без фабрики (консольные утилиты, библиотеки):

```csharp
public static class PartnerHttp
{
    public static readonly HttpClient Client = new(new SocketsHttpHandler
    {
        PooledConnectionLifetime    = TimeSpan.FromMinutes(5),
        PooledConnectionIdleTimeout = TimeSpan.FromSeconds(60),
        MaxConnectionsPerServer     = 100,
        ConnectTimeout              = TimeSpan.FromSeconds(3),
        EnableMultipleHttp2Connections = true,
        AutomaticDecompression      = DecompressionMethods.All,
    })
    {
        BaseAddress = new Uri("https://partner.local"),
        Timeout = Timeout.InfiniteTimeSpan, // таймауты делаем через Polly / CancellationToken (урок 6)
    };
}
```

С фабрикой (основной вариант, урок 5):

```csharp
builder.Services.AddHttpClient<PartnerClient>(c => c.BaseAddress = new("https://partner.local"))
    .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
    {
        PooledConnectionLifetime = TimeSpan.FromMinutes(5),
        MaxConnectionsPerServer = 100,
        ConnectTimeout = TimeSpan.FromSeconds(3),
    })
    .SetHandlerLifetime(Timeout.InfiniteTimeSpan); // ротацию делает PooledConnectionLifetime
```

Стриминг без удержания соединения:

```csharp
using var response = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct);
response.EnsureSuccessStatusCode();
await using var stream = await response.Content.ReadAsStreamAsync(ct);
await foreach (var item in JsonSerializer.DeserializeAsyncEnumerable<Item>(stream, cancellationToken: ct))
    Process(item);
// using → соединение вернётся в пул даже при исключении
```

## Грабли

> [!warning] `MaxConnectionsPerServer` слишком мал — скрытая очередь
> Запросы «медленные», а партнёр отвечает быстро. Причина — ожидание соединения. Смотри `http.client.request.time_in_queue`.

> [!warning] Один `SocketsHttpHandler` на разные настройки
> Сертификаты клиента, прокси, cookies — настройки handler'а, а не запроса. Разные требования = разные клиенты.

> [!warning] Cookies в пуле фабрики
> У handler'ов из `IHttpClientFactory` общий `CookieContainer` на время жизни handler'а — cookies одного пользователя могут «протечь» к другому. Для серверных клиентов: `UseCookies = false` и явные заголовки.

## 💡 Lead-угол

`MaxConnectionsPerServer` — это **bulkhead на транспорте**: он защищает и партнёра (не больше N одновременных запросов), и тебя (медленный партнёр не займёт тысячи сокетов). Фиксируй его в стандарте сервиса вместе с SLA партнёра. Ссылка на концепцию: [[microservices architecture/Distributed Systems Resilience — курс/07 — Bulkhead Isolation и Load Shedding|Bulkhead]].

## Самопроверка

> [!question]- Рвёт ли `PooledConnectionLifetime` активный запрос?
> Нет. Истёкшее соединение просто не берётся для следующего запроса и закрывается.

> [!question]- Почему idle timeout клиента должен быть меньше серверного/LB?
> Иначе клиент попытается отправить запрос в соединение, которое сервер уже закрыл, и получит reset / premature end.

> [!question]- 300 RPS, средняя латентность 400 мс, HTTP/1.1. Сколько соединений нужно?
> ≈ 300 × 0.4 = 120 одновременных.

> [!question]- Зачем `EnableMultipleHttp2Connections`?
> Чтобы при исчерпании concurrent streams сервера открывалось ещё одно HTTP/2-соединение, а не копилась очередь.

## Задание

- [ ] В лаборатории поставить `MaxConnectionsPerServer = 5`, дать 100 параллельных запросов к `?delayMs=500`, посмотреть `time_in_queue`.
- [ ] Сделать запрос с `ResponseHeadersRead` без `Dispose` в цикле — увидеть рост очереди; исправить `using`.
- [ ] Выписать idle-timeout своего ingress/LB в текущем проекте и сравнить с настройкой клиента.
