---
tags: [nuxt, tailwind, design-system, learning]
module: 12
---

# 12. Accessibility WCAG 2.2 AA — Under the Hood

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[12 - Theory|Theory]] · [[12 - Under the Hood|Under the Hood]] · [[12 - Hands-on Lab|Hands-on Lab]] · [[12 - Production Best Practices|Production Best Practices]] · [[12 - Common Mistakes|Common Mistakes]] · [[12 - Interview Questions|Interview Questions]] · [[12 - Resources|Resources]] · [[12 - Checklist|Checklist]]

---

Accessible name вычисляется из HTML/ARIA отношений: label, button text, aria-label. aria-describedby добавляет описание. Screen readers используют accessibility tree, не визуальный DOM. Keyboard navigation следует DOM ordering; tabindex>0 ломает предсказуемость. Live regions сообщают изменения по правилам polite/assertive; чрезмерные announcements перегружают пользователя. Reduced-motion предпочтение должно отключать необязательную анимацию.
