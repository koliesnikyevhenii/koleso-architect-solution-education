---
tags: [nuxt, tailwind, design-system, learning]
module: 8
---

# 08. Theming and Dark Mode — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[08 - Theory|Theory]] · [[08 - Under the Hood|Under the Hood]] · [[08 - Hands-on Lab|Hands-on Lab]] · [[08 - Production Best Practices|Production Best Practices]] · [[08 - Common Mistakes|Common Mistakes]] · [[08 - Interview Questions|Interview Questions]] · [[08 - Resources|Resources]] · [[08 - Checklist|Checklist]]

---

SSR создаёт HTML до доступа к localStorage/matchMedia. Инициализационный скрипт color mode применяет класс как можно раньше; runtime updates меняют CSS variables. Нельзя читать localStorage в server setup. При multi-brand theme задавай data-brand на document до первой отрисовки либо передавай выбранный brand серверу через cookie/tenant config. Portals должны наследовать те же токены.
