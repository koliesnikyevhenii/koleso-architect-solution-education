---
tags: [nuxt, tailwind, design-system, learning]
module: 6
---

# 06. shadcn-vue Architecture — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[06 - Theory|Theory]] · [[06 - Under the Hood|Under the Hood]] · [[06 - Hands-on Lab|Hands-on Lab]] · [[06 - Production Best Practices|Production Best Practices]] · [[06 - Common Mistakes|Common Mistakes]] · [[06 - Interview Questions|Interview Questions]] · [[06 - Resources|Resources]] · [[06 - Checklist|Checklist]]

---

## Результат

Освоить Component Ownership и установить UI foundations.

## Концепции

shadcn-vue — коллекция исходников Vue-компонентов и CLI, а не только dependency с black-box API. Компоненты добавляются в проект и становятся частью твоего codebase. Это удобно для кастомизации, но обновления, security fixes и регрессии — ответственность команды. Reka UI отвечает за часть поведения; Tailwind — за presentation; shadcn-vue собирает их в готовую foundation.

Registry описывает файлы, dependencies и настройки. components.json определяет aliases, стиль и CSS entrypoint. В Nuxt проверь app/ layout и alias ~, чтобы CLI не записал компоненты за пределы ожидаемой директории. Изолируй generated primitives от feature/components.

Сравни с Vuetify/Nuxt UI: packaged library удобна централизованными upgrade, shadcn — ownership и точечной адаптацией. Выбор зависит от времени команды, design requirements и поддержки.

> [!tip] Переходи к практике
> После чтения выполни [[06 - Hands-on Lab]].
