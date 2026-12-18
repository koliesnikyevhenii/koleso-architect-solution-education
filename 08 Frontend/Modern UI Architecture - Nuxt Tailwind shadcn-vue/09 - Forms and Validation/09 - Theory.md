---
tags: [nuxt, tailwind, design-system, learning]
module: 9
---

# 09. Forms and Validation — Theory

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[09 - Theory|Theory]] · [[09 - Under the Hood|Under the Hood]] · [[09 - Hands-on Lab|Hands-on Lab]] · [[09 - Production Best Practices|Production Best Practices]] · [[09 - Common Mistakes|Common Mistakes]] · [[09 - Interview Questions|Interview Questions]] · [[09 - Resources|Resources]] · [[09 - Checklist|Checklist]]

---

## Результат

Создать форму редактирования метаданных устройства с понятными ошибками.

## Концепции

Schema validation отделяет форму от transport. Zod safeParse возвращает результат без исключения при ожидаемой ошибке. Client validation улучшает feedback, но сервер обязан валидировать DTO, проверять permissions и concurrency. Не помещай API tokens и секреты в форму.

Различай local field errors, server field errors (например ASP.NET ValidationProblemDetails), global errors и loading. Device name и sampling interval — безопасные метаданные для учебной формы; никаких команд движению. Привязывай error text к field через aria-describedby, aria-invalid. Блокируй повторный submit, но не обнуляй пользовательский ввод при network failure. Можно подключить VeeValidate или TanStack Form в более сложной форме; здесь сначала изучаем явный lifecycle.

> [!tip] Переходи к практике
> После чтения выполни [[09 - Hands-on Lab]].
