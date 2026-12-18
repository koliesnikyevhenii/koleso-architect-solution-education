---
tags: [nuxt, tailwind, design-system, learning]
module: 14
---

# 14. Production Architecture and Performance — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[14 - Theory|Theory]] · [[14 - Under the Hood|Under the Hood]] · [[14 - Hands-on Lab|Hands-on Lab]] · [[14 - Production Best Practices|Production Best Practices]] · [[14 - Common Mistakes|Common Mistakes]] · [[14 - Interview Questions|Interview Questions]] · [[14 - Resources|Resources]] · [[14 - Checklist|Checklist]]

---

Tree-shaking анализирует ESM exports и side effects; динамический namespace import может затруднить оптимизацию. Code splitting создаёт chunks по route/dynamic import. Hydration стоимость зависит от DOM, component count и runtime JS. Lazy widget не должен вызывать layout shift: skeleton резервирует размеры. Lighthouse lab data полезны для сравнения, полевые Core Web Vitals требуют actual RUM.
