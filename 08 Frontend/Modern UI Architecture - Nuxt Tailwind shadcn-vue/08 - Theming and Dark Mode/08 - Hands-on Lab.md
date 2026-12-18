---
tags: [nuxt, tailwind, design-system, learning]
module: 8
---

# 08. Theming and Dark Mode — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[08 - Theory|Theory]] · [[08 - Under the Hood|Under the Hood]] · [[08 - Hands-on Lab|Hands-on Lab]] · [[08 - Production Best Practices|Production Best Practices]] · [[08 - Common Mistakes|Common Mistakes]] · [[08 - Interview Questions|Interview Questions]] · [[08 - Resources|Resources]] · [[08 - Checklist|Checklist]]

---

## Задание

1. Установи pnpm add @nuxtjs/color-mode; добавь модуль в modules и colorMode: { classSuffix: '' } в nuxt.config.ts.
2. Проверь существующий @custom-variant dark из shadcn CSS; не дублируй его.
3. Добавь переключатель Light/Dark/System с label; не меняй SSR markup на основании неизвестного mode.value.
4. Перезагрузи страницу в каждой теме, проверь modal и focus rings.
5. Добавь второй brand только переопределением semantic variables (stretch).

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```vue
<script setup lang="ts">
const mode = useColorMode()
</script>
<template>
  <label for="theme" class="text-sm">Theme</label>
  <ColorScheme placeholder="Theme loading" tag="span">
    <select id="theme" v-model="mode.preference" class="rounded border bg-background p-2">
      <option value="system">System</option>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
    </select>
  </ColorScheme>
</template>
```

## Приёмка

- Три режима доступны и сохраняются.
- После reload нет hydration warnings.
- Modal наследует тему; contrast проверен в обеих.
