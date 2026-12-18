# 🏛️ Koleso: Solution Architect + AI

**Открытая программа самообучения для .NET-разработчиков и тимлидов, которые хотят вырасти в Solution Architect в эпоху AI.**

Это курсы, которые я собрал для себя, чтобы перейти из .NET Team Lead в архитекторы. Делюсь, потому что такой связной программы на русском я не нашёл.

![Часы](https://img.shields.io/badge/основная_программа-≈1_420_ч-black) ![Темп](https://img.shields.io/badge/темп-10–12_ч%2Fнед-black) ![Курсы](https://img.shields.io/badge/курсов-25+-black) ![Формат](https://img.shields.io/badge/формат-Obsidian_Markdown-7c3aed) ![Язык](https://img.shields.io/badge/язык-русский-black) ![License](https://img.shields.io/badge/license-MIT-green)


> [!IMPORTANT]
> **Курс сделан для Obsidian.** Открой папку репозитория как vault в [Obsidian](https://obsidian.md) — так работают ссылки между уроками `[[…]]`, цветные блоки-подсказки, сворачиваемые ответы в «Самопроверке» и живой прогресс. На GitHub всё читается, но часть разметки видна как текст: например, `> [!info]`, `> [!warning]` или `> [!question]-` в начале цитат — это и есть те блоки-подсказки.
---

## 🎯 Для кого

- **Middle+/Senior .NET-разработчик или тимлид**, которому нужно не «ещё один фреймворк», а архитектурное мышление: trade-offs, ADR, распределённые системы, облако, безопасность, данные.
- **Инженер, который хочет разбираться в AI по-взрослому**: RAG, агенты, MCP, evals, стоимость, безопасность LLM, AI-архитектура для enterprise, а не только «промпты в чатик».
- Тот, кто учится **по 10–12 часов в неделю** рядом с работой и хочет понимать, что учить, в каком порядке и зачем.

## 📦 Что внутри

| Модуль | Часы | Что получишь на выходе |
|---|---:|---|
| **M0** Agentic SDLC | 37 | Claude Code, skills, hooks, subagents, MCP, параллельные агенты, командный rollout |
| **M1** Архитектурные основы | 94 | System Design, quality attributes, ADR, C4, arc42, DDD и модульный монолит |
| **M2** Распределённые системы | 196 | resilience, outbox и saga, EDA и брокеры, кэширование, gRPC/SignalR, pet project |
| **M3** Архитектура данных | 94 | isolation, репликация, шардинг, CDC, CQRS, multi-tenancy, pgvector |
| **M4** AI engineering | 289 | LLM в .NET (Microsoft.Extensions.AI), RAG, Bedrock, локальные LLM, evals и LLMOps |
| **M5** Агенты и MCP | 152 | MCP-серверы на C#, агенты, n8n, OAuth 2.1 и авторизация MCP |
| **M6** Облако и платформа | 138 | AWS (под SAA), Azure, Kubernetes, Terraform, CI/CD, SRE |
| **M7** Безопасность | 75 | threat modeling, OWASP, секреты, AI security, EU AI Act |
| **M8** AI-архитектура | 155 | LLM gateway, voice AI, enterprise AI, миграции и модернизация |
| **M10** Глубина .NET и фронтенд | 107 | CLR, GC, JIT, async изнутри (.NET 11), Nuxt/Tailwind, Pinia, MobX |
| **M11** Карьера | 82 | роль архитектора, discovery, оценка, банк интервью, портфолио |
| *M9 Edge AI / IoT* | *≈280* | *опционально: ESP32 → MQTT → RabbitMQ → .NET → AI-агент, робот, Edge AI Capstone* |

👉 Полный план с порядком курсов и календарём по кварталам: **[ROADMAP.md](ROADMAP.md)**.

## ✨ Чем это отличается от списка ссылок

- **Каждый урок в одном формате**: цель → термины → теория со схемами (mermaid) → практика на C# → грабли → 💡 угол архитектора → самопроверка → задание.
- **Есть артефакты**: каждый модуль заканчивается тем, что можно положить в портфолио (ADR, C4, design doc, threat model, pet project, eval-отчёт).
- **Одна лаба на курс**: в большинстве курсов через все уроки проходит один проект, а не разрозненные примеры.
- **Актуально на конец 2026 года**: .NET 10/11, C# 15, Claude 5, MCP-спецификация 2026, OWASP LLM Top 10 2026. Лабы Modern .NET Internals собраны и запущены на .NET 11 SDK.
- **Честно про неточности**: всё, что не удалось сверить с документацией, помечено ⚠️.

## 🚀 Как начать

1. **Форкни** репозиторий (так у тебя будет свой прогресс) и склонируй форк:
   ```bash
   git clone https://github.com/<твой-ник>/koleso-architect-solution-education.git
   ```
2. Установи **[Obsidian](https://obsidian.md)** (бесплатно) и открой папку репозитория как vault: *Open folder as vault*. Wikilinks, callouts и mermaid-схемы заработают сразу. Без Obsidian тоже можно, но на GitHub ссылки между заметками не кликаются, а блоки-подсказки видны как `> [!тип]`.
3. Открой **[ROADMAP.md](ROADMAP.md)** и начни с квартала 1.

## ✅ Как отслеживать прогресс

- В каждом курсе в `00 — Оглавление` есть раздел **Прогресс**. Прошёл урок, поставь `- [x]`.
- В этапах AI-плана есть чек-листы в конце каждой недели. В Modern .NET Internals меняй `status: not-started` на `status: done` в заметке темы.
- Кварталы и сертификаты отмечай внизу [ROADMAP.md](ROADMAP.md).
- Проценты по модулям и курсам видны прямо в [ROADMAP.md](ROADMAP.md), в блоке «📊 Прогресс (live)»: нужен плагин Obsidian **Dataview** с включёнными JavaScript Queries. Без Obsidian их посчитает скрипт:
  ```bash
  python tools/progress.py
  ```
- Коммить раз в неделю: история коммитов станет дневником обучения.
- Чтобы забирать обновления курсов:
  ```bash
  git remote add upstream https://github.com/koliesnikyevhenii/koleso-architect-solution-education.git
  git pull upstream main
  ```

Подробнее в разделе «Как отмечать прогресс» в [ROADMAP.md](ROADMAP.md).

## 🗂️ Структура

```
01 Architecture/          System Design, DDD, Миграции, API
02 Distributed Systems/   Resilience, EDA, паттерны, кэширование, gRPC/SignalR, Resilient HTTP
03 Data/                  Архитектура данных, PostgreSQL, Elasticsearch, HPDP, CS Internals
04 AI/                    AI-план (Этапы 0–7 + треки), Evals, n8n, Claude Code, Claude в Slack/Excel
05 Cloud & Platform/      AWS, Azure, CI/CD и SRE, Kubernetes, Terraform, Podman
06 Security/              Security Architecture, OAuth/OIDC/SAML, Kerberos + OAuth 2.1, Tor
07 .NET Depth/            Modern .NET Internals (.NET 11), Метапрограммирование, JSONPath, тесты
08 Frontend/              Nuxt + Tailwind + shadcn-vue, Pinia, MobX
09 Robotics & Edge AI/    ESP32, Arduino, Raspberry Pi, GSM, UGV, Edge AI Capstone
10 Career/                банк вопросов для интервью архитектора
attachments/              картинки
tools/                    progress.py
```

## 🤖 Как это сделано

Материалы написаны вместе с AI (Claude): я задавал программу, порядок, требования к формату и проверял результат, а факты сверялись с официальной документацией. Ничего не выдаётся за истину в последней инстанции. Код в уроках, кроме лаб Internals, не компилировался, поэтому собирай его сам. Это тоже часть обучения.

> [!warning] Проверяй быстро меняющееся
> Версии SDK, цены облаков, коды экзаменов, API AI-провайдеров меняются каждые несколько месяцев. В каждом курсе указано, когда факты сверялись, а сомнительные места помечены ⚠️.

## 🙌 Вклад

Нашёл ошибку, устаревший факт или битую ссылку? Открой issue или PR. Улучшения уроков тоже приветствуются.

## 📄 Лицензия

[MIT](LICENSE) © Yevhenii Koliesnik. Используй, форкай, адаптируй под себя.
