[[12 — Выделение сервиса из монолита|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Практикум и итоговый тест]]

# Урок 13 — DDD для CMS-проектов (Umbraco)

> [!summary] Коротко
> В Umbraco-проекте CMS — это **generic subdomain**, купленный готовым: document types, публикация, медиа, редакторы. Контент (страницы, блоки, переводы) — это **не доменная модель**, и агрегаты на document types делать не надо. DDD нужен там, где у клиента появляется **бизнес-процесс** поверх сайта: заявки и их модерация, бронирования, оплаты, личный кабинет, интеграции с CRM/ERP. Архитектурный приём: Umbraco-решение = **модульный монолит**, где один модуль — «Content» (Umbraco как есть, conformist), а бизнес-модули — отдельные сборки со своими таблицами (EF Core), своими контрактами, связанные с контентом через **ACL** и notification handlers как источник событий.

## Цель

Уметь разделить в Umbraco-проекте контент и домен, понять, где применять DDD-паттерны, а где нет, и встроить модули Shop-стиля в Umbraco-решение.

## Термины

- **Content model** — document types, element types, свойства, блоки: структура контента для редакторов.
- **Domain model** — бизнес-правила и жизненные циклы (заявка, бронь, заказ).
- **Published content** — `IPublishedContent`, кэшированное read-only представление контента.
- **Notification** — событие Umbraco (`ContentPublishedNotification`, `ContentSavingNotification`, …) с обработчиками `INotificationHandler<T>` / `INotificationAsyncHandler<T>`.
- **Composer** — `IComposer`, точка регистрации расширений в Umbraco.
- **Content Delivery API** — headless JSON API Umbraco для фронтов (Nuxt/Vue).

## Теория

### Карта типичного агентского проекта

```mermaid
flowchart LR
    subgraph Umbraco[Umbraco solution — модульный монолит]
      C[Content<br/>Umbraco CMS<br/>generic, conformist]
      A[Applications<br/>заявки + модерация<br/>core/supporting, DDD]
      B[Bookings<br/>слоты, брони<br/>core, DDD]
      M[Members<br/>Umbraco members<br/>generic]
      S[Search<br/>Examine / Elasticsearch<br/>read model]
    end
    CRM[(CRM клиента)]
    PSP[(Платёжный провайдер)]
    FE[Nuxt front]
    C -- "ACL: IPublishedContent → ServiceOffering" --> B
    C -- "ContentPublished → reindex" --> S
    A -- "ACL + outbox" --> CRM
    B -- "ACL" --> PSP
    FE -- "Content Delivery API" --> C
    FE -- "Custom API" --> A & B
```

### Где DDD применять, а где нет

| Часть проекта | DDD? | Почему / что вместо |
|---|---|---|
| Страницы, блоки, навигация, SEO | ❌ | Это контент; модель = document types; правила — валидация в бэкофисе |
| Переводы, мультиязычность, RTL | ❌ | Механика CMS |
| Формы «обратная связь» → email | ❌ | Umbraco Forms / transaction script |
| Заявки с многошаговой модерацией, SLA, ролями | ✅ | Агрегат `Application`, жизненный цикл, события, outbox в CRM |
| Бронирования с лимитами слотов | ✅ | Инвариант «не больше N на слот» → агрегат `Slot` |
| Каталог товаров, редактируемый редакторами + цены из ERP | ⚠️ частично | Описание — контент; цена/остаток — домен из ERP через ACL |
| Интеграция с CRM/ERP | ✅ стратегически | Context map, ACL, outbox |
| Поиск | — | Read model (CQRS уровня 3) |

### Правила разделения

1. **Не храни бизнес-состояние в контенте.** Статус заявки как свойство document type «Application» → публикация на каждое изменение, версии в `umbracoContentVersion`, конфликты с редакторами, ужасная производительность. Бизнес-данные — в своих таблицах.
2. **Контент — upstream, домен — downstream через ACL.** Домен не знает `IPublishedContent`; ACL переводит «страницу услуги» в `ServiceOffering(Id, Name, Duration, Capacity)`.
3. **Notification handlers — источник integration events, а не место бизнес-логики.** `ContentPublishedNotification` → положить сообщение в outbox → реакция в модуле. Тяжёлая логика в handler'е тормозит публикацию у редактора.
4. **Модуль — отдельная сборка со своим Composer'ом**, своим `DbContext` и своими миграциями, как в уроке 6.
5. **Членство (members) — generic**, профиль клиента для бизнеса — свой агрегат со ссылкой на member key.

### Транзакционная проблема Umbraco

Umbraco использует свой scope — реализацию Unit of Work (`ICoreScopeProvider`). Бизнес-таблицы модуля на EF Core регистрируются через `AddUmbracoDbContext<T>` и используются через `IEFCoreScopeProvider<T>`. Важная развилка (docs.umbraco.com, проверено 2026-12-18):

| Регистрация | Поведение | Когда |
|---|---|---|
| `shareUmbracoConnection: true` | EF Core работает на соединении и **в транзакции Umbraco scope**: запись коммитится/откатывается вместе с ним | Таблицы модуля в БД Umbraco, нужна атомарность «контент + запись в outbox модуля» |
| `shareUmbracoConnection: false` | Своё соединение и своя транзакция; завершение Umbraco scope не коммитит EF-записи и наоборот | Модуль в отдельной БД (готовится к выделению, урок 12) |

Параметр `shareUmbracoConnection` — в актуальной документации; в 13 LTS сигнатура `AddUmbracoDbContext` проще (`options.UseUmbracoDatabaseProvider(sp)`) ⚠️ сверяй со своей версией. Даже при общей транзакции **бизнес-реакцию** делай через outbox: handler в scope Umbraco атомарно пишет сообщение, модуль обрабатывает его отдельно и идемпотентно. Так публикация не зависит от CRM, а модуль готов к выделению.

## Практика

Модуль Applications в Umbraco-решении:

```text
src/
├─ Client.Web/                          # Umbraco host (Program.cs)
├─ Client.Core/                         # общий код сайта: view models, контроллеры страниц
└─ Modules/
   ├─ Client.Modules.Applications/       # internal домен, EF Core, features, Composer
   └─ Client.Modules.Applications.Contracts/
```

Composer модуля:

```csharp
namespace Client.Modules.Applications;

public sealed class ApplicationsComposer : IComposer
{
    public void Compose(IUmbracoBuilder builder)
    {
        // Сигнатура по docs.umbraco.com (актуальная версия, 2026-12-18); в 13 LTS — перегрузка (sp, options)
        builder.Services.AddUmbracoDbContext<ApplicationsDbContext>(
            (sp, options, connectionString, providerName) =>
            {
                if (string.IsNullOrEmpty(providerName) || string.IsNullOrEmpty(connectionString)) return;
                options.UseDatabaseProvider(providerName, connectionString);
                // ⚠️ своя таблица истории миграций в схеме модуля — через provider-specific опции
            },
            shareUmbracoConnection: true);   // outbox модуля пишется в той же транзакции, что и Umbraco

        builder.Services.AddScoped<SubmitApplicationHandler>();
        builder.Services.AddHostedService<ApplicationsOutboxDispatcher>();

        builder.AddNotificationAsyncHandler<ContentPublishedNotification, ServicePageChangedHandler>();
    }
}
```

> Одна физическая БД Umbraco, но **отдельная схема** `applications` (SQL Server поддерживает схемы). Миграции модуля — EF Core, не через Umbraco migration plans (или наоборот — выбери одно и запиши в ADR ⚠️ Umbraco migration plans удобны для деплоя через uSync-процессы, EF — для команды .NET).

ACL: контент → доменное понятие.

```csharp
internal interface IServiceCatalog
{
    ServiceOffering? Find(Guid serviceKey);
}

internal sealed record ServiceOffering(Guid Key, string Name, int MaxApplicationsPerDay, bool AcceptsApplications);

internal sealed class UmbracoServiceCatalog(IPublishedContentQuery content) : IServiceCatalog
{
    public ServiceOffering? Find(Guid serviceKey)
    {
        var page = content.Content(serviceKey);
        if (page is null || page.ContentType.Alias != "servicePage") return null;

        return new ServiceOffering(
            page.Key,
            page.Name,
            page.Value<int>("maxApplicationsPerDay"),     // алиасы свойств — только здесь
            page.Value<bool>("acceptsApplications"));
    }
}
```

> ⚠️ В Umbraco 15+ кэш публикованного контента переписан (HybridCache), и доступ через `IPublishedContentQuery`/`IPublishedContentCache` может отличаться — сверяй с docs для 17 LTS.

Notification handler — тонкий, только событие в outbox:

```csharp
internal sealed class ServicePageChangedHandler(IEFCoreScopeProvider<ApplicationsDbContext> scopes)
    : INotificationAsyncHandler<ContentPublishedNotification>
{
    public async Task HandleAsync(ContentPublishedNotification n, CancellationToken ct)
    {
        var changed = n.PublishedEntities.Where(e => e.ContentType.Alias == "servicePage").ToList();
        if (changed.Count == 0) return;

        using var scope = scopes.CreateScope();
        await scope.ExecuteWithContextAsync<Task>(async db =>
        {
            foreach (var item in changed)
                db.Outbox.Add(OutboxMessage.From(new ServiceOfferingChanged(item.Key)));
            await db.SaveChangesAsync(ct);
        });
        scope.Complete();
    }
}
```

Агрегат заявки — обычный DDD, без Umbraco-типов:

```csharp
internal sealed class Application : AggregateRoot<ApplicationId>
{
    public Guid ServiceKey { get; private set; }
    public Guid MemberKey { get; private set; }
    public ApplicationStatus Status { get; private set; }

    public static Application Submit(ServiceOffering service, Guid memberKey, int todaysCount, DateTimeOffset now)
    {
        if (!service.AcceptsApplications) throw new DomainException("Service closed for applications");
        if (todaysCount >= service.MaxApplicationsPerDay) throw new DomainException("Daily limit reached");
        var app = new Application { Id = ApplicationId.New(), ServiceKey = service.Key, MemberKey = memberKey, Status = ApplicationStatus.Submitted };
        app.Raise(new ApplicationSubmittedDomainEvent(app.Id, now));
        return app;
    }
}
```

> Лимит «не больше N в день» в примере проверяется по счётчику, переданному извне, — это не строгий инвариант при конкурентности. Если лимит жёсткий, нужен агрегат `DailyQuota(serviceKey, date)` с optimistic concurrency (урок 5).

## Грабли

> [!warning] Document type как агрегат
> «Заявка = страница в дереве контента, статус = свойство». Публикация на каждое изменение, тысячи версий, конфликты с редакторами, медленный бэкофис. Бизнес-данные — в своих таблицах.

> [!warning] Тяжёлая логика в notification handler
> Вызов CRM внутри `ContentPublishedNotification` — редактор ждёт 10 секунд или видит ошибку публикации из-за чужого API. Только outbox.

> [!warning] Алиасы свойств по всему коду
> `page.Value<string>("ctaTitle")` в доменных сервисах — UL домена загрязнён структурой контента; переименование свойства ломает бизнес-логику. Алиасы — только в ACL и view models.

> [!warning] DDD для всего сайта
> Агрегаты для «новостей» и «баннеров» — лишняя сложность. DDD только для бизнес-процессов.

> [!warning] Общая транзакция «как-нибудь»
> `AddDbContext` вместо `AddUmbracoDbContext`, или `shareUmbracoConnection: false`, — и EF `SaveChanges` с Umbraco `ContentService.Save` уже не атомарны, хотя код выглядит одинаково. Регистрацию выбирай явно и записывай в ADR; реакции всё равно делай через outbox и идемпотентность.

## 💡 Архитектор-угол

Это та часть курса, которая **сразу продаётся** в агентстве. Многие Umbraco-проекты разрастаются из «сайта» в «сайт + портал + процессы», и именно здесь проекты начинают тонуть: бизнес-логика в контроллерах и notification handlers, статусы в контенте. Предложение архитектора: «Umbraco отвечает за контент, бизнес-процессы — отдельные модули с собственными данными; интеграции — через outbox; при росте любой модуль выделяется в сервис без переписывания сайта». Это и аргумент на пресейле, и способ разделить работу: Umbraco-разработчики и backend-разработчики работают в разных модулях, не мешая друг другу. Применяй таблицу «термин → значения» из урока 1 к своему реальному проекту.

## Самопроверка

> [!question]- Почему контент в Umbraco — не доменная модель?
> Это структура для редакторов (страницы, блоки, переводы) с механикой публикации и версий; бизнес-правил и жизненных циклов в ней нет. CMS — generic subdomain.

> [!question]- Где в Umbraco-проекте DDD окупается?
> В бизнес-процессах поверх сайта: заявки, модерация, брони, оплаты, личные кабинеты, интеграции с CRM/ERP.

> [!question]- Какую роль играют notification handlers в модульной архитектуре?
> Источник событий: тонкий handler пишет сообщение в outbox; бизнес-реакция — в модуле, асинхронно и идемпотентно.

> [!question]- Зачем ACL между контентом и доменом?
> Чтобы домен не зависел от document types и алиасов: изменение контентной модели затрагивает только ACL, а не бизнес-логику.

> [!question]- Почему статус заявки нельзя хранить как свойство страницы?
> Каждое изменение = сохранение/публикация с версией, конфликты с редакторами, нагрузка на кэш и бэкофис, нет нормальных запросов и транзакций для бизнес-логики.

## Задание

- [ ] Возьми реальный (или выдуманный) Umbraco-проект агентства и нарисуй context map как на диаграмме выше: что Content, что домен, где ACL, где outbox.
- [ ] Перенеси таблицу «термин → значения» из урока 1 и для каждого термина реши: контент или домен.
- [ ] Набросай модуль `Applications` (Composer, `DbContext` со схемой, агрегат, ACL `IServiceCatalog`) — можно в отдельном Umbraco-sandbox.
- [ ] Подготовь 5-минутный питч для команды: «почему бизнес-данные не в контенте» — с примером из вашего проекта.
