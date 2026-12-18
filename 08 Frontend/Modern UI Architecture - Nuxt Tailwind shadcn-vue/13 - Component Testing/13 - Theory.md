---
tags: [nuxt, tailwind, design-system, learning]
module: 13
---

# 13. Component Testing — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[13 - Theory|Theory]] · [[13 - Under the Hood|Under the Hood]] · [[13 - Hands-on Lab|Hands-on Lab]] · [[13 - Production Best Practices|Production Best Practices]] · [[13 - Common Mistakes|Common Mistakes]] · [[13 - Interview Questions|Interview Questions]] · [[13 - Resources|Resources]] · [[13 - Checklist|Checklist]]

---

## Результат

Построить проверяемую UI foundation и разумную test pyramid.

## Концепции

Vitest для pure functions и variant mapping, Vue Test Utils для isolates, Nuxt test-utils для компонентов с Nuxt context, Playwright для browser flow. Storybook — каталог состояний и sandbox компонентов, не обязательная замена E2E. Для Storybook выбирай поддерживаемую Vue 3/Vite интеграцию; Nuxt-specific features изолируй или mock. Проверяй не реализацию CSS-классов, а роли, имена, события, observable behavior.

Сценарии: status badge states; MetricCard slots; table filter; form validation; dialog close/focus restoration; theme switch. Visual regression уместна для layout/theme, но snapshots не доказывают accessibility или correctness. Разделяй быстрый unit run и browser run.

> [!tip] Переходи к практике
> После чтения выполни [[13 - Hands-on Lab]].
