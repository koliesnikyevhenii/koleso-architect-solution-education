---
tags: [nuxt, tailwind, design-system, learning]
module: 12
---

# 12. Accessibility WCAG 2.2 AA — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[12 - Theory|Theory]] · [[12 - Under the Hood|Under the Hood]] · [[12 - Hands-on Lab|Hands-on Lab]] · [[12 - Production Best Practices|Production Best Practices]] · [[12 - Common Mistakes|Common Mistakes]] · [[12 - Interview Questions|Interview Questions]] · [[12 - Resources|Resources]] · [[12 - Checklist|Checklist]]

---

## Задание

1. Начни с keyboard-only: Tab, Shift+Tab, Enter, Space, Escape; проверь modal и dropdown.
2. Проверь screen reader на Windows (NVDA) или macOS (VoiceOver), accessible name каждого icon-only action.
3. Проверь contrast light/dark, 200% zoom, 320 CSS px reflow (для таблицы возможен локальный scroll).
4. Проверь Hebrew RTL и prefers-reduced-motion.
5. Запусти axe и вручную отработай найденные проблемы. Зафиксируй criterion, reproduction, fix, evidence.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<script setup lang="ts">
import { RefreshCw } from 'lucide-vue-next'
const props = defineProps<{ pending: boolean; statusText: string }>()
const emit = defineEmits<{ refresh: [] }>()
</script>
<template>
  <button type="button" aria-label="Refresh device list"
    :disabled="props.pending" @click="emit('refresh')"
    class="inline-flex size-10 items-center justify-center rounded-md border focus-visible:ring-2">
    <RefreshCw aria-hidden="true" class="size-4" />
  </button>
  <p role="status" class="text-sm">{{ statusText }}</p>
</template>
```

## Приёмка

- Keyboard audit пройден.
- Есть список ручных и автоматических findings с fixes.
- RTL и zoom проверены; статус не кодируется только цветом.
