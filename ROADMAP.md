# Roadmap: Senior .NET → Solution Architect + AI

Программа рассчитана на ≈1 420 ч в основной линии. При темпе 10–12 ч в неделю это около 3 лет: 12 кварталов, в каждом 12 учебных недель и 1 буферная. Отдельно есть опциональный трек **Edge AI / IoT** (≈280 ч, нужно железо).

> [!tip] Ритм
> Пн–Пт по 1–1,5 ч (теория + код), Сб 3 ч (проект или артефакт), Вс 30 мин (ретро и галочки). Буферная неделя в конце квартала: догнать, повторить, закрыть артефакт.

## Модули

| Модуль | Часы | Артефакт для портфолио |
|---|---:|---|
| M0 Agentic SDLC и AI на работе | 37.5 | командный набор skills и правил для AI-агента |
| M1 Архитектурные основы | 94 | arc42-lite + C4 + 5 ADR по реальной системе |
| M2 Распределённые системы и resilience | 196 | публичный pet project: outbox, saga, chaos, SLO |
| M3 Архитектура данных | 94 | data design doc (isolation, partitioning, CDC → vector) |
| M4 AI engineering core | 289 | RAG-сервис + eval-отчёт + cost-дашборд |
| M5 Агенты и MCP | 152 | MCP-сервер с OAuth (Keycloak) + агент с evals |
| M6 Облако и платформа | 138 | pet project на AWS (Terraform + OIDC), Well-Architected review |
| M7 Безопасность и governance | 75 | STRIDE-модель, red-team отчёт, AI-use policy |
| M8 AI-архитектура и enterprise | 155 | 3 AI design docs с моделью стоимости |
| M10 Глубина .NET и фронтенд | 106.5 | разбор performance-инцидента, UI Control Center |
| M11 Карьера и портфолио | 82 | портфолио, доклад, 6 mock-интервью |
| *M9 Edge AI / IoT (опционально)* | *≈280* | *робот + Edge AI Capstone* |

### M0 — Agentic SDLC
- [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]] — 24 ч
- [[Claude в Slack — курс/00 — Оглавление|Claude в Slack]] — 5.5 ч · [[Claude for Excel — курс/00 — Оглавление|Claude for Excel]] — 2 ч · [[herdr и Orca — курс/00 — Оглавление|herdr и Orca]] — 6 ч (skim)

### M1 — Архитектурные основы
- [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]] — 36 ч · [[DDD и модульный монолит — курс/00 — Оглавление|DDD и модульный монолит]] — 30 ч
- [[How to learn microservices]] (книги) — 24 ч · [[dotnet-performance-tips-1m-users]] — 1 ч · [[Rest Api]] — 3 ч

### M2 — Распределённые системы
- [[Distributed Systems Resilience — курс/00 — Оглавление|Distributed Systems Resilience]] — 40 ч (**первым**) → [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP]] — 14 ч (skim)
- Паттерны: [[Transactional Outbox]], [[Idempotency]], [[At-Least-Once Delivery]], [[Saga Pattern]], [[Distributed Locks]], [[Durable Execution]], [[Job Orchestration]], [[Observability]] — 16 ч
- [[RabbitMQ — basic]] — 5 ч · [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA и брокеры]] — 30 ч · [[pet project How to learn microservices|pet project]] — 40 ч
- [[Caching — Dashboard|Caching]] — 30 ч · [[Redis — обучающий гайд|Redis]] — 5 ч · [[gRPC и SignalR — курс/00 — Оглавление|gRPC и SignalR]] — 15 ч

### M3 — Данные
- [[Архитектура данных — курс/00 — Оглавление|Архитектура данных]] — 24 ч · [[Computer-Science-Internals]] — 40 ч · [[PostgreSQL для .NET]] — 6 ч · [[Elasticsearch — обучающий гайд|Elasticsearch]] — 14 ч · [[High-Performance Data Processing в .NET — курс/00 — Оглавление|HPDP]] — 10 ч

### M4 — AI engineering
- [[AI Education Plan]]: [[Этап 0 — Фундамент]] — 38 ч · [[Этап 1 — AI Developer (.NET)]] — 70 ч · [[Этап 2 — RAG Engineer]] — 83 ч
- [[Трек — Amazon Bedrock (.NET Solution Architect)|Amazon Bedrock]] — 50 ч · [[Трек — Local LLM (Ollama & LM Studio)|Local LLM]] — 30 ч · [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]] — 26 ч

### M5 — Агенты и MCP
- [[Этап 3 — MCP-трек (.NET Lead)]] — 38 ч · [[Этап 3B — AI Agents]] — 81 ч · [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n]] — 28 ч
- [[Windows Auth и Kerberos — курс/00 — Оглавление|Windows Auth и Kerberos]]: уроки 06–08 и 10 (OAuth 2.1, BFF, DPoP, MCP auth) — 9 ч

### M6 — Облако и платформа
- [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS (SAA)]] — 56 ч · [[Azure для архитектора — курс/00 — Оглавление|Azure]] — 16 ч · [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|CI/CD и SRE]] — 24 ч
- [[Kubernetes — обучающий гайд|Kubernetes]] — 20 ч · [[Terraform — обучающий гайд|Terraform]] — 14 ч · Container Internals & Podman — 8 ч (skim)

### M7 — Безопасность
- [[Security Architecture — курс/00 — Оглавление|Security Architecture]] — 24 ч · [[Этап 5 — AI Security]] — 44 ч · [[Tor и даркнет — курс/00 — Оглавление|Tor]] — 7 ч

### M8 — AI-архитектура
- [[Этап 4 — AI Architecture]] — 71 ч · [[Этап 6 — Enterprise AI]] — 72 ч · [[Миграции и модернизация — курс/00 — Оглавление|Миграции и модернизация]] — 12 ч

### M10 — Глубина .NET и фронтенд
- [[Modern .NET Internals — .NET 11/00 — Dashboard|Modern .NET Internals]] — путь архитектора «must know» 45 ч из ≈163 (CLR, Memory, JIT, GC, Threading, Async, Performance)
- Метапрограммирование — 4 ч · JSONPath — 2 ч · [[00 - Dashboard|Modern UI (Nuxt, Tailwind, shadcn-vue)]] — 40 ч · [[MobX — обучающий гайд|MobX]] — 7.5 ч · [[Pinia — обучающий гайд|Pinia]] — 8 ч

### M11 — Карьера
- [[Этап 7 — Solution Architect]] — 40 ч · [[00 — Interview bank index|Банк интервью архитектора]] — 20 ч · портфолио (блог, доклад, CV) — 20 ч

### M9 — Edge AI / IoT (опционально)
[[ESP32 — детальный гайд основы|ESP32 основы]] → [[ESP32 - продвинутый гайд|ESP32 продвинутый]] (MQTT → RabbitMQ → .NET, робот, камера, автопилот, CV) → Arduino / Sensor Kit → [[Raspberry Pi — детальный гайд основы|Raspberry Pi]] → [[GROUND Robotic Complex|GROUND]] → [[Edge AI Capstone — Robot Fleet Platform — курс/00 — Оглавление|Edge AI Capstone]] (72 ч). Живой пример проекта: [arduinoEducation](https://github.com/koliesnikyevhenii/arduinoEducation), [esp32-lessons](https://github.com/koliesnikyevhenii/esp32-lessons). Трек можно вести параллельно (+3 ч/нед) или отдельным блоком.

## Календарь (кварталы от твоего старта)

| Квартал | Основная линия | Боковая | Веха |
|---|---|---|---|
| 1 | M0, System Design, DDD, книги | — | пакет ADR/C4 |
| 2 | Этап 0, Этап 1 | Internals: CLR + Memory | первая AI-фича на .NET |
| 3 | DSR, Resilient HTTP, паттерны, RabbitMQ, EDA, gRPC | Internals: JIT | репозиторий resilience-лаб |
| 4 | Этап 2, Bedrock | — | RAG-сервис · AWS AIF-C01 |
| 5 | pet project, Caching, Redis, PostgreSQL, Данные, ES | Internals: GC | pet project v1 публично |
| 6 | Этап 3 (MCP), Keycloak/OAuth, Evals, Local LLM | книги | MCP-сервер + eval-отчёт |
| 7 | AWS, K8s, Terraform, CI/CD + SRE, CS | — | AWS SAA |
| 8 | Этап 3B, n8n | Internals: Threading + Async; Pinia | production-grade агент |
| 9 | Security, Этап 5, Tor, Azure, HPDP | — | threat model · Azure AI-103 |
| 10 | Этап 4, Этап 6 (часть), Internals: Performance | MobX | 3 AI design docs |
| 11 | Этап 6, Миграции, Modern UI | — | UI Control Center |
| 12 | Этап 7, интервью, портфолио | — | портфолио · mock-интервью |

> [!warning] Коды экзаменов меняются
> Перед записью проверь актуальный код на сайте вендора (например, AI-102 заменён на AI-103, у SAA возможна ревизия C04).

## Дальше (после программы)
Остаток Modern .NET Internals (≈118 ч), Computer Science Internals полностью, Kerberos 01–05, полные версии курсов, которые в плане идут в режиме skim, Raspberry Pi продвинутый (SkyPi), GSM SIM800L, UGV Rover.

## Как отмечать прогресс

1. **Форкни репозиторий** и открой папку как vault в [Obsidian](https://obsidian.md). Можно и без Obsidian, прямо в GitHub или в любом редакторе Markdown.
2. **Отмечай галочки** `- [ ]` → `- [x]`:
   - в курсе — раздел `## Прогресс` в `00 — Оглавление`;
   - в этапах AI-плана — чек-листы `> [!success]` в конце недели или этапа;
   - в Modern .NET Internals — `status: not-started` → `status: done` в заметке темы;
   - кварталы и сертификаты — в таблице ниже.
3. **Коммить раз в неделю** (`git commit -m "week 12"`). История коммитов в форке — это твой дневник обучения, и GitHub показывает, сколько галочек отмечено.
4. **Проценты по модулям**: `python tools/progress.py` (Python 3.10+) — скрипт посчитает % по каждому модулю, взвешенный часами.
5. **Обновления курсов**: `git remote add upstream https://github.com/koliesnikyevhenii/koleso-architect-solution-education` и время от времени `git pull upstream main`. Галочки живут в твоих файлах, поэтому при конфликте оставляй свои отметки.

## Мой прогресс
- [ ] Квартал 1 · [ ] 2 · [ ] 3 · [ ] 4 · [ ] 5 · [ ] 6 · [ ] 7 · [ ] 8 · [ ] 9 · [ ] 10 · [ ] 11 · [ ] 12
- [ ] AWS AIF-C01 · [ ] AWS SAA · [ ] Azure AI-103 · [ ] AWS GenAI Pro (опц.)
