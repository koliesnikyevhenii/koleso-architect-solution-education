[[04 — Event-Driven Architecture и триггеры|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Durable Execution — что n8n умеет и чего нет]]

# Урок 5 — Idempotency и надёжная доставка

> [!summary] Коротко
> Надёжная доставка в реальности = **at-least-once**: брокер передоставит, источник поретраит webhook, пользователь нажмёт «Отправить» дважды, n8n перезапустит execution после сбоя worker'а, а Retry On Fail повторит HTTP-вызов, который **на самом деле прошёл**. Exactly-once не бывает «из коробки» — бывает **at-least-once + идемпотентная обработка**. В n8n это делается на двух уровнях: **дедупликация на входе** (Remove Duplicates / Data table / Postgres unique) и **idempotency key на каждый побочный эффект** (заголовок `Idempotency-Key` в TicketApi, upsert вместо insert).

## Цель

Сделать workflow лабы безопасным к повторам: одно письмо = один тикет, при любых ретраях.

## Термины

- **At-least-once / at-most-once / exactly-once** — см. [[At-Least-Once Delivery]].
- **Idempotency** — повтор не даёт нового бизнес-эффекта ([[Idempotency]]).
- **Idempotency key** — стабильный ключ операции: id события, `messageId` письма, хэш содержимого.
- **Dedup store** — где помним обработанные ключи: Data table, Postgres с unique-индексом, Redis `SET NX EX`.
- **Natural key** — ключ, существующий в домене (номер заказа, Message-ID письма).
- **Side effect** — внешнее действие: создать тикет, отправить письмо, списать деньги.

## Теория

### Откуда в n8n берутся повторы

```mermaid
flowchart LR
    A[Источник ретраит<br/>webhook] --> D{{Дубль}}
    B[Брокер передоставил<br/>нет ack] --> D
    C[Retry On Fail:<br/>timeout, но запрос прошёл] --> D
    E[Worker упал → stalled job<br/>перезапуск с начала] --> D
    F[Человек: Retry execution<br/>в UI] --> D
    G[Polling с перекрытием окна] --> D
```

Последние три — **внутри n8n**: даже идеальный источник не спасает. Отсюда правило: каждый побочный эффект должен быть идемпотентным **сам по себе**, а не «потому что дублей на входе нет».

### Два уровня защиты

| Уровень | Что делаем | Защищает от | Не защищает от |
|---|---|---|---|
| **Вход** (dedup) | Ключ события → «уже видели?» → стоп | Повторов источника/брокера | Повторов внутри execution (Retry On Fail, рестарт worker'а после dedup) |
| **Эффект** (idempotent write) | Каждый вызов несёт idempotency key; получатель возвращает прежний результат | Всех повторов | Получателей, не поддерживающих ключи |

### Как выбрать ключ

- Есть id события (`eventId`, `Message-ID`, `delivery id` GitHub) — бери его.
- Нет — **детерминированный хэш** значимых полей: `sha256(from + subject + date)`. Не включай поля, меняющиеся при ретрае (timestamp получения!).
- Для каждого побочного эффекта — производный ключ: `${eventKey}:create-ticket`, `${eventKey}:notify-customer`.
- **Нельзя**: `$execution.id` — при ручном retry или рестарте execution id может быть другим, и `{{ $now }}`.

### Инструменты n8n для dedup

1. **Remove Duplicates** — режим «remove items processed in previous executions» с полем-ключом: n8n сам хранит увиденные значения (в рамках workflow, ограниченная история ⚠️ проверь лимит и scope).
2. **Data table** (project-scoped таблицы n8n) — insert ключа; есть — стоп. Подходит для лёгкой и средней нагрузки.
3. **Postgres** — надёжнее всего: unique-индекс + `INSERT ... ON CONFLICT DO NOTHING RETURNING id`; вернулось 0 строк → дубль. Атомарно, без гонки двух workers.
4. **Redis** — `SET key 1 NX EX 604800` через Redis node: быстро, с TTL.

> Гонка: два одинаковых события обрабатываются **параллельно** на двух workers. «Проверить → потом записать» (Data table get + insert) пропустит оба. Атомарная операция (unique-индекс, `SET NX`) — нет.

### Idempotency в TicketApi (.NET)

```csharp
app.MapPost("/tickets", async (TicketIn t, HttpRequest req, TicketsDb db) =>
{
    if (!req.Headers.TryGetValue("Idempotency-Key", out var key) || string.IsNullOrWhiteSpace(key))
        return Results.BadRequest("Idempotency-Key required");

    var existing = await db.Tickets.SingleOrDefaultAsync(x => x.IdempotencyKey == key.ToString());
    if (existing is not null)
        return Results.Ok(existing);                 // повтор → тот же результат

    var ticket = new Ticket { IdempotencyKey = key!, Title = t.Title, /* ... */ };
    db.Tickets.Add(ticket);
    try { await db.SaveChangesAsync(); }
    catch (DbUpdateException) when (IsUniqueViolation())   // гонка двух повторов
    {
        return Results.Ok(await db.Tickets.SingleAsync(x => x.IdempotencyKey == key.ToString()));
    }
    return Results.Created($"/tickets/{ticket.Id}", ticket);
});
// unique index: modelBuilder.Entity<Ticket>().HasIndex(x => x.IdempotencyKey).IsUnique();
```

В n8n: HTTP Request → Headers → `Idempotency-Key: {{ $json.eventKey }}:create-ticket`.

### Если получатель не поддерживает ключи

- Перед созданием — **поиск** по natural key (например, тикет с меткой `src:<eventKey>`); но это «check-then-act» — защищает от последовательных повторов, не от параллельных.
- Запиши «намерение» в свою таблицу со статусом `pending` → вызов → `done`; при повторе с `pending` — сверка с внешней системой.
- Письма/уведомления: часто осознанно принимают редкий дубль (at-least-once для уведомлений — норма), но **не** для денег.

## Практика

1. В Intake вычисли `eventKey` в Code node (`messageId` или sha256 от `from|subject|date` через `crypto` — проверь, доступен ли модуль в task runner ⚠️).
2. Sub-workflow **Dedup**: Postgres node `INSERT INTO processed_events(key) VALUES ($1) ON CONFLICT DO NOTHING RETURNING key` → If «вернулась строка» → продолжить, иначе — стоп с пометкой `duplicate`.
3. В TicketApi добавь `Idempotency-Key` (код выше), в n8n — заголовок.
4. **Эксперимент с хаосом:** `POST /chaos?fail=0&delayMs=8000`, в HTTP Request поставь timeout 5 с и Retry On Fail (3 попытки). Без ключа — сколько тикетов? С ключом?
5. Отправь одно и то же письмо 3 раза подряд в RabbitMQ и 3 раза параллельно (`xargs -P 3`). Сравни вариант «Data table get + insert» и «Postgres ON CONFLICT».

## Грабли

> [!warning] Dedup на входе считается достаточным
> После dedup ключ записан; затем worker падает до создания тикета; execution перезапускается — dedup говорит «дубль» и **останавливает** обработку → событие потеряно. Решение: статус в dedup-таблице (`received` → `done`), повторно обрабатывать `received` старше N минут; или полагаться на idempotency эффектов и dedup делать в конце.

> [!warning] Хэш от изменчивых полей
> В хэш попал `receivedAt` или порядок полей JSON → у ретрая другой ключ → защиты нет.

> [!warning] Retry On Fail на неидемпотентном POST
> Включить ретраи на ноде без idempotency key = сознательно разрешить дубли.

## 💡 Архитектор-угол

- В ADR пиши явно: **«Гарантия доставки — at-least-once. Идемпотентность обеспечивается: …»** — для каждого побочного эффекта.
- Требование к API, которые будет вызывать n8n (или любой оркестратор): **поддержка `Idempotency-Key`** на создающих операциях. Это дешёвое изменение в .NET-сервисе и огромный выигрыш в надёжности.
- Для заказчика: «exactly-once» в ТЗ переводи как «at-least-once + идемпотентность» и объясняй, почему.

## Самопроверка

> [!question]- Назови три источника повторов, которые возникают внутри n8n.
> Retry On Fail после таймаута, когда запрос всё-таки прошёл; перезапуск stalled execution после падения worker'а; ручной Retry execution в UI.

> [!question]- Почему `$execution.id` — плохой idempotency key?
> При ручном retry или перезапуске создаётся другое execution / другой контекст; ключ должен быть производным от события, а не от запуска.

> [!question]- Чем Postgres `ON CONFLICT` лучше «проверить в Data table → вставить»?
> Атомарность: при параллельной обработке двух дублей check-then-act пропустит оба, unique-индекс — только один.

> [!question]- Почему одного dedup на входе недостаточно?
> Он не защищает от повторов внутри execution и может потерять событие, если execution упал после записи ключа. Нужна идемпотентность каждого побочного эффекта.

## Задание

Таблица в ADR лабы: каждый побочный эффект (create ticket, notify Slack, reply customer, LLM-вызов) → ключ → механизм идемпотентности → что будет при дубле. LLM-вызов — подумай: он идемпотентен? (Подсказка: эффекта нет, но есть **стоимость** и недетерминизм ответа.)
