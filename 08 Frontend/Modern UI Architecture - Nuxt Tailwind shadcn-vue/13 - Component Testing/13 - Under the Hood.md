---
tags: [nuxt, tailwind, design-system, learning]
module: 13
---

# 13. Component Testing — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[13 - Theory|Theory]] · [[13 - Under the Hood|Under the Hood]] · [[13 - Hands-on Lab|Hands-on Lab]] · [[13 - Production Best Practices|Production Best Practices]] · [[13 - Common Mistakes|Common Mistakes]] · [[13 - Interview Questions|Interview Questions]] · [[13 - Resources|Resources]] · [[13 - Checklist|Checklist]]

---

Vitest исполняет tests в JS runtime; jsdom/happy-dom моделируют DOM, но не настоящий layout. Playwright управляет реальным browser, проверяет role-based locators и keyboard. Устойчивые assertions используют auto-wait вместо sleep. Storybook stories отображают props и events в явных состояниях, полезны для review изменений registry components.
