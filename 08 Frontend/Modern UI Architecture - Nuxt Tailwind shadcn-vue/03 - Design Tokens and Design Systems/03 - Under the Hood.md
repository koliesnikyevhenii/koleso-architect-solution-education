---
tags: [nuxt, tailwind, design-system, learning]
module: 3
---

# 03. Design Tokens and Design Systems — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[03 - Theory|Theory]] · [[03 - Under the Hood|Under the Hood]] · [[03 - Hands-on Lab|Hands-on Lab]] · [[03 - Production Best Practices|Production Best Practices]] · [[03 - Common Mistakes|Common Mistakes]] · [[03 - Interview Questions|Interview Questions]] · [[03 - Resources|Resources]] · [[03 - Checklist|Checklist]]

---

CSS custom properties наследуются, вычисляются в контексте элемента и могут быть переопределены у subtree. @theme inline позволяет utilities ссылаться на нужные CSS variables напрямую. Tailwind генерирует правила для используемых классов; значения переменных могут изменяться в browser без новой сборки. Отделяй font/spacing scale от runtime theme. Токены не заменяют документацию поведения.

```mermaid
flowchart TD
    A[Primitive palette] --> B[Semantic tokens]
    T[Theme override] --> B
    B --> C[UI utility classes]
    C --> D[Domain cards and forms]
```
