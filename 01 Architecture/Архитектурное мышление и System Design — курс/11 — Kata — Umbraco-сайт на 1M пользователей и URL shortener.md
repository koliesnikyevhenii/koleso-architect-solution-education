[[10 — Fitness functions и architecture tests|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Kata — Notification platform и RAG platform]]

# Урок 11 — Kata: Umbraco-сайт на 1M пользователей и URL shortener

> [!summary] Коротко
> **Architecture kata** (Ted Neward) — тренировка на задаче с ограниченным временем: требования → решение → защита. Две каты урока — две классические **read-heavy** системы. **Ката 1** — твой домен: Umbraco-сайт, который должен пережить 1M пользователей в день и пики TV-кампаний; ответ — не «больше серверов», а **слои кэша, разделение backoffice и публичных инстансов по модели Umbraco load balancing, асинхронные края**. **Ката 2** — URL shortener, канонический system design: генерация ключей, хранилище key-value, кэш, аналитика в cold path. Обе проходят по методу урока 4 за 60–75 минут каждая.

## Цель

Применить метод (урок 4), оценки (урок 3), стили (урок 9) и ADR (урок 6) к двум задачам; выработать привычку **сначала цифры, потом компоненты**; знать специфику масштабирования Umbraco на Azure App Service.

## Термины

- **SchedulingPublisher / Subscriber** — роли серверов Umbraco в load-balanced схеме: один сервер с backoffice и фоновыми задачами, остальные — публичные «подписчики», применяющие cache instructions из БД.
- **Cache instructions** — очередь в БД Umbraco, через которую публичные инстансы узнают об изменениях контента.
- **Output cache** — кэш готового HTTP-ответа в ASP.NET Core (`AddOutputCache`), с тегами для инвалидации.
- **Cache stampede (thundering herd)** — массовый промах кэша → все запросы бьют в origin.
- **Base62** — кодирование [0-9a-zA-Z]; 7 символов ≈ 3.5 трлн ключей.
- **Hot key** — ключ, на который приходится непропорционально много запросов.

## Теория

### Ката 1 — Umbraco-сайт на 1M пользователей/день

**Требования (шаг 1).** Корпоративный сайт + кампании, 2 языка, личного кабинета нет, формы → CRM, поиск по сайту. QA: p95 ≤ 300 мс в пике, 99.9% для публичной части, редакторы видят публикацию на сайте ≤ 1–2 мин, бюджет ограничен.

**Оценки (шаг 2).** 1M DAU × 4 стр. = 4M просмотров/день → ~46 RPS среднее, пик TV ×30 → **~1400 RPS** HTML. Формы ~0.5% → 20 тыс./день → 0.2 RPS записи. Медиа: 4M × 1.2 МБ ≈ **5 ТБ/день egress** без CDN — главная статья расходов. Контент: 10 тыс. страниц, hot set < 1 ГБ.

**Ключевое наблюдение:** анонимные страницы одинаковы для всех → read-heavy с cache hit ratio 90–98% достижим. Задача — **не допустить 1400 RPS до Umbraco**.

```mermaid
flowchart LR
    U((1M users)) --> FD[Front Door / CDN<br/>WAF, кэш HTML 1–5 мин,<br/>медиа 30 д]
    FD -->|~5% промахов| PUB[Public Umbraco<br/>Subscriber × 2..N<br/>App Service, autoscale]
    PUB --> OC[Output cache<br/>+ published content cache]
    PUB --> SQL[(Azure SQL)]
    ED((Редакторы)) --> BO[Backoffice Umbraco<br/>SchedulingPublisher × 1]
    BO --> SQL
    BO -. cache instructions .-> SQL
    SQL -. poll .-> PUB
    BO --> BLOB[(Blob media)]
    FD --> BLOB
    PUB -->|формы| API[Integration API] --> SB[[Service Bus]] --> CRM[CRM]
    BO -->|publish → purge| FD
```

**Решения (шаги 5–7):**

| # | Решение | Почему | Цена |
|---|---|---|---|
| 1 | Front Door: кэш анонимного HTML (1–5 мин) + медиа (долго, версионные URL) | Снимает 90–98% нагрузки и egress | Свежесть: редактор ждёт до TTL или purge |
| 2 | Разделить **backoffice (1 инстанс, SchedulingPublisher)** и **public (N Subscribers)** — 2 App Service plans | Документированная схема Umbraco для Azure Web Apps; backoffice в этой схеме **не масштабируется out**, public — да | Два деплоя; публикация доходит до public с задержкой (instructions) |
| 3 | Purge CDN по событию публикации (notification handler → Front Door purge API по пути) | Сокращает «окно несвежести» | Purge — async, лимиты API ⚠️ |
| 4 | Output cache на public-инстансах с тегами по content id | Защита origin при промахах CDN, анти-stampede | Инвалидация по `ContentCacheRefresher` |
| 5 | Персонализация — **на клиенте** (Nuxt/JS) или через отдельный API, не в HTML | Иначе HTML некэшируем | Доп. запрос с клиента |
| 6 | Формы → Integration API → outbox → Service Bus | Запись не зависит от CRM (ADR-0003) | Eventual consistency |
| 7 | Поиск: Examine на каждом инстансе (`TempFileSystemDirectoryFactory` на public, `SyncedTempFileSystemDirectoryFactory` на backoffice) или вынос в Azure AI Search при сложном поиске | Examine локален, не требует сервиса | Индекс перестраивается на каждом инстансе при старте |

> С Umbraco 17 документация описывает и вариант **load-balanced backoffice** (нужны backplane SignalR, `LoadBalanceIsolatedCaches()`), но для сайта с несколькими редакторами схема «1 backoffice + N public» проще и достаточна (проверено по docs.umbraco.com 2026-12-18).

**Отказы (шаг 6):** SQL недоступен → public продолжает отдавать из published cache и CDN (чтение), backoffice — недоступен; Front Door недоступен → редкость, DNS-fallback на App Service — ADR «принимаем риск». Кампания ×50 → autoscale public по CPU + pre-warm (scale out заранее по календарю кампаний).

### Ката 2 — URL shortener

**Требования.** Создать короткую ссылку (опционально — свой alias, TTL), редирект, базовая аналитика кликов. QA: редирект p99 ≤ 50 мс, 99.99% на редиректах, создание — 99.9%.
**Оценки.** 100M новых ссылок/мес → ~40 RPS записи; read:write 100:1 → **~4000 RPS** редиректов, пик ×5 = 20 000. Хранение: 100M × 12 мес × 5 лет × ~500 Б ≈ **3 ТБ**.
**API.** `POST /links {url, alias?, expiresAt?}` → `201 {shortUrl}`; `GET /{key}` → `301/302 Location`; `GET /links/{key}/stats`.

```mermaid
flowchart LR
    C((Клиент)) --> EDGE[CDN / edge<br/>кэш 301 для популярных]
    EDGE --> R[Redirect service<br/>stateless × N]
    R --> RC[(Redis cache<br/>hot keys)]
    R --> KV[(Key-value store<br/>DynamoDB / Cosmos DB)]
    R -. click event .-> Q[[Event Hubs / Kinesis]] --> AN[Аналитика<br/>batch → ClickHouse/Data Lake]
    W((Создатель)) --> A[Create API] --> KG[Key generation<br/>range allocator]
    A --> KV
```

**Ключевые решения:**
- **Генерация ключа:** hash(url) + усечение → коллизии и детерминированность (одинаковый URL — одинаковый ключ, что не всегда нужно). Лучше: **счётчик с выдачей диапазонов** (каждый инстанс берёт блок по 10 000 id из БД/Redis `INCRBY`) → Base62. Предсказуемость ключей → если критично, перемешать (Feistel/шифрование id).
- **301 vs 302:** 301 кэшируется браузером → меньше нагрузки, **теряем аналитику повторных кликов**. 302 — наоборот. Это trade-off, а не «правильный ответ» — ADR.
- **Хранилище:** доступ строго по ключу, 3 ТБ, высокая доступность → key-value (DynamoDB — естественно для AWS-first, Cosmos DB — Azure). Реляционная БД тоже справится на этих объёмах с партиционированием, но key-value проще масштабировать.
- **Аналитика — cold path:** клик → событие в поток, без влияния на латентность редиректа.

## Практика

Генерация ключа с выдачей диапазонов (Ката 2):

```csharp
public sealed class RangeKeyGenerator(IDatabase redis) // StackExchange.Redis
{
    private const int BlockSize = 10_000;
    private long _next, _end; // [next, end)
    private readonly SemaphoreSlim _lock = new(1, 1);
    private const string Alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";

    public async ValueTask<string> NextKeyAsync()
    {
        await _lock.WaitAsync();
        try
        {
            if (_next >= _end)
            {
                _end = await redis.StringIncrementAsync("links:id-seq", BlockSize); // атомарно резервируем блок
                _next = _end - BlockSize;
            }
            return ToBase62(_next++);
        }
        finally { _lock.Release(); }
    }

    private static string ToBase62(long value)
    {
        Span<char> buf = stackalloc char[11];
        int i = buf.Length;
        do { buf[--i] = Alphabet[(int)(value % 62)]; value /= 62; } while (value > 0);
        return new string(buf[i..]);
    }
}
```

Инвалидация output cache при публикации в Umbraco (Ката 1, ⚠️ имена notification/payload сверить с версией Umbraco):

```csharp
public sealed class PurgeOnPublish(IOutputCacheStore store, IFrontDoorPurger purger)
    : INotificationAsyncHandler<ContentPublishedNotification>
{
    public async Task HandleAsync(ContentPublishedNotification n, CancellationToken ct)
    {
        foreach (var content in n.PublishedEntities)
        {
            await store.EvictByTagAsync($"content-{content.Key}", ct); // локально; на других инстансах — через ICacheRefresher/instructions
            await purger.EnqueuePurgeAsync(content.Key, ct);           // Front Door purge — асинхронно, с батчингом
        }
    }
}
// Composer: builder.AddNotificationAsyncHandler<ContentPublishedNotification, PurgeOnPublish>();
```

Конфигурация public-инстансов (проверено по docs.umbraco.com, раздел *Load Balancing Azure Web Apps*; путь ключа Examine отличается между версиями — в v13 `Umbraco:CMS:Examine`, в новых docs `Umbraco:CMS:Search:Examine` ⚠️):

```json
{
  "Umbraco": {
    "CMS": {
      "Hosting": { "LocalTempStorageLocation": "EnvironmentTemp" },
      "Examine": { "LuceneDirectoryFactory": "TempFileSystemDirectoryFactory" }
    }
  }
}
```

Роль сервера задаётся явно: `builder.SetServerRegistrar<SubscriberServerRoleAccessor>()` на public, `SchedulingPublisherServerRoleAccessor` — на backoffice.

## Грабли

> [!warning] Cookie/заголовки ломают кэш CDN
> Один `Set-Cookie` (анти-forgery, A/B-тест, аналитика) на анонимной странице — и Front Door её не кэширует. Проверяй `Cache-Control` и `Vary` fitness-тестом.

> [!warning] Масштабировать backoffice out
> В схеме SchedulingPublisher/Subscriber backoffice должен быть **одним** инстансом; autoscale на его plan приводит к проблемам с фоновыми задачами и кэшем.

> [!warning] Stampede после purge
> Purge всего сайта перед кампанией = 1400 RPS в холодный origin. Purge точечно, прогревай критичные URL, используй output cache с блокировкой генерации.

> [!warning] Аналитика в hot path shortener'а
> Синхронный INSERT клика на каждый редирект убивает p99 и связывает доступность редиректа с БД аналитики.

## 💡 Архитектор-угол

Ката 1 — готовый **pre-sales-ответ** на «выдержит ли сайт рекламную кампанию»: цифры, схема, 5–7 ADR, смета трёх сценариев. Оформи её один раз как **референсную архитектуру агентства** для Umbraco на Azure — и переиспользуй. Больше реальных граблей роста — в [[dotnet-performance-tips-1m-users]], кэш-стратегии — в [[Caching Patterns — архитектура и согласованность]] и [[Redis — обучающий гайд]].

## Самопроверка

> [!question]- Почему главная мера для CMS-сайта на 1M пользователей — CDN, а не autoscale?
> Анонимные страницы одинаковы и кэшируемы; CDN снимает 90–98% запросов и основную часть egress (медиа), сокращает латентность и стоит дешевле инстансов. Autoscale — вторая линия для промахов кэша.

> [!question]- Как устроено распространение изменений контента в load-balanced Umbraco?
> Backoffice (SchedulingPublisher) пишет изменения в БД и ставит cache instructions в очередь; Subscriber-инстансы опрашивают её и обновляют свой кэш и индексы. Возможна небольшая задержка — это ожидаемо.

> [!question]- Почему в URL shortener генерацию ключей делают диапазонами, а не hash?
> Hash требует обработки коллизий и детерминирован; глобальный счётчик на каждый запрос — bottleneck. Выдача диапазонов (INCRBY блока) даёт уникальность без координации на каждый ключ.

> [!question]- 301 или 302 для shortener?
> 301 кэшируется браузерами и снижает нагрузку, но теряет аналитику повторных кликов и усложняет смену цели; 302 — каждый клик доходит до сервиса. Выбор зависит от того, продаёт ли продукт аналитику — фиксируется в ADR.

> [!question]- Что делает HTML-страницу некэшируемой на CDN?
> Set-Cookie, персонализированный контент в HTML, `Cache-Control: private/no-store`, `Vary` по заголовкам с высокой кардинальностью, query-string без нормализации.

## Задание

- [ ] Пройти Кату 1 **для своей системы** с цифрами из `estimates.md`: схема, 5–7 решений, 3 отказа. Сравнить с текущим as-is и записать разрыв.
- [ ] Проверить в проде: кэширует ли CDN/прокси анонимные страницы (заголовки ответа, `X-Cache`). Если нет — найти причину.
- [ ] Пройти Кату 2 за 60 минут на Miro, затем сравнить со схемой выше; записать 2 решения как ADR (генерация ключей, 301/302).
- [ ] Добавить в лабораторию ADR «Caching strategy: CDN + output cache + purge on publish» (или обоснованную альтернативу).
