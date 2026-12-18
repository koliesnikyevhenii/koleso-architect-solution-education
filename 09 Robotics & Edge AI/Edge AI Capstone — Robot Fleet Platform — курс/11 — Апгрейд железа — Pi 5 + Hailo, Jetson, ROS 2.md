[[10 — TinyML на ESP32-S3|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Threat model, observability и демо]]

# Урок 11 — Апгрейд железа: Pi 5 + Hailo / Jetson Orin Nano / ESP32-S3 и ROS 2 — гид по решению

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** два устройства на одном брокере — робот `esp32` (ESP32-WROOM-32 DevKit, MDD10A, MPU6050, HC-SR04 на SG90, автопилот урока 30) и камера `esp32cam` (ESP32-S3-CAM HW-679, GC2145, FPV урока 26); контракт `sensors/<device>/<metric>` + `commands/<device>/drive|mode` через `amq.topic`; камера доказала, что **новое устройство встаёт в систему без изменений бэкенда**. Плюс уже работающий **always-on домашний сервер** — Debian 13 (`koleso`, `192.168.0.Y`) с Docker Compose (RabbitMQ 4 + MQTT, Postgres 16, API, nginx-дашборд), Caddy и Portainer (`deploy/`). Бортового Linux-компьютера, ROS 2 и NPU нет.
> **Что строим в этом уроке:** решение (ADR-011) — не покупка. Pi 5 / Jetson в любом варианте подключаются **как ещё один device id** на тот же брокер; ROS 2 — внутри робота, мост мапит `/cmd_vel` ↔ `commands/<device>/drive` и топики ROS → `sensors/<device>/<metric>`. Домашний сервер рассматриваем как **fog-узел** — fallback-место для инференса (YOLO урока 5) без покупки бортового железа.
> **⏱️ Ориентир (rebase):** 5 ч (было 4 ч) — +1 ч на мост к реальному контракту и оценку сервера `koleso` как fog-узла.

> [!summary] Коротко
> Это **урок-решение**, а не урок-покупка. К этому моменту платформа работает на ESP32 + ноутбуке. Вопрос: какое бортовое железо даст роботу то, чего не хватает (автономность без сети, зрение на борту, ROS 2, навигация), и за какую цену в деньгах, ваттах и сложности интеграции с .NET. Raspberry Pi 2 (ARMv7, 32 бита, 1 ГБ, без Wi-Fi) — потолок для роли «.NET-шлюз serial→MQTT», но не для зрения и не для ROS 2. Кандидаты: **Pi 5 + Hailo AI HAT**, **Jetson Orin Nano Super**, **ещё одна ESP32-S3**. Итог урока — ADR-011 с выбором (включая честный вариант «пока ничего не покупать»).

> [!warning] Buy when you get here — re-check models/prices then
> Сейчас ничего из edge-AI железа не куплено, и это правильно: покупка — когда дойдёшь до этого урока (по roadmap ≈ 2029). Таблицы ниже — снимок на **2026-12-18**: AI HAT+ 2 стоил $130 на запуске и $200 по list price к середине 2026; Jetson Orin Nano Super подорожал с $249 до $399 в июле 2026; цены Pi 5 растут вместе с ценами на RAM. К моменту покупки появятся новые модели (Pi 6? новые Hailo/Jetson?) — **перепроверь линейки, цены, поддержку ROS 2 и ONNX Runtime перед заказом.**

## Цель

Понять, что именно ограничивает Pi 2, сравнить кандидатов по возможностям, цене, энергии и поддержке .NET, спроектировать место ROS 2 в архитектуре без поломки контракта платформы и написать ADR-011.

## Термины

- **NPU / AI-ускоритель** — специализированный чип для инференса (Hailo-8L/8/10H, тензорные ядра Jetson).
- **TOPS** — триллионы операций в секунду; сравнимы только при одинаковой точности (INT8 vs INT4) и с оговорками.
- **HEF** — формат скомпилированной модели Hailo (Dataflow Compiler, x86 Linux).
- **TensorRT** — движок инференса NVIDIA; в ONNX Runtime — TensorRT/CUDA execution provider.
- **ROS 2** — фреймворк роботехники: узлы, топики, сервисы, actions, DDS/Zenoh middleware; **Nav2** — навигация.
- **micro-ROS** — ROS 2 для микроконтроллеров (ESP32) через агент на компьютере.
- **Tier 1 platform** — платформа, официально поддерживаемая и тестируемая дистрибутивом ROS 2.
- **Bridge** — узел-переводчик между ROS 2 и MQTT/платформой.

## Теория

### Почему Pi 2 — потолок

| Ограничение Pi 2 Model B | Следствие |
|---|---|
| ARMv7 (32 бита), Cortex-A7 900 МГц | ROS 2: 32-битный ARM не Tier 1 (только сборка из исходников, Tier 3 ⚠️); многие пакеты и ML-wheels только arm64 |
| 1 ГБ RAM | YOLO + ONNX Runtime + ОС впритык; Nav2/SLAM — нет |
| Нет NPU/GPU для ML | YOLO-nano — секунды на кадр ⚠️ — бесполезно для реакции |
| Нет Wi-Fi/BT | нужен донгл или роутер на борту ([[UGV Rover — выставочный прототип v0.5]]) |
| USB 2.0 общая шина с Ethernet | камера + сеть делят полосу |

Что Pi 2 **может** и что используется как fallback: .NET 8+ worker под `linux-arm` (serial ↔ MQTT шлюз, как в [[GROUND Robotic Complex]]), аппаратный H.264 с Pi Camera для видео оператору.

### Третий уровень, который уже есть: fog-узел `koleso`

Между «на борту» и «в облаке» у этого проекта уже стоит **домашний сервер** — Debian 13, всегда включён, Docker, в одной LAN с роботом. Это классический **fog**: задержка — одна Wi-Fi-пересылка, данные не уходят из дома, ничего покупать не надо.

| | Борт (Pi 5 / Jetson) | Fog (`koleso`, уже есть) | Облако (Anthropic API) |
|---|---|---|---|
| Работает без Wi-Fi | ✅ | ❌ (нужна LAN) | ❌ |
| Работает без интернета | ✅ | ✅ | ❌ |
| YOLO на CPU | только с NPU/GPU нормально | ✅ ONNX Runtime CPU ⚠️ к/с зависят от CPU сервера — замерь | — |
| Стоимость сейчас | $300–500 | $0 | за токены |
| Как подключается | новый device id на брокере | ещё один контейнер в `deploy/compose.yaml` (`robot-vision`), сеть compose, без новых портов наружу | `IChatClient` (урок 6) |

Вывод для дерева решения: если требование «работа **без сети**» не появилось, fog-узел закрывает урок 5 (YOLO) и урок 6 (подготовка кадров для Claude) — и честный ADR-011 = «отложить покупку, инференс на `koleso`». Узкое место фога — не сервер, а **GC2145**: ≈10 к/с на QVGA и программный JPEG на камере, поэтому серверу всё равно разумнее брать одиночные снимки `/jpg`, а не поток.

### Кандидаты

| | **ESP32-S3** (ещё одна плата) | **Pi 5 + Hailo AI HAT** | **Jetson Orin Nano Super** |
|---|---|---|---|
| Что даёт | TinyML, камера, второй микроконтроллер (камера и модель раздельно) | бортовой Linux arm64 + NPU: YOLO 30+ к/с, ROS 2, Nav2; с AI HAT+ 2 — малые LLM/VLM на борту | бортовой Linux + CUDA GPU: YOLO/сегментация, Isaac ROS, VSLAM, VLM покрупнее |
| Ускоритель | векторные инструкции S3 | AI HAT+ (Hailo-8L 13 / Hailo-8 26 TOPS INT8 ⚠️) или **AI HAT+ 2** (Hailo-10H, **40 TOPS INT4**, 8 ГБ своей RAM) | до 67 TOPS (sparse INT8 ⚠️), 8 ГБ общей памяти |
| Цена (2026-12) | $12–18 | Pi 5 8 ГБ ≈ $100–150 ⚠️ + HAT $70–110 ⚠️ / HAT+ 2 $200 + БП/кулер/камера ≈ $300–400 | $399 + NVMe/камера ≈ $450–500 |
| Энергия | < 1 Вт | ≈ 5–12 Вт Pi 5 + несколько Вт HAT ⚠️ (БП 27 Вт) | 7–25 Вт режимы ⚠️ |
| ОС | — | Raspberry Pi OS / Ubuntu arm64 | JetPack 6.x (Ubuntu 22.04) ⚠️ |
| ROS 2 | micro-ROS клиент | ✅ Ubuntu arm64 — Tier 1 (Lyrical на 26.04 / Jazzy на 24.04) | ✅ Jazzy/Isaac ROS (Isaac ROS ориентирован на Jazzy) ⚠️ |
| **.NET** | нет (.NET nanoFramework поддерживает ESP32-S3 — для любопытства ⚠️) | ✅ .NET 8–10 arm64; ONNX Runtime CPU из NuGet работает; **HailoRT — C/C++/Python, официального .NET нет** → P/Invoke или Python-sidecar | ✅ .NET arm64; **GPU-инференс из .NET** — ONNX Runtime с CUDA/TensorRT EP нужно собирать под Jetson ⚠️ → чаще Python/C++ sidecar |
| Сложность | низкая | средняя (компиляция моделей в HEF) | средняя–высокая (JetPack, CUDA, TensorRT) |
| Нужен для уроков | 10 (если хочешь камеру и TinyML раздельно) | 5 и 10 «на борту», будущий автономный режим, ROS 2/Nav2 | то же + тяжёлое зрение/VLM на борту |

### Дерево решения

```mermaid
flowchart TD
    Q1{Нужна работа<br/>БЕЗ сети?} -- нет --> N[Ничего не покупать:<br/>ESP32 + fog-сервер koleso справляются]
    Q1 -- да --> Q2{Что на борту?}
    Q2 -- только рефлексы/<br/>«есть человек» --> S3[ESP32-S3: TinyML]
    Q2 -- YOLO 20+ к/с,<br/>ROS 2, Nav2 --> Q3{Нужны CUDA,<br/>Isaac ROS, VSLAM, VLM 3B+?}
    Q3 -- нет --> PI[Pi 5 + AI HAT+<br/>или AI HAT+ 2 для LLM]
    Q3 -- да --> JN[Jetson Orin Nano Super]
    PI & JN --> BR[ROS 2 внутри робота,<br/>MQTT-мост к платформе]
```

### Где ROS 2 в архитектуре

Главное решение: **ROS 2 — внутренняя шина робота, а не платформы**. Платформа продолжает говорить MQTT-контрактом из уроков 2 и 4; на борту работает узел-мост.

```mermaid
flowchart LR
    subgraph Robot[Робот v1]
      ESP[ESP32<br/>моторы, E-Stop<br/>micro-ROS или serial] --> R2[ROS 2 graph<br/>Nav2, камера, детектор]
      R2 --> BRG[fleet_bridge node<br/>ROS ↔ MQTT]
    end
    BRG -- fleet/r1/telemetry, cmd --> MQ[(RabbitMQ MQTT)]
    MQ --> P[.NET платформа<br/>без изменений]
```

В ArduinoEducation этот мост говорит **текущим** контрактом репо (а `fleet/<id>/…` урока 2 — целевой дизайн, если ты его уже ввёл):

| ROS 2 (внутри робота) | MQTT (контракт репо) | Направление |
|---|---|---|
| `/cmd_vel` (`geometry_msgs/Twist`) | `commands/<device>/drive` = `forward`/`back`/`left`/`right`/`stop` | платформа → робот; мост переводит слово в Twist с ограниченной скоростью, без новых команд Twist **сам** публикует ноль (deadman, как failsafe 700 мс у ESP32) |
| режим Nav2 / автономия | `commands/<device>/mode` = `auto`/`manual` | платформа → робот; второй routing key, как в уроке 29 — allowlist `/drive` не расширяем |
| `/imu` → pitch/roll/yaw | `sensors/<device>/pitch|roll|yaw` (голое число) | робот → платформа, 5 Гц |
| `/range` (sonar) | `sensors/<device>/distance` (`-1` = нет эха, не «далеко») | робот → платформа |
| `/battery` | `sensors/<device>/battery` | робот → платформа (метрики пока нет у `esp32` — появится в уроке 2) |

Device id нового робота — например `pi5`: `TelemetryConsumer` начнёт писать его строки сразу, `/api/telemetry/devices` его покажет, а `RobotEndpoints` (`POST /api/robot/pi5/drive`) уже маршрутизирует по `{device}` — **в бэкенде ноль изменений**. Изменится только дашборд: сейчас он захардкожен на `esp32`/`esp32cam` → выбор устройства (урок 9).

Почему так: ROS 2 и DDS плохо выходят за пределы локальной сети и не дружат с NAT/облаком; .NET не имеет first-class клиентской библиотеки ROS 2 (есть community `ros2_dotnet` ⚠️, `rosbridge_suite` с WebSocket/JSON, Zenoh). Мост с тем же контрактом = ADR-002 и ADR-006 не меняются, симулятор и сервер продолжают работать. Безопасность (ADR-001) остаётся на ESP32: Nav2 *просит* скорость, ESP32 решает.

## Практика (до покупки — fallback на имеющемся)

### 1. ROS 2 в Docker на ноутбуке

```bash
# Lyrical (LTS с 2026-05, Ubuntu 26.04) или Jazzy (Ubuntu 24.04) — ⚠️ проверь теги образов
docker run -it --rm --net=host ros:lyrical-ros-base
# внутри контейнера:
ros2 run demo_nodes_cpp talker
```

### 2. Мост ROS 2 → MQTT (Python-узел, контракт платформы)

```python
# fleet_bridge/bridge.py — rclpy + paho-mqtt
import json, rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from sensor_msgs.msg import BatteryState
import paho.mqtt.client as mqtt

class FleetBridge(Node):
    def __init__(self):
        super().__init__('fleet_bridge')
        self.robot_id = self.declare_parameter('robot_id', 'r2').value
        self.seq = 0
        self.mq = mqtt.Client(client_id=self.robot_id)
        self.mq.will_set(f'fleet/{self.robot_id}/status', 'offline', qos=1, retain=True)
        self.mq.connect('localhost', 1883); self.mq.loop_start()
        self.mq.publish(f'fleet/{self.robot_id}/status', 'online', qos=1, retain=True)
        self.create_subscription(BatteryState, '/battery', self.on_battery, 10)
        self.cmd_pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.mq.subscribe(f'fleet/{self.robot_id}/cmd', qos=1)
        self.mq.on_message = self.on_cmd

    def on_battery(self, msg):
        self.seq += 1
        self.mq.publish(f'fleet/{self.robot_id}/telemetry', json.dumps(
            {'v': 1, 'robotId': self.robot_id, 'seq': self.seq, 'batteryV': msg.voltage}))

    def on_cmd(self, _c, _u, m):
        cmd = json.loads(m.payload)
        # та же валидация, что в прошивке урока 4: deadline, seq, лимиты; ack в fleet/{id}/cmd/ack
        if cmd.get('type') == 'drive':
            t = Twist(); t.linear.x = max(-0.3, min(0.3, cmd['l'] / 100 * 0.3))
            self.cmd_pub.publish(t)   # deadman: ESP32/контроллер базы стопорит без новых cmd_vel

rclpy.init(); rclpy.spin(FleetBridge())
```

Запусти в контейнере вместе с `turtlesim` или Gazebo-симуляцией — и в Control Center появится робот `r2`, о котором платформа не знает ничего, кроме контракта. Это и есть проверка эволюционности архитектуры.

#### 2b. Тот же мост на контракте ArduinoEducation (делаем это)

Код выше — целевой дизайн с JSON-контрактом `fleet/…`. Для текущего репо достаточно заменить топики и формат:

```python
# fleet_bridge/bridge_ae.py — ArduinoEducation-контракт: одно число на топик, слова-команды
DEVICE = 'turtle'                     # новый device id; robot 'esp32' и 'esp32cam' не трогаем
SPEED = {'forward': (0.3, 0.0), 'back': (-0.3, 0.0), 'left': (0.0, 1.0),
         'right': (0.0, -1.0), 'stop': (0.0, 0.0)}

class AeBridge(Node):
    def __init__(self):
        super().__init__('ae_bridge')
        self.mq = mqtt.Client(client_id=f'{DEVICE}-bridge')
        self.mq.username_pw_set(os.environ['MQTT_USER'], os.environ['MQTT_PASS'])  # device-пользователь брокера, не guest
        self.mq.connect(os.environ.get('MQTT_HOST', '192.168.0.Y'), 1883); self.mq.loop_start()
        self.mq.subscribe(f'commands/{DEVICE}/drive', qos=1)                      # как robot: QoS 1 на команды
        self.mq.on_message = self.on_cmd
        self.cmd_pub = self.create_publisher(Twist, '/turtle1/cmd_vel', 10)
        self.create_subscription(Pose, '/turtle1/pose', self.on_pose, 10)
        self.last_cmd, self.current = 0.0, 'stop'
        self.create_timer(0.1, self.tick)                                          # 10 Гц: повтор + deadman

    def on_cmd(self, _c, _u, m):
        word = m.payload.decode().strip().lower()
        if word in SPEED: self.current, self.last_cmd = word, time.monotonic()    # allowlist как в RobotEndpoints

    def tick(self):
        if time.monotonic() - self.last_cmd > 0.7: self.current = 'stop'           # failsafe 700 мс, как в lesson 30
        lin, ang = SPEED[self.current]; t = Twist(); t.linear.x, t.angular.z = lin, ang
        self.cmd_pub.publish(t)

    def on_pose(self, p):                                                          # yaw в градусах, как у esp32
        self.mq.publish(f'sensors/{DEVICE}/yaw', f'{math.degrees(p.theta):.1f}')
```

Проверка: дашборд/Swagger `POST /api/robot/turtle/drive {"command":"forward"}` → черепаха едет, отпустил кнопку (keepalive 300 мс прекратился) → через 700 мс стоит; `GET /api/telemetry/latest?device=turtle` отдаёт `yaw`. Ни одной правки в .NET.

> [!warning] Не публикуй yaw черепахи с частотой `/pose`
> turtlesim шлёт pose ~60 Гц — это ×12 к роботу и без ретеншна прямиком в Postgres сервера. Троттлинг до 5 Гц в мосте.

### 3. Pi 2 как .NET-шлюз

```bash
dotnet publish src/Fleet.SerialGateway -c Release -r linux-arm --self-contained -p:PublishSingleFile=true
scp -r bin/Release/net9.0/linux-arm/publish pi@pi2:/opt/fleet-gateway   # ⚠️ TFM под свою версию
```

Шлюз читает протокол `MOVE,60,60` / `BATTERY,7.62` из [[GROUND Robotic Complex]] по USB-UART и говорит с платформой MQTT-контрактом. Это готовый fallback-«бортовой компьютер». (В репо API на .NET 8 → после урока 1 на .NET 10; TFM шлюза бери тот же — `net10.0`, `-r linux-arm`. Pi 2 без Wi-Fi — кабель до роутера или донгл.)

### 3b. Fog-инференс на `koleso` (fallback без покупки)

Не новое железо, а ещё один сервис в существующем `deploy/compose.yaml`:

```yaml
# deploy/compose.yaml — фрагмент (целевое имя сервиса; сверить с текущим файлом)
  vision:
    build: { context: ., dockerfile: vision/Dockerfile }   # .NET 10 worker: ONNX Runtime CPU + YOLO из урока 5
    restart: unless-stopped
    environment:
      RabbitMq__Host: rabbitmq
      RabbitMq__User: ${RABBITMQ_ADMIN_USER}                 # из серверного ~/robot/.env, не из репо
      RabbitMq__Password: ${RABBITMQ_ADMIN_PASS}
      Camera__Url: ${CAM_URL}                                # сейчас http://192.168.0.X — нужен DHCP-резерв
    deploy: { resources: { limits: { cpus: "2", memory: 2g } } }   # не задушить RabbitMQ/Postgres
    # портов наружу НЕТ: только внутренняя сеть compose (как Postgres и AMQP)
```

Замерь: мс на кадр YOLO-nano на CPU сервера, загрузку CPU при 1 кадре / 2 с, влияние на p95 ingest. Эти цифры — главный аргумент ADR-011 «покупать или нет».

### 4. Если решил покупать — план первой недели

| Pi 5 + Hailo | Jetson Orin Nano Super |
|---|---|
| Raspberry Pi OS / Ubuntu arm64, `hailo-all`, rpicam + пример детекции Hailo ⚠️ | JetPack 6.x, режим Super (MAXN), `jtop` |
| YOLO → HEF (Dataflow Compiler или готовый HEF из Model Zoo) | YOLO → TensorRT engine (`trtexec`) |
| .NET worker ↔ Python-sidecar детектора по gRPC/Unix socket | то же; или ORT с TensorRT EP, если соберёшь |
| ROS 2 + мост из п. 2 на борту | ROS 2 Jazzy + Isaac ROS (если нужен VSLAM) |
| Замер: к/с, Вт (INA219), задержка до события | то же |

## Грабли

> [!warning] Сравнивать TOPS напрямую
> 40 TOPS INT4 у Hailo-10H и 67 TOPS sparse INT8 у Jetson — разные единицы. Сравнивай к/с на **своей** модели при **своём** разрешении и ватты.

> [!warning] «.NET везде»
> HailoRT и TensorRT — экосистемы C++/Python. Попытка затащить всё в .NET съест недели. Архитектурно нормально: .NET — оркестрация и интеграция, инференс — sidecar с чётким контрактом.

> [!warning] ROS 2 наружу
> Публиковать DDS-топики в облако/через интернет — путь к проблемам с безопасностью и NAT. Наружу — только мост с аутентификацией и тем же контрактом.

> [!warning] Питание бортового компьютера от моторной батареи без DC-DC
> Просадки при старте моторов перезагружают Pi/Jetson. Отдельный стабилизированный DC-DC с запасом по току ([[UGV Rover — выставочный прототип v0.5]], раздел «Электрика»).

> [!warning] Потерять безопасность при переходе на ROS 2
> Nav2 публикует `cmd_vel` — это не повод убрать deadman и E-Stop с ESP32. Низкий уровень остаётся последним рубежом.

> [!warning] Fog-сервер — общий для всех сайтов
> На `koleso` уже живут RabbitMQ, Postgres, API, Caddy (общий edge для всех сайтов) и Portainer. Тяжёлый инференс без лимитов CPU/памяти уронит **ingest** (и чужие сайты за Caddy). Лимиты в compose, отдельный контейнер, и метрика задержки ingest до/после — обязательны.

> [!warning] Новый борт-компьютер под `guest`
> `guest` в RabbitMQ работает только с localhost; брокер на сервере принимает устройства под отдельным device-пользователем. Pi 5/Jetson/мост получают **своего** пользователя с правами только на свои топики (урок 12), а не пароль `esp` из `secrets.h`.

## 💡 Архитектор-угол

Это тренировка самого частого архитектурного решения — **build vs buy vs wait** — с явными критериями: какое требование не выполняется сейчас (автономность без сети?), сколько стоит его выполнение (деньги, ватты, недели интеграции), какой риск устаревания (железо меняется каждые 1–2 года). Честный ADR может закончиться «Решение: отложить до появления требования X» — и это сильный ответ. Второй урок — **стабильный контракт на границе**: смена бортового железа и появление ROS 2 не тронули платформу. В этом репо это уже доказано дважды — камера урока 26 и замена TB6612 → MDD10A в уроке 30 прошли без единой правки бэкенда и дашборда. Третий — **edge / fog / cloud как три уровня, а не два**: архитектор, который сразу видит существующий fog-узел, экономит заказчику железо.

## Самопроверка

> [!question]- Почему Pi 2 не подходит для ROS 2 и бортового зрения?
> 32-битный ARMv7 не является Tier 1 платформой ROS 2, 1 ГБ RAM, нет ускорителя — YOLO работает секунды на кадр; многие ML-пакеты только для arm64.

> [!question]- Как .NET-платформа работает с Hailo или TensorRT, если у них нет официального .NET API?
> Через sidecar-процесс (Python/C++) с узким контрактом (gRPC/Unix socket/MQTT) или P/Invoke к C API; .NET остаётся оркестратором.

> [!question]- Почему ROS 2 живёт внутри робота, а наружу идёт MQTT?
> DDS рассчитан на локальную сеть, плохо проходит NAT и сложно защищается; MQTT-контракт уже есть, и мост сохраняет совместимость платформы и симулятора.

> [!question]- Когда AI HAT+ 2 оправдан по сравнению с обычным AI HAT+?
> Когда нужна генеративная модель на борту (малые LLM/VLM) без сети — у Hailo-10H своя RAM 8 ГБ; для одной детекции YOLO достаточно Hailo-8L/8.

> [!question]- Какой ответ ADR допустим, если требования к автономности нет?
> «Не покупать сейчас» с условием пересмотра (появление требования работы без сети или зрения на борту).

> [!question]- Что нужно изменить в бэкенде ArduinoEducation, чтобы в систему вошёл робот на Pi 5 + ROS 2?
> Ничего: мост публикует `sensors/<newId>/<metric>` и слушает `commands/<newId>/drive|mode`; `TelemetryConsumer` разбирает device из routing key, `RobotEndpoints` маршрутизирует по `{device}`. Меняется дашборд (выбор устройства) и брокер (отдельный пользователь и ACL для нового устройства).

> [!question]- Чем fog-узел отличается от бортового компьютера с точки зрения safety?
> Fog недоступен при потере Wi-Fi, поэтому на нём можно держать только то, без чего робот безопасно стоит (детекция, описание сцены), но не рефлексы — они остаются на ESP32/борту.

## Задание

- [ ] ROS 2 в Docker + мост на **контракте репо** (`bridge_ae.py`): `POST /api/robot/turtle/drive` двигает turtlesim, deadman 700 мс работает, `yaw` виден в `/api/telemetry/latest?device=turtle` — без правок .NET.
- [ ] *(целевой дизайн)* Тот же мост на JSON-контракте `fleet/…`, если он введён в уроке 2; робот `r2` виден в дашборде / Control Center.
- [ ] Отдельный пользователь брокера для моста с правами только на `sensors/turtle/#` и `commands/turtle/#` (подготовка к уроку 12).
- [ ] (Fallback) Pi 2 как `Fleet.SerialGateway` (.NET 10, `linux-arm`) с протоколом из GROUND.
- [ ] Fog-замер на `koleso`: YOLO из урока 5 в контейнере с лимитами CPU/памяти, мс/кадр и влияние на ingest.
- [ ] Таблица требований: что из уроков 5, 10 нужно делать на борту / на fog / в облаке и почему.
- [ ] ADR-011 «Бортовой компьютер»: варианты из таблицы + «fog на `koleso`» + «отложить», критерии, цены **с датой проверки**.
- [ ] Если покупаешь — перепроверить модели/цены/ROS 2/ORT поддержку на дату покупки и обновить BOM в [[00 — Оглавление]].
