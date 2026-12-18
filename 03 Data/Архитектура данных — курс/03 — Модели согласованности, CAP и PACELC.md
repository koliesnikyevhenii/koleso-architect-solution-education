[[02 — Транзакции и isolation levels на практике|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Replication]]

# Урок 3 — Модели согласованности, CAP и PACELC

> [!summary] Коротко
> Isolation (урок 2) — про конкурентные **транзакции в одной БД**. Consistency model — про то, **что видит читатель, когда у данных несколько копий**: реплики, кэш, проекции, поисковый индекс. «Eventually consistent» — не гарантия, а отсутствие гарантий; архитектор формулирует конкретные: read-your-writes, monotonic reads, bounded staleness. CAP говорит только о поведении во время сетевого раздела; **PACELC** добавляет главное в обычный день — компромисс latency vs consistency. ⏱️ ~1.5 ч.

## Цель

Уметь назвать для каждого чтения нужную модель согласованности, объяснить бизнесу, что увидит пользователь, и разобрать заявления вендоров вида «strongly consistent» и «CP/AP».

## Термины

- **Linearizability (strong consistency)** — после завершения записи все последующие чтения видят её; операции выглядят как одна глобальная очередь в реальном времени.
- **Sequential consistency** — общая последовательность есть, но не обязательно в реальном времени.
- **Causal consistency** — если B причинно зависит от A (ответ на комментарий), все видят A раньше B.
- **Session guarantees** — read-your-writes, monotonic reads (не «откатываться» в прошлое), monotonic writes, writes-follow-reads.
- **Consistent prefix** — читатель видит префикс истории записей, без «дыр» и перестановок.
- **Bounded staleness** — отставание ограничено временем или числом версий.
- **Eventual consistency** — если записи прекратятся, копии когда-нибудь сойдутся. Ни сроков, ни порядка.
- **Network partition** — часть узлов не может связаться с другой частью.

## Теория

### Спектр моделей

```mermaid
flowchart LR
    L[Linearizable] --> S[Sequential] --> C[Causal] --> P[Consistent prefix] --> E[Eventual]
    C -.включает.-> SG[Session guarantees:<br/>read-your-writes,<br/>monotonic reads]
    BS[Bounded staleness] -.между.-> L & E
```

Слева — дороже по latency и доступности, справа — дешевле, но сложнее для пользователя и кода. Большинству пользовательских сценариев **не нужна** linearizability: нужна **session consistency** — пользователь видит свои действия и не видит, как данные «прыгают назад».

### Где копии появляются в обычной .NET-системе

| Копия | Типичное отставание | Чем грозит |
|---|---|---|
| Read replica PostgreSQL (async) | мс – секунды, под нагрузкой минуты | «Создал заказ — а в списке его нет» (урок 4) |
| Redis / L1 cache | до TTL или до invalidation | Старая цена в корзине ([[Caching Patterns — архитектура и согласованность]]) |
| Read model из событий | секунды | Статус оплаты обновился не сразу (урок 8) |
| Elasticsearch | refresh interval (≈1 с) + доставка | Новый товар не находится поиском |
| Векторный индекс RAG | минуты – часы | Ассистент отвечает по старой версии документа (урок 12) |
| OLAP / lakehouse | часы – сутки | Отчёт «за сегодня» неполный (урок 11) |

### CAP — правильно прочитанный

CAP: при **сетевом разделе** система должна выбрать — отвечать (Availability) с риском несогласованности, или отказать/ждать (Consistency, в смысле linearizability). Три частые ошибки:

1. «Выбери 2 из 3» — partition tolerance не выбирают, разделы случаются; выбор только между C и A **во время раздела**.
2. «Наша система CP» — свойство конкретной операции и конфигурации, а не продукта целиком (DynamoDB: eventually consistent read по умолчанию, strongly consistent read — по флагу).
3. CAP ничего не говорит о нормальной работе, а она 99.9% времени.

### PACELC — что важно каждый день

**If Partition → Availability or Consistency; Else → Latency or Consistency.** Даже без раздела синхронная репликация на второй узел (C) стоит сетевого round-trip к каждой записи (L).

| Система / режим | P: A или C | E: L или C | Комментарий |
|---|---|---|---|
| PostgreSQL primary + async replicas | чтение с реплик — A; запись только в primary | L | Реплики отстают; failover может потерять последние транзакции |
| PostgreSQL + `synchronous_commit = remote_apply` | C | C | Каждый коммит ждёт применения на синхронной реплике |
| DynamoDB (default reads) | A | L | `ConsistentRead = true` → C, дороже и только в регионе |
| Cassandra | настраиваемо: `ONE` → A/L, `QUORUM` → C/C | | Tunable consistency на запрос |
| Cosmos DB | 5 уровней: Strong, Bounded Staleness, Session (default), Consistent Prefix, Eventual | | ⚠️ ограничения Strong при multi-region writes — сверь с docs |
| Aurora PostgreSQL | запись в один writer; storage кворум 4/6 | реплики — мс отставания | ⚠️ цифры отставания — из маркетинга AWS |

### Как формулировать гарантии для бизнеса

Не «eventually consistent», а:

- «Пользователь **всегда** видит свой созданный заказ сразу» → read-your-writes.
- «Статус оплаты в списке заказов может отставать **до 5 секунд**; в карточке заказа — актуален» → bounded staleness для списка, strong для карточки.
- «Отчёт отражает данные **на конец вчерашнего дня**» → snapshot по времени.
- «Остаток на складе в каталоге приблизительный; при оформлении — проверяется точно» → eventual для чтения, strong для записи с инвариантом (урок 2).

### Техники обеспечения session guarantees

- **Sticky to primary after write**: после записи пользователь N секунд читает с primary (cookie/claim с меткой времени).
- **Version / LSN token**: запись возвращает версию (LSN PostgreSQL, `_etag`/session token Cosmos), чтение с реплики допускается, только если реплика догнала эту версию (урок 4).
- **Client-side merge**: UI добавляет свежесозданный объект к списку локально (оптимистичный UI) до того, как проекция догонит.
- **Версия в данных**: кэш и проекции хранят `version`, читатель отвергает значения старше известной ему версии (пример инварианта в [[Caching Patterns — архитектура и согласованность#Пример инварианта]]).

## Практика

Возвращаем клиенту «точку согласованности» после записи — LSN коммита.

```csharp
app.MapPost("/orders", async (CreateOrder cmd, DataLabDb db, HttpContext http, CancellationToken ct) =>
{
    var order = Order.Create(cmd);
    db.Orders.Add(order);
    await db.SaveChangesAsync(ct);

    // LSN после коммита: любая реплика, у которой replay LSN >= этого, видит заказ
    var lsn = await db.Database
        .SqlQueryRaw<string>("SELECT pg_current_wal_lsn()::text AS \"Value\"")
        .SingleAsync(ct);

    http.Response.Headers["X-Consistency-Token"] = lsn;
    return Results.Created($"/orders/{order.Id}", new { order.Id });
});
```

Клиент (Nuxt/Vue или другой сервис) передаёт `X-Consistency-Token` в следующем чтении; в уроке 4 роутер чтений решит, можно ли идти на реплику.

Контракт согласованности в коде — как документация, а не только комментарий:

```csharp
public enum ReadConsistency { Strong, ReadYourWrites, BoundedStaleness5s, Eventual }

[AttributeUsage(AttributeTargets.Method)]
public sealed class ConsistencyAttribute(ReadConsistency level) : Attribute
{
    public ReadConsistency Level { get; } = level;
}
```

## Грабли

> [!warning] «Eventually consistent» без числа
> Без SLO на отставание никто не заметит, что проекция отстаёт на час из-за упавшего консьюмера. Каждая копия должна иметь метрику lag и алерт.

> [!warning] Monotonic reads ломаются балансировщиком
> Два запроса пользователя попадают на две реплики с разным отставанием: заказ появился и исчез. Лечится sticky-маршрутизацией или consistency token.

> [!warning] Путать consistency из ACID и из CAP
> C в ACID — «транзакция переводит БД из валидного состояния в валидное» (инварианты). C в CAP — linearizability копий. Это разные свойства.

> [!warning] Strong consistency между сервисами через синхронные вызовы
> Цепочка синхронных HTTP «чтобы было консистентно» превращает систему в распределённый монолит со сложенной латентностью и общей доступностью (см. [[Distributed Systems Resilience — курс/01 — Модель отказов и Cascading Failures|каскадные отказы]]).

## 💡 Архитектор-угол

Сделай **consistency matrix** частью design doc: строки — экраны/API, колонки — источник чтения, модель согласованности, допустимое отставание, механизм, метрика lag. Это то, о чём спорят с продуктом («а почему статус не сразу?») и что проверяет QA. Правило выбора: strong там, где пользователь принимает решение с деньгами или правами; session — для «своих» данных; bounded/eventual — для обзорных списков, поиска, аналитики, RAG.

## Самопроверка

> [!question]- Чем isolation level отличается от consistency model?
> Isolation — как конкурентные транзакции в одной БД видят друг друга. Consistency model — что видит читатель при наличии нескольких копий данных (реплики, кэш, проекции).

> [!question]- Почему «выбери 2 из 3» — неверная трактовка CAP?
> Раздел сети не выбирают — он случается. Выбор между C и A делается только на время раздела; в нормальном режиме CAP ничего не говорит.

> [!question]- Что добавляет PACELC и почему это важно для latency?
> Компромисс при отсутствии раздела: синхронная репликация даёт согласованность ценой задержки каждой записи; асинхронная — быстрее, но реплики отстают.

> [!question]- Как обеспечить read-your-writes при чтении с реплик?
> Sticky-чтение с primary после записи, или consistency token (LSN): читать с реплики, только если её replay LSN ≥ LSN записи, иначе с primary.

> [!question]- Сформулируй гарантию для списка заказов с асинхронной проекцией.
> «Свой новый заказ виден сразу (read-your-writes через merge или primary), статусы оплаты в списке отстают не более чем на 5 с (p99), карточка заказа всегда актуальна».

## Задание

- [ ] Добавить `X-Consistency-Token` (LSN) в ответы записи DataLab.Api.
- [ ] Разметить все эндпоинты DataLab атрибутом `[Consistency(...)]`.
- [ ] В `docs/data-design.md` раздел **3. Consistency matrix**: экран/API → источник → модель → допустимый lag → механизм → метрика.
- [ ] Классифицировать по PACELC три хранилища, которые реально используются у твоих клиентов (Azure SQL, Aurora, Redis и т.п.), с режимом, в котором они настроены.
