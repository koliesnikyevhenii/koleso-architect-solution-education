[[02 — Connection Pooling|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — DNS Refresh]]

# Урок 3 — Socket Exhaustion

> [!summary] Коротко
> Каждое исходящее TCP-соединение занимает **локальный эфемерный порт**. После закрытия порт ещё ~2–4 минуты висит в **`TIME_WAIT`**. Если создавать `HttpClient` (а значит, новый handler и новый пул) на каждый запрос, порты кончаются быстрее, чем освобождаются → `SocketException: Only one usage of each socket address…` / «An operation on a socket could not be performed because the system lacked sufficient buffer space». В облаке то же самое случается ещё раньше на уровне **SNAT**.

## Цель

Понимать механику исчерпания портов, уметь его воспроизвести, диагностировать и исключить архитектурно.

## Термины

- **Ephemeral port** — локальный порт, который ОС выдаёт исходящему соединению. Windows: 49152–65535 (≈16 тыс.).
- **4-tuple** — `(local IP, local port, remote IP, remote port)`; уникальность соединения.
- **`TIME_WAIT`** — состояние сокета у стороны, **первой закрывшей** соединение; на Windows по умолчанию 240 с ⚠️ (`TcpTimedWaitDelay`).
- **SNAT port exhaustion** — исчерпание портов на исходящем NAT облака: Azure App Service / Azure LB выдают инстансу ограниченное число SNAT-портов (порядка 128 на инстанс на один destination ⚠️).
- **Socket exhaustion** — общее название проблемы «новые исходящие соединения не открываются».

## Теория

### Почему `using var client = new HttpClient()` — антипаттерн

```csharp
// ❌ классика из старых туториалов
public async Task<string> Get(string url)
{
    using var client = new HttpClient();     // новый handler + новый пул
    return await client.GetStringAsync(url); // новое TCP+TLS соединение
}                                            // Dispose → закрытие → TIME_WAIT 2–4 мин
```

```mermaid
xychart-beta
    title "Сокеты в TIME_WAIT при 100 RPS (иллюстрация)"
    x-axis "минуты" [0, 1, 2, 3, 4, 5]
    y-axis "сокеты" 0 --> 25000
    line "new HttpClient на запрос" [0, 6000, 12000, 18000, 24000, 24000]
    line "общий клиент с пулом" [0, 10, 10, 10, 10, 10]
```

100 RPS × 240 с = 24 000 сокетов в `TIME_WAIT` — больше, чем 16 тыс. эфемерных портов. Сервис падает **под нагрузкой**, а в dev всё работает.

Двойной вред: кроме портов, каждый запрос платит полный **TCP + TLS handshake** — латентность растёт, CPU тоже.

### SNAT в облаке

Даже правильный клиент может упереться в SNAT, если:
- соединения не переиспользуются (короткий `PooledConnectionLifetime`, `Connection: close` от сервера);
- много разных клиентов к одному destination;
- соединения висят (нет таймаутов) и не отдают порт.

Лечится: переиспользованием (пул), **VNet integration + NAT Gateway** (64k портов на IP), Private Endpoints для Azure-сервисов. Диагностика в Azure App Service: *Diagnose and solve problems → SNAT Port Exhaustion*.

### Обратная ошибка: «один `HttpClient` навсегда»

Решает исчерпание, но создаёт проблему DNS ([[04 — DNS Refresh|урок 4]]). Правильные варианты: `IHttpClientFactory` или singleton с `PooledConnectionLifetime`.

| Подход | Порты | DNS | Вердикт |
|---|---|---|---|
| `new HttpClient()` на запрос | ❌ исчерпание | ✅ | ❌ |
| static `HttpClient` без настроек | ✅ | ❌ устаревает | ❌ |
| static + `SocketsHttpHandler { PooledConnectionLifetime }` | ✅ | ✅ | ✅ |
| `IHttpClientFactory` | ✅ | ✅ (ротация handler'а) | ✅ (DI-приложения) |

## Практика (C#)

Воспроизвести:

```csharp
// PartnerApi слушает на :7002. Плохой эндпойнт в ShopApi:
app.MapGet("/bad/{id}", async (int id) =>
{
    using var client = new HttpClient();
    return await client.GetStringAsync($"http://localhost:7002/items/{id}");
});
```

```powershell
bombardier -c 200 -d 120s http://localhost:7001/bad/1
# в соседнем окне:
(netstat -ano | Select-String "TIME_WAIT").Count
Get-NetTCPConnection -State TimeWait | Measure-Object
Get-NetTCPSetting -SettingName Internet | Select DynamicPortRangeStartPort, DynamicPortRangeNumberOfPorts
```

Исправление — типизированный клиент из фабрики:

```csharp
builder.Services.AddHttpClient<PartnerClient>(c => c.BaseAddress = new("http://localhost:7002"));

app.MapGet("/good/{id}", (int id, PartnerClient partner, CancellationToken ct) => partner.GetItem(id, ct));

public sealed class PartnerClient(HttpClient http)
{
    public Task<string> GetItem(int id, CancellationToken ct) => http.GetStringAsync($"/items/{id}", ct);
}
```

## Грабли

> [!warning] «Dispose правильный, значит всё ок»
> `using` на `HttpClient` — именно то, что вызывает проблему, если клиент владеет handler'ом. С фабрикой `Dispose` клиента безопасен — handler живёт в фабрике.

> [!warning] Скрытое создание клиентов
> SDK, которые внутри делают `new HttpClient()` на вызов (старые версии некоторых SDK, самописные обёртки в `Helpers/`). Ищи `new HttpClient(` по solution — это первая проверка при инциденте.

> [!warning] Сервер с `Connection: close`
> Если партнёр закрывает соединение после каждого ответа, пул не помогает. Узнай `TIME_WAIT` на чьей стороне (у закрывающего) и договорись о keep-alive.

## 💡 Lead-угол

Добавь в проект **Roslyn-анализатор / архитектурный тест** (NetArchTest или простой grep в CI), запрещающий `new HttpClient(` вне composition root. Это класс багов, который проявляется только на проде под нагрузкой — его дешевле запретить, чем ловить.

## Самопроверка

> [!question]- Почему `new HttpClient()` на запрос работает в dev и падает на проде?
> В dev мало запросов: порты в `TIME_WAIT` успевают освободиться. Под нагрузкой (RPS × время TIME_WAIT) превышает число эфемерных портов.

> [!question]- У какой стороны соединения появляется `TIME_WAIT`?
> У той, что первой закрыла соединение (active close).

> [!question]- Почему «static `HttpClient`» — не полное решение?
> Он не видит изменения DNS: соединения живут бесконечно (урок 4). Нужен `PooledConnectionLifetime` или фабрика.

> [!question]- Что такое SNAT exhaustion и чем лечится помимо пула?
> Исчерпание исходящих портов на NAT облака. NAT Gateway, Private Endpoints, меньше новых соединений.

## Задание

- [ ] Воспроизвести исчерпание `/bad` эндпойнтом, зафиксировать число `TIME_WAIT` и ошибку.
- [ ] Переписать на типизированный клиент, повторить нагрузку, сравнить latency p50/p99.
- [ ] Поискать `new HttpClient(` в рабочих solution'ах и записать находки.
