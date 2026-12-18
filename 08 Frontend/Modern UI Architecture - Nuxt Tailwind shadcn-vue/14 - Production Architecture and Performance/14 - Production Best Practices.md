---
tags: [nuxt, tailwind, design-system, learning]
module: 14
---

# 14. Production Architecture and Performance — Production Best Practices

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[14 - Theory|Theory]] · [[14 - Under the Hood|Under the Hood]] · [[14 - Hands-on Lab|Hands-on Lab]] · [[14 - Production Best Practices|Production Best Practices]] · [[14 - Common Mistakes|Common Mistakes]] · [[14 - Interview Questions|Interview Questions]] · [[14 - Resources|Resources]] · [[14 - Checklist|Checklist]]

---

- Выбери измеримый budget и отслеживай regression, не придумывай universal KB target.
- Не загружай chart data/JS на route, где график не нужен.
- CI проверяет lockfile, typecheck, accessibility smoke и E2E.
