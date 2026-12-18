---
tags: [nuxt, tailwind, design-system, learning]
module: 14
---

# 14. Production Architecture and Performance — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[14 - Theory|Theory]] · [[14 - Under the Hood|Under the Hood]] · [[14 - Hands-on Lab|Hands-on Lab]] · [[14 - Production Best Practices|Production Best Practices]] · [[14 - Common Mistakes|Common Mistakes]] · [[14 - Interview Questions|Interview Questions]] · [[14 - Resources|Resources]] · [[14 - Checklist|Checklist]]

---

## Задание

1. pnpm build; запусти production preview. Сохрани CSS/JS sizes и Lighthouse report одного сценария.
2. Добавь график как отдельный lazy component; проверь network waterfall и layout shift.
3. Сделай error/retry state, чтобы недоступный API не ломал shell.
4. Оформи ADR: component ownership, tokens, SSR strategy, accessibility, CMS mapping и API security.
5. Добавь CI: frozen lockfile install → typecheck → unit → build → E2E. Проверь third-party licenses.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
// app/components/cms/componentRegistry.ts
// Конкретные компоненты создаются в рамках stretch-задания.
import { defineAsyncComponent } from 'vue'
export const cmsComponents = {
  metric: defineAsyncComponent(() => import('./CmsMetric.vue')),
  banner: defineAsyncComponent(() => import('./CmsBanner.vue')),
} as const
export type CmsAlias = keyof typeof cmsComponents
export function isCmsAlias(value: string): value is CmsAlias {
  return Object.prototype.hasOwnProperty.call(cmsComponents, value)
}
// Незнакомый alias → controlled fallback, а не произвольный import path.
```

## Приёмка

- Собран production build и сохранён baseline.
- CI pipeline описан и локально воспроизведён.
- Документированы trade-offs и CMS integration.
