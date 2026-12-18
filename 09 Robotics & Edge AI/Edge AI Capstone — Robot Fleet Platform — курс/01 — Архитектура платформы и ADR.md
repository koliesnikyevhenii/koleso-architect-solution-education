[[00 — Оглавление|Оглавление]] · Следующий: [[02 — Телеметрия ESP32 → MQTT → RabbitMQ]]

# Урок 1 — Архитектура платформы и ADR

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** работающая система уроков 19–30 — `TelemetryApi` (.NET 8, минимальный API в корне, неймспейсы `TelemetryApi.Api/Data/Domain/Messaging/Realtime`), `TelemetryConsumer`, `RobotCommandPublisher`, `RobotEndpoints`, `TelemetryEndpoints`, `TelemetryHub`, React-дашборд, `simulator/`, `firmware/` (envs `robot`, `camera`), `deploy/` (Compose + Caddy + Portainer на Debian-сервере). Архитектура описана в README (mermaid) и CLAUDE.md (hard constraints), но **ADR и `/docs` нет** (CLAUDE.md: «`/docs` (to be created)»).
> **Что строим в этом уроке:** не «рисуем с нуля», а **архитектурный аудит as-is → to-be**: C4 Context/Container по реальному коду, quality-attribute сценарии с замерами на настоящем роботе, ADR-000…006 — часть **задним числом** (решения уже приняты в коде: 202, второй routing key, persist-then-broadcast, голые числа в payload) со статусом *Accepted (retroactive)* и честными «Последствиями (факт)», часть — *Proposed* на курс. Плюс технический шаг: **апгрейд .NET 8 → .NET 10** (API + simulator) и решение о структуре решения (плоский корень vs `.slnx` + `src/`).
> **⏱️ Ориентир (rebase):** 6 ч (было 4 ч) — +1 ч аудит as-is, +1 ч апгрейд .NET 10.

> [!summary] Коротко
> До первой строчки кода архитектор отвечает на три вопроса: **где граница доверия**, **где живёт безопасность движения** и **какой канал для чего**. В нашей платформе ответ такой: безопасность движения — **только на роботе** (ESP32 + аппаратный E-Stop), сервер и AI лишь *просят*; телеметрия — поток событий at-least-once через MQTT/RabbitMQ; команды — отдельный канал с ack и сроком жизни; AI-агент — внешний «пользователь» с урезанными правами. Всё это фиксируется в C4-диаграммах и 5–6 ADR.

## Цель

Нарисовать C4 Context и Container для Robot Fleet Platform, выписать quality attributes и написать первые ADR, на которые будут ссылаться все следующие уроки.

## Термины

- **C4 model** — 4 уровня диаграмм: Context → Container → Component → Code. Для портфолио достаточно первых двух + один Component.
- **ADR (Architecture Decision Record)** — короткий документ «контекст → решение → последствия → альтернативы».
- **Quality attribute scenario** — измеримое требование: «при потере Wi-Fi робот останавливается ≤ 300 мс».
- **Safety vs Security** — safety: система не навредит (физически); security: злоумышленник не заставит её навредить. В робототехнике они переплетаются.
- **Edge / Fog / Cloud** — вычисления на устройстве / на локальном шлюзе / в датацентре.
- **Control plane / Data plane** — управление (команды, конфиги) / поток данных (телеметрия, видео).
- **Digital twin (light)** — серверная модель последнего известного состояния робота.

## Теория

### Контекст: кто и что вокруг платформы

```mermaid
flowchart TB
    OP[👤 Оператор<br/>React Control Center]
    AGT[🤖 Claude-агент<br/>Fleet.Agent]
    subgraph P[Robot Fleet Platform]
      direction TB
      CORE[.NET сервисы + брокер + БД]
    end
    ROB[🚗 Роботы<br/>ESP32, ESP32-S3-CAM, симулятор]
    ANT[(Anthropic API<br/>Claude vision/agent)]
    OP -- наблюдает, утверждает, E-Stop --> P
    AGT -- MCP tools --> P
    P -- команды MQTT --> ROB
    ROB -- телеметрия, кадры --> P
    P -- описание сцены --> ANT
    AGT -- reasoning --> ANT
```

### Контейнеры

| Контейнер | Технология | Ответственность | Канал |
|---|---|---|---|
| Robot firmware | ESP32 DevKit + MDD10A, PlatformIO | моторы, E-Stop, watchdog (700 мс), tilt-guard, автопилот, телеметрия | MQTT 3.1.1 (PubSubClient) |
| Cam firmware | ESP32-S3-CAM (GC2145, программный JPEG) | MJPEG `:81/stream`, `/stats`, FPV-пульт (+ `/jpg` по запросу — урок 5) | HTTP (pull), MQTT |
| RabbitMQ | 4.x + `rabbitmq_mqtt` | приём MQTT, маршрутизация, очереди | MQTT ↔ AMQP 0-9-1 |
| Fleet.Ingestion | .NET Worker | телеметрия → БД, inbox-дедупликация | AMQP |
| Fleet.Api | ASP.NET Core | команды, outbox, REST, SignalR | HTTP, WebSocket, AMQP |
| Fleet.Vision | .NET + ONNX Runtime + `IChatClient` | детекция, описание сцены | HTTP |
| Fleet.Mcp | .NET MCP SDK | инструменты для агента | Streamable HTTP |
| Fleet.Agent | .NET + Claude | планирование миссий | MCP client |
| PostgreSQL + TimescaleDB | | состояние, история, аудит | SQL |
| Control Center | React 18 + Vite + TS (Nuxt — опц.) | UI оператора | HTTP + SignalR |

### Quality attributes (заполняем сценариями)

| Атрибут | Сценарий | Где решается |
|---|---|---|
| **Safety** | Потеря связи > 300 мс → плавный стоп; E-Stop → моторы 0 за ≤ 50 мс без участия софта сервера | Робот (урок 4) |
| **Reliability** | Перезапуск Ingestion не теряет и не дублирует телеметрию | Брокер + inbox (урок 3) |
| **Latency** | Команда «stop» от UI до мотора p95 ≤ 500 мс в локальной сети | MQTT QoS 1, короткий путь |
| **Security** | Робот принимает команды только с подписанного/авторизованного канала; агент не может вызвать `drive` без утверждения | ACL брокера, HITL (уроки 7, 8, 12) |
| **Observability** | Для любой команды видно: кто, когда, ack, результат | Аудит + OTel (урок 12) |
| **Cost** | Claude vision не чаще 1 кадра / 10 с на робота | Fleet.Vision rate limit (урок 6) |
| **Evolvability** | Замена ESP32 на Pi 5/ROS 2 не меняет контракт платформы | Контракт MQTT, мост (урок 11) |

### Ключевая идея: слои безопасности

```mermaid
flowchart LR
    A[AI-агент] -->|просит| B[Fleet.Api<br/>политики, HITL, лимиты]
    B -->|команда с TTL| C[Брокер<br/>ACL]
    C --> D[ESP32 firmware<br/>валидация, watchdog,<br/>лимит скорости]
    D --> E[Аппаратный E-Stop<br/>разрыв питания моторов]
```

Каждый следующий слой **не доверяет** предыдущему. Если отказали все программные — остаётся грибок, разрывающий VM драйвера. Это то же правило, что в [[UGV Rover — выставочный прототип v0.5]] (арбитраж команд с приоритетом E-Stop) и в [[GROUND Robotic Complex]] (ESP32 = failsafe).

## Практика

### Шаг 0. Аудит as-is (по коду, не по памяти)

Пройди репо и заполни таблицу «что есть → где в коде → какой quality attribute это обслуживает → чего не хватает». Минимум:

| Решение в коде | Где | Атрибут | Дыра (→ урок) |
|---|---|---|---|
| Failsafe 700 мс без команд → стоп (только в manual) | `firmware/src/robot/lesson30_autopilot_mdd10.cpp` (`FAILSAFE_MS`) | Safety | нет id/TTL команды, нет аппаратного E-Stop (→ 4) |
| Tilt-guard 45°/35° с фильтром \|a\| ≈ 1 g и 300 мс | там же | Safety | — |
| Manual ack после записи, nack без requeue | `TelemetryConsumer.cs` | Reliability | nack без DLX = **тихая потеря** при падении БД (→ 3, 12) |
| Broadcast после commit, ошибка broadcast не валит сообщение | `TelemetryConsumer.cs` | Consistency UI ↔ БД | `Clients.All`, нет групп/resync (→ 9) |
| `202 Accepted` на команды, устройство — авторитет | `RobotEndpoints.cs` | Correctness | нет ack от устройства (→ 4) |
| Второй routing key `commands.<device>.mode` | `RobotCommandPublisher.cs` | Evolvability | — (образец для ADR) |
| Payload — голое число, одна строка на метрику | `SensorReading.cs` | Simplicity | нет seq/bootId/версии (→ 2) |
| Нет retention, ~20 строк/с | CLAUDE.md, `deploy/` | Cost | → 3 |
| CORS только `localhost:5173` + `AllowCredentials()`; на сервере same-origin через nginx | `Program.cs`, `dashboard/nginx.conf` | Security | нет auth на `/api/robot/*` — любой в LAN может рулить (→ 4, 12) |
| MQTT 1883 без TLS, отдельный device-user, admin-user у API | `deploy/` | Security | ACL по топикам (→ 12) |

### Шаг 1. Апгрейд .NET 8 → .NET 10

```xml
<!-- TelemetryApi.csproj и simulator/TelemetrySimulator.csproj -->
<TargetFramework>net10.0</TargetFramework>
<!-- EF Core / Npgsql / EFCore.NamingConventions → 10.0.* ; RabbitMQ.Client 7.* остаётся;
     Swashbuckle → встроенный Microsoft.AspNetCore.OpenApi (+ Scalar/Swagger UI) — ⚠️ сверь версии на nuget.org -->
```

- `Dockerfile`: базовые образы `mcr.microsoft.com/dotnet/sdk:10.0` / `aspnet:10.0` (⚠️ проверь теги); пересобрать и прогнать `deploy/deploy.sh` на сервер.
- Проверка: `dotnet build`, `dotnet run`, симулятор → строки в БД → дашборд двигается; миграции применились; на сервере `robot.home` жив.
- ADR-000 «Целевая платформа .NET 10 (LTS)»: контекст (8 — LTS до ноября 2026, т.е. уже вне поддержки ⚠️ сверь даты), решение, последствия.

### Шаг 2. Решение о структуре

Сейчас API плоский в корне, а `simulator/`, `dashboard/`, `firmware/` исключены через `<Compile Remove>` (CLAUDE.md: «NEVER add another .cs project … without a matching `<Compile Remove>`»). В курсе добавятся `vision/`, `mcp/`, `agent/`, возможно `apphost/`. Два варианта для ADR-012 «Структура решения» (номер 007 занят E-Stop в уроке 4, 008–011 — уроки 6–11):

| Вариант | + | − |
|---|---|---|
| Оставить плоский корень, каждый новый проект — `<Compile Remove>` | ноль переездов, README и deploy не трогаем | csproj обрастает исключениями, легко забыть |
| Переезд в `src/TelemetryApi/` + `TelemetryApi.slnx` со всеми проектами | стандартная структура, общий `Directory.Build.props` | правка Dockerfile, deploy, README; один большой PR |

Рекомендация: переезд **одним PR в начале курса** (дешевле, чем жить с исключениями 12 уроков), отдельной веткой, с проверкой деплоя.

### Целевой дизайн: структура репозитория и Aspire AppHost

> [!note] Ниже — исходный дизайн «с нуля». В rebase-варианте Aspire AppHost — **опционально для dev-цикла** (рядом с существующим `docker-compose.yml`), а прод остаётся на `deploy/compose.yaml`. Имена проектов `Fleet.*` соответствуют папкам `vision/`, `mcp/`, `agent/` в репо.

```csharp
// src/Fleet.AppHost/Program.cs (.NET Aspire 9+ — проверь имена пакетов Aspire.Hosting.* ⚠️)
var builder = DistributedApplication.CreateBuilder(args);

var rabbit = builder.AddRabbitMQ("rabbit")
    .WithManagementPlugin()
    .WithEnvironment("RABBITMQ_PLUGINS", "rabbitmq_management rabbitmq_mqtt") // ⚠️ проще — свой образ с enabled_plugins
    .WithEndpoint(port: 1883, targetPort: 1883, name: "mqtt");

var pg = builder.AddPostgres("pg")
    .WithImage("timescale/timescaledb", "latest-pg17") // ⚠️ проверь тег
    .AddDatabase("fleet");

var api = builder.AddProject<Projects.Fleet_Api>("api")
    .WithReference(rabbit).WithReference(pg).WaitFor(rabbit).WaitFor(pg);

builder.AddProject<Projects.Fleet_Ingestion>("ingestion")
    .WithReference(rabbit).WithReference(pg).WaitFor(rabbit);

builder.AddProject<Projects.Fleet_Vision>("vision").WithReference(api);
builder.AddProject<Projects.Fleet_Mcp>("mcp").WithReference(api);

builder.Build().Run();
```

### Общий контракт

> [!important] Реальный контракт уже есть — не ломать
> Прошивки и камера говорят `sensors/<device>/<metric>` (голое число), `commands/<device>/drive` и `commands/<device>/mode`; в RabbitMQ это `amq.topic` с ключами `sensors.#` (очередь `telemetry.ingest`) и `commands.<device>.*`. Код ниже — **целевой** контракт `fleet/<id>/…`. В rebase-варианте он вводится не заменой, а **рядом**: `Contracts` получает оба набора, новый JSON-конверт публикуется как `sensors/<device>/telemetry` (v1), а старые топики живут, пока все прошивки не перешли (урок 2, ADR-002). Device id остаются `esp32`, `esp32cam`, `sim1`, `sim2`….

```csharp
// Contracts/Topics.cs — существующий контракт (as-is), его используют прошивки уроков 19–30
public static class LegacyTopics
{
    public static string Metric(string device, string metric) => $"sensors/{device}/{metric}";
    public static string Drive(string device) => $"commands/{device}/drive";   // forward|back|left|right|stop
    public static string Mode(string device)  => $"commands/{device}/mode";    // auto|manual
    public const string Exchange = "amq.topic";
    public const string IngestQueue = "telemetry.ingest";
    public const string IngestBinding = "sensors.#";
}
```

```csharp
// src/Fleet.Contracts/Topics.cs
public static class Topics
{
    // MQTT-топики (робот видит их так). В RabbitMQ '/' превращается в '.' в routing key.
    public static string Telemetry(string robotId) => $"fleet/{robotId}/telemetry";
    public static string Status(string robotId)    => $"fleet/{robotId}/status";   // LWT: online/offline
    public static string Command(string robotId)   => $"fleet/{robotId}/cmd";
    public static string CommandAck(string robotId)=> $"fleet/{robotId}/cmd/ack";
    public const string TelemetryBinding = "fleet.*.telemetry";
    public const string AckBinding       = "fleet.*.cmd.ack";
}

public sealed record TelemetryV1(
    string RobotId, long BootId, long Seq, DateTimeOffset Ts, long UptimeMs, double BatteryV,
    double Pitch, double Roll, int SpeedL, int SpeedR, int DistanceCm,
    string Mode, bool EStop);
```

### Шаблон ADR

```markdown
# ADR-001: Безопасность движения реализуется на роботе, а не на сервере
Статус: Accepted · Дата: 2027-01-xx
## Контекст
Сеть (Wi-Fi) ненадёжна; сервер и AI могут ошибаться или быть скомпрометированы.
## Решение
ESP32 сам останавливает моторы при: E-Stop, отсутствии валидной команды > 300 мс,
крене > 25°, препятствии < 20 см по ходу. Сервер не может это отключить.
## Последствия
+ Безопасно при любом отказе облака. − Логика дублируется (сервер тоже проверяет);
  изменения лимитов требуют прошивки (OTA — позже).
## Альтернативы
Проверки только на сервере — отвергнуто: потеря связи = неуправляемый робот.
```

Остальные ADR урока: **002** MQTT + RabbitMQ (а не HTTP-polling / не Kafka), **003** PostgreSQL + TimescaleDB (а не InfluxDB), **004** инференс YOLO на сервере (а не на ESP32-CAM), **005** агент работает через MCP с HITL для опасных tools, **006** симулятор как второй робот.

**ADR задним числом (решения уже в коде ArduinoEducation)** — пиши их со статусом *Accepted (retroactive)*, датой коммита и разделом «Последствия (факт)»:

| ADR | Решение | Доказательство | Что показал опыт |
|---|---|---|---|
| R-01 | `202 Accepted` для команд, робот — авторитет, UI следует телеметрии | `RobotEndpoints.cs` | tilt-guard реально отклоняет команды; UI не врёт |
| R-02 | Автопилот — второй routing key `mode`, а не расширенный allowlist `drive` | `RobotCommandPublisher.cs`, коммит `d1ec163` | FPV-страница камеры (урок 26) осталась без изменений |
| R-03 | Persist → ack → broadcast | `TelemetryConsumer.cs` | ошибка SignalR не теряет данные; но nack без DLX теряет при сбое БД |
| R-04 | Голое число на топик, без JSON | `SensorReading.cs`, README «Deliberate shortcuts» | просто для прошивки; нет seq/версии → урок 2 |
| R-05 | Камера — отдельная плата, общается только через брокер | `lesson26_fpv_robot.cpp` | ноль изменений бэкенда при добавлении камеры |
| R-06 | Same-origin через nginx на сервере, CORS только для dev | `deploy/`, `dashboard/nginx.conf` | CORS не расширяли |
| R-07 | Shared Caddy edge proxy для нескольких сайтов на сервере | `deploy/edge`, коммит `65bcc4a` | новый сайт = один файл в `sites/` |

ADR-001 (безопасность на роботе) в rebase-варианте — тоже частично *retroactive*: failsafe 700 мс и tilt-guard уже есть, а E-Stop, TTL и порог 300 мс — *Proposed* (урок 4). Обрати внимание: в ADR-001 выше стоят 300 мс и 25°, а в прошивке 700 мс и 45°/35° — расхождение фиксируй явно и обоснуй (700 мс — keepalive браузера 300 мс × 2 + запас; 45° — моторы дают ложные срабатывания).

## Грабли

> [!warning] Рисовать «всё в одном» квадрате
> Диаграмма, где ESP32, RabbitMQ и «AI» — квадратики без подписей протоколов, ничего не объясняет. На каждой стрелке: протокол, направление, синхронно/асинхронно, QoS.

> [!warning] Безопасность «потом»
> Если E-Stop и watchdog не заложены в ADR-001 на первом уроке, к уроку 8 агент будет «рулить» роботом, у которого нет deadman-таймера. Робот на столе с вывешенными колёсами — до урока 4 включительно.

> [!warning] Kafka «потому что модно»
> 2–5 роботов по 5 Гц = десятки сообщений в секунду. Kafka здесь — операционная нагрузка без пользы; RabbitMQ уже умеет MQTT. Зафиксируй это в ADR-002 с цифрами (см. [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA-курс]]).

> [!warning] ADR задним числом
> ADR, написанный после реализации, превращается в оправдание. Пиши его до кода, а после — дописывай «Последствия (факт)».

## 💡 Архитектор-угол

На собеседовании на Solution Architect этот проект продаёт не робот, а **рассуждение о границах доверия**: «AI-агент — недоверенный клиент; безопасность — на самом нижнем уровне; каждый уровень валидирует». Ровно этот же паттерн применим к любому агенту, который трогает прод (деплой, платежи, CMS): *агент просит → политика решает → исполнитель валидирует → есть физический/ручной kill switch*. Используй курс как кейс для [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]] — оцени нагрузку back-of-envelope (роботы × Гц × размер сообщения × дни хранения).

## Самопроверка

> [!question]- Почему безопасность движения нельзя держать на сервере?
> Потому что потеря связи — штатная ситуация. Если стоп зависит от сервера, то в момент обрыва Wi-Fi робот продолжит последнюю команду. Сервер может лишь дополнительно запрещать.

> [!question]- Чем control plane отличается от data plane в этом проекте?
> Data plane — телеметрия и кадры: большой поток, допустимы потери отдельных точек, at-least-once. Control plane — команды: малый поток, каждая команда с id, TTL и ack, потеря недопустима, повтор — только идемпотентный.

> [!question]- Зачем симулятор как второй робот?
> Флот из одного робота не проверяет маршрутизацию, группы SignalR, параллельные команды и агента, выбирающего исполнителя. Симулятор дешёв, детерминирован и годится для интеграционных тестов в CI.

> [!question]- Какие quality attributes противоречат друг другу?
> Latency vs security (TLS и авторизация на ESP32 добавляют задержку и память), cost vs observability (Claude vision на каждый кадр), safety vs availability (watchdog останавливает робота при плохом Wi-Fi). Компромисс фиксируется в ADR.

> [!question]- Что должно быть на стрелке C4 Container диаграммы?
> Назначение («publishes telemetry»), протокол/формат (MQTT 3.1.1, JSON), направление и характер (async, QoS 0/1).

## Задание

- [ ] Ветка `feature/capstone-01` в ArduinoEducation; создать `docs/` (её ждёт CLAUDE.md репо) — `docs/as-is-audit.md` по таблице из Шага 0.
- [ ] Апгрейд API и `simulator/` на **.NET 10**, Dockerfile, проверка локально и `deploy/deploy.sh` на сервер (`robot.home` жив, телеметрия идёт).
- [ ] ADR-012: плоский корень vs `.slnx` + `src/`; если переезд — сделать его этим же PR.
- [ ] `docs/c4-context.md` и `docs/c4-container.md` (mermaid или Structurizr DSL) — **as-is** (реальные контейнеры: ESP32 DevKit, ESP32-S3-CAM, RabbitMQ, TelemetryApi, PostgreSQL, React/nginx, Caddy, Portainer) и **to-be** (+ Vision, MCP, Agent).
- [ ] `docs/quality-attributes.md` — таблица сценариев (минимум 7), для Safety/Latency — **замер на настоящем роботе** (время от отпускания кнопки до стопа; от `stop` в UI до мотора).
- [ ] ADR R-01…R-07 (*Accepted, retroactive*) + ADR-000 (.NET 10) + ADR-001…006 (Proposed; ADR-001 — Accepted с пометкой о расхождении 300/700 мс).
- [ ] *(опц.)* Aspire AppHost в `apphost/` для dev-цикла рядом с `docker-compose.yml`.
- [ ] Back-of-envelope: объём телеметрии за 30 дней для 5 роботов × 5 Гц × 200 байт — и **факт**: сейчас ~20 строк/с без retention → сколько строк/ГБ за 30 дней в `sensor_readings` на сервере.
