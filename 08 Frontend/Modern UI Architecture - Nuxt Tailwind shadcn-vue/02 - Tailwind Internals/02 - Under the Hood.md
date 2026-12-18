---
tags: [nuxt, tailwind, design-system, learning]
module: 2
---

# 02. Tailwind Internals — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[02 - Theory|Theory]] · [[02 - Under the Hood|Under the Hood]] · [[02 - Hands-on Lab|Hands-on Lab]] · [[02 - Production Best Practices|Production Best Practices]] · [[02 - Common Mistakes|Common Mistakes]] · [[02 - Interview Questions|Interview Questions]] · [[02 - Resources|Resources]] · [[02 - Checklist|Checklist]]

---

Pipeline: scanner извлекает candidates → compiler сопоставляет candidates с темой/utility и variants → генерирует/упорядочивает rules → browser вычисляет cascade и layout. Arbitrary values работают при статически обнаружимой полной записи. Scoped Vue style проходит отдельную обработку: для @apply может понадобиться @reference на главный CSS-файл; лучше по возможности использовать variables.

DevTools: если класс есть в DOM, но правила нет — проверь detection; если правило перечёркнуто — cascade; если правило активно, но эффекта нет — computed value, layout, containing block.

```mermaid
flowchart LR
    A[Vue and TS files] --> B[Candidate scanner]
    B --> C[Utility compiler and theme]
    C --> D[CSS rules and layers]
    D --> E[Browser cascade and layout]
```
