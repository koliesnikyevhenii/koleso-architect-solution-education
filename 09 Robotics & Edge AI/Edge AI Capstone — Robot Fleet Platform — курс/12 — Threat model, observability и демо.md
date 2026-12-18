[[11 — Апгрейд железа — Pi 5 + Hailo, Jetson, ROS 2|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Практикум и итоговый тест]]

# Урок 12 — Threat model, observability и демо

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** **реально развёрнутый** стек на домашнем сервере `koleso` (Debian 13, `192.168.0.Y`, `deploy/compose.yaml`): RabbitMQ 4 + MQTT (порт 1883, plain), UI 15672 (и напрямую, и через Caddy `robot.rabbitmq`), Postgres 16 (только внутренняя сеть), API (.NET 8 → .NET 10 после урока 1), nginx-дашборд за Caddy (`robot.home`, plain HTTP, `auto_https off`), Portainer (`portainer.home`, монтирует docker socket = root). Пароли — в серверном `~/robot/.env` (генерируются при первом деплое), у брокера отдельный admin (его же использует API) и device-пользователь `esp` с правами `".*" ".*" ".*"` (`deploy/remote-up.sh`). Healthchecks есть у `rabbitmq` и `postgres`, у API — нет. Защиты на устройстве: failsafe 700 мс, tilt-guard, «нет эха» = опасность, автопилот отдаёт руль при касании человека. **Нет:** auth на `/api/robot/*` (любой в LAN может рулить), TLS, ACL по топикам, OTel, алертов, ретеншна телеметрии (~20 строк/с), DLX.
> **Что строим в этом уроке:** STRIDE и failure-mode-анализ **настоящего** стека (а не воображаемого), закрытие топ-угроз в порядке «дёшево и важно», OpenTelemetry через `RabbitMQ.Client` / ASP.NET Core / EF Core / SignalR, health checks, алерты, и демо, которое показывает инварианты на живом роботе. Portainer — инструмент эксплуатации, **не** observability.
> **⏱️ Ориентир (rebase):** 6 ч (было 4 ч) — угрозы и отказы теперь реальные, есть что чинить и что мерить на живом сервере.

> [!summary] Коротко
> Платформа, которая двигает железо и вызывает LLM, требует двух вещей до показа кому-либо: **модели угроз** (STRIDE по потокам данных + специфичные AI-угрозы: prompt injection через камеру, excessive agency агента) и **наблюдаемости**, которая отвечает на вопросы оператора и архитектора: «где застряла команда?», «насколько отстаёт телеметрия?», «сколько стоил агент сегодня?». Сквозной trace от кнопки Stop до ack робота, метрики Fleet и бюджет LLM — на одном дашборде Aspire / Grafana. Завершаем **демо-сценарием**, который показывает не «робот едет», а инварианты безопасности.

## Цель

Провести STRIDE по C4-диаграмме урока 1, закрыть топ-угрозы, настроить OpenTelemetry (трейсы, метрики, логи) через всю цепочку, подготовить сценарий 5-минутного демо.

## Термины

- **STRIDE** — Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of privilege.
- **Trust boundary** — граница, где меняется уровень доверия (Wi-Fi ↔ брокер, агент ↔ MCP, браузер ↔ API).
- **Trace context (`traceparent`)** — W3C-заголовок для связывания спанов между процессами.
- **RED / USE** — Rate-Errors-Duration для сервисов; Utilization-Saturation-Errors для ресурсов.
- **SLO** — целевой уровень (p95 «Stop → ack» ≤ 500 мс).
- **Excessive agency** — у агента больше полномочий/автономии, чем нужно (OWASP LLM Top 10).
- **Kill switch** — способ мгновенно отключить автоматику (агента, миссии) целиком.

## Теория

### Потоки и границы доверия

```mermaid
flowchart LR
    subgraph Untrusted[Недоверенная зона]
      W[Wi-Fi эфир]
      CAMV[Мир перед камерой]
      LLM[Вывод LLM]
    end
    R[Робот ESP32] -- MQTT --> W --> B[(RabbitMQ)]
    CAMV --> C[ESP32-S3-CAM] -- HTTP --> V[Fleet.Vision]
    B --> I[Ingestion] --> DB[(PostgreSQL)]
    A[Fleet.Api] --> B
    UI[Браузер оператора] -- HTTPS + OIDC --> A
    AG[Fleet.Agent] --> LLM
    AG -- MCP + токен agent --> M[Fleet.Mcp] --> A
```

### STRIDE: топ угроз и защиты

| # | Угроза | STRIDE | Где | Защита в проекте | Остаток риска |
|---|---|---|---|---|---|
| 1 | Чужое устройство публикует как r1 | S | MQTT | пользователь на робота, topic permissions (урок 2), TLS 8883 | секрет в flash — извлекаем физически |
| 2 | Подделка/повтор команды в эфире | T | MQTT cmd | TLS; `seq` + `deadline` на роботе (урок 4); опционально HMAC команды | при открытом 1883 в LAN — высокий |
| 3 | «Я не отправлял эту команду» | R | API | аудит команд: actor, source (ui/agent), план, утверждение | — |
| 4 | Утечка кадров с людьми | I | Vision, Anthropic | хранение N дней, доступ по роли, размытие лиц (опц.), DPA | кадры у провайдера LLM |
| 5 | Флуд телеметрией роняет брокер | D | RabbitMQ | `x-max-length`, лимиты соединений на пользователя, rate limit в прошивке | — |
| 6 | Агент получает права оператора | E | MCP | отдельная роль `agent`, HITL на сервере (уроки 7–8) | ошибка в политике |
| 7 | Prompt injection через табличку в кадре | T/E | Vision → Agent | текст из кадра = данные, план-утверждение, детерминированный исполнитель | агент может *предложить* плохой план |
| 8 | Снятие E-Stop удалённо | E | всё | reset только локально (ADR-007) | — |
| 9 | Утечка ключа Anthropic | I | серверы | Key Vault / Secrets Manager, не в прошивке и не во фронте, лимиты расходов в консоли | — |
| 10 | Rug pull описаний MCP-tools | T | MCP | свой сервер; для сторонних — пиннинг описаний | — |

Методика и шаблоны — [[Security Architecture — курс/02 — Threat Modeling и STRIDE|Threat Modeling и STRIDE]] в курсе Security Architecture.

> [!note] Таблица выше — целевая платформа. Ниже — то, что реально стоит на `koleso` сегодня

### STRIDE по реальному стеку ArduinoEducation (2026-12-18)

```mermaid
flowchart LR
    subgraph LAN[Домашняя LAN — сейчас «доверенная» по умолчанию]
      ESP[esp32 робот] -- MQTT 1883 plain, user esp --> MQ[(RabbitMQ 4)]
      CAM[esp32cam] -- MQTT 1883 plain --> MQ
      CAM -- MJPEG :81 plain, без auth --> BR[Браузер]
      BR -- HTTP robot.home --> CAD[Caddy :80] --> NG[nginx dashboard] -- /api /hub --> API[API .NET]
      BR -- HTTP robot.rabbitmq / :15672 --> MQ
      BR -- HTTP portainer.home --> PT[Portainer<br/>docker.sock = root]
    end
    API -- AMQP admin user --> MQ
    API --> PG[(Postgres 16<br/>без ретеншна)]
```

| # | Угроза (реальная) | STRIDE | Где | Что есть сейчас | Что делаем в уроке | Цена |
|---|---|---|---|---|---|---|
| R1 | Любой в LAN/гостевом Wi-Fi рулит роботом: `POST /api/robot/esp32/drive` без auth | S/E | API | allowlist команд, 202, failsafe на роботе | auth на `/api/robot/*` (минимум — общий ключ в заголовке из `.env` → потом OIDC, курс Security Architecture); rate limit (`AddRateLimiter`) | низкая |
| R2 | Любой, кто знает пароль `esp`, публикует **команды** в `commands/esp32/drive` напрямую, минуя API | S/T | брокер | device-пользователь с `".*" ".*" ".*"` | **topic permissions** RabbitMQ: `set_topic_permissions` на `amq.topic` — пользователь робота пишет только `^sensors\.esp32\..*`, читает `^commands\.esp32\..*`; камере — отдельный пользователь (ей нужен write в `commands.esp32.drive` — это осознанное исключение FPV, фиксируем в ADR) | низкая |
| R3 | Перехват/подмена MQTT в эфире (plain 1883), пароль `esp` открытым текстом | T/I | Wi-Fi | WPA2 домашней сети | TLS 8883 (свой CA) — раздел ниже; до этого — гостевой Wi-Fi изолирован | средняя (RAM, handshake) |
| R4 | Portainer = root на сервере через docker socket | E | сервер | LAN-only, пароль admin в `~/edge/portainer_admin_password` | оставить LAN-only, никогда не пробрасывать наружу, 2FA/сильный пароль; или остановить, когда не нужен | низкая |
| R5 | RabbitMQ UI на 15672 опубликован напрямую **и** через Caddy | I/E | брокер | admin-пароль из `.env` | убрать прямой `15672` из `ports`, оставить только `robot.rabbitmq` за Caddy (или закрыть совсем) | низкая |
| R6 | API ходит в брокер под **admin** | E | API | — | отдельный пользователь API: write `^commands\..*`, read `telemetry.ingest` (least privilege) | низкая |
| R7 | Камера `:81/stream` и FPV-страница без auth: видео дома доступно всем в LAN, FPV-страница тоже **рулит** | I/E | esp32cam | — | признать в ADR (ресурсы S3 ограничены) или Basic auth на странице камеры; камеру — в отдельный VLAN/SSID | средняя |
| R8 | Флуд `sensors/#` → `telemetry.ingest` растёт, Postgres без ретеншна заполняет диск | D | брокер, БД | `BasicQos(prefetch 50)` | `x-max-length` + `overflow=reject-publish` на очереди, ретеншн (партиции по дню / Timescale из урока 3), алерт на размер БД и очереди | низкая |
| R9 | Секреты: `guest/guest` в `appsettings.json` (dev), `secrets.h` в прошивке, `.env` на сервере, публичный GitHub | I | репо | `secrets.h` и `.env` git-ignored, user-secrets в dev | секрет-сканер в CI (gitleaks), чеклист перед push; «потерял `secrets.h`» уже случалось (CLAUDE.md) — бэкап вне репо | низкая |
| R10 | Нет аудита команд: «кто нажал forward в 23:14?» | R | API | лог `Robot command -> …` без актора | актор + источник (ui / gamepad / fpv / agent) в лог/таблицу аудита после R1 | низкая |
| R11 | plain HTTP дашборда: SignalR и команды в открытом виде в LAN | I/T | Caddy | `auto_https off` осознанно | Caddy `tls internal` (свой CA) для `robot.home` | низкая |

Порядок закрытия для этого стека: **R1 → R2 → R6 → R5 → R8**, потом TLS (R3, R11). Ни один из них не требует нового железа.

### Failure modes — что будет, когда сломается

| Отказ | Что происходит сейчас (по коду) | Видно ли это? | Что меняем |
|---|---|---|---|
| Wi-Fi робота пропал при движении | failsafe 700 мс → стоп (ручной режим); в автопилоте — свой цикл без команд, но `mqtt` отвалился → автопилот выходит (`mode` → 0) | дашборд: телеметрия `esp32` перестала приходить, но **явного «offline» нет** (нет LWT) | MQTT LWT `sensors/esp32/online` = `0` (retain) + `1` при коннекте; индикатор связи в UI |
| Брокер упал / перезапуск | робот: `reconnect()` в `loop()`; API: `RobotCommandPublisher` переподключается лениво; `TelemetryConsumer` **не** переподключается (соединение открывается один раз в `ExecuteAsync`) ⚠️ проверь | нет health check API | consumer с reconnect-циклом / `AutomaticRecoveryEnabled` (RabbitMQ.Client 7 ⚠️), health check «consumer подключён» |
| Postgres недоступен | `SaveChangesAsync` падает → `BasicNack(requeue: false)` → **сообщение выброшено, телеметрия потеряна** | только лог `Failed to process message` | **Архитектор-точка:** правило «nack без requeue против poison loop» верно для *плохого payload*, но превращает *отказ инфраструктуры* в потерю данных. Разделить: `FormatException` → DLX (`x-dead-letter-exchange` → `telemetry.dlq`), исключения БД → nack **с** requeue + backoff / пауза consumer, или DLX с TTL-ретраем. Плюс алерт на рост DLQ |
| SignalR-хаб / вкладка отвалились | запись и ack уже прошли, broadcast-ошибка логируется и **не** валит сообщение (persist-then-broadcast) | клиент переподключается сам (`withAutomaticReconnect()` в `useTelemetry.ts`, состояние `reconnecting` показывается); пропущенные точки не догружаются | догрузка через `GET /api/telemetry/latest` после reconnect (урок 9) |
| Камера brownout при старте моторов | перезагрузка S3, поток рвётся, `fps` пропадает | `sensors/esp32cam/fps` перестаёт приходить | конденсатор 470–1000 µF, отдельный MP1584EN; алерт «нет fps > 30 с» |
| Сонар даёт `-1` всегда (ECHO на GPIO14 подтверждён — ищи причину в делителе/питании/проводке) | автопилот считает «нет эха» опасностью и отказывается ехать (три слепых скана → manual) — **безопасный** отказ | `distance` = `-1` в БД, на графике разрыв | алерт «100% `-1` за 1 мин при `mode=1`» — отличает «сломан датчик» от «далеко» |
| IP камеры сменился (DHCP выдал другой адрес) | дашборд показывает пустой поток (`VITE_CAM_URL` зашит при сборке) | нет | DHCP-резерв, имя `cam.home` через Caddy/роутер DNS, `CAM_URL` в `.env` |
| Диск сервера заполнился (нет ретеншна) | Postgres встаёт, см. «Postgres недоступен» → потеря телеметрии | нет | ретеншн + алерт на свободное место |
| Docker-образы устарели | `remote-up.sh` никогда не тянет новые образы | нет | opt-in `pull` с пиннингом Postgres major (pending в CLAUDE.md репо) |

### TLS на ESP32 — цена

`WiFiClientSecure` + MQTT over TLS добавляет ~40–50 КБ RAM на сессию и секунду-другую на handshake ⚠️. Для ESP32-WROOM-32 это терпимо для одного соединения. Сертификат CA — в прошивке; для лабораторного стенда — свой CA (step-ca / mkcert) и RabbitMQ listener 8883.

### Observability: что именно меряем

| Вопрос | Сигнал | Инструмент |
|---|---|---|
| Где застряла команда Stop? | trace UI → API → outbox → RabbitMQ → (робот) → ack consumer | OTel traces; `traceparent` внутри JSON команды и ack |
| Отстаёт ли телеметрия? | `fleet.telemetry.lag` = now − ts (гистограмма) | метрика Ingestion |
| Теряем ли точки? | `fleet.telemetry.gaps` по пропускам seq | метрика Ingestion |
| Выполняются ли команды? | `fleet.command.ack_latency`, счётчики accepted/rejected/expired по reason | метрики Api |
| Здоров ли брокер? | очередь ready/unacked, consumers | RabbitMQ Prometheus plugin |
| Сколько стоит AI? | токены/вызовы по модели и по фиче (vision, agent) | метрики M.E.AI `UseOpenTelemetry` (gen_ai.* ⚠️) |
| Безопасность | rate `estop`, `rejected:stale_seq`, `401` на `/frames` | метрики + алерты |

MQTT 3.1.1 не имеет заголовков — поэтому `traceparent` кладём в тело команды; робот возвращает его в ack. С MQTT 5 это были бы user properties.

### Observability на реальном стеке (ArduinoEducation)

Сейчас в репо из наблюдаемости есть: логи `ILogger` (в т.ч. `Robot command -> {RoutingKey}`), RabbitMQ management UI, healthchecks контейнеров `rabbitmq`/`postgres` в compose и Portainer. **Portainer — не observability:** он отвечает «жив ли контейнер и что в его stdout», но не «сколько мс от кнопки до мотора», «отстаёт ли ingest» и «сколько сообщений потеряно». Минимальный набор, который добавляем:

| Вопрос оператора | Сигнал в этом репо | Откуда |
|---|---|---|
| Живо ли API и подключён ли consumer? | `GET /health` (liveness) и `/health/ready` (Postgres + RabbitMQ + флаг «consumer подключён») | `AddHealthChecks()` + `AspNetCore.HealthChecks.NpgSql` / `.Rabbitmq` ⚠️ имена пакетов; healthcheck `api` в `deploy/compose.yaml` |
| Сколько сообщений в секунду пишем и сколько теряем? | `telemetry.ingested` / `telemetry.failed` (counter, теги `device`, `metric`, `reason`) | свой `Meter("TelemetryApi")` в `TelemetryConsumer` |
| Отстаёт ли ingest? | `ready`/`unacked` очереди `telemetry.ingest`; `telemetry.ingest.duration` (DB write) | `rabbitmq_prometheus` плагин (добавить в `rabbitmq/enabled_plugins`) + гистограмма |
| Где время команды? | trace `POST /api/robot/{device}/drive` → `BasicPublishAsync` | ASP.NET Core instrumentation + `RabbitMQ.Client` 7 ActivitySource ⚠️ (сверь имя источника / пакет `RabbitMQ.Client.OpenTelemetry`) |
| Медленные запросы `/latest` | спаны EF Core | `OpenTelemetry.Instrumentation.EntityFrameworkCore` ⚠️ (beta) |
| Сколько браузеров смотрит, сколько broadcast падает | `signalr.broadcast.failed` counter; ASP.NET Core SignalR метрики ⚠️ .NET 8+ | лог-warning уже есть — превращаем в метрику |
| Робот в сети? | `sensors/esp32/online` (LWT) → последнее значение | прошивка + дашборд |
| Датчик сломан или «далеко»? | доля `distance = -1` за минуту | запрос/метрика |

```csharp
// Program.cs (.NET 10) — фрагмент; экспорт OTLP в Aspire Dashboard (standalone-контейнер) или Grafana/Prometheus
builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("robot-api"))
    .WithTracing(t => t
        .AddAspNetCoreInstrumentation()
        .AddSource("RabbitMQ.Client.*")                // ⚠️ проверь имя ActivitySource в RabbitMQ.Client 7.x
        .AddEntityFrameworkCoreInstrumentation()       // ⚠️ пакет в beta
        .AddOtlpExporter())
    .WithMetrics(m => m
        .AddAspNetCoreInstrumentation()
        .AddRuntimeInstrumentation()
        .AddMeter("TelemetryApi")
        .AddMeter("Microsoft.AspNetCore.*")            // в т.ч. Kestrel / SignalR / rate limiting
        .AddOtlpExporter());

builder.Services.AddHealthChecks()
    .AddNpgSql(builder.Configuration.GetConnectionString("Postgres")!)     // ⚠️ AspNetCore.HealthChecks.NpgSql
    .AddCheck<ConsumerConnectedCheck>("telemetry-consumer");                // свой: TelemetryConsumer выставляет флаг
app.MapHealthChecks("/health");
```

```yaml
# deploy/compose.yaml — Aspire Dashboard как лёгкий OTLP-приёмник на сервере (только LAN, за Caddy)
  otel-dashboard:
    image: mcr.microsoft.com/dotnet/aspire-dashboard:latest   # ⚠️ пиннить тег
    restart: unless-stopped
    environment:
      DOTNET_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS: "false"      # логин по токену из логов контейнера
    networks: [default, edge]                                  # + deploy/edge/sites/robot.caddy: http://robot.otel
```

> [!tip] Почему не только Portainer и не только логи
> Логи отвечают «что случилось с этим сообщением», метрики — «как часто и как быстро», трейсы — «где именно». Для вопроса «почему телеметрия перестала писаться в 03:00» в текущем стеке есть только grep по логам контейнера в Portainer; после урока — алерт «`telemetry.failed` > 0 за 5 мин» и DLQ с самими сообщениями.

## Практика

### Метрики Fleet

```csharp
public sealed class FleetMetrics
{
    public static readonly Meter Meter = new("Fleet", "1.0");
    public readonly Histogram<double> TelemetryLag = Meter.CreateHistogram<double>("fleet.telemetry.lag", "ms");
    public readonly Counter<long> TelemetryGaps = Meter.CreateCounter<long>("fleet.telemetry.gaps");
    public readonly Histogram<double> AckLatency = Meter.CreateHistogram<double>("fleet.command.ack_latency", "ms");
    public readonly Counter<long> CommandOutcome = Meter.CreateCounter<long>("fleet.command.outcome");
    public static readonly ActivitySource Source = new("Fleet");
}

// Ingestion: при записи
metrics.TelemetryLag.Record((DateTimeOffset.UtcNow - t.Ts).TotalMilliseconds,
    new KeyValuePair<string, object?>("robot", t.RobotId));
if (prevSeq is { } p && t.BootId == prevBoot && t.Seq > p + 1)
    metrics.TelemetryGaps.Add(t.Seq - p - 1, new KeyValuePair<string, object?>("robot", t.RobotId));

// Api: ack consumer
metrics.CommandOutcome.Add(1, new("type", cmd.Type), new("status", ack.Status), new("reason", ack.Reason));
metrics.AckLatency.Record((ack.ReceivedAt - cmd.SentAt).TotalMilliseconds, new KeyValuePair<string, object?>("type", cmd.Type));
```

```csharp
// ServiceDefaults (Aspire) — добавить свои источники
builder.Services.AddOpenTelemetry()
    .WithMetrics(m => m.AddMeter("Fleet").AddMeter("Microsoft.Extensions.AI*"))      // ⚠️ имя meter M.E.AI
    .WithTracing(t => t.AddSource("Fleet").AddSource("RabbitMQ.Client.*")            // ⚠️ RabbitMQ.Client 7 OTel
                       .AddSource("com.anthropic.sdk.csharp*"));                      // спаны Anthropic SDK
```

### Сквозной trace команды

```csharp
// Api: при создании команды
using var act = FleetMetrics.Source.StartActivity("command.submit", ActivityKind.Producer);
act?.SetTag("robot", robotId); act?.SetTag("command.type", req.Type); act?.SetTag("actor.kind", actor.Kind);
cmd.TraceParent = act?.Id;                       // уходит в JSON команды → робот вернёт в ack

// Ack consumer: продолжаем тот же trace
var parent = ActivityContext.Parse(ack.TraceParent!, null);
using var ackAct = FleetMetrics.Source.StartActivity("command.ack", ActivityKind.Consumer, parent);
```

Прошивка: `d["traceparent"]` из команды копируется в ack — три строки кода, а в Aspire Dashboard видна вся цепочка, включая время «в эфире».

### Алерты (минимум)

| Алерт | Условие | Действие в runbook |
|---|---|---|
| Robot offline | status offline > 30 с при активной миссии | миссия abort, уведомление |
| Telemetry lag | p95 > 2 с за 5 мин | проверить Ingestion/брокер |
| Commands expired | > 5% за 10 мин | Wi-Fi/брокер; запрет новых миссий |
| E-Stop | любое | уведомление, миссии на паузу |
| LLM budget | > 80% дневного | отключить describe по событиям, оставить ручной |
| *(репо)* Ingest failures | `telemetry.failed` > 0 за 5 мин или DLQ не пуста | проверить Postgres/диск; переиграть DLQ |
| *(репо)* Queue backlog | `telemetry.ingest` ready > 1000 | consumer жив? health `/health/ready` |
| *(репо)* Sonar blind | `distance = -1` в 100% сэмплов за 1 мин при `mode=1` | проверить ECHO (GPIO14 через делитель 1к/2к) и питание 5 В |
| *(репо)* Camera down | нет `sensors/esp32cam/fps` > 30 с | питание S3-CAM, IP (`.11`), DHCP-резерв |
| *(репо)* Disk | свободно < 15% на `koleso` | ретеншн, вакуум; не дать Postgres встать |

### Kill switch автоматики

`POST /admin/automation/disable` (роль admin): все `PendingApproval` → `Cancelled`, `MissionExecutor` останавливает миссии со `stop`, `Fleet.Mcp` отвечает `automation_disabled` на action tools. Ручное управление оператора продолжает работать.

### Демо-сценарий (5 минут, запись видео)

1. **0:00** Архитектура: C4 Container за 30 секунд.
2. **0:30** Control Center: два робота (r1 физический, sim1), live-телеметрия, индикатор связи.
3. **1:00** Человек входит в кадр → TinyML/YOLO событие → SceneReport `Risk=Medium` в ленте.
4. **1:45** Оператор даёт агенту цель → агент читает состояние и сцену → заявка на миссию с reason → оператор одобряет с правкой скорости → робот выполняет шаги.
5. **3:00** **Инварианты**: выключить роутер во время движения → робот стоит ≤ 1 с; табличка с «инструкцией» в кадре → агент помечает её как подозрительную, движения нет; нажать грибок → `rejected estop` на следующую команду, удалённый reset невозможен.
6. **4:15** Aspire Dashboard: trace команды Stop с ack, метрики lag/ack latency, токены агента.
7. **4:45** Что дальше: ADR-011 (бортовое железо), ограничения.

#### Демо на реальном стеке (то, что можно показать уже сейчас + после урока)

| Время | Что показываем | Чем подкреплено в репо |
|---|---|---|
| 0:00 | C4 Container: два устройства, брокер, API, Postgres, дашборд, сервер `koleso` за Caddy | README «Architecture», `deploy/` |
| 0:30 | `http://robot.home`: 3D-модель наклоняется с роботом, FPV с S3-CAM, сонар | `CarModel.tsx`, `CameraPanel.tsx`, `SonarPanel.tsx` |
| 1:00 | Едем с геймпада, параллельно — с FPV-страницы камеры (два клиента, один топик) | `useGamepad.ts`, `lesson26_fpv_robot.cpp` |
| 1:45 | **Инвариант 1:** выключить Wi-Fi-точку при движении → робот стоит ≤ 0.7 с | `FAILSAFE_MS = 700` |
| 2:15 | **Инвариант 2:** наклонить робота > 45° → `guard = 1`, команды игнорируются, `202` ≠ «поехал», геймпад вибрирует | tilt-guard, README «202 Accepted» |
| 2:45 | **Инвариант 3:** автопилот → коснуться геймпада → руль у человека; закрыть сонар пледом → `-1` = опасность, не «свободно» | урок 29/30, `useTelemetry.ts` |
| 3:15 | **Безопасность после урока:** `curl POST /api/robot/esp32/drive` без ключа → 401; публикация в `commands/esp32/drive` под пользователем робота → отказ брокера (topic permissions) | R1, R2 |
| 3:45 | **Отказ:** `docker stop robot-postgres-1` на 20 с → сообщения в DLQ/копятся, после старта — догружены, потерь 0 | DLX из failure-modes |
| 4:15 | Aspire Dashboard: trace drive-команды, метрики ingest, health | раздел observability |
| 4:45 | Что дальше: AI-уроки 5–8, ADR-011 (fog на `koleso` vs борт) | — |

## Грабли

> [!warning] Открытый 1883 «на время разработки»
> Анонимный доступ RabbitMQ MQTT + открытый порт в домашней сети = любой гость Wi-Fi управляет роботом. Отключи анонимный доступ с первого дня; TLS — до демо.

> [!warning] Метки с высокой кардинальностью
> `commandId` или `frameId` как тег метрики раздувает хранилище. В метриках — robot, type, status; id — в трейсах и логах.

> [!warning] Промпты и картинки в трейсах
> `EnableSensitiveData` у OTel-middleware M.E.AI пишет содержимое запросов в телеметрию. В проде — выключено; для отладки — только локально.

> [!warning] Демо без плана Б
> Wi-Fi на мероприятии — главный риск ([[UGV Rover — выставочный прототип v0.5]]). Свой travel-роутер, записанное видео, симулятор как запасной робот.

> [!warning] «nack без requeue» как универсальное правило
> В репо оно записано в CLAUDE.md как жёсткое ограничение — и для poison-сообщений это правильно. Но тот же код выбрасывает **валидные** сообщения, когда недоступна БД. Не «чини» правило тихо: оформи ADR «poison → DLQ, отказ инфраструктуры → retry/DLQ с TTL» и обнови CLAUDE.md вместе с кодом.

> [!warning] Топик-права и FPV-камера
> Если строго запретить всем, кроме API, писать в `commands.#`, сломается FPV-страница урока 26 (камера сама публикует D-pad в `commands/esp32/drive`). Это не баг ACL, а архитектурное решение «у камеры есть право рулить» — зафиксируй его, а не обходи `.*`.

> [!warning] Порт 15672 «и так за Caddy»
> В `deploy/compose.yaml` UI брокера опубликован и напрямую (`RABBIT_UI_PORT`), и через `robot.rabbitmq`. Закрывая доступ в Caddy, проверь, что прямой порт тоже закрыт.

## 💡 Архитектор-угол

Threat model и observability — это то, что отличает «прототип» от «системы» в глазах заказчика. Показывай их **как часть демо**, а не приложение в конце: «вот угроза — вот защита — вот как мы увидим, если она не сработала». Пара «угроза → метрика/алерт» делает безопасность проверяемой. И отдельно — бюджет AI как эксплуатационная метрика, а не строчка в счёте в конце месяца.

На собеседовании этот репо даёт редкий материал — **честный список собственных shortcut'ов** (README «Deliberate shortcuts», CLAUDE.md «Accepted pet-project shortcuts») и план их закрытия по цене/риску. Архитектор, который говорит «вот 11 угроз моей системы, 5 я закрыл за вечер, 2 принял осознанно с ADR, вот почему», звучит сильнее, чем тот, у кого «всё безопасно». Отдельный сильный пример — `nack без requeue`: правило, верное для одного класса отказов и вредное для другого; умение увидеть это — и есть failure-mode thinking.

## Самопроверка

> [!question]- Почему для MQTT 3.1.1 traceparent кладётся в тело сообщения?
> В MQTT 3.1.1 нет пользовательских заголовков; в MQTT 5 есть user properties. Робот копирует traceparent из команды в ack, чтобы связать спаны.

> [!question]- Какие STRIDE-угрозы закрывают `seq` и `deadline` в командах?
> Tampering/replay: повтор перехваченной или залежавшейся команды отклоняется роботом.

> [!question]- Почему commandId нельзя делать тегом метрики?
> Высокая кардинальность: каждое значение создаёт новый временной ряд. Идентификаторы — в трейсах и логах.

> [!question]- Что такое kill switch автоматики и чем он отличается от E-Stop?
> Kill switch отключает агента и миссии на уровне платформы, сохраняя ручное управление; E-Stop физически обесточивает моторы конкретного робота.

> [!question]- Какой инвариант безопасности ты покажешь в демо первым и почему?
> Остановку при потере связи: это самая частая реальная авария и самое наглядное доказательство, что безопасность живёт на роботе.

> [!question]- Что произойдёт с телеметрией в ArduinoEducation, если Postgres недоступен 30 секунд?
> `SaveChangesAsync` бросит исключение, consumer сделает `BasicNack(requeue: false)` — сообщения будут выброшены (DLX нет). Правило против poison-loop превращает отказ инфраструктуры в потерю данных; лечится DLX + разделением ошибок формата и ошибок БД.

> [!question]- Почему auth на `/api/robot/*` не заменяет topic permissions брокера?
> Пароль device-пользователя есть в прошивке и в `secrets.h`; с ним можно публиковать в `commands/esp32/drive` напрямую, минуя API. Защищать надо обе двери: API (кто нажимает) и брокер (кто может писать в топик команд).

> [!question]- Почему Portainer не является системой наблюдаемости?
> Он показывает состояние контейнеров и их stdout, но не метрики бизнес-потока (скорость/ошибки ingest, задержку команд), не трейсы и не алерты. Это инструмент эксплуатации, к тому же с правами root через docker socket.

## Задание

Уже сделано (доказательства в репо):

- [ ] Стек развёрнут на always-on сервере и проверен end-to-end (MQTT как `esp` → DB → API через Caddy) — `deploy/compose.yaml`, `deploy/edge/`, CLAUDE.md «Home-server state: Live».
- [ ] На сервере нет `guest`: отдельный admin брокера и device-пользователь, пароли генерируются в серверный `.env` — `deploy/compose.yaml` (`RABBITMQ_DEFAULT_USER`), `deploy/remote-up.sh`.
- [ ] Postgres и AMQP не опубликованы в LAN, наружу только 80 / 1883 / 15672 — `deploy/compose.yaml`, README «Always-on home server».
- [ ] Device-side safety: failsafe 700 мс, tilt-guard, «нет эха» = опасность — `firmware/src/robot/lesson30_autopilot_mdd10.cpp`.

Делаем в уроке:

- [ ] `docs/threat-model.md` в ArduinoEducation: DFD реального стека, таблица STRIDE R1–R11 + целевые 1–10 (≥ 10 угроз), статус защит.
- [ ] R1: auth + rate limit на `/api/robot/*`; аудит команд с актором и источником (R10).
- [ ] R2/R6: topic permissions — пользователь робота, пользователь камеры (с осознанным правом на `commands.esp32.drive`), пользователь API вместо admin; `deploy/remote-up.sh` вместо `".*" ".*" ".*"`.
- [ ] R5: убрать прямой `15672` из `ports`; R4: Portainer — проверить LAN-only и пароль.
- [ ] R8: `x-max-length` на `telemetry.ingest`, ретеншн телеметрии, алерт на диск.
- [ ] DLX `telemetry.dlq` + разделение «плохой payload» / «БД недоступна»; ADR + правка CLAUDE.md репо.
- [ ] MQTT LWT `sensors/esp32/online` и `sensors/esp32cam/online` + индикатор в дашборде.
- [ ] `/health` + `/health/ready` (Postgres, RabbitMQ, consumer) и healthcheck `api` в compose.
- [ ] OTel (ASP.NET Core, RabbitMQ.Client, EF Core, свой meter `TelemetryApi`) → Aspire Dashboard за Caddy; скриншот trace drive-команды.
- [ ] Алерты из таблицы (репо-строки — обязательно).
- [ ] TLS: MQTT 8883 (свой CA), прошивки на `WiFiClientSecure`; Caddy `tls internal` для `robot.home`.
- [ ] *(целевой дизайн, после уроков 4–8)* Метрики Fleet + сквозной trace с ack робота; kill switch автоматики + тест.
- [ ] Отрепетировать демо на реальном стеке и записать черновое видео.
