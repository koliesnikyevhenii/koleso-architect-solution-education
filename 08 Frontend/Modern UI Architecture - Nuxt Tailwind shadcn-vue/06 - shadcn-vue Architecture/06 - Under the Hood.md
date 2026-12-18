---
tags: [nuxt, tailwind, design-system, learning]
module: 6
---

# 06. shadcn-vue Architecture — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[06 - Theory|Theory]] · [[06 - Under the Hood|Under the Hood]] · [[06 - Hands-on Lab|Hands-on Lab]] · [[06 - Production Best Practices|Production Best Practices]] · [[06 - Common Mistakes|Common Mistakes]] · [[06 - Interview Questions|Interview Questions]] · [[06 - Resources|Resources]] · [[06 - Checklist|Checklist]]

---

CLI скачивает registry item и добавляет исходники и зависимости; после этого обычный Vite/Nuxt compiler собирает Vue SFC. cn() обычно сочетает clsx для условных классов и tailwind-merge для известных конфликтов utilities. tailwind-merge не заменяет browser cascade; собственные utilities могут требовать настройки. Обновление компонента = осознанный diff, не просто npm update.

```mermaid
flowchart TD
    R[Registry item] --> C[CLI]
    C --> S[Owned Vue source]
    U[Reka UI behavior] --> S
    T[Tailwind styling] --> S
    S --> F[Feature wrapper]
```
