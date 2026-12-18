---
tags: [nuxt, tailwind, design-system, learning]
module: 4
---

# 04. Modern CSS Layout — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[04 - Theory|Theory]] · [[04 - Under the Hood|Under the Hood]] · [[04 - Hands-on Lab|Hands-on Lab]] · [[04 - Production Best Practices|Production Best Practices]] · [[04 - Common Mistakes|Common Mistakes]] · [[04 - Interview Questions|Interview Questions]] · [[04 - Resources|Resources]] · [[04 - Checklist|Checklist]]

---

## Задание

1. Создай TelemetryOverview с широкой карточкой графика и двумя небольшими summary.
2. Создай DeviceCard с @container, внутри — stacked при узкой ширине и horizontal при широкой.
3. Размести одну карточку в sidebar, вторую в main на одном viewport.
4. Добавь длинный id и локализованные названия; исправь overflow.
5. Проверь отсутствие горизонтальной прокрутки страницы и последовательность Tab.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<template>
  <div class="grid min-w-0 gap-4 md:grid-cols-3">
    <article class="min-w-0 rounded-xl border p-4 md:col-span-2">
      <h2>Telemetry</h2>
      <div class="min-h-48">Chart placeholder</div>
    </article>
    <article class="@container min-w-0 rounded-xl border p-4">
      <div class="flex flex-col gap-2 @md:flex-row @md:items-center">
        <strong class="min-w-0 break-all">ESP32-ROVER-001</strong>
        <span>Online</span>
      </div>
    </article>
  </div>
</template>
```

## Приёмка

- Bento layout работает на 360–1440 px.
- DeviceCard меняет layout в зависимости от родителя.
- Длинный id не ломает страницу.
