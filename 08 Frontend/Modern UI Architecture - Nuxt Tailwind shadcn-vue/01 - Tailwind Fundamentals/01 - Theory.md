---
tags: [nuxt, tailwind, design-system, learning]
module: 1
---

# 01. Tailwind Fundamentals — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[01 - Theory|Theory]] · [[01 - Under the Hood|Under the Hood]] · [[01 - Hands-on Lab|Hands-on Lab]] · [[01 - Production Best Practices|Production Best Practices]] · [[01 - Common Mistakes|Common Mistakes]] · [[01 - Interview Questions|Interview Questions]] · [[01 - Resources|Resources]] · [[01 - Checklist|Checklist]]

---

## Результат

Создать адаптивную оболочку Robotics Control Center.

## Концепции

Utility-first — композиция мелких правил в разметке. Вместо поиска глобального .dashboard-card ты видишь spacing, border и typography рядом с компонентом. Повторение коротких utilities само по себе не дублирует CSS: одна сгенерированная декларация применяется везде. Повторяемое поведение и разметку стоит выделить в Vue-компонент, а не превращать каждый набор классов в @apply.

BEM задаёт глобальный контракт именования; CSS Modules локализуют классы; Vue scoped CSS добавляет атрибуты; Tailwind стандартизует значения. Все подходы могут сосуществовать. Для legacy Umbraco постепенно вводи utilities в изолированном feature, а не заменяй сразу все стили.

Mobile-first: без префикса задаётся базовый вид, md: и lg: переопределяют его при достижении ширины viewport. Состояния hover:, focus-visible:, disabled: задаются независимо от ширины. Семантика HTML остаётся обязательной.

> [!tip] Переходи к практике
> После чтения выполни [[01 - Hands-on Lab]].
