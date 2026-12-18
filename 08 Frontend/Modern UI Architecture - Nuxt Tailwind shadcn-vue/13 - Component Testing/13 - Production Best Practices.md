---
tags: [nuxt, tailwind, design-system, learning]
module: 13
---

# 13. Component Testing — Production Best Practices

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[13 - Theory|Theory]] · [[13 - Under the Hood|Under the Hood]] · [[13 - Hands-on Lab|Hands-on Lab]] · [[13 - Production Best Practices|Production Best Practices]] · [[13 - Common Mistakes|Common Mistakes]] · [[13 - Interview Questions|Interview Questions]] · [[13 - Resources|Resources]] · [[13 - Checklist|Checklist]]

---

- Для stable tests используй deterministic mock fixtures.
- Тестируй error states и repeated clicks, не только happy path.
- Playwright тесты запускай с отключёнными внешними requests.
