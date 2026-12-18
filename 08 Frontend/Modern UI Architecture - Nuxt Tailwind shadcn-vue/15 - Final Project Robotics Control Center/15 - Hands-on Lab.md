---
tags: [nuxt, tailwind, design-system, learning]
module: 15
---

# 15. Final Project Robotics Control Center — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[15 - Theory|Theory]] · [[15 - Under the Hood|Under the Hood]] · [[15 - Hands-on Lab|Hands-on Lab]] · [[15 - Production Best Practices|Production Best Practices]] · [[15 - Common Mistakes|Common Mistakes]] · [[15 - Interview Questions|Interview Questions]] · [[15 - Resources|Resources]] · [[15 - Checklist|Checklist]]

---

## Задание

1. Заверши pages /, /devices, /logs; sidebar + mobile navigation. Используй Button, Card, Badge, Dialog, Table, Skeleton, Sonner/Toast согласно выбранному registry.
2. Mock API: GET /api/devices, GET /api/telemetry?deviceId=..., GET /api/logs, PATCH /api/devices/:id. Используй deterministic fixtures и контролируемый in-memory/local mock storage; не production persistence.
3. Chart: timestamp + voltage(V) + temperature(°C), отдельные шкалы/графики, текстовая сводка; для старта SVG или простая tabular view, затем charting package по выбору.
4. Добавь offline/stale/empty/error/no-permission mock cases, test initial load and retry. Проверь light/dark, 360 px, RTL, focus.
5. Stretch: отдельный ASP.NET Web API read-only endpoints + SignalR hub, server authz, https, DTO compatibility; не передавай secrets в runtimeConfig.public. Отдельный composable на client start/stop.
6. Запусти typecheck/build/tests, сделай screenshots и README. Запиши, что осталось до production.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
// shared/types/telemetry.ts
export type Telemetry = {
  deviceId: string
  sequence: number
  recordedAt: string // UTC ISO 8601
  voltageV: number
  temperatureC: number
}
export function mergeSample(previous: Telemetry | undefined, next: Telemetry) {
  if (previous && previous.deviceId !== next.deviceId)
    throw new Error('Device mismatch')
  return !previous || next.sequence > previous.sequence ? next : previous
}
// При reconnect получать новый snapshot: счётчик может сбрасываться после reboot.
// Production: sequence должен быть scoped к boot/session ID.
```

## Приёмка

- Работают три страницы и local mock API.
- Видны status, voltage, temperature и data freshness; формы и таблица работают.
- Выполнены проверки accessibility, typecheck, production build и E2E.
- Есть README/ADR и перечень оставшихся production задач; live backend не обязателен.
