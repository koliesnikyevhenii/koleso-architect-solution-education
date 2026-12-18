---
tags: [nuxt, tailwind, design-system, learning]
module: 6
---

# 06. shadcn-vue Architecture — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[06 - Theory|Theory]] · [[06 - Under the Hood|Under the Hood]] · [[06 - Hands-on Lab|Hands-on Lab]] · [[06 - Production Best Practices|Production Best Practices]] · [[06 - Common Mistakes|Common Mistakes]] · [[06 - Interview Questions|Interview Questions]] · [[06 - Resources|Resources]] · [[06 - Checklist|Checklist]]

---

## Задание

1. Если ещё не было init в модуле Tokens, выполни Setup.
2. Добавь button, card, badge, dialog, dropdown-menu и skeleton.
3. Изучи исходники Button, DialogContent, их imports и cn helper.
4. Замени карточки и диалог на shadcn components, сохрани сопоставимый keyboard behavior.
5. Запиши ADR: ownership, upgrades, reviewer, upstream source. Сделай git diff.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```bash
# Из корня Nuxt проекта после init:
pnpm dlx shadcn-vue@latest add button card badge dialog dropdown-menu skeleton
# Проверь additions до merge:
git status --short
git diff -- app/assets/css/ app/components/ui/ package.json
pnpm build
```

## Приёмка

- Компоненты находятся внутри app/components/ui.
- Есть ADR процесса обновления.
- Диалог и карточки перенесены без regressions.
