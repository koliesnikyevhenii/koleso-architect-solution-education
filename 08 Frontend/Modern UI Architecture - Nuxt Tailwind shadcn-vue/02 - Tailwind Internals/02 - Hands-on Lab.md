---
tags: [nuxt, tailwind, design-system, learning]
module: 2
---

# 02. Tailwind Internals — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[02 - Theory|Theory]] · [[02 - Under the Hood|Under the Hood]] · [[02 - Hands-on Lab|Hands-on Lab]] · [[02 - Production Best Practices|Production Best Practices]] · [[02 - Common Mistakes|Common Mistakes]] · [[02 - Interview Questions|Interview Questions]] · [[02 - Resources|Resources]] · [[02 - Checklist|Checklist]]

---

## Задание

1. На карточке статуса сделай намеренно ошибочный динамический класс. Найди отсутствие CSS rule в DevTools.
2. Замени его статическим отображением enum → class.
3. Добавь в главный CSS custom utility для tabular telemetry numbers, проверь variant.
4. Создай scoped style с CSS variable. Сравни с @apply и @reference.
5. Собери production, проверь размер CSS и опиши различие build-time vs runtime.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<script setup lang="ts">
type Status = 'online' | 'offline' | 'warning'
const props = defineProps<{ status: Status; battery: number }>()
const variants: Record<Status, string> = {
  online: 'bg-green-100 text-green-900',
  offline: 'bg-gray-100 text-gray-900',
  warning: 'bg-amber-100 text-amber-900',
}
const percent = computed(() => Number.isFinite(props.battery)
  ? Math.max(0, Math.min(100, props.battery)) : 0)
</script>
<template>
  <span :class="variants[status]">{{ status }}</span>
  <div class="h-2 rounded bg-gray-200">
    <div class="h-full rounded bg-green-600" :style="{ width: percent + '%' }" />
  </div>
</template>
```

## Приёмка

- Воспроизведён и исправлен missing utility.
- Объяснено различие @theme и :root.
- Сохранён baseline CSS.
