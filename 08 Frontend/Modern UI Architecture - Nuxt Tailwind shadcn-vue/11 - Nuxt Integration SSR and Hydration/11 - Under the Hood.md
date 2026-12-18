---
tags: [nuxt, tailwind, design-system, learning]
module: 11
---

# 11. Nuxt Integration SSR and Hydration — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[11 - Theory|Theory]] · [[11 - Under the Hood|Under the Hood]] · [[11 - Hands-on Lab|Hands-on Lab]] · [[11 - Production Best Practices|Production Best Practices]] · [[11 - Common Mistakes|Common Mistakes]] · [[11 - Interview Questions|Interview Questions]] · [[11 - Resources|Resources]] · [[11 - Checklist|Checklist]]

---

При первом SSR useAsyncData запускает handler, result сериализуется в payload, клиент использует его при hydration. Key определяет shared cached state; согласовывай options при одинаковом ключе. Нельзя хранить per-user state в module-scope server singleton: requests могут разделить данные. API proxy передаёт только необходимые headers и проверяет допустимый URL; не проксируй произвольные внешние адреса.

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Nuxt SSR
    participant A as API
    B->>N: Request page
    N->>A: Fetch devices
    A-->>N: Data
    N-->>B: HTML and payload
    Note over B: Hydrate initial data
    B->>A: Subsequent user request via BFF
```
