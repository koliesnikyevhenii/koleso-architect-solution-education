[[01 — Зачем и когда модернизировать|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Anti-Corruption Layer]]

# Урок 2 — Strangler Fig и Branch by Abstraction

> [!summary] Коротко
> Два главных паттерна постепенной замены. **Strangler Fig** работает *снаружи*: перед старой системой ставится фасад (YARP, API Gateway, ALB), и маршрут за маршрутом трафик уходит в новую систему, пока старая не «засохнет». **Branch by Abstraction** работает *внутри* кодовой базы: вокруг заменяемого компонента вводится абстракция, обе реализации живут рядом в `main`, переключение — флагом. Оба дают маленькие шаги, ценность с первого спринта и откат за минуты.

## Цель

Уметь спроектировать strangler-миграцию (фасад, порядок «срезов», критерии готовности, откат), реализовать маршрутизацию на YARP и замену модуля через Branch by Abstraction с feature flags в .NET.

## Термины

- **Strangler Fig Application** (Martin Fowler, 2004) — метафора фикуса-душителя: новое растёт вокруг старого и постепенно его заменяет.
- **Facade / routing layer** — точка, решающая, куда отправить запрос: старое или новое.
- **Slice / thin slice** — минимальный вертикальный кусок функциональности (маршрут + данные + UI), который можно перенести целиком.
- **Branch by Abstraction** — замена внутри кода через интерфейс-шов и переключатель, без долгоживущей git-ветки.
- **Feature flag / toggle** — runtime-переключатель поведения (`Microsoft.FeatureManagement`).
- **Dark launch / shadow traffic** — новый код получает реальный трафик, но его ответ не показывается пользователю; ответы сравниваются.
- **Parallel run** — старое и новое считают одно и то же, расхождения логируются.

## Теория

### Strangler Fig по шагам

```mermaid
flowchart LR
    U[Пользователи] --> F[Фасад<br/>YARP / ALB / Front Door]
    F -->|/account/*, /api/orders/*| N[Новая система<br/>.NET 10]
    F -->|всё остальное| L[Legacy<br/>ASP.NET MVC 5]
    N -. ACL .-> L
    N --> NDB[(Новая БД / схема)]
    L --> LDB[(Legacy DB)]
```

1. **Поставить фасад** перед legacy, ничего не меняя: 100% трафика проходит насквозь. Уже здесь вы получаете точку для логирования, метрик и TLS.
2. **Выбрать первый срез**: мало зависимостей, понятная ценность, низкий риск. Плохой первый срез — оформление заказа; хороший — страница профиля или новый API для мобильного приложения.
3. **Построить срез в новой системе**, включить маршрут на фасаде для части трафика (canary по header/cookie/проценту).
4. **Наблюдать и сравнивать** (ошибки, латентность, бизнес-метрики), затем 100%.
5. **Удалить мёртвый код** в legacy. Без этого шага strangler превращается в «две системы навсегда».
6. Повторять, пока legacy не опустеет; затем выключить её.

### Как выбирать порядок срезов

| Критерий | Вопрос |
|---|---|
| Связность | Сколько таблиц и сервисов legacy затрагивает срез? |
| Ценность | Что получает бизнес от переноса этого среза? |
| Риск | Деньги/персональные данные? Сложные правила? |
| Знание | Есть ли люди, понимающие этот кусок? |
| Частота изменений | Часто меняемое переносим раньше — выгода от нового стека больше |

Хорошая эвристика — идти по **bounded contexts** (см. [[DDD и модульный монолит — курс/04 — Bounded contexts и context mapping|урок о bounded contexts]]): граница контекста — естественный шов, где меньше всего общих таблиц.

### Branch by Abstraction

Когда заменяемая часть — не маршрут, а компонент *внутри* (ORM, платёжный провайдер, поисковый движок, генератор PDF), фасад не поможет. Тогда:

```mermaid
sequenceDiagram
    participant C as Клиентский код
    participant A as IInvoiceRenderer (абстракция)
    participant O as LegacyCrystalRenderer
    participant N as QuestPdfRenderer
    Note over C,O: Шаг 1: ввести абстракцию, все вызовы через неё
    C->>A: Render(invoice)
    A->>O: (флаг OFF)
    Note over A,N: Шаг 2: новая реализация рядом, флаг для % / тенанта
    A->>N: (флаг ON)
    Note over O: Шаг 3: 100% на новой → удалить старую и, возможно, абстракцию
```

Ключевое отличие от feature branch: код обеих реализаций всё время в `main`, интегрируется ежедневно, нет месячного merge-ада.

### Strangler vs Branch by Abstraction

| | Strangler Fig | Branch by Abstraction |
|---|---|---|
| Где шов | Сетевой (HTTP-маршрут) | В коде (интерфейс) |
| Типичный кейс | Монолит → новое приложение | Замена библиотеки/провайдера внутри приложения |
| Переключатель | Правило маршрутизации | Feature flag / DI |
| Откат | Поменять маршрут | Выключить флаг |
| Данные | Часто нужна синхронизация БД | Обычно та же БД |

На практике их комбинируют: strangler выносит маршрут в новое приложение, а внутри legacy branch by abstraction готовит общий код к выносу.

## Практика

### Фасад на YARP (.NET 10)

```csharp
// Facade/Program.cs — пакет Yarp.ReverseProxy
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddReverseProxy()
    .LoadFromConfig(builder.Configuration.GetSection("ReverseProxy"));

var app = builder.Build();
app.MapReverseProxy();
app.Run();
```

```json
{
  "ReverseProxy": {
    "Routes": {
      "account-new": {
        "ClusterId": "modern",
        "Order": 1,
        "Match": {
          "Path": "/account/{**rest}",
          "Headers": [ { "Name": "X-Canary", "Values": [ "1" ], "Mode": "ExactHeader" } ]
        }
      },
      "orders-api-new": { "ClusterId": "modern", "Order": 2, "Match": { "Path": "/api/orders/{**rest}" } },
      "legacy-catch-all": { "ClusterId": "legacy", "Order": 1000, "Match": { "Path": "{**catch-all}" } }
    },
    "Clusters": {
      "modern": { "Destinations": { "d1": { "Address": "https://localhost:7101/" } } },
      "legacy": { "Destinations": { "d1": { "Address": "http://localhost:8080/" } } }
    }
  }
}
```

Меньший `Order` — выше приоритет; catch-all на legacy всегда последний. Canary-маршрут по заголовку позволяет QA и внутренним пользователям ходить в новое раньше всех. Процентный canary проще сделать на уровне ALB/Front Door weighted routing или кастомным middleware, выставляющим cookie.

### Branch by Abstraction с `Microsoft.FeatureManagement`

```csharp
public interface IInvoiceRenderer
{
    Task<byte[]> RenderAsync(Invoice invoice, CancellationToken ct);
}

public sealed class SwitchingInvoiceRenderer(
    IFeatureManager features,
    LegacyInvoiceRenderer legacy,
    QuestPdfInvoiceRenderer modern,
    ILogger<SwitchingInvoiceRenderer> log) : IInvoiceRenderer
{
    public async Task<byte[]> RenderAsync(Invoice invoice, CancellationToken ct)
    {
        if (!await features.IsEnabledAsync("NewInvoiceRenderer"))
            return await legacy.RenderAsync(invoice, ct);

        try
        {
            return await modern.RenderAsync(invoice, ct);
        }
        catch (Exception ex)
        {
            // на время миграции: падение нового пути не должно ломать пользователя
            log.LogError(ex, "Modern renderer failed for {InvoiceId}, falling back", invoice.Id);
            return await legacy.RenderAsync(invoice, ct);
        }
    }
}

// Program.cs
builder.Services.AddFeatureManagement();
builder.Services.AddScoped<LegacyInvoiceRenderer>();
builder.Services.AddScoped<QuestPdfInvoiceRenderer>();
builder.Services.AddScoped<IInvoiceRenderer, SwitchingInvoiceRenderer>();
```

```json
{
  "FeatureManagement": {
    "NewInvoiceRenderer": {
      "EnabledFor": [ { "Name": "Microsoft.Percentage", "Parameters": { "Value": 20 } } ]
    }
  }
}
```

### Parallel run для критичных расчётов

```csharp
var legacyTotal = legacyPricing.Calculate(cart);
if (await features.IsEnabledAsync("ShadowPricing"))
{
    _ = Task.Run(() =>
    {
        var modernTotal = modernPricing.Calculate(cart);
        if (modernTotal != legacyTotal)
            log.LogWarning("Pricing mismatch {CartId}: {Legacy} vs {Modern}", cart.Id, legacyTotal, modernTotal);
    });
}
return legacyTotal; // пользователь всё ещё видит старый результат
```

Shadow-вызовы не должны иметь побочных эффектов (никаких записей, писем, платежей) и не должны жрать ресурсы основного пути — в проде их выносят в фоновую очередь.

## Грабли

> [!warning] Фасад как единая точка отказа
> YARP теперь на пути каждого запроса. Минимум два инстанса, health checks на destinations, таймауты и [[Distributed Systems Resilience — курс/00 — Оглавление|resilience]]. Его латентность попадает в каждый ответ — меряйте.

> [!warning] Сессия и cookie между двумя системами
> Пользователь логинится в legacy, а `/account` уже в новом приложении — и он «разлогинен». Общая аутентификация и сессия — отдельная задача (урок 4: remote app session/auth).

> [!warning] Общая БД навсегда
> Самый частый провал strangler: новое приложение пишет прямо в таблицы legacy «пока что». Через год две системы связаны схемой крепче, чем раньше. Нужен ACL (урок 3) и план разделения данных (урок 6).

> [!warning] Флаги, которые никто не удаляет
> Каждый feature flag — ветвление в коде и тестах. Заводите тикет на удаление флага в момент его создания и ставьте дату истечения.

> [!warning] Shadow-трафик с побочными эффектами
> Новый путь в dark launch отправил клиенту второе письмо или списал деньги дважды. Shadow — только для чистых вычислений и чтения.

## 💡 Архитектор-угол

Strangler — это **процесс управления портфелем**, а не только паттерн маршрутизации. Держите видимую «карту засыхания»: таблица маршрутов/функций с состоянием (legacy / canary / modern / legacy-код удалён) и процентом трафика. Это лучший отчёт для клиента о прогрессе и лучший аргумент, когда кто-то предлагает «давайте уже переключим всё за выходные». Критерий завершения проекта — не «новое работает», а «старое выключено и счёт за его хостинг закрыт».

## Самопроверка

> [!question]- Какой первый шаг в Strangler Fig и почему он ничего не переносит?
> Поставить фасад и пропустить через него 100% трафика в legacy. Это проверяет фасад в проде без риска и даёт точку наблюдения и маршрутизации для всех следующих шагов.

> [!question]- Когда Branch by Abstraction предпочтительнее Strangler Fig?
> Когда заменяется компонент внутри приложения (библиотека, провайдер, ORM) без собственного HTTP-маршрута, и шов проходит по интерфейсу в коде, а не по сети.

> [!question]- Как выбрать первый срез?
> Минимальная связность с legacy (мало общих таблиц), понятная ценность, низкий риск (не деньги и не персональные данные), наличие людей со знанием домена. Идеально — граница bounded context.

> [!question]- Почему strangler-проект часто не заканчивается?
> Не удаляют мёртвый код в legacy, оставляют общую БД, последние 20% функций самые сложные и «невыгодные» — в итоге две системы живут годами. Нужны явный критерий выключения legacy и бюджет на «хвост».

> [!question]- Какие ограничения у shadow/parallel run?
> Нет побочных эффектов, дополнительная нагрузка, нужна нормализация сравнения (округления, порядок, время), расхождения нужно разбирать — это работа.

## Задание

- [ ] Поставьте YARP-фасад перед LegacyPortal (100% → legacy), убедитесь, что логин и статика работают через фасад.
- [ ] Перенесите первый срез — `GET /account/profile` — в новый Minimal API на .NET 10, включите canary по заголовку `X-Canary: 1`.
- [ ] Внутри LegacyPortal оберните генерацию PDF-счёта в `IInvoiceRenderer` (Branch by Abstraction) и задокументируйте план переключения.
- [ ] Заведите «карту засыхания» `docs/modernization/02-strangler-map.md`.
