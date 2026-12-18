---
tags: [nuxt, tailwind, design-system, learning]
module: 5
---

# 05. Headless UI and Reka UI — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[05 - Theory|Theory]] · [[05 - Under the Hood|Under the Hood]] · [[05 - Hands-on Lab|Hands-on Lab]] · [[05 - Production Best Practices|Production Best Practices]] · [[05 - Common Mistakes|Common Mistakes]] · [[05 - Interview Questions|Interview Questions]] · [[05 - Resources|Resources]] · [[05 - Checklist|Checklist]]

---

## Результат

Понять primitives и реализовать accessible modal.

## Концепции

Headless UI предоставляет поведение без жёстко заданного визуального оформления. Reka UI реализует Vue primitives для сложных widgets. Styled component libraries дают готовый дизайн и более короткий старт, но иногда требуют обходить их DOM/style contracts. Headless подход оставляет тебе ответственность за CSS и проверку accessibility.

Dialog — не просто div поверх экрана: нужен accessible name, focus management, закрытие с Escape, возврат фокуса и модальность. Portal переносит отображаемый DOM в другой участок документа; логические Vue relationships сохраняются. Для простого действия native button лучше сложного custom widget.

Controlled state (v-model:open) полезен при интеграции с async operation; uncontrolled состояние удобно для локальных случаев.

> [!tip] Переходи к практике
> После чтения выполни [[05 - Hands-on Lab]].
