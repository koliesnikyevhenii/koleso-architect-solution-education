# Caching Patterns — архитектура и согласованность

> [!summary]
> Кэш — временная копия данных с ограниченной свежестью. Проектирование начинается с допустимой stale window, источника истины и реакции на отказ; выбор API — после этого.

## Read/write patterns

| Pattern | Поток | Плюсы | Риски и применение |
|---|---|---|---|
| Cache-Aside | app читает cache; miss → source → cache; write обычно в source и invalidate/update cache | Просто внедрять постепенно; приложение контролирует ключи | Возможны stale reads, гонки при write; подходит для read-heavy каталога |
| Read-Through | клиент вызывает cache; provider сам загружает на miss | Единая абстракция чтения | Нужны cache/provider integration; не устраняет invalidation и stampede автоматически |
| Write-Through | запись проходит через cache layer и синхронно в source | Проще держать cache наполненным после записи | Добавляет latency и coupling; определить порядок/rollback при частичном отказе |
| Write-Behind / Write-Back | cache подтверждает запись, source обновляется позже | Быстрый ответ, сглаживание burst | Риск потери/дублирования; нужна durable queue, retry, idempotency и reconciliation; не для критичных записей без гарантий |

## Multi-level caching

- **L1** — process-local memory: низкая latency, отдельная копия на каждую реплику, ограничена RAM и жизнью процесса.
- **L2** — общий distributed cache (например Redis): общий между узлами, сетевой hop, отдельный failure domain.
- **Source of truth** — SQL/другая durable система. Elasticsearch обычно является search projection; не считать автоматически источником бизнес-истины.
- При L1/L2 нужны правила TTL на каждом слое и межузловая invalidation либо приемлемая bounded staleness.

```mermaid
flowchart LR
  Client --> Api[API replica]
  Api --> L1[L1 local cache]
  L1 -->|miss| L2[L2 Redis]
  L2 -->|miss| DB[(Primary database)]
  DB --> ES[(Elasticsearch projection)]
  Api -->|search query| ES
  Api -->|invalidate event| Bus[Redis backplane]
  Bus --> Peer[Other API replicas]
```

## Failure modes — разные причины, разные решения

| Failure | Что происходит | Меры |
|---|---|---|
| Cache Stampede / Thundering Herd | Один hot key истёк/вытеснен; много callers одновременно грузят source | Request coalescing, single-flight, stale serving, jitter, refresh-ahead, ограничение конкуренции |
| Cache Penetration | Повторно запрашиваются отсутствующие/невалидные ключи, кэш не может дать hit | Валидация, короткий negative cache, bloom filter только при подходящем профиле нагрузки |
| Cache Avalanche | Много ключей истекают одновременно или cache cluster становится недоступен | TTL jitter, прогрев, постепенный refresh, rate limit/bulkhead, деградационный план |

**Request coalescing / single flight:** объединить одновременные запросы для одного cache key в одну загрузку. Локальный single-flight защищает только один процесс, если продуктовая документация не гарантирует distributed coordination.

## Свежесть и деградация

- **Stale-While-Revalidate:** вернуть ранее сохранённое значение и инициировать обновление асинхронно. Определить максимальный stale age и исключить лавину фоновых запросов.
- **Stale-If-Error:** при ошибке/timeout источника вернуть прошлое значение в пределах политики. Не подходит для данных, где устаревшее значение опаснее ошибки.
- **TTL jitter:** случайно варьировать expiry около базового TTL, чтобы не синхронизировать истечение множества ключей.
- **Cache invalidation:** удалить ключ, перезаписать его новой версией или повысить namespace/version. Инвалидация L2 не обязательно удаляет копии L1 других процессов.
- **Distributed locking:** нужен только когда coalescing/stale/jitter недостаточны. Lock требует lease, владельческого token, безопасного compare-and-delete, timeout и анализа split-brain; не превращать cache lock в единственную гарантию корректности транзакции.
- **Backplane:** сообщения между узлами о cache changes. Это invalidation/notification channel, а не durable event log и не консенсус; при потере сообщения TTL/версии должны ограничивать stale window.

## Cache consistency: договориться о семантике

Для каждой записи укажи: источник истины; порядок DB write и cache update/invalidate; допустимую задержку распространения; что увидит читатель на каждом узле; поведение при частичном сбое. Для строгой согласованности читай из БД или используй версионирование/транзакционную схему, не полагайся только на TTL.

### Cache-Aside + write invalidation

Обычно сначала commit в БД, затем invalidate cache. Сбой между ними оставляет stale entry до TTL. Для критичного требования применяют transactional outbox/очередь invalidation или версию записи, а не надеются на два независимых сетевых вызова.

### Пример инварианта

`Product.Version = 42`; в value cache сохраняется версия. Обновление в БД до 43 публикует событие. Читатель может принять кэш только при допустимой версии/freshness; повторная доставка события безопасна. При eventual consistency задаём измеряемый SLO, например «95% обновлений видны за N секунд», а не слово «согласовано» без определения.

## Выбор по сценарию

- Справочник и каталог: Cache-Aside + TTL + invalidation; допускается ограниченный stale.
- Права доступа / остаток денег: не использовать stale cache как авторитетный ответ без строгих гарантий.
- Экран с дорогой агрегацией: coalescing, stale-while-revalidate и ограниченный refresh могут быть оправданы.
- Запись аналитических событий: write-behind только с durable буфером и replay/reconciliation.

## TODO

- [ ] Для 3 endpoints определить stale budget и источник истины.
- [ ] Нарисовать race между DB commit и cache invalidation.
- [ ] Смоделировать stampede на трех API репликах.
- [ ] Зафиксировать consistency guarantees в ADR.
