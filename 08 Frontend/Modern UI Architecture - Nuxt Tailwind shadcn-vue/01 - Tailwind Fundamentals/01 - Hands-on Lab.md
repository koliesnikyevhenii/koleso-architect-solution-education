---
tags: [nuxt, tailwind, design-system, learning]
module: 1
---

# 01. Tailwind Fundamentals — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[01 - Theory|Theory]] · [[01 - Under the Hood|Under the Hood]] · [[01 - Hands-on Lab|Hands-on Lab]] · [[01 - Production Best Practices|Production Best Practices]] · [[01 - Common Mistakes|Common Mistakes]] · [[01 - Interview Questions|Interview Questions]] · [[01 - Resources|Resources]] · [[01 - Checklist|Checklist]]

---

## Задание

1. Выполни инструкции из [[Nuxt-Tailwind-Setup]] и создай Nuxt 4 проект.
2. Создай app/layouts/default.vue и app/pages/index.vue. В app/app.vue используй NuxtLayout и NuxtPage.
3. Добавь header, nav, main, три карточки: устройства online, предупреждения, последние данные.
4. Проверь 360, 768, 1280 px, затем keyboard-only и зум 200%.
5. Выдели повторяемую карточку в компонент. Сделай git commit lab/01.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<template>
  <section class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
    <article v-for="n in 3" :key="n" class="rounded-xl border p-4">
      <h2 class="text-sm font-medium">Устройство {{ n }}</h2>
      <p class="mt-2 text-2xl font-semibold">Online</p>
      <button class="mt-3 rounded-md border px-3 py-2 focus-visible:ring-2">
        Подробнее
      </button>
    </article>
  </section>
</template>
```

## Приёмка

- Карточки отображаются без horizontal overflow на 360 px.
- Фокус различим, видны semantic landmarks.
- Записан ADR: почему utilities + Vue components.
