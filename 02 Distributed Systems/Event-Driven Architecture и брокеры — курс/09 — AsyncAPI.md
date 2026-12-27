[[08 — Schema evolution и contracts|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — MassTransit]]

# Урок 9 — AsyncAPI

> [!summary] Коротко
> У REST API есть OpenAPI — файл, по которому любой разработчик понимает, какие эндпоинты есть, что они принимают и возвращают. У событий такого файла обычно нет. Знание «какие события публикует Orders, в какой топик, с каким ключом и кто их читает» живёт в головах и в Slack-переписках.
>
> **AsyncAPI** — это OpenAPI для событий. Один YAML-файл описывает:
> - **каналы** — топики Kafka, очереди и exchange RabbitMQ, MQTT-топики;
> - **сообщения**, которые в них ходят, и их схемы;
> - **кто отправляет и кто получает** — через операции `send` и `receive`;
> - **детали протокола** — ключ Kafka, exchange AMQP, QoS MQTT.
>
> Актуальная версия спецификации — **3.1** (минорная, совместима с 3.0; именно в 3.0 каналы отделили от операций). Из документа генерируют HTML-документацию и код, его валидируют в CI, а документы всех сервисов, собранные вместе, превращаются в **каталог событий** компании.
>
> Главная мысль урока: AsyncAPI — инструмент **управления** (governance), а не ещё одна документация. Он ценен ровно настолько, насколько его проверяет CI.

## Цель

После урока ты сможешь:

1. Объяснить, зачем событиям машиночитаемый контракт и чем он отличается от схемы payload из урока 8.
2. Прочитать и написать документ AsyncAPI 3.x: servers, channels, operations, messages, bindings, traits.
3. Описать в документе не только поля, но и **гарантии**: ключ партиционирования, порядок, гарантию доставки, retention.
4. Выбрать между spec-first и code-first для своей команды.
5. Встроить документ в CI: валидация, diff на ломающие изменения, генерация HTML, контракт-тест реальных сообщений.
6. Использовать каталог событий для решений архитектора: кто потребитель, кого уведомить при deprecation.

## Где мы в курсе и зачем этот урок

Что уже есть в Shop к этому уроку:

- **Урок 1** развёл команды, события и запросы. **Уроки 2–5** провели одни и те же потоки Shop через RabbitMQ, Kafka, Azure Service Bus и AWS.
- **Урок 3.** Orders.Relay публикует жизненный цикл заказа в Kafka-топик `orders.v1`: ключ — `orderId`, 6 партиций, retention 14 дней.
- **Урок 6** договорился о гарантии доставки: at-least-once через outbox, потребители идемпотентны.
- **Урок 7** зафиксировал порядок: события одного заказа упорядочены, потому что ключ — `orderId`.
- **Урок 8** закрепил формат: конверт CloudEvents, схема payload в schema registry, правила совместимости.

И вот проблема. К Shop присоединяется новая команда **Loyalty**: она хочет начислять бонусы за оплаченные заказы. Первые вопросы новой команды:

- Какие события вообще есть? Где список?
- В каком топике `OrderSubmitted`, а в каком `PaymentCaptured`?
- Какой ключ у сообщений, упорядочены ли они? Что будет, если одно событие придёт дважды?
- Кто владелец события, кого спрашивать?
- Какие поля обязательные, где схема?

Ответы разбросаны: топик и ключ — в конфиге Orders.Relay (урок 3), гарантия — в устной договорённости (урок 6), порядок — в README (урок 7), схема — в registry (урок 8). Команда Loyalty тратит неделю на расспросы. Через месяц то же повторится с командой Marketing.

Этот урок собирает всё в один проверяемый документ рядом с кодом.

| Результат урока | Где используется |
|---|---|
| `contracts/orders.asyncapi.yaml`, `telemetry.asyncapi.yaml`, `analytics.asyncapi.yaml` | Урок 10: топология MassTransit сверяется с документом; урок 14: ADR ссылается на контракты |
| `x-delivery-guarantee`, ключи и порядок в bindings | Урок 11: что делать с битым сообщением и как перечитывать — зависит от гарантий, описанных здесь |
| `receive`-операции потребителей | Урок 11: кому сказать о replay; урок 13: какие consumer groups мониторить |
| CI-шаги `validate` + `diff` + HTML | Урок 15: итоговый пайплайн EventLab |
| Контракт-тест `OrderSubmitted` | Урок 15: проверка в практикуме при Чёрной пятнице |

## Термины

- **Контракт события** — договорённость издателя с потребителями о том, *что* ходит (поля, типы) и *как* ходит (канал, ключ, порядок, гарантия). Схема из урока 8 — только первая половина. AsyncAPI хранит обе.
- **Server** — брокер или окружение, где живут каналы: `kafka-dev` (localhost:9092, протокол `kafka`), `rabbit-dev` (amqp), `mqtt-dev`. В Shop у одного документа может быть несколько серверов, потому что Telemetry слушает MQTT, а пишет в AMQP.
- **Channel (канал)** — адресуемое место, куда кладут сообщения: топик Kafka `orders.v1`, очередь RabbitMQ `payments.requests`, MQTT-топик `warehouse/{warehouseId}/fridge/{sensorId}/temperature`. В `address` могут быть параметры в фигурных скобках — для датчиков склада это обычное дело.
- **Operation (операция)** — что делает **это приложение** с каналом: `send` (отправляет) или `receive` (получает). Orders.Relay *отправляет* в `orders.v1`, Analytics.Worker и Loyalty *получают* из него.
- **Message (сообщение)** — описание одного типа сообщения: заголовки, payload (тело), `correlationId`, content type. В Shop: `OrderSubmitted`, `OrderConfirmed`, `PaymentCaptured` — те же integration events, что в [[DDD и модульный монолит — курс/07 — Контракты модулей и интеграция|уроке 7 курса DDD]].
- **Bindings (привязки)** — детали, которые есть только у конкретного протокола. Kafka: ключ, число партиций, retention. AMQP: тип exchange, имя очереди. MQTT: QoS, retain. Их нельзя описать «вообще», поэтому они вынесены отдельно.
- **Traits (черты)** — переиспользуемые куски описания. Пример: заголовки CloudEvents (`ce_id`, `ce_type`, `ce_source`) одинаковы у всех событий Shop. Описываем один раз как trait и подключаем к каждому сообщению.
- **`x-`-расширения** — свои поля, которых нет в стандарте: `x-delivery-guarantee: at-least-once`, `x-owner: team-orders`, `x-consumer-group: loyalty`. Спецификация разрешает их везде.
- **Spec-first** — сначала пишем YAML и ревьюим его, потом код (или генерируем код из YAML). **Code-first** — пишем код с атрибутами, документ генерируется из него.
- **Каталог событий** (event catalog) — портал, куда собираются документы всех сервисов: EventCatalog, плагин AsyncAPI для Backstage. Отвечает на вопрос «кто что публикует и кто что слушает» для всей компании.
- **Контракт-тест** — автоматическая проверка, что **реальное** сообщение, которое публикует сервис, соответствует схеме из документа. Без него документ и код расходятся.

## Теория

### 1. Почему схемы из урока 8 недостаточно

Вспомним, что дал урок 8: schema registry хранит схему `OrderSubmitted` и не даёт зарегистрировать несовместимую версию. Это защищает **поля**. Но команда Loyalty спрашивала не только про поля.

Посмотрим, какие из её вопросов закрывает registry:

| Вопрос новой команды | Закрывает registry? | Где ответ без AsyncAPI |
|---|---|---|
| Какие поля и типы? | ✅ да | Registry |
| В каком топике событие? | ❌ | Конфиг Orders.Relay |
| Какой ключ, есть ли порядок? | ❌ | Код продюсера, README |
| At-least-once или exactly-once? Нужна ли дедупликация? | ❌ | Устно, «спроси Олега» |
| Сколько дней хранится, можно ли перечитать год? | ❌ | Конфиг Kafka |
| Кто владелец, кто ещё потребляет? | ❌ | Нигде |

Колонка «Где ответ» показывает настоящую проблему: знание есть, но оно размазано по пяти местам, и половина из них — головы людей. AsyncAPI собирает все строки этой таблицы в один файл, который лежит в репозитории издателя и проверяется так же, как код.

### 2. Аналогия: расписание вокзала

Представь вокзал. Пассажиру мало знать, как выглядит вагон (это схема payload). Ему нужно расписание:

- **с какой платформы** уходит поезд — это канал (`orders.v1`);
- **какие поезда** там ходят — это сообщения (`OrderSubmitted`, `OrderConfirmed`);
- **кто отправляет, кто встречает** — это операции `send` и `receive`;
- **особенности линии**: электричка или скоростной, сколько вагонов, есть ли бронирование мест — это bindings (ключ, партиции, QoS);
- **общие правила**, одинаковые для всех поездов («билет обязателен», «посадка за 5 минут») — это traits (заголовки CloudEvents).

Без расписания каждый новый пассажир идёт к начальнику вокзала. С расписанием — читает табло. AsyncAPI — это табло для событий Shop.

### 3. Структура документа 3.x

Документ состоит из пяти разделов. Порядок чтения такой: что за приложение (`info`) → где брокеры (`servers`) → какие места есть (`channels`) → что это приложение с ними делает (`operations`) → переиспользуемые детали (`components`).

```mermaid
flowchart LR
    DOC[asyncapi: 3.1.0] --> INFO[info]
    DOC --> SRV[servers<br/>kafka, rabbitmq, mqtt]
    DOC --> CH[channels<br/>address + messages + bindings]
    DOC --> OP[operations<br/>action: send/receive<br/>channel: $ref]
    DOC --> CMP[components<br/>messages, schemas,<br/>messageTraits]
    OP --> CH
    CH --> CMP
```

Стрелки показывают ссылки: операция ссылается на канал, канал — на описания сообщений в `components`. Так одно описание `OrderSubmitted` используется везде, где оно нужно.

**Главное отличие v3 от v2.** В v2 внутри канала писали `publish` и `subscribe`, причём «с точки зрения клиента»: `subscribe` в документе Orders означал, что Orders **публикует**. Это путало всех. В v3 канал — просто место, без направления, а направление описывают **operations**: «это приложение делает `send`» или «это приложение делает `receive`». Благодаря этому один и тот же канал `orders.v1` можно переиспользовать в документах и издателя (Orders.Relay, `send`), и потребителей (Analytics, Loyalty, `receive`).

### 4. Что описывать, кроме полей: гарантии

Самая полезная часть документа — не описание полей (оно и так есть в registry), а **гарантии**. Именно о них спотыкаются потребители:

- **Ключ партиционирования** — в Kafka binding сообщения (`bindings.kafka.key`). Loyalty из него понимает: события одного заказа приходят по порядку, событий разных заказов — в любом порядке (урок 7).
- **Порядок** — словами в `description` канала: «Order lifecycle events, ordered per orderId».
- **Гарантия доставки** — `x-delivery-guarantee: at-least-once (outbox)`. Loyalty из этого понимает: одно событие может прийти дважды, бонусы надо начислять идемпотентно (урок 6).
- **Retention** — в Kafka binding канала (`retention.ms: 1209600000` = 14 дней). Loyalty хотела пересчитать бонусы за год — из документа сразу видно, что из Kafka можно перечитать только две недели, остальное — из архива или хранилища Analytics (урок 3).
- **Владелец** — `x-owner` или `info.description`.

> [!example] Как документ сэкономил неделю
> Команда Loyalty открывает `orders.asyncapi.yaml` и за 10 минут видит: топик `orders.v1`, ключ `orderId` (порядок внутри заказа есть), at-least-once (нужна дедупликация по `ce_id`), retention 14 дней (годовой пересчёт — не из Kafka), владелец — team-orders. Вопросов к Orders остаётся один: «добавите поле `loyaltyCardId`?» — и это уже обсуждение изменения контракта по правилам урока 8.

### 5. Что даёт архитектору

Теперь видно, почему AsyncAPI — инструмент архитектора, а не только разработчика. Каждая строка таблицы — регулярная задача, которая без документа решается расспросами:

| Задача | Как AsyncAPI помогает |
|---|---|
| «Какие события вообще есть?» | Каталог: документы всех сервисов → портал (EventCatalog, Backstage AsyncAPI plugin) |
| «Кто потребляет `OrderSubmitted`?» | `receive`-operations в документах потребителей |
| Ревью breaking changes | `asyncapi diff` между версиями в PR |
| Онбординг / партнёры | Сгенерированная HTML-документация |
| Контракт-тесты | Валидация реальных сообщений против схем документа |
| Порядок, гарантии, ключи | Bindings + `x-`-расширения (`x-delivery-guarantee: at-least-once`) |

Левая колонка — вопрос, который задают архитектору. Правая — какая часть документа на него отвечает. Обрати внимание на вторую строку: ответ «кто потребляет» появляется, только если **потребители тоже пишут свои документы** с `receive`. Поэтому правило «у каждого сервиса есть AsyncAPI» касается и издателей, и подписчиков.

### 6. Spec-first или code-first

Есть два способа держать документ актуальным.

**Spec-first.** Команда Orders хочет добавить событие `OrderShipped`. Сначала она пишет изменение в `orders.asyncapi.yaml` и открывает PR. Команды Analytics и Loyalty ревьюят контракт **до** того, как написана строка кода: «а давайте добавим `carrier`», «ключ точно `orderId`?». После мержа пишется код, а контракт-тест проверяет, что код публикует ровно то, что описано.

**Code-first.** Команда пишет класс события и атрибуты в .NET, документ генерируется при сборке. Документ никогда не отстаёт от кода, но ревью контракта происходит позже — когда код уже написан, и менять его жалко. Плюс зависимость от библиотеки-генератора, а поддержка AsyncAPI v3 в .NET-библиотеках пока неполная.

Сведём:

| | Spec-first | Code-first |
|---|---|---|
| Источник правды | YAML в репозитории | Атрибуты/конфиг в .NET |
| Плюсы | Ревью контракта до кода, независим от языка | Не расходится с кодом |
| Минусы | Дисциплина синхронизации | Привязан к библиотеке; поддержка v3 в .NET-библиотеках неполная ⚠️ |
| .NET-инструменты | AsyncAPI CLI + генераторы моделей | Saunter (исторически v2), Neuroglia.AsyncApi, ByteBard AsyncAPI.NET ⚠️ — проверь поддержку 3.x |

Строка «Минусы» у spec-first — «дисциплина синхронизации» — и есть то, что закрывает контракт-тест: если код разошёлся с YAML, тест красный.

**Рекомендация для Shop:** spec-first для integration events (они и так требуют ревью соседей, урок 8), схемы payload — ссылками на JSON Schema / Avro / Protobuf из урока 8 (не копией!), валидация и контракт-тест в CI.

### 7. Каталог: документы всех сервисов вместе

Один документ отвечает на вопросы про один сервис. Каталог — про всю систему. Когда в репозиториях Orders.Relay, Telemetry.Ingest, Analytics.Worker, Loyalty лежат свои AsyncAPI, их можно собрать в портал (EventCatalog или Backstage). Портал рисует граф:

```mermaid
flowchart LR
    OR[Orders.Relay] -- send --> T1[(orders.v1)]
    T1 -- receive --> AN[Analytics.Worker]
    T1 -- receive --> LO[Loyalty]
    T1 -- receive --> NO[Notifications]
    DS[Devices.Sim / ESP32] -- send --> M1[(warehouse/+/fridge/+/temperature<br/>MQTT)]
    M1 -- receive --> TI[Telemetry.Ingest]
```

По такому графу архитектор отвечает на вопросы, которые иначе требуют совещания: «если мы выведем из эксплуатации `OrderSubmitted.v1`, кого это заденет?» (все стрелки `receive` из `orders.v1`), «у какого события нет ни одного потребителя?» (можно перестать публиковать), «у какого события нет владельца?».

## Практика

Соберём контракты Shop шаг за шагом: документ издателя → документ потребителя → CI → контракт-тест.

### Шаг 1. Документ издателя: Orders

`contracts/orders.asyncapi.yaml` (фрагмент):

```yaml
asyncapi: 3.1.0
info:
  title: EventLab Orders events
  version: 1.2.0
  description: Integration events of the Orders bounded context. Owner — team-orders.
servers:
  kafka-dev:
    host: localhost:9092
    protocol: kafka
  rabbit-dev:
    host: localhost:5672
    protocol: amqp
channels:
  ordersV1:
    address: orders.v1
    description: Order lifecycle events, ordered per orderId.
    messages:
      orderSubmitted:
        $ref: '#/components/messages/OrderSubmittedV1'
    bindings:
      kafka:
        partitions: 6
        replicas: 3            # в однонодовой лабе фактически 1; в проде — 3
        topicConfiguration:
          cleanup.policy: [delete]
          retention.ms: 1209600000   # 14 дней
operations:
  publishOrderSubmitted:
    action: send
    channel:
      $ref: '#/channels/ordersV1'
    messages:
      - $ref: '#/channels/ordersV1/messages/orderSubmitted'
    x-delivery-guarantee: at-least-once (outbox)
components:
  messages:
    OrderSubmittedV1:
      name: OrderSubmitted
      contentType: application/json
      traits:
        - $ref: '#/components/messageTraits/CloudEventsBinary'
      correlationId:
        location: $message.header#/ce_id
      bindings:
        kafka:
          key:
            type: string
            format: uuid
            description: orderId — partition key
      payload:
        $ref: './schemas/order-submitted.v1.schema.json'
  messageTraits:
    CloudEventsBinary:
      headers:
        type: object
        required: [ce_id, ce_source, ce_type, ce_specversion]
        properties:
          ce_id: { type: string }
          ce_source: { type: string, const: /eventlab/orders }
          ce_type: { type: string }
          ce_specversion: { type: string, const: '1.0' }
          traceparent: { type: string }
```

**Что заметить:**

- **`info.description` называет владельца.** Это первое, что ищет новая команда.
- **`description` канала говорит о порядке** («ordered per orderId»), а Kafka binding сообщения — какой ключ его даёт. Вместе это и есть гарантия урока 7, записанная в контракт.
- **Payload — ссылка на файл схемы**, а не копия полей. Схема одна, и она та же, что в registry (урок 8). Если `orders.v1` переведён на Protobuf, вместо JSON Schema указывают `schemaFormat: application/vnd.google.protobuf;version=3` и ссылку на `.proto` ⚠️ (сверь формат с версией спецификации).
- **Trait `CloudEventsBinary`** описывает заголовки конверта один раз. Все сообщения Shop подключают его — и у всех одинаковые `ce_id`, `ce_type`, `traceparent`.
- **`correlationId` указывает на `ce_id`** — это тот же идентификатор, по которому потребители дедуплицируют (урок 6) и по которому ищут сообщение в трассировке (урок 13).
- **`x-delivery-guarantee`** — расширение. Стандарт такого поля не знает, но оно важнее любого описания полей: оно говорит Loyalty «будь идемпотентен».
- **`replicas: 3`** — значение для прода. В однонодовой лабе брокер честно создаст топик с одной репликой; это различие стоит видеть, а не скрывать.

### Шаг 2. Документ потребителя: Analytics

Потребитель ссылается на **тот же** канал, но со своей операцией `receive`:

```yaml
operations:
  consumeOrderSubmitted:
    action: receive
    channel:
      $ref: 'https://contracts.eventlab.local/orders.asyncapi.yaml#/channels/ordersV1'
    x-consumer-group: analytics
```

**Что заметить:**

- Канал не копируется, а берётся **по ссылке** из документа издателя. Если Orders поменяет описание канала, потребитель увидит это при следующей сборке.
- `x-consumer-group: analytics` — имя consumer group из урока 3. По нему урок 13 строит дашборд лага, а урок 11 знает, чьи offsets сдвигать при replay.
- `contracts.eventlab.local` — место, где публикуются контракты (артефакт CI или статический сайт). В лабе можно ссылаться на относительный путь.

### Шаг 3. Документ с несколькими протоколами: Telemetry

Склад Shop добавляет второй тип контракта — с параметрами в адресе и двумя протоколами. Датчик холодильника публикует температуру в MQTT, Telemetry.Ingest её получает:

```yaml
channels:
  fridgeTemperature:
    address: 'warehouse/{warehouseId}/fridge/{sensorId}/temperature'
    parameters:
      warehouseId: { description: Код склада, например wh-01 }
      sensorId:    { description: Идентификатор датчика }
    messages:
      reading:
        $ref: '#/components/messages/TemperatureReading'
    bindings:
      mqtt:
        qos: 1
        retain: false
operations:
  receiveFridgeTemperature:
    action: receive
    channel:
      $ref: '#/channels/fridgeTemperature'
    x-alert-threshold: '+8 °C'
```

**Что заметить:** `parameters` описывают переменные части адреса — потребитель подписывается на `warehouse/+/fridge/+/temperature`. MQTT binding фиксирует QoS 1 (как минимум один раз, урок 12) — значит, дубликаты показаний возможны, и Telemetry.Ingest должен быть к ним готов. Полностью этот документ ты напишешь в задании 1.

### Шаг 4. Проверки в CI

CLI (`@asyncapi/cli`):

```bash
npx @asyncapi/cli validate contracts/orders.asyncapi.yaml
npx @asyncapi/cli diff contracts/orders.asyncapi.yaml origin-main.asyncapi.yaml --type breaking   # ⚠️ флаги проверь
npx @asyncapi/cli generate fromTemplate contracts/orders.asyncapi.yaml @asyncapi/html-template -o docs/events
```

**Что заметить:**

- **`validate`** ловит синтаксические ошибки и битые `$ref`. Дёшево, запускать на каждый PR.
- **`diff --type breaking`** сравнивает документ ветки с версией из `main` (её надо предварительно достать: `git show origin/main:contracts/orders.asyncapi.yaml > origin-main.asyncapi.yaml`). Ломающее изменение — удалили канал, сменили тип поля — должно ронять сборку или требовать явного одобрения.
- **`generate`** делает HTML-документацию. Её публикуют артефактом CI или на статический сайт — это и есть «табло вокзала» для людей.

### Шаг 5. Контракт-тест

Документ без проверки расходится с кодом за месяц. Контракт-тест берёт **реальное** сообщение, которое опубликовал Orders.Relay в Testcontainers-Kafka, и проверяет его по схеме из документа:

```csharp
[Fact]
public async Task Published_OrderSubmitted_matches_contract()
{
    var schema = await JsonSchema.FromFileAsync("contracts/schemas/order-submitted.v1.schema.json"); // NJsonSchema
    var message = await PublishAndConsumeOneAsync(new SubmitOrder(/*…*/));

    var errors = schema.Validate(Encoding.UTF8.GetString(message.Value));
    Assert.Empty(errors);

    // В Confluent.Kafka заголовки читаются как байты: GetLastBytes, а не GetLast(...).AsUtf8().
    var ceType = Encoding.UTF8.GetString(message.Headers.GetLastBytes("ce_type"));
    Assert.Equal("Shop.Orders.OrderSubmitted.v1", ceType);
    Assert.Equal(message.Key, JsonDocument.Parse(message.Value).RootElement.GetProperty("orderId").GetString()); // ключ = orderId
}
```

**Что заметить:**

- Тест проверяет **три** части контракта: схему payload, тип события в заголовке конверта и **ключ** — то, что registry не проверяет вовсе. Если кто-то поменяет ключ на `customerId`, порядок событий заказа сломается, и поймает это только такой тест.
- `PublishAndConsumeOneAsync` — твой хелпер: поднимает Orders.Api + Relay против Testcontainers-Kafka, выполняет команду и читает одно сообщение из `orders.v1`. Каркас — в задании 3.
- В исходной версии урока заголовок читался как `message.Headers.GetLast("ce_type").AsUtf8()` — у `Headers` в Confluent.Kafka такого метода нет; правильно — `GetLastBytes` и декодирование UTF-8.
- Если `orders.v1` переведён на Protobuf (урок 8), тест десериализует сообщение через `ProtobufDeserializer` и проверяет, что id схемы в сообщении совпадает с зарегистрированным.

## Грабли

> [!warning] Документ ради документа
> **Симптом:** в репозитории лежит красивый `orders.asyncapi.yaml`, но в нём нет события, добавленного три недели назад, а у `OrderSubmitted` другой ключ. **Почему плохо:** устаревшему документу перестают верить, и все снова идут спрашивать людей — хуже, чем без документа, потому что кто-то поверит и ошибётся. **Что делать:** минимум — валидация + diff в PR + контракт-тест. Нет проверки — нет контракта.

> [!warning] Схемы, продублированные в YAML
> **Симптом:** поля payload скопированы в AsyncAPI и отдельно лежат в registry. Через месяц в registry добавили поле, в YAML забыли. **Почему плохо:** две правды, и неизвестно, какая верная. **Что делать:** один источник — `$ref` на файл схемы или `schemaFormat` для Avro/Protobuf.

> [!warning] v2-мышление в v3
> **Симптом:** при миграции документа с v2 на v3 издатель получил `action: receive`. **Почему:** в v2 `subscribe` в документе сервиса означал «сервис **публикует**» (с точки зрения клиента), и это механически перенесли. **Что делать:** в v3 читать буквально: `send` — это приложение отправляет, `receive` — получает. Проверь каждую операцию глазами.

> [!warning] Гарантии не описаны
> **Симптом:** документ подробно описывает поля, но молчит про ключ, порядок, гарантию доставки и retention. **Почему плохо:** потребитель узнаёт про дубликаты в проде, когда покупателю начислили бонусы дважды. **Что делать:** bindings (ключ, partitions, retention) и `x-`-поля (`x-delivery-guarantee`, `x-owner`). Это важнее описаний полей.

> [!warning] Только издатели пишут документы
> **Симптом:** у Orders есть AsyncAPI, у Analytics и Loyalty — нет. **Почему плохо:** на вопрос «кто потребляет `OrderSubmitted`?» каталог отвечает «никто», и событие могут отключить. **Что делать:** правило DoD — у каждого сервиса, который **получает** события, есть документ с `receive`-операциями и `x-consumer-group`.

## 💡 Архитектор-угол

AsyncAPI — инструмент **governance, а не документации**. Собери документы всех сервисов в один каталог (EventCatalog / Backstage), и у тебя появятся ответы на вопросы, без которых нельзя принимать архитектурные решения: граф «издатель → событие → потребители», владельцы, версии на deprecation, неиспользуемые события.

На ревью архитектуры попроси: «покажи AsyncAPI твоего сервиса» — так же, как просишь OpenAPI. Если документа нет, команда не может ответить на вопросы потребителей без совещания, а значит, каждая новая интеграция стоит неделю. В Shop это видно на Loyalty: с документом интеграция начинается с одного вопроса про новое поле, без документа — с недели расспросов.

И ещё: решение «spec-first» — организационное, а не техническое. Оно означает, что изменения событий обсуждаются **до** кода с командами-потребителями. Запиши его в архитектурные принципы и в DoD для новых событий.

## Самопроверка

> [!question]- Чем channel отличается от operation в AsyncAPI 3?
> Channel — место (топик, очередь, MQTT-адрес) и какие сообщения там бывают, без направления. Operation — что делает конкретное приложение: `send` или `receive` на канале. Поэтому один канал переиспользуется в документах издателя и потребителей.

> [!question]- Где описать ключ партиционирования Kafka?
> В Kafka message binding сообщения (`bindings.kafka.key`), плюс словами описать порядок в `description` канала. Ключ определяет порядок событий (урок 7), поэтому его стоит ещё и проверять контракт-тестом.

> [!question]- Чем AsyncAPI отличается от схемы в schema registry?
> Registry описывает и защищает поля payload. AsyncAPI описывает ещё и канал, ключ, порядок, гарантию доставки, retention, владельца и потребителей. Схема payload в AsyncAPI — ссылкой на ту же схему, а не копией.

> [!question]- Spec-first или code-first для integration events и почему?
> Чаще spec-first: контракт ревьюят соседние команды до кода, он не зависит от языка и библиотеки, а соответствие кода проверяется контракт-тестами. Code-first не расходится с кодом, но ревью контракта случается слишком поздно, и поддержка v3 в .NET-библиотеках неполная.

> [!question]- Какие три проверки AsyncAPI стоит поставить в CI?
> Валидация документа (`validate`), diff на ломающие изменения против `main`, контракт-тест реальных сообщений против схем (и ключа) документа.

> [!question]- Чем AsyncAPI-каталог помогает при deprecation события?
> Показывает все `receive`-операции — кого уведомить и чей переход ждать до отключения v1. Без документов потребителей каталог не знает о них, и отключение кого-то сломает.

> [!question]- Команда Loyalty хочет пересчитать бонусы за год. Что ей скажет документ `orders.asyncapi.yaml`?
> Retention в Kafka binding — 14 дней, значит, из Kafka перечитать можно только две недели; годовую историю надо брать из архива или хранилища Analytics. И `x-delivery-guarantee: at-least-once` — пересчёт должен быть идемпотентным.

> [!question]- Почему в документ стоит писать `x-delivery-guarantee`, если стандарт такого поля не знает?
> Потому что гарантия доставки определяет код потребителя: при at-least-once нужна дедупликация. Это важнее описания полей, а `x-`-расширения спецификация разрешает именно для таких договорённостей.

## Задание

- [ ] **1.** Написать AsyncAPI 3.1 для Orders (Kafka), Telemetry (MQTT + AMQP) и Analytics (receive).

> [!info] Как делать задание 1
> **Зачем.** Собрать в одном месте всё, что EventLab знает о своих событиях после уроков 2–8: каналы, ключи, гарантии, схемы. Это и есть «табло вокзала» для следующих команд.
>
> **Как это выглядит на реальных проектах.** Папка `contracts/` в репозитории каждого сервиса: `*.asyncapi.yaml` и `schemas/`. Документ меняется в том же PR, что и код события. Владелец документа — команда-издатель.
>
> **Как делать.**
> 1. Выпиши все каналы EventLab: `orders.v1` (Kafka), `payments.requests` (RabbitMQ), MQTT-топик датчиков склада, очередь Telemetry.Ingest в RabbitMQ.
> 2. Для каждого канала ответь письменно: кто send, кто receive, ключ, порядок, гарантия, retention / TTL.
> 3. Напиши `orders.asyncapi.yaml` по образцу шага 1. Payload — `$ref` на схему из урока 8.
> 4. Напиши `telemetry.asyncapi.yaml`: два сервера (mqtt, amqp), канал с параметрами (шаг 3), операция `receive` на MQTT и `send` в AMQP.
> 5. Напиши `analytics.asyncapi.yaml` только с `receive`-операциями и `x-consumer-group`.
> 6. Прогони `npx @asyncapi/cli validate` для всех трёх.
>
> **Начало для Telemetry:**
>
> ```yaml
> asyncapi: 3.1.0
> info:
>   title: EventLab Warehouse telemetry
>   version: 1.0.0
>   description: Fridge and door sensors of Shop warehouses. Owner — team-warehouse.
> servers:
>   mqtt-dev:   { host: localhost:1883, protocol: mqtt }
>   rabbit-dev: { host: localhost:5672, protocol: amqp }
> channels:
>   fridgeTemperature: # см. шаг 3
>   telemetryIngest:
>     address: telemetry.ingest
>     bindings:
>       amqp:
>         is: queue
>         # queue: { durable: true, ... } — заполни
> operations:
>   # receiveFridgeTemperature (mqtt), forwardToIngest (amqp) — заполни
> ```
>
> **Готово, когда:** три документа проходят `validate`; у каждого канала есть описание порядка и гарантии (bindings или `x-`-поля); payload нигде не скопирован — только `$ref`; по документам можно ответить на все вопросы команды Loyalty из раздела «Где мы в курсе».
>
> **Время:** 1–1,5 ч.

- [ ] **2.** Добавить в CI (GitHub Actions / Bitbucket Pipelines) `validate` + `diff` + генерацию HTML в артефакт.

> [!info] Как делать задание 2
> **Зачем.** Документ, который никто не проверяет, устаревает за месяц. CI превращает его из «описания» в контракт, нарушение которого видно в PR.
>
> **Как это выглядит на реальных проектах.** Отдельный job `contracts` в пайплайне: быстрый, запускается на каждый PR, падает при невалидном документе и при ломающем изменении без метки «breaking-approved». HTML публикуется артефактом или на внутренний сайт.
>
> **Как делать.**
> 1. Добавь job с Node.js и `npx @asyncapi/cli`.
> 2. Шаг `validate` для всех `contracts/*.asyncapi.yaml`.
> 3. Шаг `diff`: достань версию из `main` (`git show origin/main:contracts/orders.asyncapi.yaml > /tmp/main.yaml`) и сравни с `--type breaking` ⚠️ (сверь флаги с версией CLI).
> 4. Шаг `generate` → артефакт `docs/events`.
> 5. Проверь: удали в ветке канал или поменяй тип поля — сборка красная. Добавь новое необязательное поле — зелёная.
>
> **Шаблон (GitHub Actions):**
>
> ```yaml
> contracts:
>   runs-on: ubuntu-latest
>   steps:
>     - uses: actions/checkout@v4
>       with: { fetch-depth: 0 }
>     - uses: actions/setup-node@v4
>       with: { node-version: 22 }
>     - run: for f in contracts/*.asyncapi.yaml; do npx @asyncapi/cli validate "$f"; done
>     - run: |
>         git show origin/main:contracts/orders.asyncapi.yaml > main.yaml
>         npx @asyncapi/cli diff main.yaml contracts/orders.asyncapi.yaml --type breaking
>     - run: npx @asyncapi/cli generate fromTemplate contracts/orders.asyncapi.yaml @asyncapi/html-template -o docs/events
>     - uses: actions/upload-artifact@v4
>       with: { name: events-docs, path: docs/events }
> ```
>
> **Готово, когда:** job проходит на чистой ветке; удаление канала или смена типа поля делает его красным; HTML-документация скачивается как артефакт; ты руками видел оба исхода.
>
> **Время:** 45–60 мин.

- [ ] **3.** Написать контракт-тест для `OrderSubmitted` с Testcontainers.

> [!info] Как делать задание 3
> **Зачем.** Только контракт-тест связывает документ с реальностью: он ловит расхождение схемы, типа события и — главное — ключа, который не проверяет ни один registry.
>
> **Как это выглядит на реальных проектах.** Интеграционные тесты издателя поднимают брокер в Testcontainers, выполняют команду через API и читают одно опубликованное сообщение. Тесты медленнее unit-тестов (секунды), но запускаются в каждом PR, который трогает события.
>
> **Как делать.**
> 1. Добавь `Testcontainers.Kafka` и `NJsonSchema` в тест-проект Orders.
> 2. Напиши хелпер `PublishAndConsumeOneAsync`: поднять контейнер, запустить Orders.Api + Relay (через `WebApplicationFactory`), выполнить команду, прочитать одно сообщение из `orders.v1` с таймаутом.
> 3. Напиши тест по образцу шага 5: схема, `ce_type`, ключ = `orderId`.
> 4. Проверь, что тест ловит нарушения: поменяй ключ продюсера на `customerId`; удали обязательное поле — оба раза красный.
>
> **Каркас хелпера:**
>
> ```csharp
> private async Task<ConsumeResult<string, byte[]>> PublishAndConsumeOneAsync(SubmitOrder cmd)
> {
>     // 1. _kafka = new KafkaBuilder().Build(); await _kafka.StartAsync();
>     // 2. factory с ConnectionStrings:kafka = _kafka.GetBootstrapAddress()
>     // 3. await client.PostAsJsonAsync("/orders", cmd);
>     // 4. consumer с уникальным GroupId, Subscribe("orders.v1"), Consume(TimeSpan.FromSeconds(30))
>     throw new NotImplementedException();
> }
> ```
>
> **Готово, когда:** тест зелёный на текущем коде; смена ключа и удаление обязательного поля дают красный тест с понятным сообщением; тест не зависит от порядка запуска (уникальный `GroupId`).
>
> **Время:** 1 ч.

- [ ] **4.** Описать в `x-`-полях гарантию доставки и ключ для каждого канала EventLab.

> [!info] Как делать задание 4
> **Зачем.** Гарантии — то, о чём потребители спотыкаются в проде. Записанные в контракт, они превращаются из устных договорённостей в проверяемые требования.
>
> **Как это выглядит на реальных проектах.** В компании договариваются о наборе `x-`-полей (общий словарь), и линтер проверяет, что они есть у каждой операции. Типичный набор: `x-owner`, `x-delivery-guarantee`, `x-ordering`, `x-retention`, `x-consumer-group`.
>
> **Как делать.**
> 1. Договорись о словаре: значения `x-delivery-guarantee` — `at-most-once`, `at-least-once (outbox)`, `effectively-once (inbox)`; `x-ordering` — `per-key: <поле>` или `none`.
> 2. Пройди все операции трёх документов и заполни поля.
> 3. Для MQTT-канала учти QoS из урока 12, для RabbitMQ — publisher confirms из урока 2.
> 4. Напиши короткую таблицу в `contracts/README.md`: канал → гарантия → ключ → что это значит для потребителя.
>
> **Шаблон таблицы:**
>
> ```markdown
> | Канал | Гарантия | Порядок | Что должен делать потребитель |
> |---|---|---|---|
> | orders.v1 | at-least-once (outbox) | per-key: orderId | Дедуплицировать по ce_id; не ждать порядка между заказами |
> | warehouse/+/fridge/+/temperature | QoS 1 | none | Терпеть дубликаты показаний; сортировать по времени измерения |
> ```
>
> **Готово, когда:** у каждой операции EventLab есть `x-delivery-guarantee` и `x-ordering`; таблица в README объясняет последствия для потребителя; поля совпадают с реальной конфигурацией (ключ продюсера, QoS, confirms).
>
> **Время:** 30 мин.
