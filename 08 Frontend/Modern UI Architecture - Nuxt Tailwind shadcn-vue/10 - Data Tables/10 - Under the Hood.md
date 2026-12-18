---
tags: [nuxt, tailwind, design-system, learning]
module: 10
---

# 10. Data Tables — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[10 - Theory|Theory]] · [[10 - Under the Hood|Under the Hood]] · [[10 - Hands-on Lab|Hands-on Lab]] · [[10 - Production Best Practices|Production Best Practices]] · [[10 - Common Mistakes|Common Mistakes]] · [[10 - Interview Questions|Interview Questions]] · [[10 - Resources|Resources]] · [[10 - Checklist|Checklist]]

---

TanStack строит row models по цепочке core → filtering → sorting → pagination (при включении соответствующих features). Controlled state и on*Change позволяют управлять данными снаружи; callbacks могут передать value или updater. При server-side режимах query меняет API request, ответ содержит total count, UI не должен повторно сортировать текущую страницу. Гонки requests устраняй cancellation или request sequence.
