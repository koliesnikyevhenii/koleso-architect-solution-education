---
tags: [nuxt, tailwind, design-system, learning]
module: 6
---

# 06. shadcn-vue Architecture — Production Best Practices

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[06 - Theory|Theory]] · [[06 - Under the Hood|Under the Hood]] · [[06 - Hands-on Lab|Hands-on Lab]] · [[06 - Production Best Practices|Production Best Practices]] · [[06 - Common Mistakes|Common Mistakes]] · [[06 - Interview Questions|Interview Questions]] · [[06 - Resources|Resources]] · [[06 - Checklist|Checklist]]

---

- Generated primitives в app/components/ui; domain wrappers вне ui.
- Review каждого registry item: imports, licenses, dependencies, scripts.
- Обновляй изолированно, сравнивай diff и запускай регрессионные тесты.
