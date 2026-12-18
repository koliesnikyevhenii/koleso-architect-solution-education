---
tags: [nuxt, tailwind, design-system, learning]
module: 3
---

# 03. Design Tokens and Design Systems — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[03 - Theory|Theory]] · [[03 - Under the Hood|Under the Hood]] · [[03 - Hands-on Lab|Hands-on Lab]] · [[03 - Production Best Practices|Production Best Practices]] · [[03 - Common Mistakes|Common Mistakes]] · [[03 - Interview Questions|Interview Questions]] · [[03 - Resources|Resources]] · [[03 - Checklist|Checklist]]

---

## Результат

Создать семантические токены с темами и правилами использования.

## Концепции

Design token — именованное решение дизайна. Primitive: оттенок, радиус, размер. Semantic: background, foreground, primary, destructive, muted. Component: button padding, card radius (вводится, если нужен независимый контракт). Компоненты должны выражать намерение, а не брендовый hex. Смена бренда меняет соответствие semantic → primitive, а не все Vue-файлы.

OKLCH хранит lightness, chroma, hue и удобен для построения согласованной палитры. Равная lightness не гарантирует WCAG contrast; измеряй реальные пары foreground/background, включая hover и disabled. Учитывай gamut и fallback в поддерживаемых браузерах.

В Umbraco Headless CMS редактор выбирает semantic variant из allowlist. Нельзя позволять произвольные CSS classes/HTML и считать это Design System.

> [!tip] Переходи к практике
> После чтения выполни [[03 - Hands-on Lab]].
