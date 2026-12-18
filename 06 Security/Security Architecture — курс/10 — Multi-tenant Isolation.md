[[09 — Data Protection и приватность|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Security в CI-CD и пентест-процесс]]

# Урок 10 — Multi-tenant Isolation

> [!summary] Коротко
> В multi-tenant системе самая дорогая ошибка — **cross-tenant leak**: тенант A видит данные тенанта B. Это не обычный баг, а инцидент, который заканчивает контракт. Изоляция строится **слоями**: модель развёртывания (silo / pool / bridge), tenant context из доверенного источника, принудительная фильтрация данных (EF Core query filters **и** Row-Level Security в БД), изоляция кешей, файлов, ключей, очередей и — новое — **RAG-индексов и памяти AI-агентов**. Правило: изоляция, зависящая от того, что разработчик не забудет `Where(x => x.TenantId == ...)`, — не изоляция.

## Цель

Уметь выбрать модель изоляции для SaaS/мульти-клиентского продукта, реализовать её в ASP.NET Core + EF Core + SQL с двумя независимыми слоями и проверить её тестами.

## Термины

- **Tenant** — клиент-организация со своими пользователями и данными.
- **Silo** — у тенанта отдельный стек/БД; **pool** — общие ресурсы, разделение по `TenantId`; **bridge** — смешанная модель (общий compute, отдельные БД).
- **Tenant context** — для текущего запроса известно, какой тенант, из доверенного источника.
- **RLS (Row-Level Security)** — фильтрация строк на уровне СУБД политикой.
- **Noisy neighbor** — один тенант съедает общие ресурсы.
- **Security trimming** — фильтрация результатов поиска по правам пользователя/тенанта.
- **Cell-based architecture** — система из независимых «ячеек», каждая обслуживает подмножество тенантов.

## Теория

### Модели изоляции

| Модель | Изоляция | Стоимость/операции | Когда |
|---|---|---|---|
| **Silo** (стек на тенанта) | Максимальная, blast radius = 1 тенант | Дорого, N деплоев, N миграций | Регулируемые клиенты, enterprise, «данные клиента не должны лежать рядом» в контракте |
| **Bridge** (общий app, БД на тенанта) | Сильная для данных | Средне: пул БД (Azure SQL elastic pool), миграции по всем | Типичный B2B SaaS среднего размера |
| **Pool** (всё общее, `TenantId`) | Логическая, держится на коде и RLS | Дёшево, просто масштабировать | Много мелких тенантов, B2C-подобный SaaS |
| **Tiered** | Pool для free/standard, silo для premium | Сложнее, но гибко | Зрелый SaaS |

Агентские проекты часто — **не SaaS**, а один клиент на один деплой (естественный silo). Multi-tenancy появляется, когда агентство делает **продукт** для нескольких клиентов (портал для сети клиник, платформа для муниципалитетов) или когда один клиент — холдинг с изолированными брендами. Umbraco multisite (несколько корневых узлов + start nodes для групп редакторов) — это разграничение **редактирования**, а не изоляция данных: все сайты в одной БД и одном процессе.

### Слои изоляции в pool-модели

```mermaid
flowchart TB
    REQ[Запрос] --> TC[Tenant context<br/>из claim токена tid,<br/>НЕ из заголовка/параметра]
    TC --> AUTHZ[Авторизация: пользователь<br/>принадлежит тенанту]
    AUTHZ --> EF[EF Core global query filter<br/>TenantId == ctx]
    EF --> RLS[SQL Row-Level Security<br/>SESSION_CONTEXT tenant_id]
    TC --> CACHE[Кеш: ключ с префиксом тенанта]
    TC --> BLOB[Файлы: контейнер/префикс тенанта,<br/>SAS/IAM только на него]
    TC --> KEYS[Ключи шифрования:<br/>DEK/CMK на тенанта]
    TC --> AI[AI: фильтр тенанта в retrieval,<br/>память агента по тенанту]
    TC --> RL[Rate limits / квоты<br/>на тенанта]
```

Два слоя для данных — **EF query filter** (удобство, первая линия) и **RLS** (страховка на уровне СУБД, срабатывает даже при сыром SQL, `IgnoreQueryFilters()` или ошибке в коде).

### Tenant context: откуда брать

- ✅ Claim в проверенном токене (`tid`, `tenant_id`), выданный IdP после аутентификации.
- ✅ Поддомен/host — только если он **сверяется** с claim пользователя.
- ❌ Заголовок `X-Tenant-Id` или параметр в query без проверки принадлежности — классический BOLA на уровне тенанта.

### AI и multi-tenancy

- **RAG**: один индекс с фильтром `tenant_id` в каждом запросе (фильтр добавляет сервер, не модель!) или индекс/namespace на тенанта. Фильтрация **после** retrieval или «попросить модель не показывать» — не изоляция.
- **Память агента / история чата** — ключ по тенанту и пользователю.
- **Fine-tuning / кеш ответов** — без смешивания данных тенантов.
- **Квоты токенов** на тенанта (denial of wallet).

## Практика

Tenant context + EF Core query filter:

```csharp
public interface ITenantContext { Guid TenantId { get; } }

public sealed class ClaimsTenantContext(IHttpContextAccessor http) : ITenantContext
{
    public Guid TenantId => Guid.TryParse(http.HttpContext?.User.FindFirstValue("tenant_id"), out var id)
        ? id : throw new UnauthorizedAccessException("No tenant"); // fail closed (A10)
}

public sealed class PortalDb(DbContextOptions<PortalDb> o, ITenantContext tenant) : DbContext(o)
{
    public DbSet<Order> Orders => Set<Order>();

    protected override void OnModelCreating(ModelBuilder b)
    {
        b.Entity<Order>().HasQueryFilter(x => x.TenantId == tenant.TenantId);
        b.Entity<Order>().HasIndex(x => new { x.TenantId, x.Id });
    }

    public override Task<int> SaveChangesAsync(CancellationToken ct = default)
    {
        foreach (var e in ChangeTracker.Entries<ITenantOwned>())
        {
            if (e.State == EntityState.Added) e.Entity.TenantId = tenant.TenantId;
            else if (e.Entity.TenantId != tenant.TenantId)
                throw new InvalidOperationException("Cross-tenant write blocked");
        }
        return base.SaveChangesAsync(ct);
    }
}
```

RLS в SQL Server/Azure SQL — второй слой:

```sql
CREATE SCHEMA sec;
GO
CREATE FUNCTION sec.fn_tenant_predicate(@TenantId uniqueidentifier)
RETURNS TABLE WITH SCHEMABINDING AS
RETURN SELECT 1 AS ok
WHERE @TenantId = CAST(SESSION_CONTEXT(N'tenant_id') AS uniqueidentifier);
GO
CREATE SECURITY POLICY sec.TenantPolicy
  ADD FILTER PREDICATE sec.fn_tenant_predicate(TenantId) ON dbo.Orders,
  ADD BLOCK  PREDICATE sec.fn_tenant_predicate(TenantId) ON dbo.Orders AFTER INSERT
  WITH (STATE = ON);
```

Установка `SESSION_CONTEXT` на каждом открытии соединения — через EF Core interceptor:

```csharp
public sealed class TenantSessionInterceptor(ITenantContext tenant) : DbConnectionInterceptor
{
    public override async Task ConnectionOpenedAsync(DbConnection conn, ConnectionEndEventData data, CancellationToken ct = default)
    {
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "EXEC sp_set_session_context @key = N'tenant_id', @value = @t, @read_only = 1;";
        var p = cmd.CreateParameter(); p.ParameterName = "@t"; p.Value = tenant.TenantId; cmd.Parameters.Add(p);
        await cmd.ExecuteNonQueryAsync(ct);
    }
}
// builder.Services.AddDbContext<PortalDb>((sp, o) => o.UseSqlServer(cs).AddInterceptors(sp.GetRequiredService<TenantSessionInterceptor>()));
```

`@read_only = 1` не даёт коду в той же сессии переписать тенанта. ⚠️ Проверь поведение с connection pooling: контекст сессии сбрасывается при `sp_reset_connection`, interceptor на `ConnectionOpened` устанавливает его заново.

Тест изоляции — обязательный в CI:

```csharp
[Fact]
public async Task Tenant_B_cannot_read_or_list_orders_of_tenant_A()
{
    var orderA = await SeedOrder(tenant: TenantA);
    var clientB = CreateClientFor(tenant: TenantB, user: "b-admin");

    Assert.Equal(HttpStatusCode.NotFound, (await clientB.GetAsync($"/orders/{orderA.Id}")).StatusCode);
    var list = await clientB.GetFromJsonAsync<OrderDto[]>("/orders");
    Assert.DoesNotContain(list!, o => o.Id == orderA.Id);
}
```

## Грабли

> [!warning] `IgnoreQueryFilters()` в отчётах и админке
> Удобно для «суперадмина», но это ровно та дыра, через которую уходит cross-tenant leak. Используй отдельный контекст/роль с аудитом; RLS ловит ошибку.

> [!warning] Кеш без тенанта в ключе
> `cache.GetOrCreate($"order:{id}")` — тенант B получит закешированный ответ для A, если угадает id. Префикс тенанта в каждом ключе, лучше — обёртка, которая добавляет его сама.

> [!warning] Фоновые задачи без tenant context
> Hangfire/TickerQ job выполняется вне HTTP-запроса: `ITenantContext` пуст или, хуже, «последний». Тенант передаётся в параметрах job и устанавливается явно.

> [!warning] Фильтр тенанта в RAG делает LLM
> «Отвечай только по документам тенанта X» в промпте — не контроль доступа. Фильтр — в запросе к индексу, на сервере.

## 💡 Архитектор-угол

Модель изоляции — одно из самых **необратимых** решений SaaS: перейти с pool на silo после запуска = миграция всех данных. Решай её в ADR с участием бизнеса: что обещано в контрактах, какие клиенты потребуют отдельную БД, сколько стоит каждый вариант при 10/100/1000 тенантах. Хороший компромисс для агентского продукта — **bridge** (общий код, БД на тенанта в elastic pool) с возможностью вынести премиум-клиента в silo. AWS SaaS Lens (Well-Architected) — хороший источник терминов и паттернов для таких обсуждений.

## Самопроверка

> [!question]- Чем silo, bridge и pool отличаются по изоляции и стоимости?
> Silo — отдельный стек, максимальная изоляция и стоимость; bridge — общий compute, отдельные БД; pool — всё общее, изоляция логическая (код + RLS), самый дешёвый.

> [!question]- Откуда безопасно брать tenant context?
> Из claim проверенного токена; host/поддомен — только со сверкой с принадлежностью пользователя; никогда из непроверенного заголовка/параметра.

> [!question]- Зачем RLS, если есть EF Core query filter?
> Второй независимый слой: защищает при сыром SQL, `IgnoreQueryFilters`, ошибке в коде или другом клиенте БД (отчёты, скрипты).

> [!question]- Является ли Umbraco multisite изоляцией тенантов?
> Нет: это разграничение прав редакторов по деревьям контента; данные и процесс общие.

> [!question]- Как изолировать тенантов в RAG?
> Обязательный серверный фильтр по `tenant_id` в каждом запросе к индексу или отдельный индекс/namespace на тенанта; плюс изоляция памяти и квот.

## Задание

- [ ] Представь, что Agency Portal становится продуктом для 30 клиник: напиши `docs/security/adr-002-tenancy.md` с выбором модели и стоимостью для 10/100 тенантов.
- [ ] Реализуй в лабе tenant context, query filter, контроль записи и RLS с interceptor.
- [ ] Добавь тест изоляции (чтение, список, запись, поиск RAG) и сделай его обязательным в CI.
- [ ] Проверь все кеш-ключи и фоновые задачи на наличие тенанта.
