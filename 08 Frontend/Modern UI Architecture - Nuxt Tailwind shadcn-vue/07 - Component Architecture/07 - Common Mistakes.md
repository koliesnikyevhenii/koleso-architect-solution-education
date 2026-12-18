---
tags: [nuxt, tailwind, design-system, learning]
module: 7
---

# 07. Component Architecture — Common Mistakes

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[07 - Theory|Theory]] · [[07 - Under the Hood|Under the Hood]] · [[07 - Hands-on Lab|Hands-on Lab]] · [[07 - Production Best Practices|Production Best Practices]] · [[07 - Common Mistakes|Common Mistakes]] · [[07 - Interview Questions|Interview Questions]] · [[07 - Resources|Resources]] · [[07 - Checklist|Checklist]]

---

- 20 boolean props вместо одного variant enum.
- Один монолитный DashboardCard со всеми типами контента.
- Дублировать backend DTO во всех primitive components.

## Практика диагностики

Воспроизведи один из дефектов, сохрани причину, исправление и способ регрессионной проверки.
