---
tags: [nuxt, tailwind, design-system, learning]
module: 10
---

# 10. Data Tables — Production Best Practices

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[10 - Theory|Theory]] · [[10 - Under the Hood|Under the Hood]] · [[10 - Hands-on Lab|Hands-on Lab]] · [[10 - Production Best Practices|Production Best Practices]] · [[10 - Common Mistakes|Common Mistakes]] · [[10 - Interview Questions|Interview Questions]] · [[10 - Resources|Resources]] · [[10 - Checklist|Checklist]]

---

- Сортируй числовые значения как числа, форматируй только для вывода.
- На server allowlist sort columns; ограничивай pageSize.
- При фильтрации сбрасывай page index; debouncing для remote search.
