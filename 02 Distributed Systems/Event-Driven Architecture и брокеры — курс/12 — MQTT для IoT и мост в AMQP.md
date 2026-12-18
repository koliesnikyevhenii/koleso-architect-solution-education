[[11 — DLQ, poison messages и replay|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Observability событий]]

# Урок 12 — MQTT для IoT и мост в AMQP

> [!summary] Коротко
> MQTT — протокол для «краёв» системы: маленькие устройства, плохая сеть, тысячи соединений. Его модель — топики со слэшами, **QoS 0/1/2**, **retained messages**, **Last Will**, **persistent sessions**. В EventLab устройство (ESP32) говорит по MQTT с RabbitMQ (плагин `rabbitmq_mqtt`), который переводит его в AMQP (`amq.topic`, слэши → точки), а .NET-сервисы дальше работают с обычными очередями — и превращают **сырую телеметрию в бизнес-события** (`DeviceOverheated`), которые уходят в Kafka. Архитекторская задача — граница: что гарантирует устройство, что брокер, где делается дедупликация, как идут команды обратно и как это защищено.

## Цель

Довести проект из [[RabbitMQ — basic]] и [[ESP32 - продвинутый гайд]] (Этап 2 — IoT Foundation) до продакшен-уровня: правильный QoS, LWT/presence, retained-состояние, команды устройству, store-and-forward, безопасность и мост телеметрия → события.

## Термины

- **QoS 0 / 1 / 2** — at-most-once / at-least-once (PUBACK) / exactly-once (4-шаговое рукопожатие) *между клиентом и брокером*.
- **Retained message** — последнее сообщение топика, которое брокер сразу отдаёт новому подписчику.
- **Last Will and Testament (LWT)** — сообщение, которое брокер публикует, если клиент пропал без DISCONNECT.
- **Persistent session** (`clean session = false` / MQTT 5 `Session Expiry Interval`) — брокер помнит подписки и копит QoS 1 сообщения, пока клиент офлайн.
- **Keep alive** — интервал PINGREQ; по нему брокер понимает, что клиент умер.
- **Store-and-forward** — устройство буферизует данные локально при потере связи.
- **Topic namespace** — дизайн иерархии топиков (`site/{site}/device/{id}/telemetry`).

## Теория

### Поток EventLab

```mermaid
flowchart LR
    subgraph Edge
      E1[ESP32<br/>DS18B20, DHT] 
      SIM[Devices.Sim]
    end
    E1 -->|MQTT QoS1<br/>t/esp32-01/telemetry| RMQ
    SIM -->|MQTT| RMQ
    subgraph RMQ[RabbitMQ + rabbitmq_mqtt]
      AT{{amq.topic<br/>t.esp32-01.telemetry}}
      Q1[telemetry.ingest<br/>quorum]
      Q2[presence]
    end
    AT -->|t.*.telemetry| Q1
    AT -->|t.*.status| Q2
    Q1 --> ING[Telemetry.Ingest .NET<br/>AMQP]
    ING --> PG[(PostgreSQL<br/>timeseries)]
    ING -->|правило: T > 80°C| OB[(outbox)] --> K[[Kafka devices.events<br/>DeviceOverheated]]
    CMD[Devices.Api] -->|AMQP publish<br/>t.esp32-01.cmd| AT
    AT -->|MQTT| E1
```

### QoS — что он гарантирует на самом деле

| QoS | Гарантия | Цена | В RabbitMQ |
|---|---|---|---|
| 0 | Может потеряться | Минимум трафика | ✅ |
| 1 | Дойдёт до брокера, возможны дубли | PUBACK на каждое | ✅ |
| 2 | Ровно один раз *клиент↔брокер* | 4 пакета | Понижается до QoS 1 ⚠️ (проверь для своей версии) |

QoS — **гоп-за-гопом**, а не end-to-end. QoS 2 от устройства до брокера ничего не говорит о том, сколько раз .NET-consumer запишет строку. Поэтому: QoS 1 + `msgId`/`seq` в payload + идемпотентная запись (урок 6). На ESP32 библиотека **PubSubClient публикует только QoS 0** — для QoS 1 нужен `esp-mqtt` (ESP-IDF, есть в arduino-esp32) или AsyncMqttClient ⚠️.

### Дизайн топиков

| Хорошо | Плохо |
|---|---|
| `t/{deviceId}/telemetry`, `t/{deviceId}/status`, `t/{deviceId}/cmd` | `sensors/livingroom/temperature` — место в топике меняется при переезде устройства |
| Короткие сегменты (каждый байт — в каждом пакете) | JSON-ключи по 30 символов |
| Один топик на тип данных + JSON/CBOR с несколькими полями | Топик на каждую метрику (×10 пакетов) |
| ACL: устройство пишет только в `t/{свой id}/#` | Общий логин `esp` на все устройства |

> В RabbitMQ MQTT-топик `t/esp32-01/telemetry` становится routing key `t.esp32-01.telemetry`; MQTT-wildcard `+`/`#` маппятся на `*`/`#`. Точка в MQTT-топике превратится в разделитель — не используйте её в id.

### Presence через LWT + retained

Устройство при подключении публикует `t/{id}/status = online` (retained), а LWT — `t/{id}/status = offline` (retained). Новый подписчик сразу знает статус всех устройств, а падение без DISCONNECT публикует `offline` брокером по истечении keep-alive.

### Телеметрия → бизнес-события

Сырой поток (раз в секунду × тысячи устройств) **не** надо тащить в Kafka «как есть» всем потребителям. Шаблон: ingest пишет в time-series (Postgres/TimescaleDB), а **значимые изменения** (`DeviceOverheated`, `DeviceWentOffline`, `BatteryLow`) публикуются как integration events через outbox. Это граница между «edge protocol» и «domain events». Альтернатива для высоких объёмов — мост MQTT → Kafka (Kafka Connect MQTT source, или брокер вроде EMQX/HiveMQ с Kafka-extension) ⚠️.

## Практика

Включение плагина и пользователь на устройство (вместо общего `esp`):

```bash
docker exec rabbitmq rabbitmq-plugins enable rabbitmq_mqtt
docker exec rabbitmq rabbitmqctl add_user esp32-01 '<strong-secret>'
docker exec rabbitmq rabbitmqctl set_permissions -p / esp32-01 '^(amq\.topic|mqtt-subscription-.*)$' '^(amq\.topic|mqtt-subscription-.*)$' '^(amq\.topic|mqtt-subscription-.*)$'
# topic-level ACL: писать и читать только свои ключи
docker exec rabbitmq rabbitmqctl set_topic_permissions -p / esp32-01 amq.topic '^t\.esp32-01\..*' '^t\.esp32-01\.cmd$'
```

ESP32 (arduino-esp32 3.x, `esp-mqtt` через `mqtt_client.h` — QoS 1, LWT) ⚠️ сверить с текущей версией:

```cpp
#include <mqtt_client.h>

static esp_mqtt_client_handle_t client;

void mqttStart() {
  esp_mqtt_client_config_t cfg = {};
  cfg.broker.address.uri = "mqtt://192.168.0.100:1883";      // TLS: mqtts:// + cert
  cfg.credentials.username = "esp32-01";
  cfg.credentials.authentication.password = MQTT_SECRET;
  cfg.credentials.client_id = "esp32-01";
  cfg.session.keepalive = 30;
  cfg.session.disable_clean_session = true;                   // persistent session
  cfg.session.last_will.topic = "t/esp32-01/status";
  cfg.session.last_will.msg = "offline";
  cfg.session.last_will.qos = 1;
  cfg.session.last_will.retain = 1;
  client = esp_mqtt_client_init(&cfg);
  esp_mqtt_client_start(client);
}

void publishTelemetry(float t, float h, uint32_t seq) {
  char buf[96];
  int n = snprintf(buf, sizeof buf, "{\"seq\":%lu,\"ts\":%lu,\"t\":%.2f,\"h\":%.1f}",
                   (unsigned long)seq, (unsigned long)nowEpoch(), t, h);
  // msg_id >= 0 → поставлено в очередь; при потере связи — ring buffer в RTC/LittleFS
  esp_mqtt_client_publish(client, "t/esp32-01/telemetry", buf, n, /*qos*/1, /*retain*/0);
}
```

Ingest на .NET (AMQP — как в базовой заметке) с идемпотентной записью по `(deviceId, seq)`:

```csharp
consumer.ReceivedAsync += async (_, ea) =>
{
    var deviceId = ea.RoutingKey.Split('.')[1];                 // t.{id}.telemetry
    var m = JsonSerializer.Deserialize<TelemetryDto>(ea.Body.Span)!;

    await using var scope = scopes.CreateAsyncScope();
    var db = scope.ServiceProvider.GetRequiredService<TelemetryDb>();
    await using var tx = await db.Database.BeginTransactionAsync();

    var rows = await db.Database.ExecuteSqlAsync($"""
        INSERT INTO readings (device_id, seq, measured_at, temp_c, humidity)
        VALUES ({deviceId}, {m.Seq}, {DateTimeOffset.FromUnixTimeSeconds(m.Ts)}, {m.T}, {m.H})
        ON CONFLICT (device_id, seq) DO NOTHING
        """);

    if (rows == 1 && m.T > 80 && await overheat.CrossedThresholdAsync(deviceId, m.T, db))
        db.Outbox.Add(OutboxMessage.From(new DeviceOverheatedV1(Guid.NewGuid(), DateTimeOffset.UtcNow, deviceId, m.T)));

    await db.SaveChangesAsync();
    await tx.CommitAsync();
    await channel.BasicAckAsync(ea.DeliveryTag, false);
};
```

Команда устройству из .NET — обычный AMQP publish в `amq.topic`, устройство получает её по MQTT:

```csharp
await channel.BasicPublishAsync("amq.topic", $"t.{deviceId}.cmd", mandatory: false,
    basicProperties: new BasicProperties { Expiration = "30000" },   // устаревшая команда не нужна
    body: JsonSerializer.SerializeToUtf8Bytes(new { cmd = "fan", on = true, cmdId = Guid.NewGuid() }));
```

Для .NET-клиентов, которым нужен именно MQTT (симулятор, шлюз) — **MQTTnet** (v5 изменил API фабрики ⚠️).

## Грабли

> [!warning] QoS 1 + без seq
> Устройство переотправило после потери PUBACK — в БД два одинаковых замера, графики «дёргаются». `seq` или `(deviceId, ts)` как ключ идемпотентности.

> [!warning] Retained-команда
> Команда `open-valve` с `retain=1` выполнится снова при каждом переподключении устройства. Команды — без retain, с TTL и `cmdId`.

> [!warning] Время на устройстве
> Без NTP `ts` = секунды с загрузки. Синхронизировать время до первой публикации или ставить время на ingest с пометкой.

> [!warning] Один логин на парк
> Скомпрометированное устройство может публиковать за всех и читать чужие команды. Учётка на устройство + topic permissions + TLS (в проде — mTLS / x509 через `ssl_cert_login`).

## 💡 Архитектор-угол

IoT-граница — это **анти-коррупционный слой**: устройства говорят на своём протоколе, со своими гарантиями и форматом, а домен получает чистые события. Решения, которые надо зафиксировать: брокер на краю (RabbitMQ MQTT хватит до десятков тысяч устройств; дальше — специализированные EMQX/HiveMQ или AWS IoT Core / Azure IoT Hub / Event Grid MQTT broker ⚠️), модель идентичности устройств (провижининг, ротация секретов), QoS и дедупликация, политика команд (TTL, подтверждения), объём сырых данных и что из них становится событиями. Это же — заготовка для `GROUND Robotic Complex` и ровера.

## Самопроверка

> [!question]- Даёт ли MQTT QoS 2 exactly-once до базы данных?
> Нет. QoS действует между клиентом и брокером. Дальше — AMQP-доставка и consumer со своими повторами; end-to-end нужна идемпотентная запись.

> [!question]- Как реализовать online/offline статус устройств?
> Retained `online` при подключении + LWT `offline` (retained) — брокер опубликует его при обрыве по keep-alive.

> [!question]- Почему команды устройству не стоит делать retained?
> Retained-сообщение доставляется при каждой новой подписке — команда выполнится повторно после каждого переподключения.

> [!question]- Зачем отделять сырую телеметрию от integration events?
> Объём и смысл разные: сырые данные нужны хранилищу и аналитике, домену нужны значимые изменения. Иначе каждый потребитель реализует пороги сам и тонет в трафике.

> [!question]- Во что превращается MQTT-топик `t/esp32-01/telemetry` в RabbitMQ?
> В сообщение в `amq.topic` с routing key `t.esp32-01.telemetry`.

## Задание

- [ ] Перевести устройство (или Devices.Sim) на схему топиков `t/{id}/…`, отдельную учётку и topic permissions.
- [ ] Реализовать LWT + retained presence и очередь `presence` → таблица `device_status`.
- [ ] QoS 1 + `seq` + `ON CONFLICT DO NOTHING`; выдернуть Wi-Fi на 2 минуты — проверить буферизацию на устройстве и отсутствие дублей.
- [ ] Порог перегрева → `DeviceOverheatedV1` через outbox в Kafka `devices.events`.
- [ ] Команда `fan on` из Devices.Api с TTL и подтверждением `t/{id}/cmd-ack`.
