[[04 — Метод System Design|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — ADR — Architecture Decision Records]]

# Урок 5 — C4 model

> [!summary] Коротко
> **C4** (Simon Brown) — способ рисовать архитектуру как **карты разного масштаба**: **System Context** (система и её окружение), **Container** (развёртываемые/исполняемые единицы), **Component** (крупные части внутри контейнера), **Code** (классы — почти никогда не рисуют руками). Главная ценность — не нотация, а **одинаковый уровень абстракции на одной диаграмме** и модель, из которой диаграммы генерируются: **Structurizr DSL** (diagrams as code) или Mermaid C4 для быстрых набросков.

## Цель

Уметь рисовать Context и Container для любой системы за 30 минут, знать, когда нужен Component, писать модель в Structurizr DSL, держать её в репозитории и рендерить локально.

## Термины

- **Person** — человек/роль, использующая систему.
- **Software system** — то, что приносит ценность и имеет владельца (твоя система, CRM клиента, Stripe).
- **Container** — **отдельно запускаемая/развёртываемая** единица: web-приложение, API, БД, очередь, SPA, функция. Не Docker-контейнер!
- **Component** — группа связанных классов за интерфейсом внутри одного контейнера.
- **Relationship** — стрелка с **глаголом и технологией**: «Отправляет заявки [HTTPS/JSON]».
- **Deployment diagram** — как контейнеры лежат на инфраструктуре (App Service, регионы, slots).
- **Dynamic diagram** — последовательность взаимодействий для одного сценария.
- **Model vs views** — в Structurizr модель одна, диаграммы (views) — проекции этой модели.

## Теория

### Четыре уровня

| Уровень | Аудитория | Что показывает | Для Umbraco-сайта |
|---|---|---|---|
| 1. System Context | Все, включая бизнес | Система, люди, внешние системы | Посетитель, редактор, ClientSite, CRM, e-mail, SSO |
| 2. Container | Разработчики, DevOps, security | Приложения и хранилища внутри системы | Nuxt front, Umbraco (Delivery API + backoffice), Integration API, Azure SQL, Blob, Service Bus, Front Door |
| 3. Component | Разработчики одного контейнера | Крупные модули | В Integration API: LeadsModule, CrmAdapter, OutboxProcessor |
| 4. Code | — | Классы | Генерирует IDE, руками не рисуют |

```mermaid
flowchart TB
    subgraph L1[Level 1 — System Context]
      V((Посетитель)) --> SYS[ClientSite]
      ED((Редактор)) --> SYS
      SYS --> CRM[CRM клиента]
      SYS --> MAIL[E-mail провайдер]
    end
    subgraph L2[Level 2 — Container]
      FE[Nuxt front<br/>App Service] --> CMS[Umbraco<br/>Delivery API]
      FE --> INT[Integration API<br/>ASP.NET Core]
      CMS --> SQL[(Azure SQL)]
      CMS --> BLOB[(Blob Storage)]
      INT --> SB[[Service Bus]]
    end
    SYS -. «zoom in» .-> L2
```

### Правила хорошей C4-диаграммы

1. **Заголовок и тип** — «Container diagram: ClientSite, as-is, 2026-12».
2. **Легенда** — что значат цвета/формы. Нет легенды — каждый понимает по-своему.
3. **У каждого элемента**: имя, тип, технология, одна строка ответственности.
4. **Каждая стрелка** — однонаправленная, с глаголом и протоколом. «Использует» — запрещённое слово: всё что-то «использует».
5. **Один уровень абстракции** — нельзя на Container-диаграмме рисовать классы и Azure-подсети вместе.
6. **≤ ~15–20 элементов**. Больше — дели на несколько views.
7. **as-is и to-be** — разные views с явной подписью.

### Structurizr DSL и инструменты (проверено 2026-12-18)

- Модель пишется в `workspace.dsl`; views задают, что и с какого уровня показывать; стили — отдельный блок.
- Structurizr Lite, CLI и on-premises **консолидированы в один образ `structurizr/structurizr`**; локальный режим просмотра/редактирования запускается командой `local` (бывший Lite), бесплатно. Облачный сервис structurizr.com закрывается (по сторонним источникам — 30.09.2026 ⚠️). DSL **не** устарел.
- Альтернативы: **Mermaid C4** (`C4Context`, `C4Container` — в Obsidian/GitHub рендерится, но раскладка слабая, помечен как experimental ⚠️), **PlantUML + C4-PlantUML**, **IcePanel** (SaaS, интерактивный), **LikeC4** (свой DSL, хорош для monorepo ⚠️).

## Практика

`docs/architecture/workspace.dsl` для лаборатории:

```text
workspace "ClientSite" "Корпоративный сайт клиента на Umbraco" {

    !identifiers hierarchical

    model {
        visitor = person "Посетитель" "Анонимный пользователь сайта"
        editor  = person "Редактор" "Маркетинг клиента, публикует контент"

        crm  = softwareSystem "CRM клиента" "Хранит лиды" { tags "External" }
        mail = softwareSystem "E-mail провайдер" "Транзакционные письма" { tags "External" }
        sso  = softwareSystem "Entra ID" "SSO для редакторов" { tags "External" }

        site = softwareSystem "ClientSite" {
            cdn  = container "Front Door" "CDN + WAF, кэш анонимных страниц" "Azure Front Door"
            web  = container "Web Front" "SSR-рендер страниц" "Nuxt 3 / Node, App Service"
            cms  = container "Umbraco CMS" "Backoffice + Delivery API" "Umbraco 13+ / ASP.NET Core, App Service"
            api  = container "Integration API" "Формы, лиды, доставка в CRM" "ASP.NET Core 8, App Service"
            sql  = container "CMS DB" "Контент, пользователи backoffice" "Azure SQL" { tags "Database" }
            leadsDb = container "Leads DB" "Лиды + outbox" "Azure SQL" { tags "Database" }
            blob = container "Media" "Изображения и файлы" "Azure Blob Storage" { tags "Database" }
            bus  = container "Bus" "События LeadSubmitted" "Azure Service Bus" { tags "Queue" }
        }

        visitor -> site.cdn "Открывает страницы" "HTTPS"
        site.cdn -> site.web "Проксирует промахи кэша" "HTTPS"
        site.web -> site.cms "Читает контент" "HTTPS/JSON, Delivery API"
        site.web -> site.api "Отправляет формы" "HTTPS/JSON"
        editor -> site.cms "Редактирует и публикует" "HTTPS"
        site.cms -> sso "Аутентифицирует редакторов" "OIDC"
        site.cms -> site.sql "Читает/пишет" "TDS"
        site.cms -> site.blob "Хранит медиа" "HTTPS"
        site.api -> site.leadsDb "Сохраняет лид + outbox" "TDS, EF Core"
        site.api -> site.bus "Публикует LeadSubmitted" "AMQP"
        site.api -> crm "Доставляет лиды" "HTTPS/REST"
        site.api -> mail "Шлёт подтверждение" "HTTPS"
    }

    views {
        systemContext site "Context" { include * autolayout lr }
        container site "Containers" { include * autolayout lr }

        styles {
            element "Person"   { shape person background #08427b color #ffffff }
            element "External" { background #999999 color #ffffff }
            element "Database" { shape cylinder }
            element "Queue"    { shape pipe }
        }
    }
}
```

Локальный рендер (⚠️ сверь точный синтаксис команды с docs.structurizr.com — после консолидации инструментов он поменялся):

```bash
docker run -it --rm -p 8080:8080 -v "$(pwd)/docs/architecture:/usr/local/structurizr" structurizr/structurizr local
# открыть http://localhost:8080 — правки workspace.dsl подхватываются при обновлении страницы
```

Mermaid-вариант для быстрой вставки в Obsidian/PR (уровень Context):

```mermaid
C4Context
    title System Context — ClientSite
    Person(visitor, "Посетитель")
    Person(editor, "Редактор")
    System(site, "ClientSite", "Umbraco + Nuxt + Integration API")
    System_Ext(crm, "CRM клиента")
    System_Ext(sso, "Entra ID")
    Rel(visitor, site, "Открывает страницы", "HTTPS")
    Rel(editor, site, "Публикует контент", "HTTPS")
    Rel(site, crm, "Доставляет лиды", "REST")
    Rel(site, sso, "SSO редакторов", "OIDC")
```

## Грабли

> [!warning] «Container» = Docker
> Container в C4 — любая отдельно запускаемая единица: SPA в браузере, БД, функция. Docker тут ни при чём.

> [!warning] Диаграмма-«всё на одной»
> 40 квадратов, подсети, классы и Azure-иконки вместе. Читать невозможно. Раздели на Context, Container и Deployment.

> [!warning] Диаграмма как картинка
> Нарисовал в draw.io, через полгода она врёт. Модель в DSL рядом с кодом + ревью изменений в PR. Ещё лучше — проверять, что новые зависимости отражены (урок 10).

> [!warning] Стрелки без смысла
> «Uses», двунаправленные стрелки, стрелки без протокола. Каждая стрелка должна отвечать: кто инициирует, что передаёт, как.

## 💡 Архитектор-угол

Context-диаграмма — **лучший первый слайд для клиента** и лучший первый вопрос на discovery: «Чего на этой картинке не хватает?» Клиент почти всегда добавляет 1–2 системы, о которых забыл упомянуть (ERP, старый портал, BI). Каждая такая система — потенциальная интеграция и риск сметы. Container-диаграмма — основной документ для security-ревью и пентеста клиента.

## Самопроверка

> [!question]- Чем Container в C4 отличается от Component?
> Container — отдельно развёртываемая/исполняемая единица (приложение, БД, очередь). Component — логическая группа кода внутри одного контейнера, не развёртывается отдельно.

> [!question]- Почему уровень Code почти никогда не рисуют?
> Он быстро устаревает и автоматически доступен в IDE; ценности для коммуникации мало. Рисуют только для очень важного/сложного фрагмента.

> [!question]- Что должно быть на каждой стрелке?
> Направление (кто инициирует), глагол (что делает) и технология/протокол. Это превращает схему в спецификацию зависимостей.

> [!question]- Зачем модель (Structurizr DSL), если можно нарисовать картинку?
> Одна модель — несколько согласованных views; diagrams as code ревьюится в PR, версионируется и не расходится между диаграммами; переименование элемента меняет все views.

> [!question]- Какую аудиторию обслуживает каждая диаграмма?
> Context — бизнес и все стейкхолдеры; Container — разработчики, DevOps, security; Component — команда конкретного контейнера; Deployment — DevOps/инфраструктура.

## Задание

- [ ] Создать `docs/architecture/workspace.dsl` для своей системы: Context + Container, as-is. Все стрелки — с глаголом и протоколом.
- [ ] Отрендерить локально и показать Context-диаграмму одному коллеге не из проекта: понял ли он за 2 минуты, что делает система?
- [ ] Добавить Deployment view (App Service plans, slots, регион, Front Door).
- [ ] Отметить на Container-диаграмме (тегом) элементы, которые являются SPOF по уроку 4.
