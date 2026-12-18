[[09 — Multi-tenancy данных|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — OLTP vs OLAP и lakehouse]]

# Урок 10 — Data lifecycle, PII, retention и GDPR

> [!summary] Коротко
> Персональные данные нельзя «просто удалить» в системе, где есть реплики, CDC, проекции, поисковый индекс, lakehouse, векторы для RAG, логи и бэкапы. Архитектурный ответ: **знать, где PII живёт** (классификация + инвентаризация), **минимизировать** (не копировать PII в производные хранилища без нужды), **ограничить срок** (retention schedule, исполняемый кодом) и **уметь стереть насквозь** (erasure workflow с распространением по всем копиям, crypto-shredding там, где физическое удаление невозможно). ⏱️ ~2 ч.

> [!warning] Не юридическая консультация
> Урок описывает инженерную сторону. Сроки хранения, правовые основания и применимое право (GDPR, израильский Закон о защите приватности с Поправкой 13, отраслевые требования) определяет юрист/DPO клиента. ⚠️ Детали Поправки 13 (вступила в силу в августе 2025) не проверялись по первоисточнику.

## Цель

Уметь построить data inventory и retention schedule для системы, спроектировать erasure workflow через все производные копии и встроить защиту PII в .NET-код (классификация, шифрование, редакция логов).

## Термины

- **PII / personal data** — любые данные, относящиеся к идентифицируемому человеку (email, телефон, IP, cookie id, адрес, история заказов).
- **Special categories** — здоровье, биометрия, религия и т.п. (GDPR ст. 9) — повышенные требования.
- **Data subject** — человек, чьи это данные. **Controller / processor** — кто определяет цели обработки / кто обрабатывает по поручению (агентство чаще processor).
- **Data inventory / RoPA** — реестр: какие данные, где, зачем, сколько хранятся (Records of Processing Activities, ст. 30).
- **Retention schedule** — срок хранения по категориям данных и что происходит по истечении.
- **Storage limitation** — принцип: хранить не дольше, чем нужно для цели (ст. 5(1)(e)).
- **Right to erasure** — право на удаление (ст. 17), с исключениями (бухгалтерия, юридические обязательства).
- **Pseudonymization vs anonymization** — замена идентификаторов с возможностью обратного сопоставления (по-прежнему PII) / необратимое обезличивание (уже не PII).
- **Crypto-shredding** — данные шифруются ключом субъекта; удаление ключа делает все копии нечитаемыми.
- **Legal hold** — приостановка удаления из-за спора/расследования.

## Теория

### Жизненный цикл данных

```mermaid
flowchart LR
    C[Сбор<br/>минимизация, основание] --> S[Хранение<br/>классификация, шифрование]
    S --> U[Использование<br/>доступы, маскирование]
    U --> SH[Передача / копии<br/>CDC, поиск, OLAP, RAG]
    SH --> AR[Архив<br/>холодное хранение]
    AR --> D[Удаление<br/>retention, erasure]
    D -.доказательство.-> AUD[(Audit log<br/>без PII)]
```

### Классификация — основа всего

| Класс | Примеры в DataLab | Правила |
|---|---|---|
| Public | Каталог товаров | Без ограничений |
| Internal | Остатки, внутренние статусы | Доступ сотрудникам |
| Confidential | Суммы заказов, контракты tenants | Шифрование at rest, доступ по ролям |
| **PII** | Имя, email, телефон, адрес доставки клиента | Минимизация, маскирование вне прода, erasure, retention |
| **Sensitive PII** | Документы, платёжные данные (PCI — лучше не хранить: токены провайдера) | Шифрование на уровне полей, отдельные ключи, аудит доступа |

Классификация живёт **в коде** (атрибуты на свойствах) — тогда её можно проверять автоматически: в логах, в CDC-фильтрах, в экспорте в аналитику.

### Карта копий: где PII оседает

| Копия | Как стереть | Подводный камень |
|---|---|---|
| Основная БД | `UPDATE ... SET email = NULL` / anonymize / `DELETE` | Каскады и FK; бухгалтерские записи нельзя удалить — обезличить |
| Реплики | Автоматически (WAL) | — |
| CDC-топики Kafka | Tombstone + compaction; или PII не публиковать вовсе | Обычные топики с retention хранят PII до истечения retention |
| Read models, Elasticsearch | Обработчик события `CustomerErased` | Забытая проекция |
| Lakehouse / Parquet | Перезапись файлов (Iceberg/Delta `DELETE` + compaction) | Неизменяемые файлы и time travel хранят старые версии |
| Векторный индекс RAG | Удалить чанки по `source_id` | Эмбеддинг сам может «помнить» текст; кэш промптов/ответов |
| Логи, трейсы | Не писать PII (редакция) | Удалить из логов практически невозможно |
| Бэкапы | Обычно не переписываются: короткий срок + **реестр стираний**, применяемый после restore | Восстановление «воскрешает» удалённых |
| Non-prod окружения | Маскированные копии или синтетика | Дамп прода на dev — частый инцидент |

### Retention: правила, исполняемые кодом

Retention schedule — таблица «категория → срок → действие (delete / anonymize / archive) → основание». Исполнение — задачи по расписанию, и самый дешёвый механизм — **партиционирование по времени** (урок 5): `DETACH/DROP PARTITION` вместо массового `DELETE`. Для данных, нужных для отчётности, — anonymize вместо delete: агрегаты остаются, человек — нет.

### Crypto-shredding

Когда физическое удаление невозможно (append-only лог событий, бэкапы, неизменяемые файлы): PII-поля шифруются **ключом субъекта** (DEK), ключ хранится в отдельной таблице/KMS. Стирание = удаление ключа → все копии (включая события в Kafka и бэкапы) превращаются в шифротекст. Цена: управление ключами, невозможность искать по зашифрованным полям (нужен blind index — HMAC от нормализованного значения).

## Практика

### Классификация в коде и редакция логов

```csharp
// Microsoft.Extensions.Compliance.Classification / .Redaction (⚠️ сверь API для своей версии)
public static class DataTaxonomy
{
    public static string Name => "DataLab";
    public static DataClassification Pii => new(Name, "PII");
    public static DataClassification Sensitive => new(Name, "Sensitive");
}

public sealed class PiiAttribute() : DataClassificationAttribute(DataTaxonomy.Pii);

public sealed class Customer
{
    public Guid Id { get; set; }
    public Guid TenantId { get; set; }
    [Pii] public string Email { get; set; } = "";
    [Pii] public string FullName { get; set; } = "";
    [Pii] public string? Phone { get; set; }
    public DateTime? ErasedAt { get; set; }
}

builder.Logging.EnableRedaction();
builder.Services.AddRedaction(r =>
{
    r.SetRedactor<ErasingRedactor>(new DataClassificationSet(DataTaxonomy.Pii, DataTaxonomy.Sensitive));
});

// source-generated logging: поля с [Pii] будут отредактированы
[LoggerMessage(Level = LogLevel.Information, Message = "Customer registered")]
static partial void LogRegistered(ILogger logger, [LogProperties] Customer customer);
```

### Erasure workflow

```mermaid
sequenceDiagram
    participant U as Субъект / tenant admin
    participant API as DataLab.Api
    participant DB as PostgreSQL
    participant K as Kafka (outbox)
    participant P as Проекции, ES, RAG, Lake
    U->>API: DELETE /customers/{id}/personal-data
    API->>DB: verify identity, legal hold?, anonymize + delete DEK + outbox CustomerErased.v1
    DB-->>K: CustomerErased.v1 (только id)
    K->>P: каждый потребитель стирает свою копию
    P-->>API: ack (erasure_tasks: done/failed)
    API->>DB: erasure_log: id, дата, системы (без PII)
```

```csharp
await strategy.ExecuteAsync(async () =>
{
    await using var tx = await db.Database.BeginTransactionAsync(ct);
    var c = await db.Customers.SingleAsync(x => x.Id == id, ct);
    if (await legalHolds.IsOnHold(c.Id, ct)) throw new ErasureBlocked("legal hold");

    c.Email = $"erased-{c.Id:N}@invalid"; c.FullName = "—"; c.Phone = null; c.ErasedAt = DateTime.UtcNow;
    await db.SubjectKeys.Where(k => k.SubjectId == id).ExecuteDeleteAsync(ct);   // crypto-shredding
    db.Outbox.Add(OutboxMessage.For("Customer", id, "CustomerErased.v1", new { CustomerId = id, c.TenantId }));
    db.ErasureLog.Add(new ErasureLogEntry(id, DateTime.UtcNow, Systems: ["db", "projections", "search", "rag", "lake"]));
    await db.SaveChangesAsync(ct);
    await tx.CommitAsync(ct);
});
```

Заказы клиента остаются (бухгалтерия), но больше не связываются с человеком.

### Retention job

```csharp
// раз в сутки: удалить партиции событий старше 24 мес, анонимизировать неактивных клиентов старше 36 мес
await db.Database.ExecuteSqlRawAsync("SELECT drop_partitions_older_than('order_events', interval '24 months')", ct);
await db.Customers
    .Where(c => c.ErasedAt == null && c.LastActivityAt < DateTime.UtcNow.AddMonths(-36))
    .ExecuteUpdateAsync(s => s.SetProperty(c => c.Email, c => "erased-" + c.Id + "@invalid")
                              .SetProperty(c => c.FullName, "—")
                              .SetProperty(c => c.ErasedAt, DateTime.UtcNow), ct);
```

`drop_partitions_older_than` — своя SQL-функция над `pg_partman`/каталогом партиций (написать в задании).

## Грабли

> [!warning] Soft delete как «удаление по GDPR»
> `IsDeleted = true` оставляет все данные на месте. Soft delete — для UX (корзина), erasure — отдельная операция.

> [!warning] PII в событиях и CDC
> `CustomerRegistered { Email, Phone }` в топике с retention 30 дней = PII в Kafka 30 дней и во всех потребителях. Публикуй id и минимально нужное; PII — только тем, кому нужно, и с возможностью стереть.

> [!warning] PII в логах и трейсах
> Email в сообщении исключения, тело запроса в трейсе, SQL-параметры в EF `EnableSensitiveDataLogging()` на проде. Удалить из лог-хранилища почти невозможно — не пиши.

> [!warning] Восстановление бэкапа воскрешает удалённых
> После restore нужно повторно применить реестр стираний (`erasure_log`) — это шаг runbook'а.

> [!warning] Дамп прода на dev
> Самая частая утечка в агентствах. Маскирование при выгрузке или синтетика (Bogus).

## 💡 Архитектор-угол

Агентство обычно — **processor**: клиент-controller ждёт, что система умеет выполнять запросы субъектов в срок (по GDPR — как правило, месяц) и доказывать это. Поэтому в design doc нужны: data inventory (сущность → поля → класс → где копии), retention schedule с механизмом исполнения, erasure workflow с перечнем систем и способом подтверждения, правила для non-prod. Это же — материал для DPIA клиента и для ответа на security questionnaire при продаже. Связь с безопасностью — [[Security Architecture — курс/00 — Оглавление|Security Architecture — курс]] (классификация, шифрование, ключи).

## Самопроверка

> [!question]- Почему soft delete не решает право на удаление?
> Данные физически остаются во всех таблицах и копиях; меняется только флаг видимости.

> [!question]- Как стереть PII из append-only хранилищ и бэкапов?
> Crypto-shredding: PII шифруется ключом субъекта, удаление ключа делает все копии нечитаемыми. Для бэкапов — ещё и реестр стираний, применяемый после restore, и ограниченный срок хранения бэкапов.

> [!question]- Чем pseudonymization отличается от anonymization?
> Псевдонимизированные данные можно сопоставить с человеком при наличии дополнительной информации — это всё ещё PII. Анонимизированные — необратимо, это уже не PII.

> [!question]- Почему партиционирование по времени помогает retention?
> Удаление старых данных превращается в `DROP PARTITION` — мгновенно, без bloat и долгих `DELETE`.

> [!question]- Какие производные копии нужно покрыть erasure workflow в DataLab?
> Проекции, поисковый индекс, векторный индекс RAG, lakehouse/Parquet, Kafka-топики с PII, кэш; плюс логи (не писать PII) и бэкапы (реестр стираний).

## Задание

- [ ] Разметить PII-поля DataLab атрибутами классификации; включить редакцию логов, проверить, что email не попадает в лог.
- [ ] Реализовать `DELETE /customers/{id}/personal-data` с anonymize + crypto-shredding + `CustomerErased.v1` + `erasure_log`.
- [ ] Обработать `CustomerErased.v1` в проекциях (урок 8); позже — в lakehouse (урок 11) и векторном индексе (урок 12).
- [ ] Написать retention job и функцию удаления старых партиций.
- [ ] В `docs/data-design.md` раздел **10. Data lifecycle & PII**: inventory, retention schedule, erasure flow, правила non-prod.
