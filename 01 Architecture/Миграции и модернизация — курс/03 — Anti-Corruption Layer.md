[[02 — Strangler Fig и Branch by Abstraction|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — .NET Framework → .NET]]

# Урок 3 — Anti-Corruption Layer

> [!summary] Коротко
> Новая система неизбежно разговаривает со старой: читает её данные, вызывает её API, получает её события. Если делать это напрямую, модель legacy (странные имена, флаги-строки, `Status = 7`, таблица `tblCustomer2`) **протекает** в новый код — и через год новое так же трудно менять, как старое. **Anti-Corruption Layer (ACL)** — слой трансляции, который изолирует новую доменную модель от модели legacy. Это единственное место, где разрешено знать, как устроено старое.

## Цель

Понимать, когда ACL нужен (и когда это overkill), из чего он состоит (facade, adapter, translator), где его размещать в strangler-миграции и как реализовать его в .NET — включая трансляцию событий и тестирование.

## Термины

- **Anti-Corruption Layer** (Eric Evans, DDD, 2003) — граница, переводящая модель одного bounded context в модель другого.
- **Translator / mapper** — чистая функция «legacy DTO → доменная модель» и обратно.
- **Adapter** — реализация порта новой системы поверх технологии legacy (SQL, SOAP, WCF, файлы).
- **Facade** — упрощённый интерфейс к запутанному API legacy.
- **Conformist** — противоположность ACL: новая система просто принимает модель upstream как есть.
- **Open Host Service / Published Language** — upstream сам публикует стабильный контракт; ACL тогда тоньше.
- **Contract test** — тест, фиксирующий ожидания от внешней системы.

## Теория

### Где ACL в карте контекстов

```mermaid
flowchart LR
    subgraph New[Новая система — Account context]
      D[Доменная модель<br/>Customer, Email, Tier]
      P[Порт<br/>ICustomerDirectory]
    end
    subgraph ACL[Anti-Corruption Layer]
      A[Adapter<br/>SQL / WCF / HTTP]
      T[Translator]
      E[Event translator]
    end
    subgraph Legacy[Legacy LegacyPortal]
      DB[(tblCustomer2<br/>CustFlags varchar)]
      WS[SOAP CustomerService.asmx]
      CDC[Изменения в БД / triggers]
    end
    D --> P --> A
    A --> T
    A --> DB
    A --> WS
    CDC --> E --> D
```

Это прямое применение context mapping из [[DDD и модульный монолит — курс/04 — Bounded contexts и context mapping|урока о bounded contexts]]: legacy — upstream с моделью, которую нельзя поменять; новая система — downstream, который не хочет быть Conformist.

### Из чего состоит ACL

| Часть | Ответственность | Пример |
|---|---|---|
| Port (в домене) | Что нужно новой системе, на её языке | `ICustomerDirectory.FindByEmail(Email)` |
| Adapter | Как достать это из legacy | SQL к `tblCustomer2`, вызов `.asmx` |
| Translator | Перевод моделей и кодов | `CustFlags = "VG"` → `Tier.Gold, IsVerified = true` |
| Error mapping | Перевод ошибок и таймаутов | SOAP Fault → доменный `CustomerNotFound` / retryable |
| Event translator | Перевод изменений legacy в доменные события | строка в `tblCustomer2` изменилась → `CustomerTierChanged` |

### Когда ACL нужен, а когда нет

- **Нужен:** модель legacy плохая или чужая; новая система — надолго; интеграция живёт дольше пары месяцев; несколько потребителей одной legacy-модели.
- **Можно Conformist:** временный срез на 2–3 месяца; модель upstream хорошая (например, стабильный внешний API Stripe); стоимость трансляции больше выгоды.
- **Overkill:** CRUD-прокси без логики. Тогда хватит DTO-маппинга на границе.

### Направления трансляции

ACL работает в обе стороны: чтение (legacy → новое) и запись (новое → legacy, пока legacy остаётся источником истины). Запись опаснее: новая система должна соблюдать инварианты, о которых legacy «знает» только через триггеры и хранимки. Пока источник истины — legacy, все записи идут **через** его API или хранимые процедуры, а не прямым `INSERT`.

### Events через ACL

Когда legacy не умеет публиковать события, их получают так:
1. **Transactional outbox в legacy** (если можно менять код) — см. [[Transactional Outbox]].
2. **CDC** (Change Data Capture SQL Server / Debezium) — изменения строк превращаются в поток, ACL переводит «строку изменилась» в доменное событие.
3. **Polling** по `UpdatedAt` / `rowversion` — просто, но с задержкой и нагрузкой.

Событие на выходе ACL — уже на языке нового контекста, с идемпотентным ключом ([[Idempotency]]).

## Практика

### Port + adapter + translator

```csharp
// Domain (новая система)
public readonly record struct Email(string Value);
public enum Tier { Standard, Silver, Gold }
public sealed record Customer(Guid Id, Email Email, string DisplayName, Tier Tier, bool IsVerified);

public interface ICustomerDirectory
{
    Task<Customer?> FindByEmailAsync(Email email, CancellationToken ct);
}

// ACL — единственное место, где знают про tblCustomer2
internal sealed record LegacyCustomerRow(int CustID, string EMail, string FName, string LName, string? CustFlags, Guid? ExtKey);

internal static class LegacyCustomerTranslator
{
    public static Customer ToDomain(LegacyCustomerRow row)
    {
        var flags = row.CustFlags ?? string.Empty;
        var tier = flags.Contains('G') ? Tier.Gold
                 : flags.Contains('S') ? Tier.Silver
                 : Tier.Standard;

        return new Customer(
            Id: row.ExtKey ?? DeterministicGuid.From($"legacy-customer:{row.CustID}"),
            Email: new Email(row.EMail.Trim().ToLowerInvariant()),
            DisplayName: $"{row.FName} {row.LName}".Trim(),
            Tier: tier,
            IsVerified: flags.Contains('V'));
    }
}

internal sealed class LegacyCustomerDirectory(SqlConnection connection) : ICustomerDirectory
{
    public async Task<Customer?> FindByEmailAsync(Email email, CancellationToken ct)
    {
        const string sql = """
            SELECT TOP 1 CustID, EMail, FName, LName, CustFlags, ExtKey
            FROM dbo.tblCustomer2 WITH (NOLOCK) -- ⚠️ осознанно: только для чтения профиля, см. Грабли
            WHERE EMail = @email AND IsDeleted = 0
            """;
        var row = await connection.QuerySingleOrDefaultAsync<LegacyCustomerRow>(
            new CommandDefinition(sql, new { email = email.Value }, cancellationToken: ct));
        return row is null ? null : LegacyCustomerTranslator.ToDomain(row);
    }
}
```

`DeterministicGuid.From` — UUID v5 (name-based) поверх старого `int`-ключа: у клиента появляется стабильный идентификатор нового мира без изменения legacy-схемы.

### Регистрация — модуль ACL отдельно

```csharp
public static class LegacyAclModule
{
    public static IServiceCollection AddLegacyAcl(this IServiceCollection services, IConfiguration cfg)
    {
        services.AddScoped(_ => new SqlConnection(cfg.GetConnectionString("Legacy")));
        services.AddScoped<ICustomerDirectory, LegacyCustomerDirectory>();
        return services;
    }
}
```

Проект `Modern.Acl.Legacy` — **единственный**, кто ссылается на `Microsoft.Data.SqlClient` и знает строку подключения к legacy. Архитектурный тест (NetArchTest / ArchUnitNET) это фиксирует:

```csharp
[Fact]
public void Domain_must_not_depend_on_legacy_acl()
{
    var result = Types.InAssembly(typeof(Customer).Assembly)
        .Should().NotHaveDependencyOn("Modern.Acl.Legacy")
        .GetResult();
    Assert.True(result.IsSuccessful);
}
```

### Contract / characterization тесты транслятора

```csharp
[Theory]
[InlineData("VG", Tier.Gold, true)]
[InlineData("S", Tier.Silver, false)]
[InlineData(null, Tier.Standard, false)]
[InlineData(" V ", Tier.Standard, true)] // реальный мусор из прода
public void Flags_are_translated(string? flags, Tier tier, bool verified)
{
    var c = LegacyCustomerTranslator.ToDomain(new(1, " A@B.com ", "Ann", "Lee", flags, null));
    Assert.Equal(tier, c.Tier);
    Assert.Equal(verified, c.IsVerified);
    Assert.Equal("a@b.com", c.Email.Value);
}
```

Тестовые данные берите из **реального** прода (обезличенные): именно там живут `" V "`, пустые строки и `NULL`, которые ломают трансляцию.

## Грабли

> [!warning] ACL, который «протекает» обратно
> Как только `LegacyCustomerRow` или `CustFlags` появляются в сигнатурах доменного кода, ACL перестал работать. Внешние типы — `internal` в проекте ACL.

> [!warning] Запись в legacy в обход её правил
> Прямой `INSERT` в таблицу legacy пропускает триггеры, хранимки и аудит. Пока legacy — источник истины, пишите через её API или процедуры.

> [!warning] `NOLOCK` по привычке
> Грязное чтение допустимо для отображения профиля, но не для решений (цены, баланс, права). Каждое `NOLOCK` в ACL — осознанное и задокументированное.

> [!warning] ACL как вечный слой
> ACL — временная конструкция стратегии strangler. Когда данные переехали (урок 6), адаптер меняется на нативный репозиторий, а транслятор удаляется. Запланируйте это.

> [!warning] Синхронный ACL на горячем пути
> Если каждый запрос нового приложения синхронно ходит в legacy, latency и доступность нового ≤ legacy. Для чтения — кеш или локальная проекция по событиям.

## 💡 Архитектор-угол

ACL — это **договор о границе ответственности**, а не просто маппер. Хорошо сформулированный порт (`ICustomerDirectory`) позже позволит сменить реализацию на новую БД, внешний CRM или SaaS без изменений в домене. В оценках (урок 7) ACL часто забывают — а это 10–20% работы strangler-среза: адаптер, трансляция кодов, ошибки, тесты на грязных данных, события. Отдельной строкой в смете он защищает и сроки, и качество.

## Самопроверка

> [!question]- Чем ACL отличается от обычного DTO-маппинга?
> ACL переводит **модель и смысл** (коды, флаги, инварианты, ошибки, события), изолирует технологию legacy за портом нового домена и является единственным местом, знающим об устройстве legacy. DTO-маппинг — лишь перекладывание полей.

> [!question]- Когда допустимо быть Conformist?
> Когда интеграция временная, модель upstream хорошая и стабильная или стоимость трансляции выше выгоды — например, короткоживущий срез strangler или качественный внешний API.

> [!question]- Как получать события из legacy, не умеющей их публиковать?
> Outbox в legacy (если код можно менять), CDC по таблицам или polling по `rowversion`/`UpdatedAt`; ACL переводит изменения строк в доменные события с идемпотентным ключом.

> [!question]- Почему запись в legacy опаснее чтения?
> Инварианты legacy часто живут в триггерах, хранимках и коде приложения; прямая запись их обходит и ломает данные. Пока legacy — источник истины, писать нужно через её API.

> [!question]- Как не дать ACL «протечь»?
> Внешние типы — `internal`, отдельный проект, архитектурные тесты на зависимости, порты описаны на языке нового домена.

## Задание

- [ ] Создайте проект `Modern.Acl.Legacy` и порт `ICustomerDirectory` для среза `/account/profile` из урока 2.
- [ ] Выгрузите 50 реальных (обезличенных) строк `tblCustomer2` и напишите characterization-тесты транслятора.
- [ ] Добавьте архитектурный тест «домен не зависит от ACL».
- [ ] Опишите в `docs/modernization/03-acl.md`, когда ACL будет удалён и что для этого нужно.
