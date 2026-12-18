[[14 — Тестирование и наблюдаемость|← Урок 14]] · [[00 — Оглавление|Оглавление]] · Следующий: [[16 — Практикум и итоговый тест]]

# Урок 15 — Apizr и другие клиентские библиотеки

> [!summary] Коротко
> Поверх `HttpClient` есть библиотеки, которые генерируют клиента из интерфейса или OpenAPI: **Refit**, **Kiota**, **NSwag**, **RestSharp** — и **Apizr**, который оборачивает Refit и добавляет resilience (Polly), кэш, проверку сети, приоритеты, маппинг, MediatR. Уровень изучения Apizr — **знать о существовании**: понимать, что он делает и когда он уместен (прежде всего .NET MAUI / мобильные клиенты). Всё, что они делают с устойчивостью, сводится к тому, что разобрано в уроках 1–14.

## Цель

Ориентироваться в экосистеме, уметь объяснить, что такое Apizr и чем он отличается от «Refit + standard handler», и выбрать подход для проекта.

## Термины

- **Refit** — генератор REST-клиента из интерфейса с атрибутами (`[Get("/items/{id}")]`), source generator; интегрируется с `IHttpClientFactory` (`AddRefitClient<T>()`).
- **Kiota** — генератор клиентов из OpenAPI от Microsoft (используется для Microsoft Graph SDK).
- **NSwag / OpenAPI Generator** — генераторы клиентов из OpenAPI.
- **RestSharp** — «ручной» REST-клиент с builder-API.
- **Apizr** — «Refit based web api client management, but resilient (retry, connectivity, cache, auth, log, priority...)», Respawnsive, Apache-2.0.

## Теория

### Apizr — что это

```mermaid
flowchart TB
    APP[Код: manager.ExecuteAsync((api, opt) => api.GetUsersAsync(opt))] --> AM[IApizrManager&lt;T&gt;]
    AM --> CACHE[Кэш: MS Caching / Akavache / MonkeyCache]
    AM --> CONN[IConnectivityHandler:<br/>есть ли сеть]
    AM --> MAP[Маппинг: AutoMapper / Mapster]
    AM --> POL[Polly v8 pipelines<br/>ResiliencePipelineRegistry]
    AM --> PRI[Приоритет: Fusillade]
    POL --> REFIT[Refit-клиент]
    REFIT --> HC[HttpClient / IHttpClientFactory]
    HC -. опционально .-> MER[AddStandardResilienceHandler]
    AM -. опционально .-> MED[MediatR / Optional]
```

Факты (NuGet + GitHub, проверено 2026-12-18):
- Последняя версия **6.4.2** от **2025-02-20** — почти два года без релизов. Перед выбором проверь активность репозитория.
- Целевые платформы: `net6.0`, `netstandard2.0`, `net462` (совместим с net8/net10).
- Зависимости: `Refit` ≥ 8.0.0, `Polly.Extensions` ≥ 8.5.2 (т. е. **Polly v8**), `Microsoft.Extensions.Configuration.Abstractions`.
- Поддерживает `Microsoft.Extensions.Http.Resilience` опционально: `ConfigureHttpClientBuilder(b => b.AddStandardResilienceHandler())` — пакет добавляешь сам.
- Интеграционные пакеты: `Apizr.Extensions.Microsoft.DependencyInjection`, `.Caching`, `Apizr.Integrations.Akavache`, `.MonkeyCache`, `.Fusillade`, `.MediatR`, `.Optional`, `.AutoMapper`, `.Mapster`, `.FileTransfer`; генерация из OpenAPI — через Refitter.

Регистрация (идея, по README):

```csharp
// DI
services.AddResiliencePipeline<string, HttpResponseMessage>("TransientHttpError", b =>
    b.AddRetry(new() { MaxRetryAttempts = 3, BackoffType = DelayBackoffType.Exponential, UseJitter = true }));

services.AddApizrManagerFor<IReqResService>(o => o
    .WithAkavacheCacheHandler()
    .ConfigureHttpClientBuilder(b => b.AddStandardResilienceHandler())); // если используешь M.E.Resilience

// интерфейс — Refit + атрибуты Apizr
[BaseAddress("https://reqres.in/api")]
public interface IReqResService
{
    [Get("/users"), Cache(CacheMode.FetchOrGet, "01:00:00")]
    Task<UserList> GetUsersAsync([RequestOptions] IApizrRequestOptions options);
}

// вызов
var users = await manager.ExecuteAsync((api, opt) => api.GetUsersAsync(opt));
```

Статически (без DI) — `ApizrBuilder.Current.CreateManagerFor<IReqResService>(o => o.WithResiliencePipelineRegistry(registry)...)`.

### Когда Apizr уместен

| ✅ | ❌ |
|---|---|
| .NET MAUI / Xamarin-клиент: оффлайн, кэш, проверка сети, приоритет запросов | Серверный микросервис: там это делает инфраструктура (кэш — HybridCache, resilience — standard handler) |
| Нужно «всё в одном» для мобильного клиента | Команда хочет минимум зависимостей и прозрачность |
| Уже есть Refit-интерфейсы | Проекту важна активная поддержка библиотеки (последний релиз — 2025-02) |

### Сравнение подходов

| Подход | Генерация | Resilience | Когда |
|---|---|---|---|
| Typed client + `HttpClient` руками | нет | M.E.Http.Resilience | мало эндпойнтов, полный контроль |
| **Refit** + `AddRefitClient<T>()` | интерфейс | M.E.Http.Resilience на builder'е | **дефолт для серверов** |
| **Kiota** / NSwag | из OpenAPI | через `IHttpClientFactory`/handlers | большой внешний API с OpenAPI |
| RestSharp | нет | свой / Polly | legacy, скрипты |
| **Apizr** | Refit-интерфейс | Polly v8 + опц. M.E.Http.Resilience | мобильные клиенты, кэш/оффлайн |

Refit + standard handler — «то же самое без Apizr» для сервера:

```csharp
builder.Services.AddRefitClient<IPartnerApi>()
    .ConfigureHttpClient(c => c.BaseAddress = new("https://partner.local"))
    .AddStandardResilienceHandler(o => o.Retry.DisableForUnsafeHttpMethods());
```

## Грабли

> [!warning] Двойной retry
> Apizr-pipeline с retry + `AddStandardResilienceHandler` на том же клиенте = вложенные повторы. Выбери один уровень (урок 7).

> [!warning] Обёртка прячет транспорт
> Любая библиотека поверх `HttpClient` должна использовать `IHttpClientFactory` или долгоживущий handler. Проверяй, как она создаёт клиентов — иначе вернёшься к урокам 3–4.

## 💡 Lead-угол

Выбор клиентской библиотеки — решение для ADR: **генерация (интерфейс vs OpenAPI), зрелость и активность, где живёт resilience, как тестировать**. Для серверных .NET-сервисов разумный дефолт — Refit или Kiota + M.E.Http.Resilience; Apizr держи в голове для мобильных клиентов.

## Самопроверка

> [!question]- На чём построен Apizr?
> На Refit (генерация клиента) и Polly v8 (resilience), плюс опциональные интеграции: кэш, Fusillade, MediatR, маппинг, connectivity.

> [!question]- Когда Apizr выгоднее, чем Refit + standard handler?
> В мобильных/MAUI-клиентах, где нужны кэш, оффлайн, проверка сети и приоритет запросов «из коробки».

> [!question]- Что настораживает в текущем состоянии Apizr?
> Последний релиз 6.4.2 — февраль 2025; нужно проверить активность проекта.

## Задание

- [ ] Переписать `PartnerClient` на Refit + standard handler и сравнить объём кода.
- [ ] Прочитать README Apizr и выписать 3 фичи, которых нет в Refit + M.E.Http.Resilience.
- [ ] (опционально) Сгенерировать Kiota-клиента для OpenAPI PartnerApi.
