---
tags: [nuxt, tailwind, design-system, learning]
module: 2
---

# 02. Tailwind Internals — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[02 - Theory|Theory]] · [[02 - Under the Hood|Under the Hood]] · [[02 - Hands-on Lab|Hands-on Lab]] · [[02 - Production Best Practices|Production Best Practices]] · [[02 - Common Mistakes|Common Mistakes]] · [[02 - Interview Questions|Interview Questions]] · [[02 - Resources|Resources]] · [[02 - Checklist|Checklist]]

---

## Результат

Разобраться в генерации CSS, каскаде и диагностике отсутствующих классов.

## Концепции

Tailwind v4 использует CSS-first configuration: @import подключает Tailwind, @theme определяет переменные, связанные с utilities, @utility расширяет язык utilities, @source добавляет источники. CSS variables работают и в обычном CSS. Не переносить механически tailwind.config.js из v3.

Scanner читает текст, не вычисляет Vue expressions. Строка bg-${color}-500 не гарантирует генерацию соответствующего правила. Маппинг конечных значений позволяет явно знать множество возможных классов. Для непрерывных чисел, например ширины battery bar, используй style binding с валидированным числом.

Cascade Layers определяют приоритеты base/components/utilities. Обычные unlayered declarations обычно сильнее normal declarations внутри layers; для important порядок слоёв обратный.

> [!tip] Переходи к практике
> После чтения выполни [[02 - Hands-on Lab]].
