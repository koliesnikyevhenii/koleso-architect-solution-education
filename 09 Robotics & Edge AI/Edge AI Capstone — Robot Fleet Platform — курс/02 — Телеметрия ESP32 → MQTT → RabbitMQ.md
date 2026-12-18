[[01 — Архитектура платформы и ADR|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — .NET ingestion — outbox, idempotency, TimescaleDB]]

# Урок 2 — Телеметрия ESP32 → MQTT → RabbitMQ

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** канал ESP32 → MQTT → RabbitMQ работает с урока 19 (`esp32-lessons/src/lessons-advance/lesson19_mqtt_telemetry.cpp`) и сейчас живёт в `firmware/src/robot/lesson30_autopilot_mdd10.cpp`: `CLIENT_ID "esp32-lesson30"`, топики `sensors/esp32/{pitch,roll,yaw}` 5 Гц, `guard`/`mode`/`bearing` по изменению, `distance` 5 Гц (`-1` = нет эха), подписки `commands/esp32/{drive,mode}` с QoS 1. Камера (`firmware/src/camera/lesson26_fpv_robot.cpp`) шлёт `sensors/esp32cam/{fps,rssi}`. Брокер — `rabbitmq:4-management` с `rabbitmq/enabled_plugins = [rabbitmq_management,rabbitmq_mqtt]` (`docker-compose.yml`, `deploy/compose.yaml`), обменник `amq.topic`, durable classic-очередь `telemetry.ingest` с binding `sensors.#` (`RabbitMqOptions.cs`, `TelemetryConsumer.cs`). Обе платы ходят одним MQTT-пользователем `esp` (`firmware/include/secrets.example.h`). Симулятор `simulator/Program.cs` (MQTTnet 4.3) публикует тот же контракт `sensors/<device>/<metric>`.
> **Чего нет:** LWT/статуса online/offline, `seq`/`bootId`, батареи (`batteryV`), скорости моторов, E-Stop-сенса, версионированного конверта, per-device пользователей и topic permissions, DLX/лимита очереди, AsyncAPI-описания.
> **Что строим в этом уроке:** не «новая прошивка с нуля», а **эволюция контракта**: (1) review текущего канала и ADR-002 «MQTT + RabbitMQ» задним числом с фактами; (2) LWT `sensors/esp32/online` (retained 0/1 — совместимо с парсером «голое число»); (3) **конверт v1** `sensors/<device>/telemetry` (JSON с `v`, `bootId`, `seq`) *рядом* с голыми числами — dual-publish, миграция без поломки дашборда; (4) батарея через делитель на GPIO 34 (или INA219 на той же I2C-шине 32/17); (5) hardening брокера: отдельные пользователи на плату, topic permissions, DLX, `x-max-length`; (6) симулятор как второй робот `sim1` на новом контракте.
> **⏱️ Ориентир (rebase):** 5 ч (было 5 ч) — базовый канал уже есть, время уходит на миграцию контракта, безопасность брокера и AsyncAPI.

> [!summary] Коротко
> ESP32 публикует JSON-телеметрию в MQTT-топик `fleet/r1/telemetry` с номером последовательности `seq`, а статус online/offline — через **Last Will (LWT)** в retained-топик `fleet/r1/status`. RabbitMQ с плагином `rabbitmq_mqtt` принимает это как MQTT-брокер и кладёт в обменник `amq.topic` с routing key `fleet.r1.telemetry` — дальше .NET читает обычным AMQP. Главное на микроконтроллере: **неблокирующий цикл**, реконнект с backoff и честный `seq`, по которому сервер обнаружит пропуски и дубли.

## Цель

Сделать прошивку `robot-esp32`, которая с частотой 5 Гц шлёт телеметрию (батарея, IMU, скорость моторов, дистанция, режим, E-Stop) и корректно переживает потерю Wi-Fi/брокера; настроить RabbitMQ так, чтобы телеметрия попадала в durable-очередь.

## Термины

- **MQTT QoS 0 / 1 / 2** — at-most-once / at-least-once / exactly-once (между клиентом и брокером, не end-to-end!).
- **Retained message** — брокер хранит последнее сообщение топика и отдаёт новому подписчику.
- **LWT (Last Will and Testament)** — сообщение, которое брокер опубликует от имени клиента при его «смерти» (keep-alive истёк).
- **Keep-alive** — интервал пингов; при 1.5 × keep-alive без связи брокер считает клиента мёртвым.
- **Clean session** — начинать ли сессию с нуля (без сохранённых подписок/очереди).
- **`amq.topic`** — обменник, в который RabbitMQ MQTT-плагин публикует по умолчанию; `/` в топике → `.` в routing key.
- **Sequence number (`seq`)** — монотонный счётчик сообщений от устройства; основа дедупликации и обнаружения пропусков.

## Теория

### Путь сообщения

```mermaid
sequenceDiagram
    participant E as ESP32 (PubSubClient)
    participant M as RabbitMQ MQTT plugin
    participant X as amq.topic
    participant Q as q.telemetry.ingest (quorum)
    participant W as Fleet.Ingestion
    E->>M: CONNECT (clientId=r1, will=fleet/r1/status "offline", retain)
    E->>M: PUBLISH fleet/r1/status "online" retain
    loop 5 Гц
      E->>M: PUBLISH fleet/r1/telemetry {seq, ...} QoS0
      M->>X: routing key fleet.r1.telemetry
      X->>Q: binding fleet.*.telemetry
      Q->>W: deliver (manual ack)
    end
    Note over E,M: Wi-Fi пропал → keep-alive истёк
    M->>X: will: fleet.r1.status "offline"
```

### Выбор QoS для телеметрии

| Поток | QoS | Почему |
|---|---|---|
| Телеметрия 5 Гц | **0** | Потеря одной точки не важна, следующая через 200 мс; PubSubClient и не умеет публиковать с QoS 1 |
| Статус (LWT) | 1 + retain | UI должен знать актуальный online/offline сразу при подписке |
| Команды (урок 4) | 1, **без retain** | Команда не должна теряться и не должна «воскресать» при переподключении |
| Ack команд | 0/1 | Сервер ждёт ack с таймаутом; потеря ack → повтор запроса статуса |

### Что публиковать

Не «всё подряд», а то, что нужно трём потребителям: оператору (батарея, режим, E-Stop), агенту (где робот, свободен ли он) и аналитике (история). Схема — версионируемая: поле `v` или топик `.../telemetry/v1`. Размер — до ~256 байт: буфер PubSubClient по умолчанию 256, его увеличивают `setBufferSize`.

### Почему именно RabbitMQ с MQTT-плагином

Робот говорит лёгким MQTT (TCP, пара КБ RAM), сервер — богатым AMQP (quorum queues, DLX, prefetch, manual ack). Один брокер, два протокола, и не нужен отдельный Mosquitto + мост. Подробнее — [[RabbitMQ — basic]] и урок «RabbitMQ глубже» в [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA-курсе]].

## Практика

### Распиновка (по `firmware/include/pins.h` — источник правды)

> [!important] Пины исправлены 2026-12-18
> Раньше здесь была выдуманная разводка (TB6612 на 25/26/27 и 33/14/12, I2C на 21/22). На реальном роботе 21/22 — RGB из базовых уроков, а I2C переназначен. Ниже — значения из `pins.h` репо ArduinoEducation.

| Сигнал | GPIO | Комментарий |
|---|---|---|
| Cytron MDD10A DIR1 / PWM1 (левый) | 13 / 25 | текущий драйвер (урок 30), PWM 20 кГц, LEDC-канал 8 |
| Cytron MDD10A DIR2 / PWM2 (правый) | 26 / 33 | LEDC-канал 9 |
| *TB6612FNG (исторически, уроки 21–29)* | *AIN1 13, AIN2 14, PWMA 25 · BIN1 26, BIN2 27, PWMB 33* | STBY → 3V3 |
| I2C SDA / SCL | **32 / 17** | MPU6050 (0x68); INA219 (0x40) — на ту же шину |
| HC-SR04 TRIG / ECHO | 12 / 14 | ⚠️ GPIO 12 — strapping-пин (напряжение flash); ECHO через делитель 1к/2к; открытый вопрос: `distance = -1` на каждом сэмпле после перепрошивки 2026-12-12 |
| SG90 | 19 | питание 5 В от MP1584EN |
| Батарея (делитель) | **34** (ADC1) | на роботе свободен (POT был только в базовых уроках); 35 (LDR) — запасной |
| E-Stop (NC-контакт, сенс) | **4** | `INPUT_PULLUP`; разомкнут → HIGH → стоп. GPIO 4 в `pins.h` — `BUTTON` базовых уроков, на роботе кнопки нет; это **новый** пин, впиши `PIN_ESTOP 4` в `pins.h` и проверь, что не конфликтует |

Моторов в README **два** (DC с редуктором). Если шасси 4WD — по 2 мотора в параллель на канал MDD10A.

> [!tip] Fallback без INA219 / MPU6050
> Напряжение батареи — делитель 100k/47k на **GPIO 34** (ADC1, работает с Wi-Fi) и `analogReadMilliVolts()`; pitch/roll — MPU6050 уже стоит (SDA 32 / SCL 17), для `sim1` — значения из симулятора. Контракт телеметрии от этого не меняется — датчик докупается позже без правки сервера.

### Практика в репо ArduinoEducation (основной путь)

> [!example] Шаги — эволюция, а не переписывание
> 1. **Review (30 мин).** Пройди путь `sensors/esp32/pitch` → `amq.topic` (`sensors.esp32.pitch`) → `telemetry.ingest` → `TelemetryConsumer.ParseReading` (`TelemetryConsumer.cs`). Запиши в `docs/review-telemetry.md` 5 фактов: QoS публикации (0 — ограничение PubSubClient), keep-alive (PubSubClient по умолчанию 15 с), нет LWT, один пользователь `esp` на обе платы, очередь classic durable без DLX. Это вход для ADR-002.
> 2. **ADR-002 «MQTT + RabbitMQ, а не HTTP/Kafka»** — уже принятое решение, пиши как *Accepted (ретро)* с цифрами: ~20 строк/с при работающем роботе (CLAUDE.md репо), 2 устройства, 1 брокер.
> 3. **LWT без ломки парсера.** В `reconnect()` прошивки (`lesson30_autopilot_mdd10.cpp`): `mqtt.connect(CLIENT_ID, MQTT_USER, MQTT_PASS, "sensors/esp32/online", 1, true, "0")`, после успеха — `publish("sensors/esp32/online", "1", true)`. Payload — голое число, поэтому `TelemetryConsumer` сохранит его как метрику `online` без изменений кода. То же для камеры (`sensors/esp32cam/online`).
> 4. **Конверт v1 рядом со старым контрактом (dual-publish).** Новый топик `sensors/<device>/telemetry` с JSON `{v:1, bootId, seq, uptimeMs, batteryV, pitch, roll, yaw, distanceCm, mode, guard}` раз в 200 мс; голые числа продолжают идти, дашборд не трогаем. ⚠️ Текущий парсер сделает `double.Parse` по JSON и nack'нет сообщение (без requeue — по правилу репо), поэтому **до** включения dual-publish в уроке 3 добавь ветку `metric == "telemetry"` → JSON-парсер. Порядок выката: сервер понимает v1 → прошивка шлёт v1 → через N недель решение (ADR) выключать ли голые числа.
> 5. **Батарея.** Делитель на GPIO 34 → `batteryV` в конверте и голым числом `sensors/esp32/battery` (тогда сразу появится в БД и на графике). INA219 — позже, на шине SDA 32 / SCL 17.
> 6. **Hardening брокера** (на сервере `koleso`, `deploy/`): отдельные пользователи `esp32` и `esp32cam` вместо общего `esp`, `set_topic_permissions` (см. ниже — адаптировано под `sensors.`/`commands.`), секреты — только в `firmware/include/secrets.h` (git-ignored) и `~/robot/.env` на сервере.
> 7. **Симулятор = второй робот.** В `simulator/Program.cs` добавь `--device sim1` и режим `--envelope` (конверт v1 + LWT через `WithWillTopic`). MQTTnet в репо 4.3 — API билдера отличается от 5.x ниже; апгрейд — вместе с апгрейдом на .NET 10 в уроке 1.
> 8. **AsyncAPI** `docs/asyncapi.yaml` — описывает *реальные* топики репо (`sensors/*`, `commands/*`), а не `fleet/*`.

> [!note] Код ниже (`fleet/r1/...`, ArduinoJson, `Fleet.*`) — целевой дизайн / референс
> Он показывает «чистый» контракт с нуля. В репо мы идём к нему эволюционно: топики остаются `sensors/<device>/…` и `commands/<device>/…`, обменник `amq.topic`, очередь `telemetry.ingest`. Если решишь переименовать в `fleet/*` — это breaking change контракта (прошивка + парсер + дашборд + CLAUDE.md репо), только через ADR и dual-publish.

### platformio.ini

```ini
[env:robot]
platform = espressif32
board = esp32dev
framework = arduino
monitor_speed = 115200
lib_deps =
  knolleary/PubSubClient@^2.8
  bblanchon/ArduinoJson@^7
  adafruit/Adafruit INA219@^1.2
  electroniccats/MPU6050@^1.3
build_flags = -DROBOT_ID=\"r1\" -DMQTT_HOST=\"192.168.1.50\"
; в репо вместо build_flags — firmware/include/secrets.h (MQTT_BROKER_IP = 192.168.0.Y, сервер koleso)
```

### Прошивка: неблокирующая телеметрия

```cpp
#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Adafruit_INA219.h>
#include "secrets.h"   // WIFI_SSID, WIFI_PASS, MQTT_USER, MQTT_PASS — не в git

WiFiClient net;
PubSubClient mqtt(net);
Adafruit_INA219 ina;

static uint32_t seq = 0;
static uint32_t lastPub = 0, lastTry = 0, backoffMs = 500;
const char* TOPIC_TELE   = "fleet/" ROBOT_ID "/telemetry";
const char* TOPIC_STATUS = "fleet/" ROBOT_ID "/status";

bool mqttConnect() {
  // will: topic, QoS 1, retain, "offline"
  bool ok = mqtt.connect(ROBOT_ID, MQTT_USER, MQTT_PASS,
                         TOPIC_STATUS, 1, true, "offline");
  if (ok) mqtt.publish(TOPIC_STATUS, "online", true);
  return ok;
}

void ensureConnected() {
  if (WiFi.status() != WL_CONNECTED || mqtt.connected()) return;
  uint32_t now = millis();
  if (now - lastTry < backoffMs) return;          // не блокируем loop()
  lastTry = now;
  if (mqttConnect()) backoffMs = 500;
  else backoffMs = min<uint32_t>(backoffMs * 2, 10000) + random(0, 250); // backoff + jitter
}

void publishTelemetry() {
  JsonDocument doc;
  doc["v"] = 1;
  doc["robotId"] = ROBOT_ID;
  doc["bootId"] = bootId;                 // esp_random() в setup()
  doc["seq"] = ++seq;
  doc["ts"] = isoNow();                   // NTP: configTime(0, 0, "pool.ntp.org") в setup()
  doc["uptimeMs"] = millis();
  doc["batteryV"] = ina.getBusVoltage_V();
  doc["pitch"] = imuPitch();   // из Этапа 3 (MPU6050 + комплементарный фильтр)
  doc["roll"]  = imuRoll();
  doc["speedL"] = currentSpeedL; doc["speedR"] = currentSpeedR;
  doc["distanceCm"] = lastDistanceCm;  // сонар из Этапа 7
  doc["mode"] = modeName();
  doc["estop"] = digitalRead(PIN_ESTOP) == HIGH;
  char buf[256];
  size_t n = serializeJson(doc, buf);
  mqtt.publish(TOPIC_TELE, (const uint8_t*)buf, n, false);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_ESTOP, INPUT_PULLUP);
  Wire.begin(32, 17);           // MPU_SDA / MPU_SCL из pins.h (не 21/22 — там RGB)
  ina.begin();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, 1883);
  mqtt.setKeepAlive(5);         // брокер объявит offline через ~7.5 с
  mqtt.setBufferSize(512);
}

void loop() {
  ensureConnected();
  mqtt.loop();
  safetyTick();                 // урок 4: watchdog, E-Stop — работает и без сети!
  if (mqtt.connected() && millis() - lastPub >= 200) { lastPub = millis(); publishTelemetry(); }
}
```

> [!note] `seq` после перезагрузки
> После reset `seq` начинается с 1. Сервер различает «перезагрузку» и «дубль» по паре (`bootId`, `seq`) — добавь `bootId = esp_random()` при старте. Это аналог epoch в распределённых системах.

### RabbitMQ: включить MQTT и создать очередь

```bash
rabbitmq-plugins enable rabbitmq_mqtt
# ⚠️ регэкспы прав для MQTT-плагина (имена очередей mqtt-subscription-*) сверь с rabbitmq.com/docs/mqtt для своей версии
rabbitmqctl add_user r1 '<strong-password>'
rabbitmqctl set_permissions -p / r1 '^(mqtt-subscription-r1.*|amq.topic)$' '^amq.topic$' '^(mqtt-subscription-r1.*|amq.topic)$'
rabbitmqctl set_topic_permissions -p / r1 amq.topic '^fleet\.r1\..*' '^fleet\.r1\.cmd$'

# То же для реального контракта репо ArduinoEducation (пользователь на плату вместо общего `esp`):
rabbitmqctl add_user esp32 '<strong-password>'
rabbitmqctl set_topic_permissions -p / esp32 amq.topic '^sensors\.esp32\..*' '^commands\.esp32\..*'
rabbitmqctl add_user esp32cam '<strong-password>'
# камера публикует свои метрики И республикует D-pad в commands/esp32/drive (урок 26) — это надо разрешить явно:
rabbitmqctl set_topic_permissions -p / esp32cam amq.topic '^(sensors\.esp32cam\..*|commands\.esp32\.drive)$' '^sensors\.esp32\.guard$'
```

> [!warning] Камера — тоже «командир»
> FPV-страница камеры публикует в `commands/esp32/drive` (урок 26, без участия API). Значит, ACL брокера — единственное место, где этот второй источник команд вообще контролируется. Зафиксируй в threat model (урок 12): «у робота два источника команд: API и камера».

`set_topic_permissions` — ACL на уровне routing key: робот r1 может публиковать только в `fleet.r1.*` и читать только свои команды. Это первая строчка threat model из урока 12.

```csharp
// Fleet.Ingestion — декларация топологии (RabbitMQ.Client 7.x, async API)
await ch.QueueDeclareAsync("q.telemetry.ingest", durable: true, exclusive: false, autoDelete: false,
    arguments: new Dictionary<string, object?> {
        ["x-queue-type"] = "quorum",
        ["x-dead-letter-exchange"] = "dlx.telemetry",
        ["x-max-length"] = 500_000, ["x-overflow"] = "drop-head" }); // телеметрию лучше терять старую
await ch.QueueBindAsync("q.telemetry.ingest", "amq.topic", "fleet.*.telemetry");
await ch.QueueBindAsync("q.status", "amq.topic", "fleet.*.status");
```

> [!tip] Как это ложится на существующую очередь `telemetry.ingest`
> Аргументы очереди (`x-queue-type`, DLX, `x-max-length`) у существующей очереди поменять нельзя — `QueueDeclareAsync` с другими аргументами упадёт с `PRECONDITION_FAILED`. Варианты: (а) **policy** через `rabbitmqctl set_policy` (DLX, max-length, overflow применяются к уже существующей очереди без пересоздания); (б) новая quorum-очередь `telemetry.ingest.v2` + переключение consumer'а + удаление старой. Для домашнего сервера — (а); тип quorum — только через (б). Решение — в ADR.
>
> ```bash
> rabbitmqctl set_policy telemetry-limits '^telemetry\.ingest$' \
>   '{"dead-letter-exchange":"dlx.telemetry","max-length":500000,"overflow":"drop-head"}' --apply-to queues
> ```
> Это важно и для правила репо «nack без requeue»: сейчас такие сообщения просто исчезают, с DLX они оседают в `dlx.telemetry` и их можно разобрать.

### Симулятор второго робота

```csharp
// Fleet.RobotSim — MQTTnet 5.x ⚠️ проверь API билдера
var client = new MqttClientFactory().CreateMqttClient();
var opts = new MqttClientOptionsBuilder()
    .WithTcpServer("localhost", 1883).WithClientId("sim1").WithCredentials("sim1", pwd)
    .WithWillTopic("fleet/sim1/status").WithWillPayload("offline").WithWillRetain()
    .WithWillQualityOfServiceLevel(MqttQualityOfServiceLevel.AtLeastOnce).Build();
await client.ConnectAsync(opts);
long seq = 0, bootId = Random.Shared.NextInt64();
while (true) {
    var t = new TelemetryV1("sim1", bootId, ++seq, DateTimeOffset.UtcNow, Environment.TickCount64,
        BatteryV: 7.4 - seq * 1e-5, Pitch: 0, Roll: 0, SpeedL: 0, SpeedR: 0, DistanceCm: 120, Mode: "IDLE", EStop: false);
    await client.PublishStringAsync("fleet/sim1/telemetry", JsonSerializer.Serialize(t));
    await Task.Delay(200);
}
```

## Грабли

> [!warning] `delay()` в loop()
> `delay(1000)` после каждого publish — и keep-alive, и watchdog команд, и E-Stop-опрос замирают. Только `millis()`-таймеры. В .NET-терминах: не блокируй event loop.

> [!warning] Длинный реконнект блокирует безопасность
> `mqtt.connect()` при недоступном брокере может висеть секунды (TCP timeout). Безопасность (`safetyTick`) не должна зависеть от успеха сети; в тяжёлом случае — вынести сеть в отдельную FreeRTOS-задачу на core 0.

> [!warning] ADC2 и Wi-Fi
> Аналоговое чтение на пинах ADC2 не работает при включённом Wi-Fi — напряжение батареи читаем через INA219 (I2C) или ADC1 (32–39), см. [[ESP32 — детальный гайд основы]].

> [!warning] Retained телеметрия
> Если случайно ставить retain на телеметрию, новый подписчик получит «последнюю» точку суточной давности и UI покажет робота живым. Retain — только для status.

> [!warning] Один clientId на два устройства
> Брокер отключает старую сессию при подключении нового клиента с тем же clientId — два робота будут вечно выбивать друг друга. clientId = robotId, уникален.

## 💡 Архитектор-угол

Контракт телеметрии — это **публичный API** платформы. Версионируй его (`v`), документируй (AsyncAPI-спека — тот же OpenAPI, только для сообщений) и держи совместимость: прошивку на роботе обновить сложнее, чем сервер. Решение «QoS 0 + seq + серверная дедупликация» дешевле и честнее, чем «QoS 1 везде» — потому что QoS работает только на участке клиент↔брокер, а end-to-end гарантию всё равно даёт идемпотентный потребитель.

## Самопроверка

> [!question]- Почему QoS 1 на участке ESP32→брокер не даёт гарантии доставки в БД?
> QoS описывает только хоп клиент↔брокер. Дальше сообщение может потеряться/задублироваться между брокером и consumer'ом, consumer может упасть до коммита. End-to-end гарантия = at-least-once доставка + идемпотентный consumer.

> [!question]- Как сервер узнаёт, что робот офлайн, если тот просто потерял питание?
> Брокер не получает пингов 1.5 × keep-alive и публикует LWT `offline` (retain). Подписчики `fleet.*.status` получают событие.

> [!question]- Зачем `bootId` рядом с `seq`?
> `seq` сбрасывается при перезагрузке. Пара (bootId, seq) уникальна и позволяет отличить новые данные после reset от дубля.

> [!question]- Что делает `set_topic_permissions` и почему это важно?
> Ограничивает routing key, в который пользователь может писать/читать в topic-обменнике. Скомпрометированный робот r1 не сможет публиковать от имени r2 и не прочитает чужие команды.

> [!question]- Почему для очереди телеметрии `x-overflow = drop-head`?
> При долгом простое consumer'а ценнее свежие данные; старые выкидываются, а очередь не съедает память брокера.

## Задание

- [ ] Робот публикует телеметрию 5 Гц через MQTT → `amq.topic` → durable-очередь `telemetry.ingest` — уже есть: `firmware/src/robot/lesson30_autopilot_mdd10.cpp`, `RabbitMqOptions.cs`, `TelemetryConsumer.cs` (проверено на сервере 2026-12-12, CLAUDE.md репо).
- [ ] Симулятор публикует тот же контракт — `simulator/Program.cs` (`sensors/<device>/<metric>`).
- [ ] `docs/review-telemetry.md` + ADR-002 (Accepted, ретро) с фактами о текущем канале.
- [ ] LWT `sensors/esp32/online` и `sensors/esp32cam/online` (retained 0/1); выключить роутер на 30 с — `online` становится `0` → `1`, реконнект с backoff + jitter без блокировки `loop()` (failsafe 700 мс и tilt-guard продолжают работать).
- [ ] Конверт v1 `sensors/<device>/telemetry` (`v`, `bootId`, `seq`) в режиме dual-publish; голые числа и дашборд работают без изменений.
- [ ] `batteryV` с делителя на GPIO 34 (или INA219 на SDA 32 / SCL 17) — в конверте и как `sensors/esp32/battery`.
- [ ] Симулятор как `sim1` с LWT и конвертом; в очереди видны сообщения обоих.
- [ ] Пользователи `esp32` / `esp32cam` / `sim1` + topic permissions; доказать, что `sim1` не может публиковать в `sensors/esp32/*`, а камера может только в `commands/esp32/drive`.
- [ ] Policy DLX + `max-length` на `telemetry.ingest` (или quorum-очередь v2 через ADR).
- [ ] `docs/asyncapi.yaml` с реальными топиками `sensors/*`, `commands/*`, `…/online`, `…/telemetry` v1.
