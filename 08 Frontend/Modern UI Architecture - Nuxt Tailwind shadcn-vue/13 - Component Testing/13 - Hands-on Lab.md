---
tags: [nuxt, tailwind, design-system, learning]
module: 13
---

# 13. Component Testing — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[13 - Theory|Theory]] · [[13 - Under the Hood|Under the Hood]] · [[13 - Hands-on Lab|Hands-on Lab]] · [[13 - Production Best Practices|Production Best Practices]] · [[13 - Common Mistakes|Common Mistakes]] · [[13 - Interview Questions|Interview Questions]] · [[13 - Resources|Resources]] · [[13 - Checklist|Checklist]]

---

## Задание

1. Добавь -D vitest @vue/test-utils happy-dom @nuxt/test-utils @playwright/test; проверь peer deps по Setup.
2. Настрой unit project (Vue plugin либо Nuxt test-utils для компонентов, которым нужен app context).
3. Напиши pure test mapping и component test StatusBadge.
4. Настрой Playwright с webServer (pnpm dev) и проверь dashboard, search, dialog, edit form.
5. Stretch: настроить Storybook для pure Vue UI и stories light/dark/loading/error; axe-playwright audit.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
// tests/e2e/dashboard.spec.ts
import { test, expect } from '@playwright/test'
test('opens and closes device details with keyboard', async ({ page }) => {
  await page.goto('/')
  const trigger = page.getByRole('button', { name: 'Details' }).first()
  await trigger.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).not.toBeVisible()
  await expect(trigger).toBeFocused()
})
```

## Приёмка

- Есть unit/component tests и минимум три E2E сценария.
- Тесты воспроизводимы на чистом mock data.
- Выбранный UI API документирован stories или Markdown matrix.
