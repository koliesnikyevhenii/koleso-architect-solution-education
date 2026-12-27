[[04 — DNS Refresh|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Timeout Strategies]]

# Урок 5 — IHttpClientFactory глубоко

> [!summary] Коротко
> В уроках 2–4 мы разобрали, что внутри `HttpClient` живёт **пул соединений**, что пересоздавать его на каждый запрос нельзя (сокеты кончаются), а держать вечно тоже нельзя (DNS не обновляется). `IHttpClientFactory` (пакет `Microsoft.Extensions.Http`) — стандартный ответ .NET на эти две проблемы сразу.
>
> Фабрика — это **менеджер handler'ов**. Handler — объект, который реально отправляет запрос и держит соединения. Фабрика собирает для каждого клиента цепочку handler'ов по твоей конфигурации, держит её в кэше 2 минуты (`HandlerLifetime`), потом заменяет на новую, а старую закрывает, когда на неё больше никто не ссылается.
>
> Сам `HttpClient`, который отдаёт фабрика, — дешёвая одноразовая обёртка. Создавай его сколько угодно: соединения при этом не открываются и не закрываются.
>
> Из этого вытекают три правила урока: **клиенты короткоживущие (transient), соединения и handler'ы живут в фабрике, и нельзя «замораживать» клиента внутри singleton'а**. Плюс одна неочевидная ловушка: handler'ы создаются **не в скоупе входящего HTTP-запроса**, поэтому scoped-сервисы в них — не те, что ты ожидаешь.

## Цель

После урока ты сможешь:

1. Объяснить, что именно создаёт и кэширует `IHttpClientFactory`, а что — нет, и почему `Dispose` клиента из фабрики безопасен.
2. Выбрать способ регистрации: named, typed, keyed или generated client — и объяснить выбор.
3. Собрать цепочку `DelegatingHandler`'ов в нужном порядке и предсказать, какой handler сработает один раз на логический вызов, а какой — на каждую попытку.
4. Не попасть в две главные ловушки: «typed client в singleton» и «scoped-сервис в handler'е».
5. Настроить общие правила для всех клиентов через `ConfigureHttpClientDefaults` и переопределить их для одного клиента.
6. Найти в логах, сколько попыток сделал один логический запрос.

## Где мы в курсе и зачем этот урок

Что у нас уже есть:

- **Урок 1** разобрал путь запроса: `HttpClient` → цепочка handler'ов → `SocketsHttpHandler` → сокет. Handler — это и есть то место, где живут соединения.
- **Урок 2** показал **пул соединений**: открыть TCP+TLS дорого, поэтому соединения переиспользуются.
- **Урок 3** — история релиза, где ShopApi создавал `new HttpClient()` на каждый запрос к поставщику и получил тысячи сокетов в `TIME_WAIT` и `SocketException`.
- **Урок 4** — обратная история: singleton-клиент жил вечно, поставщик переехал на новый IP, а ShopApi ещё час ходил на старый. Лечение — ограничить жизнь соединения (`PooledConnectionLifetime`) или ротировать handler.

Оба урока подводили к одному: **нужен кто-то, кто управляет жизнью handler'ов**, чтобы соединения переиспользовались, но не жили вечно. В .NET этот «кто-то» — `IHttpClientFactory`.

После урока 4 команда Shop перевела интеграцию с поставщиком на фабрику и выдохнула. А через неделю всплыли три новые проблемы:

1. Фоновый `CatalogCache`, который раз в 30 секунд обновляет цены, **снова** ходит на старый IP поставщика после его переезда — хотя «у нас же фабрика».
2. В запросах к поставщику заголовок `X-Correlation-Id` то пустой, то чужой, и связать наш лог с логом поставщика невозможно.
3. На ревью простой вопрос «где настроен таймаут для поставщика?» превратился в получасовой поиск по трём файлам.

Этот урок объясняет, откуда берутся все три, и как устроить регистрацию клиентов так, чтобы их не было.

| Результат урока | Где используется |
|---|---|
| Типизированный `PartnerClient` с настроенным primary handler'ом | Все следующие уроки: на него вешаются таймауты (6), retry (7), breaker (9), hedging (10), rate limiter (11) |
| Понимание порядка `AddHttpMessageHandler` | Урок 12: порядок стратегий Polly; урок 13: где стоит resilience handler в цепочке |
| Один модуль `AddPartnerClients(...)` | Урок 13: standard handler и конфигурация из `appsettings`; урок 16: итоговый проект |
| Логи `LogicalHandler` / `ClientHandler` | Урок 14: наблюдаемость — считать попытки на логический вызов |
| `ConfigureHttpClientDefaults` | Урок 13: как это делает Aspire ServiceDefaults и как переопределить для одного клиента |

## Термины

- **Handler** (`HttpMessageHandler`) — объект, который на самом деле отправляет запрос. Самый нижний, **primary handler**, — это `SocketsHttpHandler`: в нём пул соединений к `partner.local`. Над ним могут стоять **`DelegatingHandler`'ы** — «прослойки», каждая из которых что-то делает с запросом и передаёт его дальше: добавляет заголовок, пишет лог, повторяет при ошибке.
- **Цепочка handler'ов** — стопка прослоек над primary handler'ом. В Shop для поставщика: «добавить correlation id» → «повторять при ошибках» → `SocketsHttpHandler`.
- **`IHttpClientFactory`** — сервис из DI, который по имени клиента выдаёт `HttpClient` с уже собранной и закэшированной цепочкой handler'ов.
- **`HandlerLifetime`** — сколько фабрика держит одну собранную цепочку, прежде чем собрать новую. По умолчанию **2 минуты**. Это и есть механизм, который в уроке 4 спасал от «застрявшего DNS».
- **Named client** — клиент, зарегистрированный под строковым именем: `AddHttpClient("partner", ...)`, а получаемый так: `factory.CreateClient("partner")`. Просто, но имя — строка, и опечатку компилятор не поймает.
- **Typed client** — класс, который получает настроенный `HttpClient` в конструкторе: `AddHttpClient<PartnerClient>(...)`. В Shop это `PartnerClient` с методами `GetItemAsync`, `PostOrderAsync`. Регистрируется в DI как **transient** — это важно для ловушки ниже.
- **Keyed client** — клиент, который можно внедрить по ключу через `[FromKeyedServices("partner")] HttpClient http`. Удобно в Minimal API ⚠️ (см. версию ниже).
- **Generated client** — интерфейс, по которому генератор (Refit, Kiota, Apizr) строит реализацию поверх фабрики. Подробно — урок 15.
- **`IHttpClientBuilder`** — то, что возвращает `AddHttpClient(...)`: fluent-API для настройки клиента. Основные методы: `AddHttpMessageHandler` (добавить прослойку), `ConfigurePrimaryHttpMessageHandler` (настроить `SocketsHttpHandler`), `SetHandlerLifetime`, `AddResilienceHandler`, `AddStandardResilienceHandler`, `AddAsKeyed`.
- **`ConfigureHttpClientDefaults`** — настройки, которые применяются ко **всем** клиентам приложения (.NET 8+). Например: «всем клиентам — standard resilience handler».
- **Handler scope** — отдельный DI-скоуп, в котором фабрика создаёт `DelegatingHandler`'ы. Живёт столько же, сколько цепочка (2 минуты), и **не совпадает** со скоупом входящего HTTP-запроса. Отсюда проблема №2 из истории.
- **`IHttpMessageHandlerFactory`** — низкоуровневый API фабрики: выдать только цепочку handler'ов, без `HttpClient`. Нужен редко, например чтобы отдать handler в чужую библиотеку.

## Теория

### 1. Аналогия: диспетчерская таксопарка

В уроке 2 пул соединений сравнивался со стоянкой такси: машины (соединения) ждут пассажиров (запросы), и не надо каждый раз покупать новую машину. Продолжим.

- **Primary handler с пулом** — это **машины таксопарка**. Дорогие, их переиспользуют.
- **`IHttpClientFactory`** — **диспетчерская**. Она знает, какие машины и с какими правилами обслуживают каждый маршрут («к поставщику», «к платёжке»). Раз в 2 минуты она выводит текущий комплект машин маршрута из смены и выдаёт новый. Старые машины не бросают пассажиров посреди дороги: они довозят тех, кто уже едет, и только потом уходят в гараж.
- **`HttpClient` из фабрики** — **талон на поездку**. Его выдают за секунду, он ничего не стоит, и выбросить его после поездки — нормально. Выбрасывая талон, ты не сжигаешь машину.

Теперь три проблемы из истории звучат так:

1. **Typed client в singleton** — кто-то взял один талон и ездит по нему годами. Диспетчерская давно поменяла машины на маршруте, а этот пассажир всё ещё сидит в старой — и едет по старому адресу поставщика.
2. **Scoped-сервис в handler'е** — водителю выдали инструкцию «передавай привет от пассажира» в начале смены. Смена длится 2 минуты, пассажиров за это время десятки, а привет водитель передаёт от того, кто сел первым.
3. **Настройки в трёх файлах** — правила маршрута записаны на трёх разных досках в разных комнатах.

### 2. Как фабрика собирает клиента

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

Пройдём по схеме на примере ShopApi, который просит клиента для поставщика:

1. Код вызывает `CreateClient("partner")` (или DI создаёт `PartnerClient` — внутри то же самое).
2. Фабрика смотрит в кэш: есть ли **активная** цепочка для имени `partner`, собранная меньше 2 минут назад? Если да — берёт её. Если нет — собирает новую по конфигурации: создаёт `SocketsHttpHandler`, оборачивает его твоими прослойками и своими логирующими.
3. Создаётся **новый** `HttpClient(handler, disposeHandler: false)`. Это быстро: никаких сокетов.
4. Через 2 минуты цепочка помечается **просроченной**. Новые `CreateClient` получат уже новую цепочку. Старая продолжит обслуживать тех, кто её держит, и будет закрыта, когда сборщик мусора убедится, что на неё не осталось ссылок.

Что из этого следует:

- **Цепочка строится один раз на `HandlerLifetime`**, а не на каждый `CreateClient`. Поэтому создавать клиента на каждый запрос — дёшево.
- **`disposeHandler: false`** — главная деталь. Когда ты пишешь `using var client = factory.CreateClient("partner")`, `Dispose` клиента не трогает handler и пул. Именно поэтому фабрика не воспроизводит катастрофу урока 3.
- **Ротация раз в 2 минуты** означает, что каждые 2 минуты появляется новый `SocketsHttpHandler`, который откроет **новые** соединения и, значит, заново спросит DNS. Это лечит урок 4 — если ротации ничто не мешает.
- **Логирующие handler'ы фабрики** стоят с двух сторон твоей цепочки. Внешний (`System.Net.Http.HttpClient.{name}.LogicalHandler`) видит **весь логический запрос** — один раз, сколько бы ни было повторов. Внутренний (`...{name}.ClientHandler`) видит **каждую попытку**. Сравнив их в логах, видно, сколько попыток стоил один вызов (задание 2).

### 3. Порядок `AddHttpMessageHandler`: кто внешний

Правило одно: **первый добавленный handler — самый внешний**. Запрос проходит прослойки сверху вниз, ответ — снизу вверх.

На примере Shop:

```text
.AddHttpMessageHandler<CorrelationIdHandler>()   ← 1-й: самый внешний
.AddStandardResilienceHandler()                  ← 2-й: ближе к сокету
```

Что это значит на практике? Resilience handler повторяет запрос, **вызывая заново всё, что ниже него**. `CorrelationIdHandler` стоит выше — он сработает **один раз** на логический вызов, и все три попытки уйдут к поставщику с **одинаковым** `X-Correlation-Id`. Это то, что нужно: поставщик увидит три попытки одной операции.

Поменяй порядок — и `CorrelationIdHandler` окажется под retry: он будет вызываться на каждую попытку. Если он генерирует новый id, каждая попытка будет выглядеть как отдельная операция, и при разборе инцидента вместе с поставщиком склеить их не получится.

> [!tip] Как запомнить
> Всё, что должно быть **одинаковым для всех попыток** (correlation id, idempotency key из урока 8, аутентификация с кэшем токена), — **над** resilience handler'ом. Всё, что должно **видеть каждую попытку** (логирование попыток, метрики попыток), — **под** ним.

### 4. Скоупы: главная ловушка (проблема №2 из истории)

В ASP.NET Core у каждого входящего запроса свой DI-скоуп. Scoped-сервис вроде `IUserContext` («кто сейчас вызвал Shop») живёт ровно один входящий запрос.

Но `DelegatingHandler` создаётся фабрикой **в её собственном скоупе**, который живёт столько же, сколько цепочка, — 2 минуты. Он ничего не знает о входящих запросах.

Вот как в Shop появился «чужой» correlation id:

```csharp
// ❌ handler получает scoped-сервис через конструктор
public sealed class CorrelationIdHandler(IRequestContext ctx) : DelegatingHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken ct)
    {
        req.Headers.Add("X-Correlation-Id", ctx.CorrelationId); // ctx — из скоупа фабрики, не из запроса
        return base.SendAsync(req, ct);
    }
}
```

`IRequestContext` в этом handler'е — экземпляр из скоупа **фабрики**. Его никто не заполнял (пустой заголовок), или он остался от того, что туда однажды положили (чужой заголовок). И так 2 минуты, до следующей ротации.

Как правильно:

- **`IHttpContextAccessor`** — он смотрит на текущий запрос через `AsyncLocal`, поэтому в handler'е видит именно тот входящий запрос, в рамках которого идёт вызов. Внедрять его в handler можно: он сам singleton.
- **`AddHeaderPropagation`** (пакет `Microsoft.AspNetCore.HeaderPropagation`) — готовый механизм «возьми заголовок из входящего запроса и положи в исходящий». Для `traceparent` и correlation id — самый простой вариант.
- В .NET 9 ⚠️ появились опции, позволяющие использовать скоуп приложения для handler'ов. Перед использованием проверь актуальную документацию: поведение и имена настроек менялись.

Правильная версия handler'а:

```csharp
public sealed class CorrelationIdHandler(IHttpContextAccessor accessor) : DelegatingHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken ct)
    {
        var id = accessor.HttpContext?.TraceIdentifier ?? Guid.NewGuid().ToString("N"); // фоновый вызов — свой id
        req.Headers.TryAddWithoutValidation("X-Correlation-Id", id);
        return base.SendAsync(req, ct);
    }
}
```

**Что заметить:** `HttpContext` может быть `null` — например, когда вызов идёт из фонового `CatalogCache`. Handler должен это переживать, а не падать с `NullReferenceException`.

### 5. Typed client в singleton = замороженный handler (проблема №1 из истории)

```csharp
// ❌ PartnerClient — transient, но захвачен singleton'ом навсегда
builder.Services.AddHttpClient<PartnerClient>(...);
builder.Services.AddSingleton<CatalogCache>(); // CatalogCache(PartnerClient partner)
```

Разберём, что тут произошло:

1. `PartnerClient` зарегистрирован как transient: каждый раз, когда его просят, фабрика создаёт новый `HttpClient` с **текущей** цепочкой handler'ов.
2. `CatalogCache` — singleton. DI создаёт его **один раз** при старте и внедряет в конструктор `PartnerClient`.
3. Этот единственный `PartnerClient` держит единственный `HttpClient`, а тот — цепочку, собранную при старте приложения.
4. Фабрика через 2 минуты честно собирает новую цепочку — но `CatalogCache` её никогда не попросит. Старая цепочка жива, пока жив singleton, то есть всегда.
5. Старая цепочка = старый `SocketsHttpHandler` = старые соединения = старый IP поставщика. Мы вернулись в урок 4, хотя «у нас же фабрика».

Такая ошибка называется **captive dependency** (захваченная зависимость): сервис с коротким временем жизни захвачен сервисом с длинным. DI в .NET проверяет это только для scoped-внутри-singleton (и только при `ValidateScopes`), а transient-внутри-singleton считается нормальным. Поэтому ошибка тихая.

Как починить — два варианта:

- **Внедрять в singleton `IHttpClientFactory`** и создавать клиента на каждый вызов. Typed client тоже можно создать на вызов: через `ITypedHttpClientFactory<PartnerClient>` или, проще, через `IServiceScopeFactory` + `GetRequiredService<PartnerClient>()`.

```csharp
public sealed class CatalogCache(IHttpClientFactory factory)
{
    public async Task RefreshAsync(CancellationToken ct)
    {
        var http = factory.CreateClient("partner");   // свежая цепочка на каждый вызов — дёшево
        // ...
    }
}
```

- **Сознательно держать одного клиента вечно**, но тогда DNS лечит не фабрика, а пул: `PooledConnectionLifetime` у `SocketsHttpHandler` (урок 4) и бесконечный `HandlerLifetime` ⚠️. Это валидная схема из документации Microsoft — главное, чтобы `PooledConnectionLifetime` был задан.

### 6. Какую регистрацию выбрать

Теперь, когда понятен механизм, сравним способы. Колонка «Когда брать» отвечает на вопрос «в какой ситуации в Shop», колонка «Подвох» — что может пойти не так.

| Способ | Как выглядит | Когда брать | Подвох |
|---|---|---|---|
| Named | `AddHttpClient("partner")` → `CreateClient("partner")` | Singleton'ы и фоновые сервисы (тот же `CatalogCache`), где клиент создаётся на вызов | Имя — строка, опечатка не ловится компилятором; выноси имя в константу |
| Typed | `AddHttpClient<PartnerClient>()` | Основной способ: методы поставщика в одном классе, удобно тестировать | Нельзя внедрять в singleton (раздел 5) |
| Keyed | `.AddAsKeyed()` + `[FromKeyedServices("partner")]` | Minimal API, где не хочется отдельного класса | Появился в Microsoft.Extensions.Http 9.0 ⚠️; по умолчанию scoped — сверь с версией |
| Generated | Refit / Kiota / Apizr поверх фабрики | Много методов у внешнего API, есть OpenAPI-спецификация | Отдельная библиотека и её версия; урок 15 |

### 7. `ConfigureHttpClientDefaults`: одни правила для всех (проблема №3 из истории)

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

Так делает шаблон **.NET Aspire ServiceDefaults**: любой клиент в приложении получает разумный пул и standard resilience handler, даже если разработчик забыл его настроить. Это хорошая страховка.

Но у неё есть обратная сторона: конкретному клиенту дефолты могут не подходить. Например, для `POST` заказа поставщику мы в уроке 8 будем повторять только с `Idempotency-Key`, а для отчётов — вообще не повторять. Тогда клиент переопределяет дефолты: `RemoveAllResilienceHandlers()` и свой pipeline (урок 13).

Ответ на проблему №3 — не «всё в дефолтах» и не «всё по месту», а **один модуль на внешние зависимости сервиса** (см. Архитектор-угол): дефолты — там же, исключения — там же, рядом.

## Практика (C#)

### Шаг 1. Полная регистрация типизированного клиента поставщика

```csharp
builder.Services.AddHttpContextAccessor();
builder.Services.AddTransient<CorrelationIdHandler>();
builder.Services.AddHeaderPropagation(o => o.Headers.Add("traceparent"));

builder.Services
    .AddHttpClient<PartnerClient>(c =>
    {
        c.BaseAddress = new Uri(builder.Configuration["Partner:BaseUrl"]!); // "https://partner.local/" — со слэшем
        c.DefaultRequestHeaders.Accept.Add(new("application/json"));
        c.Timeout = Timeout.InfiniteTimeSpan;  // таймауты — в resilience (урок 6)
    })
    .AddHttpMessageHandler<CorrelationIdHandler>() // внешний: один раз на логический вызов
    .AddHeaderPropagation()
    .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
    {
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
        ConnectTimeout = TimeSpan.FromSeconds(3),
        UseCookies = false,
    })
    .SetHandlerLifetime(Timeout.InfiniteTimeSpan)  // ротацию делает пул
    .AddStandardResilienceHandler();               // урок 13

var app = builder.Build();
app.UseHeaderPropagation();                        // без middleware propagation не работает

public sealed class PartnerClient(HttpClient http, ILogger<PartnerClient> log)
{
    public async Task<ItemDto?> GetItemAsync(int id, CancellationToken ct)
    {
        using var resp = await http.GetAsync($"items/{id}", ct);     // без ведущего "/"
        if (resp.StatusCode == HttpStatusCode.NotFound) return null;
        resp.EnsureSuccessStatusCode();
        return await resp.Content.ReadFromJsonAsync<ItemDto>(ct);
    }
}
```

**Что заметить:**

- **`c.Timeout = Timeout.InfiniteTimeSpan`.** По умолчанию `HttpClient.Timeout` = 100 секунд, и он режет весь вызов вместе с повторами. Таймаутами управляет resilience handler — почему именно так, разберём в уроке 6.
- **`UseCookies = false`.** `HttpClient` к внешнему API — общий для всех пользователей Shop. Если оставить cookies, cookie одного запроса может уехать в запрос другого пользователя. Для серверного клиента cookies почти всегда выключают.
- **`SetHandlerLifetime(Timeout.InfiniteTimeSpan)` вместе с `PooledConnectionLifetime = 2 мин`.** Мы отключили ротацию handler'ов фабрикой, потому что DNS теперь лечит сам пул: каждое соединение живёт не больше 2 минут и открывается заново с новым DNS-запросом. Плюс: цепочка не пересобирается, состояние resilience handler'а (например, статистика circuit breaker'а) не сбрасывается каждые 2 минуты. Минус: `DelegatingHandler`'ы и их скоуп тоже живут вечно — ещё одна причина не внедрять в них scoped-сервисы.
- **`app.UseHeaderPropagation()`.** `AddHeaderPropagation` на клиенте только читает собранные заголовки; собирает их middleware. Без него заголовки молча не передаются — частая ошибка.
- **Порядок:** correlation id стоит выше resilience handler'а, поэтому одинаков для всех попыток (раздел 3).

### Шаг 2. Keyed client для Minimal API

```csharp
builder.Services.AddHttpClient("partner", c => c.BaseAddress = new("https://partner.local/"))
    .AddAsKeyed();   // ⚠️ Microsoft.Extensions.Http 9.0+

app.MapGet("/x", ([FromKeyedServices("partner")] HttpClient http) => http.GetStringAsync("ping"));
```

**Что заметить:** для эндпоинта, которому нужен один вызов, keyed client избавляет от класса-обёртки. Но если у поставщика пять методов и их зовут из разных мест — typed client лучше: логика вызова (обработка 404, десериализация) живёт в одном классе.

### Шаг 3. Фоновый сервис — через фабрику, а не через typed client

```csharp
public sealed class CatalogCache(IHttpClientFactory factory, ILogger<CatalogCache> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(30));   // цены живут 30 с
        while (await timer.WaitForNextTickAsync(stop))
        {
            var http = factory.CreateClient("partner");                  // на каждый цикл — свежий клиент
            // var prices = await http.GetFromJsonAsync<PriceDto[]>("prices", stop); ...
        }
    }
}
```

**Что заметить:** `BackgroundService` регистрируется через `AddHostedService` и живёт как singleton. Поэтому именно здесь ловушка раздела 5 встречается чаще всего. Правило: в hosted services и singleton'ах — только `IHttpClientFactory`.

## Грабли

> [!warning] `BaseAddress` и слэши
> **Симптом:** `BaseAddress = "https://host/api"` + `GetAsync("/items")` уходит на `https://host/items` — 404, и непонятно почему.
> **Почему:** `Uri` склеивает адреса по правилам RFC 3986: ведущий `/` означает «от корня хоста», а адрес без завершающего `/` считается файлом, последний сегмент которого заменяется.
> **Что делать:** BaseAddress **с** завершающим `/`, относительный путь **без** ведущего `/`: `https://host/api/` + `items` → `https://host/api/items`.

> [!warning] Изменение `DefaultRequestHeaders` на лету
> **Симптом:** изредка в запросе к поставщику оказывается токен или заголовок другого запроса; иногда `InvalidOperationException` из коллекции заголовков.
> **Почему:** клиент из фабрики короткоживущий, но если его держат (singleton, статическое поле) и меняют `DefaultRequestHeaders` из разных потоков — это гонка: коллекция не потокобезопасна и общая для всех запросов.
> **Что делать:** `DefaultRequestHeaders` — только при настройке клиента. Всё, что зависит от запроса (токен пользователя, correlation id), — в `HttpRequestMessage` или в `DelegatingHandler`.

> [!warning] `AddHttpClient<T>` дважды
> **Симптом:** после добавления нового модуля поставщик начал получать запросы с чужим `BaseAddress` или без resilience.
> **Почему:** повторная регистрация того же типизированного клиента (под другим именем или в двух модулях) снова регистрирует `T` как transient — побеждает последняя регистрация, а конфигурации по имени могут смешаться.
> **Что делать:** одна регистрация на тип, в одном модуле `AddPartnerClients(...)`. Тест «все клиенты резолвятся и смотрят на правильный адрес» ловит это сразу.

> [!warning] Handler не должен быть singleton'ом
> **Симптом:** через 2 минуты после старта — `InvalidOperationException: The 'InnerHandler' property must be null`.
> **Почему:** `AddHttpMessageHandler<T>` при каждой сборке цепочки берёт экземпляр `T` из DI и выставляет ему `InnerHandler`. Singleton вернёт тот же экземпляр, у которого `InnerHandler` уже задан с прошлой сборки.
> **Что делать:** регистрировать handler'ы как **transient**.

> [!warning] Scoped-сервис в конструкторе handler'а
> **Симптом:** в исходящих запросах данные «не того» пользователя или пустые значения, причём меняются примерно раз в 2 минуты.
> **Почему:** handler создаётся в скоупе фабрики, а не входящего запроса (раздел 4).
> **Что делать:** `IHttpContextAccessor` или `AddHeaderPropagation`; не внедрять scoped-сервисы в `DelegatingHandler`.

> [!warning] Typed client в singleton или hosted service
> **Симптом:** после переезда поставщика один фоновый процесс продолжает ходить на старый IP, остальное приложение — уже на новый.
> **Почему:** captive dependency (раздел 5) — цепочка handler'ов заморожена на всё время жизни singleton'а.
> **Что делать:** в singleton'ах — `IHttpClientFactory.CreateClient` на вызов, либо осознанно вечный клиент с `PooledConnectionLifetime`.

## 💡 Архитектор-угол

Сделай **один модуль `AddPartnerClients(this IServiceCollection, IConfiguration)`** на сервис: все внешние зависимости, их BaseUrl, пул, resilience и auth — в одном месте, плюс тест, что все клиенты резолвятся. На ревью это превращает вопрос «где у нас настроен таймаут для поставщика?» в одну ссылку на файл, а новый разработчик видит полный список внешних зависимостей сервиса на одном экране.

Для архитектора это ещё и **инвентаризация интеграций**. Список клиентов в этом модуле — готовый раздел «внешние системы» для C4-диаграммы контекста и для оценки рисков: у каждой строки должны быть владелец, SLA партнёра, таймауты и политика повторов (урок 6 добавит туда таблицу таймаутов).

И последнее: `ConfigureHttpClientDefaults` — это **политика по умолчанию**, а не замена мышлению. Хорошее правило для команды: «дефолты дают безопасное поведение для новых клиентов; каждый клиент к внешнему партнёру имеет явную, осознанную конфигурацию в модуле зависимостей».

## Самопроверка

> [!question]- Почему `Dispose` клиента из фабрики не закрывает соединения?
> Фабрика создаёт `HttpClient` с `disposeHandler: false`: handler и пул соединений принадлежат фабрике, а клиент — только тонкая обёртка над ними. Поэтому `using var client = factory.CreateClient(...)` безопасен и не повторяет историю урока 3.

> [!question]- Что фабрика кэширует, а что создаёт заново при каждом `CreateClient`?
> Кэширует цепочку handler'ов (вместе с `SocketsHttpHandler` и его пулом) на время `HandlerLifetime`, по умолчанию 2 минуты. Заново создаёт только `HttpClient`-обёртку — это дёшево.

> [!question]- В каком скоупе создаётся `DelegatingHandler` и чем это опасно?
> В отдельном скоупе фабрики, который живёт вместе с цепочкой (2 минуты или дольше), — не в скоупе входящего HTTP-запроса. Scoped-сервисы, внедрённые в handler, будут «не те»: пустые или от другого запроса. Данные текущего запроса берут через `IHttpContextAccessor` или `AddHeaderPropagation`.

> [!question]- Что происходит, если типизированный клиент внедрён в singleton?
> Singleton держит один `HttpClient` и одну цепочку handler'ов навсегда — ротация фабрики до него не доходит, соединения не пересоздаются, DNS-изменения не подхватываются. Это captive dependency, и DI её не ловит.

> [!question]- Какой handler будет внешним: первый или последний `AddHttpMessageHandler`? Почему это важно для retry?
> Первый добавленный. Retry повторяет только то, что ниже него. Поэтому то, что должно быть одинаковым для всех попыток (correlation id, idempotency key), ставят над resilience handler'ом, а то, что должно видеть каждую попытку (логирование попыток), — под ним.

> [!question]- Зачем в примере `SetHandlerLifetime(InfiniteTimeSpan)`, если ротация handler'ов лечит DNS?
> Потому что DNS лечит `PooledConnectionLifetime = 2 мин` на уровне пула: каждое соединение пересоздаётся с новым DNS-запросом. Ротация handler'ов тогда не нужна, а без неё цепочка не пересобирается и не теряет состояние (например, статистику circuit breaker'а).

> [!question]- Как по логам понять, сколько попыток стоил один логический запрос?
> Включить `System.Net.Http.HttpClient` на уровне Information и сравнить записи `LogicalHandler` (одна на логический вызов) и `ClientHandler` (одна на каждую попытку). Три записи `ClientHandler` на одну `LogicalHandler` — две попытки повторялись.

> [!question]- Когда брать named client, а когда typed?
> Typed — основной способ: методы партнёра в одном классе, легко тестировать. Named — в singleton'ах и фоновых сервисах, где клиент создаётся на каждый вызов через `IHttpClientFactory`, и там, где отдельный класс не нужен; имя выносят в константу.

## Задание

> [!info] Перед началом
> Задания продолжают лабораторию `HttpLab` (ShopApi + PartnerApi) из оглавления курса. Если ты сделал урок 4, у тебя уже есть `partner.local` в `hosts` и два инстанса PartnerApi на `127.0.0.1` и `127.0.0.2` — они понадобятся в задании 3. Заметки по результатам — в `lab/05-*.md`.

- [ ] **1.** Перевести ShopApi на типизированный `PartnerClient` с `ConfigurePrimaryHttpMessageHandler`.

> [!info] Как делать задание 1
> **Зачем.** Это фундамент всех следующих уроков: таймауты, retry, breaker и hedging будут вешаться на этот клиент. Если регистрация кривая (слэши, `HttpClient.Timeout`, cookies), все следующие эксперименты будут давать странные результаты.
>
> **Как это выглядит на реальных проектах.** Typed client на каждого внешнего партнёра, в папке `Infrastructure/Partners/`, и один метод расширения `AddPartnerClients(...)`, который вызывается из `Program.cs` одной строкой. BaseUrl и секреты — из конфигурации, не из кода.
>
> **Как делать.**
> 1. Создай `PartnerClient` по образцу шага 1 Практики с методами `GetItemAsync(id)` и `PostItemAsync(dto)`.
> 2. Вынеси регистрацию в `static class PartnerClientsRegistration { public static IServiceCollection AddPartnerClients(this IServiceCollection s, IConfiguration c) ... }`.
> 3. Настрой primary handler: `PooledConnectionLifetime = 2 мин`, `ConnectTimeout = 3 с`, `UseCookies = false`; `HttpClient.Timeout = InfiniteTimeSpan`.
> 4. Замени в ShopApi все прямые `new HttpClient` и `CreateClient` к поставщику на `PartnerClient`.
> 5. Напиши тест, что `PartnerClient` резолвится из DI и его `BaseAddress` заканчивается на `/`.
>
> **Начало теста:**
>
> ```csharp
> [Fact]
> public void Partner_client_resolves_with_correct_base_address()
> {
>     var services = new ServiceCollection();
>     var config = new ConfigurationBuilder()
>         .AddInMemoryCollection(new Dictionary<string, string?> { ["Partner:BaseUrl"] = "https://partner.local/" })
>         .Build();
>     services.AddPartnerClients(config);
>     using var sp = services.BuildServiceProvider();
>     // var client = sp.GetRequiredService<PartnerClient>(); ... проверь BaseAddress через internal-свойство или IHttpClientFactory
> }
> ```
>
> **Готово, когда:** в ShopApi нет ни одного `new HttpClient`; вся настройка поставщика — в одном методе; тест зелёный; `GET /products/{id}` ShopApi работает против PartnerApi.
>
> **Время:** 40–60 мин.

- [ ] **2.** Включить `Logging:LogLevel:System.Net.Http.HttpClient = Information` и найти в логах LogicalHandler и ClientHandler.

> [!info] Как делать задание 2
> **Зачем.** Научиться видеть из логов, сколько попыток стоил один вызов. В инциденте это первый вопрос: «мы вызвали поставщика 1 000 раз или 3 000?».
>
> **Как это выглядит на реальных проектах.** В проде категории `System.Net.Http.HttpClient.*` обычно держат на Warning (иначе слишком много логов), а детали смотрят в трассировке OpenTelemetry (урок 14). Но в разработке и при разборе инцидента их временно поднимают до Information для конкретного клиента.
>
> **Как делать.**
> 1. В `appsettings.Development.json` добавь `"System.Net.Http.HttpClient.PartnerClient": "Information"` (имя категории typed client — имя типа).
> 2. Вызови `GET /products/1` при нормальном PartnerApi. Найди пару записей `LogicalHandler` (Start/End) и `ClientHandler` (Sending/Received).
> 3. Вызови с `?fail=0.5` на PartnerApi. Найди логический вызов, в котором несколько записей `ClientHandler`.
> 4. Запиши в `lab/05-logs.md` пример: одна логическая запись, три попытки, время каждой.
>
> **Готово, когда:** в заметке есть реальный фрагмент лога с одним логическим вызовом и несколькими попытками и объяснение, почему записей `ClientHandler` больше.
>
> **Время:** 20–30 мин.

- [ ] **3.** Воспроизвести баг «typed client в singleton» с экспериментом DNS из урока 4 и починить.

> [!info] Как делать задание 3
> **Зачем.** Ловушка раздела 5 тихая: её не видно ни в тестах, ни на ревью, пока партнёр не переедет. Один раз воспроизвести её руками — лучший способ запомнить.
>
> **Как это выглядит на реальных проектах.** Обычно это фоновый сервис (кэш цен, синхронизация каталога), который после переключения у партнёра продолжает ходить на старый адрес и получает таймауты, а остальное приложение работает. В постмортеме это выглядит как «у нас половина запросов ушла на старый сервер».
>
> **Как делать.**
> 1. Создай `CatalogCache : BackgroundService`, который получает `PartnerClient` в конструктор и раз в 5 секунд вызывает `GetItemAsync(1)`, логируя, какой инстанс ответил (PartnerApi пусть возвращает свой адрес в заголовке).
> 2. Для чистоты эксперимента убери у этого клиента `PooledConnectionLifetime` и оставь `HandlerLifetime` по умолчанию (2 мин).
> 3. Переключи `partner.local` в `hosts` с `127.0.0.1` на `127.0.0.2`. Подожди 5 минут: `CatalogCache` продолжает ходить на старый инстанс, а обычный эндпоинт ShopApi через 2–3 минуты переключился.
> 4. Почини: `CatalogCache` получает `IHttpClientFactory` и создаёт клиента на каждый цикл (шаг 3 Практики). Повтори переключение.
> 5. Запиши время переключения до и после в `lab/05-singleton.md`.
>
> **Готово, когда:** в заметке видно, что до исправления фоновый сервис не переключился за 5 минут, а после — переключился за время ротации; объяснено, почему.
>
> **Время:** 40 мин.

- [ ] **4.** Собрать модуль `AddPartnerClients` с тестом «все клиенты резолвятся».

> [!info] Как делать задание 4
> **Зачем.** Превратить проблему №3 из истории («где настроен таймаут?») в решённую: все внешние зависимости сервиса в одном месте и проверены тестом.
>
> **Как это выглядит на реальных проектах.** Файл `DependencyInjection/ExternalClients.cs` или `Infrastructure/Partners/Registration.cs`; в нём по блоку на партнёра с комментарием «владелец, SLA, контакт». Тест в CI проходит по всем зарегистрированным клиентам и проверяет, что каждый резолвится и у каждого задан `BaseAddress`.
>
> **Как делать.**
> 1. Добавь в лабораторию второго «партнёра» — например, `NotificationsClient` (можно направить на тот же PartnerApi).
> 2. Перенеси обе регистрации в `AddPartnerClients(...)`; общие настройки вынеси в `ConfigureHttpClientDefaults`, исключения — явно в блоке клиента.
> 3. Напиши параметризованный тест, который для каждого клиента делает `GetRequiredService` и проверяет `BaseAddress`.
> 4. Проверь, что тест ловит ошибку: удали `Partner:BaseUrl` из конфигурации теста — тест красный.
>
> **Шаблон блока в модуле:**
>
> ```csharp
> // PartnerApi — поставщик (владелец: команда каталога; SLA p99 ≈ 1,5 с; лимит 100 req/s на ключ)
> services.AddHttpClient<PartnerClient>(c => { /* BaseAddress, Timeout = Infinite */ })
>     .ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { /* пул */ })
>     .AddStandardResilienceHandler(/* урок 13 */);
> ```
>
> **Готово, когда:** в `Program.cs` одна строка `AddPartnerClients(...)`; у каждого клиента комментарий с владельцем и SLA; тест зелёный и краснеет при сломанной конфигурации.
>
> **Время:** 30–40 мин.
