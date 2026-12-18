---
tags: [nuxt, tailwind, design-system, learning]
module: 2
---

# 02. Tailwind Internals — Interview Questions

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[02 - Theory|Theory]] · [[02 - Under the Hood|Under the Hood]] · [[02 - Hands-on Lab|Hands-on Lab]] · [[02 - Production Best Practices|Production Best Practices]] · [[02 - Common Mistakes|Common Mistakes]] · [[02 - Interview Questions|Interview Questions]] · [[02 - Resources|Resources]] · [[02 - Checklist|Checklist]]

---

### Почему динамический класс не появляется?

Сначала ответь самостоятельно.

> [!note]- Ответ для самопроверки
> Scanner не исполняет expressions; нужны статические candidates.

### Что делает @theme?

Сначала ответь самостоятельно.

> [!note]- Ответ для самопроверки
> Регистрирует theme variables, из которых строятся соответствующие utilities.

### Как проверить, на каком этапе ошибка?

Сначала ответь самостоятельно.

> [!note]- Ответ для самопроверки
> DOM → CSS rules → computed styles → layout.
