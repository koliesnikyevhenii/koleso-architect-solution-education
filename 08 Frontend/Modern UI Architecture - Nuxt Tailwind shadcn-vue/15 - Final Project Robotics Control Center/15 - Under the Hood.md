---
tags: [nuxt, tailwind, design-system, learning]
module: 15
---

# 15. Final Project Robotics Control Center — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[15 - Theory|Theory]] · [[15 - Under the Hood|Under the Hood]] · [[15 - Hands-on Lab|Hands-on Lab]] · [[15 - Production Best Practices|Production Best Practices]] · [[15 - Common Mistakes|Common Mistakes]] · [[15 - Interview Questions|Interview Questions]] · [[15 - Resources|Resources]] · [[15 - Checklist|Checklist]]

---

SignalR connection жизненный цикл: start → connected → reconnecting → reconnected/closed. Automatic reconnect не гарантирует replay сообщений и не устраняет необходимость retry initial start. При уходе со страницы останови connection и обработчики. High-frequency telemetry агрегируй/buffer для UI и chart; не перерисовывай таблицу на каждый sensor tick. API contract отдели от protocol, чтобы mock и live transport имели общую view model.

```mermaid
flowchart TD
    A[Dashboard and feature components] --> B[Typed composables]
    B --> C[Nuxt server API or BFF]
    C --> D[Mock provider default]
    C --> E[ASP.NET API optional]
    E --> F[SignalR optional]
    F --> B
    T[Design tokens and UI primitives] --> A
```
