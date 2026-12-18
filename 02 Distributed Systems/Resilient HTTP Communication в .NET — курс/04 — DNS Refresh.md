[[03 — Socket Exhaustion|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — IHttpClientFactory глубоко]]

# Урок 4 — DNS Refresh

> [!summary] Коротко
> `HttpClient` **резолвит DNS только при открытии нового соединения** и **не учитывает TTL** DNS-записи. Если соединение живёт вечно (singleton без настроек), клиент продолжит ходить на старый IP после blue/green-переключения, failover'а или масштабирования. Лечение — ограничить жизнь соединения: `PooledConnectionLifetime` или ротация handler'а в `IHttpClientFactory`.

## Цель

Понимать, когда и почему .NET «не видит» смену DNS, воспроизвести это, и выбрать правильное время жизни соединения.

## Термины

- **TTL** — сколько DNS-ответ можно кэшировать. .NET его **игнорирует** на уровне пула.
- **OS DNS cache** — на Windows служба DNS Client кэширует ответы с учётом TTL (`ipconfig /displaydns`, `/flushdns`).
- **Blue/green, slot swap** — переключение трафика сменой DNS / CNAME (Azure App Service slots, Traffic Manager, Front Door origins).
- **Sticky connection** — долгоживущее соединение «прилипло» к одному backend'у за балансировщиком.
- **`HandlerLifetime`** — время жизни handler'а в `IHttpClientFactory` (по умолчанию **2 минуты**).

## Теория

### Сценарий поломки

```mermaid
sequenceDiagram
    participant App as ShopApi (singleton HttpClient)
    participant DNS
    participant Blue as Blue 10.0.0.1
    participant Green as Green 10.0.0.2
    App->>DNS: partner.local?
    DNS-->>App: 10.0.0.1 (TTL 60s)
    App->>Blue: соединение #1 (keep-alive)
    Note over DNS: деплой: partner.local → 10.0.0.2
    App->>Blue: запросы идут по соединению #1 часами
    Note over Blue: blue выключают
    App--xBlue: connection reset / timeout
    App->>DNS: новое соединение → 10.0.0.2
    App->>Green: только теперь
```

Даже без выключения blue: **неравномерная балансировка**. Все инстансы клиента, открывшие соединения до масштабирования, продолжают долбить старые backend'ы, а новые простаивают. Особенно заметно с HTTP/2 (одно соединение на всё).

### Что говорит Microsoft (HttpClient guidelines)

- «HttpClient only resolves DNS entries when a connection is created» и не отслеживает TTL.
- Рекомендация: `PooledConnectionLifetime` — значение «основано на том, как часто меняется DNS»; в примерах 2 и 15 минут.
- Альтернатива — `IHttpClientFactory`, который пересоздаёт primary handler раз в `HandlerLifetime` (2 мин по умолчанию).

### Выбор `PooledConnectionLifetime`

| Ситуация | Значение |
|---|---|
| Внутренний сервис за k8s Service (ClusterIP, kube-proxy) | 1–5 мин (DNS стабилен, но нужна перебалансировка по pod'ам) |
| Blue/green / slot swap / Traffic Manager | ≤ TTL записи, обычно 1–2 мин |
| Внешний SaaS за CDN | 5–15 мин |
| Очень высокий RPS к одному хосту | не меньше 1 мин — каждое новое соединение = handshake |

Компромисс: короче — свежее DNS и ровнее балансировка, но больше handshake'ов (и SNAT-портов).

### Два механизма — выбери один

- **Singleton + `PooledConnectionLifetime`** — ротация соединений внутри одного handler'а, плавная.
- **Фабрика + `HandlerLifetime`** — ротация целых handler'ов; старый handler закрывается, когда на него не останется ссылок.
- **С фабрикой можно** выставить `PooledConnectionLifetime` и `SetHandlerLifetime(Timeout.InfiniteTimeSpan)` — так советует Microsoft для приложений, где фабрика используется ради DI, а ротацию делает пул.

## Практика (C#)

Воспроизведение на одной машине:

1. В `C:\Windows\System32\drivers\etc\hosts`: `127.0.0.1 partner.local`.
2. Запустить два PartnerApi: `--urls http://127.0.0.1:7002` (отвечает `"blue"`) и `--urls http://127.0.0.2:7002` (отвечает `"green"`).
3. Клиент:

```csharp
var naive  = new HttpClient();  // без настроек
var proper = new HttpClient(new SocketsHttpHandler { PooledConnectionLifetime = TimeSpan.FromSeconds(30) });

while (true)
{
    var a = await naive.GetStringAsync("http://partner.local:7002/whoami");
    var b = await proper.GetStringAsync("http://partner.local:7002/whoami");
    Console.WriteLine($"{DateTime.Now:T} naive={a} proper={b}");
    await Task.Delay(1000);
}
```

4. Поменять в `hosts` на `127.0.0.2`, выполнить `ipconfig /flushdns`. `proper` переключится в течение ~30 с, `naive` — останется на blue, пока соединение не закроется (или пока не убьёшь blue).

## Грабли

> [!warning] `ServicePointManager.DnsRefreshTimeout` не работает в .NET Core
> Это настройка .NET Framework. В .NET Core/5+ `ServicePointManager` практически не влияет на `HttpClient`.

> [!warning] Короткий `HandlerLifetime` + захваченный `HttpClient`
> Если типизированный клиент попал в singleton (урок 5), он держит **один** handler навсегда — ротация фабрики не работает, DNS снова застревает.

> [!warning] OS-кэш тоже есть
> Новое соединение спрашивает DNS через ОС, а ОС может вернуть закэшированный ответ до истечения TTL. Это нормально — именно TTL и задаёт «окно» переключения.

## 💡 Lead-угол

Время жизни соединения — это часть **контракта деплоя**: если DevOps делает blue/green с TTL 60 с и выключает старый слот через 5 минут, у всех клиентов `PooledConnectionLifetime` должен быть < 5 мин. Запиши это в runbook деплоя и в стандарт HTTP-клиентов.

## Самопроверка

> [!question]- Когда `HttpClient` делает DNS-запрос?
> Только при открытии нового соединения. TTL записи не учитывается.

> [!question]- Чем проблема DNS вредит даже без выключения старого backend'а?
> Неравномерной балансировкой: долгие соединения липнут к старым инстансам, новые инстансы недогружены.

> [!question]- Какой default `HandlerLifetime` у `IHttpClientFactory`?
> 2 минуты.

> [!question]- Почему нельзя ставить `PooledConnectionLifetime = 1 с`?
> Почти каждый запрос будет открывать новое соединение: handshake, CPU, рост TIME_WAIT и SNAT-портов — обратно к уроку 3.

## Задание

- [ ] Провести эксперимент blue/green через `hosts`, записать время переключения для 10 с, 30 с, 2 мин.
- [ ] Выяснить TTL DNS-записей партнёров и сценарий деплоя в текущем проекте; подобрать значение.
- [ ] Повторить эксперимент с HTTP/2 и убедиться, что эффект сильнее (одно соединение).
