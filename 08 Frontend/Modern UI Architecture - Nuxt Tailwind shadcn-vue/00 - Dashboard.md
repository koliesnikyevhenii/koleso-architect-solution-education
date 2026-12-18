---
tags: [nuxt, tailwind, design-system, learning]
type: course
status: not-started
level: senior
estimated_hours: 24
---

# Modern UI Architecture — Nuxt, Tailwind CSS & shadcn-vue

> [!abstract] Цель курса
> Senior / Lead: научиться проектировать доступную, сопровождаемую и тематизируемую UI foundation на Nuxt, Vue и Tailwind. Практический результат — Robotics Control Center с mock API.

**Уровень:** Senior / Tech Lead. **Объём:** 23 ч 50 мин базового маршрута. **Срок:** 3 недели. Ориентир 30% чтение / 70% практика. Stretch-сценарии (реальный ASP.NET backend, SignalR, Storybook и brand variants) могут потребовать дополнительного времени.

## Начать

1. [[Nuxt-Tailwind-Setup]] — инструменты, совместимость и генерация проекта.
2. [[Robotics-Project-Blueprint]] — scope, архитектура, данные и критерии приёмки.
3. [[UI-Architecture-ADR-Template]] — шаблон архитектурных решений.

## Roadmap

- Неделя 1: Foundations (01–05), около 7 ч 30 мин.
- Неделя 2: UI system и features (06–10), около 7 ч 30 мин.
- Неделя 3: Nuxt integration, accessibility, testing, production и final (11–15), около 8 ч 50 мин.

| # | Модуль | Минуты | Материалы |
| --- | --- | ---: | --- |
| 01 | Tailwind Fundamentals | 90 | [[01 - Theory\|Читать]] · [[01 - Hands-on Lab\|Практика]] · [[01 - Checklist\|Приёмка]] |
| 02 | Tailwind Internals | 90 | [[02 - Theory\|Читать]] · [[02 - Hands-on Lab\|Практика]] · [[02 - Checklist\|Приёмка]] |
| 03 | Design Tokens and Design Systems | 90 | [[03 - Theory\|Читать]] · [[03 - Hands-on Lab\|Практика]] · [[03 - Checklist\|Приёмка]] |
| 04 | Modern CSS Layout | 90 | [[04 - Theory\|Читать]] · [[04 - Hands-on Lab\|Практика]] · [[04 - Checklist\|Приёмка]] |
| 05 | Headless UI and Reka UI | 90 | [[05 - Theory\|Читать]] · [[05 - Hands-on Lab\|Практика]] · [[05 - Checklist\|Приёмка]] |
| 06 | shadcn-vue Architecture | 90 | [[06 - Theory\|Читать]] · [[06 - Hands-on Lab\|Практика]] · [[06 - Checklist\|Приёмка]] |
| 07 | Component Architecture | 100 | [[07 - Theory\|Читать]] · [[07 - Hands-on Lab\|Практика]] · [[07 - Checklist\|Приёмка]] |
| 08 | Theming and Dark Mode | 70 | [[08 - Theory\|Читать]] · [[08 - Hands-on Lab\|Практика]] · [[08 - Checklist\|Приёмка]] |
| 09 | Forms and Validation | 95 | [[09 - Theory\|Читать]] · [[09 - Hands-on Lab\|Практика]] · [[09 - Checklist\|Приёмка]] |
| 10 | Data Tables | 95 | [[10 - Theory\|Читать]] · [[10 - Hands-on Lab\|Практика]] · [[10 - Checklist\|Приёмка]] |
| 11 | Nuxt Integration SSR and Hydration | 110 | [[11 - Theory\|Читать]] · [[11 - Hands-on Lab\|Практика]] · [[11 - Checklist\|Приёмка]] |
| 12 | Accessibility WCAG 2.2 AA | 90 | [[12 - Theory\|Читать]] · [[12 - Hands-on Lab\|Практика]] · [[12 - Checklist\|Приёмка]] |
| 13 | Component Testing | 100 | [[13 - Theory\|Читать]] · [[13 - Hands-on Lab\|Практика]] · [[13 - Checklist\|Приёмка]] |
| 14 | Production Architecture and Performance | 90 | [[14 - Theory\|Читать]] · [[14 - Hands-on Lab\|Практика]] · [[14 - Checklist\|Приёмка]] |
| 15 | Final Project Robotics Control Center | 140 | [[15 - Theory\|Читать]] · [[15 - Hands-on Lab\|Практика]] · [[15 - Checklist\|Приёмка]] |

## Progress Tracker

- [ ] [[01 - Checklist|Tailwind Fundamentals]]
- [ ] [[02 - Checklist|Tailwind Internals]]
- [ ] [[03 - Checklist|Design Tokens and Design Systems]]
- [ ] [[04 - Checklist|Modern CSS Layout]]
- [ ] [[05 - Checklist|Headless UI and Reka UI]]
- [ ] [[06 - Checklist|shadcn-vue Architecture]]
- [ ] [[07 - Checklist|Component Architecture]]
- [ ] [[08 - Checklist|Theming and Dark Mode]]
- [ ] [[09 - Checklist|Forms and Validation]]
- [ ] [[10 - Checklist|Data Tables]]
- [ ] [[11 - Checklist|Nuxt Integration SSR and Hydration]]
- [ ] [[12 - Checklist|Accessibility WCAG 2.2 AA]]
- [ ] [[13 - Checklist|Component Testing]]
- [ ] [[14 - Checklist|Production Architecture and Performance]]
- [ ] [[15 - Checklist|Final Project Robotics Control Center]]

## Definition of Done

- [ ] Разработаны reusable primitives + semantic tokens и layout, dark mode/RTL.
- [ ] Dashboard, device table, form и system logs работают на mock API.
- [ ] Loading, empty, error, retry и keyboard interaction проверены.
- [ ] Сохранены ADR, baseline production build, test results и accessibility findings.
- [ ] Могу объяснить internals Tailwind, Reka UI/shadcn, Vue composition, Nuxt SSR.
- [ ] Могу сформулировать подход к интеграции с ASP.NET Core/Umbraco Headless.

## Связи с другими темами Vault

Связать вручную с существующими заметками по Vue/Nuxt, Umbraco Headless CMS, ASP.NET Core, REST API, WCAG и robotics. Реальную структуру твоего Vault я не видел, поэтому внешние WikiLinks не создавал, чтобы избежать битых ссылок.

> [!note] Версии и код
> Курс ориентирован на Nuxt 4, Vue 3 и Tailwind 4. Актуальные patch-версии и совместимость следует проверить при установке согласно Setup. Это учебные заметки с лабораторными и примерами, а не готовое приложение. Примеры не прогонялись в реальном Nuxt окружении.
