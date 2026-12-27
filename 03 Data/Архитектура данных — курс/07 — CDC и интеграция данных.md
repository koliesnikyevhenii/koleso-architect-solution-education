[[06 — Индексы и планы запросов PostgreSQL|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Read models, CQRS-проекции и материализованные представления]]

# Урок 7 — CDC и интеграция данных

> [!summary] Коротко
> До сих пор все данные Shop B2B жили в одной PostgreSQL, и всё, что нам было нужно, мы оттуда же и читали. Теперь появляются **потребители со стороны**: аналитика, поиск по товарам, будущая read model экрана «Мои заказы» (урок 8), хранилище для отчётов (урок 11), векторный индекс для RAG (урок 12). Каждому нужен **поток изменений**: «заказ создан», «заказ подтверждён», «цена товара изменилась». Он должен быть надёжным (ничего не теряется) и упорядоченным (подтверждение не приходит раньше создания).
>
> Самый очевидный способ, «сохранили в БД — и тут же отправили в брокер» (**dual write**), расходится при первом же сбое. В уроке разбираем три правильных способа:
> 1. **Transactional outbox** — событие записывается в таблицу `outbox_messages` **в той же транзакции**, что и заказ. Потом его отправляет фоновый процесс, который опрашивает таблицу (polling).
> 2. **CDC (Change Data Capture)** — изменения читаются прямо из журнала БД (в PostgreSQL это WAL, читается через logical decoding). Код приложения об этом даже не знает.
> 3. **Outbox + CDC** — та же таблица outbox, но читает её не опрос, а Debezium из WAL. Это самый частый «взрослый» вариант.
>
> Главное правило выбора: CDC доменных таблиц удобен для **своих** копий (поиск, аналитика), но выставляет наружу **внутреннюю схему** таблиц. Для контрактов с другими командами и сервисами нужен outbox с версионируемыми событиями. ⏱️ ~2 ч.

## Цель

После урока ты сможешь:

1. Объяснить на примере, почему dual write теряет или выдумывает события, и посчитать масштаб потерь.
2. Выбрать между polling outbox, log-based outbox (outbox + CDC) и CDC доменных таблиц, и обосновать выбор.
3. Объяснить, как PostgreSQL отдаёт изменения наружу: WAL, logical decoding, publication, replication slot.
4. Поднять Redpanda + Debezium для DataLab и зарегистрировать коннектор с Outbox Event Router.
5. Написать идемпотентного .NET-потребителя с inbox-таблицей и правильным коммитом offset'ов.
6. Назвать операционные риски CDC (слот держит WAL, снапшоты, failover, изменение схемы) и знать, какие алерты для них нужны.

## Где мы в курсе и зачем этот урок

Вспомним, что уже есть.

- **Урок 1.** Мы решили держать Shop B2B в одной PostgreSQL и записали правило: у каждого вида данных есть **source of truth (SoT)**, главная копия, а всё остальное — производные копии.
- **Урок 2.** Транзакции и isolation levels: одна транзакция в одной БД — это «всё или ничего». Запомни это свойство, в этом уроке оно спасёт нас от dual write.
- **Урок 3.** Consistency matrix: для каждого экрана мы записали, какое отставание допустимо. Отставание производной копии — это как раз то, что появится сегодня.
- **Урок 4.** Репликация. Там впервые появился **replication slot**, курсор в WAL, который держит журнал, пока потребитель не прочитал. Сегодня слот заводит уже не реплика, а CDC-коннектор, и риск «диск primary заполнился» становится нашим.
- **Урок 6.** Мы ускорили отчёт для кита индексами. Но аналитикам нужно больше, чем один отчёт: им нужны **все изменения**, чтобы строить свои витрины, и без нагрузки на OLTP.

И вот проблема. Команда аналитики говорит: «Дайте нам поток всех изменений заказов и товаров, мы сложим их в своё хранилище». Команда поиска хочет то же самое для товаров. Через урок мы сами захотим строить из этих изменений read model «Мои заказы». Как вынести изменения из БД наружу так, чтобы ничего не потерялось, не появилось лишнего и пришло по порядку? Ответ этого урока — outbox, CDC и их сочетание.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Таблица `outbox_messages` и события `OrderSubmitted.v1`, `OrderConfirmed.v1`, `OrderCancelled.v1` | Урок 8: из них строится проекция `order_summaries` |
| Redpanda + Debezium Connect в `docker-compose.yml` | Урок 8 (проектор читает топик), урок 11 (поток в lakehouse), урок 12 (обновление эмбеддингов) |
| Идемпотентный потребитель с inbox в `DataLab.Projector` | Урок 8: тот же каркас применяет события к read model |
| CDC таблицы `products` | Урок 12: при изменении описания товара пересчитывается эмбеддинг |
| Раздел **7. Data flows** в `docs/data-design.md` | Урок 13: карта потоков данных в итоговом design doc |
| Алерт на удерживаемый слотом WAL | Урок 13: раздел эксплуатации и SLO |

## Термины

- **Dual write (двойная запись)** — приложение пишет в два хранилища по очереди, без общей транзакции. Пример: `OrderService` делает `SaveChangesAsync()`, а потом `producer.ProduceAsync("orders", ...)`. Если между этими двумя строками что-то упадёт, БД и брокер навсегда разойдутся.
- **Source of truth (SoT)** — главная копия данных, по которой решают спор «как на самом деле». Для заказов Shop B2B это таблица `orders` в PostgreSQL. Индекс поиска, витрина аналитики, read model — производные копии.
- **Transactional outbox («исходящие»)** — таблица `outbox_messages` в той же БД. Обработчик в одной транзакции меняет заказ и вставляет строку «надо опубликовать `OrderConfirmed`». Либо сохранится и то, и другое, либо ничего ([[Transactional Outbox]], [[DDD и модульный монолит — курс/08 — Domain events и outbox|урок 8 курса DDD]]).
- **Polling outbox** — способ доставки из outbox: фоновый worker раз в N секунд выбирает новые строки (`SELECT ... FOR UPDATE SKIP LOCKED`) и отправляет их в брокер. Так работают MassTransit EF Outbox и NServiceBus Outbox.
- **WAL (Write-Ahead Log)** — журнал PostgreSQL, куда **каждое** изменение пишется до того, как попасть в таблицы. Нужен для восстановления после падения и для репликации (урок 4). Это и есть «журнал изменений бухгалтерской книги».
- **CDC (Change Data Capture)** — захват изменений строк (insert / update / delete) из журнала БД и превращение их в поток событий. Пример: support поправил цену товара руками в `psql`, и CDC всё равно отправил это изменение в поиск, потому что изменение попало в WAL.
- **Logical decoding** — механизм PostgreSQL, который переводит бинарный WAL в понятные логические изменения («в таблице `orders` обновлена строка с id = …, новые значения такие-то»). Делает это **output plugin**. Встроенный плагин называется `pgoutput`, Debezium использует его.
- **Publication** — список таблиц, изменения которых публикуются через logical decoding. Пример: `CREATE PUBLICATION dbz_publication FOR TABLE outbox_messages, products` — изменения `customers` наружу не уйдут.
- **Replication slot** — именованный курсор потребителя в WAL. PostgreSQL помнит, до какого места потребитель дочитал, и **не удаляет WAL после этой точки**, пока потребитель не подтвердит (урок 4). Пример: слот `debezium_datalab`.
- **Snapshot (initial load, начальная выгрузка)** — при первом запуске коннектор сначала выгружает все существующие строки (5 M заказов — это уже не мгновенно), а потом переходит на поток изменений из WAL.
- **Debezium** — набор open-source CDC-коннекторов (PostgreSQL, SQL Server, MySQL и др.). Обычно работает внутри **Kafka Connect** (сервис, который запускает коннекторы и хранит их позиции в Kafka), есть и **Debezium Server** без Kafka.
- **Kafka Connect** — отдельный процесс-«хост» для коннекторов: хранит конфигурацию, offset'ы (до какой позиции WAL дочитано), перезапускает упавшие задачи.
- **Redpanda** — брокер, совместимый с Kafka API (тот же протокол, тот же клиент `Confluent.Kafka`), одним контейнером. Удобен для лабы. Подробно о Kafka — [[Event-Driven Architecture и брокеры — курс/03 — Kafka для .NET-архитектора|урок 3 курса EDA]].
- **SMT (Single Message Transform)** — маленькое преобразование сообщения внутри Kafka Connect перед записью в топик.
- **Outbox Event Router** — SMT Debezium, который превращает «строку вставлена в `outbox_messages`» в нормальное событие: топик по `aggregate_type`, ключ по `aggregate_id`, тело из `payload`. Пример: строка с `aggregate_type = 'Order'` уходит в топик `outbox.event.Order`.
- **REPLICA IDENTITY** — настройка таблицы: какие **старые** значения строки PostgreSQL пишет в WAL при UPDATE/DELETE. `DEFAULT` — только первичный ключ, `FULL` — вся старая строка (больше WAL).
- **Tombstone** — сообщение с ключом и пустым (`null`) значением. Это сигнал «запись с таким ключом удалена» для compacted-топиков, где Kafka хранит только последнее значение по ключу.
- **Inbox** — таблица обработанных `event_id` у потребителя. Вставка в неё идёт в одной транзакции с эффектом, повтор того же события не применится дважды ([[Idempotency]], [[Event-Driven Architecture и брокеры — курс/06 — Delivery semantics|урок 6 курса EDA]]).

## Теория

### 1. История: аналитике нужны изменения

Аналитики Shop B2B просят поток изменений заказов. Разработчик делает самое простое: в обработчике подтверждения заказа после сохранения добавляет публикацию.

```csharp
// ❌ dual write — так делать нельзя
order.Confirm(paymentId);
await db.SaveChangesAsync(ct);                                    // запись 1: PostgreSQL
await producer.ProduceAsync("orders", new Message<string, string> // запись 2: брокер
{
    Key = order.Id.ToString(),
    Value = JsonSerializer.Serialize(new OrderConfirmedV1(order.Id, order.TenantId, order.Total, DateTime.UtcNow))
}, ct);
```

На демо всё работает. В продакшене случается три вещи.

**Сбой между записями.** Во время деплоя брокер недоступен 2 минуты. Заказы в PostgreSQL сохраняются, публикация падает с исключением. На пике это ~50 заказов в секунду (≈400 записей строк: заказ, позиции, оплата, outbox), то есть за 2 минуты до 50 × 120 = **6 000 заказов** (≈48 000 изменённых строк), которых в аналитике не будет никогда. Повторить их неоткуда: в коде нет записи о том, что мы что-то не отправили.

**Обратный порядок не спасает.** «Тогда сначала опубликуем, потом сохраним». Теперь, если `SaveChangesAsync` упал (нарушение ограничения, deadlock из урока 2), событие «заказ подтверждён» уже ушло, а заказа в таком статусе нет. Аналитика считает выручку, которой не было.

**Порядок публикаций не совпадает с порядком коммитов.** Два запроса меняют один заказ почти одновременно. Транзакция A закоммитилась первой, но поток A «задумался» на GC-паузе, и B опубликовал своё событие раньше. В брокере порядок B, A, в БД — A, B.

И ещё одна проблема, которую код вообще не видит: support исправляет статус заказа руками (`UPDATE orders SET status = 'Cancelled' WHERE ...`) или миграция пересчитывает поле. Приложение об этих изменениях не знает, и в брокер они не попадут.

Корень у всех проблем один: **две записи в два разных хранилища нельзя сделать атомарными** без распределённой транзакции, а её у PostgreSQL + Kafka нет (и не нужна).

### 2. Аналогия: спрашивать кассиров или читать журнал

Представь магазин с бухгалтерской книгой. Каждая продажа записывается в книгу. Отделу аналитики нужен список всех продаж.

- **Dual write** — каждый кассир после записи в книгу ещё и звонит в аналитику. Кассир забыл позвонить, связь пропала, кассир позвонил, а запись в книге потом зачеркнули — и списки расходятся.
- **Outbox** — кассир в той же строке книги ставит пометку «сообщить аналитике». Отдельный курьер периодически проходит по книге, собирает пометки и относит. Запись и пометка появляются вместе, ничего не теряется.
- **CDC** — у книги есть **журнал изменений** (в PostgreSQL это WAL): каждое исправление сначала пишется туда. Аналитика просто читает этот журнал. Кассирам вообще не нужно ничего делать, и даже исправления, сделанные бухгалтером задним числом, попадут в поток.
- **Outbox + CDC** — кассир ставит пометку «сообщить аналитике», но курьер не ходит по книге, а читает пометки из журнала изменений, как только они там появляются.

### 3. Как PostgreSQL отдаёт изменения наружу

Чтобы понимать риски CDC, полезно знать, что происходит внутри.

1. Транзакция приложения меняет `orders` и вставляет строку в `outbox_messages`. Перед коммитом PostgreSQL пишет эти изменения в **WAL**. Это происходит всегда, CDC тут ничего не добавляет.
2. Чтобы WAL содержал достаточно информации для логического чтения, в конфигурации стоит `wal_level = logical` (в DataLab это включено с урока 1).
3. Debezium при старте создаёт **replication slot** `debezium_datalab` с плагином `pgoutput` и **publication** со списком таблиц.
4. Через replication-соединение PostgreSQL отдаёт поток: «транзакция 1234 начата → insert в `outbox_messages` → commit». Изменения приходят **в порядке коммитов** и только для закоммиченных транзакций. Откатившаяся транзакция в поток не попадает.
5. Debezium превращает каждое изменение в сообщение Kafka и периодически подтверждает слоту позицию (LSN), до которой всё записано в Kafka. После подтверждения PostgreSQL может удалить старый WAL.

Из шага 5 следует главный операционный риск: **если коннектор не подтверждает позицию, WAL копится на диске primary**. Тот же риск, что с остановленной репликой в уроке 4.

### 4. Четыре способа вынести изменения

Теперь сравним все варианты. Колонки таблицы: **как** работает способ, что он даёт (**плюсы**) и чем за это платишь (**минусы**).

| Способ | Как | Плюсы | Минусы |
|---|---|---|---|
| Dual write | `SaveChanges()` + `producer.Publish()` | Просто | Расхождение при сбое между записями; нет порядка |
| **Polling outbox** | Транзакция пишет `outbox_messages`; worker `SELECT ... FOR UPDATE SKIP LOCKED` → брокер ([[Transactional Outbox]]) | Нет инфраструктуры кроме БД; MassTransit/NServiceBus умеют из коробки | Нагрузка polling, задержка = интервал, порядок нужно продумать |
| **Log-based outbox** (outbox + CDC) | Та же таблица outbox, но читает Debezium из WAL | Низкая задержка, без polling, порядок по WAL | Kafka Connect / Debezium в эксплуатации |
| **CDC доменных таблиц** | Debezium публикует изменения `orders`, `customers` | Ноль изменений в коде, ловит и ручные правки, и миграции | Наружу уходит **внутренняя схема**; события «строка изменилась», а не «заказ оплачен» |

Обрати внимание на разницу между двумя последними строками. Outbox публикует **доменное событие**, которое мы сами спроектировали: `OrderConfirmed.v1` с полями `OrderId`, `TenantId`, `Total`, `PaidAt`. CDC доменной таблицы публикует **факт про строку**: «в таблице `orders` у строки с id X поле `status` было `Submitted`, стало `Confirmed`, поле `updated_at` изменилось». Потребителю приходится самому догадываться, что это значит в бизнес-терминах, и он привязан к нашим именам колонок.

На Shop B2B вся картина выглядит так:

```mermaid
flowchart LR
    API[DataLab.Api] -->|одна транзакция| DB[(PostgreSQL<br/>orders + outbox)]
    DB -->|WAL / pgoutput| SLOT[Replication slot]
    SLOT --> DBZ[Debezium<br/>PostgresConnector]
    DBZ -->|Outbox Event Router:<br/>outbox.event.Order| K[(Kafka / Redpanda)]
    DBZ -->|CDC таблиц:<br/>datalab.public.products| K
    K --> P[DataLab.Projector<br/>read models]
    K --> ES[Поисковый индекс]
    K --> LAKE[Lakehouse / OLAP]
    K --> VEC[Векторный индекс RAG]
    K --> OTHER[Другие сервисы<br/>только outbox-топики]
```

**Что заметить:** две стрелки из Debezium в Kafka. События заказов идут через outbox, это контракт. Изменения товаров идут прямым CDC таблицы `products`, потому что их потребители (поиск, векторный индекс) — наши же внутренние копии. Чужие сервисы подписаны **только** на outbox-топики.

### 5. Правило выбора

- **Контракт с другими командами/сервисами** → outbox (доменные, версионируемые события; [[Event-Driven Architecture и брокеры — курс/01 — События vs команды vs запросы|события vs команды]]). Пример: служба доставки подписывается на `OrderConfirmed.v1`. Мы можем переименовать колонку в `orders`, и доставка этого не заметит.
- **Своя производная копия** (поиск, аналитика, векторный индекс того же bounded context) → CDC таблиц допустим и удобен. Пример: индекс поиска товаров. Если мы переименуем колонку в `products`, мы же и поправим индексатор, в одном PR.
- **Нет Kafka и небольшой поток** → polling outbox; когда задержка/нагрузка станут проблемой — переключение на log-based outbox без изменения кода записи. Код, который пишет в `outbox_messages`, остаётся тем же. Меняется только то, кто читает таблицу.

### 6. Гарантии и их следствия

CDC и outbox решают проблему «потеряли событие». Но они не дают «ровно один раз и строго по порядку везде». Разберём, что именно гарантируется и что из этого следует для потребителя.

- **At-least-once.** После рестарта коннектор перечитывает с последнего подтверждённого offset'а, поэтому возможны дубликаты. Потребители обязаны быть **идемпотентными** ([[Idempotency]], [[At-Least-Once Delivery]]). Пример: Connect упал, когда записал в Kafka 100 событий, а подтвердить позицию успел только для 60. После рестарта последние 40 придут ещё раз.
- **Порядок.** WAL упорядочен, но в Kafka порядок есть только **внутри партиции**. Поэтому ключ сообщения = id агрегата: все события одного заказа попадут в одну партицию и придут по порядку ([[Event-Driven Architecture и брокеры — курс/07 — Ordering и partitioning|урок 7 курса EDA]]). События разных заказов могут перемешаться, и это нормально.
- **Транзакционность.** События одной транзакции приходят как отдельные сообщения. Потребитель может увидеть «половину» транзакции между сообщениями. Для read models это обычно допустимо. Если нет, группируй по `txId` (Debezium кладёт его в метаданные сообщения).
- **Схема.** `ALTER TABLE` меняет формат CDC-сообщений. Без schema registry и правил совместимости потребители ломаются ([[Event-Driven Architecture и брокеры — курс/08 — Schema evolution и contracts|урок 8 курса EDA]]). У outbox этой проблемы меньше: формат `payload` задаёшь ты, а колонки самой `outbox_messages` меняются редко.
- **Delete.** При `REPLICA IDENTITY DEFAULT` в delete-событии только PK. Если нужен «before»-образ при update, ставь `FULL` (больше WAL). Пример: поиску при удалении товара достаточно id. Аналитике, которая хочет знать, в какой категории был удалённый товар, нужен `FULL`.
- **TOAST.** PostgreSQL хранит большие значения (`jsonb`, `text` от ~2 КБ) отдельно, в TOAST. Если такое значение в UPDATE не менялось, без `REPLICA IDENTITY FULL` оно не пишется в WAL заново. В update-событии вместо него придёт placeholder (`__debezium_unavailable_value`). Пример: поменяли цену товара — а длинное описание пришло заглушкой, и индексатор, который не ждал этого, затёр описание в индексе.

### 7. Операционные риски

CDC — это ещё один компонент, который должен работать круглосуточно. Его отказы проявляются не там, где сломалось.

- **Слот держит WAL.** Коннектор лежит, а диск primary растёт (урок 4). Грубая оценка для Shop B2B: ~50 заказов/с на пике — это ≈400 записей строк в секунду, каждая с индексами даёт порядка 1–3 КБ WAL ⚠️ (оценка, измерь `pg_current_wal_lsn()` на своей нагрузке). Это ~1–4 ГБ в час, за выходные (60 часов) с учётом того, что ночью нагрузка ниже, — десятки гигабайт. Мониторинг `pg_replication_slots` и ограничение `max_slot_wal_keep_size` обязательны. Ограничение спасает primary, но если слот превысил лимит, он становится недействительным и коннектору нужен новый снапшот.
- **Failover.** До PostgreSQL 17 логические слоты не переживали failover на реплику. В PG 17 появились failover-слоты (`failover = true` + синхронизация слотов на standby, `sync_replication_slots`). ⚠️ В managed-сервисах поддержка зависит от провайдера; у Debezium есть соответствующая опция слота (⚠️ сверь имя параметра в документации своей версии).
- **Initial snapshot большой таблицы** — часы и нагрузка. 5 M заказов по ~1 КБ — около 5 ГБ, плюс ~20 M строк заказов. Планируй окно или **incremental snapshot** (Debezium читает таблицу порциями по сигналу из сигнальной таблицы, параллельно с потоком изменений).

## Практика

Дальше всё делаем в DataLab. Порядок: таблица outbox → брокер и Connect → коннектор → потребитель → эксперименты.

### Шаг 1. Outbox-таблица в формате Debezium Outbox Event Router

Outbox Event Router ожидает таблицу с определённым набором колонок: id события, тип агрегата (из него строится имя топика), id агрегата (ключ сообщения), тип события и тело.

```csharp
public sealed class OutboxMessage
{
    public Guid Id { get; set; } = Guid.CreateVersion7();
    public string AggregateType { get; set; } = "";   // → топик outbox.event.<AggregateType>
    public string AggregateId { get; set; } = "";     // → ключ сообщения (порядок по агрегату)
    public string Type { get; set; } = "";            // OrderSubmitted.v1, OrderConfirmed.v1, OrderCancelled.v1
    public string Payload { get; set; } = "";         // jsonb, версионируемый контракт
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
}

// маппинг: таблица outbox_messages, snake_case колонки, payload как jsonb
b.Entity<OutboxMessage>(e =>
{
    e.ToTable("outbox_messages");
    e.Property(x => x.Id).HasColumnName("id");
    e.Property(x => x.AggregateType).HasColumnName("aggregate_type");
    e.Property(x => x.AggregateId).HasColumnName("aggregate_id");
    e.Property(x => x.Type).HasColumnName("type");
    e.Property(x => x.Payload).HasColumnName("payload").HasColumnType("jsonb");
    e.Property(x => x.CreatedAt).HasColumnName("created_at");
});
// или глобально: options.UseNpgsql(cs).UseSnakeCaseNamingConvention() (пакет EFCore.NamingConventions)

// в обработчике — одна транзакция с бизнес-изменением
order.Confirm(paymentId);
db.Outbox.Add(new OutboxMessage
{
    AggregateType = "Order", AggregateId = order.Id.ToString(), Type = "OrderConfirmed.v1",
    Payload = JsonSerializer.Serialize(new OrderConfirmedV1(
        order.Id, order.TenantId, order.Total, order.Version, DateTime.UtcNow))
});
await db.SaveChangesAsync(ct);   // заказ и строка outbox — в одной транзакции
```

**Что заметить:**
- По умолчанию Npgsql EF Core называет колонки как свойства (`"AggregateId"` в кавычках). Коннектору нужны `aggregate_id`, `aggregate_type`, поэтому имена заданы явно (или включена snake_case-конвенция). Без этого Router не найдёт поля.
- Имена событий согласованы с курсами DDD и EDA: `OrderSubmitted`, `OrderConfirmed` (после того как прошла оплата, `PaymentCaptured`), `OrderCancelled`. В брокере логическое имя с версией — `Shop.Orders.OrderSubmitted.v1`; в лабе для краткости тип — `OrderSubmitted.v1`.
- В событие положена **версия заказа** (`order.Version`, растёт на каждое изменение). В уроке 8 она понадобится проекции, чтобы не применить старое событие поверх нового.
- `SaveChangesAsync` — одна транзакция: либо и заказ подтверждён, и событие записано, либо ничего. Dual write исчез.

Строки outbox можно удалять сразу или периодически — Debezium уже прочитал INSERT из WAL. Debezium даже допускает вставку и удаление строки outbox в одной транзакции: в WAL остаётся INSERT, и событие уйдёт, а таблица не растёт. Удаления Router не превращает в события. Но для отладки удобнее хранить строки сутки-двое и чистить по расписанию.

### Шаг 2. Redpanda + Debezium Connect в DataLab

Добавляем в `docker-compose.yml` два сервиса: брокер и Kafka Connect с коннекторами Debezium.

```yaml
  redpanda:
    image: docker.redpanda.com/redpandadata/redpanda:latest   # ⚠️ зафиксируй версию
    command: >
      redpanda start --mode dev-container
      --kafka-addr internal://0.0.0.0:9092,external://0.0.0.0:19092
      --advertise-kafka-addr internal://redpanda:9092,external://localhost:19092
    ports: ["19092:19092"]
  connect:
    image: quay.io/debezium/connect:3.6      # ⚠️ проверь актуальный тег (3.6.x — стабильная на 2026-12-18)
    depends_on: [redpanda, pg]
    environment:
      BOOTSTRAP_SERVERS: redpanda:9092
      GROUP_ID: datalab-connect
      CONFIG_STORAGE_TOPIC: _connect_configs
      OFFSET_STORAGE_TOPIC: _connect_offsets
      STATUS_STORAGE_TOPIC: _connect_status
    ports: ["8083:8083"]
```

**Что заметить:**
- У Redpanda **два listener'а**. Контейнеры (Connect) ходят на `redpanda:9092`, а .NET-приложение на хосте — на `localhost:19092`. Если оставить один адрес `redpanda:9092`, клиент на хосте подключится, получит в метаданных имя `redpanda`, которое на хосте не резолвится, и зависнет. Это самая частая ошибка с Kafka в Docker.
- Kafka Connect хранит свою конфигурацию, offset'ы и статусы в трёх топиках. Offset здесь — позиция WAL (LSN), до которой коннектор дочитал. Именно поэтому после рестарта он продолжает с места, а не с начала.

### Шаг 3. Регистрация коннектора

Коннектор описывается JSON-ом и регистрируется через REST API Connect.

```json
{
  "name": "datalab-pg",
  "config": {
    "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
    "database.hostname": "pg", "database.port": "5432",
    "database.user": "postgres", "database.password": "secret", "database.dbname": "datalab",
    "topic.prefix": "datalab",
    "plugin.name": "pgoutput",
    "slot.name": "debezium_datalab",
    "publication.autocreate.mode": "filtered",
    "table.include.list": "public.outbox_messages,public.products",
    "key.converter": "org.apache.kafka.connect.storage.StringConverter",
    "value.converter": "org.apache.kafka.connect.json.JsonConverter",
    "value.converter.schemas.enable": "false",
    "transforms": "outbox",
    "transforms.outbox.type": "io.debezium.transforms.outbox.EventRouter",
    "transforms.outbox.predicate": "isOutbox",
    "transforms.outbox.table.field.event.key": "aggregate_id",
    "transforms.outbox.table.fields.additional.placement": "type:header:eventType",
    "transforms.outbox.table.expand.json.payload": "true",
    "transforms.outbox.route.by.field": "aggregate_type",
    "predicates": "isOutbox",
    "predicates.isOutbox.type": "org.apache.kafka.connect.transforms.predicates.TopicNameMatches",
    "predicates.isOutbox.pattern": "datalab.public.outbox_messages"
  }
}
```

```bash
curl -X POST -H "Content-Type: application/json" --data @connector.json http://localhost:8083/connectors
curl http://localhost:8083/connectors/datalab-pg/status
```

**Что заметить:**
- `table.include.list` — это и есть publication: изменения `orders` и `customers` напрямую не уходят. Заказы наружу идут только как события из outbox.
- `predicate` = `isOutbox`: Router применяется **только** к сообщениям из таблицы outbox. Изменения `products` проходят как обычные CDC-события в топик `datalab.public.products`.
- `route.by.field = aggregate_type`: значение `Order` превращается в топик `outbox.event.Order` (шаблон по умолчанию `outbox.event.${routedByValue}`).
- `type:header:eventType` — тип события кладётся в заголовок `eventType`, потребитель может выбирать обработчик, не разбирая тело.
- Конвертеры: ключ — простая строка (id заказа), значение — JSON без обёртки `{schema, payload}`. А `expand.json.payload` разворачивает колонку `jsonb` в настоящий JSON, а не в строку с экранированными кавычками.
- Пароль в JSON допустим только в лабе. В продакшене — секреты Connect (config providers) и отдельная роль с правом `REPLICATION`, а не `postgres`.

> ⚠️ Имена колонок outbox в snake_case (`aggregate_id`, `aggregate_type`) требуют явных `table.field.event.*`/`route.by.field` — дефолты Router рассчитаны на `aggregateid`/`aggregatetype`. Имена параметров (включая `expand.json.payload` и конвертеры) сверь с debezium.io/documentation (outbox-event-router) для своей версии.

Проверка: создай заказ через API и посмотри в топик.

```bash
docker compose exec redpanda rpk topic consume outbox.event.Order -n 1
```

Ожидаемый результат: ключ — id заказа, в заголовках `id` и `eventType`, тело — JSON события.

### Шаг 4. Идемпотентный потребитель (.NET, Confluent.Kafka)

Потребитель живёт в `DataLab.Projector`. Его задача: прочитать событие, применить его к своим данным **ровно один раз по эффекту**, даже если событие пришло дважды, и только потом сдвинуть offset.

Сначала таблица inbox в БД проекций:

```sql
CREATE TABLE inbox (
    consumer     text        NOT NULL,     -- имя потребителя: у каждого свой учёт
    event_id     uuid        NOT NULL,
    processed_at timestamptz NOT NULL,
    PRIMARY KEY (consumer, event_id)
);
```

Теперь сам потребитель:

```csharp
public sealed class OrderEventsConsumer(
    IServiceScopeFactory scopes, IConfiguration config, ILogger<OrderEventsConsumer> log) : BackgroundService
{
    private const string ConsumerName = "projector-orders";

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        await Task.Yield();   // Consume блокирует поток — не держим старт хоста

        var cfg = new ConsumerConfig
        {
            BootstrapServers = config["Kafka:BootstrapServers"] ?? "localhost:19092",
            GroupId = ConsumerName,
            EnableAutoCommit = false, AutoOffsetReset = AutoOffsetReset.Earliest
        };
        using var consumer = new ConsumerBuilder<string, string>(cfg).Build();
        consumer.Subscribe("outbox.event.Order");

        try
        {
            while (!ct.IsCancellationRequested)
            {
                var msg = consumer.Consume(ct);
                var eventId = Guid.Parse(Encoding.UTF8.GetString(msg.Message.Headers.GetLastBytes("id")));

                await using var scope = scopes.CreateAsyncScope();
                var db = scope.ServiceProvider.GetRequiredService<ProjectionDb>();

                // inbox и применение — в одной транзакции БД проекции
                await using var tx = await db.Database.BeginTransactionAsync(ct);
                var inserted = await db.Database.ExecuteSqlInterpolatedAsync(
                    $"INSERT INTO inbox (consumer, event_id, processed_at) VALUES ({ConsumerName}, {eventId}, now()) ON CONFLICT DO NOTHING", ct);
                if (inserted == 1)
                    await Apply(db, msg.Message, ct);          // повтор: inserted == 0, эффект не применяется
                else
                    log.LogDebug("Duplicate event {EventId} skipped", eventId);
                await tx.CommitAsync(ct);

                consumer.Commit(msg);                          // offset — только после коммита БД
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        finally
        {
            consumer.Close();                                  // корректно выходим из consumer group
        }
    }

    private static Task Apply(ProjectionDb db, Message<string, string> message, CancellationToken ct)
    {
        var eventType = Encoding.UTF8.GetString(message.Headers.GetLastBytes("eventType"));
        // разбор message.Value по eventType и запись в read model — урок 8
        return Task.CompletedTask;
    }
}
```

**Что заметить:**
- **Порядок действий:** транзакция БД (inbox + эффект) → коммит → `consumer.Commit(msg)`. Если процесс упадёт между коммитом БД и коммитом offset'а, событие придёт снова, но inbox его отсеет. Если сделать наоборот (сначала offset), падение между ними **потеряет** событие.
- В исходной версии вставка в inbox и `Apply` шли без общей транзакции. Тогда падение после inbox, но до `Apply`, навсегда пометило бы событие обработанным, хотя эффекта нет. Отсюда явный `BeginTransactionAsync`.
- `await Task.Yield()` в начале: `Consume` синхронный и блокирует поток. Без `Yield` `ExecuteAsync` не вернёт управление, и хост не достроит запуск остальных сервисов.
- В inbox есть колонка `consumer`: если в том же процессе появится второй потребитель тех же событий (например, индексатор), у него будет свой учёт.
- `Commit` на каждое сообщение — просто, но медленно. При большом потоке коммитят пачками (каждые N сообщений или раз в секунду). Inbox делает это безопасным: перечитанные сообщения отсеются.

> ⚠️ Заголовок `id` выставляет Outbox Event Router по умолчанию (id строки outbox) — проверь в своей версии. Если заголовка нет, `GetLastBytes` бросит исключение: такие сообщения стоит отправлять в DLQ, а не валить потребителя ([[Event-Driven Architecture и брокеры — курс/11 — DLQ, poison messages и replay|урок 11 курса EDA]]).

### Шаг 5. Альтернатива без Kafka

Npgsql умеет читать logical replication напрямую (`LogicalReplicationConnection` + `pgoutput`) — подходит для небольшого .NET-воркера, который сам ведёт слот. Но всё, что даёт Kafka Connect (offsets, рестарты, снапшоты, SMT), придётся писать самому. Ещё один вариант — Debezium Server: тот же Debezium, но публикует не в Kafka, а, например, в Redis Streams, NATS или облачную очередь. Для Shop B2B, где потребителей уже четыре (аналитика, поиск, проектор, векторный индекс), Kafka/Redpanda оправдана: каждый потребитель читает поток сам, в своём темпе, а события хранятся и могут быть перечитаны.

## Грабли

> [!warning] CDC доменных таблиц как публичный контракт
> **Симптом:** переименовал колонку `orders.total` в `orders.total_amount` — сломал три чужих сервиса, о которых даже не знал.
> **Почему плохо:** CDC таблицы публикует твою внутреннюю схему. Любая миграция становится изменением публичного API.
> **Что вместо:** наружу — только outbox с версионируемыми событиями. CDC таблиц — только для своих производных копий, которые меняются в том же репозитории.

> [!warning] Ключ сообщения не равен id агрегата
> **Симптом:** `OrderConfirmed` обработан раньше `OrderSubmitted`, в read model заказ «завис» в статусе `Submitted`.
> **Почему плохо:** порядок в Kafka есть только внутри партиции. С ключом `null` или `event_id` события одного заказа разлетаются по разным партициям и обрабатываются параллельно.
> **Что вместо:** ключ = id агрегата (`aggregate_id` → `table.field.event.key`). Для страховки от перестановок — версия агрегата в событии (урок 8).

> [!warning] Коннектор остановлен на выходные
> **Симптом:** в понедельник диск primary заполнен, PostgreSQL перестаёт принимать запись — лежит весь Shop B2B, а не только аналитика.
> **Почему плохо:** слот держит WAL, пока коннектор не подтвердит позицию. Отказ второстепенного компонента роняет главный.
> **Что вместо:** алерт на размер удерживаемого слотом WAL (`pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)`) и `max_slot_wal_keep_size` как последний предохранитель. Неиспользуемые слоты удалять.

> [!warning] Потребитель не идемпотентен
> **Симптом:** после рестарта коннектора или ребаланса консьюмеров выручка тенанта в аналитике удвоилась.
> **Почему плохо:** доставка at-least-once — повторы не ошибка, а норма. Неидемпотентный эффект («прибавить сумму») применится дважды.
> **Что вместо:** inbox-таблица в одной транзакции с эффектом или идемпотентные upsert'ы с версией. Offset коммитить после коммита БД.

> [!warning] Dual write «с ретраями»
> **Симптом:** «мы обернули публикацию в Polly с тремя ретраями, теперь надёжно». Через месяц события всё равно теряются: процесс убили во время ретраев.
> **Почему плохо:** ретраи уменьшают окно, но не закрывают его: между коммитом и публикацией по-прежнему нет атомарности.
> **Что вместо:** outbox. Ретраи нужны внутри доставщика outbox, а не вместо него.

> [!warning] Ожидание полного образа строки без REPLICA IDENTITY FULL
> **Симптом:** индексатор затёр описания товаров строкой `__debezium_unavailable_value` или не смог понять, что удалено.
> **Почему плохо:** по умолчанию в WAL нет старых значений и неизменённых TOAST-полей.
> **Что вместо:** либо `ALTER TABLE products REPLICA IDENTITY FULL` (больше WAL), либо потребитель, который игнорирует placeholder и при необходимости дочитывает строку из SoT.

## 💡 Архитектор-угол

В design doc зафиксируй **карту потоков данных**: SoT → механизм (outbox / CDC / polling) → транспорт → потребители → допустимый lag → владелец. Каждая стрелка — это SLO и алерт. Если у стрелки нет владельца, в 3 часа ночи при заполненном диске primary её никто не будет чинить.

Для небольших проектов без Kafka разумная эволюция: polling outbox (MassTransit EF Outbox, как в [[pet project How to learn microservices|пет-проекте]]) → log-based outbox, когда понадобится больше потребителей. Код записи при этом не меняется, это аргумент начать с outbox сразу, даже если пока опрос.

Managed-варианты на AWS: MSK Connect с Debezium или DMS; на Azure: Event Hubs (Kafka API) + Debezium. ⚠️ Проверь поддержку logical replication у конкретного managed PostgreSQL (параметр `rds.logical_replication` в RDS/Aurora, `wal_level` в Azure Flexible Server) и поддержку failover-слотов (PG 17).

На ревью задавай три вопроса к любому новому потоку: «что будет, если брокер недоступен 10 минут?», «что будет, если событие придёт дважды?», «кто получит алерт, если поток встал?».

## Самопроверка

> [!question]- Почему dual write ненадёжен?
> Две записи без общей транзакции: сбой между ними оставляет копии в разных состояниях навсегда. Публикация до коммита рождает события о несуществующих изменениях, публикация после — теряет события при сбое. К тому же порядок публикаций не совпадает с порядком коммитов, а ручные правки в БД вообще не попадают в поток.

> [!question]- Чем log-based outbox лучше polling outbox, и что общего?
> Общее — событие пишется в одной транзакции с данными, поэтому ничего не теряется. Log-based читает WAL: нет нагрузки polling, задержка меньше, порядок соответствует коммитам. Цена — Debezium/Kafka Connect в эксплуатации. Переход с одного на другой не меняет код записи.

> [!question]- Когда CDC доменных таблиц допустим?
> Для внутренних производных копий своего контекста: поиск, аналитика, векторный индекс. Их код меняется вместе со схемой. Не для контрактов с другими сервисами: там схема таблиц становится публичным API.

> [!question]- Как гарантировать порядок событий одного заказа в Kafka?
> Ключ сообщения = id агрегата → одна партиция → порядок сохраняется; потребитель обрабатывает партицию последовательно. Для страховки событие несёт версию агрегата, и потребитель не применяет более старую версию поверх новой.

> [!question]- Что такое REPLICA IDENTITY FULL и когда она нужна?
> Режим, при котором в WAL пишется полный старый образ строки при UPDATE/DELETE. Нужна, если потребителю важен before-образ, неключевые поля удалённой строки или неизменённые большие (TOAST) поля в update-событии; цена — больше WAL.

> [!question]- Коннектор Debezium упал в пятницу вечером. Что произойдёт к понедельнику и как это предотвратить?
> Replication slot продолжает держать WAL с последней подтверждённой позиции, и при сотнях записей в секунду за выходные накопятся десятки гигабайт. Диск primary может заполниться, и тогда встанет запись во всю БД. Нужны алерт на удерживаемый слотом WAL, `max_slot_wal_keep_size` как предохранитель и дежурный владелец потока.

> [!question]- В каком порядке потребитель должен коммитить транзакцию БД и offset Kafka и почему?
> Сначала транзакция БД (inbox + эффект), потом offset. Падение между ними даст повторную доставку, которую отсеет inbox. Обратный порядок при падении потеряет событие: offset сдвинут, эффекта нет.

> [!question]- Зачем Outbox Event Router, если Debezium и так может публиковать изменения таблицы outbox?
> Без него в топик ушло бы событие «в таблицу `outbox_messages` вставлена строка» со всеми колонками и метаданными CDC, в один топик для всех агрегатов. Router превращает строку в доменное событие: топик по `aggregate_type`, ключ по `aggregate_id`, тело из `payload`, тип в заголовке. Потребитель видит чистый контракт.

## Задание

- [ ] **1.** Добавить `outbox_messages` в DataLab и запись `OrderSubmitted.v1` / `OrderConfirmed.v1` (в исходной версии урока — `OrderCreated.v1` / `OrderPaid.v1`) в той же транзакции.

> [!info] Как делать задание 1
> **Зачем.** Outbox — фундамент всех потоков курса. Без него урок 8 (проекции) и урок 11 (lakehouse) строились бы на dual write.
>
> **Как это выглядит на реальных проектах.** Outbox появляется как часть инфраструктуры модуля: таблица, базовый метод «добавить событие» и правило в code review «никаких `producer.Produce` в обработчиках». Часто его даёт библиотека (MassTransit EF Outbox), но формат таблицы под Debezium делают сами.
>
> **Как делать.**
> 1. Добавь сущность `OutboxMessage` и маппинг из шага 1 (snake_case-колонки, `payload` — `jsonb`), сгенерируй миграцию.
> 2. Добавь в `Order` поле `Version` (`long`), которое увеличивается при каждом изменении заказа.
> 3. Опиши контракты `OrderSubmittedV1`, `OrderConfirmedV1`, `OrderCancelledV1` как `record` с `OrderId`, `TenantId`, `Version`, `OccurredAt` и нужными полями (`CustomerName`, `Total`, `PaidAt`).
> 4. В обработчиках создания, подтверждения и отмены добавляй строку outbox **до** `SaveChangesAsync`.
> 5. Проверь в `psql`, что после запроса в `outbox_messages` появилась строка, а при искусственной ошибке после изменения заказа (брось исключение перед `SaveChangesAsync`) не появилось ни заказа, ни события.
> 6. Запиши в `lab/07-cdc.md`, что проверил и как.
>
> **Частичный пример контракта:**
>
> ```csharp
> public sealed record OrderConfirmedV1(Guid OrderId, Guid TenantId, decimal Total, long Version, DateTime PaidAt);
> ```
>
> **Готово, когда:** три события пишутся в одной транзакции с изменением заказа; колонки называются `aggregate_type`, `aggregate_id`, `type`, `payload`; откат транзакции не оставляет «сиротских» событий.
>
> **Время:** ~30 мин.

- [ ] **2.** Поднять Redpanda + Debezium, зарегистрировать коннектор с Outbox Event Router и CDC таблицы `products`.

> [!info] Как делать задание 2
> **Зачем.** Увидеть своими глазами, как изменение в PostgreSQL через WAL превращается в сообщение в топике, и какие два вида событий получаются (доменное из outbox и «строка изменилась» из CDC).
>
> **Как это выглядит на реальных проектах.** Конфигурация коннектора лежит в репозитории (`deploy/connect/datalab-pg.json`) и применяется пайплайном, а не руками через `curl`. Для PostgreSQL заводят отдельную роль с `REPLICATION` и правами только на нужные таблицы.
>
> **Как делать.**
> 1. Добавь сервисы `redpanda` и `connect` из шага 2 в `docker-compose.yml`, проверь, что `pg` запущен с `wal_level=logical`.
> 2. Положи `connector.json` из шага 3 в `deploy/connect/`, зарегистрируй его и убедись, что статус `RUNNING`.
> 3. Проверь в PostgreSQL: `SELECT slot_name, active FROM pg_replication_slots;` и `SELECT * FROM pg_publication_tables;`.
> 4. Создай и подтверди заказ через API, посмотри топик `outbox.event.Order` (`rpk topic consume`). Измени цену товара в `psql` и посмотри `datalab.public.products`.
> 5. Сравни два сообщения и запиши в `lab/07-cdc.md`: чем доменное событие отличается от CDC-события строки.
>
> **Готово, когда:** в `outbox.event.Order` приходят события с ключом = id заказа и заголовком `eventType`; в `datalab.public.products` приходят изменения с `before`/`after`; слот активен; в `lab/07-cdc.md` есть сравнение двух видов событий.
>
> **Время:** ~40 мин.

- [ ] **3.** Написать в `DataLab.Projector` идемпотентного потребителя с inbox-таблицей.

> [!info] Как делать задание 3
> **Зачем.** Потребитель — то место, где at-least-once превращается либо в корректные данные, либо в удвоенную выручку. В уроке 8 этот же каркас будет строить read model.
>
> **Как это выглядит на реальных проектах.** Общий базовый класс или библиотека (MassTransit, свой `KafkaConsumerHost`) инкапсулирует цикл «транзакция → inbox → эффект → коммит → offset», а конкретные обработчики пишут только `Apply`. Inbox чистят по расписанию (хранят дольше, чем самое долгое окно повторной доставки).
>
> **Как делать.**
> 1. Создай таблицу `inbox` из шага 4 в БД проекций.
> 2. Добавь `OrderEventsConsumer` как hosted service, адрес брокера — из конфигурации (`Kafka:BootstrapServers`).
> 3. В `Apply` пока просто логируй тип события и id заказа.
> 4. Добавь счётчики: обработано, пропущено как дубль, ошибки.
> 5. Запусти, создай несколько заказов, проверь, что каждое событие записано в inbox один раз.
>
> **Готово, когда:** inbox и эффект в одной транзакции; offset коммитится после коммита БД; повторная обработка того же сообщения не меняет данные и увеличивает счётчик дублей; процесс корректно останавливается по Ctrl+C.
>
> **Время:** ~40 мин.

- [ ] **4.** Эксперименты: убить Connect посреди потока (увидеть повторы), остановить на 15 минут (рост WAL), сделать `ALTER TABLE products ADD COLUMN` (что увидел потребитель).

> [!info] Как делать задание 4
> **Зачем.** Все гарантии из теории проверяются только сбоями. После этого задания «at-least-once» и «слот держит WAL» перестанут быть словами.
>
> **Как это выглядит на реальных проектах.** Такие эксперименты оформляют как game day или chaos-тест перед запуском потока в прод, а результат — как пороги алертов и шаги runbook'а.
>
> **Как делать.**
> 1. **Повторы.** Запусти генерацию заказов (например, цикл из `DataLab.Seed` на 50 заказов/с). Сделай `docker compose kill connect`, через минуту `start`. Сравни число событий в топике с числом строк в outbox за этот период и счётчик дублей у потребителя.
> 2. **Рост WAL.** Останови Connect на 15 минут при той же нагрузке и раз в минуту выполняй запрос ниже. Запиши, сколько WAL удержано и с какой скоростью он растёт; пересчитай на 60 часов выходных.
> 3. **Схема.** Выполни `ALTER TABLE products ADD COLUMN warranty_months int;`, измени товар, посмотри, что пришло в `datalab.public.products` и не упал ли потребитель.
> 4. Запиши результаты и выводы (порог алерта, значение `max_slot_wal_keep_size`) в `lab/07-cdc.md`.
>
> ```sql
> SELECT slot_name, active,
>        pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)) AS retained_wal
> FROM pg_replication_slots;
> ```
>
> **Готово, когда:** ты видел дубли и убедился, что inbox их отсеял; знаешь скорость роста WAL на своей нагрузке и предложил порог алерта; описал, как изменение схемы отразилось в CDC-сообщениях.
>
> **Время:** ~40 мин.

- [ ] **5.** В `docs/data-design.md` раздел **7. Data flows**: карта потоков с механизмом, lag-SLO и владельцем.

> [!info] Как делать задание 5
> **Зачем.** Через полгода никто не вспомнит, кто читает слот `debezium_datalab` и что сломается, если его удалить. Карта потоков отвечает на это за минуту.
>
> **Как это выглядит на реальных проектах.** В design doc есть диаграмма потоков (как mermaid из теории) и таблица, по которой настроены алерты. При добавлении нового потребителя PR обязательно обновляет таблицу.
>
> **Как делать.**
> 1. Перечисли все потоки: заказы → проектор, заказы → аналитика, товары → поиск, товары → векторный индекс (урок 12, пока план).
> 2. Для каждого заполни строку таблицы.
> 3. Добавь mermaid-диаграмму и раздел «Алерты»: удерживаемый WAL, статус коннектора, lag потребителей.
>
> **Шаблон:**
>
> ```markdown
> ## 7. Data flows
>
> | Поток | SoT | Механизм | Транспорт / топик | Потребитель | Допустимый lag | Владелец | Алерт |
> |---|---|---|---|---|---|---|---|
> | Заказы → «Мои заказы» | orders | outbox + CDC | outbox.event.Order | DataLab.Projector | p99 < 5 с | команда Orders | lag > 30 с |
> | Товары → поиск | products | CDC таблицы | datalab.public.products | индексатор поиска | < 1 мин | команда Catalog | ... |
> ```
>
> **Готово, когда:** у каждого потока есть механизм, допустимый lag, владелец и алерт; outbox-топики и CDC-топики явно различены; есть алерт на удерживаемый слотом WAL.
>
> **Время:** ~20 мин.
