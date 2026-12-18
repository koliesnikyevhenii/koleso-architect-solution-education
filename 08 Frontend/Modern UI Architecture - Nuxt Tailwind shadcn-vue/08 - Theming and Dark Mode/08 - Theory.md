---
tags: [nuxt, tailwind, design-system, learning]
module: 8
---

# 08. Theming and Dark Mode — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[08 - Theory|Theory]] · [[08 - Under the Hood|Under the Hood]] · [[08 - Hands-on Lab|Hands-on Lab]] · [[08 - Production Best Practices|Production Best Practices]] · [[08 - Common Mistakes|Common Mistakes]] · [[08 - Interview Questions|Interview Questions]] · [[08 - Resources|Resources]] · [[08 - Checklist|Checklist]]

---

## Результат

Поддержать light/dark/system theme без лишней hydration рассинхронизации.

## Концепции

Тема — выбор semantic token values, а не набор dark классов в каждом компоненте. CSS custom properties и селектор .dark на html позволяют theme менять presentation, сохраняя одинаковые DOM и data. Tailwind dark variant нужен там, где одного токена недостаточно. System mode использует prefers-color-scheme; пользовательский выбор имеет приоритет.

Для Nuxt разумно применить @nuxtjs/color-mode, настроив classSuffix, чтобы html получил dark, а не dark-mode (если CSS ожидает .dark). На server значение пользовательской темы может быть неизвестно. Визуальные изменения лучше оставлять CSS, а контент, зависящий от browser preference, рендерить через предусмотренный компонент ColorScheme или после mount.

> [!tip] Переходи к практике
> После чтения выполни [[08 - Hands-on Lab]].
