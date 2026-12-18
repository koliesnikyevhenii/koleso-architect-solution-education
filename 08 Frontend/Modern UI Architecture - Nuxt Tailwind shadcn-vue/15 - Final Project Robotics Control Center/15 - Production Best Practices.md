---
tags: [nuxt, tailwind, design-system, learning]
module: 15
---

# 15. Final Project Robotics Control Center — Production Best Practices

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[15 - Theory|Theory]] · [[15 - Under the Hood|Under the Hood]] · [[15 - Hands-on Lab|Hands-on Lab]] · [[15 - Production Best Practices|Production Best Practices]] · [[15 - Common Mistakes|Common Mistakes]] · [[15 - Interview Questions|Interview Questions]] · [[15 - Resources|Resources]] · [[15 - Checklist|Checklist]]

---

- Mock mode включён по умолчанию, real integration отдельная конфигурация.
- Подпиши data freshness и единицы; не выдавай устаревшие telemetry за live.
- Не отправляй физические команды; безопасность аппаратуры вне этого курса.
