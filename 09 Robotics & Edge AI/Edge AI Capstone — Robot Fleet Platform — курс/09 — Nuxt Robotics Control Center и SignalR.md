[[08 — Claude-агент ставит задачи флоту|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — TinyML на ESP32-S3]]

# Урок 9 — Nuxt Robotics Control Center + SignalR

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** реальный Control Center — **React 18 + Vite + TypeScript** в `dashboard/` (а не Nuxt): `useTelemetry.ts` (`HubConnectionBuilder` → `/hub/telemetry`, `withAutomaticReconnect()`, индикатор `reconnecting/connected`, фильтр по `device` **на клиенте**), `TiltGauge.tsx`, 3D-модель `CarModel.tsx` (three.js), `RobotControl.tsx` (кнопки/WASD, keepalive 300 мс, `stopNow` с любого ввода), `useGamepad.ts`, `SonarPanel.tsx` (автопилот с подтверждением на «вкл»), `CameraPanel.tsx` + `useCameraStats.ts`, `useProximityAlert.ts`, `robotApi.ts`. Сервер: `TelemetryHub` — **пустой** нетипизированный `Hub`, `TelemetryConsumer` шлёт `reading {device, metric, value, recordedAt}` в `Clients.All` после записи и ack; продакшен — nginx same-origin `/api` + `/hub` за Caddy (`deploy/`). Коммиты `a495b5d`, `3a6cf20`, `ac0c354`, `bfbab28`, `d1ec163`.
> **Чего нет:** групп, snapshot при подключении/reconnect (после обрыва график просто продолжается с дыркой), auth, мульти-девайс вида флота, очереди утверждений, типизированного контракта хаба, прореживания.
> **Что строим в этом уроке:** *review + harden + architect angle* существующего React-дашборда: typed hub `Hub<ITelemetryClient>` + группы `device:{id}` / `approvals`, порядок «подключиться → вступить в группы → snapshot через `/api/telemetry/latest`», fleet view (`esp32`, `esp32cam`, `sim1`), страница утверждений миссий (урок 8), токен оператора для хаба и `/api/robot/*`. Nuxt — **опциональный** вариант (секция в конце практики) для связки с [[15 - Theory|Modern UI Architecture]].
> **⏱️ Ориентир (rebase):** 5 ч (было 5 ч) + опц. 3 ч на Nuxt-вариант. Базовый UI уже есть, время уходит на надёжность, безопасность и HITL-экран.

> [!summary] Коротко
> Модуль 15 курса Modern UI ([[15 - Theory]], [[15 - Hands-on Lab]]) собрал Control Center на mock-данных и прямо запретил подключать реальные команды «пока не разработаны safety и security requirements». Уроки 4, 7, 8 их разработали — теперь подключаем живой backend. Схема: **snapshot по HTTP + поток изменений по SignalR**, у каждого изменения `bootId/seq`, при reconnect — новый snapshot. Хаб раскладывает клиентов по **группам** (`robot:r1`, `approvals`), телеметрия **прореживается** на сервере до 2 Гц для UI, а действия оператора (Stop, Approve) идут через REST с идемпотентным ключом, а не через хаб.

## Цель

Подключить Nuxt-приложение из модуля 15 к Fleet.Api: живые карточки роботов, график батареи, лента событий, очередь утверждений миссий агента, кнопка Stop; корректная работа при обрывах связи.

## Термины

- **Hub** — серверная точка SignalR; клиент вызывает методы хаба, сервер шлёт клиентам события.
- **Group** — именованная группа подключений (`robot:r1`); отправка всем в группе.
- **`IHubContext<T>`** — отправка в хаб из сервисов вне хаба (consumer RabbitMQ).
- **Strongly-typed hub** — `Hub<IFleetClient>`: методы клиента описаны интерфейсом.
- **Snapshot + delta** — первичное состояние запросом, затем инкрементальные изменения.
- **Stale** — данные старше порога (робот онлайн, но телеметрия не идёт).
- **Throttling / conflation** — прореживание: отдаём последнее значение не чаще N раз в секунду.

## Теория

### Поток данных в UI

```mermaid
flowchart LR
    ING[Fleet.Ingestion] -- fleet.events.* / telemetry --> MQ[(RabbitMQ)]
    MQ --> BR[Fleet.Api<br/>UiBridge consumer<br/>conflation 2 Гц]
    BR -- IHubContext --> HUB[FleetHub]
    HUB -- group robot:r1 --> UI[Nuxt Control Center]
    HUB -- group approvals --> UI
    UI -- GET /robots snapshot --> API[Fleet.Api REST]
    UI -- POST /commands, /missions/approve --> API
```

### Почему команды через REST, а не через хаб

| | REST | Hub method |
|---|---|---|
| Авторизация по политике на endpoint | ✅ стандартно | ✅, но легко забыть на отдельном методе |
| Идемпотентный ключ, коды 202/409/422 | ✅ естественно | вручную |
| Retry, логи, аудит, OpenAPI | ✅ | слабее |
| Работает без WebSocket | ✅ | нет |

Хаб — **для доставки событий**, REST — **для намерений**. Это совпадает с выбором из [[gRPC и SignalR — курс/00 — Оглавление|gRPC и SignalR — курса]] (урок 17 «REST vs gRPC vs SignalR»).

### Порядок, пропуски и reconnect

SignalR не гарантирует доставку пропущенного при разрыве. Поэтому клиент:
1. подключается к хабу и подписывается на группы;
2. **после** этого берёт snapshot (`GET /robots`) — так ничего не теряется между snapshot и подпиской;
3. применяет дельты только если `(bootId, seq)` новее текущего (функция `mergeSample` из модуля 15, но с `bootId`);
4. на `onreconnected` — повторно вступает в группы и берёт snapshot.

Stateful reconnect (`WithStatefulReconnect`, .NET 8+) уменьшает потери при коротких обрывах, но не заменяет snapshot ⚠️ — подробно в [[16 — SignalR — auth и масштабирование]].

### Прореживание

5 Гц × 5 роботов на каждого клиента — лишний трафик и перерисовки. Сервер держит «последнее значение на робота» и раз в 500 мс отправляет только изменившиеся. События (E-Stop, offline, новая заявка, детекция) — **сразу**, без прореживания: важное не ждёт таймера.

## Практика

> [!info] Две дорожки
> **Основная — React-дашборд репо ArduinoEducation** (шаги R1–R5 ниже). Код `FleetHub`/`UiBridge` и Nuxt-композабл после них — **целевой дизайн / референс** для флота с `bootId/seq` и **опциональный Nuxt-вариант**. Контракт телеметрии в репо проще (одно число на метрику, без `seq`), поэтому порядок событий там держится на `recordedAt`.

### R1. Typed hub + группы вместо `Clients.All`

```csharp
// TelemetryHub.cs (.NET 10) — было: public class TelemetryHub : Hub { }
public interface ITelemetryClient
{
    Task Reading(ReadingDto r);                 // имя метода на клиенте — "Reading" (сейчас строка "reading")
    Task MissionPending(MissionDto m);          // урок 8
    Task Scene(SceneReportDto s);               // урок 6
}

[Authorize(Policy = "viewer")]                 // после урока 7 у API есть JWT
public sealed class TelemetryHub : Hub<ITelemetryClient>
{
    private static readonly Regex DeviceId = new("^[a-z0-9]{1,16}$", RegexOptions.Compiled);
    public Task Watch(string device) => DeviceId.IsMatch(device)
        ? Groups.AddToGroupAsync(Context.ConnectionId, $"device:{device}")
        : throw new HubException("bad device");
    public Task Unwatch(string device) => Groups.RemoveFromGroupAsync(Context.ConnectionId, $"device:{device}");
    public override Task OnConnectedAsync() => Context.User!.IsInRole("operator")
        ? Groups.AddToGroupAsync(Context.ConnectionId, "approvals") : Task.CompletedTask;
}

// TelemetryConsumer.cs — то же место, тот же порядок (после SaveChanges + BasicAck), другая адресация:
await _hub.Clients.Group($"device:{reading.DeviceId}").Reading(new ReadingDto(...));
```

Поле `_hub` становится `IHubContext<TelemetryHub, ITelemetryClient>`. Правило CLAUDE.md репо сохраняется: broadcast — только после записи и ack, и его падение не валит сообщение. Переименование события `reading` → `Reading` — **ломающее** изменение контракта: дашборд и хаб меняются одним коммитом (или временно шлём оба имени).

### R2. Snapshot после подписки — `useTelemetry.ts`

```ts
// dashboard/src/useTelemetry.ts — порядок: start → Watch → snapshot → дельты
await connection.start();
await connection.invoke("Watch", device);
await loadSnapshot();                          // GET /api/telemetry/latest?device=…&take=200 (clamp 1–1000 на сервере)
connection.onreconnected(async () => {         // группы НЕ переживают reconnect с новым connectionId
  await connection.invoke("Watch", device);
  await loadSnapshot();                        // заполнить «дырку» в графике
  setState("connected");
});
// apply(): принимать значение, только если r.recordedAt новее последнего по этой метрике
//          (snapshot и живой поток пересекаются — дубли отбрасываются по времени).
```

Сохраняем то, что уже правильно сделано в репо: `distance = -1` → `null` и разрыв в графике (`useTelemetry.ts`), `guard`/`mode`/`bearing` — защёлкнутые события, а не точки графика.

### R3. Fleet view

Новая страница/вкладка: `GET /api/telemetry/devices` → карточки (`esp32`, `esp32cam`, `sim1`; `kitchen`/`livingroom` — тестовые устройства симулятора, помечай их «не робот»), у каждой — **возраст** последнего сэмпла (stale > 3 с — серым), `mode`, `guard`, `distance` (`—` при unknown). Клик по карточке = `Watch(device)` и существующие панели (`TiltGauge`, `CarModel`, `SonarPanel`, `RobotControl`) для этого устройства. Прореживание: 5 Гц × 7 метрик × N роботов → на сервере conflation до 2 Гц для fleet-вида (как `UiBridge` ниже), детальная панель — полный поток.

### R4. Утверждения (HITL) и STOP

- Страница «Утверждения» (группа `approvals`): план миссии урока 8, reason агента, последний кадр камеры (из Vision-сервиса урока 5) и `SceneReport` урока 6, лимиты; «Одобрить» / «Одобрить с правкой» / «Отклонить» → REST `/api/missions/{id}/approve|reject`.
- STOP остаётся тем, что уже есть в `RobotControl.tsx` (`stopNow` с любого ввода, REST `POST /api/robot/{device}/drive {"command":"stop"}`), плюс: видим в шапке **всегда**, даже на странице утверждений, и работает при `reconnecting` (это REST, а не хаб).
- Статус команды честный: 202 = «дошло до брокера». Что сделал робот — показывают `guard`/`mode`/движение по телеметрии (правило CLAUDE.md репо).

### R5. Auth в браузере и на сервере

`HubConnectionBuilder().withUrl("/hub/telemetry", { accessTokenFactory })` и `Authorization: Bearer` в `robotApi.ts`. На проде (`deploy/`) — same-origin через nginx, CORS не нужен; в dev — CORS остаётся **только** `http://localhost:5173` с `AllowCredentials()` (не расширять). WebSocket-токен идёт в query string `access_token` — проверь, что nginx/Caddy не пишут его в access-лог.

### Хаб и мост из RabbitMQ

```csharp
public interface IFleetClient
{
    Task Telemetry(RobotTelemetryDto t);
    Task RobotStatus(string robotId, bool online);
    Task CommandStatus(CommandDto c);
    Task MissionPending(MissionDto m);
    Task Alert(AlertDto a);
}

[Authorize(Policy = "viewer")]
public sealed class FleetHub : Hub<IFleetClient>
{
    public Task WatchRobot(string robotId)
        => Groups.AddToGroupAsync(Context.ConnectionId, $"robot:{RobotId.Parse(robotId)}");

    public Task UnwatchRobot(string robotId)
        => Groups.RemoveFromGroupAsync(Context.ConnectionId, $"robot:{RobotId.Parse(robotId)}");

    public override async Task OnConnectedAsync()
    {
        if (Context.User!.IsInRole("operator"))
            await Groups.AddToGroupAsync(Context.ConnectionId, "approvals");
        await Groups.AddToGroupAsync(Context.ConnectionId, "fleet");    // статусы и алерты всех роботов
    }
}

// UiBridge: consumer RabbitMQ → хаб, с conflation телеметрии
public sealed class UiBridge(IHubContext<FleetHub, IFleetClient> hub) : BackgroundService
{
    private readonly ConcurrentDictionary<string, RobotTelemetryDto> _latest = new();

    public void OnTelemetry(RobotTelemetryDto t) => _latest.AddOrUpdate(t.RobotId, t,
        (_, old) => (t.BootId, t.Seq).CompareTo((old.BootId, old.Seq)) > 0 ? t : old);

    public Task OnEStop(string robotId) =>                                   // сразу, без таймера
        hub.Clients.Group("fleet").Alert(new AlertDto(robotId, "estop", DateTimeOffset.UtcNow));

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(500));
        var sent = new Dictionary<string, long>();
        while (await timer.WaitForNextTickAsync(ct))
            foreach (var (id, t) in _latest)
                if (!sent.TryGetValue(id, out var s) || s != t.Seq)
                {
                    sent[id] = t.Seq;
                    await hub.Clients.Group($"robot:{id}").Telemetry(t);
                }
    }
}
```

```csharp
builder.Services.AddSignalR().AddJsonProtocol();   // MessagePack — опционально
app.MapHub<FleetHub>("/hubs/fleet", o => o.AllowStatefulReconnects = true); // ⚠️ сверь имя опции
```

### Nuxt-вариант (опц., +3 ч) — для курса Modern UI Architecture

> [!note] Опционально
> Реальный стек репо — React. Nuxt-вариант ниже нужен, если хочешь закрыть Hands-on Lab модуля 15 ([[15 - Hands-on Lab]]) на живом backend: тот же API, тот же хаб (в репо — `/hub/telemetry`, а не `/hubs/fleet`), те же правила порядка «подключиться → группы → snapshot». Можно держать оба фронта: React — операторский, Nuxt — учебный.

### Nuxt: плагин и composable (client-only)

```ts
// app/plugins/signalr.client.ts
import { HubConnectionBuilder, LogLevel } from '@microsoft/signalr'

export default defineNuxtPlugin(() => {
  const config = useRuntimeConfig()
  const connection = new HubConnectionBuilder()
    .withUrl(`${config.public.apiBase}/hubs/fleet`, {
      accessTokenFactory: () => useAuth().getAccessToken(),   // токен из OIDC, не из runtimeConfig.public
    })
    .withAutomaticReconnect([0, 1000, 3000, 10000])
    .configureLogging(LogLevel.Warning)
    .build()
  return { provide: { fleetHub: connection } }
})
```

```ts
// app/composables/useFleet.ts
export function useFleet() {
  const { $fleetHub } = useNuxtApp()
  const robots = useState<Record<string, RobotState>>('robots', () => ({}))
  const pending = useState<Mission[]>('pendingMissions', () => [])
  const connection = useState<'connecting' | 'live' | 'reconnecting' | 'offline'>('conn', () => 'connecting')

  const apply = (t: RobotTelemetry) => {
    const cur = robots.value[t.robotId]
    const newer = !cur || t.bootId !== cur.bootId || t.seq > cur.seq   // новый bootId = перезагрузка робота
    if (newer) robots.value[t.robotId] = { ...cur, ...t, receivedAt: Date.now() }
  }

  async function loadSnapshot() {
    const snap = await $fetch<RobotState[]>('/api/robots')
    robots.value = Object.fromEntries(snap.map(r => [r.robotId, { ...r, receivedAt: Date.now() }]))
    pending.value = await $fetch<Mission[]>('/api/missions?status=PendingApproval')
    await Promise.all(snap.map(r => $fleetHub.invoke('WatchRobot', r.robotId)))
  }

  onMounted(async () => {
    $fleetHub.on('Telemetry', apply)
    $fleetHub.on('MissionPending', (m: Mission) => pending.value.push(m))
    $fleetHub.on('Alert', (a: Alert) => useToast().error(`${a.robotId}: ${a.kind}`))
    $fleetHub.onreconnecting(() => (connection.value = 'reconnecting'))
    $fleetHub.onreconnected(async () => { await loadSnapshot(); connection.value = 'live' })
    $fleetHub.onclose(() => (connection.value = 'offline'))
    await $fleetHub.start()        // сначала подключиться…
    await loadSnapshot()           // …потом snapshot: ничего не теряется в промежутке
    connection.value = 'live'
  })

  const stop = (robotId: string) => $fetch(`/api/robots/${robotId}/commands`, {
    method: 'POST',
    body: { type: 'stop', idempotencyKey: crypto.randomUUID() },
  })

  return { robots, pending, connection, stop }
}
```

### UI-требования (поверх чек-листа модуля 15)

| Элемент | Требование |
|---|---|
| Карточка робота | online/offline, **stale** (нет данных > 3 с — серый, с временем), батарея (В и %), режим, E-Stop красным |
| Кнопка **STOP** | всегда видна, большая, доступна с клавиатуры, работает даже при `reconnecting` (REST) |
| Очередь утверждений | план, reason агента, последний кадр и SceneReport, лимиты; «Одобрить», «Одобрить с правкой», «Отклонить» |
| Статус команды | Requested → Sent → Accepted/Rejected/Expired из `CommandStatus`, а не «успешно отправлено» |
| Индикатор связи | live / reconnecting / offline в шапке — оператор должен знать, что видит устаревшее |

## Грабли

> [!warning] Snapshot до подписки
> Если сначала взять snapshot, а потом подписаться, события между ними пропадут. Порядок: подключение и группы → snapshot → применение дельт по seq.

> [!warning] Токен в `runtimeConfig.public`
> Всё в `public` попадает в браузер. Ключи Anthropic/RabbitMQ — только на сервере; в браузере — короткоживущий OIDC access token пользователя.

> [!warning] SignalR в SSR
> `HubConnection` на сервере Nuxt при SSR создаст подключение на каждый рендер. Плагин — `.client.ts`, а данные на первом рендере — skeleton.

> [!warning] «Зелёный» робот с мёртвыми данными
> Online по LWT ≠ свежие данные: ESP32 может держать MQTT, но упасть сенсорная задача. Показывай возраст данных и stale-статус.

> [!warning] Масштабирование
> Два инстанса Fleet.Api без backplane — клиенты на втором не получат событий первого. Redis backplane или Azure SignalR Service ([[16 — SignalR — auth и масштабирование]]).

## 💡 Архитектор-угол

UI оператора — часть **системы безопасности**, а не «витрина». Требования к нему формулируются как к safety-функции: заметность STOP, правдивость состояния (stale/offline), отсутствие ложной уверенности («команда отправлена» ≠ «робот остановился»), контекст для утверждения. Это прямо переносится на любые операторские консоли (диспетчерские, мониторинг платежей, админки CMS с AI-действиями).

## Самопроверка

> [!question]- Почему клиент сначала подключается к хабу, а потом берёт snapshot?
> Чтобы события, произошедшие во время загрузки snapshot, пришли по хабу и были применены (или отброшены по seq), а не потерялись.

> [!question]- Зачем серверное прореживание телеметрии?
> Снижает трафик и нагрузку на браузер; оператору не нужно 5 Гц. Важные события отправляются сразу, без прореживания.

> [!question]- Почему команда STOP идёт через REST?
> Политики авторизации на endpoint, идемпотентный ключ, аудит, понятные коды ответа и работа даже при разорванном WebSocket.

> [!question]- Как UI обработает перезагрузку робота, если seq начался с 1?
> Сравнивает `bootId`: новый bootId означает новую «эпоху» — данные принимаются, даже если seq меньше.

> [!question]- Что нужно для работы хаба на нескольких инстансах?
> Backplane (Redis) или управляемый сервис (Azure SignalR Service), чтобы сообщения группы доходили до клиентов на любом инстансе.

## Задание

- [ ] Живой дашборд на SignalR с индикатором связи, STOP с любого ввода и keepalive — уже есть (`dashboard/src/useTelemetry.ts`, `RobotControl.tsx`, коммиты `a495b5d`, `3a6cf20`, `ac0c354`).
- [ ] Репо: `TelemetryHub` → `Hub<ITelemetryClient>` с группами `device:{id}` и `approvals`; `TelemetryConsumer` шлёт в группу после записи + ack (правило не нарушено); conflation 2 Гц для fleet-вида.
- [ ] `useTelemetry.ts`: `start → Watch → snapshot (/api/telemetry/latest)`; повтор `Watch` + snapshot на `onreconnected`; дедуп по `recordedAt`; `distance = -1` по-прежнему `null`.
- [ ] Fleet view: карточки устройств из `/api/telemetry/devices` со stale-статусом; `sim1` из урока 8 виден как второй робот.
- [ ] Страница «Утверждения» с планом, reason, кадром и SceneReport; STOP в шапке на всех страницах.
- [ ] Auth: `accessTokenFactory` для хаба, Bearer в `robotApi.ts`; CORS не расширен; проверено на `robot.home` (nginx + Caddy проксируют WebSocket с токеном, токен не в логах).
- [ ] Тест обрыва: в DevTools отключить сеть на 20 с — индикатор `reconnecting`, после восстановления график без «дырки» (snapshot), без дублей в ленте.
- [ ] E2E (Playwright): нажатие STOP → `202` и в логе `RobotCommandPublisher` `commands.sim1.drive = stop` (на симуляторе).
- [ ] *(опц., +3 ч)* Nuxt-приложение из модуля 15: заменить mock provider на live против того же API (оставить mock для Storybook/тестов).
