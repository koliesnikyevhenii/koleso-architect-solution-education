---
tags: [nuxt, tailwind, design-system, learning]
module: 12
---

# 12. Accessibility WCAG 2.2 AA — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[12 - Theory|Theory]] · [[12 - Under the Hood|Under the Hood]] · [[12 - Hands-on Lab|Hands-on Lab]] · [[12 - Production Best Practices|Production Best Practices]] · [[12 - Common Mistakes|Common Mistakes]] · [[12 - Interview Questions|Interview Questions]] · [[12 - Resources|Resources]] · [[12 - Checklist|Checklist]]

---

## Результат

Проверить dashboard для keyboard, screen reader, zoom и RTL.

## Концепции

WCAG 2.2 AA включает требования Perceivable, Operable, Understandable, Robust. Используй native controls, headings, region landmarks. Обычному тексту нужен contrast ratio 4.5:1 (крупному 3:1), важным нетекстовым UI границам/индикаторам — 3:1 при применимости критерия. 24×24 CSS px minimum target size имеет исключения; удобные touch targets лучше проектировать крупнее. Focus Not Obscured требует, чтобы keyboard focus не был полностью скрыт author-created content.

Status не только цвет: label + icon/text. Для live telemetry не объявляй каждое изменение screen reader; используй summary updates или user-requested refresh. Toast не заменяет постоянную ошибку. Для Hebrew в проектах Umbraco применяй dir=rtl, logical spacing и проверяй порядок навигации.

> [!tip] Переходи к практике
> После чтения выполни [[12 - Hands-on Lab]].
