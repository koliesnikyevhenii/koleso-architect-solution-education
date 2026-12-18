[[04 — DNS Refresh|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Timeout Strategies]]

# Урок 5 — IHttpClientFactory глубоко

> [!summary] Коротко
> `IHttpClientFactory` (`Microsoft.Extensions.Http`) — это **менеджер handler'ов**: он строит цепочку `DelegatingHandler` по конфигурации клиента, держит её в кэше `HandlerLifetime` (2 мин), потом ротирует, а старые handler'ы закрывает, когда на них не осталось ссылок. Сам `HttpClient` из фабрики — одноразовый и дешёвый. Отсюда главные правила: **клиенты — transient, handler'ы — в фабрике, не захватывай типизированный клиент в singleton**.

## Цель

Знать все способы регистрации клиентов, жизненный цикл handler'ов, DI-скоупы внутри фабрики и типичные ловушки, чтобы уверенно разбирать любой «странный» `HttpClient` в проде.

## Термины

- **Named client** — `AddHttpClient("partner", ...)` → `factory.CreateClient("partner")`.
- **Typed client** — `AddHttpClient<PartnerClient>(...)`; класс получает `HttpClient` в конструкторе, регистрируется как **transient**.
- **Generated client** — интерфейс + генератор (Refit, Kiota, Apizr) поверх фабрики (урок 15).
- **`IHttpClientBuilder`** — fluent-конфигурация: `AddHttpMessageHandler`, `ConfigurePrimaryHttpMessageHandler`, `SetHandlerLifetime`, `AddResilienceHandler`, `AddStandardResilienceHandler`, `AddAsKeyed` (.NET 8+).
- **`ConfigureHttpClientDefaults`** — конфигурация для **всех** клиентов (.NET 8+).
- **Handler scope** — отдельный DI-скоуп, в котором создаются `DelegatingHandler`'ы; живёт столько же, сколько handler.
- **`IHttpMessageHandlerFactory`** — низкоуровневый API: получить только handler.

## Теория

### Как фабрика собирает клиента

```mermaid
flowchart TB
    subgraph Factory[IHttpClientFactory]
      direction TB
      CACHE["Active handler entry<br/>(per client name)<br/>живёт HandlerLifetime = 2 мин"]
      EXP["Expired handlers<br/>закрываются, когда GC<br/>соберёт все HttpClient"]
      CACHE -- ротация --> EXP
    end
    CC["CreateClient('partner')"] --> CACHE
    CACHE --> HCL["new HttpClient(handler, disposeHandler: false)"]
    subgraph Chain[Цепочка handler'ов клиента]
      L[LoggingScopeHttpMessageHandler] --> U[твои AddHttpMessageHandler]
      U --> R[ResilienceHandler]
      R --> L2[LoggingHttpMessageHandler]
      L2 --> P[Primary: SocketsHttpHandler]
    end
    CACHE --- Chain
```

- Цепочка строится **один раз на HandlerLifetime**, а не на каждый `CreateClient`.
- `HttpClient` создаётся с `disposeHandler: false` → его `Dispose` не трогает пул.
- Логирующие handler'ы фабрики (`System.Net.Http.HttpClient.{name}.LogicalHandler` снаружи и `.ClientHandler` внутри) — логируют весь логический запрос и каждую попытку.

### Порядок `AddHttpMessageHandler`

Первый добавленный — **самый внешний**. Resilience-handler, добавленный последним, будет ближе всего к primary.

### Скоупы: главная ловушка

`DelegatingHandler` создаётся в **собственном скоупе фабрики**, а не в скоупе HTTP-запроса ASP.NET Core. Значит:
- scoped-сервис (например, `IUserContext`), внедрённый в handler, — **не тот**, что в контроллере;
- чтобы получить данные текущего запроса — `IHttpContextAccessor` или `AddHeaderPropagation` (`Microsoft.AspNetCore.HeaderPropagation`);
- .NET 9 ⚠️ добавил опции для использования scope приложения — проверь актуальную документацию перед использованием.

### Typed client в singleton = замороженный handler

```csharp
// ❌ PartnerClient — transient, но захвачен singleton'ом навсегда
builder.Services.AddHttpClient<PartnerClient>(...);
builder.Services.AddSingleton<CatalogCache>(); // CatalogCache(PartnerClient partner)
```

Handler никогда не ротируется → DNS застревает (урок 4). Решения: внедрять в singleton `IHttpClientFactory` и создавать клиента на вызов; либо зарегистрировать keyed client (.NET 8+) как singleton **вместе** с `PooledConnectionLifetime` и бесконечным `HandlerLifetime` ⚠️.

### `ConfigureHttpClientDefaults`

```csharp
builder.Services.ConfigureHttpClientDefaults(http =>
{
    http.AddStandardResilienceHandler();          // всем клиентам
    http.ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
    {
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
    });
});
```

Так делает шаблон **.NET Aspire ServiceDefaults**. Конкретный клиент может это переопределить — например, `RemoveAllResilienceHandlers()` и свой pipeline (урок 13).

## Практика (C#)

Полная регистрация типизированного клиента:

```csharp
builder.Services.AddTransient<CorrelationIdHandler>();
builder.Services.AddHeaderPropagation(o => o.Headers.Add("traceparent"));

builder.Services
    .AddHttpClient<PartnerClient>(c =>
    {
        c.BaseAddress = new Uri(builder.Configuration["Partner:BaseUrl"]!);
        c.DefaultRequestHeaders.Accept.Add(new("application/json"));
        c.Timeout = Timeout.InfiniteTimeSpan;  // таймауты — в resilience (урок 6)
    })
    .AddHttpMessageHandler<CorrelationIdHandler>() // внешний
    .AddHeaderPropagation()
    .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
    {
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
        ConnectTimeout = TimeSpan.FromSeconds(3),
        UseCookies = false,
    })
    .SetHandlerLifetime(Timeout.InfiniteTimeSpan)  // ротацию делает пул
    .AddStandardResilienceHandler();               // урок 13

public sealed class PartnerClient(HttpClient http, ILogger<PartnerClient> log)
{
    public async Task<ItemDto?> GetItemAsync(int id, CancellationToken ct)
    {
        using var resp = await http.GetAsync($"items/{id}", ct);
        if (resp.StatusCode == HttpStatusCode.NotFound) return null;
        resp.EnsureSuccessStatusCode();
        return await resp.Content.ReadFromJsonAsync<ItemDto>(ct);
    }
}
```

Keyed clients (.NET 8+):

```csharp
builder.Services.AddHttpClient("partner", c => c.BaseAddress = new("https://partner.local"))
    .AddAsKeyed();

app.MapGet("/x", ([FromKeyedServices("partner")] HttpClient http) => http.GetStringAsync("ping"));
```

## Грабли

> [!warning] `BaseAddress` и слэши
> `BaseAddress = "https://host/api"` + `GetAsync("/items")` → `https://host/items`. Правило: BaseAddress **с** завершающим `/`, относительный путь **без** ведущего `/`.

> [!warning] Изменение `DefaultRequestHeaders` на лету
> Клиент из фабрики короткоживущий — но если ты держишь его и меняешь заголовки из разных потоков, это гонка. Per-request заголовки — в `HttpRequestMessage`.

> [!warning] `AddHttpClient<T>` дважды
> Повторная регистрация того же типизированного клиента под другим именем или в двух модулях — последняя `AddTransient` побеждает, конфигурации могут смешаться. Одна регистрация на тип.

> [!warning] Handler не должен быть singleton'ом
> `AddHttpMessageHandler<T>` требует transient-регистрации `T`: фабрика создаёт новый экземпляр на каждую сборку цепочки. Singleton-handler с `InnerHandler` упадёт при второй сборке.

## 💡 Lead-угол

Сделай **один модуль `AddPartnerClients(this IServiceCollection, IConfiguration)`** на сервис: все внешние зависимости, их BaseUrl, пул, resilience и auth — в одном месте, с тестом, что все клиенты резолвятся. На ревью это превращает «где у нас настроен таймаут для X?» в одну ссылку.

## Самопроверка

> [!question]- Почему `Dispose` клиента из фабрики не закрывает соединения?
> Фабрика создаёт `HttpClient` с `disposeHandler: false`; handler и пул принадлежат фабрике.

> [!question]- В каком скоупе создаётся `DelegatingHandler`?
> В отдельном скоупе фабрики, который живёт вместе с handler'ом — не в скоупе входящего HTTP-запроса.

> [!question]- Что происходит, если типизированный клиент внедрён в singleton?
> Он держит одну цепочку handler'ов навсегда — ротация не работает, DNS-изменения не подхватываются.

> [!question]- Какой handler будет внешним: первый или последний `AddHttpMessageHandler`?
> Первый добавленный.

## Задание

- [ ] Перевести ShopApi на типизированный `PartnerClient` с `ConfigurePrimaryHttpMessageHandler`.
- [ ] Включить `Logging:LogLevel:System.Net.Http.HttpClient = Information` и найти в логах LogicalHandler и ClientHandler.
- [ ] Воспроизвести баг «typed client в singleton» с экспериментом DNS из урока 4 и починить.
