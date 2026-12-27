[[07 — Контракты модулей и интеграция|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Vertical slices vs layered]]

# Урок 8 — Domain events и outbox

> [!summary] Коротко
> В уроке 7 модули научились разговаривать командами и событиями, но доставляла их **наивная шина**: сохранили данные — и сразу вызвали обработчики. Она теряет сообщения при падении процесса, держит покупателя в ожидании всей цепочки и роняет запрос из-за ошибки чужого подписчика. Этот урок делает доставку **надёжной**.
>
> Идея одна: **намерение отправить сообщение сохраняется в базу в той же транзакции, что и сами данные**. Для этого у каждого модуля есть таблица **outbox** («исходящие»). Заказ и строка «надо отправить `ReserveStock`» записываются вместе — либо обе, либо ни одной. Потом фоновый процесс (**dispatcher**) читает outbox и доставляет сообщения обработчикам.
>
> Такая доставка гарантирует «**хотя бы один раз**» (at-least-once): сообщение не потеряется, но иногда придёт дважды. Поэтому у получателя есть таблица **inbox** («входящие»): обработчик записывает туда ID сообщения и, увидев уже знакомый ID, ничего не делает.
>
> Откуда берутся сообщения? Часто — из **domain events**, которые агрегат поднимает при изменении (`OrderSubmittedDomainEvent` из урока 5). Внутри модуля их обрабатывают сразу, в той же транзакции. Для соседей их **переводят** в integration events (`OrderSubmitted` из урока 7) и кладут в outbox.
>
> Всё это нужно даже в монолите, где один процесс и одна база: между «сохранили» и «доставили» процесс может упасть.

## Цель

После урока ты сможешь:

1. Объяснить на примере Shop, где именно наивная шина теряет сообщения и почему «у нас же один процесс» не спасает.
2. Реализовать outbox: таблицу, запись в одной транзакции с данными, фоновую доставку.
3. Объяснить, почему доставка бывает «хотя бы один раз», и защитить обработчики inbox'ом.
4. Отличить domain event от integration event и решить, какие domain events переводить для соседей.
5. Выбрать, когда обрабатывать domain events: до коммита или после.
6. Настроить эксплуатацию outbox: очистку, алерты, метрики.

## Где мы в курсе и зачем этот урок

Что у нас уже есть:

- **Урок 5.** Агрегаты `Order` и `StockItem` поднимают доменные события через `Raise(...)`: `OrderSubmittedDomainEvent`, `OrderCancelledDomainEvent`. Пока их никто не читает — они просто копятся в списке `DomainEvents`.
- **Урок 6.** У каждого модуля своя схема в PostgreSQL (`orders`, `inventory`, …) и свой `DbContext`.
- **Урок 7.** Контракты: команды (`ReserveStock`, `RequestPayment`), integration events (`StockReserved`, `PaymentCaptured`), обработчики в Orders, которые ведут заказ от резерва к подтверждению. И наивная шина `InProcessBus` с методом `FlushAsync`.

В конце урока 7 мы записали **три недостатка** наивной шины:

1. **Всё синхронно в одном HTTP-запросе.** Покупатель нажал «Оформить» и ждёт, пока пройдут резерв, оплата и письмо.
2. **Сообщение теряется при падении.** Процесс упал после `SaveChangesAsync`, но до `FlushAsync` — заказ сохранён, а команда `ReserveStock` исчезла навсегда.
3. **Ошибка подписчика роняет запрос.** Notifications бросил исключение — покупатель видит ошибку, хотя заказ уже сохранён.

Этот урок закрывает все три. Модули при этом почти не меняются: они по-прежнему зовут `bus.Send(...)` и `bus.Enqueue(...)` через тот же интерфейс `IIntegrationEventPublisher`. Меняется то, что за ним стоит.

Что будет дальше с результатом урока:

| Результат урока | Где используется |
|---|---|
| Папка `Infrastructure/Outbox` в каждом модуле | Структура модуля по фичам — урок 9 |
| In-tx обработчики domain events | Строка read model создаётся в той же транзакции, что и заказ — урок 10 |
| Integration-обработчики с inbox | Projector'ы read models — урок 10 |
| Архив обработанных outbox-сообщений | Пересборка read model «переигрыванием» событий — урок 10 |
| Dispatcher outbox'а | В уроке 12 он начинает публиковать в RabbitMQ вместо вызова методов |
| Правило «обработчик идемпотентен, inbox есть» | Чек-лист готовности модуля к выделению — урок 12, практикум — урок 14 |

## Термины

Как и в уроке 7, сначала просто прочитай — все термины встретятся в истории ниже.

- **Domain event (доменное событие)** — факт, который агрегат объявляет при изменении: `order.Submit()` поднимает `OrderSubmittedDomainEvent`. Это внутреннее дело модуля: его можно свободно переименовать, в нём можно держать типы модели (`OrderId`, `Money`).
- **Integration event** — факт для **других** модулей, часть контракта из урока 7: `OrderSubmitted(Guid OrderId, decimal Total, ...)`. Только примитивы, менять осторожно.
- **Трансляция (mapping)** — перевод domain event в integration event. В Shop этим занимается класс-маппер в модуле: «из `OrderSubmittedDomainEvent` сделай `OrderSubmitted`».
- **Dispatch domain events** — вызов обработчиков доменных событий. Вопрос в том, **когда**: до коммита транзакции (в той же транзакции) или после.
- **Outbox (исходящие)** — таблица `outbox_messages` в схеме модуля. Каждая строка — сообщение, которое надо доставить. Пишется **в той же транзакции**, что и бизнес-данные. Подробно о паттерне — [[Transactional Outbox]].
- **Dispatcher (или relay)** — фоновый процесс (`BackgroundService`), который раз в секунду читает из outbox недоставленные строки, доставляет их обработчикам и отмечает доставленными.
- **At-least-once (хотя бы один раз)** — гарантия доставки: сообщение точно дойдёт, но может дойти дважды. См. [[At-Least-Once Delivery]].
- **Inbox (входящие)** — таблица `inbox_messages` у получателя с уникальным ключом `(message_id, handler)`. Обработчик вставляет туда строку перед работой; если строка уже есть — сообщение обработано раньше, выходим. См. [[Idempotency]].
- **Идемпотентность** — свойство операции: повторный вызов даёт тот же результат, что и первый. «Отметить заказ подтверждённым» идемпотентно, если второй вызов ничего не меняет.
- **`SaveChangesInterceptor`** — хук EF Core, который вызывается при каждом `SaveChangesAsync`. Через него мы незаметно для модулей собираем domain events и пишем outbox.
- **`FOR UPDATE SKIP LOCKED`** — конструкция PostgreSQL: «заблокируй выбранные строки, а уже заблокированные другими — пропусти». Позволяет нескольким копиям dispatcher'а работать параллельно и не брать одни и те же сообщения.

## Теория

### 1. Как наивная шина ломается в реальной жизни

Суббота, распродажа. В 12:00 команда выкатывает новую версию Shop, и старый процесс останавливается. В этот момент покупательница Анна нажимает «Оформить заказ». Код из урока 7:

```csharp
order.Submit(now);
await db.SaveChangesAsync(ct);                 // ✅ заказ сохранён: статус Submitted
bus.Send(new ReserveStock(...));
bus.Enqueue(new OrderSubmitted(...));
await bus.FlushAsync(ct);                      // 💥 процесс остановили здесь
```

Что получилось:

- в базе заказ Анны в статусе `Submitted`;
- команда `ReserveStock` жила только в памяти процесса и пропала;
- склад ничего не отложил, оплату никто не попросит, письмо не придёт;
- заказ навсегда завис в `Submitted`. Никакой ошибки в логах — ведь `SaveChangesAsync` прошёл успешно.

Анна пишет в поддержку через три дня. Поддержка не понимает, что случилось: ошибок нет, заказ «в обработке».

«Это редкость», — скажешь ты. Но причин для такого обрыва много: деплой, перезапуск App Service, нехватка памяти (OOM), таймаут базы на втором запросе, падение подписчика. На тысяче заказов в день «редкость» превращается в пару потерянных заказов в неделю.

**А если отправить до сохранения?** Поменяем местами:

```csharp
bus.Send(new ReserveStock(...));
await bus.FlushAsync(ct);                      // склад уже отложил товар
await db.SaveChangesAsync(ct);                 // 💥 конфликт версии — заказ НЕ сохранился
```

Теперь хуже: склад держит резерв под заказ, которого нет. Обработчики узнали о факте, который не случился.

Корень проблемы: **два действия — «сохранить данные» и «отправить сообщение» — не атомарны**. Между ними всегда есть щель, и процесс может умереть именно в ней. Внутри одного процесса щель маленькая, но она есть.

### 2. Идея outbox: лоток «исходящие»

Вспомним аналогию из урока 7: модули — это отделы компании. Отдел заказов оформил заказ и должен отправить складу служебную записку. Как не забыть её отправить, если сотрудник может уйти домой в любой момент?

Ответ старый как бюрократия: **записку кладут в лоток «исходящие» в тот же момент, когда подшивают заказ в папку**. Это одно действие. Курьер раз в час обходит лотки и разносит записки. Если курьер заболел — записки полежат и дождутся следующего. Если сотрудник ушёл — записка уже в лотке, её никто не потеряет.

В Shop лоток «исходящие» — это таблица `orders.outbox_messages` в той же базе и той же схеме, что и заказы. А «одно действие» — это **одна транзакция базы данных**:

```sql
BEGIN;
  UPDATE orders.orders SET status = 'Submitted', version = 4 WHERE id = '...';
  INSERT INTO orders.outbox_messages (id, type, payload, ...) VALUES (..., 'Shop.Inventory.ReserveStock.v1', '{...}');
  INSERT INTO orders.outbox_messages (id, type, payload, ...) VALUES (..., 'Shop.Orders.OrderSubmitted.v1', '{...}');
COMMIT;
```

Транзакция либо проходит целиком, либо откатывается целиком. Значит:

- заказ сохранился → сообщения точно в outbox;
- заказ не сохранился → сообщений тоже нет.

Щели больше нет. А курьер — это **dispatcher**: фоновый процесс, который читает outbox и доставляет сообщения.

### 3. История заказа Анны с outbox — шаг за шагом

Вернёмся в субботу, но теперь с outbox.

```mermaid
sequenceDiagram
    participant H as SubmitOrder handler
    participant A as Order aggregate
    participant I as Interceptor
    participant DB as Postgres (schema orders)
    participant D as Outbox dispatcher (BackgroundService)
    participant R as ReserveStockHandler (Inventory)
    participant IN as inbox (schema inventory)
    H->>A: ① order.Submit()
    A-->>A: Raise(OrderSubmittedDomainEvent)
    H->>H: ② bus.Send(ReserveStock) — пока только в памяти
    H->>I: ③ SaveChangesAsync
    I->>I: domain handlers (in-tx) + маппер: OrderSubmitted
    I->>DB: ④ INSERT/UPDATE orders + INSERT outbox_messages (одна транзакция)
    H-->>H: ответ Анне: «заказ принят»
    D->>DB: ⑤ SELECT ... FOR UPDATE SKIP LOCKED
    D->>R: ⑥ ReserveStock (MessageId)
    R->>IN: ⑦ INSERT inbox(MessageId, handler) — уникальный ключ
    R->>R: бизнес-логика + SaveChanges (одна транзакция с inbox)
    D->>DB: ⑧ UPDATE outbox SET processed_at
```

**① Агрегат поднимает доменное событие.** `order.Submit()` проверяет правила и вызывает `Raise(new OrderSubmittedDomainEvent(...))`. Событие пока просто лежит в списке внутри агрегата.

**② Обработчик просит отправить команду.** `bus.Send(new ReserveStock(...))` — тот же вызов, что в уроке 7. Но теперь шина ничего не доставляет: она только запоминает сообщение до сохранения.

**③ `SaveChangesAsync` и interceptor.** Перед записью в базу EF Core вызывает наш interceptor. Он:
- собирает доменные события из всех изменённых агрегатов;
- вызывает их внутренних обработчиков (если есть) — в той же транзакции;
- переводит те события, что нужны соседям, в integration events (`OrderSubmittedDomainEvent` → `OrderSubmitted`);
- добавляет в контекст строки outbox: `OrderSubmitted` и запомненную `ReserveStock`.

**④ Одна транзакция.** Заказ и обе строки outbox уходят в базу вместе. Анне сразу отвечают «заказ принят» — она **не ждёт** склада, оплату и письмо. Первый недостаток наивной шины закрыт.

Если процесс остановится сразу после шага ④ — ничего страшного. Сообщения лежат в таблице. Новый процесс поднимется, его dispatcher их найдёт. **Второй недостаток закрыт.**

**⑤ Dispatcher забирает пачку.** Раз в секунду он выбирает до 50 недоставленных строк, блокируя их, чтобы другая копия dispatcher'а (если приложение запущено в двух экземплярах) взяла другие.

**⑥ Доставка.** Dispatcher десериализует `ReserveStock` и вызывает обработчик в Inventory — так же, как наивная шина, но уже в фоне, в отдельном DI-scope. Если обработчик бросит исключение, dispatcher запишет ошибку и попробует позже, а запрос Анны давно завершился. **Третий недостаток закрыт.**

**⑦ Inbox у получателя.** Обработчик Inventory первым делом вставляет `(MessageId, "ReserveStockHandler")` в свою таблицу `inventory.inbox_messages` — в той же транзакции, где резервирует товар. Зачем — следующий раздел.

**⑧ Отметка «доставлено».** Dispatcher ставит `processed_at`. Строка больше не выбирается.

### 4. Почему сообщения иногда приходят дважды

Посмотри внимательно на шаги ⑥ и ⑧. Между «обработчик отработал» и «dispatcher отметил доставку» тоже есть щель. Если процесс упадёт в ней:

- склад уже зарезервировал товар и закоммитил это;
- в outbox строка всё ещё без `processed_at`;
- после перезапуска dispatcher доставит `ReserveStock` **ещё раз**.

Можно ли поменять порядок — сначала отметить, потом доставить? Тогда падение между ними **потеряет** сообщение — мы вернулись к исходной проблеме. Выбор такой:

| Порядок | Что при падении в щели | Название гарантии |
|---|---|---|
| Отметить → доставить | Сообщение потеряно | At-most-once («не больше одного раза») |
| Доставить → отметить | Сообщение придёт повторно | At-least-once («хотя бы один раз») |

Для заказов потеря недопустима, поэтому выбирают **at-least-once** — и учатся жить с дубликатами. «Exactly-once» (ровно один раз) на уровне доставки между двумя хранилищами честно не бывает; его добиваются тем, что **обработка** дубликата ничего не меняет.

**Inbox — журнал входящих.** В канцелярии каждую входящую записку регистрируют под номером. Пришла записка с уже зарегистрированным номером — значит, это копия, её откладывают. В Shop номер — это `MessageId` (ID строки outbox), а журнал — таблица `inbox_messages` с уникальным ключом `(message_id, handler)`. Почему в ключе ещё и имя обработчика? Одно событие `OrderSubmitted` могут обрабатывать два разных обработчика в одном модуле, и каждый должен отработать его один раз.

Ключевая деталь: строка в inbox вставляется **в той же транзакции**, что и бизнес-изменение. Если обработчик упадёт посередине, откатится и резерв, и запись в inbox — при повторе всё выполнится заново, как будто первого раза не было. Если бы inbox писался отдельно, можно было бы получить «в журнале отмечено, а резерва нет».

**Inbox и проверка состояния — не одно и то же, хорошо иметь оба.** В уроке 7 обработчики уже защищались «по состоянию»: `if (order.Status != OrderStatus.Submitted) return;`. Это доменная идемпотентность: она понимает смысл («подтверждать уже подтверждённое бессмысленно»). Inbox — техническая: он не знает смысла, но защищает любой обработчик от повторной обработки того же сообщения, даже если по состоянию повтор не отличить (например, «зарезервировать ещё 2 штуки»).

### 5. Domain event и integration event — где граница

Теперь у нас два вида событий, и легко запутаться. Разберём на одном факте: «заказ оформлен».

- Внутри Orders агрегат поднимает `OrderSubmittedDomainEvent(OrderId OrderId, Guid CustomerId, Money Total, DateTimeOffset OccurredAt)`. В нём типы модели: `OrderId`, `Money`. Если завтра команда Orders переименует поле — пострадает только код Orders.
- Соседям (Notifications, в уроке 10 — read model) нужен факт, но без внутренних типов: `OrderSubmitted(Guid OrderId, Guid CustomerId, decimal Total, string Currency, DateTimeOffset SubmittedAt)` из контракта урока 7.

Перевод одного в другое — явный класс-маппер в модуле. Зачем явный, почему бы не публиковать доменное событие как есть? Потому что тогда внутренняя модель становится контрактом (урок 7, раздел 7), и любой рефакторинг ломает соседей.

**Не каждое доменное событие нужно переводить.** Пример из Inventory: `StockItem.Reserve(...)` поднимает доменное событие на **каждый товар** — «под заказ 123 отложено 2 кофемолки». Но Orders ждёт **одно** событие на весь заказ: `StockReserved(OrderId, ExpiresAt)`, отправленное после того, как зарезервированы все строки. Поэтому маппер Inventory для потоварного события возвращает пустой список, а `StockReserved` обработчик команды кладёт в outbox явно. Доменное событие осталось для внутренних нужд склада (например, журнала движений).

Сведём:

| | Domain event | Integration event |
|---|---|---|
| Видимость | Внутри модуля, `internal` | Публичный, в `*.Contracts` |
| Содержимое | Может содержать VO/ID-типы модели | Примитивы, стабильная схема |
| Обработка | Синхронно в транзакции (обычно) | Асинхронно через outbox |
| Изменение | Свободно (рефакторинг) | Версионирование (урок 7, раздел 9) |
| Пример | `OrderSubmittedDomainEvent(OrderId, Money)` | `OrderSubmitted(Guid OrderId, decimal Total, string Currency)` |

### 6. Когда обрабатывать доменные события: до коммита или после

Внутри модуля на доменное событие тоже бывают реакции. Пример: при подтверждении заказа Orders хочет дописать строку в свою таблицу истории статусов `order_status_history`. Это тот же модуль, та же схема. Когда это делать?

**Вариант 1. До коммита, в той же транзакции** (в interceptor, перед записью). Заказ и строка истории сохраняются атомарно: не бывает «статус сменился, а истории нет». Цена: обработчик выполняется внутри `SaveChangesAsync` и должен работать **только с данными своего модуля** — иначе мы снова получим транзакцию через границу.

**Вариант 2. После коммита.** Сначала сохранили заказ, потом отдельно обработали событие. Теперь даже внутри модуля согласованность «чуть позже», и чтобы событие не потерялось, его тоже надо проводить через outbox.

Решение для Shop:

- **реакции внутри модуля** — до коммита, в той же транзакции (вариант 1);
- **всё, что касается других модулей**, — только integration events через outbox, после коммита.

Так в уроке 10 строка read model `OrderSummaryReadModel` (таблица `orders.order_summaries`) будет создаваться in-tx обработчиком на `OrderSubmittedDomainEvent` — сильная согласованность внутри модуля.

### 7. Два пути в outbox — и одно правило

Сообщение попадает в outbox одним из двух путей:

1. **Через маппер.** Агрегат поднял доменное событие → interceptor перевёл его в integration event → outbox. Так публикуются **факты об изменении агрегата**: `OrderSubmitted`, `OrderConfirmed`, `OrderCancelled`. Обработчику ничего делать не надо — достаточно вызвать метод агрегата.
2. **Явно через `bus.Send(...)` / `bus.Enqueue(...)`.** Так отправляются **команды** (`ReserveStock`, `RequestPayment`) — это решение процесса, а не факт агрегата. И события, за которыми не стоит изменение одного агрегата: `StockReserved` (сводка по нескольким `StockItem`), `StockReservationFailed` (ничего не изменилось вовсе).

Для каждого сообщения выбери **один** путь, иначе оно уйдёт дважды.

И главное правило, которое меняется по сравнению с уроком 7: **`Send`/`Enqueue` вызываются ДО `SaveChangesAsync`**. В уроке 7 мы сначала сохраняли, потом складывали сообщения в шину и звали `FlushAsync`. Теперь сообщения попадают в базу именно во время `SaveChangesAsync` — что положено после него, туда уже не попадёт. Метода `FlushAsync` больше нет.

Даже если данные не менялись (склад отказал — `StockReservationFailed`), `SaveChangesAsync` всё равно нужен: он запишет строку outbox и строку inbox.

### 8. Что меняется для кода урока 7

| Что | Урок 7 (наивная шина) | Урок 8 (outbox) |
|---|---|---|
| Реализация `IIntegrationEventPublisher` | `InProcessBus`: копит и доставляет в `FlushAsync` | `OutboxPublisher`: копит до `SaveChangesAsync`, interceptor пишет в outbox |
| `FlushAsync` | Вызывался после сохранения | Удалён: доставляет dispatcher |
| Порядок в обработчике | `SaveChanges` → `Enqueue` → `FlushAsync` | `Send`/`Enqueue` → `SaveChanges` |
| `OrderSubmitted`, `OrderConfirmed`, `OrderCancelled` | Явный `bus.Enqueue(...)` в обработчиках | Маппер из доменных событий |
| Когда выполняются реакции | Синхронно, внутри HTTP-запроса | В фоне, через ~1 с |
| Защита от повторов | Только проверка состояния | Проверка состояния + inbox |

Колонка «Когда выполняются реакции» имеет видимое последствие: Анна сразу после оформления видит заказ в статусе «Принят» (`Submitted`), а «Подтверждён» — через пару секунд. Интерфейсу нужна страница статуса или опрос. Это нормальная цена асинхронности, и её надо проговорить с бизнесом.

## Практика

Соберём механизм по частям: общие типы → публикатор → interceptor → маппер → dispatcher → inbox → обновлённые обработчики.

### Шаг 1. Доступ к доменным событиям любого агрегата (Kernel)

Interceptor должен найти в `ChangeTracker` все агрегаты с событиями. `AggregateRoot<TId>` generic, поэтому по нему искать неудобно. Добавим в Shared Kernel не-generic интерфейс:

```csharp
namespace Shop.Shared.Kernel;

public interface IHasDomainEvents
{
    IReadOnlyList<IDomainEvent> DomainEvents { get; }
    void ClearDomainEvents();
}

public abstract class AggregateRoot<TId> : IHasDomainEvents
{
    // ... как в уроке 5: Id, Version, Raise(...), DomainEvents, ClearDomainEvents()
}
```

### Шаг 2. Сообщения на диске: outbox, inbox, стабильные имена (Shared.Messaging)

```csharp
namespace Shop.Shared.Messaging;

[AttributeUsage(AttributeTargets.Class)]
public sealed class MessageNameAttribute(string name) : Attribute
{
    public string Name { get; } = name;
}

// Реестр «логическое имя ↔ CLR-тип». Собирается при старте из сборок *.Contracts.
public sealed class MessageTypeRegistry
{
    private readonly Dictionary<string, Type> _byName = new();
    private readonly Dictionary<Type, string> _byType = new();

    public MessageTypeRegistry(IEnumerable<Assembly> contractAssemblies)
    {
        foreach (var type in contractAssemblies.SelectMany(a => a.GetExportedTypes()))
        {
            if (type.GetCustomAttribute<MessageNameAttribute>() is not { } attr) continue;
            _byName.Add(attr.Name, type);          // одинаковое имя у двух типов → ошибка при старте
            _byType.Add(type, attr.Name);
        }
    }

    public string NameOf(Type type) => _byType.TryGetValue(type, out var name)
        ? name : throw new InvalidOperationException($"{type.Name} has no [MessageName]");
    public Type TypeOf(string name) => _byName[name];
}
```

В контрактах урока 7 у каждого сообщения появляется имя с версией:

```csharp
[MessageName("Shop.Inventory.ReserveStock.v1")]
public sealed record ReserveStock(Guid OrderId, IReadOnlyList<ReservationLine> Lines) : IModuleCommand;

[MessageName("Shop.Orders.OrderSubmitted.v1")]
public sealed record OrderSubmitted(Guid OrderId, Guid CustomerId, decimal Total, string Currency, DateTimeOffset SubmittedAt) : IIntegrationEvent;
```

Сами строки outbox и inbox:

```csharp
public sealed class OutboxMessage
{
    public Guid Id { get; init; }                 // = MessageId для inbox получателя
    public string Type { get; init; } = null!;    // "Shop.Orders.OrderSubmitted.v1"
    public string Payload { get; init; } = null!; // jsonb
    public DateTimeOffset OccurredAt { get; init; }
    public DateTimeOffset? ProcessedAt { get; set; }
    public int Attempts { get; set; }
    public string? LastError { get; set; }

    public static OutboxMessage From(object message, MessageTypeRegistry types, DateTimeOffset now) => new()
    {
        Id = Guid.CreateVersion7(),
        Type = types.NameOf(message.GetType()),            // стабильное имя, НЕ AssemblyQualifiedName
        Payload = JsonSerializer.Serialize(message, message.GetType(), MessagingJson.Options),
        OccurredAt = now,
    };
}

public sealed class InboxMessage
{
    public Guid MessageId { get; init; }
    public string Handler { get; init; } = null!;
    public DateTimeOffset ProcessedAt { get; init; }
}

public static class MessagingModelBuilderExtensions
{
    // Вызывается в OnModelCreating каждого модуля: таблицы лягут в схему модуля.
    public static void AddOutboxAndInbox(this ModelBuilder b)
    {
        b.Entity<OutboxMessage>(e =>
        {
            e.ToTable("outbox_messages");
            e.HasKey(x => x.Id);
            e.Property(x => x.Id).HasColumnName("id");
            e.Property(x => x.Type).HasColumnName("type");
            e.Property(x => x.Payload).HasColumnName("payload").HasColumnType("jsonb");
            e.Property(x => x.OccurredAt).HasColumnName("occurred_at");
            e.Property(x => x.ProcessedAt).HasColumnName("processed_at");
            e.Property(x => x.Attempts).HasColumnName("attempts");
            e.Property(x => x.LastError).HasColumnName("last_error");
            e.HasIndex(x => x.OccurredAt).HasFilter("processed_at IS NULL");   // dispatcher ищет только недоставленные
        });
        b.Entity<InboxMessage>(e =>
        {
            e.ToTable("inbox_messages");
            e.HasKey(x => new { x.MessageId, x.Handler });                     // уникальный ключ = защита от дублей
            e.Property(x => x.MessageId).HasColumnName("message_id");
            e.Property(x => x.Handler).HasColumnName("handler");
            e.Property(x => x.ProcessedAt).HasColumnName("processed_at");
        });
    }
}
```

**Что заметить:**

- **Почему имя, а не CLR-тип.** `AssemblyQualifiedName` выглядит как `Shop.Modules.Orders.Contracts.OrderSubmitted, Shop.Modules.Orders.Contracts, Version=...`. Переименовал namespace или вынес модуль в сервис (урок 12) — старые строки outbox больше не читаются. Логическое имя с версией — часть контракта, оно не зависит от того, где лежит класс.
- Колонкам заданы имена в snake_case явно, потому что dispatcher и inbox обращаются к ним сырым SQL.
- `Shop.Shared.Messaging` ссылается на EF Core. Это нормально: проект — инфраструктура. Правило из урока 6 «домен не зависит от EF» касается папок `Domain`, а не этого проекта.

### Шаг 3. Новый публикатор: копит до сохранения

`InProcessBus` из урока 7 заменяем на класс, который ничего не доставляет:

```csharp
namespace Shop.Shared.Messaging;

public interface IIntegrationEventPublisher
{
    void Enqueue(IIntegrationEvent @event);
    void Send(IModuleCommand command);
    // FlushAsync удалён: доставкой занимается OutboxDispatcher
}

public sealed class OutboxPublisher(ILogger<OutboxPublisher> log) : IIntegrationEventPublisher, IDisposable
{
    private readonly List<object> _pending = [];

    public void Enqueue(IIntegrationEvent @event) => _pending.Add(@event);
    public void Send(IModuleCommand command) => _pending.Add(command);

    internal List<object> TakeAll()
    {
        var all = _pending.ToList();
        _pending.Clear();
        return all;
    }

    public void Dispose()
    {
        // Положили сообщение, но не вызвали SaveChangesAsync — оно не попадёт никуда.
        if (_pending.Count > 0)
            log.LogError("{Count} message(s) were enqueued but never saved to the outbox", _pending.Count);
    }
}
```

Регистрация в `Shop.Host` (вместо `InProcessBus`):

```csharp
services.AddScoped<OutboxPublisher>();
services.AddScoped<IIntegrationEventPublisher>(sp => sp.GetRequiredService<OutboxPublisher>());
services.AddSingleton(new MessageTypeRegistry([
    typeof(IOrdersModule).Assembly, typeof(IInventoryModule).Assembly,
    typeof(RequestPayment).Assembly, /* Notifications.Contracts, если есть сообщения */ ]));
services.AddSingleton(TimeProvider.System);
```

**Что заметить:** `Dispose` с логом — дешёвая страховка от самой частой ошибки урока: `Enqueue` после `SaveChangesAsync` (раздел 7 Теории).

### Шаг 4. Interceptor: доменные события → обработчики → outbox

```csharp
namespace Shop.Shared.Messaging;

public interface IDomainEventHandler<in TEvent> where TEvent : IDomainEvent
{
    Task HandleAsync(TEvent domainEvent, CancellationToken ct);
}

public interface IIntegrationEventMapper
{
    IEnumerable<IIntegrationEvent> Map(IDomainEvent domainEvent);
}

public sealed class DomainEventsInterceptor(IServiceProvider sp, IIntegrationEventMapper mapper) : SaveChangesInterceptor
{
    public override async ValueTask<InterceptionResult<int>> SavingChangesAsync(
        DbContextEventData data, InterceptionResult<int> result, CancellationToken ct = default)
    {
        var db = data.Context!;
        var publisher = sp.GetRequiredService<OutboxPublisher>();
        var types = sp.GetRequiredService<MessageTypeRegistry>();
        var clock = sp.GetRequiredService<TimeProvider>();

        // Цикл: обработчики могут изменить другие агрегаты модуля и поднять новые события.
        while (true)
        {
            var roots = db.ChangeTracker.Entries<IHasDomainEvents>()
                .Select(e => e.Entity).Where(e => e.DomainEvents.Count > 0).ToList();
            if (roots.Count == 0) break;

            var events = roots.SelectMany(r => r.DomainEvents).ToList();
            roots.ForEach(r => r.ClearDomainEvents());

            foreach (var e in events)
            {
                await DispatchDomainEventAsync(e, ct);                  // in-tx handlers своего модуля
                foreach (var integration in mapper.Map(e))
                    publisher.Enqueue(integration);                     // путь 1: через маппер
            }
        }

        // Всё, что положили явно (путь 2) и через маппер, — в outbox этого же контекста.
        foreach (var message in publisher.TakeAll())
            db.Set<OutboxMessage>().Add(OutboxMessage.From(message, types, clock.GetUtcNow()));

        return await base.SavingChangesAsync(data, result, ct);
    }

    private static readonly MethodInfo DispatchCore =
        typeof(DomainEventsInterceptor).GetMethod(nameof(DispatchTyped), BindingFlags.NonPublic | BindingFlags.Instance)!;

    private Task DispatchDomainEventAsync(IDomainEvent e, CancellationToken ct) =>
        (Task)DispatchCore.MakeGenericMethod(e.GetType()).Invoke(this, [e, ct])!;

    private async Task DispatchTyped<T>(T e, CancellationToken ct) where T : IDomainEvent
    {
        foreach (var handler in sp.GetServices<IDomainEventHandler<T>>())
            await handler.HandleAsync(e, ct);
    }
}
```

**Что заметить:**

- **Почему `MakeGenericMethod`, а не `dynamic`.** В первой версии урока здесь было `foreach (dynamic handler in ...) await handler.HandleAsync((dynamic)e, ct);`. Обработчики и доменные события — `internal` типы модулей, а interceptor лежит в другой сборке. Runtime binder `dynamic` проверяет доступность и падает с `RuntimeBinderException`. Generic-метод получает обработчики как публичный интерфейс `IDomainEventHandler<T>` — та же техника, что в `InProcessBus` урока 7.
- **Всё происходит до записи.** `SavingChangesAsync` вызывается перед отправкой SQL, поэтому строки outbox и изменения обработчиков попадают в ту же транзакцию.
- **Перехватывается только асинхронный путь.** Если где-то вызовут синхронный `SaveChanges()`, события не обработаются. Либо переопредели и `SavingChanges`, либо договорись (и проверь тестом архитектуры), что в модулях только `SaveChangesAsync`.
- Interceptor один на все модули, а маппер у каждого модуля свой — его передают при регистрации (шаг 5).

### Шаг 5. Маппер и регистрация в модуле Orders

```csharp
namespace Shop.Modules.Orders.Infrastructure.Outbox;

// Доменные события урока 5, например:
// record OrderSubmittedDomainEvent(OrderId OrderId, Guid CustomerId, Money Total, DateTimeOffset OccurredAt) : IDomainEvent;

internal sealed class OrdersIntegrationEventMapper : IIntegrationEventMapper
{
    public IEnumerable<IIntegrationEvent> Map(IDomainEvent e) => e switch
    {
        OrderSubmittedDomainEvent x => [new OrderSubmitted(x.OrderId.Value, x.CustomerId, x.Total.Amount, x.Total.Currency, x.OccurredAt)],
        OrderConfirmedDomainEvent x => [new OrderConfirmed(x.OrderId.Value, x.OccurredAt)],
        OrderCancelledDomainEvent x => [new OrderCancelled(x.OrderId.Value, x.Reason)],
        _ => [],                                         // остальные остаются внутри модуля
    };
}
```

В `AddOrdersModule` из урока 6:

```csharp
services.AddScoped<OrdersIntegrationEventMapper>();
services.AddDbContext<OrdersDbContext>((sp, o) => o
    .UseNpgsql(config.GetConnectionString("shopdb"), npg =>
        npg.MigrationsHistoryTable("__EFMigrationsHistory", OrdersDbContext.Schema))
    .AddInterceptors(new DomainEventsInterceptor(sp, sp.GetRequiredService<OrdersIntegrationEventMapper>())));

services.AddScoped<InboxGuard>();
services.AddHostedService<OutboxDispatcher<OrdersDbContext>>();   // свой dispatcher на модуль
```

И в `OrdersDbContext.OnModelCreating` — `b.AddOutboxAndInbox();`, затем новая миграция.

**Что заметить:**

- Маппер — единственное место, где модуль решает «что из моих внутренних фактов знают соседи». На ревью его удобно читать: весь публичный «эфир» модуля в одном `switch`.
- `sp` в `AddDbContext((sp, o) => ...)` — scoped-провайдер текущего запроса, поэтому interceptor видит именно тот `OutboxPublisher`, в который обработчик положил сообщения.

### Шаг 6. Dispatcher — по одному на модуль

```csharp
namespace Shop.Shared.Messaging;

public sealed class OutboxDispatcher<TContext>(
    IServiceScopeFactory scopes, TimeProvider clock, ILogger<OutboxDispatcher<TContext>> log)
    : BackgroundService where TContext : DbContext
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        while (await timer.WaitForNextTickAsync(stop))
        {
            try { await ProcessBatchAsync(stop); }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                log.LogError(ex, "Outbox batch for {Context} failed", typeof(TContext).Name);   // не даём упасть циклу
            }
        }
    }

    private async Task ProcessBatchAsync(CancellationToken stop)
    {
        await using var scope = scopes.CreateAsyncScope();
        var db = scope.ServiceProvider.GetRequiredService<TContext>();
        var schema = db.Model.GetDefaultSchema();                      // "orders", "inventory", ...

        await using var tx = await db.Database.BeginTransactionAsync(stop);
        var batch = await db.Set<OutboxMessage>()
            .FromSqlRaw($"""
                SELECT * FROM {schema}.outbox_messages
                WHERE processed_at IS NULL AND attempts < 10
                ORDER BY occurred_at
                LIMIT 50
                FOR UPDATE SKIP LOCKED
                """)                                                   // schema — константа модели, не ввод пользователя
            .ToListAsync(stop);

        foreach (var msg in batch)
        {
            try
            {
                // Отдельный scope на сообщение: свежие DbContext'ы обработчиков, ошибки не смешиваются.
                await using var handlerScope = scopes.CreateAsyncScope();
                var dispatcher = handlerScope.ServiceProvider.GetRequiredService<InProcessDispatcher>();
                await dispatcher.DispatchAsync(msg.Id, msg.Type, msg.Payload, stop);
                msg.ProcessedAt = clock.GetUtcNow();
            }
            catch (Exception ex)
            {
                msg.Attempts++;
                msg.LastError = ex.Message;
                log.LogWarning(ex, "Outbox message {Id} failed (attempt {N})", msg.Id, msg.Attempts);
            }
        }
        await db.SaveChangesAsync(stop);
        await tx.CommitAsync(stop);
    }
}
```

Доставка внутри процесса — то, что раньше делал `InProcessBus`, только из строки outbox:

```csharp
namespace Shop.Shared.Messaging;

// Scoped: обработчик может узнать ID сообщения, которое он сейчас обрабатывает.
public sealed class MessageContext
{
    public Guid MessageId { get; set; }
}

public sealed class InProcessDispatcher(IServiceProvider sp, MessageTypeRegistry types, MessageContext context)
{
    public async Task DispatchAsync(Guid messageId, string typeName, string payload, CancellationToken ct)
    {
        context.MessageId = messageId;
        var type = types.TypeOf(typeName);
        var message = JsonSerializer.Deserialize(payload, type, MessagingJson.Options)!;
        var method = message is IModuleCommand ? SendCore : PublishCore;
        await (Task)method.MakeGenericMethod(type).Invoke(this, [message, ct])!;
    }

    private static readonly MethodInfo SendCore =
        typeof(InProcessDispatcher).GetMethod(nameof(SendTyped), BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly MethodInfo PublishCore =
        typeof(InProcessDispatcher).GetMethod(nameof(PublishTyped), BindingFlags.NonPublic | BindingFlags.Instance)!;

    // SendTyped / PublishTyped — те же, что в InProcessBus урока 7:
    // для команды ровно один обработчик, для события — все подписчики.
    private async Task SendTyped<T>(T command, CancellationToken ct) where T : IModuleCommand { /* ... */ }
    private async Task PublishTyped<T>(T @event, CancellationToken ct) where T : IIntegrationEvent { /* ... */ }
}
```

Регистрация в `Shop.Host`: `services.AddScoped<MessageContext>(); services.AddScoped<InProcessDispatcher>();`.

**Что заметить:**

- **Dispatcher на модуль**, потому что у каждого модуля своя схема и своя таблица outbox. Generic-класс избавляет от копипасты: `OutboxDispatcher<OrdersDbContext>`, `OutboxDispatcher<InventoryDbContext>`.
- **`FOR UPDATE SKIP LOCKED`.** Если Shop запущен в двух экземплярах App Service, у каждого свой dispatcher. Первый заблокировал 50 строк — второй их пропустит и возьмёт следующие. Без `SKIP LOCKED` второй ждал бы, а без `FOR UPDATE` — доставил бы те же сообщения.
- **`attempts < 10`.** Сообщение, которое падает десять раз подряд («ядовитое»), перестаёт выбираться, чтобы не забивать пачку. Его надо заметить алертом и разобрать руками (Грабли).
- ⚠️ **Упрощение:** если у события два подписчика и второй упал, первый уже отработал — при повторе он получит сообщение снова. Именно поэтому inbox нужен у **каждого** обработчика. В продакшене чаще берут готовый outbox (MassTransit EF outbox, Wolverine durable inbox/outbox) — но один раз написать самому полезно, чтобы понимать, что они делают.

### Шаг 7. Inbox у получателя

```csharp
namespace Shop.Modules.Inventory.Infrastructure.Outbox;

internal sealed class InboxGuard(InventoryDbContext db, MessageContext message)
{
    public async Task<bool> TryBeginAsync(string handler, CancellationToken ct)
    {
        // Вставка обязана быть в той же транзакции, что и бизнес-изменение.
        if (db.Database.CurrentTransaction is null)
            throw new InvalidOperationException("Inbox must be checked inside the handler's transaction");

        // уникальный ключ (message_id, handler): повторная вставка ничего не вставит
        var inserted = await db.Database.ExecuteSqlAsync($"""
            INSERT INTO inventory.inbox_messages (message_id, handler, processed_at)
            VALUES ({message.MessageId}, {handler}, now())
            ON CONFLICT DO NOTHING
            """, ct);
        return inserted == 1;
    }
}
```

Обработчик команды из урока 7 — с inbox и новым порядком:

```csharp
internal sealed class ReserveStockHandler(
    InventoryDbContext db, InboxGuard inbox, IIntegrationEventPublisher bus, TimeProvider clock)
    : IModuleCommandHandler<Contracts.ReserveStock>
{
    private static readonly TimeSpan HoldFor = TimeSpan.FromMinutes(15);

    public async Task HandleAsync(Contracts.ReserveStock cmd, CancellationToken ct)
    {
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        if (!await inbox.TryBeginAsync(nameof(ReserveStockHandler), ct)) return;   // дубликат — уже обработали

        var now = clock.GetUtcNow();
        var orderId = new OrderId(cmd.OrderId);
        var ids = cmd.Lines.Select(l => new ProductId(l.ProductId)).ToList();
        var items = await db.StockItems.Where(s => ids.Contains(s.Id)).ToDictionaryAsync(s => s.Id, ct);

        var shortage = cmd.Lines.FirstOrDefault(l =>
            !items.TryGetValue(new ProductId(l.ProductId), out var item) || item.Available < l.Quantity);
        if (shortage is not null)
            bus.Enqueue(new StockReservationFailed(cmd.OrderId, $"Not enough stock for product {shortage.ProductId}"));
        else
        {
            foreach (var line in cmd.Lines)
                items[new ProductId(line.ProductId)].Reserve(orderId, new Quantity(line.Quantity), now, HoldFor);
            bus.Enqueue(new StockReserved(cmd.OrderId, now + HoldFor));             // ДО SaveChanges
        }

        await db.SaveChangesAsync(ct);   // резервы + inbox + outbox — одна транзакция (и при отказе тоже)
        await tx.CommitAsync(ct);
    }
}
```

**Что заметить:**

- **Явная транзакция.** `ExecuteSqlAsync` выполняется сразу, а не при `SaveChangesAsync`. Без `BeginTransactionAsync` строка inbox закоммитилась бы отдельно, и падение после неё оставило бы «в журнале отмечено, а резерва нет». Проверка `CurrentTransaction` в `InboxGuard` не даст об этом забыть. (В первой версии урока транзакции в примере не было — это была ошибка.)
- **Дубликат — просто `return`.** Транзакция откатится при выходе из `using`, и это нормально: менять нечего.
- **В ветке отказа тоже `SaveChangesAsync`.** Данные склада не менялись, но строки inbox и outbox (`StockReservationFailed`) должны записаться.

### Шаг 8. Обработчики Orders после урока 8

```csharp
internal sealed class SubmitOrderHandler(OrdersDbContext db, IIntegrationEventPublisher bus, TimeProvider clock)
{
    public async Task HandleAsync(OrderId id, CancellationToken ct)
    {
        var order = await db.Orders.SingleAsync(o => o.Id == id, ct);
        order.Submit(clock.GetUtcNow());                 // OrderSubmittedDomainEvent → маппер → OrderSubmitted
        bus.Send(new ReserveStock(order.Id.Value,       // команда — явно, путь 2
            order.Lines.Select(l => new ReservationLine(l.ProductId.Value, l.Quantity.Value)).ToList()));
        await db.SaveChangesAsync(ct);                   // заказ + 2 строки outbox; FlushAsync больше нет
    }
}

internal sealed class ConfirmOrderWhenPaymentCaptured(OrdersDbContext db, InboxGuard inbox, TimeProvider clock)
    : IIntegrationEventHandler<PaymentCaptured>
{
    public async Task HandleAsync(PaymentCaptured e, CancellationToken ct)
    {
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        if (!await inbox.TryBeginAsync(nameof(ConfirmOrderWhenPaymentCaptured), ct)) return;

        var order = await db.Orders.SingleAsync(o => o.Id == new OrderId(e.OrderId), ct);
        order.Confirm(clock.GetUtcNow());                // OrderConfirmedDomainEvent → маппер → OrderConfirmed
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
    }
}
```

**Что заметить:**

- Явный `bus.Enqueue(new OrderConfirmed(...))` из урока 7 **удалён**: событие теперь приходит из маппера. Если оставить оба — `OrderConfirmed` уйдёт дважды (раздел 7 Теории).
- `RequestPaymentWhenStockReserved` и `CancelOrderWhenStockUnavailable` переделываются так же: транзакция → inbox → логика → `Send` до `SaveChangesAsync`.
- Проверка состояния из урока 7 (`if (order.Status != OrderStatus.Submitted) return;`) остаётся — это вторая линия защиты.

## Грабли

> [!warning] Тип сообщения = имя CLR-типа
> `AssemblyQualifiedName` в outbox ломается при переименовании namespace, смене версии сборки или выделении модуля в сервис: старые строки больше не десериализуются. Храни стабильное логическое имя с версией: `Shop.Orders.OrderSubmitted.v1`.

> [!warning] `Enqueue` после `SaveChangesAsync`
> Привычка из урока 7: сначала сохранить, потом положить сообщение. С outbox такое сообщение никуда не попадёт — interceptor уже отработал. Тихая потеря, ровно то, от чего мы уходили. Защита: порядок «`Send`/`Enqueue` → `SaveChangesAsync`», лог в `OutboxPublisher.Dispose`, тест на каждый обработчик «после вызова в outbox есть строка».

> [!warning] Inbox вне транзакции
> `InboxGuard` вставил строку сразу (через `ExecuteSqlAsync`), а бизнес-изменение упало. Повтор будет считаться дубликатом и пропущен — резерв не сделан никогда. Inbox и бизнес-изменение — одна транзакция.

> [!warning] Одно сообщение двумя путями
> Обработчик явно публикует `OrderConfirmed`, а маппер тоже переводит `OrderConfirmedDomainEvent` в `OrderConfirmed`. Подписчики получают два разных сообщения (с разными `MessageId` — inbox не спасёт). Для каждого сообщения — один путь.

> [!warning] Обработчик domain event трогает чужой модуль
> In-tx handler в Orders, который через фасад изменяет Inventory, — снова транзакция через границу модулей, только спрятанная в interceptor. Кросс-модульное — только integration event через outbox.

> [!warning] Порядок сообщений
> Dispatcher с несколькими экземплярами и `SKIP LOCKED` не гарантирует порядок: `OrderCancelled` может обработаться раньше `OrderSubmitted`. Если порядок важен (в пределах одного агрегата) — партиционируй по aggregate ID или делай обработчики терпимыми к перестановке (проверка состояния или версии).

> [!warning] Outbox растёт бесконечно
> Каждый заказ — несколько строк навсегда. Нужна очистка обработанных (`processed_at < now() - interval '7 days'`; в уроке 10 увидишь, почему архив стоит хранить дольше) и алерт на «застрявшие» (`attempts >= 10`) и на возраст самого старого недоставленного сообщения. Это операционная часть, её забывают.

> [!warning] «У нас монолит, outbox не нужен»
> Нужен ровно тогда, когда реакция другого модуля асинхронна. Альтернатива — синхронные обработчики в той же транзакции, но это сцепляет модули в одну транзакцию и делает выделение (урок 12) невозможным.

## 💡 Архитектор-угол

Outbox + inbox — это **контракт надёжности** между модулями: «событие не теряется, дубликат не вредит». Его стоит записать в архитектурные принципы проекта и в definition of done любого нового обработчика: есть inbox? обработчик идемпотентен? сообщение кладётся до `SaveChangesAsync`? Три вопроса на ревью — и большая часть ошибок интеграции не доходит до продакшена.

Второе следствие — **асинхронность видна пользователю**. «Заказ принят» и «заказ подтверждён» теперь разные моменты. Архитектор обсуждает это с бизнесом и дизайнером заранее: какие статусы показать, что писать в письме, как долго ждать, прежде чем предупредить. Это не техническая деталь, а изменение продукта.

Хорошая новость: если модули уже работают через outbox, выделение сервиса (урок 12) меняет только dispatcher — вместо вызова методов он публикует в RabbitMQ / Azure Service Bus / SQS. Обработчики, inbox, маппер остаются как есть. Это и есть смысл «спроектировать монолит так, будто сеть уже есть».

## Самопроверка

> [!question]- Зачем outbox, если всё в одном процессе и одной базе?
> Доставка подписчикам происходит после коммита, а процесс может упасть между коммитом и доставкой (деплой, OOM, перезапуск). Outbox делает намерение отправить частью той же транзакции, что и данные: сохранили заказ — сообщения точно сохранены.

> [!question]- Почему при outbox сообщения иногда приходят дважды и почему нельзя просто отмечать их доставленными до доставки?
> Между «обработчик отработал» и «dispatcher отметил processed_at» процесс может упасть — после перезапуска сообщение доставится снова. Отметка до доставки превращает дубль в потерю (at-most-once). Для заказов потеря хуже дубля, поэтому выбирают at-least-once + inbox.

> [!question]- Чем inbox отличается от проверки состояния агрегата?
> Inbox — универсальная техническая защита от повторной обработки одного сообщения конкретным обработчиком, не зависит от смысла. Проверка состояния («уже Submitted?») — доменная идемпотентность. Хорошо иметь обе: inbox ловит повторы, которые по состоянию не отличить.

> [!question]- Почему строка inbox должна вставляться в той же транзакции, что и бизнес-изменение?
> Если inbox закоммитится отдельно, а бизнес-изменение упадёт, повтор сочтут дубликатом и пропустят — работа не будет сделана никогда. В одной транзакции откатываются оба, и повтор выполнит всё заново.

> [!question]- Где вызывать обработчики domain events — до или после коммита?
> Реакции внутри модуля — до коммита, в той же транзакции (атомарность, только данные своего модуля). Реакции других модулей — после коммита, через integration events в outbox.

> [!question]- Почему не каждое доменное событие становится integration event? Приведи пример.
> Соседям нужно только то, что им нужно, в стабильной форме. Пример: `StockItem.Reserve` поднимает доменное событие на каждый товар, а Orders ждёт одно `StockReserved` на весь заказ — поэтому маппер Inventory потоварное событие не переводит, а `StockReserved` кладётся в outbox явно.

> [!question]- Почему в уроке 8 `Send`/`Enqueue` нужно вызывать до `SaveChangesAsync`, а в уроке 7 было наоборот?
> Наивная шина доставляла в `FlushAsync` после сохранения. Теперь сообщения записываются в outbox interceptor'ом во время `SaveChangesAsync` — что положено после, в базу уже не попадёт и потеряется.

> [!question]- Почему тип сообщения в outbox — логическое имя, а не CLR-тип? И что даёт `FOR UPDATE SKIP LOCKED`?
> CLR-имя меняется при рефакторинге и выделении сервиса, логическое имя с версией — часть контракта. `FOR UPDATE SKIP LOCKED` позволяет нескольким экземплярам dispatcher'а брать разные строки без ожидания и без двойной доставки одной пачки.

## Задание

> [!info] Перед началом
> Нужен результат урока 7: контракты с командами и событиями, `IIntegrationEventPublisher`, `InProcessBus`, обработчики пути заказа (включая компенсацию). PostgreSQL поднимается через Aspire из урока 6. Каждый шаг ниже меняет код так, что тесты урока 7 должны остаться зелёными — это и есть проверка, что модули «почти не заметили» смены транспорта.

- [ ] **1.** Замени наивную шину на outbox: таблица `outbox_messages` в каждой схеме, interceptor, маппер, dispatcher на модуль.

> [!info] Как делать задание 1
> **Зачем.** Закрыть все три недостатка урока 7: доставка переживает падение процесса, покупатель не ждёт цепочку, ошибка подписчика не роняет запрос.
>
> **Как это выглядит на реальных проектах.** Общая механика (outbox-сущность, interceptor, dispatcher) — в инфраструктурном проекте вроде `Shop.Shared.Messaging`. В модуле остаются только маппер, регистрация и папка `Infrastructure/Outbox`. Модули продолжают зависеть лишь от `IIntegrationEventPublisher`.
>
> **Как делать.**
> 1. Добавь `IHasDomainEvents` в Kernel (шаг 1).
> 2. В `Shop.Shared.Messaging`: `MessageNameAttribute`, `MessageTypeRegistry`, `OutboxMessage`, `InboxMessage`, `AddOutboxAndInbox`, `OutboxPublisher`, `DomainEventsInterceptor`, `OutboxDispatcher<T>`, `InProcessDispatcher`, `MessageContext` (шаги 2–6). Удали `FlushAsync` из интерфейса — компилятор покажет все места, которые надо поправить.
> 3. Повесь `[MessageName("Shop.<Module>.<Name>.v1")]` на каждую команду и каждое integration event в контрактах.
> 4. В каждом модуле: маппер, регистрация interceptor'а и dispatcher'а, `b.AddOutboxAndInbox()`, миграция.
> 5. Пройди по всем обработчикам урока 7: перенеси `Send`/`Enqueue` выше `SaveChangesAsync`; удали явные публикации, которые теперь делает маппер.
>
> **Таблица маппинга для `docs/architecture/contracts.md`** (продолжи):
>
> ```markdown
> | Модуль | Доменное событие | Integration event | Путь |
> |---|---|---|---|
> | Orders | OrderSubmittedDomainEvent | OrderSubmitted | маппер |
> | Orders | — | ReserveStock (команда) | явно в SubmitOrderHandler |
> | Inventory | StockReservedDomainEvent (на товар) | — (внутреннее) | — |
> | Inventory | — | StockReserved (на заказ) | явно в ReserveStockHandler |
> | ... | | | |
> ```
>
> **Готово, когда:** при оформлении заказа HTTP-ответ приходит сразу со статусом `Submitted`, а через 1–3 с заказ становится `Confirmed`; в `orders.outbox_messages` видны строки с `processed_at`; каждое сообщение уходит ровно одним путём (в таблице маппинга нет дублей); три сценария урока 7 (всё хорошо / нет товара / оплата отклонена) снова проходят; если обработчик Notifications бросает исключение, заказ всё равно подтверждается, а в outbox видно `attempts > 0` и `last_error`.
>
> **Время:** 2–2,5 ч.

- [ ] **2.** Добавь inbox во все модули; все integration-обработчики используют `InboxGuard`.

> [!info] Как делать задание 2
> **Зачем.** После задания 1 доставка стала at-least-once, значит дубликаты возможны. Без inbox дубль `ReserveStock` зарезервирует товар второй раз (в лучшем случае агрегат бросит исключение, и сообщение станет «ядовитым»).
>
> **Как это выглядит на реальных проектах.** Каждый обработчик начинается одинаково: транзакция → проверка inbox → логика → `SaveChangesAsync` → commit. Чтобы не копировать эти строки, команды часто делают декоратор `InboxHandlerDecorator<T>`, который оборачивает любой обработчик. Начни с явного кода — потом, по желанию, вынеси в декоратор.
>
> **Как делать.**
> 1. `InboxGuard` в каждом модуле (шаг 7) — или один generic `InboxGuard<TContext>`, который берёт схему из `db.Model.GetDefaultSchema()`.
> 2. Переделай все `IIntegrationEventHandler<>` и `IModuleCommandHandler<>` по образцу `ReserveStockHandler`.
> 3. Напиши интеграционный тест (Testcontainers + PostgreSQL): вызови `InProcessDispatcher.DispatchAsync` **дважды с одним `MessageId`** для `ReserveStock`.
>
> **Начало теста:**
>
> ```csharp
> [Fact]
> public async Task Duplicate_ReserveStock_is_processed_once()
> {
>     var messageId = Guid.CreateVersion7();
>     var payload = JsonSerializer.Serialize(new ReserveStock(orderId, [new(productId, 2)]), MessagingJson.Options);
>
>     await DispatchInNewScope(messageId, "Shop.Inventory.ReserveStock.v1", payload);
>     await DispatchInNewScope(messageId, "Shop.Inventory.ReserveStock.v1", payload);
>
>     // Assert: у StockItem ровно один активный резерв на 2 шт.; в inventory.inbox_messages одна строка;
>     // в inventory.outbox_messages ровно одно StockReserved
> }
> ```
>
> **Готово, когда:** все обработчики начинаются с транзакции и inbox; тест на дубль зелёный; если временно убрать проверку inbox, тест падает (резерв задвоен или агрегат бросил исключение); `InboxGuard` без транзакции бросает исключение — проверено тестом.
>
> **Время:** 1–1,5 ч.

- [ ] **3.** Эксперимент: убей процесс между доставкой и отметкой — убедись, что дубликат отброшен inbox'ом.

> [!info] Как делать задание 3
> **Зачем.** Одно дело — прочитать про щель между «обработал» и «отметил», другое — увидеть её своими глазами. После эксперимента at-least-once перестаёт быть абстракцией.
>
> **Как это выглядит на реальных проектах.** Такие проверки называют fault injection или chaos-тестами: намеренно ломают систему в известной точке и смотрят, восстанавливается ли она. Флаг в конфигурации, который включает поломку только на стенде, — обычная практика.
>
> **Как делать.**
> 1. В `OutboxDispatcher` после `await dispatcher.DispatchAsync(...)` и до `msg.ProcessedAt = ...` добавь: `if (config["Chaos:FailAfterDispatch"] == "true") Environment.FailFast("chaos");`.
> 2. Включи флаг, оформи заказ. Процесс упадёт сразу после того, как склад зарезервировал товар.
> 3. Выключи флаг, запусти снова. Dispatcher доставит `ReserveStock` повторно.
> 4. Посмотри в базу и логи.
>
> **Что записать в `docs/experiments/outbox-crash.md`:**
>
> ```markdown
> ## Эксперимент: падение между доставкой и отметкой
> - Что сделал: ...
> - Строка outbox до перезапуска: processed_at = NULL, attempts = 0
> - После перезапуска: сообщение доставлено повторно? (лог) ...
> - inventory.inbox_messages: сколько строк для MessageId ... ?
> - Резервов у StockItem: ...
> - Вывод: ...
> ```
>
> **Готово, когда:** в логах видна повторная доставка того же `MessageId`; в `inbox_messages` одна строка; резерв один; заказ в итоге `Confirmed`; флаг удалён из кода или выключен по умолчанию.
>
> **Время:** 30–45 мин.

- [ ] **4.** Метрики outbox: размер очереди и возраст самого старого сообщения (OpenTelemetry `ObservableGauge`) — видно в Aspire Dashboard.

> [!info] Как делать задание 4
> **Зачем.** Outbox ломается тихо: dispatcher застрял, сообщение «ядовитое», таблица растёт — а пользователи просто видят заказы, которые «долго подтверждаются». Две метрики показывают проблему раньше, чем жалобы. См. [[Observability]].
>
> **Как это выглядит на реальных проектах.** Метрики `outbox.pending` (сколько недоставленных) и `outbox.oldest_age_seconds` (сколько ждёт самое старое) с тегом модуля, алерт «старейшее сообщение старше 1 минуты» и алерт на `attempts >= 10`. Плюс фоновая очистка обработанных старше N дней.
>
> **Как делать.**
> 1. Callback `ObservableGauge` вызывается синхронно — не ходи в базу из него. Пусть dispatcher после каждой пачки считает два числа одним SQL-запросом и сохраняет их в поля, а gauge их читает.
> 2. Зарегистрируй `Meter` в OpenTelemetry (`ServiceDefaults` из урока 6: `.WithMetrics(m => m.AddMeter("Shop.Outbox"))`).
> 3. Добавь очистку: раз в час `DELETE FROM <schema>.outbox_messages WHERE processed_at < now() - interval '7 days'`.
>
> **Начало:**
>
> ```csharp
> public sealed class OutboxMetrics
> {
>     private static readonly Meter Meter = new("Shop.Outbox");
>     private readonly ConcurrentDictionary<string, (long Pending, double OldestAgeSeconds)> _byModule = new();
>
>     public OutboxMetrics()
>     {
>         Meter.CreateObservableGauge("outbox.pending",
>             () => _byModule.Select(kv => new Measurement<long>(kv.Value.Pending, new KeyValuePair<string, object?>("module", kv.Key))));
>         // outbox.oldest_age_seconds — так же
>     }
>
>     public void Report(string module, long pending, double oldestAgeSeconds) => _byModule[module] = (pending, oldestAgeSeconds);
> }
> ```
>
> **Готово, когда:** в Aspire Dashboard видны обе метрики для каждого модуля; если остановить обработку (например, обработчик Payments всегда бросает исключение), `outbox.oldest_age_seconds` растёт на глазах; очистка удаляет старые обработанные строки; в `docs/architecture/` записаны пороги алертов.
>
> **Время:** 45–60 мин.
