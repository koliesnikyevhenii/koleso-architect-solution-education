---
tags: [nuxt, tailwind, design-system, learning]
module: 3
---

# 03. Design Tokens and Design Systems — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[03 - Theory|Theory]] · [[03 - Under the Hood|Under the Hood]] · [[03 - Hands-on Lab|Hands-on Lab]] · [[03 - Production Best Practices|Production Best Practices]] · [[03 - Common Mistakes|Common Mistakes]] · [[03 - Interview Questions|Interview Questions]] · [[03 - Resources|Resources]] · [[03 - Checklist|Checklist]]

---

## Задание

1. После shadcn init (см. Setup) найди токены в сгенерированном CSS; не создавай дубликат main.css.
2. Определи background, foreground, card, primary, border, ring и status-warning пары.
3. Замени raw colors из Lab 02 на semantic utilities.
4. Создай таблицу «token / purpose / allowed use / contrast» в своей заметке.
5. Проверь светлую и тёмную палитру и добавь ADR о CMS variants.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```css
/* Фрагмент для существующего theme CSS, не замена всему файлу. */
:root {
  --status-warning: oklch(0.93 0.09 90);
  --status-warning-fg: oklch(0.30 0.06 70);
}
.dark {
  --status-warning: oklch(0.36 0.07 85);
  --status-warning-fg: oklch(0.94 0.07 90);
}
@theme inline {
  --color-status-warning: var(--status-warning);
  --color-status-warning-fg: var(--status-warning-fg);
}
/* Use: bg-status-warning text-status-warning-fg */
```

## Приёмка

- Семантические токены применены минимум в трёх компонентах.
- Измерен contrast 4.5:1 для обычного текста (или документировано применимое исключение).
- Новый бренд не требует правок feature-компонентов.
