---
tags: [nuxt, tailwind, design-system, learning]
module: 10
---

# 10. Data Tables — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[10 - Theory|Theory]] · [[10 - Under the Hood|Under the Hood]] · [[10 - Hands-on Lab|Hands-on Lab]] · [[10 - Production Best Practices|Production Best Practices]] · [[10 - Common Mistakes|Common Mistakes]] · [[10 - Interview Questions|Interview Questions]] · [[10 - Resources|Resources]] · [[10 - Checklist|Checklist]]

---

## Результат

Реализовать таблицу устройств с sorting, filtering, pagination и empty state.

## Концепции

TanStack Table — headless table engine: data + column definitions + state → row model. Сам engine не определяет markup и внешний вид, поэтому удобно использовать shadcn Table. Для нескольких сотен маленьких записей client sorting/filtering достаточно; для большого каталога и server-side permissions используй server pagination/sorting/filtering. Не совмещай manualPagination с локальной фильтрацией только текущей страницы без явного объяснения.

Stable row id нужен для selection; index меняется при сортировке. URL query хранит shareable filter/sort/page, но не секреты. Выделяй status badges, читаемые units и timestamps. Native table подходит для обычных данных; ARIA grid требует особой модели keyboard navigation.

> [!tip] Переходи к практике
> После чтения выполни [[10 - Hands-on Lab]].
