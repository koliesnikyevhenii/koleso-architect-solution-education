---
tags: [nuxt, tailwind, design-system, learning]
module: 7
---

# 07. Component Architecture — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[07 - Theory|Theory]] · [[07 - Under the Hood|Under the Hood]] · [[07 - Hands-on Lab|Hands-on Lab]] · [[07 - Production Best Practices|Production Best Practices]] · [[07 - Common Mistakes|Common Mistakes]] · [[07 - Interview Questions|Interview Questions]] · [[07 - Resources|Resources]] · [[07 - Checklist|Checklist]]

---

## Результат

Спроектировать reusable UI API и status variants.

## Концепции

Выделяй три уровня: primitive (Button, Badge), shared composition (EmptyState, MetricCard), domain feature (DeviceStatusCard). Primitive не знает про robot DTO. Feature преобразует DTO в view model и передаёт presentation props. Composition via slots лучше множества boolean flags, когда контент варьируется; props хороши для конечного набора вариантов.

CVA (Class Variance Authority) связывает variants и CSS classes, типизирует допустимые варианты; compoundVariants описывают комбинации, defaultVariants — значения по умолчанию. Atomic Design помогает обсуждать уровни, но не требует превращать структуру проекта в догму atoms/molecules.

Не создавай generic abstraction после первой карточки: дождись повторяемого требования. Стабильность component API важнее возможности настроить каждый CSS property.

> [!tip] Переходи к практике
> После чтения выполни [[07 - Hands-on Lab]].
