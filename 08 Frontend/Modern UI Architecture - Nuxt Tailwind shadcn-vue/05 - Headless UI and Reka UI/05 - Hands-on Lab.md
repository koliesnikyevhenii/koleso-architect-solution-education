---
tags: [nuxt, tailwind, design-system, learning]
module: 5
---

# 05. Headless UI and Reka UI — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[05 - Theory|Theory]] · [[05 - Under the Hood|Under the Hood]] · [[05 - Hands-on Lab|Hands-on Lab]] · [[05 - Production Best Practices|Production Best Practices]] · [[05 - Common Mistakes|Common Mistakes]] · [[05 - Interview Questions|Interview Questions]] · [[05 - Resources|Resources]] · [[05 - Checklist|Checklist]]

---

## Задание

1. Установи reka-ui, если ещё нет в generated dependencies.
2. Сделай Reka Dialog для просмотра сведений об ESP32 (без отправки команды на реальное устройство).
3. Добавь accessible title/description, Escape и close control.
4. Зафиксируй до/после последовательность Tab и возврат фокуса к trigger.
5. Сравни исходник с generated shadcn Dialog в следующем модуле.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<script setup lang="ts">
import { DialogRoot, DialogTrigger, DialogPortal, DialogOverlay,
  DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
const open = ref(false)
</script>
<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger class="rounded border px-3 py-2">Details</DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 bg-black/50" />
      <DialogContent class="fixed left-1/2 top-1/2 w-[min(90vw,28rem)]
          -translate-x-1/2 -translate-y-1/2 rounded-xl bg-background p-5 text-foreground shadow-lg">
        <DialogTitle class="text-lg font-semibold">Device details</DialogTitle>
        <DialogDescription>Read-only telemetry overview</DialogDescription>
        <DialogClose class="mt-4 rounded border px-3 py-2">Close</DialogClose>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
```

## Приёмка

- Dialog открывается и закрывается с клавиатуры.
- Фокус возвращается на trigger.
- Есть accessible title и контрастная индикация фокуса.
