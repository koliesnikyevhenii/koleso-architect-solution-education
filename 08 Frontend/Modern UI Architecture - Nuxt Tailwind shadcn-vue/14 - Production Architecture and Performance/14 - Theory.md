---
tags: [nuxt, tailwind, design-system, learning]
module: 14
---

# 14. Production Architecture and Performance — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[14 - Theory|Theory]] · [[14 - Under the Hood|Under the Hood]] · [[14 - Hands-on Lab|Hands-on Lab]] · [[14 - Production Best Practices|Production Best Practices]] · [[14 - Common Mistakes|Common Mistakes]] · [[14 - Interview Questions|Interview Questions]] · [[14 - Resources|Resources]] · [[14 - Checklist|Checklist]]

---

## Результат

Оценить готовность проекта к production и сформулировать стандарты команды.

## Концепции

Performance оценивай по измерениям. CSS bundle зависит от используемых candidates, JS bundle — от imports, dependencies, code splitting и tree-shaking. Tailwind utility CSS не гарантирует маленький JS. Heavy charts разделяй lazy-loading и placeholder; не загружай все icons/locale packs. Проверяй LCP, INP, CLS по реальным пользовательским сценариям, dev build не равен production.

Разделяй app/components/ui, shared, domain components, composables и server/API. Для Umbraco Block Grid mapping alias → Vue component фиксирует CMS contract; allowlist пропов и semantic variants предотвращают непредсказуемый layout. Не вставляй HTML от CMS без sanitization и доверенной политики.

Security: secrets в server runtimeConfig, authz на API, cookies с подходящими флагами, CSRF mitigation для cookie-auth mutating requests, CSP по реальным ресурсам. Не считать UI feature flags авторизацией.

> [!tip] Переходи к практике
> После чтения выполни [[14 - Hands-on Lab]].
