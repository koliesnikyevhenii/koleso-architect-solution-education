---
tags: [nuxt, tailwind, design-system, learning]
---

# Robotics Control Center — Project Blueprint

## Цель

Учебная система мониторинга твоих ESP32-устройств, rover и датчиков. Первый release — полностью локальный mock: не требует машины, ESP32, внешнего backend или credentials.

## Структура репозитория (проект создаёшь самостоятельно)

```text
robotics-control-center/
├── app/
│   ├── app.vue
│   ├── assets/css/tailwind.css
│   ├── components/
│   │   ├── ui/             # owned shadcn primitives
│   │   ├── shared/         # MetricCard, EmptyState, StatusBadge
│   │   ├── devices/        # DeviceStatusCard, DeviceEditForm
│   │   └── telemetry/      # Chart, TelemetrySummary
│   ├── composables/
│   ├── layouts/default.vue
│   ├── pages/
│   │   ├── index.vue
│   │   ├── devices.vue
│   │   └── logs.vue
│   ├── stores/
│   └── lib/
├── shared/
│   ├── schemas/device.ts
│   └── types/
├── server/
│   ├── api/
│   └── utils/
├── tests/
├── stories/
├── components.json
└── nuxt.config.ts
```

```mermaid
flowchart TD
    U[User] --> L[Layout and pages]
    L --> F[Domain feature components]
    F --> S[Shared UI]
    S --> P[shadcn and Reka]
    P --> T[Design tokens]
    F --> D[Typed data composables]
    D --> A[Nuxt mock API or BFF]
    A --> M[Mock fixtures]
    A --> N[Optional ASP.NET backend]
```

## API contracts

| Route | Response | Purpose |
|---|---|---|
| GET /api/devices | Device[] | Inventory/list |
| GET /api/telemetry?deviceId=rover-01 | Telemetry[] | Chart history |
| GET /api/logs | LogEvent[] | System events |
| PATCH /api/devices/:id | Device | Edit display name and interval |

```ts
type Device = {
  id: string
  name: string
  status: 'online' | 'offline' | 'warning'
  battery: number // 0..100 %
  lastSeenAt: string // ISO UTC timestamp
  reportingIntervalSec: number
}
type Telemetry = {
  deviceId: string
  sequence: number
  recordedAt: string
  voltageV: number
  temperatureC: number
}
type LogEvent = {
  id: string
  recordedAt: string
  severity: 'info' | 'warning' | 'error'
  message: string
}
```

Первые лабораторные используют сокращённые DTO; к финалу унифицируй по контракту выше. Добавь Zod parsing на границе API, backend должен отдельно валидировать inputs.

## Fixture matrix

| Scenario | Input | Expected UI |
|---|---|---|
| Happy path | 3 devices, 20 samples | Summary + table and chart |
| First load | request pending | Stable skeleton |
| Empty | [] | Empty state |
| Offline | device status offline | Visible text + badge |
| Stale | lastSeenAt старше оговорённого threshold | Stale label |
| Service error | mock 500 | Error with retry |
| Invalid form | blank name / noninteger interval | Field-level message |
| Conflict | stale version mock 409 (stretch) | Reload or resolve |

## Definition of done

- [ ] Все три страницы доступны через sidebar/mobile nav.
- [ ] CSS tokens shared across primitives; theme switching.
- [ ] Таблица включает sorting/filtering и pagination; форма сохраняет метаданные.
- [ ] Telemetry view показывает units, timestamp и accessible text alternative.
- [ ] Не подключены реальные motor/control commands.
- [ ] Mock, API contract и architecture ADR задокументированы.
- [ ] Финальный build, проверки keyboard, RTL, contrast и тесты выполнены.

[[15 - Hands-on Lab|Final lab]] · [[00 - Dashboard]]
