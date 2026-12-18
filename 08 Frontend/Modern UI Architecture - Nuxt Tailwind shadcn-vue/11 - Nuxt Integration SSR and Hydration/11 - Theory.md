---
tags: [nuxt, tailwind, design-system, learning]
module: 11
---

# 11. Nuxt Integration SSR and Hydration — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[11 - Theory|Theory]] · [[11 - Under the Hood|Under the Hood]] · [[11 - Hands-on Lab|Hands-on Lab]] · [[11 - Production Best Practices|Production Best Practices]] · [[11 - Common Mistakes|Common Mistakes]] · [[11 - Interview Questions|Interview Questions]] · [[11 - Resources|Resources]] · [[11 - Checklist|Checklist]]

---

## Результат

Подключить mock API, понять сервер/клиент и подготовить границу ASP.NET backend.

## Концепции

SSR возвращает HTML и payload; hydration связывает его с интерактивным Vue на клиенте. Первоначальный render должен быть детерминирован: Date.now(), Math.random(), browser width и localStorage не должны менять markup между server/client. useAsyncData/useFetch поддерживают Nuxt payload для передачи данных, $fetch удобен для user-triggered calls. ClientOnly — осознанный выбор для browser-only widgets, не универсальное лечение.

Nuxt server routes (Nitro/H3) подходят для mock/BFF. Передача запросов к ASP.NET позволяет скрыть server-only secrets и контролировать contract. runtimeConfig.public виден браузеру; секреты только в private config. Не путать CORS и authorization: даже same-origin API проверяет права.

Pinia — глобальное reactive state для UI/workflow; server-fetched data не нужно автоматически дублировать в store. VueUse полезен для browser utilities, но SSR support каждой функции проверяй. Feature data можно держать через composable/useAsyncData.

> [!tip] Переходи к практике
> После чтения выполни [[11 - Hands-on Lab]].
