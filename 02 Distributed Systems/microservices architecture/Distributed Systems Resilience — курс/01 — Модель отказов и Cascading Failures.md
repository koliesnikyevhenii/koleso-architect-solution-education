[[00 — Оглавление|Оглавление]] · Следующий: [[02 — Timeout и Timeout Budget]]

# Урок 1 — Модель отказов и Cascading Failures

> [!summary] Коротко
> В распределённой системе отказ — норма, а не исключение. Самый опасный отказ — не «сервис упал» (это быстро видно), а «сервис **медленный**»: вызывающие копят ожидающие запросы, исчерпывают потоки, соединения и память — и падают сами. Так один компонент роняет цепочку: это **cascading failure**.

## Цель

Научиться классифицировать отказы и объяснять механику каскада через ресурсы и очереди — это фундамент для всех следующих паттернов.

## Термины

- **Fail-stop** — компонент упал и не отвечает (connection refused). Быстро и честно.
- **Fail-slow / gray failure** — компонент отвечает, но медленно или частично. Медленно и коварно.
- **Transient fault** — временный сбой: сетевой blip, 503, 429, SQL deadlock victim, failover БД.
- **Permanent fault** — повтор не поможет: 400, 401/403, 404, ошибка валидации, баг.
- **Overload** — нагрузка больше пропускной способности; очередь растёт без предела.
- **Cascading failure** — отказ распространяется вверх по цепочке вызовов.
- **Metastable failure** — система не возвращается в норму даже после исчезновения причины: её держит в аварии собственная реакция (retry, cold cache).
- **Blast radius** — сколько функциональности/пользователей задевает отказ.

## Теория

### Заблуждения распределённых систем

Классический список *Fallacies of Distributed Computing* (Deutsch): сеть надёжна, задержка нулевая, пропускная способность бесконечна, топология не меняется… Каждый паттерн курса — ответ на одно из этих заблуждений.

### Little's Law — почему медленность опаснее падения

`L = λ × W`: число запросов «в полёте» = входящий поток × время обработки.

| Ситуация | λ (rps) | W | L (в полёте) |
|---|---|---|---|
| Норма | 200 | 50 мс | **10** |
| PaymentApi тормозит, ждём до timeout 100 с (дефолт `HttpClient`) | 200 | 100 с | **20 000** |

20 000 одновременных запросов — это потоки, сокеты, память, соединения к БД, которые держит **OrderApi**, хотя сломан PaymentApi.

### Механика каскада

```mermaid
sequenceDiagram
    participant U as Клиенты
    participant G as Gateway
    participant O as OrderApi
    participant P as PaymentApi
    participant DB as Payment DB
    DB-->>P: медленные запросы (блокировки)
    P-->>O: ответы 5 с вместо 50 мс
    Note over O: in-flight растёт, ThreadPool starvation,<br/>пул соединений HttpClient/SQL исчерпан
    O-->>G: OrderApi тоже медленный
    Note over G: те же ресурсы кончаются у Gateway
    G-->>U: timeouts / 502 на ВСЕ эндпоинты,<br/>даже не связанные с оплатой
    U->>G: пользователи жмут F5 = ещё нагрузка
```

Ключевое: **страдают несвязанные функции** (каталог, профиль), потому что делят с оплатой общие ресурсы процесса.

### Ресурсы, которые кончаются в .NET

| Ресурс | Симптом |
|---|---|
| ThreadPool (sync-over-async, `.Result`) | Растёт `threadpool-queue-length`, латентность всего процесса |
| Соединения `HttpClient` (`MaxConnectionsPerServer`) | Запросы ждут свободное соединение |
| SQL connection pool (по умолчанию `Max Pool Size=100`) | `InvalidOperationException: Timeout expired… pool` |
| Память (буферы, очереди, `Channel` без bound) | Рост GC, OOM |
| Kestrel connections / очередь запросов | 503 от ingress, отказы на уровне LB |

### Metastable failures

Причина ушла (БД ожила), а система всё ещё лежит: накопленные retry + пользовательские F5 + холодный кэш дают нагрузку выше нормы, и она держит систему в перегрузке. Выход — только **снизить нагрузку** (load shedding, circuit breaker, retry budget) — уроки 3, 6, 7.

### Доступность цепочки

Последовательные зависимости перемножают доступность: `0.999 × 0.999 × 0.999 ≈ 0.997`. Три «трёх девятки» подряд — это уже ~26 ч простоя в год вместо ~9. Resilience-паттерны нужны, чтобы **разорвать** это перемножение: сделать зависимость необязательной (fallback, кэш, асинхронность).

## Практика (C#)

Собери лабораторию. PaymentApi с управляемым отказом:

```csharp
// PaymentApi/Program.cs
var app = WebApplication.CreateBuilder(args).Build();

app.MapPost("/payments", async (double? fail, int? delayMs, int? status, CancellationToken ct) =>
{
    if (delayMs is > 0) await Task.Delay(delayMs.Value, ct);
    if (status is not null) return Results.StatusCode(status.Value);
    if (fail is > 0 && Random.Shared.NextDouble() < fail) return Results.StatusCode(500);
    return Results.Ok(new { paymentId = Guid.NewGuid() });
});

app.Run();
```

OrderApi — пока **наивный** клиент, без защиты:

```csharp
// OrderApi/Program.cs
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddHttpClient("payments", c => c.BaseAddress = new("http://localhost:5100"));
var app = builder.Build();

app.MapGet("/catalog", () => Results.Ok(new[] { "item-1", "item-2" })); // «несвязанная» функция

app.MapPost("/orders", async (IHttpClientFactory f, HttpContext ctx) =>
{
    var http = f.CreateClient("payments");
    var res = await http.PostAsync($"/payments{ctx.Request.QueryString}", null);
    return res.IsSuccessStatusCode ? Results.Ok() : Results.StatusCode(502);
});

app.Run();
```

Эксперимент: нагрузить `/orders?delayMs=20000` и параллельно мерить латентность `/catalog`.

```bash
dotnet-counters monitor -n OrderApi --counters System.Runtime,System.Net.Http,Microsoft.AspNetCore.Hosting
```

## Грабли

> [!warning] Дефолтный timeout `HttpClient` = 100 секунд
> Это не защита, а приглашение к каскаду. В уроке 2 ставим осознанные значения.

> [!warning] Sync-over-async
> `.Result` / `.Wait()` в цепочке превращает медленную зависимость в ThreadPool starvation всего процесса — каскад ускоряется в разы.

> [!warning] Health check, который зовёт зависимости
> Если `/health` проверяет PaymentApi, оркестратор начнёт убивать **здоровые** поды OrderApi, когда тормозит Payment. Liveness — только про сам процесс; зависимости — в readiness, и осторожно.

## 💡 Архитектор-угол

На архитектурном ревью задавай про каждую синхронную зависимость три вопроса: *что будет, если она упадёт? если станет в 100 раз медленнее? если вернёт мусор?* Ответ «упадём тоже» — повод для timeout + breaker + fallback или для перехода на асинхронное взаимодействие ([[Transactional Outbox]], [[At-Least-Once Delivery]]).

## Самопроверка

> [!question]- Почему медленная зависимость опаснее упавшей?
> Упавшая отвечает быстро (connection refused) — ресурсы освобождаются. Медленная держит потоки/соединения/память на всё время ожидания; по Little's Law число запросов в полёте растёт пропорционально латентности.

> [!question]- Какие ошибки transient, а какие permanent: 400, 404, 408, 429, 500, 503, `HttpRequestException`, `SqlException` deadlock?
> Transient: 408, 429, 500 (обычно), 503, `HttpRequestException` (сеть), deadlock victim (1205). Permanent: 400, 404 (и 401/403). 500 — спорная: может быть и багом.

> [!question]- Что такое metastable failure и как из неё выйти?
> Состояние, в котором авария поддерживает сама себя (retry, F5, холодный кэш) после исчезновения причины. Выход — сброс нагрузки: load shedding, breaker, ограничение retry, постепенный прогрев.

> [!question]- Доступность цепочки из 4 сервисов по 99.95%?
> ≈ 99.8% (0.9995⁴). Простоя больше, чем у любого отдельного сервиса.

## Задание

- [ ] Поднять PaymentApi + OrderApi из «Практики».
- [ ] Нагрузка 100 rps на `/orders?delayMs=20000` и замер p99 `/catalog` до/во время/после. Записать цифры в заметку.
- [ ] Составить список всех синхронных зависимостей одного из своих рабочих проектов и ответить на три вопроса из «Архитектор-угла».
