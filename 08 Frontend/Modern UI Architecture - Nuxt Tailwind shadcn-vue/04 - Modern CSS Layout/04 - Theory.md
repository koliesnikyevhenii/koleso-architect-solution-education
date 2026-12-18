---
tags: [nuxt, tailwind, design-system, learning]
module: 4
---

# 04. Modern CSS Layout — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[04 - Theory|Theory]] · [[04 - Under the Hood|Under the Hood]] · [[04 - Hands-on Lab|Hands-on Lab]] · [[04 - Production Best Practices|Production Best Practices]] · [[04 - Common Mistakes|Common Mistakes]] · [[04 - Interview Questions|Interview Questions]] · [[04 - Resources|Resources]] · [[04 - Checklist|Checklist]]

---

## Результат

Сделать Bento Grid и компактные адаптивные карточки.

## Концепции

Flexbox — управление одной осью; Grid — двумерная раскладка. auto-fit + minmax создают гибкое число колонок, а col-span задаёт иерархию. Не меняй логический порядок элементов CSS ради визуального трюка: клавиатура и screen reader следуют DOM.

Container Queries решают проблему reusable cards: ширина sidebar card и основного dashboard может отличаться при одинаковом viewport. @container на родителе задаёт контекст, @md: на потомке выбирает layout по ширине контейнера. Для страницы по-прежнему полезны viewport breakpoints.

Layout stability: резервируй место под loading/chart, задавай min-w-0 там, где длинные значения ломают flex/grid, используй overflow-wrap для длинных идентификаторов.

> [!tip] Переходи к практике
> После чтения выполни [[04 - Hands-on Lab]].
