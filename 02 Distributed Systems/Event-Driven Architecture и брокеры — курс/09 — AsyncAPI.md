[[08 — Schema evolution и contracts|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — MassTransit]]

# Урок 9 — AsyncAPI

> [!summary] Коротко
> **AsyncAPI** — для событийных API то же, что OpenAPI для REST: машиночитаемый документ о том, **какие каналы** (топики, очереди, MQTT-топики) есть, **какие сообщения** в них ходят, **кто отправляет и кто получает**, с какими **протокольными привязками** (Kafka key, AMQP exchange, MQTT QoS) и **схемами**. Актуальная версия спецификации — **3.1** (минорная, совместимая с 3.0; 3.0 развела `channels` и `operations`). Из документа генерируются HTML-документация, код и проверки в CI; это основа **каталога событий** компании.

## Цель

Уметь описать event API сервиса в AsyncAPI 3.x, встроить документ в репозиторий и CI (валидация, diff, генерация документации) и использовать его как инструмент governance.

## Термины

- **Server** — брокер/окружение (`kafka-prod`, `rabbitmq-dev`) с протоколом.
- **Channel** — адресуемое место: топик, очередь, routing key, MQTT-топик (`address` может содержать параметры `{deviceId}`).
- **Operation** — действие приложения: `send` или `receive` на канале.
- **Message** — заголовки + payload + `correlationId` + traits.
- **Bindings** — протокольно-специфичные детали (Kafka: key, partitions; AMQP: exchange, queue; MQTT: QoS, retain).
- **Traits** — переиспользуемые куски (общие заголовки CloudEvents).
- **Code-first / spec-first** — генерировать документ из кода / писать документ и генерировать код.

## Теория

### Структура документа 3.x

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

Ключевое отличие v3 от v2: в v2 `publish/subscribe` внутри канала были «с точки зрения клиента» и путали всех. В v3 канал — это просто место, а **operations** описывают, что делает *это приложение* (`send` / `receive`). Один и тот же канал переиспользуется в документах издателя и потребителя.

### Что даёт архитектору

| Задача | Как AsyncAPI помогает |
|---|---|
| «Какие события вообще есть?» | Каталог: документы всех сервисов → портал (EventCatalog, Backstage AsyncAPI plugin) |
| «Кто потребляет `OrderPlaced`?» | `receive`-operations в документах потребителей |
| Ревью breaking changes | `asyncapi diff` между версиями в PR |
| Онбординг / партнёры | Сгенерированная HTML-документация |
| Контракт-тесты | Валидация реальных сообщений против схем документа |
| Порядок, гарантии, ключи | Bindings + `x-`-расширения (`x-delivery: at-least-once`) |

### Code-first vs spec-first

| | Spec-first | Code-first |
|---|---|---|
| Источник правды | YAML в репозитории | Атрибуты/конфиг в .NET |
| Плюсы | Ревью контракта до кода, независим от языка | Не расходится с кодом |
| Минусы | Дисциплина синхронизации | Привязан к библиотеке; поддержка v3 в .NET-библиотеках неполная ⚠️ |
| .NET-инструменты | AsyncAPI CLI + генераторы моделей | Saunter (исторически v2), Neuroglia.AsyncApi, ByteBard AsyncAPI.NET ⚠️ — проверь поддержку 3.x |

Рекомендация для команды: **spec-first** для integration events (они и так требуют ревью), схемы payload — ссылками на JSON Schema/Avro/Protobuf из урока 8, валидация в CI.

## Практика

`contracts/orders.asyncapi.yaml` для Orders (фрагмент):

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
      orderPlaced:
        $ref: '#/components/messages/OrderPlacedV1'
    bindings:
      kafka:
        partitions: 6
        replicas: 3
        topicConfiguration:
          cleanup.policy: [delete]
          retention.ms: 1209600000
operations:
  publishOrderPlaced:
    action: send
    channel:
      $ref: '#/channels/ordersV1'
    messages:
      - $ref: '#/channels/ordersV1/messages/orderPlaced'
    x-delivery-guarantee: at-least-once (outbox)
components:
  messages:
    OrderPlacedV1:
      name: OrderPlaced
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
        $ref: './schemas/order-placed.v1.schema.json'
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

Документ потребителя ссылается на тот же канал, но с `action: receive`:

```yaml
operations:
  consumeOrderPlaced:
    action: receive
    channel:
      $ref: 'https://contracts.eventlab.local/orders.asyncapi.yaml#/channels/ordersV1'
    x-consumer-group: analytics
```

CLI в CI (`@asyncapi/cli`):

```bash
npx @asyncapi/cli validate contracts/orders.asyncapi.yaml
npx @asyncapi/cli diff contracts/orders.asyncapi.yaml origin-main.asyncapi.yaml --type breaking   # ⚠️ флаги проверь
npx @asyncapi/cli generate fromTemplate contracts/orders.asyncapi.yaml @asyncapi/html-template -o docs/events
```

Контракт-тест: реальное сообщение из Testcontainers-Kafka валидируется по JSON Schema из документа:

```csharp
[Fact]
public async Task Published_OrderPlaced_matches_contract()
{
    var schema = await JsonSchema.FromFileAsync("contracts/schemas/order-placed.v1.schema.json"); // NJsonSchema
    var message = await PublishAndConsumeOneAsync(new PlaceOrder(/*…*/));

    var errors = schema.Validate(Encoding.UTF8.GetString(message.Value));
    Assert.Empty(errors);
    Assert.Equal("com.eventlab.order.placed.v1", message.Headers.GetLast("ce_type").AsUtf8());
}
```

## Грабли

> [!warning] Документ ради документа
> AsyncAPI, который никто не валидирует в CI, расходится с кодом за месяц. Валидация + diff в PR + контракт-тест — минимум.

> [!warning] Схемы, продублированные в YAML
> Payload скопирован в AsyncAPI и отдельно лежит в registry — две правды. Ссылайтесь на один источник (`$ref` на файл схемы, или `schemaFormat` для Avro/Protobuf).

> [!warning] v2-мышление в v3
> В v2 `subscribe` в документе сервиса означал «сервис *публикует*» (с точки зрения клиента). В v3 есть явный `action: send/receive` — при миграции легко перепутать направление.

> [!warning] Гарантии не описаны
> Документ говорит *что* ходит, но не *как*: ключ, порядок, гарантия доставки, retention. Используйте bindings и `x-`-поля — это важнее описаний полей.

## 💡 Архитектор-угол

AsyncAPI — инструмент **governance, а не документации**. Собери документы всех сервисов в один каталог (EventCatalog / Backstage), и у тебя появятся ответы на вопросы, без которых нельзя делать архитектурные решения: граф «издатель → событие → потребители», владельцы, версии на deprecation, неиспользуемые события. На ревью архитектуры попроси: «покажи AsyncAPI твоего сервиса» — так же, как просишь OpenAPI.

## Самопроверка

> [!question]- Чем channel отличается от operation в AsyncAPI 3?
> Channel — место (топик/очередь/адрес) и какие сообщения там бывают. Operation — что делает конкретное приложение: `send` или `receive` на канале.

> [!question]- Где описать ключ партиционирования Kafka?
> В Kafka message binding (`bindings.kafka.key`) сообщения, плюс описание порядка в канале.

> [!question]- Spec-first или code-first для integration events и почему?
> Чаще spec-first: контракт ревьюится до кода, не зависит от языка и библиотеки, а соответствие кода проверяется контракт-тестами.

> [!question]- Какие три проверки AsyncAPI стоит поставить в CI?
> Валидация документа, diff на breaking changes против main, контракт-тест реальных сообщений против схем.

> [!question]- Чем AsyncAPI-каталог помогает при deprecation события?
> Показывает все `receive`-operations — то есть кого уведомить и чей переход ждать до отключения v1.

## Задание

- [ ] Написать AsyncAPI 3.1 для Orders (Kafka), Telemetry (MQTT + AMQP) и Analytics (receive).
- [ ] Добавить в CI (GitHub Actions / Bitbucket Pipelines) `validate` + `diff` + генерацию HTML в артефакт.
- [ ] Написать контракт-тест для `OrderPlaced` с Testcontainers.
- [ ] Описать в `x-`-полях гарантию доставки и ключ для каждого канала EventLab.
