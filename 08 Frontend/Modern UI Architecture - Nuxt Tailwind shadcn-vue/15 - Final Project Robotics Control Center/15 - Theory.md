---
tags: [nuxt, tailwind, design-system, learning]
module: 15
---

# 15. Final Project Robotics Control Center — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[15 - Theory|Theory]] · [[15 - Under the Hood|Under the Hood]] · [[15 - Hands-on Lab|Hands-on Lab]] · [[15 - Production Best Practices|Production Best Practices]] · [[15 - Common Mistakes|Common Mistakes]] · [[15 - Interview Questions|Interview Questions]] · [[15 - Resources|Resources]] · [[15 - Checklist|Checklist]]

---

## Результат

Собрать все модули в законченный мониторинг роботов с mock telemetry.

## Концепции

Итоговая архитектура: Nuxt dashboard + Design System → feature composables → typed API/BFF → mock provider (обязательный) или ASP.NET Core (stretch). Device status и telemetry — read-only; редактировать можно только безопасные метаданные. Не подключай реальные управляющие команды, пока не разработаны отдельные safety и security requirements.

Dashboard содержит карточки online/offline, battery и telemetry chart. Device page — searchable table и edit form; logs page — список событий. При отсутствии данных — meaningful empty state; при ошибке — retry; при first load — skeleton; при сохранении — toast плюс inline feedback. Все используют semantic tokens и доступные controls.

Real-time stretch через SignalR: snapshot HTTP + ordered updates; при reconnect получить новый snapshot, иначе сообщения могут теряться. Храни lastUpdatedAt, sequence и stale status. Server timestamp UTC, UI использует локальную timezone, labels единиц измерения.

> [!tip] Переходи к практике
> После чтения выполни [[15 - Hands-on Lab]].
