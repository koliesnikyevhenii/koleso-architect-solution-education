---
tags: [nuxt, tailwind, design-system, learning]
module: 11
---

# 11. Nuxt Integration SSR and Hydration — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[11 - Theory|Theory]] · [[11 - Under the Hood|Under the Hood]] · [[11 - Hands-on Lab|Hands-on Lab]] · [[11 - Production Best Practices|Production Best Practices]] · [[11 - Common Mistakes|Common Mistakes]] · [[11 - Interview Questions|Interview Questions]] · [[11 - Resources|Resources]] · [[11 - Checklist|Checklist]]

---

## Задание

1. Создай server/api/devices/index.get.ts и typed DTO в shared/types.
2. Используй useAsyncData('devices', ...) и обработай pending/error/empty.
3. Включи Pinia только для UI preferences/filter state (pnpm add pinia @pinia/nuxt + module).
4. Намеренно воспроизведи hydration mismatch через Math.random() в template, затем исправь.
5. Добавь ADR BFF vs direct API; подключение к реальному ASP.NET оставь optional (см. финальный модуль).

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
// server/api/devices/index.get.ts
export default defineEventHandler(() => [
  { id: 'rover-01', name: 'Rover', status: 'online', battery: 87 },
  { id: 'sensor-01', name: 'Sensor', status: 'offline', battery: 42 },
])
// В script setup страницы:
type Device = { id: string; name: string; status: string; battery: number }
const { data: devices, status, error, refresh } = await useAsyncData<Device[]>(
  'devices', () => $fetch('/api/devices'),
  { default: () => [] }
)
// status === 'pending' → skeleton; error → retry; devices.length === 0 → empty
```

## Приёмка

- SSR HTML содержит данные и нет hydration warnings.
- Mock API работает без внешнего backend.
- Документированы границы BFF, конфигурации и state.
