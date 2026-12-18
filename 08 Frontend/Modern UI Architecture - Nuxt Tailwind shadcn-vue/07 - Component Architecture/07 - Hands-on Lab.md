---
tags: [nuxt, tailwind, design-system, learning]
module: 7
---

# 07. Component Architecture — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[07 - Theory|Theory]] · [[07 - Under the Hood|Under the Hood]] · [[07 - Hands-on Lab|Hands-on Lab]] · [[07 - Production Best Practices|Production Best Practices]] · [[07 - Common Mistakes|Common Mistakes]] · [[07 - Interview Questions|Interview Questions]] · [[07 - Resources|Resources]] · [[07 - Checklist|Checklist]]

---

## Задание

1. Выдели StatusBadge с variants online/offline/warning и readable label.
2. Сделай MetricCard с title, value slot, footer slot.
3. Сделай DeviceStatusCard, который принимает typed view model и использует shared components.
4. Добавь EmptyState для отсутствующих устройств и Skeleton для загрузки.
5. Составь matrix вариантов и напиши короткий component API review.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<script setup lang="ts">
import { cva, type VariantProps } from 'class-variance-authority'
const styles = cva('inline-flex rounded-full px-2 py-1 text-xs font-medium', {
  variants: { state: {
    online: 'bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100',
    offline: 'bg-muted text-muted-foreground',
    warning: 'bg-status-warning text-status-warning-fg'
  } },
  defaultVariants: { state: 'offline' }
})
type State = NonNullable<VariantProps<typeof styles>['state']>
const props = withDefaults(defineProps<{ state?: State }>(), { state: 'offline' })
</script>
<template><span :class="styles({ state: props.state })">{{ props.state }}</span></template>
```

## Приёмка

- Есть минимум два reusable shared components.
- Status variant имеет типизированный контракт.
- Feature компонент не дублирует стили primitives.
