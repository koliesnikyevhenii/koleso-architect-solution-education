[[07 — Ordering и partitioning|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — AsyncAPI]]

# Урок 8 — Schema evolution и contracts

> [!summary] Коротко
> Событие живёт дольше кода: оно лежит в логе неделями, его читают сервисы, о которых издатель не знает, и его перечитывают при replay. Поэтому формат события — **контракт с правилами эволюции**. Три слоя: **конверт** (CloudEvents: `id`, `source`, `type`, `time`, `dataschema`…), **формат payload** (JSON Schema / Avro / Protobuf) и **governance** (schema registry с проверкой совместимости в CI и в момент публикации). Главное правило: изменения — только совместимые (добавить опциональное поле), несовместимые — новая версия типа события и период параллельной публикации.

## Цель

Уметь выбрать формат сериализации и режим совместимости, внедрить CloudEvents-конверт и schema registry в .NET-пайплайн и провести breaking change без даунтайма потребителей.

## Термины

- **Backward compatible** — *новые* потребители читают *старые* данные (можно обновлять сначала потребителей).
- **Forward compatible** — *старые* потребители читают *новые* данные (можно обновлять сначала издателя).
- **Full** — и то и другое; **transitive** — относительно всех прошлых версий, а не только предыдущей.
- **Schema registry** — хранилище версий схем по subject; сериализатор пишет в сообщение id схемы.
- **Subject naming strategy** — как схема привязывается к топику (`TopicNameStrategy`, `RecordNameStrategy`, `TopicRecordNameStrategy`).
- **Upcasting** — преобразование старой версии события в новую при чтении.
- **Consumer-driven contract** — потребители фиксируют, какие поля им нужны (Pact для сообщений).
- **CloudEvents** — CNCF-спецификация общих метаданных события и их маппинга на протоколы (HTTP, Kafka, AMQP, MQTT).

## Теория

### Конверт CloudEvents 1.0

| Атрибут | Обяз. | Пример |
|---|---|---|
| `id` | ✅ | `7f1c…` — уникален в рамках `source` (ключ дедупликации) |
| `source` | ✅ | `/eventlab/orders` |
| `specversion` | ✅ | `1.0` |
| `type` | ✅ | `com.eventlab.order.placed.v1` |
| `time` | — | `2026-12-18T10:00:00Z` |
| `subject` | — | `order/42` |
| `datacontenttype` | — | `application/avro`, `application/json` |
| `dataschema` | — | URI схемы |
| расширения | — | `traceparent`, `partitionkey` |

Два режима: **structured** (весь конверт + data в теле, JSON) и **binary** (атрибуты — в заголовках протокола: `ce_id`, `ce_type` в Kafka; `cloudEvents:id` в AMQP ⚠️; data — тело как есть). Binary лучше для Avro/Protobuf и для маршрутизации по заголовкам без десериализации.

### Форматы payload

| | JSON + JSON Schema | Avro | Protobuf |
|---|---|---|---|
| Читаемость | Человекочитаемый | Бинарный, нужен writer schema | Бинарный, нужен .proto |
| Размер / скорость | Больше / медленнее | Компактный | Компактный, быстрый |
| Эволюция | Слабая без registry (легко сломать типы) | Строгие правила, defaults обязательны | Номера полей, `reserved` |
| .NET-экосистема | System.Text.Json, NJsonSchema | Apache.Avro (генерация классов — менее удобна) | Google.Protobuf + Grpc.Tools — отличная |
| Когда | Публичные/вебхук-события, EventBridge, низкий объём | Kafka-центричные data-платформы, аналитика | .NET/gRPC-команды, высокий объём, общий контракт с gRPC |

Для .NET-команды разумный дефолт: **Protobuf** для внутренних Kafka-потоков (правила те же, что в [[gRPC и SignalR — курс/12 — Версионирование контрактов|gRPC — версионирование контрактов]]), **JSON + JSON Schema** на границах (EventBridge, вебхуки, n8n).

### Режимы совместимости и порядок деплоя

```mermaid
flowchart TB
    subgraph BACKWARD
      direction LR
      b1[1. Обновить consumers<br/>умеют читать v1 и v2] --> b2[2. Обновить producer → v2]
    end
    subgraph FORWARD
      direction LR
      f1[1. Обновить producer → v2] --> f2[2. Consumers на v1 продолжают работать<br/>игнорируют новое]
    end
```

| Изменение | Backward | Forward | Комментарий |
|---|---|---|---|
| Добавить опциональное поле с default | ✅ | ✅ | Безопасно всегда |
| Удалить опциональное поле | ✅ | ✅* | *если у читателя есть default |
| Добавить обязательное поле | ❌ | ✅ | Старые записи его не содержат |
| Переименовать поле | ❌ | ❌ | = удалить + добавить; в Protobuf имя не на проводе, но в JSON-маппинге — да |
| Сменить тип (`int` → `string`) | ❌ | ❌ | Новая версия события |
| Сменить смысл поля (центы → доллары) | ✅ схемно | ✅ схемно | **Самая опасная**: registry не поймает |

Для Kafka с replay нужен **`BACKWARD_TRANSITIVE`** или **`FULL_TRANSITIVE`**: новый consumer перечитывает весь лог, включая v1 годовалой давности.

### Breaking change: playbook

1. Новый тип `OrderPlaced.v2` (новый subject / новый топик `orders.v2`).
2. Издатель публикует **v1 и v2** параллельно (из одного outbox-события — два сообщения).
3. Потребители мигрируют на v2 по своему графику; registry/AsyncAPI показывает, кто ещё на v1.
4. Метрика потребления v1 → 0 → издатель перестаёт публиковать v1 → топик v1 удаляется после retention.

## Практика

CloudEvents в binary-режиме для Kafka (`CloudNative.CloudEvents`, `.SystemTextJson`, `.Kafka`):

```csharp
using CloudNative.CloudEvents;
using CloudNative.CloudEvents.Kafka;
using CloudNative.CloudEvents.SystemTextJson;

var formatter = new JsonEventFormatter();
var ce = new CloudEvent
{
    Id = evt.EventId.ToString(),
    Source = new Uri("/eventlab/orders", UriKind.Relative),
    Type = "com.eventlab.order.placed.v1",
    Time = evt.OccurredAt,
    Subject = $"order/{evt.OrderId}",
    DataContentType = "application/json",
    DataSchema = new Uri("https://schemas.eventlab.local/order-placed/1"),
    Data = evt
};
ce.SetPartitionKey(evt.OrderId.ToString());   // ⚠️ расширение partitioning из SDK

Message<string?, byte[]> kafkaMsg = ce.ToKafkaMessage(ContentMode.Binary, formatter);
await producer.ProduceAsync("orders.v1", kafkaMsg, ct);

// у потребителя
CloudEvent received = consumeResult.Message.ToCloudEvent(formatter);
```

Protobuf + Confluent Schema Registry (`Confluent.SchemaRegistry.Serdes.Protobuf`):

```csharp
var registry = new CachedSchemaRegistryClient(new SchemaRegistryConfig { Url = "http://localhost:8081" });

using var producer = new ProducerBuilder<string, OrderPlaced>(producerConfig)
    .SetValueSerializer(new ProtobufSerializer<OrderPlaced>(registry, new ProtobufSerializerConfig
    {
        AutoRegisterSchemas = false,       // в проде схемы регистрирует CI, не приложение
        UseLatestVersion = true
    }))
    .Build();

using var consumer = new ConsumerBuilder<string, OrderPlaced>(consumerConfig)
    .SetValueDeserializer(new ProtobufDeserializer<OrderPlaced>().AsSyncOverAsync())
    .Build();
```

Проверка совместимости в CI (REST API registry, совместим с Apicurio в режиме Confluent API):

```bash
curl -s -X PUT localhost:8081/config/orders.v1-value \
  -H 'Content-Type: application/json' -d '{"compatibility":"FULL_TRANSITIVE"}'

curl -s -X POST localhost:8081/compatibility/subjects/orders.v1-value/versions/latest \
  -H 'Content-Type: application/vnd.schemaregistry.v1+json' \
  -d "{\"schemaType\":\"PROTOBUF\",\"schema\":$(jq -Rs . < contracts/order_placed.proto)}"
# {"is_compatible":false} → сломать сборку
```

Upcaster для JSON (когда registry нет — EventBridge, вебхуки):

```csharp
public static OrderPlacedV2 Upcast(JsonElement json, string type) => type switch
{
    "com.eventlab.order.placed.v1" => new OrderPlacedV2(
        json.GetProperty("orderId").GetGuid(),
        Money: new Money(json.GetProperty("total").GetDecimal(), json.GetProperty("currency").GetString()!),
        Channel: "web"),                                   // default для старых
    "com.eventlab.order.placed.v2" => json.Deserialize<OrderPlacedV2>()!,
    _ => throw new UnknownEventTypeException(type)         // → DLQ, урок 11
};
```

## Грабли

> [!warning] `AutoRegisterSchemas = true` в проде
> Любой разработчик, задеплоивший ветку, регистрирует новую версию схемы. Регистрация — шаг CI с проверкой совместимости.

> [!warning] Строгая десериализация JSON
> `JsonSerializerOptions { UnmappedMemberHandling = Disallow }` у потребителя превращает каждое добавленное поле в падение. Для событий — терпимый читатель (tolerant reader).

> [!warning] Enum без «unknown»
> Новый статус `OnHold` у старого потребителя — исключение. В Protobuf — нулевое значение `UNSPECIFIED`, в коде — ветка `default`.

> [!warning] Семантическое изменение
> Поле `total` стало «с НДС». Схема та же, registry молчит, отчёты врут. Смена смысла = новое поле или новая версия события.

## 💡 Архитектор-угол

Контракты событий — **публичный API компании**. Нужны: владелец (команда-издатель), каталог (AsyncAPI, урок 9), registry с режимом совместимости по умолчанию (`BACKWARD_TRANSITIVE` для Kafka), стандарт конверта (CloudEvents) и процесс deprecation с датами. Без этого через год появляются 4 версии `OrderPlaced` без владельца, и никто не решается удалить ни одну.

## Самопроверка

> [!question]- Чем backward отличается от forward compatibility и что это значит для порядка деплоя?
> Backward: новые читатели понимают старые данные → сначала обновляем потребителей. Forward: старые читатели понимают новые данные → можно сначала обновить издателя.

> [!question]- Почему для Kafka важен transitive-режим?
> Из-за replay: новый потребитель читает лог с начала и встречает все версии схемы, а не только предыдущую.

> [!question]- Binary или structured mode CloudEvents для Kafka + Protobuf?
> Binary: атрибуты в заголовках, тело — чистый Protobuf с id схемы registry; маршрутизация и фильтрация без десериализации.

> [!question]- Как провести переименование поля без даунтайма?
> Добавить новое поле, писать оба, перевести потребителей на новое, перестать писать старое, удалить (в Protobuf — `reserved` номер и имя).

> [!question]- Какое изменение не поймает ни один schema registry?
> Изменение семантики при неизменной схеме (единицы измерения, включение налога, часовой пояс).

## Задание

- [ ] Добавить в compose schema registry (Apicurio с Confluent-совместимым API или `cp-schema-registry`).
- [ ] Перевести `orders.v1` на CloudEvents binary + Protobuf; `AutoRegisterSchemas = false`, регистрация скриптом.
- [ ] Написать CI-шаг (скрипт), который ломает сборку при несовместимой схеме; проверить на «добавить required» и «сменить тип».
- [ ] Провести breaking change `OrderPlaced.v1 → v2` по playbook с параллельной публикацией и метрикой потребления v1.
