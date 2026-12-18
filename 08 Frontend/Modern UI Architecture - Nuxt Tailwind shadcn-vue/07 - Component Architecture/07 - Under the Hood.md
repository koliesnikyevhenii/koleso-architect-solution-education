---
tags: [nuxt, tailwind, design-system, learning]
module: 7
---

# 07. Component Architecture — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[07 - Theory|Theory]] · [[07 - Under the Hood|Under the Hood]] · [[07 - Hands-on Lab|Hands-on Lab]] · [[07 - Production Best Practices|Production Best Practices]] · [[07 - Common Mistakes|Common Mistakes]] · [[07 - Interview Questions|Interview Questions]] · [[07 - Resources|Resources]] · [[07 - Checklist|Checklist]]

---

Vue compiler превращает template в render function; reactive dependencies определяют обновления. Props идут вниз, events вверх, slots позволяют parent передать функцию контента. VariantProps извлекает типы из конфигурации CVA. Vue attr fallthrough может направить class и events на root; при нескольких roots нужна явная политика. cn последним аргументом позволяет ограниченные overrides, но чрезмерная гибкость разрушает контракт.
