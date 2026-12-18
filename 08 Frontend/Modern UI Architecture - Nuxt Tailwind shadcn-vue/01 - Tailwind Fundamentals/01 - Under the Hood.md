---
tags: [nuxt, tailwind, design-system, learning]
module: 1
---

# 01. Tailwind Fundamentals — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[01 - Theory|Theory]] · [[01 - Under the Hood|Under the Hood]] · [[01 - Hands-on Lab|Hands-on Lab]] · [[01 - Production Best Practices|Production Best Practices]] · [[01 - Common Mistakes|Common Mistakes]] · [[01 - Interview Questions|Interview Questions]] · [[01 - Resources|Resources]] · [[01 - Checklist|Checklist]]

---

Vite запускает Tailwind на этапе сборки; browser получает обычный CSS. Utility-класс не является JS-компонентом и не требует runtime-движка. Preflight нормализует стандартные стили элементов; при интеграции legacy проверяй заголовки, списки и формы. Cascade решает конфликты по слоям, specificity и порядку деклараций, а не порядку слов в class.
