---
tags: [nuxt, tailwind, design-system, learning]
module: 5
---

# 05. Headless UI and Reka UI — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[05 - Theory|Theory]] · [[05 - Under the Hood|Under the Hood]] · [[05 - Hands-on Lab|Hands-on Lab]] · [[05 - Production Best Practices|Production Best Practices]] · [[05 - Common Mistakes|Common Mistakes]] · [[05 - Interview Questions|Interview Questions]] · [[05 - Resources|Resources]] · [[05 - Checklist|Checklist]]

---

Primitive связывает Trigger, Content и Close через предоставленный context; обрабатывает события и state attributes. Portal помогает избежать clipping/stacking контекстов, но наследование CSS variables зависит от DOM: custom theme под контейнером может не наследоваться портальным контентом. Focus trap не является authorization: сервер всё равно проверяет операцию.
