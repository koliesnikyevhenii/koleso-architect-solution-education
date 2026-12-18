[[06 — Durable Execution — что n8n умеет и чего нет|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Human-in-the-Loop]]

# Урок 7 — Ошибки, retry и observability

> [!summary] Коротко
> В n8n три уровня обработки ошибок: **нода** (Retry On Fail, On Error: stop / continue / error output), **workflow** (Error Workflow с Error Trigger, Stop and Error для бизнес-ошибок, timeout workflow) и **платформа** (метрики Prometheus, логи, log streaming). Классика из Resilience-курса работает и здесь: ретраить только **transient** ошибки, с паузой, ограниченно и только идемпотентные вызовы; бизнес-ошибки — не ретраить, а маршрутизировать. Без единого Error Workflow и алертов «молча упавшие» executions находят через неделю.

## Цель

Построить для лабы обработку ошибок и наблюдаемость уровня прод: ни одна ошибка не теряется, транзиентные лечатся сами, остальные приходят человеку с контекстом.

## Термины

- **Retry On Fail** — настройка ноды: Max Tries, Wait Between Tries (ms).
- **On Error** — Stop Workflow / Continue / Continue (using error output) — отдельный выход ноды для ошибок.
- **Error Workflow** — workflow с **Error Trigger**, назначенный в Settings другого workflow; получает данные упавшего execution.
- **Stop and Error** — нода, которая намеренно валит execution с понятным сообщением.
- **Transient vs permanent** — 429/503/timeout vs 400/401/422.
- **Dead letter** — место, куда складывают необработанные события для разбора.

## Теория

### Уровни

```mermaid
flowchart TB
    N[Нода HTTP Request] -->|transient| R[Retry On Fail<br/>3×, 2–5 с]
    N -->|ошибка после ретраев| EO{On Error}
    EO -->|error output| BR[Ветка: fallback / пометить / DLQ]
    EO -->|stop| WF[Execution failed]
    WF --> EW[Error Workflow<br/>Error Trigger]
    EW --> SL[Slack/Teams алерт<br/>с ссылкой на execution]
    EW --> DLQ[(dead_letters в Postgres)]
    BIZ[If: невалидные данные] --> SE[Stop and Error<br/>'Customer not found']
    SE --> WF
```

### Что ретраить

| Ошибка | Ретраить? | Как в n8n |
|---|---|---|
| Timeout, ECONNRESET, 502/503/504 | Да, с паузой | Retry On Fail + idempotency key |
| 429 Too Many Requests | Да, с паузой больше; лучше — снизить параллелизм | Retry + Loop Over Items с Wait; уважать `Retry-After` — вручную ⚠️ |
| 400 / 422 (валидация) | Нет | Error output → пометить, уведомить |
| 401 / 403 | Нет (credential протух) | Алерт сразу — ломается всё |
| LLM вернул невалидный JSON | 1–2 раза с тем же входом | Structured Output Parser с autofix / If + повтор (урок 9) |

Ограничения Retry On Fail: фиксированная пауза (без экспоненты и jitter ⚠️), ретрай **всех** ошибок ноды без фильтра по коду. Если нужна точная политика — HTTP Request с *Never Error* / full response → Switch по `statusCode` → своя петля с Wait; или вынести вызов в .NET-сервис с Polly (см. `Distributed Systems Resilience — курс`: retry storm, backoff + jitter).

### Error Workflow — что в нём делать

1. Получить контекст: `$json.execution.id`, `.url`, `.error.message`, `.lastNodeExecuted`, `$json.workflow.name`.
2. Записать в `dead_letters` (eventKey, workflow, node, error, payload ref) — чтобы можно было **переиграть** после фикса.
3. Алерт в канал с ссылкой на execution, но с **дедупликацией** (одна ошибка × 500 событий = 500 сообщений — плохо; группируй по workflow+ошибке за 10 минут).
4. Не делать в Error Workflow сложной логики — он тоже может упасть.

### Observability

| Что | Как |
|---|---|
| Метрики | `N8N_METRICS=true` → `/metrics` (Prometheus): executions по статусам, очередь, длительность ⚠️ набор метрик — по докам версии |
| Логи | `N8N_LOG_LEVEL`, `N8N_LOG_OUTPUT=console` → stdout → Loki/CloudWatch |
| Log streaming | Платные планы: события workflow/нод/аудита → syslog/webhook/Sentry ⚠️ |
| Executions UI | Фильтры по статусу; *Save execution progress* для диагностики; custom execution data (`$execution.customData.set('eventKey', ...)`) для поиска по бизнес-ключу ⚠️ |
| Корреляция | Передавай `correlationId` (= eventKey) во все вызовы, в заголовки TicketApi и логи .NET (OTel) |
| Бизнес-метрики | Отдельная таблица/дашборд: обработано, дублей, на approval, среднее время до тикета, стоимость LLM |

## Практика

1. На HTTP Request «Create ticket»: Retry On Fail 3 × 3000 мс; On Error → **error output**; на error output — запись в `dead_letters`.
2. Создай **Triage — Error handler** (Error Trigger → Postgres insert → Slack/Telegram/Email с ссылкой). Назначь его в Settings всех workflow лабы.
3. В Intake добавь If «нет `from`» → **Stop and Error** «Invalid intake: missing sender».
4. `POST /chaos?fail=0.5` и прогони 50 писем. Посчитай: сколько вылечили ретраи, сколько ушло в dead letters, сколько алертов пришло (и не слишком ли много).
5. Подними Prometheus + Grafana (или просто `curl /metrics | grep n8n_`) и найди метрику числа failed executions.
6. Workflow **Replay dead letters**: Manual/Form trigger → выбрать записи → снова отправить в Intake. Убедись, что идемпотентность (урок 5) не даст дублей.

## Грабли

> [!warning] Continue on Fail «чтобы не падало»
> Ошибка проглатывается, execution зелёный, данные потеряны. Continue — только с явной обработкой error output.

> [!warning] Retry без идемпотентности и без лимита параллелизма
> 10 workers × 3 ретрая на лежащий сервис = retry storm. Помни про бюджет повторов.

> [!warning] Executions pruning съедает улики
> Pruning удалил упавшие executions раньше, чем их посмотрели. Dead letters храни отдельно и дольше.

## 💡 Архитектор-угол

- **Error Workflow обязателен** для каждого прод-workflow — пункт в стандарте команды и в чек-листе ревью.
- SLO для автоматизаций: «95% обращений → тикет < 2 мин», «0 потерянных событий» (всё либо обработано, либо в dead letters). Без этих цифр нет разговора с бизнесом о качестве.
- Если ретраи/политики становятся сложными — это сигнал вынести вызов в сервис с Polly, а n8n оставить оркестрацию.

## Самопроверка

> [!question]- Какие три уровня обработки ошибок есть в n8n?
> Нода (Retry On Fail, On Error и error output), workflow (Error Workflow, Stop and Error, timeout), платформа (метрики, логи, log streaming).

> [!question]- Почему 422 не надо ретраить?
> Это permanent-ошибка данных: повтор даст тот же результат и только создаст нагрузку. Её надо маршрутизировать (исправить данные, уведомить).

> [!question]- Чего не умеет Retry On Fail по сравнению с Polly?
> Экспоненциальный backoff с jitter, фильтр по типу ошибки/коду, учёт `Retry-After`, бюджет повторов, circuit breaker.

> [!question]- Зачем dead letters, если есть список failed executions?
> Executions подчищаются pruning'ом, их неудобно массово переигрывать; dead letters — бизнес-уровень с ключом события, долгим хранением и replay.

## Задание

Раздел ADR «Ошибки и наблюдаемость»: таблица ошибок (тип → поведение), куда идут алерты, retention executions vs dead letters, какие метрики на дашборде, SLO.
