[[10 — AI Agent Orchestration и MCP|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — n8n или код — архитектурный выбор]]

# Урок 11 — n8n в production

> [!summary] Коротко
> Прод-n8n = **queue mode** (main + ≥2 workers + Redis + Postgres, отдельные webhook-процессы при большом входящем трафике), **закреплённая версия** и управляемые обновления, **секреты** вне workflow, **Git/окружения** для workflow, **изоляция** (UI за VPN/SSO, наружу только webhooks), **retention** executions, **бэкапы** БД и ключа шифрования, **мониторинг** и **chaos-проверка** поведения при падении worker'а/Redis. Плюс governance: кто может создавать workflows и credentials, ревью перед активацией, владельцы.

## Цель

Перевести стенд лабы в queue mode, проверить отказы и составить прод-чек-лист, который можно отдать заказчику.

## Термины

- **Queue mode** — `EXECUTIONS_MODE=queue`, Redis (Bull) как очередь.
- **Concurrency** — сколько executions одновременно исполняет worker (`n8n worker --concurrency=N`).
- **Production concurrency limit** — ограничение одновременных production executions (regular mode) ⚠️.
- **Offload manual executions** — исполнять ручные запуски на workers, а не на main ⚠️ (`OFFLOAD_MANUAL_EXECUTIONS_TO_WORKERS`).
- **Environments / source control** — Git-ветки на инстанс (dev/stage/prod) — платные планы ⚠️.
- **External secrets** — Vault, AWS Secrets Manager, Azure Key Vault как источник credentials — платные планы ⚠️.

## Теория

### Топология

```mermaid
flowchart LR
    U[Users / SSO] -->|VPN| M[main<br/>UI, API, schedule]
    EXT[Внешние источники] --> RP[Reverse proxy / WAF<br/>только /webhook/*] --> WH[webhook ×2]
    M & WH --> R[(Redis)]
    R --> W1[worker ×N<br/>+ task runners]
    M & WH & W1 --> PG[(Postgres<br/>HA, backups)]
    W1 --> S3[(Binary data<br/>S3 ⚠️)]
    M & W1 -->|/metrics, logs| OBS[Prometheus / Loki /<br/>CloudWatch]
```

### Конфигурация queue mode (лаба)

```yaml
  n8n:            # main
    image: n8nio/n8n:2.x.y          # ⚠️ конкретная версия
    environment: &n8n-env
      DB_TYPE: postgresdb
      DB_POSTGRESDB_HOST: postgres
      DB_POSTGRESDB_DATABASE: n8n
      DB_POSTGRESDB_USER: n8n
      DB_POSTGRESDB_PASSWORD: n8n
      N8N_ENCRYPTION_KEY: ${N8N_ENCRYPTION_KEY}   # одинаковый везде!
      EXECUTIONS_MODE: queue
      QUEUE_BULL_REDIS_HOST: redis
      WEBHOOK_URL: https://hooks.example.com/
      N8N_METRICS: "true"
      EXECUTIONS_DATA_PRUNE: "true"
      EXECUTIONS_DATA_MAX_AGE: "336"              # часов ⚠️
      OFFLOAD_MANUAL_EXECUTIONS_TO_WORKERS: "true" # ⚠️
  n8n-worker:
    image: n8nio/n8n:2.x.y
    command: worker --concurrency=5
    environment: *n8n-env
    stop_grace_period: 120s
    deploy: { replicas: 2 }
```

⚠️ Все имена переменных сверяй с docs.n8n.io → *Hosting → Configuration → Environment variables* для твоей версии; в 2.x есть особенности с task runners на workers (сообщество советует явно настраивать runners на worker-подах).

### Масштабирование — что упирается

| Узкое место | Симптом | Лечение |
|---|---|---|
| Workers | Очередь в Redis растёт | Больше workers / concurrency; тяжёлые AI-workflow — отдельный пул ⚠️ |
| Внешние API / LLM rate limits | 429, ретраи | Ограничить параллелизм (Loop Over Items, concurrency), очередь со скоростью |
| Postgres | Медленные executions list, рост БД | Pruning, не сохранять успешные полностью, индексы, отдельная БД для бизнес-таблиц лабы |
| Memory worker | OOM на больших файлах/массивах | Binary data вне БД, обработка пачками, sub-workflows |
| Main | UI тормозит | Offload manual executions, webhook-процессы отдельно |

### Безопасность

- **Периметр:** UI/API — только VPN/SSO; наружу — `/webhook/*` (+ `/form/*` при формах) через reverse proxy с rate limit.
- **Credentials:** минимальные права (отдельный API key на n8n, read-only где можно); external secrets на платных планах; никогда — секреты в Code node / sticky notes / pinned data.
- **Code node:** с 2.0 в task runners (изоляция) — не отключай secure mode (`N8N_RUNNERS_INSECURE_MODE` — только как крайняя мера, не в проде).
- **HTTP Request как SSRF:** workflow, принимающий URL извне, может стучаться во внутреннюю сеть/metadata endpoint облака. Валидируй URL, egress-ограничения на уровне сети.
- **Community nodes** — сторонний код в твоём процессе с доступом к credentials: allow-list, ревью, или запрет ⚠️ (настройка отключения community packages).
- **Пользователи и права:** проекты/роли (платные планы ⚠️); кто может создавать credentials и активировать workflows.
- **AI:** prompt injection (уроки 8–9), PII в executions, MCP-права (урок 10).

### Жизненный цикл workflow

1. Dev-инстанс (или проект) → разработка, pinned data, evals.
2. Экспорт в Git (source control на платных планах или CLI/API + свой CI) → **ревью JSON-диффа** + чек-лист: Error Workflow назначен, идемпотентность, таймауты, HITL, нет секретов.
3. Импорт на prod, credentials — свои на каждом окружении.
4. Активация, мониторинг, владелец в sticky note.

### Обновления

- Пинить версию, читать release notes / breaking changes (2.0 — пример крупного), обновлять сначала stage.
- Перед мажорным апгрейдом — migration report, бэкап БД, проверка ожидающих executions.
- Регрессии случаются (сообщество: проблемы Wait в 2.16.x, исправлено позже) — chaos-тест урока 6 на stage после каждого апгрейда.

## Практика

1. Переведи лабу в queue mode (YAML выше), 2 workers.
2. **Chaos:** во время потока из 100 писем: (а) `docker kill` одного worker'а; (б) `docker restart redis`; (в) `docker restart postgres`. Для каждого: что стало с executions, были ли потери/дубли (сверь число писем, тикетов, dead letters). Включи *Save execution progress* и посмотри, помогает ли разбор.
3. Нагрузка: 1000 писем через RabbitMQ; меняй workers/concurrency; где упирается — в Claude rate limit, TicketApi или n8n?
4. Закрой периметр: Caddy/nginx перед n8n, наружу только `/webhook/`.
5. Скрипт бэкапа: `pg_dump` + экспорт workflows + проверка, что ключ шифрования сохранён отдельно. Восстанови на чистом стенде.

## Грабли

> [!warning] Разные `N8N_ENCRYPTION_KEY` на main и workers
> Workers не расшифровывают credentials → все executions падают.

> [!warning] `latest` в проде
> Неконтролируемый мажорный апгрейд при рестарте контейнера. Только фиксированный тег.

> [!warning] Один пул workers для всего
> Тяжёлый AI-workflow на 2 минуты × 50 занимает всех workers, срочные уведомления стоят в очереди. Раздели нагрузку (отдельные инстансы/пулы, лимиты параллелизма) — тот же bulkhead, что в Resilience-курсе.

## 💡 Архитектор-угол

- В оценке проекта n8n — это **платформа**, а не «бесплатный инструмент»: инфраструктура (Postgres HA, Redis, workers), поддержка, обновления, лицензия для SSO/Git/secrets, обучение. TCO против Step Functions / Logic Apps / своего кода — урок 12.
- Отдай заказчику **governance-документ**: кто создаёт workflows, ревью, окружения, владельцы, стандарты (урок 3), обязательные элементы (Error Workflow, идемпотентность, HITL для рискованного).
- Для AWS: ECS Fargate (main/webhook/workers) + RDS Postgres + ElastiCache Redis + ALB (только webhook-пути наружу) + Secrets Manager. Для Azure: Container Apps + Azure Database for PostgreSQL + Azure Cache for Redis.

## Самопроверка

> [!question]- Минимальная прод-топология n8n?
> Main + ≥2 workers в queue mode, Redis, Postgres с бэкапами; UI за VPN/SSO, наружу только webhook-пути; фиксированная версия; общий encryption key.

> [!question]- Почему HTTP Request может стать SSRF?
> Если URL приходит из внешнего ввода, workflow выполнит запрос изнутри сети — к внутренним сервисам или metadata endpoint облака.

> [!question]- Что проверять после каждого апгрейда n8n?
> Breaking changes, работу workflows на stage, поведение ожидающих executions и chaos-сценарии (рестарт в Wait, падение worker'а).

> [!question]- Чем опасны community nodes?
> Это сторонний код, исполняемый в процессе n8n с доступом к credentials и данным — риск supply chain.

## Задание

Чек-лист «n8n production readiness» (заметка в лабе) по разделам: топология, конфиг, безопасность, секреты, Git/окружения, бэкапы, мониторинг, обновления, governance — с результатами твоих chaos-тестов. Он войдёт в итоговый ADR.
