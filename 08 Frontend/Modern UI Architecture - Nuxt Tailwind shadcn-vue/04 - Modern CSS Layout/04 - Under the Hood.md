---
tags: [nuxt, tailwind, design-system, learning]
module: 4
---

# 04. Modern CSS Layout — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[04 - Theory|Theory]] · [[04 - Under the Hood|Under the Hood]] · [[04 - Hands-on Lab|Hands-on Lab]] · [[04 - Production Best Practices|Production Best Practices]] · [[04 - Common Mistakes|Common Mistakes]] · [[04 - Interview Questions|Interview Questions]] · [[04 - Resources|Resources]] · [[04 - Checklist|Checklist]]

---

Grid track sizing учитывает intrinsic min-content и max-content; элемент с длинным текстом может расширять колонку. minmax(0,1fr) разрешает track сжиматься. Layout engine вычисляет размеры после cascade; container size queries требуют containment, чтобы потомок не определял одновременно размер родителя для своей же query. Sticky зависит от scroll container.
